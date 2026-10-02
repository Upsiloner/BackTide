# -*- coding: utf-8 -*-
"""回测主入口：拉数据 -> 算指标 -> 生成信号 -> 回测 -> 写出 JSON。

用法：
    python main.py [--code CODE] [--strategy NAME] [--force]
策略默认取标的配置（config.TARGETS 中该标的的 strategy），
也可经 --strategy 覆盖；前端"重新计算"会把策略/参数写入 config_override.json。
"""

import argparse
import json
import math
import sys

import pandas as pd

import config
from backtest import run_backtest
from fetch_data import fetch_daily
from strategy import STRATEGY_REGISTRY


def _num(v):
    """序列化为 JSON 安全数字（NaN/Inf -> None）。"""
    if v is None:
        return None
    try:
        fv = float(v)
        if fv != fv or fv in (float("inf"), float("-inf")):
            return None
        return round(fv, 4)
    except (TypeError, ValueError):
        return None


def _sanitize(obj):
    """递归把结构中的非有限浮点数（NaN/Inf）替换为 None，保证 json.dump(allow_nan=False) 不抛错。"""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize(v) for v in obj]
    return obj


def write_outputs(target, strategy, strat_cfg, df, signals, equity_data, stats, trades):
    """写出 kline / signals / equity / trades 四个 JSON。"""
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    spec = strategy.indicator_spec()
    indicator_keys = [x["key"] for x in spec["lines"]]
    if spec["oscillator"]:
        indicator_keys.append(spec["oscillator"]["key"])

    kline = {
        "code": target["code"],
        "name": target.get("name", target["code"]),
        "type": target.get("type", "etf"),
        "strategy": strategy.name,
        "strategy_label": strategy.label,
        "params": strat_cfg,
        "lines": spec["lines"],
        "oscillator": spec["oscillator"],
        "data": [],
    }
    for _, r in df.iterrows():
        item = {
            "date": str(r["date"].date()),
            "open": _num(r["open"]), "close": _num(r["close"]),
            "high": _num(r["high"]), "low": _num(r["low"]),
            "volume": int(r["volume"]) if pd.notna(r.get("volume")) else 0,
        }
        for key in indicator_keys:
            item[key] = _num(r.get(key))
        kline["data"].append(item)

    payloads = {
        "kline.json": kline,
        "signals.json": {"signals": signals},
        "equity.json": {"data": equity_data, "stats": stats},
        "trades.json": {"trades": trades},
    }
    for filename, payload in payloads.items():
        with open(config.OUTPUT_DIR / filename, "w", encoding="utf-8") as f:
            json.dump(_sanitize(payload), f, ensure_ascii=False, indent=2, allow_nan=False)
        print(f"      写入 {filename}")


def main():
    parser = argparse.ArgumentParser(description="股票/ETF日线策略回测")
    parser.add_argument("--force", action="store_true", help="强制刷新数据缓存")
    parser.add_argument("--code", "--etf", dest="code", default=config.DEFAULT_TARGET, help="标的代码")
    parser.add_argument("--strategy", default=None, help="策略名（默认取标的配置）")
    args = parser.parse_args()

    override = config.load_override()
    target = config.get_target(args.code)
    if target is None:
        target = {"code": args.code, "name": args.code, "type": "stock"}

    ttype = target.get("type", "etf")
    strategy_name = args.strategy or config.resolve_strategy_name(target, override)
    strat_cls = STRATEGY_REGISTRY.get(strategy_name)
    if strat_cls is None:
        print(f"错误：未知策略 {strategy_name}，可用：{', '.join(STRATEGY_REGISTRY)}", file=sys.stderr)
        return 1
    strat_cfg = config.merge_params(strat_cls.default_params, target, override)

    bt_cfg = config.resolve_backtest(target)
    bt_cfg["stamp_tax"] = config.TYPE_CONFIG.get(ttype, {}).get("stamp_tax", 0.0)

    try:
        print(f"[1/5] 获取 {args.code} {target.get('name', '')} 日线数据 ...")
        df = fetch_daily(
            target, config.DATA_CONFIG["start_date"], config.DATA_CONFIG["end_date"],
            force_refresh=args.force,
        )
        print(f"      共 {len(df)} 个交易日：{df['date'].iloc[0].date()} ~ {df['date'].iloc[-1].date()}")

        print(f"[2/5] 计算指标（策略：{strat_cls.label}）...")
        strategy = strat_cls(strat_cfg)
        df = strategy.prepare(df)

        print("[3/5] 生成交易信号 ...")
        signals = strategy.generate_signals(df)
        print(f"      生成 {len(signals)} 条信号")

        print("[4/5] 回测 ...")
        trades, equity_data, final_signals, stats = run_backtest(df, signals, bt_cfg)
        print(f"      共 {stats['trade_count']} 笔交易，总收益 {stats['total_return']:.2%}")
        if stats.get("skipped_buys"):
            print(f"      警告：{stats['skipped_buys']} 次买入因资金不足一手被跳过（可调大初始资金）")

        print("[5/5] 写出 JSON ...")
        write_outputs(target, strategy, strat_cfg, df, final_signals, equity_data, stats, trades)
        print("完成！")
        return 0
    except Exception as exc:  # noqa: BLE001 - 顶层兜底，保证错误信息返回前端
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
