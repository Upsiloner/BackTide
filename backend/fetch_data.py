# -*- coding: utf-8 -*-
"""数据获取：优先本地缓存，必要时调用 akshare 拉取日线数据。

数据源（东财接口在某些网络不可达时自动降级）：
- ETF  : 东方财富 fund_etf_hist_em -> 新浪 fund_etf_hist_sina
- 股票 : 东方财富 stock_zh_a_hist -> 腾讯 stock_zh_a_hist_tx -> 新浪 stock_zh_a_daily
"""

import json
import os
import time
from datetime import datetime, timedelta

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
    """清洗数据：重命名、验证 OHLC、剔除无效 bar 并按日期升序。

    兼容东财（中文列）与新浪/腾讯（英文列）等返回格式。
    """
    df = df.rename(columns=COLUMN_MAP)
    required = ["date", "open", "close", "high", "low"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"行情缺少必需字段：{', '.join(missing)}")
    keep = [c for c in [*required, "volume"] if c in df.columns]
    df = df[keep].copy()
    df["date"] = pd.to_datetime(df["date"])
    for col in ["open", "close", "high", "low"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=required)
    df = df.sort_values("date").drop_duplicates("date").reset_index(drop=True)
    invalid = (
        (df["open"] <= 0) | (df["close"] <= 0) |
        (df["high"] < df[["open", "close", "low"]].max(axis=1)) |
        (df["low"] > df[["open", "close", "high"]].min(axis=1))
    )
    df = df.loc[~invalid].reset_index(drop=True)
    if "volume" in df.columns:
        df["volume"] = pd.to_numeric(df["volume"], errors="coerce")
    return df


def _read_cache(cache_path):
    df = pd.read_csv(cache_path, parse_dates=["date"])
    try:
        df.attrs.update(json.loads(cache_path.with_suffix(".meta.json").read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        pass
    return df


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
        raise RuntimeError("当前 akshare 版本不支持复权参数，请升级后重试")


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
        raise RuntimeError("当前 akshare 版本不支持复权参数，请升级后重试")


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


def _fetch_with_proxy_fallback(fn, ak, code, start_date, end_date):
    """调用单个数据源；失败时（常见为系统代理把国内财经接口转发到境外节点导致连接失败）
    设置 no_proxy 绕过代理直连重试一次，再失败则原样抛出。"""
    try:
        return fn(ak, code, start_date, end_date)
    except Exception:
        # 国内行情接口（东财/腾讯/新浪）走境外代理会被拒，尝试直连
        os.environ["no_proxy"] = "*"
        os.environ["NO_PROXY"] = "*"
        return fn(ak, code, start_date, end_date)


# 各类型的（名称, 抓取函数）序列，按顺序尝试
_SOURCES = {
    "etf": [("东方财富", _fetch_etf_em), ("新浪", _fetch_etf_sina)],
    "stock": [("东方财富", _fetch_stock_em), ("腾讯", _fetch_stock_tx), ("新浪", _fetch_stock_sina)],
}


# ---------------------------------------------------------------------------
# 数据时效：扫描仅使用数据源已发布的正式日线
# ---------------------------------------------------------------------------
class DataNotReadyError(RuntimeError):
    """当日行情数据尚未由数据源发布（require_today=True 时仍缺最新交易日数据）。"""


_MARKET_CLOSE_HOUR = 15  # A股收盘时间（15:00）：此小时之前当日收盘价尚未定型


def _expected_latest_trading_day():
    """返回最新"已收盘"的 A 股交易日；无日历时回退到工作日近似。

    当日 15:00 前尚未收盘，今日收盘价未定型，此时回退到上一交易日，
    避免把盘中实时价误当作"当日收盘"参与扫描/回测。
    """
    today = datetime.now().date()
    cal_path = config.CACHE_DIR / "trade_calendar.json"
    try:
        dates = json.loads(cal_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        dates = []
    if not isinstance(dates, list) or not dates:
        # 无交易日历时只能做工作日近似；节假日准确性无法保证，因此扫描仍展示数据日期。
        candidate = today
        if datetime.now().hour < _MARKET_CLOSE_HOUR:
            candidate -= timedelta(days=1)
        while candidate.weekday() >= 5:
            candidate -= timedelta(days=1)
        return candidate

    trading_days = sorted(str(d) for d in dates)
    today_str = today.isoformat()
    prev = None
    for d in trading_days:
        if d > today_str:
            break
        prev = d
    if prev is None:
        return today

    # 当日未收盘（15:00 前）：最新"已收盘"交易日回退到上一交易日
    if prev == today_str and datetime.now().hour < _MARKET_CLOSE_HOUR:
        idx = trading_days.index(prev)
        if idx == 0:
            return today
        prev = trading_days[idx - 1]

    try:
        return datetime.strptime(prev, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return today


def _require_latest_trading_day(df, code):
    """require_today 场景：确认数据已含最新交易日，否则报错，避免用缺当日的数据出扫描结果。"""
    data_date = df["date"].max().date()
    expected = _expected_latest_trading_day()
    if data_date >= expected:
        return
    print(
        f"      警告：{code} 当日数据尚未发布：最新数据 {data_date}，"
        f"早于最新交易日 {expected}（数据源可能尚未更新）"
    )
    raise DataNotReadyError(
        f"当日数据尚未发布：最新数据 {data_date}，早于最新交易日 {expected}"
    )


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
            return last_date.date() >= _expected_latest_trading_day()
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
    source_label = "未知"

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
                raw = _fetch_with_proxy_fallback(fn, ak, code, start_date, end_date)
                if raw is None or (hasattr(raw, "empty") and raw.empty):
                    errors.append(f"{label}: 返回空数据")
                    continue
                df = _clean(raw)
                source_label = label
                break
            except Exception as exc:
                errors.append(f"{label}: {exc}")

    if df is not None and not df.empty:
        # 各源返回起始日期不同，统一按起始日期过滤
        start = pd.to_datetime(start_date)
        df = df[df["date"] >= start].reset_index(drop=True)
        if df.empty:
            detail = f"{source_label} 未返回 {start_date} 之后的有效数据"
            if cache_path.exists():
                cached = _read_cache(cache_path)
                if require_today:
                    _require_latest_trading_day(cached, code)
                return cached
            raise RuntimeError(detail)

        # 实时报价没有可靠的收盘终态标记，不能合成为正式日线。
        if require_today:
            _require_latest_trading_day(df, code)

        # 记录数据源和复权口径，避免把不同口径的缓存当成可互换数据。
        adjustment = (
            "未复权" if ttype == "etf" and source_label == "新浪" else
            "前复权" if source_label in ("东方财富", "腾讯", "新浪") else "未确认"
        )
        df.attrs.update({
            "data_source": source_label,
            "adjustment": adjustment,
            "fetched_at": datetime.now().isoformat(timespec="seconds"),
        })
        df.to_csv(cache_path, index=False)
        config.atomic_write_json(cache_path.with_suffix(".meta.json"), df.attrs)
        return df

    # 所有源都失败：回退缓存，保证离线可跑
    if cache_path.exists():
        print(f"      数据源均失败（{'；'.join(errors)}），回退本地缓存")
        cached = _read_cache(cache_path)
        if require_today:
            _require_latest_trading_day(cached, code)
        return cached

    detail = "；".join(errors) or "未知原因"
    raise RuntimeError(f"获取 {code} 数据失败且无本地缓存。详情：{detail}")
