# -*- coding: utf-8 -*-
"""技术指标计算：均线 MA、相对强弱 RSI、布林带 BOLL、唐奇安通道。"""

import pandas as pd


def add_ma(df: pd.DataFrame, periods) -> pd.DataFrame:
    """为 df 添加若干周期的简单移动平均列 ma<period>。"""
    df = df.copy()
    for p in periods:
        df[f"ma{p}"] = df["close"].rolling(window=p, min_periods=p).mean()
    return df


def add_rsi(df: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    """计算 Wilder RSI，结果存入 rsi 列。"""
    df = df.copy()
    delta = df["close"].diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, float("nan"))
    df["rsi"] = 100.0 - 100.0 / (1.0 + rs)
    # 预热期：前 period 个 RSI 样本不足（Wilder 平滑未收敛），置空避免早期信号失真
    df.iloc[:period, df.columns.get_loc("rsi")] = float("nan")
    return df


def add_boll(df: pd.DataFrame, period: int = 20, num_std: float = 2.0) -> pd.DataFrame:
    """布林带：boll_mid / boll_upper / boll_lower。"""
    df = df.copy()
    mid = df["close"].rolling(window=period, min_periods=period).mean()
    std = df["close"].rolling(window=period, min_periods=period).std()
    df["boll_mid"] = mid
    df["boll_upper"] = mid + num_std * std
    df["boll_lower"] = mid - num_std * std
    return df


def add_donchian(df: pd.DataFrame, period: int = 20) -> pd.DataFrame:
    """唐奇安通道：don_upper / don_lower / don_mid。

    通道取「前 N 日」的最高/最低价（不含当日），即整体 shift(1)：
    这样当日收盘突破的是此前 N 日的高低点；若直接取含当日的 rolling 值，
    则「收盘 > 上轨」恒不成立（上轨含当日最高价 ≥ 当日收盘），信号永远不触发。
    """
    df = df.copy()
    upper = df["high"].rolling(window=period, min_periods=period).max()
    lower = df["low"].rolling(window=period, min_periods=period).min()
    df["don_upper"] = upper.shift(1)
    df["don_lower"] = lower.shift(1)
    df["don_mid"] = (df["don_upper"] + df["don_lower"]) / 2.0
    return df
