# -*- coding: utf-8 -*-
"""集中配置：标的池、策略映射、回测参数、数据参数与参数覆盖。

标的与策略"一一对应"：每个标的的 strategy 字段指定其默认策略；前端可临时覆盖。
临时覆盖按标的隔离，格式：
    {"targets": {"510880": {"strategy": "trend_filter", "params": {...}}}}
"""

import json
import os
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CACHE_DIR = BASE_DIR / "cache"
OUTPUT_DIR = BASE_DIR / "output"
OVERRIDE_PATH = BASE_DIR / "config_override.json"
TARGETS_PATH = BASE_DIR / "targets.json"   # 用户可编辑的标的列表（含策略/参数/资金）

# ---------------------------------------------------------------------------
# 出厂默认标的池（首次运行的种子）：type 为 etf / stock；strategy 指定默认策略；
# params 可覆盖策略参数。真正的当前标的以 targets.json 为准（前端可增删改），
# 两处不同是正常的：这里只用于首次初始化 targets.json 与「恢复默认」。
# ---------------------------------------------------------------------------
DEFAULT_TARGETS = [
    {"code": "510880", "name": "华泰柏瑞红利ETF", "type": "etf", "strategy": "boll_revert"},
    {"code": "515180", "name": "易方达红利ETF", "type": "etf", "strategy": "boll_revert"},
    {"code": "513530", "name": "港股通红利ETF", "type": "etf", "strategy": "trend_filter"},
    {"code": "600519", "name": "贵州茅台", "type": "stock", "strategy": "trend_filter", "initial_capital": 200000},
    {"code": "601318", "name": "中国平安", "type": "stock", "strategy": "rsi_revert"},
    {"code": "000858", "name": "五粮液", "type": "stock", "strategy": "dual_ma"},
    {"code": "300750", "name": "宁德时代", "type": "stock", "strategy": "donchian"},
]
DEFAULT_TARGET = "510880"
DEFAULT_STRATEGY = "dual_ma"

# 各类型标的的交易规则差异
TYPE_CONFIG = {
    "etf": {"stamp_tax": 0.0},       # ETF 免印花税
    "stock": {"stamp_tax": 0.0005},  # A股卖出印花税 0.05%
}

# ---------------------------------------------------------------------------
# 回测参数（stamp_tax 按标的类型覆盖，见 main.py）
# ---------------------------------------------------------------------------
BACKTEST_CONFIG = {
    "initial_capital": 40000,      # 初始资金
    "commission_rate": 0.000075,   # 佣金万 0.75
    "min_commission": 5,           # 每笔最低佣金按 5 元估算；实际费率请按券商调整
    "slippage": 0.001,             # 滑点 0.1%
    "risk_free_rate": 0.02,        # 无风险利率（年化，用于夏普）
    "max_position": 0.95,          # 最大仓位占比
}

# ---------------------------------------------------------------------------
# 数据获取参数
# ---------------------------------------------------------------------------
DATA_CONFIG = {
    "start_date": "20180101",  # akshare 要求 YYYYMMDD
    "end_date": "20500101",
    "cache_ttl_hours": 12,     # 日线缓存有效期（小时），超时重新拉取
}


def load_override(code=None):
    """读取指定标的的临时覆盖，避免不同标的共用一组参数。"""
    if not OVERRIDE_PATH.exists():
        return {}
    try:
        with open(OVERRIDE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        targets = data.get("targets")
        if not isinstance(targets, dict):
            # 旧格式没有标的身份，无法安全归属，避免重启时串用。
            return {}
        value = targets.get(str(code), {}) if code is not None else {}
        return value if isinstance(value, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def load_targets():
    """读取用户可编辑的标的列表（targets.json），首次运行用出厂默认值初始化。

    targets.json 是当前标的的唯一事实来源；DEFAULT_TARGETS 仅为出厂种子，
    仅在 targets.json 不存在时用于初始化（「恢复默认」= 回到 DEFAULT_TARGETS）。
    """
    if not TARGETS_PATH.exists():
        save_targets(DEFAULT_TARGETS)
    try:
        data = json.loads(TARGETS_PATH.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
    except (json.JSONDecodeError, OSError):
        pass
    return list(DEFAULT_TARGETS)


def save_targets(targets):
    """把标的列表写回 targets.json（由前端配置页 / 插件调用）。"""
    atomic_write_json(TARGETS_PATH, targets)


def atomic_write_text(path, text):
    """原子写文本文件：先写临时文件再 rename，避免并发读时读到半截内容。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_json(path, obj):
    """原子写 JSON 文件（统一缩进与 NaN 处理）。"""
    atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False))


def get_target(code):
    """按代码查标的，未配置时返回 None。"""
    return next((t for t in load_targets() if t["code"] == code), None)


def default_target_code():
    """默认分析标的与前端首次显示的自选顺序一致。"""
    targets = load_targets()
    favorites = [t for t in targets if t.get("favorite")]
    pool = favorites or targets
    return (pool[0].get("code") if pool else None) or DEFAULT_TARGET


def resolve_strategy_name(target, override):
    """策略名解析：override.strategy > target.strategy > DEFAULT_STRATEGY。"""
    return override.get("strategy") or (target.get("strategy") if target else None) or DEFAULT_STRATEGY


def merge_params(strategy_default, target, override):
    """参数优先级：override.params > target.params > strategy.default_params。"""
    params = dict(strategy_default or {})
    if target and target.get("params"):
        params.update(target["params"])
    if override.get("params"):
        params.update(override["params"])
    return params


def resolve_backtest(target=None):
    """回测参数：全局默认，叠加标的级 initial_capital 覆盖。"""
    cfg = dict(BACKTEST_CONFIG)
    if target and target.get("initial_capital"):
        cfg["initial_capital"] = float(target["initial_capital"])
    return cfg


def resolve_target_params(target, strategy_name, override):
    """解析当前策略参数，忽略不属于该策略的旧参数。"""
    from strategy import STRATEGY_REGISTRY

    defaults = STRATEGY_REGISTRY[strategy_name].default_params
    merged = dict(defaults)
    if target and target.get("strategy") == strategy_name and target.get("params"):
        merged.update({k: v for k, v in target["params"].items() if k in defaults})
    if override.get("params"):
        merged.update({k: v for k, v in override["params"].items() if k in defaults})
    return merged
