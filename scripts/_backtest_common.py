"""回测共享逻辑：三个回测脚本的公共常量和函数。"""

from __future__ import annotations

import numpy as np
import pandas as pd
from pathlib import Path
import sys

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

import logging as _logging

from core.config import DATA_DIR
from core.metrics import classify_nav_basis, select_nav_series, validate_nav_dataframe

log = _logging.getLogger(__name__)

NAV_DIR = DATA_DIR / "historical" / "nav"
UNIVERSE_FILE = DATA_DIR / "historical" / "funds_universe.csv"
HOLDINGS_FILE = DATA_DIR / "reports" / "fund_holdings.csv"

# 证监会行业名 → 主题行业名映射
CSRC_TO_THEMATIC: dict[str, str] = {
    "通信": "科技", "电子": "科技", "计算机": "科技", "传媒": "科技",
    "电力设备": "新能源", "汽车": "新能源", "机械设备": "新能源",
    "食品饮料": "消费", "商贸零售": "消费",
    "医药生物": "医药",
    "国防军工": "军工",
    "银行": "金融", "非银金融": "金融", "房地产": "金融",
    "建筑材料": "基建", "建筑装饰": "基建", "交通运输": "基建",
    "钢铁": "基建", "有色金属": "基建", "石油石化": "基建",
    "环保": "环保", "公用事业": "环保",
}

QDII_KEYWORDS = ("QDII", "恒生", "港股", "全球", "海外", "标普", "纳斯达克", "DAX", "美元债")

FUND_SECTOR_KEYWORDS: dict[str, tuple[str, ...]] = {
    "新能源": ("新能源", "碳中和", "锂", "电池", "光伏", "风电", "储能", "充电桩", "电动车"),
    "科技": ("半导体", "芯片", "AI", "人工智能", "算力", "云计算", "软件", "数字经济", "互联网", "科技"),
    "消费": ("消费", "零售", "汽车", "家电", "餐饮", "旅游"),
    "基建": ("基建", "铁路", "公路", "水利", "城建"),
    "医药": ("医药", "医疗", "创新药", "疫苗", "生物", "健康"),
    "金融": ("银行", "保险", "券商", "地产", "房地产"),
    "军工": ("军工", "国防", "航天", "航空"),
    "农业": ("农业", "种业", "粮食", "畜牧", "渔业"),
    "环保": ("环保", "碳中和", "碳达峰", "污染治理"),
    "数字经济": ("数字经济", "数据要素", "数字人民币", "智慧城市"),
}

QUALITY_WEIGHTS: dict[str, tuple[float, int]] = {
    "sharpe": (0.25, 1),
    "calmar": (0.20, 1),
    "max_dd": (0.15, -1),
    "volatility": (0.10, -1),
    "consistency": (0.15, 1),
    "ann_ret": (0.15, 1),
}


def load_universe() -> pd.DataFrame:
    if not UNIVERSE_FILE.exists():
        return pd.DataFrame()
    df = pd.read_csv(UNIVERSE_FILE)
    df["code6"] = df["code"].astype(str).str.zfill(6)
    return df


def load_nav(code: str) -> pd.Series | None:
    f = NAV_DIR / f"{code}.csv"
    if not f.exists():
        return None
    try:
        df = validate_nav_dataframe(pd.read_csv(f), context=f"load_nav:{f}")
        selection = select_nav_series(df, usage="return_metric", context=f"load_nav:{f}")
        basis = classify_nav_basis(df, context=f"load_nav:{f}")
    except Exception as e:
        log.debug("NAV加载失败 %s: %s", code, e)
        return None
    if len(df) < 60:
        return None
    series = selection.series
    metadata = selection.to_metadata()
    metadata.update(
        {
            "source_column": selection.selected_column,
            "nav_basis_used": basis["nav_basis_used"],
            "return_basis": basis["return_basis"],
            "return_basis_candidate": basis["return_basis_candidate"],
            "research_only": basis["research_only"],
            "production_allowed": basis["production_allowed"],
            "degraded": basis["degraded"],
            "degraded_reason": basis["degraded_reason"],
        }
    )
    series.attrs["nav_selection"] = metadata
    series.attrs["selected_column"] = selection.selected_column
    series.attrs["source_column"] = selection.selected_column
    series.attrs["nav_basis_used"] = basis["nav_basis_used"]
    series.attrs["return_basis"] = basis["return_basis"]
    series.attrs["return_basis_candidate"] = basis["return_basis_candidate"]
    series.attrs["research_only"] = basis["research_only"]
    series.attrs["production_allowed"] = basis["production_allowed"]
    series.attrs["degraded"] = basis["degraded"]
    series.attrs["degraded_reason"] = basis["degraded_reason"]
    return series


def classify_fund_sector(name: str) -> str | None:
    for sector, keywords in FUND_SECTOR_KEYWORDS.items():
        if any(kw in name for kw in keywords):
            return sector
    return None


def get_monthly_return(nav: pd.Series, year: int, month: int) -> float | None:
    mask = (nav.index.year == year) & (nav.index.month == month)
    month_data = nav[mask]
    if len(month_data) < 2:
        return None
    return float(month_data.iloc[-1] / month_data.iloc[0] - 1)


def month_end(year: int, month: int) -> pd.Timestamp:
    """返回指定月份最后一天。"""
    return pd.Timestamp(f"{year}-{month:02d}-01") + pd.offsets.MonthEnd(0)


def compute_quality_score_raw(
    nav: pd.Series,
    as_of: pd.Timestamp,
    min_days: int = 120,
    lookback_days: int = 504,
) -> float | None:
    """计算原始质量评分（未归一化）。

    Args:
        nav: NAV序列。
        as_of: 截止日期。
        min_days: 最少天数。
        lookback_days: 回看窗口（默认504天≈2年），避免新老基金评分不可比。
    """
    sub = nav[nav.index <= as_of]
    if len(sub) < min_days:
        return None
    if lookback_days > 0 and len(sub) > lookback_days:
        sub = sub.iloc[-lookback_days:]
    arr = sub.values.astype(float)
    n = len(arr)
    dr = np.diff(arr) / np.clip(arr[:-1], 1e-10, None)
    years = n / 252

    ann_ret = (arr[-1] / arr[0]) ** (1 / max(years, 0.1)) - 1
    ann_vol = float(np.std(dr, ddof=1) * np.sqrt(252))
    peak = np.maximum.accumulate(arr)
    dd = (arr - peak) / np.clip(peak, 1e-10, None)
    max_dd = float(np.min(dd))
    sharpe = (ann_ret - 0.02) / ann_vol if ann_vol > 0 else 0
    calmar = ann_ret / abs(max_dd) if abs(max_dd) > 1e-8 else 0
    monthly_ret = np.array([arr[min(i + 20, n - 1)] / arr[i] - 1 for i in range(0, n - 20, 20)])
    consistency = float(np.mean(monthly_ret > 0)) if len(monthly_ret) > 3 else 0.5

    raw = {
        "sharpe": sharpe, "calmar": calmar, "max_dd": max_dd,
        "volatility": ann_vol, "consistency": consistency, "ann_ret": ann_ret,
    }
    return sum(w * raw.get(name, 0) * d for name, (w, d) in QUALITY_WEIGHTS.items())


def compute_quality_scores_normalized(
    nav_cache: dict[str, pd.Series],
    codes: list[str],
    as_of: pd.Timestamp,
    lookback_days: int = 504,
) -> dict[str, float]:
    """批量计算质量评分并做截面百分位归一化（0-1）。"""
    raw: dict[str, float] = {}
    for code in codes:
        nav = nav_cache.get(code)
        if nav is None:
            continue
        score = compute_quality_score_raw(nav, as_of, lookback_days=lookback_days)
        if score is not None:
            raw[code] = score

    if len(raw) < 3:
        return raw

    sorted_codes = sorted(raw, key=lambda c: raw[c])
    n = len(sorted_codes)
    result: dict[str, float] = {}
    for i, code in enumerate(sorted_codes):
        result[code] = i / max(n - 1, 1)
    return result


def load_holdings() -> pd.DataFrame:
    """加载 fund_holdings.csv，标准化代码格式。

    Returns:
        DataFrame[fund_code, stock_code, stock_name, weight_pct]，代码6位补零。
        文件不存在时返回空DataFrame。
    """
    if not HOLDINGS_FILE.exists():
        return pd.DataFrame()
    df = pd.read_csv(HOLDINGS_FILE, dtype={"fund_code": str, "stock_code": str})
    df["fund_code"] = df["fund_code"].str.zfill(6)
    df["stock_code"] = df["stock_code"].str.zfill(6)
    df["weight_pct"] = pd.to_numeric(df["weight_pct"], errors="coerce").fillna(0.0)
    return df


def map_sectors_to_thematic(csrc_sectors: list[str]) -> list[str]:
    """证监会行业名列表 → 主题行业名列表（去重保序）。

    Args:
        csrc_sectors: 证监会行业名，如 ["通信", "电子", "汽车"]。

    Returns:
        主题行业名列表，如 ["科技", "新能源"]。无法映射的行业被丢弃。
    """
    seen: set[str] = set()
    result: list[str] = []
    for s in csrc_sectors:
        thematic = CSRC_TO_THEMATIC.get(s)
        if thematic and thematic not in seen:
            seen.add(thematic)
            result.append(thematic)
    return result


_REGIMES_CACHE: pd.DataFrame | None = None


def classify_market_regime(
    nav_series: pd.Series,
    window: int = 60,
    use_core_regime: bool = True,
) -> str:
    """市场状态分类（双信号：3月动量+3月回撤）。

    Args:
        nav_series: 市场指数 NAV。
        window: 回看窗口（仅 use_core_regime=False 时生效）。
        use_core_regime: 是否使用 core.regime 模块。
                         True → 返回 "bull"/"bear"/"neutral"
                         False → 返回 "strong_bull"/"panic"/"normal"（旧逻辑）

    Returns:
        市场状态字符串。

    边界校验:
        - nav_series 长度不足 → 返回 "neutral"/"normal"
    """
    if use_core_regime:
        try:
            global _REGIMES_CACHE
            from core.regime import load_regimes, get_regime
            if _REGIMES_CACHE is None:
                _REGIMES_CACHE = load_regimes()
            regimes = _REGIMES_CACHE
            if not regimes.empty:
                dt = nav_series.index[-1] if not nav_series.empty else pd.Timestamp.now()
                r = get_regime(regimes, dt)
                return r if r in ("bull", "bear", "neutral") else "neutral"
        except Exception as e:
            log.debug("core.regime 加载失败，回退到本地计算: %s", e)
        # 回退：双信号（与core.regime一致）
        if len(nav_series) < 60:
            return "neutral"
        recent = nav_series.iloc[-60:]
        mom_3m = float(recent.iloc[-1] / recent.iloc[0] - 1) * 100
        peak = float(recent.cummax().iloc[-1])
        max_dd = (float(recent.iloc[-1]) / peak - 1) * 100 if peak > 0 else 0
        if max_dd < -10:  # bear: 回撤触发
            return "bear"
        if mom_3m > 15:   # bull: 动量触发
            return "bull"
        return "neutral"

    # 旧逻辑（保留兼容）
    if len(nav_series) < window:
        return "normal"
    recent = nav_series.iloc[-window:]
    ret_60d = float(recent.iloc[-1] / recent.iloc[0] - 1)
    vol = float(recent.pct_change().dropna().std() * np.sqrt(252))

    if ret_60d > 0.15 and vol < 0.25:
        return "strong_bull"
    if ret_60d < -0.10 or vol > 0.35:
        return "panic"
    return "normal"
