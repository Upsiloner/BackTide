# -*- coding: utf-8 -*-
"""自选扫描：对全部自选标的，分析下一交易日是否建议买入。

约定与回测一致：T 日收盘判断，T+1 日开盘成交。
扫描在收盘后运行（取最新交易日收盘数据），判断"当前空仓且今日收盘触发买入"
则给出"建议买入"（下一交易日开盘买入）。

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
        force_refresh=True,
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
        r.update({"action": "hold", "reason": "已持有，无需重复买入"})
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
        "results": results,
    }
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with open(config.OUTPUT_DIR / "scan.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, allow_nan=False)

    print(f"扫描完成：{len(targets)} 个自选，{payload['buy_count']} 个建议买入")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
