# -*- coding: utf-8 -*-
"""回测引擎：按信号逐日撮合，计算资金曲线、交易记录与绩效统计。

约定：
- T 日收盘产生信号，T+1 日开盘价成交（信号里已带 exec_date）。
- 买入按整手（100 股/份）取整，卖出清仓（A股不支持卖出零头操作，本回测简化为全仓卖）。
- 费用：佣金（万 0.75，免 5）+ 滑点 0.1%（买卖均含）；卖出加印花税（股票 0.05%，ETF 0）。
"""

import math
from datetime import datetime

import numpy as np
import pandas as pd


def run_backtest(df, signals, bt_cfg):
    """执行回测。

    参数：
        df: 含 date/open/close 的行情 DataFrame（按日期升序）。
        signals: generate_signals 返回的信号列表，每条含 date(T)/exec_date(T+1)/type/price/reason。
        bt_cfg: 回测参数 dict（initial_capital/commission_rate/min_commission/slippage/stamp_tax/...）。

    返回：
        trades: 每笔完整交易（buy_date/sell_date/shares/.../profit/pct）。
        equity_data: 每日资金曲线 [{date, equity, drawdown}]。
        final_signals: 已成交信号，含 signal_date(T)/exec_date(T+1)/type/price/reason。
        stats: 绩效统计 dict。
    """
    initial = float(bt_cfg["initial_capital"])
    commission_rate = float(bt_cfg.get("commission_rate", 0.000075))
    min_commission = float(bt_cfg.get("min_commission", 0))
    slippage = float(bt_cfg.get("slippage", 0.001))
    stamp_tax = float(bt_cfg.get("stamp_tax", 0.0))
    risk_free_rate = float(bt_cfg.get("risk_free_rate", 0.02))
    max_position = float(bt_cfg.get("max_position", 0.95))
    lot_size = max(1, int(bt_cfg.get("lot_size", 100)))

    # 以 T+1 执行日为键，便于逐日匹配
    sig_by_exec = {}
    for s in signals:
        sig_by_exec.setdefault(s["exec_date"], s)

    cash = initial
    shares = 0
    trades = []
    final_signals = []
    skipped_buys = 0
    open_trade = None
    total_commission = 0.0
    total_tax = 0.0

    equity_data = []
    peak = initial
    # 买入持有基准：首日收盘全仓买入并持有（纯价格收益，用于对照策略超额）
    first_close = float(df["close"].iloc[0]) if len(df) > 0 else 0.0

    for _, row in df.iterrows():
        date = str(row["date"].date())
        close = float(row["close"])
        sig = sig_by_exec.get(date)

        if sig is not None:
            if sig["type"] == "buy" and shares == 0:
                price = sig["price"] * (1.0 + slippage)
                budget = cash * max_position
                raw = budget / (price * (1.0 + commission_rate))
                shares = int(raw // lot_size * lot_size)
                if shares > 0:
                    cost = price * shares
                    commission = max(min_commission, cost * commission_rate)
                    cash -= cost + commission
                    total_commission += commission
                    open_trade = {
                        "code": None, "buy_date": date,
                        "buy_price": round(price, 4), "shares": shares,
                        "buy_commission": round(commission, 2),
                    }
                    final_signals.append({
                        "signal_date": sig["date"], "exec_date": date,
                        "type": "buy", "price": round(price, 4), "reason": sig["reason"],
                    })
                else:
                    shares = 0
                    skipped_buys += 1
            elif sig["type"] == "sell" and shares > 0:
                price = sig["price"] * (1.0 - slippage)
                proceeds = price * shares
                commission = max(min_commission, proceeds * commission_rate)
                tax = proceeds * stamp_tax
                total_commission += commission
                total_tax += tax
                cash += proceeds - commission - tax
                trade = dict(open_trade or {})
                trade.update({
                    "code": None, "sell_date": date,
                    "sell_price": round(price, 4), "sell_commission": round(commission, 2),
                    "stamp_tax": round(tax, 2),
                })
                buy_cost = trade["buy_price"] * trade["shares"] + trade["buy_commission"]
                sell_net = proceeds - commission - tax
                trade["profit"] = round(sell_net - buy_cost, 2)
                trade["return"] = round(sell_net / buy_cost - 1.0, 6)
                trade["hold_days"] = (
                    datetime.strptime(date, "%Y-%m-%d") - datetime.strptime(trade["buy_date"], "%Y-%m-%d")
                ).days
                trades.append(trade)
                final_signals.append({
                    "signal_date": sig["date"], "exec_date": date,
                    "type": "sell", "price": round(price, 4), "reason": sig["reason"],
                })
                shares = 0
                open_trade = None

        equity = cash + shares * close
        peak = max(peak, equity)
        drawdown = (equity / peak - 1.0) if peak > 0 else 0.0
        benchmark = (initial * close / first_close) if first_close > 0 else initial
        equity_data.append({
            "date": date,
            "equity": round(equity, 2),
            "drawdown": round(drawdown, 6),
            "benchmark": round(benchmark, 2),
        })

    stats = _compute_stats(equity_data, trades, initial, risk_free_rate)
    stats["skipped_buys"] = skipped_buys
    stats["total_commission"] = round(total_commission, 2)
    stats["total_stamp_tax"] = round(total_tax, 2)
    stats["benchmark_return"] = round(equity_data[-1]["benchmark"] / initial - 1, 6) if equity_data else 0.0
    stats["excess_return"] = round(stats["total_return"] - stats["benchmark_return"], 6)
    if open_trade and shares:
        mark = float(df["close"].iloc[-1])
        stats["open_position"] = {
            "buy_date": open_trade["buy_date"], "shares": shares,
            "buy_price": open_trade["buy_price"], "mark_price": round(mark, 4),
            "market_value": round(shares * mark, 2),
            "unrealized_profit": round(shares * mark - (open_trade["buy_price"] * shares + open_trade["buy_commission"]), 2),
            "estimated_exit_commission": round(max(min_commission, shares * mark * commission_rate), 2),
            "estimated_exit_tax": round(shares * mark * stamp_tax, 2),
        }
    else:
        stats["open_position"] = None
    stats["drawdown_basis"] = "日收盘估值，不含盘中回撤"
    return trades, equity_data, final_signals, stats


def _compute_stats(equity_data, trades, initial, risk_free_rate):
    n = len(equity_data)
    if n == 0:
        return {
            "initial_capital": initial, "final_equity": initial,
            "total_return": 0.0, "annual_return": 0.0, "max_drawdown": 0.0,
            "win_rate": 0.0, "profit_factor": None, "sharpe": None,
            "trade_count": 0, "total_days": 0,
        }

    final_equity = equity_data[-1]["equity"]
    total_return = final_equity / initial - 1.0
    total_days = n
    intervals = max(n - 1, 0)
    annual_return = ((1.0 + total_return) ** (252.0 / intervals) - 1.0
                     if intervals > 0 and total_return > -1 else (-1.0 if total_return <= -1 else 0.0))
    max_drawdown = min((d["drawdown"] for d in equity_data), default=0.0)

    # 收益序列（日收益率）
    eq = pd.Series([d["equity"] for d in equity_data])
    rets = eq.pct_change().dropna()
    vol = rets.std(ddof=1) if len(rets) > 1 else 0.0
    sharpe = None
    if vol and vol > 0:
        daily_rf = (1.0 + risk_free_rate) ** (1.0 / 252.0) - 1.0
        sharpe = round(float((rets.mean() - daily_rf) / vol * math.sqrt(252)), 3)

    wins = [t for t in trades if t["profit"] > 0]
    losses = [t for t in trades if t["profit"] <= 0]
    win_rate = len(wins) / len(trades) if trades else 0.0
    gross_win = sum(t["profit"] for t in wins)
    gross_loss = abs(sum(t["profit"] for t in losses))
    # 有盈利但无亏损时盈亏比为无穷大，JSON 无法表示（allow_nan=False），统一用 None 表示
    profit_factor = (gross_win / gross_loss) if gross_loss > 0 else None

    avg_hold_days = round(sum(t["hold_days"] for t in trades) / len(trades), 1) if trades else 0
    avg_win = (gross_win / len(wins)) if wins else 0.0
    avg_loss = (gross_loss / len(losses)) if losses else 0.0
    profit_loss_ratio = (avg_win / avg_loss) if avg_loss > 0 else None

    return {
        "initial_capital": initial,
        "final_equity": round(final_equity, 2),
        "total_return": round(total_return, 6),
        "annual_return": round(annual_return, 6),
        "max_drawdown": round(max_drawdown, 6),
        "win_rate": round(win_rate, 6),
        "profit_factor": profit_factor,
        "sharpe": sharpe,
        "trade_count": len(trades),
        "total_days": total_days,
        "avg_hold_days": avg_hold_days,
        "profit_loss_ratio": profit_loss_ratio,
    }
