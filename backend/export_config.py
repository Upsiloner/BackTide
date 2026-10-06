# -*- coding: utf-8 -*-
"""输出前端 /api/config 所需的配置 JSON（单一数据源，消除前后端配置重复）。

被 Vite 插件 spawn 调用，stdout 输出一个 JSON 对象：
    {targets, strategies, default_target, default_strategy, backtest}
"""

import json

import config
from strategy import STRATEGY_REGISTRY


def build_config():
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
        "targets": config.load_targets(),
        "default_targets": config.DEFAULT_TARGETS,
        "strategies": strategies,
        "default_target": config.DEFAULT_TARGET,
        "default_strategy": config.DEFAULT_STRATEGY,
        "backtest": config.BACKTEST_CONFIG,
    }


def main():
    print(json.dumps(build_config(), ensure_ascii=False))


if __name__ == "__main__":
    main()
