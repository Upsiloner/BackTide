# -*- coding: utf-8 -*-
"""自选扫描：对全部自选标的，分析下一交易日的买卖建议。

约定与回测一致：T 日收盘判断，T+1 日开盘成交。
扫描在收盘后运行（取最新交易日收盘数据）：
- 空仓且今日收盘触发买入 -> "建议买入"（下一交易日开盘买入）；
- 持仓且今日收盘触发卖出（止损 / 止盈 / 策略卖出）-> "建议卖出"（下一交易日开盘卖出）。

运行：python scan.py
输出：output/scan.json（供前端 /api/scan 读取）
"""

import json
from datetime import datetime

import config
from fetch_data import fetch_daily
from strategy import STRATEGY_REGISTRY


def _base(target, strategy_name, strat_cls):
    return {
        "code": target["code"],
        "name": target.get("name", target["code"]),
        "type": target.get("type", "etf"),
        "strategy": strategy_name,
        "strategy_label": strat_cls.label if strat_cls else strategy_name,
    }


def analyze_target(target):
    code = target["code"]
    strategy_name = target.get("strategy") or config.DEFAULT_STRATEGY
    strat_cls = STRATEGY_REGISTRY.get(strategy_name)
    if strat_cls is None:
        r = _base(target, strategy_name, strat_cls)
        r.update({"action": "error", "reason": f"未知策略 {strategy_name}"})
        return r

    params = config.merge_params(strat_cls.default_params, target, {})
    strategy = strat_cls(params)

    df = fetch_daily(
        target, config.DATA_CONFIG["start_date"], config.DATA_CONFIG["end_date"],
        force_refresh=False, require_today=True,
    )
    df = strategy.prepare(df)
    n = len(df)
    if n < 2:
        r = _base(target, strategy_name, strat_cls)
        r.update({"action": "error", "reason": "历史数据不足"})
        return r

    last = df.iloc[-1]
    data_date = str(last["date"].date())
    last_close = round(float(last["close"]), 4)

    # 当前是否持仓：回放信号，最后一条信号为 buy 即"持有中"
    signals = strategy.generate_signals(df)
    holding = bool(signals) and signals[-1]["type"] == "buy"

    r = _base(target, strategy_name, strat_cls)
    r.update({"data_date": data_date, "last_close": last_close})

    if holding:
        # 已持仓：判断今日收盘是否触发卖出（止损 > 止盈 > 策略卖出），T+1 开盘成交
        entry_price = next((s["price"] for s in reversed(signals) if s["type"] == "buy"), None)
        ret = (float(last["close"]) / entry_price - 1.0) if entry_price else 0.0
        sell_reason = None
        stop_loss = params.get("stop_loss")
        take_profit = params.get("take_profit")
        if stop_loss is not None and ret <= stop_loss:
            sell_reason = f"止损（收益 {ret:.2%}）"
        elif take_profit is not None and ret >= take_profit:
            sell_reason = f"止盈（收益 {ret:.2%}）"
        else:
            try:
                if strategy.check_sell(df, n - 1):
                    sell_reason = strategy._sell_reason() or "卖出信号"
            except Exception:
                sell_reason = None
        if sell_reason:
            r.update({"action": "sell", "reason": sell_reason + "，下一交易日开盘卖出"})
        else:
            r.update({"action": "hold", "reason": "已持有，暂无卖出信号"})
        return r

    try:
        buy = bool(strategy.check_buy(df, n - 1))  # 今日收盘是否触发买入
    except Exception:
        buy = False

    if buy:
        reason = (strategy._buy_reason() or "买入信号") + "，下一交易日开盘买入"
        r.update({"action": "buy", "reason": reason})
    else:
        r.update({"action": "none", "reason": "暂无买入信号"})
    return r


def main():
    targets = [t for t in config.load_targets() if t.get("favorite")]
    results = []
    for t in targets:
        try:
            results.append(analyze_target(t))
        except Exception as exc:  # noqa: BLE001 - 单个标的失败不影响整体
            results.append({
                "code": t.get("code"), "name": t.get("name", t.get("code")),
                "type": t.get("type", "etf"), "strategy": t.get("strategy", ""),
                "strategy_label": "",
                "action": "error", "reason": f"分析失败：{exc}",
            })

    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "favorite_count": len(targets),
        "buy_count": sum(1 for r in results if r.get("action") == "buy"),
        "sell_count": sum(1 for r in results if r.get("action") == "sell"),
        "results": results,
    }
    config.atomic_write_json(config.OUTPUT_DIR / "scan.json", payload)

    print(f"扫描完成：{len(targets)} 个自选，{payload['buy_count']} 个建议买入，{payload['sell_count']} 个建议卖出")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
