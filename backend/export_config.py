# -*- coding: utf-8 -*-
"""输出前端 /api/config 所需的配置 JSON（单一数据源，消除前后端配置重复）。

被 Vite 插件 spawn 调用，stdout 输出一个 JSON 对象：
    {targets, strategies, default_target, default_strategy, backtest}
"""

import json

import config
from strategy import STRATEGY_REGISTRY


def _trade_calendar():
    """A 股交易日历（用于前端计算下一交易日）。返回日期字符串升序列表；失败返回空列表。"""
    cache_path = config.CACHE_DIR / "trade_calendar.json"
    try:
        import akshare as ak
        df = ak.tool_trade_date_hist_sina()
        dates = sorted(str(d) for d in df["trade_date"])
        dates = [d for d in dates if d >= "2018-01-01"]
        config.atomic_write_text(cache_path, json.dumps(dates, ensure_ascii=False))
        return dates
    except Exception:
        if cache_path.exists():
            try:
                return json.loads(cache_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return []


def build_config():
    targets = config.load_targets()
    default_target = config.default_target_code()
    strategies = []
    for name, cls in STRATEGY_REGISTRY.items():
        strategies.append({
            "name": name,
            "label": cls.label,
            "desc": getattr(cls, "desc", ""),
            "default_params": cls.default_params,
            "param_schema": cls.param_schema,
        })
    return {
        "targets": targets,
        "default_targets": config.DEFAULT_TARGETS,
        "strategies": strategies,
        "default_target": default_target,
        "default_strategy": config.DEFAULT_STRATEGY,
        "backtest": config.BACKTEST_CONFIG,
        "type_config": config.TYPE_CONFIG,
        "trade_calendar": _trade_calendar(),
    }


def main():
    print(json.dumps(build_config(), ensure_ascii=False))


if __name__ == "__main__":
    main()
