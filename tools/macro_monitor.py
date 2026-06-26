"""宏观量化监控：基金筛选 → 持仓纯度 → FRED数据 → LLM研判 → pypfopt优化 → 风控止盈。

用法：
    python tools/macro_monitor.py                  # 完整流程
    python tools/macro_monitor.py --skip-llm       # 规则判断
    python tools/macro_monitor.py --topup 5000     # 配置金额
    python tools/macro_monitor.py --dry-run        # 只输出
    python tools/macro_monitor.py --no-filter      # 跳过筛选，用 config.FUNDS
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.config import FUNDS, DATA_DIR, RESULTS_DIR, CACHE_DIR
from core.utils import fetch_fund_nav, cached_df, calc_risk_metrics
from core.llm_provider import chat as llm_chat

sys.path.insert(0, str(_ROOT / "_libs"))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


# ══════════════════════════════════════════════════════════════════════════════
# 常量
# ══════════════════════════════════════════════════════════════════════════════

FUND_SIZE_MIN = 5.0       # 亿元
FUND_SIZE_MAX = 50.0      # 亿元
FUND_AGE_MIN_YEARS = 3.0  # 年
TOP_N_MAX = 10            # 硬过滤后保留上限
TAKE_PROFIT_THRESHOLD = 0.30  # 30% 止盈线
FRED_CACHE_TTL = 12.0     # 小时（考虑中美时差）

FRED_SERIES: dict[str, str] = {
    "DGS10": "美国10年期国债收益率(%)",
    "DTWEXBGS": "美元指数(广义)",
    "VIXCLS": "VIX恐慌指数",
    "BAMLH0A0HYM2": "高收益债利差(%)",
}

# 内存级动态黑名单 — 每日主流程启动时由 LLM 扫雷更新
GLOBAL_STOCK_BLACKLIST: list[str] = []

# XLY (Consumer Discretionary Select Sector SPDR) 前 20 大持仓
# 来源：SPDR 官网季度再平衡，2025-Q4 数据
# 尝试用 OpenBB 实时拉取，失败则回退此硬编码列表
# ⚠ 季度更新提醒：每季度末（3/6/9/12月底）需手动更新此列表！
#   XLY 成分股每季度根据市值动态调整，硬编码过期会导致影子匹配失准。
#   更新方法：访问 https://www.ssga.com/us/en/intermediary/etf/funds/the-consumer-discretionary-select-sector-spdr-fund-xly
#   或让 AI 用 OpenBB 拉取最新持仓覆盖此列表。
# ⚠ 季度更新提醒：每季度末（3/6/9/12月底）需手动更新此列表！
#   更新方法：访问 https://www.ssga.com/...xly → Top Holdings → 替换下方列表
#   或在 Claude Code 中用 WebFetch 抓取 SSGA 页面
#   上次更新：2026-06-25（数据截至 Jun 24 2026）
XLY_TOP_HOLDINGS_FALLBACK: list[str] = [
    "Amazon", "Tesla", "Home Depot", "TJX", "McDonald",
    "Booking", "Lowe", "Starbucks", "Marriott", "Royal Caribbean",
    "Hilton", "O'Reilly", "General Motors", "Ford", "Chipotle",
    "MercadoLibre", "Airbnb", "Uber", "Delta Air", "Nike",
]


def fetch_xly_holdings_live() -> list[str] | None:
    """尝试用 OpenBB 实时拉取 XLY 持仓，返回股票名称列表或 None。"""
    try:
        from openbb import obb  # type: ignore[import-untyped]
        result = obb.etf.holdings(symbol="XLY", provider="fmp")
        df = result.to_df()
        if df is None or df.empty:
            return None
        name_col = None
        for col in ("name", "holding", "security_name", "description"):
            if col in df.columns:
                name_col = col
                break
        if name_col is None:
            return None
        return df[name_col].dropna().tolist()[:20]
    except Exception:
        return None


# 运行时填充：首次调用 shadow_match_score 时尝试实时拉取
_XLY_LIVE_NAMES: list[str] | None = None
_XLY_FETCHED: bool = False


def _get_xly_live_names() -> list[str]:
    """懒加载：尝试实时拉取 XLY 持仓名称，失败返回空列表。"""
    global _XLY_LIVE_NAMES, _XLY_FETCHED
    if _XLY_FETCHED:
        return _XLY_LIVE_NAMES or []
    _XLY_FETCHED = True
    live = fetch_xly_holdings_live()
    if live:
        print(f"  ✓ XLY 实时持仓获取成功（{len(live)} 只）")
        _XLY_LIVE_NAMES = live
        return live
    print("  ⚠ XLY 实时持仓获取失败，使用硬编码列表")
    return []

# 中英文对照，用于匹配 QDII 持仓中的中文翻译
XLY_NAME_ALIASES: dict[str, list[str]] = {
    "Amazon": ["亚马逊", "Amazon.com"],
    "Tesla": ["特斯拉", "Tesla Inc"],
    "Home Depot": ["家得宝", "Home Depot Inc"],
    "McDonald": ["麦当劳", "McDonald's", "McDonalds"],
    "Nike": ["耐克", "Nike Inc"],
    "Booking": ["Booking Holdings", "缤客"],
    "Starbucks": ["星巴克", "Starbucks Corp"],
    "Lowe": ["劳氏", "Lowe's", "Lowes"],
    "Target": ["塔吉特", "Target Corp"],
    "TJX": ["TJX Companies"],
    "Marriott": ["万豪", "Marriott International"],
    "Hilton": ["希尔顿", "Hilton Worldwide"],
    "O'Reilly": ["O'Reilly Automotive"],
    "General Motors": ["通用汽车", "GM"],
    "Ford": ["福特", "Ford Motor"],
    "Chipotle": ["Chipotle Mexican Grill"],
    "MercadoLibre": ["MercadoLibre Inc"],
    "Airbnb": ["Airbnb Inc", "爱彼迎"],
    "Uber": ["优步", "Uber Technologies"],
    "Delta Air": ["达美航空", "Delta Air Lines"],
}


# ══════════════════════════════════════════════════════════════════════════════
# Step 1: 基金筛选
# ══════════════════════════════════════════════════════════════════════════════

def fetch_qdii_list() -> pd.DataFrame:
    """获取全量 QDII 基金列表。"""
    def _fetch() -> pd.DataFrame:
        import akshare as ak
        return ak.fund_name_em()

    df = cached_df("fund_name_em", _fetch, ttl_hours=12)
    if df is None or df.empty:
        return pd.DataFrame()
    # 列名: 基金代码, 拼音缩写, 基金简称, 基金类型, 拼音全称
    cols = list(df.columns)
    df = df.rename(columns={cols[0]: "fund_code", cols[2]: "fund_name", cols[3]: "fund_type"})
    df["fund_code"] = df["fund_code"].astype(str).str.zfill(6)
    return df[df["fund_type"].astype(str).str.contains("QDII", na=False)].reset_index(drop=True)


def fetch_fund_rank() -> pd.DataFrame:
    """获取基金排名数据（含近1年收益）。"""
    def _fetch() -> pd.DataFrame:
        import akshare as ak
        return ak.fund_open_fund_rank_em(symbol="全部")

    df = cached_df("fund_rank_em", _fetch, ttl_hours=12)
    if df is None or df.empty:
        return pd.DataFrame()
    cols = list(df.columns)
    rename: dict[str, str] = {}
    for c in cols:
        cl = str(c)
        if "代码" in cl:
            rename[c] = "fund_code"
        elif "近1年" in cl or "近12月" in cl:
            rename[c] = "return_1y"
        elif "近3年" in cl or "近36月" in cl:
            rename[c] = "return_3y"
    df = df.rename(columns=rename)
    df["fund_code"] = df["fund_code"].astype(str).str.zfill(6)
    for col in ("return_1y", "return_3y"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def fetch_manager_size() -> pd.DataFrame:
    """获取基金经理数据（含规模）。"""
    def _fetch() -> pd.DataFrame:
        import akshare as ak
        return ak.fund_manager_em()

    df = cached_df("fund_manager_em", _fetch, ttl_hours=12)
    if df is None or df.empty:
        return pd.DataFrame()
    # 列名: 序号, 姓名, 所属公司, 现任基金代码, 现任基金, 累计从业时间, 现任基金资产总规模, 现任基金最佳回报
    cols = list(df.columns)
    df = df.rename(columns={
        cols[3]: "fund_code",
        cols[5]: "tenure_days",  # 累计从业时间（天）
        cols[6]: "aum_billion",  # 现任基金资产总规模（亿）
    })
    df["fund_code"] = df["fund_code"].astype(str).str.zfill(6)
    df["aum_billion"] = pd.to_numeric(df["aum_billion"], errors="coerce")
    df["tenure_days"] = pd.to_numeric(df["tenure_days"], errors="coerce")
    df["tenure_years"] = df["tenure_days"] / 365.0
    # 每只基金取最大规模（同一基金经理可能管理多只）
    return df.dropna(subset=["aum_billion"]).sort_values("aum_billion", ascending=False).drop_duplicates("fund_code")


def hard_filter(qdii_list: pd.DataFrame, rank: pd.DataFrame, manager: pd.DataFrame) -> pd.DataFrame:
    """硬过滤：规模 5-50 亿、成立 > 3 年。"""
    merged = qdii_list.merge(rank[["fund_code", "return_1y", "return_3y"]], on="fund_code", how="left")
    merged = merged.merge(manager[["fund_code", "aum_billion", "tenure_years"]], on="fund_code", how="left")

    # 规模过滤
    size_mask = merged["aum_billion"].between(FUND_SIZE_MIN, FUND_SIZE_MAX)

    # 年限过滤：有3年收益数据说明成立>3年
    age_mask = merged["return_3y"].notna()

    filtered = merged[size_mask & age_mask].copy()
    return filtered.reset_index(drop=True)


def _normalize_score(series: pd.Series, low: float, high: float, invert: bool = False) -> pd.Series:
    clipped = series.clip(low, high)
    score = (clipped - low) / (high - low) * 100
    return 100 - score if invert else score


def score_and_rank_funds(
    funds: pd.DataFrame,
    top_n: int = TOP_N_MAX,
    macro_data: dict[str, pd.DataFrame] | None = None,
) -> pd.DataFrame:
    """多因子打分排序（动态权重），取前 N 名。指数型不参与打分，直接通过。"""
    if len(funds) <= top_n:
        # 即使不过滤，也计算分数供后续使用
        pass

    scored_rows: list[dict[str, object]] = []
    total = len(funds)
    for seq, (_, row) in enumerate(funds.iterrows(), 1):
        code = str(row["fund_code"])
        name = str(row.get("fund_name", ""))
        fund_type = str(row.get("fund_type", ""))
        if seq % 10 == 0 or seq == total:
            print(f"    多因子打分 {seq}/{total}")

        # 分类 → 决定权重
        _, mgr_tag = classify_manager_importance(fund_type, name)

        # 指数型不参与打分，直接通过
        if mgr_tag == "指数型":
            scored_rows.append({
                "fund_code": code, "mgr_tag": mgr_tag,
                "total_score": 999.0, "sharpe": 0.0, "max_drawdown": 0.0,
            })
            continue

        universe = str(row.get("universe", "均衡型"))
        weights = get_dynamic_weights(mgr_tag, macro_data, universe=universe)

        # 拉净值算 Sharpe + 回撤
        nav_df = fetch_fund_nav(code, years=1)
        sharpe = 0.0
        max_dd = 0.0
        if nav_df is not None:
            metrics = calc_risk_metrics(nav_df)
            sharpe = metrics.get("sharpe", 0.0)
            max_dd = metrics.get("max_drawdown", 0.0)

        tenure = float(row.get("tenure_years", 0.0)) if pd.notna(row.get("tenure_years")) else 0.0
        aum = float(row.get("aum_billion", 10.0)) if pd.notna(row.get("aum_billion")) else 10.0
        mgr_imp = 0.8 if mgr_tag == "主动型" else 0.4

        # 归一化（和 factor_backtest.py 一致）
        s_sharpe = max(0.0, min(100.0, sharpe / 2.0 * 100))
        s_tenure = max(0.0, min(100.0, tenure / 10.0 * 100))
        s_size = max(0.0, min(100.0, (aum - 2.0) / (50.0 - 2.0) * 100))
        s_dd = max(0.0, min(100.0, (1 - (-max_dd - 0.05) / (0.50 - 0.05)) * 100))
        s_mgr = mgr_imp * 100

        total_score = (
            s_sharpe * weights["sharpe"]
            + s_tenure * weights["mgr_tenure"]
            + s_size * weights["fund_size"]
            + s_dd * weights["max_drawdown"]
            + s_mgr * weights["manager_importance"]
        )

        scored_rows.append({
            "fund_code": code, "mgr_tag": mgr_tag, "weights": weights,
            "total_score": total_score, "sharpe": sharpe, "max_drawdown": max_dd,
        })

    scored_df = pd.DataFrame(scored_rows)

    # 指数型（score=999）和非指数型分开处理
    index_funds = scored_df[scored_df["mgr_tag"] == "指数型"]
    normal_funds = scored_df[scored_df["mgr_tag"] != "指数型"].sort_values("total_score", ascending=False)

    # 非指数型取 top_n（留空间给指数型）
    remaining_slots = max(0, top_n - len(index_funds))
    selected_codes = normal_funds.head(remaining_slots)["fund_code"].tolist() + index_funds["fund_code"].tolist()

    result = funds[funds["fund_code"].isin(selected_codes)].copy()

    # 打印权重信息 + 数据新鲜度警告
    if not normal_funds.empty:
        sample_w = normal_funds.iloc[0].get("weights", {})
        if isinstance(sample_w, dict) and sample_w:
            w_str = ", ".join(f"{k}={v:.0%}" for k, v in sample_w.items())
            print(f"    动态权重: {w_str}")

    # 数据新鲜度标注
    from datetime import date as _date
    today = _date.today()
    current_quarter = (today.month - 1) // 3 + 1
    prev_quarter_end_month = (current_quarter - 1) * 3 if current_quarter > 1 else 12
    prev_quarter_year = today.year if current_quarter > 1 else today.year - 1
    print(f"    \033[1;33m⚠ 数据新鲜度: 基金规模/经理任期来自季报（约{prev_quarter_year}年{prev_quarter_end_month}月数据），滞后≤3个月\033[0m")
    print(f"    \033[1;33m⚠ XLY持仓: 硬编码列表（上次更新 2026-06-25），季度末需手动刷新\033[0m")

    return result.reset_index(drop=True)


# ══════════════════════════════════════════════════════════════════════════════
# 动态因子权重（根据宏观信号实时调整，避免 2024 回测权重过度拟合）
# ══════════════════════════════════════════════════════════════════════════════

# 默认权重（2024 回测最优，作为底稿）
DEFAULT_FACTOR_WEIGHTS: dict[str, float] = {
    "sharpe": 0.25,
    "mgr_tenure": 0.15,
    "fund_size": 0.15,
    "max_drawdown": 0.15,
    "manager_importance": 0.30,
}


def get_dynamic_weights(
    fund_type_tag: str,
    macro_data: dict[str, pd.DataFrame] | None = None,
    universe: str = "均衡型",
) -> dict[str, float]:
    """根据基金类型 + 宏观场景 + 宇宙分类动态选择因子权重。

    场景分类:
      紧缩防御: VIX>25 或 DGS10>4.0% — 高波动/高利率，防守优先
      宽松进攻: VIX<20 且 DGS10<3.5% 且 DXY下行 — 低波动低利率弱美元
      常态震荡: 其他

    宇宙联动: 防御场景下，偏债型/均衡型获得回撤和规模加权。
    """
    # 基准权重（主题型固定）
    if fund_type_tag == "主题型":
        w = {"sharpe": 0.33, "mgr_tenure": 0.08, "fund_size": 0.17, "max_drawdown": 0.08, "manager_importance": 0.33}
    else:
        w = {"sharpe": 0.20, "mgr_tenure": 0.20, "fund_size": 0.20, "max_drawdown": 0.15, "manager_importance": 0.25}

    if macro_data is None:
        return w

    # 宏观场景分类
    vix = 20.0
    dgs10 = 3.0
    dxy_mom = 0.0
    if "VIXCLS" in macro_data:
        vix = float(macro_data["VIXCLS"].iloc[-1]["value"])
    if "DGS10" in macro_data:
        dgs10 = float(macro_data["DGS10"].iloc[-1]["value"])
    if "DTWEXBGS" in macro_data:
        dxy = macro_data["DTWEXBGS"]
        if len(dxy) >= 22:
            cur = float(dxy.iloc[-1]["value"])
            prev = float(dxy.iloc[-22]["value"])
            dxy_mom = (cur - prev) / prev if prev else 0.0

    if vix > 25 or dgs10 > 4.0:
        w = {"sharpe": 0.200, "mgr_tenure": 0.200, "fund_size": 0.200, "max_drawdown": 0.200, "manager_importance": 0.200}
    elif vix < 20 and dgs10 < 3.5 and dxy_mom < 0:
        w = {"sharpe": 0.250, "mgr_tenure": 0.125, "fund_size": 0.125, "max_drawdown": 0.375, "manager_importance": 0.125}
    else:
        w = {"sharpe": 0.455, "mgr_tenure": 0.091, "fund_size": 0.091, "max_drawdown": 0.273, "manager_importance": 0.091}

    # 主题型不应用场景权重
    if fund_type_tag == "主题型":
        w = {"sharpe": 0.33, "mgr_tenure": 0.08, "fund_size": 0.17, "max_drawdown": 0.08, "manager_importance": 0.33}

    # 宇宙联动：防御场景下偏债/均衡型加权回撤控制
    if macro_data is not None and (vix > 25 or dgs10 > 4.0):
        if universe == "偏债型":
            w["max_drawdown"] = w.get("max_drawdown", 0.20) + 0.10
            w["sharpe"] = w.get("sharpe", 0.20) - 0.05
            w["manager_importance"] = w.get("manager_importance", 0.20) - 0.05
        elif universe == "均衡型":
            w["max_drawdown"] = w.get("max_drawdown", 0.20) + 0.05
            w["fund_size"] = w.get("fund_size", 0.20) + 0.05
            w["sharpe"] = w.get("sharpe", 0.20) - 0.05
            w["mgr_tenure"] = w.get("mgr_tenure", 0.20) - 0.05

    total = sum(w.values())
    return {k: v / total for k, v in w.items()}

def fetch_holdings(fund_code: str) -> list[str]:
    """获取基金前十大重仓股名称。"""
    current_year = str(date.today().year)

    def _fetch() -> pd.DataFrame:
        import akshare as ak
        return ak.fund_portfolio_hold_em(symbol=fund_code, date=current_year)

    df = cached_df("fund_hold", _fetch, ttl_hours=72, code=fund_code)
    if df is None or df.empty:
        return []
    # 列名: 序号, 股票代码, 股票名称, 占净值比例, 持股数, 持仓市值, 报告日期
    cols = list(df.columns)
    name_col = cols[2]  # 股票名称
    return df[name_col].dropna().tolist()[:10]


def shadow_match_score(holdings: list[str]) -> tuple[int, list[str]]:
    """计算持仓与 XLY 可选消费龙头的重合度。返回 (匹配数, 匹配到的股票名)。"""
    if not holdings:
        return 0, []

    # 获取实时 XLY 持仓名称（懒加载，只拉一次）
    live_names = _get_xly_live_names()

    matched: list[str] = []
    for h in holdings:
        h_lower = h.lower()
        # 1. 先用硬编码别名精确匹配
        found = False
        for xly_name, aliases in XLY_NAME_ALIASES.items():
            all_names = [xly_name] + aliases
            if any(alias.lower() in h_lower for alias in all_names):
                matched.append(f"{h}→{xly_name}")
                found = True
                break
        if found:
            continue
        # 2. 再用实时持仓名称做子串匹配（覆盖新进/换仓的股票）
        for live_name in live_names:
            if live_name.lower() in h_lower or h_lower in live_name.lower():
                matched.append(f"{h}→{live_name}")
                break
    return len(matched), matched


# ── 聪明钱信号 ──────────────────────────────────────────────────────────────

def xly_momentum_signal() -> dict[str, object]:
    """XLY 量价动量代理资金流。

    用 XLY 近 5 日成交量×涨幅的累积值作为"海外聪明钱"方向信号。
    成交量放大 + 价格上行 = 资金涌入（进攻信号）。
    返回 dict: signal, volume_surge, price_change_5d, detail
    """
    try:
        import akshare as ak
    except Exception:
        return {"signal": "neutral", "volume_surge": 0.0, "price_change_5d": 0.0, "detail": "无数据"}

    try:
        df = ak.stock_us_daily(symbol="XLY", adjust="")
        if df is None or len(df) < 10:
            return {"signal": "neutral", "volume_surge": 0.0, "price_change_5d": 0.0, "detail": "数据不足"}

        df["date"] = pd.to_datetime(df["date"])
        df = df.sort_values("date").tail(20)
        df["close"] = pd.to_numeric(df["close"], errors="coerce")
        df["volume"] = pd.to_numeric(df["volume"], errors="coerce")
        df = df.dropna(subset=["close", "volume"])

        if len(df) < 10:
            return {"signal": "neutral", "volume_surge": 0.0, "price_change_5d": 0.0, "detail": "数据不足"}

        # 近 5 日 vs 前 15 日均量比
        vol_5 = df["volume"].tail(5).mean()
        vol_15 = df["volume"].iloc[:-5].mean() if len(df) > 5 else vol_5
        volume_surge = vol_5 / vol_15 if vol_15 > 0 else 1.0

        # 近 5 日涨幅
        price_5d = df["close"].iloc[-1] / df["close"].iloc[-6] - 1 if len(df) >= 6 else 0.0

        # 动量信号：量价齐升 = 进攻，量升价跌 = 恐慌出逃
        if volume_surge > 1.5 and price_5d > 0.02:
            signal = "bullish"
            detail = f"XLY 聪明钱涌入：量比{volume_surge:.1f}x，5日涨{price_5d:.1%}"
        elif volume_surge > 1.5 and price_5d < -0.03:
            signal = "panic_outflow"
            detail = f"XLY 恐慌出逃：量比{volume_surge:.1f}x，5日跌{price_5d:.1%}"
        elif volume_surge > 1.3 and price_5d > 0:
            signal = "mild_bullish"
            detail = f"XLY 温和流入：量比{volume_surge:.1f}x，5日涨{price_5d:.1%}"
        else:
            signal = "neutral"
            detail = f"XLY 平稳：量比{volume_surge:.1f}x，5日{price_5d:+.1%}"

        return {
            "signal": signal,
            "volume_surge": round(volume_surge, 2),
            "price_change_5d": round(price_5d, 4),
            "detail": detail,
        }
    except Exception as exc:
        return {"signal": "neutral", "volume_surge": 0.0, "price_change_5d": 0.0, "detail": f"获取失败: {exc}"}


def ssf_overlap_score(fund_holdings: list[str]) -> tuple[int, list[str]]:
    """计算基金重仓股与社保基金重仓股的重合度。

    返回 (重合数, 重合的股票名列表)。
    社保重合度 >= 3 = "国家队安全气囊"，防御行情下特别有价值。
    """
    from core.data_fetcher import fetch_ssf_stock_list

    ssf_df = fetch_ssf_stock_list()
    if ssf_df is None or ssf_df.empty:
        return 0, []

    # 取社保持股市值前 50 名作为"社保重仓"
    ssf_top = ssf_df.nlargest(50, "持股市值")
    ssf_names = set(ssf_top["股票简称"].dropna().tolist())
    ssf_codes = set(ssf_top["股票代码"].dropna().astype(str).str.zfill(6).tolist())

    matched = []
    for h in fund_holdings:
        h_clean = str(h).strip()
        if not h_clean:
            continue
        # 按名称匹配
        if h_clean in ssf_names:
            matched.append(h_clean)
            continue
        # 按代码匹配（如果持仓中有代码）
        for code in ssf_codes:
            if code in h_clean:
                matched.append(f"{h_clean}({code})")
                break

    return len(matched), matched


def compute_quarter_decay() -> float:
    """距离最近一次季报披露截止日的天数 → 衰减系数（0.2~1.0）。

    季报披露截止日: 4/30, 8/31, 10/31, 1/31。
    每超过 30 天衰减 20%，最低 0.2。
    """
    now = pd.Timestamp.now()
    deadlines = []
    for year in (now.year, now.year - 1):
        for m, d in [(4, 30), (8, 31), (10, 31), (1, 31)]:
            dl = pd.Timestamp(year=year, month=m, day=d)
            if dl <= now:
                deadlines.append(dl)
    if not deadlines:
        return 1.0
    latest = max(deadlines)
    days_since = (now - latest).days
    return max(0.2, 1.0 - (days_since // 30) * 0.2)


def build_golden_stock_pool() -> dict[str, object]:
    """构建共振池：社保重仓前50 ∪ XLY 可选消费龙头。

    返回 {"ssf": set, "xly": set, "intersection": set, "resonance_mode": bool}
    """
    from core.data_fetcher import fetch_ssf_stock_list

    # 社保侧
    try:
        ssf_df = fetch_ssf_stock_list()
        ssf_top = set(ssf_df.nlargest(50, "持股市值")["股票简称"].tolist()) if not ssf_df.empty else set()
    except Exception:
        ssf_top = set()

    # XLY 侧（硬编码 + 实时尝试）
    xly_names = set(XLY_TOP_HOLDINGS_FALLBACK)
    try:
        live = _get_xly_live_names()
        if live:
            xly_names |= live
    except Exception:
        pass

    intersection = ssf_top & xly_names  # ponytail: A股社保与美股XLY天然不重叠，共振通过基金持仓间接发生
    resonance_mode = len(intersection) > 0 or (len(ssf_top) > 0 and len(xly_names) > 0)

    return {
        "ssf": ssf_top,
        "xly": xly_names,
        "intersection": intersection,
        "resonance_mode": resonance_mode,
    }


def premium_defense_level(premium_pct: float, fund_return_60d: float | None = None) -> tuple[str, str]:
    """溢价排雷：根据溢价水平和基金近期走势返回防御等级。

    返回 (等级, 说明)。
    等级: "safe" / "caution" / "danger" / "evacuate"
    """
    if pd.isna(premium_pct):
        return "safe", "无溢价数据"

    if premium_pct > 5.0:
        return "evacuate", f"溢价{premium_pct:.1f}%极高，散户疯狂追涨，立即回避"
    if premium_pct > 3.0:
        if fund_return_60d is not None and fund_return_60d < 0:
            return "evacuate", f"溢价追跌：溢价{premium_pct:.1f}%+净值下跌{fund_return_60d:.1%}，散户抄底信号"
        return "danger", f"溢价{premium_pct:.1f}%偏高，警惕套利资金抹平"
    if premium_pct > 2.0:
        if fund_return_60d is not None and fund_return_60d < -0.05:
            return "danger", f"溢价{premium_pct:.1f}%+净值跌{fund_return_60d:.1%}，谨慎观望"
        return "caution", f"溢价{premium_pct:.1f}%，关注变化趋势"
    return "safe", f"溢价{premium_pct:.1f}%正常"


def classify_manager_importance(fund_type: str, fund_name: str) -> tuple[float, str]:
    """根据基金类型判断基金经理重要性权重。
    返回 (权重0-1, 类型标签)。

    主动权益型(QDII混合/股票): 0.8 — 经理认知=核心竞争力
    主题型(行业主题): 0.4 — 赛道>个人
    指数型/ETF: 0.0 — 跟踪误差,工具人
    """
    ft = (fund_type + fund_name).lower()
    # 指数型 / ETF / 被动 — 含标普/纳斯达克/恒生/日经等跟踪指数
    index_keywords = (
        "指数", "etf", "被动", "index", "标普", "s&p", "纳斯达克", "nasdaq",
        "纳指", "恒生", "hang seng", "日经", "nikkei", "dax", "msci",
        "中证", "沪深300", "罗素", "russell",
    )
    if any(k in ft for k in index_keywords):
        return 0.0, "指数型"
    # 主题型：行业/赛道/新能源/芯片/半导体/电力/有色
    theme_keywords = ("新能源", "芯片", "半导体", "电力", "有色", "医药", "消费", "科技互联网")
    if any(k in ft for k in theme_keywords):
        return 0.4, "主题型"
    # 默认：主动权益型
    return 0.8, "主动型"


# ── LLM 扫雷 + 黑名单 ────────────────────────────────────────────────────────

def scan_event_risks(research_text: str = "") -> list[str]:
    """LLM 扫描研报/新闻，提取涉及反垄断、丑闻、暴雷的个股代码。"""
    if not research_text:
        return []
    system = """你是风控分析师。从研报/新闻中提取涉及以下事件的个股标准代码：
- 反垄断处罚
- 严重丑闻（财务造假、高管犯罪）
- 财务暴雷（大幅亏损、债务违约）
- 重大诉讼

输出格式（每行一个，只输出代码）：
TSLA
BA
没有则输出空行。"""
    try:
        response = llm_chat(system=system, user=research_text, temperature=0.1)
        codes = [line.strip() for line in response.strip().split("\n") if line.strip() and len(line.strip()) <= 10]
        return codes
    except Exception as exc:
        print(f"  ⚠ 事件扫雷失败: {exc}")
        return []


def check_blacklist_veto(fund_code: str, holdings: list[str]) -> tuple[bool, str]:
    """持仓穿透黑名单检查。返回 (是否否决, 原因)。"""
    if not GLOBAL_STOCK_BLACKLIST or not holdings:
        return False, ""
    for h in holdings:
        h_clean = str(h).strip()
        if not h_clean:
            continue
        for black in GLOBAL_STOCK_BLACKLIST:
            if black.upper() in h_clean.upper() or h_clean.upper() in black.upper():
                return True, f"重仓股 {h_clean} 命中黑名单（{black}）"
    return False, ""


def check_purity_batch(funds: pd.DataFrame) -> tuple[list[str], dict[str, tuple[int, list[str]]]]:
    """批量 LLM 持仓纯度检查 + 影子匹配。返回 (通过的基金代码, {基金代码: (匹配数, 匹配详情)})。"""
    if funds.empty:
        return [], {}

    # 收集每只基金的持仓 + 影子匹配 + 经理重要性 + 黑名单前置检查
    lines: list[str] = []
    fund_codes: list[str] = []
    shadow_scores: dict[str, tuple[int, list[str]]] = {}
    blacklist_vetoed: list[str] = []
    for _, row in funds.iterrows():
        code = str(row["fund_code"])
        name = str(row["fund_name"])
        fund_type = str(row.get("fund_type", ""))
        holdings = fetch_holdings(code)

        # 黑名单一票否决
        vetoed, veto_reason = check_blacklist_veto(code, holdings)
        if vetoed:
            print(f"    ❌ {code} {name} 被黑名单否决: {veto_reason}")
            blacklist_vetoed.append(code)
            continue

        score, matched = shadow_match_score(holdings)
        shadow_scores[code] = (score, matched)
        mgr_weight, mgr_tag = classify_manager_importance(fund_type, name)
        if not holdings:
            lines.append(f"{code}|{name}|{fund_type}|{mgr_tag}(经理权重{mgr_weight:.0%})|持仓数据缺失|XLY重合:0")
        else:
            lines.append(f"{code}|{name}|{fund_type}|{mgr_tag}(经理权重{mgr_weight:.0%})|{','.join(holdings)}|XLY重合:{score}")
        fund_codes.append(code)

    system = """你是基金风格分析师，同时精通全球可选消费赛道。
任务：对每只基金同时做三件事：
1. 纯度检查：前十大重仓股是否与基金宣称的投资主题匹配（纯度<70%判风格漂移）
2. 影子匹配：重仓股中是否有美股可选消费龙头。XLY重合>=2的基金是"天选之基"，不应轻易剔除。
3. 基金经理重要性（按类型分档）：
   - 主动型(经理权重80%+): 经理任期、回撤控制力是核心，任期<3年需谨慎
   - 主题型(经理权重40%): 赛道趋势>个人能力，重在选股微雕
   - 指数型(经理权重≈0): 纯工具，只看跟踪误差和费率

XLY可选消费龙头参考：亚马逊、特斯拉、家得宝、麦当劳、耐克、Booking、星巴克、希尔顿、万豪、Uber、达美航空、福特、通用汽车"""

    user = """格式：基金代码|基金名称|基金类型|经理权重|前十大重仓股|XLY重合数
请逐只评估。即使XLY重合低，只要纯度合格也应保留。主动型基金重点审查经理任期和回撤控制。

严格输出格式（每只基金一行，不要任何其他文字）：
基金代码|【保留】
或
基金代码|【剔除】

""" + "\n".join(lines)

    try:
        response = llm_chat(system=system, user=user, temperature=0.1)
    except Exception as exc:
        print(f"  ⚠ LLM 纯度检查失败: {exc}，跳过纯度过滤")
        return fund_codes, shadow_scores

    # 解析输出
    passed: list[str] = []
    for line in response.strip().split("\n"):
        line = line.strip()
        if "|" not in line:
            continue
        parts = line.split("|", 1)
        if len(parts) != 2:
            continue
        code = parts[0].strip().zfill(6)
        signal = parts[1].strip()
        if signal == "【保留】":
            passed.append(code)
        elif signal == "【剔除】":
            print(f"    ❌ {code} 被判定风格漂移，剔除")

    return passed, shadow_scores


# ══════════════════════════════════════════════════════════════════════════════
# Step 3: FRED 宏观数据
# ══════════════════════════════════════════════════════════════════════════════

def fetch_fred_data(series_id: str, lookback_days: int = 120) -> pd.DataFrame | None:
    def _fetch() -> pd.DataFrame:
        from pandas_datareader.data import DataReader
        end = datetime.now()
        start = end - timedelta(days=lookback_days)
        df = DataReader(series_id, "fred", start, end)
        if df is None or df.empty:
            return pd.DataFrame()
        df = df.reset_index()
        df.columns = ["date", "value"]
        df["date"] = pd.to_datetime(df["date"])
        df["value"] = pd.to_numeric(df["value"], errors="coerce")
        return df.dropna().sort_values("date")

    return cached_df(f"fred_{series_id}", _fetch, ttl_hours=FRED_CACHE_TTL, series=series_id)


def fetch_all_macro(lookback_days: int = 120) -> dict[str, pd.DataFrame]:
    result: dict[str, pd.DataFrame] = {}
    for series_id, label in FRED_SERIES.items():
        print(f"  拉取 {label} ({series_id})...")
        df = fetch_fred_data(series_id, lookback_days)
        if df is not None and not df.empty:
            result[series_id] = df
        else:
            print(f"    ⚠ {series_id} 获取失败")
    return result


# ══════════════════════════════════════════════════════════════════════════════
# Step 4: LLM 宏观研判
# ══════════════════════════════════════════════════════════════════════════════

MACRO_SYSTEM = """你是资深宏观量化分析师。根据实时经济数据判断美元流动性松紧。
分析框架：10Y国债收益率趋势、美元指数趋势、VIX、高收益债利差。
辅助参考：基金持仓中的XLY可选消费龙头重合度（XLY重合>=2说明基金真正押注海外消费）。
必须在第一行输出【进攻】或【防御】，然后3-5句解释。"""


def build_macro_prompt(macro_data: dict[str, pd.DataFrame], fund_summary: str) -> str:
    lines: list[str] = ["实时宏观数据：\n"]
    for series_id, label in FRED_SERIES.items():
        if series_id not in macro_data:
            continue
        df = macro_data[series_id]
        val = float(df.iloc[-1]["value"])
        prev = float(df.iloc[-min(22, len(df))]["value"])
        lines.append(f"{label}: 当前{val:.2f}, 22日前{prev:.2f}, 变化{val - prev:+.2f}")
    lines.append(f"\n基金表现：\n{fund_summary}")
    return "\n".join(lines)


def parse_signal(text: str) -> tuple[str, str]:
    if "【进攻】" in text:
        return "进攻", text.split("【进攻】", 1)[1].strip()
    if "【防御】" in text:
        return "防御", text.split("【防御】", 1)[1].strip()
    return "未知", text


def rule_based_signal(macro_data: dict[str, pd.DataFrame]) -> tuple[str, str]:
    reasons: list[str] = []
    tightening = 0
    for series_id, label in [("DGS10", "10Y收益率"), ("DTWEXBGS", "美元指数")]:
        df = macro_data.get(series_id)
        if df is None or len(df) < 22:
            continue
        cur = float(df.iloc[-1]["value"])
        prev = float(df.iloc[-22]["value"])
        if cur > prev:
            tightening += 1
            reasons.append(f"{label}上升({prev:.2f}→{cur:.2f})")
        else:
            reasons.append(f"{label}下降({prev:.2f}→{cur:.2f})")
    signal = "防御" if tightening >= 2 else "进攻"
    return signal, "; ".join(reasons)


# ══════════════════════════════════════════════════════════════════════════════
# Step 5: pypfopt 优化
# ══════════════════════════════════════════════════════════════════════════════

def optimize_portfolio(
    fund_data: dict[str, pd.DataFrame],
    topup_amount: float,
    dgs10_value: float | None = None,
    fund_names: dict[str, str] | None = None,
) -> dict[str, float]:
    from pypfopt import EfficientFrontier, risk_models, expected_returns

    nav_series: dict[str, pd.Series] = {}
    for code, df in fund_data.items():
        s = df.set_index("date")["nav"]
        s.index = pd.to_datetime(s.index)
        nav_series[code] = s

    nav_matrix = pd.DataFrame(nav_series).dropna()
    if len(nav_matrix) < 60:
        print("  ⚠ 数据不足60天，跳过优化")
        return {}

    mu = expected_returns.mean_historical_return(nav_matrix)
    S = risk_models.sample_cov(nav_matrix)

    # 强制分散：单只基金上限 = max(40%, 1/n_funds)，保证可行性
    n_funds = len(nav_matrix.columns)
    MAX_SINGLE_WEIGHT = max(0.40, 1.0 / n_funds)
    lower = 0.0 if n_funds <= 2 else 0.05
    upper = MAX_SINGLE_WEIGHT
    ef = EfficientFrontier(mu, S, weight_bounds=(lower, upper))

    # 动态约束：DGS10 > 4.5% 时科技类上限 20%
    # ponytail: 全是科技基时约束无解，先检查非科技数量再加
    codes = list(nav_matrix.columns)
    names = fund_names or {}
    tech_indices = [
        i for i, c in enumerate(codes)
        if any(k in (names.get(c, c)).lower() for k in ("科技", "tech"))
    ]
    non_tech_count = len(codes) - len(tech_indices)

    if dgs10_value is not None and dgs10_value > 4.5 and non_tech_count >= 2:
        for idx in tech_indices:
            ef.add_constraint(lambda w, i=idx: w[i] <= 0.20)
            print(f"  ⚠ DGS10={dgs10_value:.2f}%>4.5%，{names.get(codes[idx], codes[idx])} 权重上限20%")
    elif dgs10_value is not None and dgs10_value > 4.5 and tech_indices:
        print(f"  ⚠ DGS10={dgs10_value:.2f}%>4.5%，但非科技基金<2只，跳过科技约束防无解")

    try:
        ef.max_sharpe(risk_free_rate=0.02)
        weights = ef.clean_weights()
    except Exception as exc:
        # 优化无解 → 降级为 Equal Weight（已在 weight_bounds 中强制 40% 上限）
        print(f"  ⚠ 优化失败({exc})")
        print(f"  \033[1;33m【降级】组合极端单一，优化模型已降级为平均分配（Equal Weight），请人工介入审查。\033[0m")
        n = len(nav_matrix.columns)
        eq_w = 1.0 / n
        weights = {c: eq_w for c in nav_matrix.columns}

    # 后置检查：强制单只基金上限（防 pypfopt 数值精度溢出）
    excess = 0.0
    capped_codes = []
    for code, w in weights.items():
        if w > MAX_SINGLE_WEIGHT:
            excess += w - MAX_SINGLE_WEIGHT
            weights[code] = MAX_SINGLE_WEIGHT
            capped_codes.append(code)
    if capped_codes:
        print(f"  ⚠ {len(capped_codes)} 只基金权重超限，截断至 {MAX_SINGLE_WEIGHT:.0%}，多余 {excess:.1%} 分配给其他基金")
    # 把多余权重平均分配给未被截断的基金
    uncapped = [c for c in weights if c not in capped_codes]
    if uncapped and excess > 0:
        share = excess / len(uncapped)
        for c in uncapped:
            weights[c] += share

    allocation: dict[str, float] = {}
    for code, w in weights.items():
        if w > 0.01:
            allocation[code] = round(w * topup_amount, 2)
    return allocation


# ══════════════════════════════════════════════════════════════════════════════
# Step 6: 风控止盈
# ══════════════════════════════════════════════════════════════════════════════

def check_take_profit(signal: str, fund_codes: list[str] | None = None) -> list[str]:
    from strategies.position_tracker import load_ledger, calc_position

    alerts: list[str] = []
    check_funds = fund_codes or [str(f["code"]) for f in FUNDS]

    for code in check_funds:
        name = next((f["name"] for f in FUNDS if f["code"] == code), code)
        ledger = load_ledger(code)
        if ledger.empty:
            continue

        position = calc_position(ledger)
        if position["total_shares"] <= 0:
            continue

        nav_df = fetch_fund_nav(code, years=1)
        if nav_df is None:
            continue
        current_nav = float(nav_df["nav"].iloc[-1])
        avg_cost = position["avg_cost"]
        if avg_cost <= 0:
            continue

        pnl_pct = current_nav / avg_cost - 1

        buys = ledger[ledger["action"] == "买入"]
        if buys.empty:
            continue
        first_buy = buys["date"].min()
        if hasattr(first_buy, "date"):
            first_buy = first_buy.date()
        hold_days = (date.today() - first_buy).days

        # C 类份额：持有 > 30 天即免赎回费（名称末尾含"(C)"或"C"）
        is_class_c = name.rstrip().endswith("C") or "(C)" in name
        fee_free_days = 30 if is_class_c else 365

        # 条件 a: 收益率 > 30% 且防御信号
        if pnl_pct > TAKE_PROFIT_THRESHOLD and signal == "防御":
            msg = (f"\033[1;31m【触发强制止盈，立即获利了结】{name}({code}): "
                   f"收益率{pnl_pct:.1%} > 30% 且宏观信号为防御\033[0m")
            alerts.append(msg)
            print(msg)

        # 条件 b: 持有达到免赎回费天数
        if hold_days > fee_free_days:
            share_type = "C类" if is_class_c else "A类"
            msg = (f"\033[1;33m【赎回费已免征】{name}({code}): "
                   f"持有{hold_days}天 > {fee_free_days}天({share_type})，当前收益{pnl_pct:.1%}\033[0m")
            alerts.append(msg)
            print(msg)

    return alerts


def print_defense_plan(
    fund_codes: list[str],
    macro_data: dict[str, pd.DataFrame],
    fund_data: dict[str, pd.DataFrame],
    shadow_scores: dict[str, tuple[int, list[str]]],
) -> None:
    """防御信号触发时，输出行动清单。"""
    from strategies.position_tracker import load_ledger, calc_position

    print(f"\n{'─'*60}")
    print(f"  防御行动清单")
    print(f"{'─'*60}")

    # 1. 停止定投
    print(f"\n  ① 停止所有定投扣款，现金为王")

    # 2. 检查当前持仓
    print(f"\n  ② 当前持仓审查:")
    has_position = False
    for code in fund_codes:
        name = next((f["name"] for f in FUNDS if f["code"] == code), code)
        ledger = load_ledger(code)
        if ledger.empty:
            continue
        position = calc_position(ledger)
        if position["total_shares"] <= 0:
            continue
        has_position = True

        nav_df = fund_data.get(code)
        if nav_df is None:
            continue
        current_nav = float(nav_df["nav"].iloc[-1])
        avg_cost = position["avg_cost"]
        if avg_cost <= 0:
            continue
        pnl_pct = current_nav / avg_cost - 1

        buys = ledger[ledger["action"] == "买入"]
        first_buy = buys["date"].min() if not buys.empty else None
        if first_buy and hasattr(first_buy, "date"):
            first_buy = first_buy.date()
        hold_days = (date.today() - first_buy).days if first_buy else 0

        is_class_c = name.rstrip().endswith("C") or "(C)" in name
        fee_free_days = 30 if is_class_c else 365
        fee_status = "免费" if hold_days > fee_free_days else f"还需{fee_free_days - hold_days}天"

        # 决策建议
        if pnl_pct > TAKE_PROFIT_THRESHOLD:
            action = "\033[1;31m立即止盈\033[0m"
        elif pnl_pct > 0.15 and hold_days > fee_free_days:
            action = "\033[1;33m建议减仓\033[0m"
        elif pnl_pct < -0.10:
            action = "\033[1;36m止损观察\033[0m"
        else:
            action = "持有观望"

        print(f"    {name}({code}): 收益{pnl_pct:+.1%}, 赎回费{fee_status}, → {action}")

    if not has_position:
        print(f"    无持仓")

    # 3. XLY 重合高的基金特别提示
    high_shadow = [(c, s, m) for c, (s, m) in shadow_scores.items() if s >= 2]
    if high_shadow:
        print(f"\n  ③ XLY 高重合基金（进攻时优先加仓）:")
        for code, score, matched in high_shadow:
            name = next((f["name"] for f in FUNDS if f["code"] == code), code)
            names = ", ".join(m.split("→")[1] for m in matched[:3])
            print(f"    ★ {name}({code}): 重合{score} ({names})")

    # 4. 宏观转折信号 — 硬性触发数字
    print(f"\n  ④ 转进攻的硬性触发指标:")
    triggers_met = 0
    triggers_total = 0
    if "DGS10" in macro_data:
        val = float(macro_data["DGS10"].iloc[-1]["value"])
        target = round(val - 0.3, 1)  # 当前值降 30bp
        target = max(target, 4.0)  # 最低不低于 4.0
        status = "已达成" if val < target else "未达成"
        if val < target:
            triggers_met += 1
        triggers_total += 1
        print(f"    {'[OK]' if val < target else '[  ]'} ① DGS10 < {target:.1f}%（当前{val:.2f}%，需降{val - target:.2f}bp）")
    if "VIXCLS" in macro_data:
        val = float(macro_data["VIXCLS"].iloc[-1]["value"])
        target = 18.0  # VIX 回落至 18 以下
        status = "已达成" if val < target else "未达成"
        if val < target:
            triggers_met += 1
        triggers_total += 1
        print(f"    {'[OK]' if val < target else '[  ]'} ② VIX < {target:.0f}（当前{val:.2f}）")
    if "DTWEXBGS" in macro_data:
        dxy = macro_data["DTWEXBGS"]
        if len(dxy) >= 22:
            cur = float(dxy.iloc[-1]["value"])
            prev = float(dxy.iloc[-22]["value"])
            # 22日动量为负（当前价 < 22日前），而非要求"连续22日每天都跌"
            falling = cur < prev
            if falling:
                triggers_met += 1
            triggers_total += 1
            print(f"    {'[OK]' if falling else '[  ]'} ③ 美元指数22日动量转负（当前{cur:.2f} < 22日前{prev:.2f}）")
    if "BAMLH0A0HYM2" in macro_data:
        hy = macro_data["BAMLH0A0HYM2"]
        if len(hy) >= 22:
            cur = float(hy.iloc[-1]["value"])
            prev = float(hy.iloc[-22]["value"])
            stable = cur <= prev + 0.1  # 利差未扩大超过 10bp
            if stable:
                triggers_met += 1
            triggers_total += 1
            print(f"    {'[OK]' if stable else '[  ]'} ④ 高收益债利差稳定（当前{cur:.2f}%，22日前{prev:.2f}%）")

    print(f"\n    达成: {triggers_met}/{triggers_total}")
    if triggers_met < triggers_total:
        print(f"    \033[1;31m未全部达成前，雷打不动保持防御。禁止加仓、禁止定投恢复。\033[0m")
    else:
        print(f"    \033[1;32m全部达成！可考虑切换至进攻模式。\033[0m")
    print(f"{'─'*60}")


# ══════════════════════════════════════════════════════════════════════════════
# 输出
# ══════════════════════════════════════════════════════════════════════════════

def build_fund_summary(
    funds: pd.DataFrame,
    fund_data: dict[str, pd.DataFrame],
    shadow_scores: dict[str, tuple[int, list[str]]] | None = None,
) -> str:
    lines: list[str] = []
    for _, row in funds.iterrows():
        code = str(row["fund_code"])
        name = str(row["fund_name"])
        if code not in fund_data:
            lines.append(f"- {name}({code}): 数据缺失")
            continue
        nav_df = fund_data[code]
        nav = nav_df["nav"]
        latest = float(nav.iloc[-1])
        ret_1y = latest / float(nav.iloc[-min(252, len(nav))]) - 1 if len(nav) > 252 else 0.0
        metrics = calc_risk_metrics(nav_df)
        sharpe = metrics.get("sharpe", 0.0)
        dd = metrics.get("max_drawdown", 0.0)
        aum = row.get("aum_billion")
        aum_str = f"{aum:.1f}亿" if pd.notna(aum) else "未知"
        shadow_str = ""
        if shadow_scores and code in shadow_scores:
            score, matched = shadow_scores[code]
            if score > 0:
                names = ", ".join(m.split("→")[1] for m in matched[:3])
                shadow_str = f", XLY重合{score}({names})"
        _, mgr_tag = classify_manager_importance(str(row.get("fund_type", "")), name)
        lines.append(f"- {name}({code}): [{mgr_tag}] 规模{aum_str}, 最新{latest:.4f}, 1年{ret_1y:+.1%}, Sharpe={sharpe:.2f}, 回撤{dd:.1%}{shadow_str}")
    return "\n".join(lines)


def print_result(
    signal: str,
    reason: str,
    allocation: dict[str, float] | None,
    funds: pd.DataFrame,
    shadow_scores: dict[str, tuple[int, list[str]]] | None = None,
) -> None:
    color = "\033[1;32m" if signal == "进攻" else "\033[1;31m"
    reset = "\033[0m"

    print(f"\n{'='*60}")
    print(f"  宏观信号: {color}【{signal}】{reset}")
    print(f"  判断依据: {reason[:300]}")
    print(f"{'='*60}")

    if shadow_scores:
        top_shadow = [(c, s, m) for c, (s, m) in shadow_scores.items() if s > 0]
        if top_shadow:
            print(f"\n  XLY 可选消费龙头匹配:")
            for code, score, matched in sorted(top_shadow, key=lambda x: -x[1]):
                name = funds.loc[funds["fund_code"] == code, "fund_name"].values
                name = name[0] if len(name) > 0 else code
                names = ", ".join(m.split("→")[1] for m in matched[:4])
                print(f"    ★ {name}({code}): 重合{score} ({names})")

    if signal == "进攻" and allocation:
        print(f"\n  Max Sharpe 配置建议 (bounds 5%-40%):")
        for code, amount in sorted(allocation.items(), key=lambda x: -x[1]):
            name = funds.loc[funds["fund_code"] == code, "fund_name"].values
            name = name[0] if len(name) > 0 else code
            shadow_tag = ""
            if shadow_scores and code in shadow_scores:
                s, _ = shadow_scores[code]
                if s > 0:
                    shadow_tag = f" ★XLY{s}"
            print(f"    {name}({code}): {amount:.0f} 元{shadow_tag}")
    elif signal == "进攻":
        print("  ⚠ 无足够数据计算优化配置")


# ══════════════════════════════════════════════════════════════════════════════
# CLI
# ══════════════════════════════════════════════════════════════════════════════

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="宏观量化监控")
    p.add_argument("--skip-llm", action="store_true", help="跳过LLM，纯规则判断")
    p.add_argument("--topup", type=float, default=5000.0, help="可用于配置的总金额（元）")
    p.add_argument("--dry-run", action="store_true", help="只输出建议")
    p.add_argument("--no-filter", action="store_true", help="跳过基金筛选，用 config.FUNDS")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    today = date.today().isoformat()

    print(f"宏观量化监控 | {today}")
    print(f"{'='*60}")

    # ── Step 1: 基金筛选 ──────────────────────────────────────────────────────
    macro_data: dict[str, pd.DataFrame] = {}
    if args.no_filter:
        print("\n[1/6] 使用 config.FUNDS（跳过筛选）")
        fund_df = pd.DataFrame([{"fund_code": f["code"], "fund_name": f["name"], "fund_type": "QDII"} for f in FUNDS])
        fund_codes = fund_df["fund_code"].tolist()
    else:
        print("\n[1/6] 基金筛选：规模5-50亿、成立>3年...")
        qdii = fetch_qdii_list()
        rank = fetch_fund_rank()
        manager = fetch_manager_size()
        if qdii.empty:
            print("⚠ 获取基金列表失败")
            return

        fund_df = hard_filter(qdii, rank, manager)
        print(f"   硬过滤后: {len(fund_df)} 只")

        # 提前拉取宏观数据，供多因子动态权重使用
        macro_data = fetch_all_macro()

        if len(fund_df) > TOP_N_MAX:
            print(f"   超过{TOP_N_MAX}只，多因子动态打分...")
            fund_df = score_and_rank_funds(fund_df, TOP_N_MAX, macro_data)

        fund_codes = fund_df["fund_code"].tolist()
        print(f"   最终候选: {len(fund_codes)} 只")
        for _, row in fund_df.iterrows():
            aum = row.get("aum_billion", 0)
            universe = row.get("universe", "")
            print(f"     {row['fund_name']}({row['fund_code']}) 规模{aum:.1f}亿 [{universe}]")

    # ── Step 2: 持仓纯度检查 + 影子匹配 ─────────────────────────────────────
    shadow_scores: dict[str, tuple[int, list[str]]] = {}
    if not args.skip_llm and not args.no_filter:
        print("\n[2/6] LLM 持仓纯度检查 + XLY 影子匹配...")
        passed, shadow_scores = check_purity_batch(fund_df)
        # 打印影子匹配结果
        for code, (score, matched) in sorted(shadow_scores.items(), key=lambda x: -x[1][0]):
            if score > 0:
                print(f"    ★ {code} XLY重合{score}: {', '.join(matched[:3])}")
        if passed:
            fund_df = fund_df[fund_df["fund_code"].isin(passed)].reset_index(drop=True)
            fund_codes = passed
            print(f"   纯度检查通过: {len(fund_codes)} 只")
        else:
            print("   ⚠ 纯度检查无结果，保留全部")
    else:
        print("\n[2/6] 跳过纯度检查")

    if not fund_codes:
        print("⚠ 无候选基金，退出")
        return

    # ── Step 2.5: 聪明钱信号面板 ─────────────────────────────────────────────
    print("\n[2.5/7] 聪明钱信号面板:")

    # ① XLY 海外聪明钱动量
    xly_signal = xly_momentum_signal()
    print(f"  ① XLY 海外聪明钱: {xly_signal['detail']}")
    if xly_signal["signal"] == "bullish":
        print(f"    → 进攻加成：海外资金涌入可选消费，★XLY 标签基金优先加仓")
    elif xly_signal["signal"] == "panic_outflow":
        print(f"    → 防御警告：海外资金撤离可选消费，即使信号为进攻也要谨慎")

    # ② 社保国家队安全气囊（含时间衰减）
    quarter_decay = compute_quarter_decay()
    print(f"    季报衰减系数: {quarter_decay:.2f}（距披露截止{(1-quarter_decay)/0.2*30:.0f}天）")
    ssf_overlap: dict[str, tuple[int, list[str]]] = {}
    for _, row in fund_df.iterrows():
        code = row["fund_code"]
        holdings_names = []
        if code in shadow_scores:
            _, matched_detail = shadow_scores[code]
            holdings_names = [m.split("→")[0] for m in matched_detail]
        count, matched_stocks = ssf_overlap_score(holdings_names)
        if count > 0:
            ssf_overlap[code] = (count, matched_stocks)
    if ssf_overlap:
        print(f"  ② 社保国家队安全气囊:")
        for code, (count, stocks) in sorted(ssf_overlap.items(), key=lambda x: -x[1][0]):
            name = fund_df[fund_df["fund_code"] == code]["fund_name"].iloc[0] if code in fund_df["fund_code"].values else code
            effective = int(count * quarter_decay)
            decay_tag = f" (衰减后{effective})" if quarter_decay < 1.0 else ""
            print(f"    ★ {name}({code}): [国家队重合:{count}]{decay_tag} — {', '.join(stocks[:3])}")
    else:
        print(f"  ② 社保重合: 无匹配（需基金持仓数据）")

    # ③ 溢价排雷
    print(f"  ③ 溢价排雷:")
    premium_checked = False
    for _, row in fund_df.iterrows():
        code = row["fund_code"]
        # 从 fund_data 获取溢价数据
        if code in fund_data:
            df = fund_data[code]
            if "qdii_premium_pct" in df.columns:
                latest_premium = df["qdii_premium_pct"].iloc[-1]
                ret_60d = df["nav"].pct_change(60).iloc[-1] if len(df) >= 60 else None
                level, desc = premium_defense_level(latest_premium, ret_60d)
                icon = {"safe": "✓", "caution": "⚠", "danger": "⛔", "evacuate": "🚨"}.get(level, "")
                print(f"    {icon} {row['fund_name']}({code}): {desc}")
                premium_checked = True
    if not premium_checked:
        print(f"    无溢价数据")

    # ── Step 3: FRED 数据（已在 Step 1 拉取，此处仅打印） ──────────────────────
    print("\n[3/7] FRED 宏观数据:")
    if not macro_data:
        macro_data = fetch_all_macro()

    dgs10_value: float | None = None
    if "DGS10" in macro_data:
        dgs10_value = float(macro_data["DGS10"].iloc[-1]["value"])
        print(f"   DGS10 = {dgs10_value:.2f}%")

    # ── Step 4: 拉取基金净值 + 宏观研判 ───────────────────────────────────────
    print("\n[4/7] 拉取基金净值...")
    fund_data: dict[str, pd.DataFrame] = {}
    for code in fund_codes:
        nav_df = fetch_fund_nav(code, years=3)
        if nav_df is not None:
            fund_data[code] = nav_df

    fund_summary = build_fund_summary(fund_df, fund_data, shadow_scores)
    print(fund_summary)

    print("\n[5/7] 宏观研判...")
    if args.skip_llm:
        signal, reason = rule_based_signal(macro_data) if macro_data else ("未知", "无数据")
        print(f"  规则判断: {signal}")
    else:
        prompt = build_macro_prompt(macro_data, fund_summary)
        try:
            llm_output = llm_chat(system=MACRO_SYSTEM, user=prompt)
            signal, reason = parse_signal(llm_output)
            print(f"  LLM: {signal}")
            print(f"  {reason[:200]}")
        except Exception as exc:
            print(f"  ⚠ LLM 失败: {exc}，回退规则")
            signal, reason = rule_based_signal(macro_data) if macro_data else ("未知", "无数据")

    # ── Step 5: 优化 ──────────────────────────────────────────────────────────
    allocation: dict[str, float] | None = None
    if signal == "进攻" and fund_data:
        print("\n  进攻信号 → Max Sharpe 优化...")
        name_map = dict(zip(fund_df["fund_code"], fund_df["fund_name"]))
        allocation = optimize_portfolio(fund_data, args.topup, dgs10_value, name_map)

    # ── Step 6: 风控 ──────────────────────────────────────────────────────────
    print("\n[6/7] 风控检查...")
    alerts = check_take_profit(signal, fund_codes if args.no_filter else None)

    print_result(signal, reason, allocation, fund_df, shadow_scores)

    # 防御信号 → 输出行动清单
    if signal == "防御":
        print_defense_plan(fund_codes, macro_data, fund_data, shadow_scores)

    if not alerts:
        print("\n  无止盈触发。")

    # 保存
    RESULTS_DIR.mkdir(exist_ok=True)
    result_path = RESULTS_DIR / f"macro_monitor_{today}.csv"
    # 构建影子匹配摘要
    shadow_summary_parts: list[str] = []
    for code, (score, matched) in sorted(shadow_scores.items(), key=lambda x: -x[1][0]):
        if score > 0:
            shadow_summary_parts.append(f"{code}:{score}")
    shadow_summary = "|".join(shadow_summary_parts) if shadow_summary_parts else "无"
    # 构建配置摘要
    alloc_str = ""
    if allocation:
        alloc_str = "|".join(f"{c}:{a:.0f}" for c, a in sorted(allocation.items(), key=lambda x: -x[1]))
    try:
        pd.DataFrame([{
            "date": today,
            "signal": signal,
            "reason": reason[:200],
            "funds_count": len(fund_codes),
            "xly_shadow_match": shadow_summary,
            "allocation": alloc_str or "无",
            "take_profit_alerts": len(alerts),
        }]).to_csv(result_path, index=False, encoding="utf-8-sig")
        print(f"\n结果已保存: {result_path}")
    except PermissionError:
        alt_path = RESULTS_DIR / f"macro_monitor_{today}_new.csv"
        pd.DataFrame([{
            "date": today,
            "signal": signal,
            "reason": reason[:200],
            "funds_count": len(fund_codes),
            "xly_shadow_match": shadow_summary,
            "allocation": alloc_str or "无",
            "take_profit_alerts": len(alerts),
        }]).to_csv(alt_path, index=False, encoding="utf-8-sig")
        print(f"\n结果已保存: {alt_path}")


if __name__ == "__main__":
    main()
