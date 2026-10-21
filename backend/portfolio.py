# -*- coding: utf-8 -*-
"""自选组合回测：共享现金、每标的等额风险预算、收盘信号次日开盘执行。"""

import argparse
from datetime import datetime

import pandas as pd

import config
from backtest import _compute_stats
from fetch_data import _expected_latest_trading_day, fetch_daily
from strategy import STRATEGY_REGISTRY


def run_portfolio(targets, force_refresh=False):
    if not targets:
        raise ValueError("请先标记至少一个自选标的")

    series = {}
    all_dates = set()
    for target in targets:
        strategy_name = target.get("strategy") or config.DEFAULT_STRATEGY
        strategy_cls = STRATEGY_REGISTRY.get(strategy_name)
        if not strategy_cls:
            raise ValueError(f"{target.get('code')} 使用未知策略：{strategy_name}")
        params = config.resolve_target_params(target, strategy_name, {})
        strategy = strategy_cls(params)
        df = fetch_daily(
            target, config.DATA_CONFIG["start_date"], config.DATA_CONFIG["end_date"],
            force_refresh=force_refresh,
        )
        df = strategy.prepare(df).reset_index(drop=True)
        if df.empty:
            raise ValueError(f"{target.get('code')} 没有可用日线数据")
        signals = strategy.generate_signals(df)
        series[target["code"]] = {
            "target": target, "strategy": strategy, "params": params, "df": df,
            "signals": {s["exec_date"]: s for s in signals},
            "bars": {str(r["date"].date()): r for _, r in df.iterrows()},
            "last_close": float(df.iloc[0]["close"]), "first_close": float(df.iloc[0]["close"]),
            "position": None, "realized_profit": 0.0,
        }
        all_dates.update(series[target["code"]]["bars"])

    common_start = max(item["df"]["date"].iloc[0].strftime("%Y-%m-%d") for item in series.values())
    dates = sorted(d for d in all_dates if d >= common_start)
    for item in series.values():
        prior = item["df"][item["df"]["date"] <= pd.Timestamp(common_start)]
        first_common = prior.iloc[-1] if not prior.empty else item["df"].iloc[0]
        item["last_close"] = item["first_close"] = float(first_common["close"])
        window = item["df"][item["df"]["date"] >= pd.Timestamp(common_start)].reset_index(drop=True)
        item["signals"] = {s["exec_date"]: s for s in item["strategy"].generate_signals(window)}
    initial = float(config.BACKTEST_CONFIG["initial_capital"])
    commission_rate = float(config.BACKTEST_CONFIG["commission_rate"])
    min_commission = float(config.BACKTEST_CONFIG["min_commission"])
    slippage = float(config.BACKTEST_CONFIG["slippage"])
    budget_per_target = initial / len(targets) * float(config.BACKTEST_CONFIG["max_position"])
    cash = initial
    trades = []
    curve = []
    peak = initial
    total_commission = 0.0
    total_tax = 0.0

    # 等权买入并持有基准，以首个可用收盘价建仓，明确标注为未计交易费用的价格基准。

    for date in dates:
        # 先卖后买，避免当天卖出所得现金无法用于同日买入。
        for side in ("sell", "buy"):
            for code, item in series.items():
                signal = item["signals"].get(date)
                if not signal or signal["type"] != side:
                    if date in item["bars"]:
                        item["last_close"] = float(item["bars"][date]["close"])
                    continue
                bar = item["bars"].get(date)
                if bar is None:
                    continue
                ttype = item["target"].get("type", "etf")
                stamp_tax = config.TYPE_CONFIG.get(ttype, {}).get("stamp_tax", 0.0)
                if side == "sell" and item["position"]:
                    pos = item["position"]
                    price = float(signal["price"]) * (1 - slippage)
                    gross = price * pos["shares"]
                    fee = max(min_commission, gross * commission_rate)
                    tax = gross * stamp_tax
                    total_commission += fee
                    total_tax += tax
                    cash += gross - fee - tax
                    buy_cost = pos["price"] * pos["shares"] + pos["buy_fee"]
                    net = gross - fee - tax
                    trade_profit = net - buy_cost
                    trades.append({
                        "code": code, "name": item["target"].get("name", code),
                        "buy_date": pos["buy_date"], "sell_date": date,
                        "shares": pos["shares"], "buy_price": round(pos["price"], 4),
                        "sell_price": round(price, 4), "profit": round(trade_profit, 2),
                        "return": round(net / buy_cost - 1, 6),
                        "hold_days": (pd.Timestamp(date) - pd.Timestamp(pos["buy_date"])).days,
                    })
                    item["realized_profit"] += trade_profit
                    item["position"] = None
                elif side == "buy" and item["position"] is None:
                    lot = 200 if code.startswith(("688", "689")) else 100
                    price = float(signal["price"]) * (1 + slippage)
                    budget = min(cash * float(config.BACKTEST_CONFIG["max_position"]), budget_per_target)
                    shares = int(budget / (price * (1 + commission_rate)) // lot * lot) if price > 0 else 0
                    if shares <= 0:
                        continue
                    gross = shares * price
                    fee = max(min_commission, gross * commission_rate)
                    if gross + fee > cash:
                        continue
                    total_commission += fee
                    cash -= gross + fee
                    item["position"] = {"shares": shares, "price": price, "buy_fee": fee, "buy_date": date}
                item["last_close"] = float(bar["close"])

        equity = cash + sum((item["position"]["shares"] * item["last_close"] if item["position"] else 0.0) for item in series.values())
        benchmark = initial * sum(
            x["last_close"] / x["first_close"] if x["first_close"] > 0 else 1.0
            for x in series.values()
        ) / len(series)
        peak = max(peak, equity)
        curve.append({
            "date": date, "equity": round(equity, 2), "benchmark": round(benchmark, 2),
            "drawdown": round(equity / peak - 1, 6) if peak > 0 else 0.0,
        })

    stats = _compute_stats(curve, trades, initial, float(config.BACKTEST_CONFIG["risk_free_rate"]))
    stats["benchmark_return"] = round(curve[-1]["benchmark"] / initial - 1, 6) if curve else 0.0
    stats["excess_return"] = round(stats["total_return"] - stats["benchmark_return"], 6)
    stats["total_commission"] = round(total_commission, 2)
    stats["total_stamp_tax"] = round(total_tax, 2)
    stats["uninvested_cash"] = round(cash, 2)
    stats["open_positions"] = [
        {"code": c, "name": x["target"].get("name", c), "shares": x["position"]["shares"],
         "buy_date": x["position"]["buy_date"], "market_value": round(x["position"]["shares"] * x["last_close"], 2),
         "unrealized_profit": round(x["position"]["shares"] * x["last_close"] - (x["position"]["shares"] * x["position"]["price"] + x["position"]["buy_fee"]), 2)}
        for c, x in series.items() if x["position"]
    ]
    contributions = []
    for code, item in series.items():
        position = item["position"]
        unrealized = (
            position["shares"] * item["last_close"] -
            (position["shares"] * position["price"] + position["buy_fee"])
        ) if position else 0.0
        total_profit = item["realized_profit"] + unrealized
        contributions.append({
            "code": code, "name": item["target"].get("name", code),
            "realized_profit": round(item["realized_profit"], 2),
            "unrealized_profit": round(unrealized, 2),
            "total_profit": round(total_profit, 2),
            "return_on_equal_budget": round(total_profit / (initial / len(series)), 6),
        })
    stats["contributions"] = contributions
    stats["drawdown_basis"] = "日收盘估值，不含盘中回撤"
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "codes": [t["code"] for t in targets],
        "initial_capital": initial,
        "target_configs": {
            code: {"strategy": item["strategy"].name, "params": item["params"]}
            for code, item in series.items()
        },
        "data_start": dates[0] if dates else None,
        "data_date": dates[-1] if dates else None,
        "data_quality": {
            code: {
                "source": item["df"].attrs.get("data_source", "未知"),
                "adjustment": item["df"].attrs.get("adjustment", "未知"),
                "fetched_at": item["df"].attrs.get("fetched_at"),
                "date": str(item["df"]["date"].max().date()),
                "stale": bool(item["df"]["date"].max().date() < _expected_latest_trading_day()),
            }
            for code, item in series.items()
        },
        "allocation": "共享现金；每标的等额预算；同日先卖后买，买入按 targets.json 顺序撮合；不再平衡；基准未计费用",
        "execution": {
            "commission_rate": commission_rate,
            "minimum_commission": min_commission,
            "slippage": slippage,
            "max_position": float(config.BACKTEST_CONFIG["max_position"]),
            "risk_free_rate": float(config.BACKTEST_CONFIG["risk_free_rate"]),
            "stamp_tax_by_code": {
                t["code"]: config.TYPE_CONFIG.get(t.get("type", "etf"), {}).get("stamp_tax", 0.0)
                for t in targets
            },
            "buy_lot_size_by_code": {
                t["code"]: 200 if t["code"].startswith(("688", "689")) else 100
                for t in targets
            },
        },
        "data": curve, "trades": trades, "stats": stats,
    }


def main():
    parser = argparse.ArgumentParser(description="自选标的组合回测")
    parser.add_argument("--force", action="store_true", help="强制刷新行情缓存")
    args = parser.parse_args()
    targets = [t for t in config.load_targets() if t.get("favorite")]
    payload = run_portfolio(targets, force_refresh=args.force)
    config.atomic_write_json(config.OUTPUT_DIR / "portfolio.json", payload)
    print(f"组合回测完成：{len(targets)} 个标的，期末资产 {payload['stats']['final_equity']}")


if __name__ == "__main__":
    main()
