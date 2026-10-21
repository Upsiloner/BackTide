# -*- coding: utf-8 -*-
"""策略层：Strategy 基类 + 内置策略库（覆盖趋势 / 突破 / 均值回归）。

约定：
- 信号在 T 日收盘后计算，T+1 日开盘价成交（不做空、不加杠杆）。
- 子类只需实现 prepare / check_buy / check_sell，并声明 label / default_params /
  param_schema / indicator_spec；generate_signals 由基类统一提供。
"""

import pandas as pd

from indicators import add_ma, add_rsi, add_boll, add_donchian


def _golden_cross(df, i, col_a, col_b):
    """col_a 上穿 col_b（金叉）。"""
    if i < 1:
        return False
    p, c = df.iloc[i - 1], df.iloc[i]
    if pd.isna(p[col_a]) or pd.isna(p[col_b]) or pd.isna(c[col_a]) or pd.isna(c[col_b]):
        return False
    return bool(p[col_a] <= p[col_b] and c[col_a] > c[col_b])


def _death_cross(df, i, col_a, col_b):
    """col_a 下穿 col_b（死叉）。"""
    if i < 1:
        return False
    p, c = df.iloc[i - 1], df.iloc[i]
    if pd.isna(p[col_a]) or pd.isna(p[col_b]) or pd.isna(c[col_a]) or pd.isna(c[col_b]):
        return False
    return bool(p[col_a] >= p[col_b] and c[col_a] < c[col_b])


class Strategy:
    """策略基类。

    param_schema 供前端动态渲染参数表单：{key, label, min, max, step, precision}。
    indicator_spec 描述 K 线叠加指标：{lines:[{key,label}], oscillator:{key,label,min,max}|None}。
    """

    name = "base"
    label = "基类"
    default_params = {}
    param_schema = []

    def __init__(self, cfg):
        self.cfg = cfg
        for item in self.param_schema:
            key = item["key"]
            if key not in cfg:
                raise ValueError(f"策略参数缺失：{key}")
            value = float(cfg[key])
            if value < item["min"] or value > item["max"]:
                raise ValueError(f"策略参数 {key} 超出允许范围 {item['min']}–{item['max']}")
            cfg[key] = int(value) if item.get("precision", 0) == 0 else value
        if "ma_short" in cfg and "ma_long" in cfg and cfg["ma_short"] >= cfg["ma_long"]:
            raise ValueError("短均线周期必须小于长均线周期")
        if "ma_trend" in cfg and "ma_long" in cfg and cfg["ma_long"] >= cfg["ma_trend"]:
            raise ValueError("趋势均线周期必须大于长均线周期")
        if "oversold" in cfg and "overbought" in cfg and cfg["oversold"] >= cfg["overbought"]:
            raise ValueError("RSI 超卖线必须低于超买线")

    def prepare(self, df):
        """预处理：添加策略所需指标。"""
        return df

    def check_buy(self, df, i):
        """第 i 日是否满足买入条件（不含持仓判断）。"""
        return False

    def check_sell(self, df, i):
        """第 i 日是否满足策略卖出条件（不含止损止盈）。"""
        return False

    def indicator_spec(self):
        return {"lines": [], "oscillator": None}

    def _buy_reason(self):
        return "买入信号"

    def _sell_reason(self):
        return "卖出信号"

    def generate_signals(self, df):
        """生成完整买卖信号。T 日收盘判断，T+1 开盘成交；止损 > 止盈 > 策略卖出。"""
        df = df.reset_index(drop=True)
        n = len(df)
        signals = []
        position = False
        entry_price = None
        stop_loss = self.cfg.get("stop_loss")
        take_profit = self.cfg.get("take_profit")

        for i in range(n - 1):  # 最后一天无法 T+1 成交，跳过
            cur = df.iloc[i]
            nxt = df.iloc[i + 1]
            cur_date = str(cur["date"].date())
            exec_date = str(nxt["date"].date())

            if not position:
                if self.check_buy(df, i):
                    price = float(nxt["open"])           # T+1 开盘价（不含滑点）
                    signals.append({
                        "date": cur_date,
                        "exec_date": exec_date,
                        "type": "buy",
                        "price": price,
                        "reason": self._buy_reason(),
                    })
                    position = True
                    entry_price = price
            else:
                ret = float(cur["close"]) / entry_price - 1.0 if entry_price else 0.0
                reason = None
                if stop_loss is not None and ret <= stop_loss:      # 优先级 1：止损
                    reason = f"止损（收益 {ret:.2%}）"
                elif take_profit is not None and ret >= take_profit:  # 优先级 2：止盈
                    reason = f"止盈（收益 {ret:.2%}）"
                elif self.check_sell(df, i):                        # 优先级 3：策略卖出
                    reason = self._sell_reason()
                if reason:
                    price = float(nxt["open"])           # T+1 开盘价（不含滑点）
                    signals.append({
                        "date": cur_date,
                        "exec_date": exec_date,
                        "type": "sell",
                        "price": price,
                        "reason": reason,
                    })
                    position = False
        return signals


class DualMAStrategy(Strategy):
    """双均线金叉买入、死叉卖出，配合 RSI 过滤与止损止盈（适合温和趋势）。"""

    name = "dual_ma"
    label = "双均线（趋势）"
    desc = "适合温和趋势行情"
    default_params = {
        "ma_short": 5, "ma_long": 20,
        "rsi_period": 14, "rsi_overbought": 70,
        "stop_loss": -0.08, "take_profit": 0.20,
    }
    param_schema = [
        {"key": "ma_short", "label": "短均线", "min": 2, "max": 120, "step": 1, "precision": 0},
        {"key": "ma_long", "label": "长均线", "min": 5, "max": 250, "step": 1, "precision": 0},
        {"key": "rsi_period", "label": "RSI周期", "min": 2, "max": 60, "step": 1, "precision": 0},
        {"key": "rsi_overbought", "label": "RSI超买", "min": 50, "max": 100, "step": 1, "precision": 0},
        {"key": "stop_loss", "label": "止损", "min": -0.5, "max": 0, "step": 0.01, "precision": 2},
        {"key": "take_profit", "label": "止盈", "min": 0, "max": 2, "step": 0.01, "precision": 2},
    ]

    def prepare(self, df):
        df = add_ma(df, [self.cfg["ma_short"], self.cfg["ma_long"]])
        return add_rsi(df, self.cfg["rsi_period"])

    def check_buy(self, df, i):
        if not _golden_cross(df, i, f"ma{self.cfg['ma_short']}", f"ma{self.cfg['ma_long']}"):
            return False
        rsi = df.iloc[i].get("rsi")
        return pd.notna(rsi) and rsi < self.cfg["rsi_overbought"]

    def check_sell(self, df, i):
        return _death_cross(df, i, f"ma{self.cfg['ma_short']}", f"ma{self.cfg['ma_long']}")

    def indicator_spec(self):
        s, l = self.cfg["ma_short"], self.cfg["ma_long"]
        return {
            "lines": [{"key": f"ma{s}", "label": f"MA{s}"}, {"key": f"ma{l}", "label": f"MA{l}"}],
            "oscillator": {"key": "rsi", "label": "RSI", "min": 0, "max": 100},
        }

    def _buy_reason(self):
        s, l = self.cfg["ma_short"], self.cfg["ma_long"]
        return f"MA{s} 上穿 MA{l} 且 RSI<{self.cfg['rsi_overbought']}"

    def _sell_reason(self):
        s, l = self.cfg["ma_short"], self.cfg["ma_long"]
        return f"MA{s} 下穿 MA{l}"


class TrendFilterStrategy(Strategy):
    """双均线 + 长期趋势过滤：仅在 close > MA(趋势) 时做多（适合长期向上趋势）。"""

    name = "trend_filter"
    label = "趋势过滤双均线"
    desc = "适合长期向上趋势（顺势而为）"
    default_params = {
        "ma_short": 10, "ma_long": 60, "ma_trend": 200,
        "rsi_period": 14, "rsi_overbought": 70,
        "stop_loss": -0.08, "take_profit": 0.25,
    }
    param_schema = [
        {"key": "ma_short", "label": "短均线", "min": 2, "max": 120, "step": 1, "precision": 0},
        {"key": "ma_long", "label": "长均线", "min": 5, "max": 250, "step": 1, "precision": 0},
        {"key": "ma_trend", "label": "趋势均线", "min": 50, "max": 400, "step": 10, "precision": 0},
        {"key": "rsi_period", "label": "RSI周期", "min": 2, "max": 60, "step": 1, "precision": 0},
        {"key": "rsi_overbought", "label": "RSI超买", "min": 50, "max": 100, "step": 1, "precision": 0},
        {"key": "stop_loss", "label": "止损", "min": -0.5, "max": 0, "step": 0.01, "precision": 2},
        {"key": "take_profit", "label": "止盈", "min": 0, "max": 2, "step": 0.01, "precision": 2},
    ]

    def prepare(self, df):
        df = add_ma(df, [self.cfg["ma_short"], self.cfg["ma_long"], self.cfg["ma_trend"]])
        return add_rsi(df, self.cfg["rsi_period"])

    def check_buy(self, df, i):
        if not _golden_cross(df, i, f"ma{self.cfg['ma_short']}", f"ma{self.cfg['ma_long']}"):
            return False
        cur = df.iloc[i]
        trend = cur.get(f"ma{self.cfg['ma_trend']}")
        if pd.isna(trend) or cur["close"] <= trend:
            return False
        rsi = cur.get("rsi")
        return pd.notna(rsi) and rsi < self.cfg["rsi_overbought"]

    def check_sell(self, df, i):
        if _death_cross(df, i, f"ma{self.cfg['ma_short']}", f"ma{self.cfg['ma_long']}"):
            return True
        cur = df.iloc[i]
        trend = cur.get(f"ma{self.cfg['ma_trend']}")
        return pd.notna(trend) and cur["close"] < trend

    def indicator_spec(self):
        s, l, t = self.cfg["ma_short"], self.cfg["ma_long"], self.cfg["ma_trend"]
        return {
            "lines": [
                {"key": f"ma{s}", "label": f"MA{s}"},
                {"key": f"ma{l}", "label": f"MA{l}"},
                {"key": f"ma{t}", "label": f"MA{t}"},
            ],
            "oscillator": {"key": "rsi", "label": "RSI", "min": 0, "max": 100},
        }

    def _buy_reason(self):
        return f"MA{self.cfg['ma_short']} 上穿 MA{self.cfg['ma_long']} 且收盘>MA{self.cfg['ma_trend']}"

    def _sell_reason(self):
        return f"MA{self.cfg['ma_short']} 下穿 MA{self.cfg['ma_long']} 或收盘<MA{self.cfg['ma_trend']}"


class DonchianStrategy(Strategy):
    """唐奇安通道突破：突破 N 日高点买入、跌破 N 日低点卖出（适合高波动/强势突破）。"""

    name = "donchian"
    label = "唐奇安通道突破"
    desc = "适合高波动 / 强势突破个股"
    default_params = {"period": 20, "stop_loss": -0.08, "take_profit": 0.30}
    param_schema = [
        {"key": "period", "label": "通道周期", "min": 5, "max": 120, "step": 1, "precision": 0},
        {"key": "stop_loss", "label": "止损", "min": -0.5, "max": 0, "step": 0.01, "precision": 2},
        {"key": "take_profit", "label": "止盈", "min": 0, "max": 2, "step": 0.01, "precision": 2},
    ]

    def prepare(self, df):
        return add_donchian(df, self.cfg["period"])

    def check_buy(self, df, i):
        if i < 1:
            return False
        p, c = df.iloc[i - 1], df.iloc[i]
        if pd.isna(p["don_upper"]) or pd.isna(c["don_upper"]):
            return False
        return bool(p["close"] <= p["don_upper"] and c["close"] > c["don_upper"])

    def check_sell(self, df, i):
        if i < 1:
            return False
        p, c = df.iloc[i - 1], df.iloc[i]
        if pd.isna(p["don_lower"]) or pd.isna(c["don_lower"]):
            return False
        return bool(p["close"] >= p["don_lower"] and c["close"] < c["don_lower"])

    def indicator_spec(self):
        return {
            "lines": [
                {"key": "don_upper", "label": "上轨"},
                {"key": "don_mid", "label": "中轨"},
                {"key": "don_lower", "label": "下轨"},
            ],
            "oscillator": None,
        }

    def _buy_reason(self):
        return f"收盘价突破 {self.cfg['period']} 日高点（唐奇安上轨）"

    def _sell_reason(self):
        return f"收盘价跌破 {self.cfg['period']} 日低点（唐奇安下轨）"


class RsiRevertStrategy(Strategy):
    """RSI 均值回归：超卖回升买入、超买回落卖出（适合震荡/低波动）。"""

    name = "rsi_revert"
    label = "RSI 均值回归"
    desc = "适合震荡 / 低波动行情"
    default_params = {
        "rsi_period": 14, "oversold": 30, "overbought": 70,
        "stop_loss": -0.10, "take_profit": 0.15,
    }
    param_schema = [
        {"key": "rsi_period", "label": "RSI周期", "min": 2, "max": 60, "step": 1, "precision": 0},
        {"key": "oversold", "label": "超卖线", "min": 5, "max": 45, "step": 1, "precision": 0},
        {"key": "overbought", "label": "超买线", "min": 55, "max": 95, "step": 1, "precision": 0},
        {"key": "stop_loss", "label": "止损", "min": -0.5, "max": 0, "step": 0.01, "precision": 2},
        {"key": "take_profit", "label": "止盈", "min": 0, "max": 2, "step": 0.01, "precision": 2},
    ]

    def prepare(self, df):
        return add_rsi(df, self.cfg["rsi_period"])

    def check_buy(self, df, i):
        if i < 1:
            return False
        p, c = df.iloc[i - 1], df.iloc[i]
        if pd.isna(p["rsi"]) or pd.isna(c["rsi"]):
            return False
        return bool(p["rsi"] <= self.cfg["oversold"] and c["rsi"] > self.cfg["oversold"])

    def check_sell(self, df, i):
        if i < 1:
            return False
        p, c = df.iloc[i - 1], df.iloc[i]
        if pd.isna(p["rsi"]) or pd.isna(c["rsi"]):
            return False
        return bool(p["rsi"] >= self.cfg["overbought"] and c["rsi"] < self.cfg["overbought"])

    def indicator_spec(self):
        return {"lines": [], "oscillator": {"key": "rsi", "label": "RSI", "min": 0, "max": 100}}

    def _buy_reason(self):
        return f"RSI 从超卖区({self.cfg['oversold']})回升"

    def _sell_reason(self):
        return f"RSI 从超买区({self.cfg['overbought']})回落"


class BollRevertStrategy(Strategy):
    """布林带均值回归：下轨回升买入、上轨回落卖出（适合区间震荡）。"""

    name = "boll_revert"
    label = "布林带均值回归"
    desc = "适合区间震荡行情"
    default_params = {"period": 20, "num_std": 2.0, "stop_loss": -0.10, "take_profit": 0.15}
    param_schema = [
        {"key": "period", "label": "布林周期", "min": 5, "max": 120, "step": 1, "precision": 0},
        {"key": "num_std", "label": "标准差倍数", "min": 1.0, "max": 4.0, "step": 0.1, "precision": 1},
        {"key": "stop_loss", "label": "止损", "min": -0.5, "max": 0, "step": 0.01, "precision": 2},
        {"key": "take_profit", "label": "止盈", "min": 0, "max": 2, "step": 0.01, "precision": 2},
    ]

    def prepare(self, df):
        return add_boll(df, self.cfg["period"], self.cfg["num_std"])

    def check_buy(self, df, i):
        if i < 1:
            return False
        p, c = df.iloc[i - 1], df.iloc[i]
        if pd.isna(p["boll_lower"]) or pd.isna(c["boll_lower"]):
            return False
        return bool(p["close"] <= p["boll_lower"] and c["close"] > c["boll_lower"])

    def check_sell(self, df, i):
        if i < 1:
            return False
        p, c = df.iloc[i - 1], df.iloc[i]
        if pd.isna(p["boll_upper"]) or pd.isna(c["boll_upper"]):
            return False
        return bool(p["close"] >= p["boll_upper"] and c["close"] < c["boll_upper"])

    def indicator_spec(self):
        return {
            "lines": [
                {"key": "boll_upper", "label": "上轨"},
                {"key": "boll_mid", "label": "中轨"},
                {"key": "boll_lower", "label": "下轨"},
            ],
            "oscillator": None,
        }

    def _buy_reason(self):
        return f"收盘价从布林下轨（{self.cfg['num_std']}σ）回升"

    def _sell_reason(self):
        return f"收盘价从布林上轨（{self.cfg['num_std']}σ）回落"


# 策略注册表
STRATEGY_REGISTRY = {
    DualMAStrategy.name: DualMAStrategy,
    TrendFilterStrategy.name: TrendFilterStrategy,
    DonchianStrategy.name: DonchianStrategy,
    RsiRevertStrategy.name: RsiRevertStrategy,
    BollRevertStrategy.name: BollRevertStrategy,
}
