# -*- coding: utf-8 -*-
"""批量筛选：比较候选股票/ETF × 内置策略，按开发样本和验证窗口筛选。

用法：
    python screen.py [--top N] [--min-trades K] [--min-years Y] [--min-oos R]
                     [--oos] [--walk-forward] [--refresh]

说明：
    - 数据优先走本地缓存（backend/cache/*_daily.csv），未缓存则拉取；--refresh 强制刷新。
    - 留出最后一年，仅报告表现，不参与策略排名和筛选。
    - 倒数第 3 至第 1 年为验证窗口，之前为开发样本；指标使用完整历史预热后再切分。
    - 默认要求验证窗口收益为正；--walk-forward 按开发样本逐年正收益占比排序。
    - 输出 JSON 到 output/screen.json，并打印排名表。
"""

import argparse
import json

import pandas as pd

import config
from backtest import run_backtest
from fetch_data import fetch_daily
from strategy import STRATEGY_REGISTRY

# 统一筛选资金（避免高价股整手买不起导致失真；年化收益 % 基本与资金无关）
SCREEN_CAPITAL = 200000

# 验证窗口和最终留出期长度。策略参数固定为默认值，筛选仍存在多重比较偏差。
VALIDATION_YEARS = 2.0
HOLDOUT_YEARS = 1.0

# ---------------------------------------------------------------------------
# 候选池：宽基 / 行业 / 风格 / 红利 / 港美股 ETF + 各行业龙头股票
# ---------------------------------------------------------------------------
UNIVERSE = [
    # 宽基指数 ETF
    {"code": "510300", "name": "沪深300ETF", "type": "etf"},
    {"code": "510050", "name": "上证50ETF", "type": "etf"},
    {"code": "510500", "name": "中证500ETF", "type": "etf"},
    {"code": "512100", "name": "中证1000ETF", "type": "etf"},
    {"code": "159915", "name": "创业板ETF", "type": "etf"},
    {"code": "159949", "name": "创业板50ETF", "type": "etf"},
    {"code": "588000", "name": "科创50ETF", "type": "etf"},
    # 行业 / 主题 ETF
    {"code": "512880", "name": "证券ETF", "type": "etf"},
    {"code": "512660", "name": "军工ETF", "type": "etf"},
    {"code": "512480", "name": "半导体ETF", "type": "etf"},
    {"code": "515050", "name": "5G通信ETF", "type": "etf"},
    {"code": "512170", "name": "医疗ETF", "type": "etf"},
    {"code": "512010", "name": "医药ETF", "type": "etf"},
    {"code": "515000", "name": "科技ETF", "type": "etf"},
    {"code": "159928", "name": "消费ETF", "type": "etf"},
    {"code": "512690", "name": "酒ETF", "type": "etf"},
    {"code": "516160", "name": "新能源ETF", "type": "etf"},
    {"code": "515790", "name": "光伏ETF", "type": "etf"},
    {"code": "512800", "name": "银行ETF", "type": "etf"},
    {"code": "512200", "name": "房地产ETF", "type": "etf"},
    {"code": "516110", "name": "煤炭ETF", "type": "etf"},
    {"code": "515210", "name": "钢铁ETF", "type": "etf"},
    {"code": "512400", "name": "有色金属ETF", "type": "etf"},
    {"code": "515030", "name": "新能源汽车ETF", "type": "etf"},
    # 红利 / 价值 ETF
    {"code": "510880", "name": "红利ETF", "type": "etf"},
    {"code": "515180", "name": "红利低波ETF", "type": "etf"},
    {"code": "512890", "name": "红利低波100ETF", "type": "etf"},
    {"code": "513530", "name": "港股通红利ETF", "type": "etf"},
    # 港美股 / 跨境 ETF
    {"code": "513100", "name": "纳指ETF", "type": "etf"},
    {"code": "513500", "name": "标普500ETF", "type": "etf"},
    {"code": "159941", "name": "纳指100ETF", "type": "etf"},
    {"code": "513050", "name": "中概互联ETF", "type": "etf"},
    {"code": "513180", "name": "恒生科技ETF", "type": "etf"},
    {"code": "513330", "name": "恒生互联网ETF", "type": "etf"},
    # 股票（各行业龙头，流动性好）
    {"code": "600519", "name": "贵州茅台", "type": "stock"},
    {"code": "601318", "name": "中国平安", "type": "stock"},
    {"code": "600036", "name": "招商银行", "type": "stock"},
    {"code": "601398", "name": "工商银行", "type": "stock"},
    {"code": "601288", "name": "农业银行", "type": "stock"},
    {"code": "601166", "name": "兴业银行", "type": "stock"},
    {"code": "600900", "name": "长江电力", "type": "stock"},
    {"code": "600028", "name": "中国石化", "type": "stock"},
    {"code": "601857", "name": "中国石油", "type": "stock"},
    {"code": "600030", "name": "中信证券", "type": "stock"},
    {"code": "000858", "name": "五粮液", "type": "stock"},
    {"code": "000333", "name": "美的集团", "type": "stock"},
    {"code": "000651", "name": "格力电器", "type": "stock"},
    {"code": "002594", "name": "比亚迪", "type": "stock"},
    {"code": "300750", "name": "宁德时代", "type": "stock"},
    {"code": "002475", "name": "立讯精密", "type": "stock"},
    {"code": "600276", "name": "恒瑞医药", "type": "stock"},
    {"code": "601899", "name": "紫金矿业", "type": "stock"},
    {"code": "600309", "name": "万华化学", "type": "stock"},
    {"code": "601012", "name": "隆基绿能", "type": "stock"},
    {"code": "600887", "name": "伊利股份", "type": "stock"},
    {"code": "601888", "name": "中国中免", "type": "stock"},
    {"code": "000001", "name": "平安银行", "type": "stock"},
    {"code": "601601", "name": "中国太保", "type": "stock"},
    {"code": "601088", "name": "中国神华", "type": "stock"},
    {"code": "600406", "name": "国电南瑞", "type": "stock"},
    {"code": "002415", "name": "海康威视", "type": "stock"},
    {"code": "600690", "name": "海尔智家", "type": "stock"},
    {"code": "601766", "name": "中国中车", "type": "stock"},
]


def _run_oos(df, strategy, bt_cfg, oos_start, oos_end=None):
    """在独立日期窗口从空仓重放信号，避免窗口外交易进入该窗口收益。"""

    win_df = df[df["date"] >= pd.Timestamp(oos_start)]
    if oos_end:
        win_df = win_df[win_df["date"] < pd.Timestamp(oos_end)]
    win_df = win_df.reset_index(drop=True)
    if win_df.empty:
        return None
    # 指标列已在全量历史上预热；从窗口首日重置仓位并独立生成信号。
    win_sigs = strategy.generate_signals(win_df)
    _, _, _, oos_stats = run_backtest(win_df, win_sigs, bt_cfg)
    return oos_stats


def _walk_forward(equity_data):
    """从完整资金曲线按自然年切分，返回逐年收益列表，用于检验跨期一致性。

    基于完整回测的资金曲线（而非逐年单独回测），能正确处理跨年持仓，避免每年
    "凭空仓起算"造成的偏差。
    """
    eq = pd.DataFrame(equity_data)
    eq["year"] = pd.to_datetime(eq["date"]).dt.year
    yearly = []
    for _year, grp in eq.groupby("year"):
        first = float(grp.iloc[0]["equity"])
        last = float(grp.iloc[-1]["equity"])
        yearly.append(last / first - 1.0 if first > 0 else 0.0)
    return yearly


def _wf_metrics(equity_data):
    """逐年收益的稳健性汇总：正收益年份占比、最差年份、平均年份收益。"""
    yearly = _walk_forward(equity_data)
    if not yearly:
        return {"wf_years": 0, "wf_positive_years": 0, "wf_positive_ratio": 0.0,
                "wf_worst_year": None, "wf_avg_year": None}
    pos = sum(1 for y in yearly if y > 0)
    return {
        "wf_years": len(yearly),
        "wf_positive_years": pos,
        "wf_positive_ratio": round(pos / len(yearly), 4),
        "wf_worst_year": round(min(yearly), 6),
        "wf_avg_year": round(sum(yearly) / len(yearly), 6),
    }


def screen_target(target, strategy_name, refresh=False):
    """返回全历史摘要、验证摘要、开发期 walk-forward、留出期表现及窗口边界。"""
    strat_cls = STRATEGY_REGISTRY[strategy_name]
    strategy = strat_cls(dict(strat_cls.default_params))
    df = fetch_daily(
        target, config.DATA_CONFIG["start_date"], config.DATA_CONFIG["end_date"],
        force_refresh=refresh,
    )
    df = strategy.prepare(df)
    signals = strategy.generate_signals(df)

    bt_cfg = config.resolve_backtest(target)
    bt_cfg["initial_capital"] = SCREEN_CAPITAL
    bt_cfg["stamp_tax"] = config.TYPE_CONFIG.get(target.get("type", "etf"), {}).get("stamp_tax", 0.0)
    bt_cfg["lot_size"] = 200 if target["code"].startswith(("688", "689")) else 100
    _, equity_data, _, stats = run_backtest(df, signals, bt_cfg)

    last_date = df["date"].iloc[-1]
    holdout_start = (last_date - pd.DateOffset(years=HOLDOUT_YEARS)).strftime("%Y-%m-%d")
    validation_start = (last_date - pd.DateOffset(years=HOLDOUT_YEARS + VALIDATION_YEARS)).strftime("%Y-%m-%d")
    validation = _run_oos(df, strategy, bt_cfg, validation_start, holdout_start)
    holdout = _run_oos(df, strategy, bt_cfg, holdout_start)
    development_df = df[df["date"] < pd.Timestamp(holdout_start)].reset_index(drop=True)
    development_signals = strategy.generate_signals(development_df)
    _, development_equity, _, development_stats = run_backtest(development_df, development_signals, bt_cfg)
    years = development_stats.get("total_days", 0) / 252.0
    wf = _wf_metrics(development_equity)
    windows = {
        "validation_start": validation_start,
        "validation_end": holdout_start,
        "holdout_start": holdout_start,
        "holdout_end": last_date.strftime("%Y-%m-%d"),
    }
    return stats, years, validation, wf, holdout, windows, development_stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--min-trades", type=int, default=3)
    ap.add_argument("--min-years", type=float, default=5.0)
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--oos", action="store_true", help="按验证窗口年化收益排序；最终留出窗口只报告、不参与排序")
    ap.add_argument("--min-oos", type=float, default=0.0,
                    help="验证窗口年化收益下限（默认 0；设 -1 关闭）")
    ap.add_argument("--walk-forward", action="store_true",
                    help="按 walk-forward 跨期稳健性排序（正收益年份占比 → 年均收益）")
    args = ap.parse_args()

    rows = []
    errors = []
    strategy_names = list(STRATEGY_REGISTRY)

    total = len(UNIVERSE) * len(strategy_names)
    done = 0
    for t in UNIVERSE:
        for sname in strategy_names:
            done += 1
            try:
                stats, years, validation, wf, holdout, windows, development = screen_target(t, sname, refresh=args.refresh)
                rows.append({
                    "code": t["code"], "name": t["name"], "type": t["type"],
                    "strategy": sname, "strategy_label": STRATEGY_REGISTRY[sname].label,
                    "years": round(years, 1),
                    "annual_return": stats["annual_return"],
                    "total_return": stats["total_return"],
                    "max_drawdown": stats["max_drawdown"],
                    "win_rate": stats["win_rate"],
                    "trade_count": stats["trade_count"],
                    "development_trade_count": development["trade_count"],
                    "sharpe": stats["sharpe"],
                    "oos_annual_return": validation["annual_return"] if validation else None,
                    "oos_total_return": validation["total_return"] if validation else None,
                    "oos_max_drawdown": validation["max_drawdown"] if validation else None,
                    "oos_trade_count": validation["trade_count"] if validation else 0,
                    "holdout_annual_return": holdout["annual_return"] if holdout else None,
                    "holdout_max_drawdown": holdout["max_drawdown"] if holdout else None,
                    "holdout_trade_count": holdout["trade_count"] if holdout else 0,
                    **windows,
                    "wf_years": wf["wf_years"],
                    "wf_positive_years": wf["wf_positive_years"],
                    "wf_positive_ratio": wf["wf_positive_ratio"],
                    "wf_worst_year": wf["wf_worst_year"],
                    "wf_avg_year": wf["wf_avg_year"],
                })
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{t['code']} {t['name']} × {sname}: {exc}")
            if done % 20 == 0:
                print(f"      进度 {done}/{total}", flush=True)

    # 过滤：足够的交易次数与历史长度，避免小样本/过拟合
    base = [r for r in rows
            if r["development_trade_count"] >= args.min_trades and r["years"] >= args.min_years]

    # 按验证窗口过滤；最后一年留出窗口仅报告，绝不用于排名或筛选。
    excluded_oos = [r for r in base
                    if r["oos_annual_return"] is not None and r["oos_annual_return"] <= args.min_oos]
    valid = [r for r in base
             if r["oos_annual_return"] is not None and r["oos_annual_return"] > args.min_oos]

    if args.walk_forward:
        # 稳健性排序：正收益年份占比 → 平均年度收益；样本不足 3 年不具统计意义
        valid = [r for r in valid if r["wf_years"] >= 3]
        valid.sort(key=lambda r: (r["wf_positive_ratio"], r["wf_avg_year"]), reverse=True)
    elif args.oos:
        valid.sort(key=lambda r: r["oos_annual_return"], reverse=True)
    else:
        valid.sort(key=lambda r: r["oos_annual_return"], reverse=True)

    payload = {"rows": rows, "errors": errors}
    config.atomic_write_json(config.OUTPUT_DIR / "screen.json", payload)

    print(f"\n=== 数据拉取/回测失败 {len(errors)} 条 ===")
    for e in errors[:20]:
        print("  " + e)

    if args.walk_forward:
        sort_label = "Walk-Forward 稳健性"
    elif args.oos:
        sort_label = "验证窗口年化"
    else:
        sort_label = "验证窗口年化"
    filter_desc = f"交易≥{args.min_trades}次、历史≥{args.min_years}年、验证年化>{args.min_oos*100:.0f}%"
    print(f"\n=== 综合{sort_label} TOP{args.top}（筛选：{filter_desc}）===")
    print(f"{'代码':<8}{'名称':<16}{'类型':<5}{'策略':<16}{'年化':>9}{'总收益':>9}{'最大回撤':>9}{'胜率':>8}{'交易':>5}{'夏普':>7}{'年数':>6}{'验证年化':>9}{'留出年化':>9}{'WF正年':>7}{'WF最差':>8}")
    for r in valid[:args.top]:
        oos_ar = r["oos_annual_return"]
        oos_ar_s = f"{oos_ar*100:>8.1f}%" if oos_ar is not None else "      --"
        holdout_s = f"{r['holdout_annual_return']*100:>8.1f}%" if r["holdout_annual_return"] is not None else "      --"
        wf_s = f"{r['wf_positive_years']}/{r['wf_years']}"
        wf_w = r["wf_worst_year"]
        wf_w_s = f"{wf_w*100:>7.1f}%" if wf_w is not None else "     --"
        print(
            f"{r['code']:<8}{r['name']:<16}{r['type']:<5}{r['strategy_label']:<16}"
            f"{r['annual_return']*100:>8.1f}%{r['total_return']*100:>8.1f}%"
            f"{r['max_drawdown']*100:>8.1f}%{r['win_rate']*100:>7.1f}%"
            f"{r['trade_count']:>5}{(r['sharpe'] if r['sharpe'] is not None else 0):>7.2f}{r['years']:>6.1f}"
            f"{oos_ar_s}{holdout_s}{wf_s:>7}{wf_w_s:>8}"
        )

    # 验证窗口未达标的候选；最后一年留出结果不会影响此过滤。
    if excluded_oos:
        print(f"\n=== ⚠ 已过滤（验证窗口年化 ≤ {args.min_oos*100:.0f}%）：全样本 → 验证窗口 ===")
        for r in sorted(excluded_oos, key=lambda r: r["annual_return"], reverse=True)[:15]:
            oos = r["oos_annual_return"]
            print(f"  {r['code']} {r['name']:<14} {r['strategy']:<12} "
                  f"全历史年化 {r['annual_return']*100:>7.1f}%  →  验证年化 {(oos*100 if oos is not None else 0):>7.1f}%")

    print("\n=== 各策略候选（按验证窗口年化，附留出期 / WF正年）===")
    for sname in strategy_names:
        cand = [r for r in valid if r["strategy"] == sname]
        cand.sort(key=lambda r: r["oos_annual_return"], reverse=True)
        print(f"\n[{STRATEGY_REGISTRY[sname].label}]")
        if not cand:
            print("  （无验证窗口收益为正的组合）")
        for r in cand[:5]:
            oos = r["oos_annual_return"]
            oos_s = f"{oos*100:>7.1f}%" if oos is not None else "     --"
            print(
                f"  {r['code']} {r['name']:<14} 年化 {r['annual_return']*100:>7.1f}%  "
                f"回撤 {r['max_drawdown']*100:>6.1f}%  胜率 {r['win_rate']*100:>5.1f}%  "
                f"交易 {r['trade_count']:>3} 次  验证年化 {oos_s}  WF {r['wf_positive_years']}/{r['wf_years']}"
            )


if __name__ == "__main__":
    main()
