# -*- coding: utf-8 -*-
"""数据获取：优先本地缓存，必要时调用 akshare 拉取日线数据。

数据源（东财接口在某些网络不可达时自动降级）：
- ETF  : 东方财富 fund_etf_hist_em -> 新浪 fund_etf_hist_sina
- 股票 : 东方财富 stock_zh_a_hist -> 腾讯 stock_zh_a_hist_tx -> 新浪 stock_zh_a_daily
"""

import time
from datetime import datetime

import pandas as pd

import config

# akshare 返回的中文列名 -> 英文列名映射
COLUMN_MAP = {
    "日期": "date",
    "开盘": "open",
    "收盘": "close",
    "最高": "high",
    "最低": "low",
    "成交量": "volume",
    "成交额": "amount",
}


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    """清洗数据：重命名、去停牌日、前值填充、按日期升序。

    兼容东财（中文列）与新浪/腾讯（英文列）等返回格式。
    """
    df = df.rename(columns=COLUMN_MAP)
    keep = [c for c in ["date", "open", "close", "high", "low", "volume"] if c in df.columns]
    df = df[keep].copy()
    df["date"] = pd.to_datetime(df["date"])
    df = df.dropna(subset=["close"])                      # 去掉收盘价缺失的停牌日
    df = df.sort_values("date").drop_duplicates("date").reset_index(drop=True)
    for col in ["open", "high", "low", "volume"]:
        if col in df.columns:
            df[col] = df[col].ffill()                     # 前值填充
    return df


def _read_cache(cache_path):
    return pd.read_csv(cache_path, parse_dates=["date"])


def _market_prefix(code):
    """根据代码判断市场前缀：5/6 开头为沪市(sh)，其余为深市(sz)。"""
    return "sh" if code[:1] in ("5", "6") else "sz"


# ---------------------------------------------------------------------------
# ETF 数据源
# ---------------------------------------------------------------------------
def _fetch_etf_em(ak, code, start_date, end_date):
    try:
        return ak.fund_etf_hist_em(
            symbol=code, period="daily",
            start_date=start_date, end_date=end_date, adjust="qfq",
        )
    except TypeError:
        # 兼容旧版 akshare（无 adjust 参数）
        return ak.fund_etf_hist_em(
            symbol=code, period="daily",
            start_date=start_date, end_date=end_date,
        )


def _fetch_etf_sina(ak, code, start_date, end_date):
    # 新浪返回全历史，外层会按起始日期过滤
    return ak.fund_etf_hist_sina(symbol=_market_prefix(code) + code)


# ---------------------------------------------------------------------------
# 股票数据源
# ---------------------------------------------------------------------------
def _fetch_stock_em(ak, code, start_date, end_date):
    try:
        return ak.stock_zh_a_hist(
            symbol=code, period="daily",
            start_date=start_date, end_date=end_date, adjust="qfq",
        )
    except TypeError:
        return ak.stock_zh_a_hist(
            symbol=code, period="daily",
            start_date=start_date, end_date=end_date,
        )


def _fetch_stock_tx(ak, code, start_date, end_date):
    return ak.stock_zh_a_hist_tx(
        symbol=_market_prefix(code) + code,
        start_date=start_date, end_date=end_date, adjust="qfq",
    )


def _fetch_stock_sina(ak, code, start_date, end_date):
    return ak.stock_zh_a_daily(
        symbol=_market_prefix(code) + code,
        start_date=start_date, end_date=end_date, adjust="qfq",
    )


# 各类型的（名称, 抓取函数）序列，按顺序尝试
_SOURCES = {
    "etf": [("东方财富", _fetch_etf_em), ("新浪", _fetch_etf_sina)],
    "stock": [("东方财富", _fetch_stock_em), ("腾讯", _fetch_stock_tx), ("新浪", _fetch_stock_sina)],
}


def _cache_is_fresh(cache_path, ttl_hours, require_today):
    """缓存是否可用：文件在 TTL 内；require_today 时还要求已包含最新交易日数据。"""
    try:
        age_hours = (time.time() - cache_path.stat().st_mtime) / 3600.0
    except OSError:
        return False
    if age_hours >= ttl_hours:
        return False
    if require_today:
        try:
            last_date = _read_cache(cache_path)["date"].max()
            return last_date.date() >= datetime.now().date()
        except Exception:
            return False
    return True


def fetch_daily(target, start_date, end_date, force_refresh=False, require_today=False):
    """按标的类型获取日线数据，优先缓存；force_refresh 时强制刷新。

    require_today=True（收盘后扫描场景）：缓存需已含最新交易日数据，否则重新拉取。
    返回 DataFrame，含列：date / open / close / high / low / volume。
    """
    code = target["code"]
    ttype = target.get("type", "etf")
    config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = config.CACHE_DIR / f"{code}_daily.csv"

    if not force_refresh and cache_path.exists():
        ttl_hours = float(config.DATA_CONFIG.get("cache_ttl_hours", 12))
        if _cache_is_fresh(cache_path, ttl_hours, require_today):
            print(f"      命中本地缓存 {cache_path.name}")
            return _read_cache(cache_path)
        print(f"      缓存 {cache_path.name} 已过期，重新拉取")

    errors = []
    df = None

    try:
        import akshare as ak
    except ImportError as exc:
        errors.append(f"akshare 未安装: {exc}")
        ak = None

    if ak is not None:
        sources = _SOURCES.get(ttype, _SOURCES["etf"])
        for label, fn in sources:
            try:
                print(f"      从{label}(akshare) 拉取 {code} 数据 ...")
                raw = fn(ak, code, start_date, end_date)
                if raw is None or (hasattr(raw, "empty") and raw.empty):
                    errors.append(f"{label}: 返回空数据")
                    continue
                df = _clean(raw)
                break
            except Exception as exc:
                errors.append(f"{label}: {exc}")

    if df is not None and not df.empty:
        # 各源返回起始日期不同，统一按起始日期过滤
        start = pd.to_datetime(start_date)
        df = df[df["date"] >= start].reset_index(drop=True)
        df.to_csv(cache_path, index=False)
        return df

    # 所有源都失败：回退缓存，保证离线可跑
    if cache_path.exists():
        print(f"      数据源均失败（{'；'.join(errors)}），回退本地缓存")
        return _read_cache(cache_path)

    detail = "；".join(errors) or "未知原因"
    raise RuntimeError(f"获取 {code} 数据失败且无本地缓存。详情：{detail}")
