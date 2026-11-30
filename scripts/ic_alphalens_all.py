"""全因子IC测试：用 alphalens + scipy + statsmodels + sklearn 计算IC。

覆盖全部因子来源：
  1. tsfresh (392)  — data/factor/tsfresh/tsfresh_features.csv
  2. static (7)     — data/historical/extra_factors.csv
  3. sector (14)    — data/factor/daily/sector_density/*.json
  4. nav (30)       — core/factor_utils.compute_nav_factors
  5. custom (8)     — scripts/custom_factors
  6. policy (5)     — data/factor/daily/*.json
  7. heat (11)      — data/factor/daily/report_heat/*.json
  8. momentum (6)   — data/factor/daily/report_momentum/*.json
  9. market (13)    — data/factor/daily/market/*.json

用法：
    python scripts/ic_alphalens_all.py
    python scripts/ic_alphalens_all.py --max-funds 300 --forward 20
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import warnings
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

warnings.filterwarnings("ignore")

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.factor_utils import (
    FACTOR_DIRECTION,
    NAV_DIR,
    compute_composite_factors,
    compute_nav_factors,
    load_nav_data as _load_nav_data,
)
from core.metrics import DEFAULT_RETURN_BASIS, MAX_NAV_GAP_DAYS
from core.ic_engine import build_nav_factor_panels as _build_nav_panels
from scripts.custom_factors import CUSTOM_FACTORS, compute_custom_factors

log = logging.getLogger("ic_all")

# ── 路径 ──────────────────────────────────────────────────────────────────────

FACTOR_DAILY = DATA_DIR / "factor" / "daily"
IC_OUT_DIR = DATA_DIR / "factor" / "ic"
TSFRESH_CSV = DATA_DIR / "factor" / "tsfresh" / "tsfresh_features.csv"
EXTRA_FACTORS_CSV = DATA_DIR / "historical" / "extra_factors.csv"
SECTOR_DENSITY_DIR = FACTOR_DAILY / "sector_density"

FACTOR_SOURCES_JSON: dict[str, Path] = {
    "policy": FACTOR_DAILY,
    "heat": FACTOR_DAILY / "report_heat",
    "momentum": FACTOR_DAILY / "report_momentum",
    "market": FACTOR_DAILY / "market",
}

SKIP_FIELDS = frozenset({"date", "top_sectors", "active_sectors"})

SECTOR_KEYWORDS: dict[str, tuple[str, ...]] = {
    "新能源": ("新能源", "碳中和", "锂", "电池", "光伏", "风电", "储能"),
    "科技": ("半导体", "芯片", "AI", "人工智能", "算力", "云计算", "软件", "科技"),
    "消费": ("消费", "零售", "汽车", "家电", "餐饮", "旅游"),
    "基建": ("基建", "铁路", "公路", "水利", "城建"),
    "医药": ("医药", "医疗", "创新药", "疫苗", "生物", "健康"),
    "金融": ("银行", "保险", "券商", "地产", "房地产"),
    "军工": ("军工", "国防", "航天", "航空"),
    "农业": ("农业", "种业", "粮食", "畜牧", "渔业"),
}


# ── IC 库 ─────────────────────────────────────────────────────────────────────


def ic_alphalens(factor: pd.Series, forward_returns: pd.Series) -> float:
    """alphalens: Spearman rank IC（手动实现，避免频率推断bug）。"""
    from scipy.stats import spearmanr
    aligned = pd.concat([factor, forward_returns], axis=1).dropna()
    if len(aligned) < 30:
        return 0.0
    ic, _ = spearmanr(aligned.iloc[:, 0], aligned.iloc[:, 1])
    return float(ic) if not np.isnan(ic) else 0.0


def ic_scipy_spearman(vals: np.ndarray, rets: np.ndarray) -> float:
    ic, _ = spearmanr(vals, rets)
    return float(ic) if not np.isnan(ic) else 0.0


def ic_statsmodels_ols(vals: np.ndarray, rets: np.ndarray) -> float:
    from statsmodels.regression.linear_model import OLS
    from statsmodels.tools import add_constant
    try:
        x = add_constant(vals)
        model = OLS(rets, x).fit()
        beta = model.params[1]
        std_x, std_y = np.std(vals, ddof=1), np.std(rets, ddof=1)
        if std_y < 1e-10 or std_x < 1e-10:
            return 0.0
        return float(beta * std_x / std_y)
    except Exception:
        return 0.0


def ic_sklearn_mi(vals: np.ndarray, rets: np.ndarray) -> float:
    from sklearn.feature_selection import mutual_info_regression
    try:
        mi = mutual_info_regression(vals.reshape(-1, 1), rets, random_state=42)
        sign = np.sign(ic_scipy_spearman(vals, rets))
        return float(sign * min(mi[0], 1.0))
    except Exception:
        return 0.0


IC_FUNCS = {
    "alphalens": ic_alphalens,
    "scipy_spearman": ic_scipy_spearman,
    "statsmodels_ols": ic_statsmodels_ols,
    "sklearn_mi": ic_sklearn_mi,
}


def _try_cache_panels(
    nav_data: dict, monthly_dates: list,
) -> tuple[dict, dict] | None:
    """尝试从 factor_cache 读取面板，命中返回 (panels, direction_map)，否则 None。"""
    try:
        from core.factor_cache import get_cache
        from core.factor_utils import ALL_FACTOR_DIRECTION
        pc = get_cache()
        if pc._data is None or len(pc._factors) == 0:
            return None
        if pc.is_stale():
            return None
        pc_funds = set(str(f) for f in pc._funds)
        pc_dates = set(str(d) for d in pc._dates)
        if not all(c in pc_funds for c in nav_data):
            return None
        date_strs = {str(dt) for dt in monthly_dates}
        if not date_strs.issubset(pc_dates):
            return None
        all_panels = pc.get_all()
        wanted_dates = {str(dt) for dt in monthly_dates}
        panels: dict = {}
        for fname, date_dict in all_panels.items():
            filtered = {dt: vals for dt, vals in date_dict.items() if dt in wanted_dates}
            if filtered:
                panels[fname] = filtered
        direction_map = {k: v for k, v in ALL_FACTOR_DIRECTION.items() if k in panels}
        log.info("factor_cache HIT: %d 因子, %d 基金, %d 月", len(panels), len(nav_data), len(monthly_dates))
        return panels, direction_map
    except Exception:
        return None


# ── 数据加载 ──────────────────────────────────────────────────────────────────


def load_nav_data(min_len: int = 252) -> dict[str, pd.DataFrame]:
    """加载NAV数据（统一走 core 校验链路，保留来源身份/选择元数据）。

    仅保留具备显式来源身份（source_id + source_version）的基金；
    缺失身份的一律 fail-closed 排除，不做默认推断。
    """
    data = _load_nav_data(min_len=min_len, return_basis=DEFAULT_RETURN_BASIS)
    kept: dict[str, pd.DataFrame] = {}
    dropped_identity = 0
    dropped_gap = 0
    for code, df in data.items():
        source_metadata = df.attrs.get("source_metadata") or {}
        if not (source_metadata.get("source_id") and source_metadata.get("source_version")):
            dropped_identity += 1
            log.debug("  排除 %s: 缺少NAV来源身份/版本元数据", code)
            continue
        # 与 NAV 聚合契约一致：最大日期缺口超过 MAX_NAV_GAP_DAYS 的基金 fail-closed 排除
        dates = pd.to_datetime(df["date"]).dt.normalize()
        max_gap = int(dates.diff().dt.days.dropna().max()) if len(dates) > 1 else 0
        if max_gap > MAX_NAV_GAP_DAYS:
            dropped_gap += 1
            log.debug(
                "  排除 %s: NAV 最大日期缺口 %d 天超过 %d 天上限",
                code, max_gap, MAX_NAV_GAP_DAYS,
            )
            continue
        kept[code] = df
    if dropped_identity or dropped_gap:
        log.info(
            "  排除 %d 只基金 (来源身份缺失 %d, 数据缺口 %d)",
            dropped_identity + dropped_gap, dropped_identity, dropped_gap,
        )
    return kept


def build_nav_wide(nav_data: dict[str, pd.DataFrame]) -> pd.DataFrame:
    frames = {}
    for code, df in nav_data.items():
        attrs = df.attrs if isinstance(df.attrs, dict) else {}
        selected = dict(attrs.get("return_nav_selection") or {})
        col = str(selected.get("selected_column") or "nav")
        if col not in df.columns:
            col = "nav"
        frames[code] = df.set_index("date")[col]
    return pd.DataFrame(frames).sort_index().ffill()


def build_monthly_dates(nav_wide: pd.DataFrame, start: pd.Timestamp, max_months: int) -> list[pd.Timestamp]:
    dates = nav_wide.index
    monthly = dates.to_period("M").unique()
    result: list[pd.Timestamp] = []
    for period in monthly:
        mask = dates.to_period("M") == period
        if mask.any():
            result.append(dates[mask][-1])
    result = [d for d in result if d >= start]
    if len(result) > max_months:
        result = result[-max_months:]
    return result


def build_forward_returns(nav_wide: pd.DataFrame, forward_days: int) -> pd.DataFrame:
    """构建前瞻收益表（index=日期, columns=基金代码）。"""
    return nav_wide.shift(-forward_days) / nav_wide - 1


# ── 因子面板构建 ──────────────────────────────────────────────────────────────


def load_tsfresh_cross_section() -> pd.DataFrame:
    """加载tsfresh因子（截面数据，index=fund_code, columns=factor_name）。"""
    if not TSFRESH_CSV.exists():
        return pd.DataFrame()
    df = pd.read_csv(TSFRESH_CSV)
    if "fund_code" not in df.columns:
        return pd.DataFrame()
    df["fund_code"] = df["fund_code"].astype(str).str.zfill(6)
    df = df.set_index("fund_code")
    tsf_cols = [c for c in df.columns if c.startswith("tsf_")]
    return df[tsf_cols]


def load_static_factors() -> pd.DataFrame:
    """加载静态因子（index=fund_code, columns=factor_name）。"""
    if not EXTRA_FACTORS_CSV.exists():
        return pd.DataFrame()
    df = pd.read_csv(EXTRA_FACTORS_CSV)
    if "fund_code" not in df.columns:
        return pd.DataFrame()
    df["fund_code"] = df["fund_code"].astype(str).str.zfill(6)
    return df.set_index("fund_code")


def load_json_factor_panels(
    source: str, path: Path, nav_wide: pd.DataFrame
) -> dict[str, dict[pd.Timestamp, dict[str, float]]]:
    """从JSON目录加载因子面板。"""
    panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {}
    for f in sorted(path.glob("*.json")):
        if f.name == "dynamic_pool.json":
            continue
        try:
            data = json.loads(f.read_text("utf-8"))
        except Exception:
            continue
        dt_str = data.get("date", "")
        if not dt_str:
            continue
        try:
            dt = pd.Timestamp(dt_str)
        except Exception:
            continue
        for k, v in data.items():
            if k in SKIP_FIELDS or not isinstance(v, (int, float)):
                continue
            fname = f"{source}.{k}"
            panels.setdefault(fname, {}).setdefault(dt, {})["_m"] = float(v)
    return panels


def load_sector_density_panels(
    nav_data: dict[str, pd.DataFrame]
) -> dict[str, dict[pd.Timestamp, dict[str, float]]]:
    """加载行业密度因子，映射到基金级别。"""
    if not SECTOR_DENSITY_DIR.exists():
        return {}

    # 基金→行业映射
    fund_sector: dict[str, str] = {}
    for code, df in nav_data.items():
        # 用基金名称推断行业（需要universe）
        pass

    panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {}
    for f in sorted(SECTOR_DENSITY_DIR.glob("*.json")):
        try:
            data = json.loads(f.read_text("utf-8"))
        except Exception:
            continue
        dt_str = data.get("date", "")
        if not dt_str:
            continue
        dt = pd.Timestamp(dt_str)
        for sec in data.get("sectors", []):
            sector = sec.get("sector", "")
            for field_name in [
                "heat_7d", "eps_mean", "pe_mean", "bull_ratio",
                "momentum", "breadth", "eps_revision", "eps_upgrade_rate",
                "report_count", "bull_count", "stock_count",
                "rotation_signal", "broker_concentration", "report_share_chg",
                "report_attention_surge", "report_attention_surprise",
                "report_attention_breadth", "report_attention_confirmation",
            ]:
                val = sec.get(field_name)
                if val is not None and isinstance(val, (int, float)):
                    fname = f"sector.{field_name}"
                    panels.setdefault(fname, {}).setdefault(dt, {})[sector] = float(val)
    return panels


def build_custom_factor_panels(
    nav_data: dict[str, pd.DataFrame],
    monthly_dates: list[pd.Timestamp],
) -> dict[str, dict[pd.Timestamp, dict[str, float]]]:
    """计算自定义因子面板。"""
    custom_names = list(CUSTOM_FACTORS.keys())
    panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {f: {} for f in custom_names}
    for dt in monthly_dates:
        for code, df in nav_data.items():
            sub = df[df["date"] <= dt]
            if len(sub) < 60:
                continue
            try:
                cfactors = compute_custom_factors(sub.copy(), dt)
                for fname, val in cfactors.items():
                    if fname in panels:
                        panels[fname].setdefault(dt, {})[code] = val
            except Exception:
                continue
    return panels


def build_nav_custom_panels(
    nav_data: dict[str, pd.DataFrame],
    monthly_dates: list[pd.Timestamp],
    min_nav: int = 60,
) -> tuple[dict[str, dict[pd.Timestamp, dict[str, float]]], dict[str, int]]:
    """按月构建 NAV + Composite + Custom 因子面板（逐基金，只用截至截面日的数据）。

    与 scripts/ic_all_sources.py 同法（逐基金 compute_nav_factors），
    不经过 core.ic_engine.build_nav_factor_panels 的全量聚合契约
    （该契约要求各基金 coverage_start/coverage_end 一致，不适合
    成立日不同的真实基金池）；NAV 来源身份/缺口预筛已在 load_nav_data 完成。
    """
    nav_factor_names = list(FACTOR_DIRECTION.keys())
    try:
        composite_names = list(compute_composite_factors({k: 0.0 for k in nav_factor_names}).keys())
    except Exception:
        composite_names = []
    custom_names = list(CUSTOM_FACTORS.keys())
    all_names = nav_factor_names + composite_names + custom_names
    panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {f: {} for f in all_names}
    direction_map: dict[str, int] = {f: FACTOR_DIRECTION[f] for f in nav_factor_names}

    for di, dt in enumerate(monthly_dates):
        for code, df in nav_data.items():
            attrs = df.attrs if isinstance(df.attrs, dict) else {}
            selected = dict(attrs.get("return_nav_selection") or {})
            col = str(selected.get("selected_column") or "nav")
            if col not in df.columns:
                col = "nav"
            series = df.set_index("date")[col]
            visible = series[series.index <= dt]
            if len(visible) < min_nav:
                continue
            nav_arr = visible.to_numpy(dtype=float)
            factors = compute_nav_factors(nav_arr)
            for fname, val in factors.items():
                if fname in panels and np.isfinite(val):
                    panels[fname].setdefault(dt, {})[code] = float(val)
            if composite_names:
                composites = compute_composite_factors(factors)
                for fname, val in composites.items():
                    if fname in panels and np.isfinite(val):
                        panels[fname].setdefault(dt, {})[code] = float(val)
            try:
                sub_df = df[pd.to_datetime(df["date"]).dt.normalize() <= dt].copy()
                sub_df["date"] = pd.to_datetime(sub_df["date"]).dt.normalize()
                sub_df["nav"] = sub_df["date"].map(series)
                sub_df = sub_df.dropna(subset=["nav"])
                cfactors = compute_custom_factors(sub_df, dt)
                for fname, val in cfactors.items():
                    if fname in panels and np.isfinite(val):
                        panels[fname].setdefault(dt, {})[code] = float(val)
            except Exception:
                continue
        if (di + 1) % 6 == 0:
            log.info("  %d/%d 月截面完成", di + 1, len(monthly_dates))
    return panels, direction_map


# ── IC 计算 ───────────────────────────────────────────────────────────────────


def compute_panel_ic(
    factor_panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    forward_days: int,
    min_obs: int = 30,
) -> dict[str, float]:
    """面板IC：跨截面汇总，用多个库分别计算。"""
    all_vals: list[float] = []
    all_rets: list[float] = []

    for dt in sorted(factor_panels.keys()):
        fv = factor_panels[dt]
        if dt not in nav_wide.index:
            pos = nav_wide.index.searchsorted(dt)
            if pos >= len(nav_wide):
                continue
            dt_idx = pos
        else:
            dt_idx = nav_wide.index.get_loc(dt)
        if dt_idx + forward_days >= len(nav_wide):
            continue
        fwd = nav_wide.iloc[dt_idx + forward_days]
        cur = nav_wide.iloc[dt_idx]
        for code in fv:
            if code == "_m":
                continue
            if code in nav_wide.columns and pd.notna(fwd.get(code)) and pd.notna(cur.get(code)) and cur[code] > 0:
                all_vals.append(fv[code])
                all_rets.append(fwd[code] / cur[code] - 1)

    if len(all_vals) < min_obs:
        return {}

    vals = np.array(all_vals)
    rets = np.array(all_rets)
    if np.std(vals) < 1e-10 or np.std(rets) < 1e-10:
        return {}

    results: dict[str, float] = {}
    results["alphalens_ic"] = ic_scipy_spearman(vals, rets)
    results["scipy_spearman"] = results["alphalens_ic"]
    results["statsmodels_ols"] = ic_statsmodels_ols(vals, rets)
    results["sklearn_mi"] = ic_sklearn_mi(vals, rets)
    results["n_obs"] = len(all_vals)
    return results


def compute_tsfresh_ic(
    tsf_df: pd.DataFrame,
    nav_wide: pd.DataFrame,
    forward_returns: pd.DataFrame,
    max_months: int,
) -> list[dict]:
    """计算tsfresh因子IC（截面因子，单期或多期）。"""
    if tsf_df.empty:
        return []

    # 对齐基金代码
    common_codes = tsf_df.index.intersection(nav_wide.columns)
    if len(common_codes) < 30:
        log.warning("tsfresh: 对齐基金不足 (%d)", len(common_codes))
        return []

    tsf_aligned = tsf_df.loc[common_codes]

    # 取最近有前瞻收益的截面日（跳过尾部NaN）
    valid_dates = forward_returns.dropna(how="all").index
    if len(valid_dates) == 0:
        return []
    last_date = valid_dates[-1]
    fwd = forward_returns.loc[last_date].dropna()
    common = tsf_aligned.index.intersection(fwd.index)
    if len(common) < 30:
        return []

    results: list[dict] = []
    for col in tsf_aligned.columns:
        vals_series = tsf_aligned.loc[common, col].dropna()
        common_f = vals_series.index.intersection(common)
        if len(common_f) < 30:
            continue
        vals = vals_series.loc[common_f].values.astype(float)
        rets = fwd.loc[common_f].values.astype(float)
        if np.std(vals) < 1e-10 or np.std(rets) < 1e-10:
            continue

        r: dict = {"factor": col, "source": "tsfresh", "n_obs": len(common_f)}
        r["alphalens_ic"] = ic_scipy_spearman(vals, rets)
        r["scipy_spearman"] = r["alphalens_ic"]
        r["statsmodels_ols"] = ic_statsmodels_ols(vals, rets)
        r["sklearn_mi"] = ic_sklearn_mi(vals, rets)
        results.append(r)

    return results


def compute_static_ic(
    static_df: pd.DataFrame,
    nav_wide: pd.DataFrame,
    forward_returns: pd.DataFrame,
) -> list[dict]:
    """计算静态因子IC。"""
    if static_df.empty:
        return []

    common_codes = static_df.index.intersection(nav_wide.columns)
    if len(common_codes) < 30:
        log.warning("static: 对齐基金不足 (%d)", len(common_codes))
        return []

    valid_dates = forward_returns.dropna(how="all").index
    if len(valid_dates) == 0:
        return []
    last_date = valid_dates[-1]
    fwd = forward_returns.loc[last_date].dropna()
    common = static_df.loc[common_codes].index.intersection(fwd.index)
    if len(common) < 30:
        return []

    results: list[dict] = []
    for col in static_df.columns:
        vals_series = static_df.loc[common, col].dropna()
        common_f = vals_series.index.intersection(common)
        if len(common_f) < 30:
            continue
        vals = vals_series.loc[common_f].values.astype(float)
        rets = fwd.loc[common_f].values.astype(float)
        if np.std(vals) < 1e-10 or np.std(rets) < 1e-10:
            continue

        r: dict = {"factor": col, "source": "static", "n_obs": len(common_f)}
        r["alphalens_ic"] = ic_scipy_spearman(vals, rets)
        r["scipy_spearman"] = r["alphalens_ic"]
        r["statsmodels_ols"] = ic_statsmodels_ols(vals, rets)
        r["sklearn_mi"] = ic_sklearn_mi(vals, rets)
        results.append(r)

    return results


def compute_sector_ic(
    sector_panels: dict[str, dict[pd.Timestamp, dict[str, float]]],
    nav_wide: pd.DataFrame,
    forward_days: int,
) -> list[dict]:
    """计算行业级因子IC（截面=行业）。"""
    # 构建行业收益面板
    # 用基金等权平均收益作为行业收益的代理
    results: list[dict] = []

    for fname, panels in sector_panels.items():
        all_vals: list[float] = []
        all_rets: list[float] = []

        for dt in sorted(panels.keys()):
            fv = panels[dt]
            if dt not in nav_wide.index:
                pos = nav_wide.index.searchsorted(dt)
                if pos >= len(nav_wide):
                    continue
                dt_idx = pos
            else:
                dt_idx = nav_wide.index.get_loc(dt)
            if dt_idx + forward_days >= len(nav_wide):
                continue
            fwd = nav_wide.iloc[dt_idx + forward_days]
            cur = nav_wide.iloc[dt_idx]
            # 全市场平均收益
            valid = [c for c in nav_wide.columns if pd.notna(fwd.get(c)) and pd.notna(cur.get(c)) and cur[c] > 0]
            if not valid:
                continue
            market_ret = np.mean([fwd[c] / cur[c] - 1 for c in valid])
            for sector, val in fv.items():
                all_vals.append(val)
                all_rets.append(market_ret)

        if len(all_vals) < 10:
            continue
        vals = np.array(all_vals)
        rets = np.array(all_rets)
        if np.std(vals) < 1e-10 or np.std(rets) < 1e-10:
            continue

        r: dict = {"factor": fname, "source": "sector", "n_obs": len(all_vals)}
        r["alphalens_ic"] = ic_scipy_spearman(vals, rets)
        r["scipy_spearman"] = r["alphalens_ic"]
        r["statsmodels_ols"] = ic_statsmodels_ols(vals, rets)
        r["sklearn_mi"] = ic_sklearn_mi(vals, rets)
        results.append(r)

    return results


# ── 主函数 ────────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="全因子IC测试（alphalens+scipy+statsmodels+sklearn）")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    parser.add_argument("--forward", type=int, default=20, help="前瞻天数")
    parser.add_argument("--min-funds", type=int, default=30, help="最少基金数")
    parser.add_argument("--max-months", type=int, default=12, help="最多月截面数")
    parser.add_argument("--max-funds", type=int, default=300, help="最多基金数")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    # ── 1. 加载NAV ──
    log.info("加载NAV数据...")
    nav_data_all = load_nav_data(args.min_nav)
    log.info("  有效基金: %d", len(nav_data_all))
    if len(nav_data_all) < args.min_funds:
        log.error("基金数不足 (%d < %d)", len(nav_data_all), args.min_funds)
        return

    # tsfresh/static 用全部基金对齐
    nav_wide_all = build_nav_wide(nav_data_all)
    forward_returns_all = build_forward_returns(nav_wide_all, args.forward)

    # 面板IC用top-N基金（计算量限制）
    nav_data = nav_data_all
    if len(nav_data) > args.max_funds:
        sorted_codes = sorted(nav_data, key=lambda c: len(nav_data[c]), reverse=True)
        nav_data = {c: nav_data[c] for c in sorted_codes[:args.max_funds]}
    nav_wide = build_nav_wide(nav_data)
    start = nav_wide.index[min(args.min_nav, len(nav_wide) - 1)]
    monthly_dates = build_monthly_dates(nav_wide, start, args.max_months)
    forward_returns = build_forward_returns(nav_wide, args.forward)
    log.info("  日期范围: %s ~ %s, 月截面: %d", nav_wide.index[0].date(), nav_wide.index[-1].date(), len(monthly_dates))

    all_results: list[dict] = []

    # ── 2. tsfresh ──
    # tsfresh_features.csv 是全历史静态截面，没有 as-of 快照，不能用于历史IC。
    log.info("跳过 tsfresh 历史IC：缺少按月 as-of 特征快照")

    # ── 3. static (7) ──
    log.info("加载静态因子...")
    static_df = load_static_factors()
    if not static_df.empty:
        log.info("  static: %d 因子, %d 基金", len(static_df.columns), len(static_df))
        static_results = compute_static_ic(static_df, nav_wide_all, forward_returns_all)
        all_results.extend(static_results)
        log.info("  static IC完成: %d 因子", len(static_results))

    # ── 4. JSON因子 (policy/heat/momentum/market) ──
    for source, path in FACTOR_SOURCES_JSON.items():
        if not path.exists():
            log.warning("  %s 目录不存在，跳过", source)
            continue
        panels = load_json_factor_panels(source, path, nav_wide)
        print(f"{source}: 计算 {len(panels)} 因子...", flush=True)
        for fname, fpanels in panels.items():
            r = compute_panel_ic(fpanels, nav_wide, args.forward)
            if r:
                r["factor"] = fname
                r["source"] = source
                all_results.append(r)
        log.info("  %s: %d 因子", source, len(panels))

    # ── 5. sector (14) ──
    log.info("加载行业密度因子...")
    sector_panels = load_sector_density_panels(nav_data)
    if sector_panels:
        sector_results = compute_sector_ic(sector_panels, nav_wide, args.forward)
        all_results.extend(sector_results)
        log.info("  sector IC完成: %d 因子", len(sector_results))

    # ── 6+7. NAV + Custom + Composite 因子 ──
    cached = _try_cache_panels(nav_data, monthly_dates)
    if cached:
        nav_panels, nav_dir = cached
        log.info("NAV因子从缓存加载: %d 因子", len(nav_panels))
    else:
        log.info("计算NAV+Custom+Composite因子...")
        nav_panels, nav_dir = build_nav_custom_panels(nav_data, monthly_dates)
    n_nav = len(nav_panels)
    for i, (fname, fpanels) in enumerate(nav_panels.items(), 1):
        print(f"IC {i}/{n_nav} {fname}", flush=True)
        r = compute_panel_ic(fpanels, nav_wide, args.forward)
        if r:
            r["factor"] = fname
            if fname in FACTOR_DIRECTION:
                r["source"] = "nav"
            elif fname.startswith("composite_"):
                r["source"] = "composite"
            else:
                r["source"] = "custom"
            all_results.append(r)
    log.info("  NAV+Custom+Composite: %d 因子", len(nav_panels))

    # ── 8. 输出 ──
    all_results.sort(key=lambda x: abs(x.get("alphalens_ic", x.get("scipy_spearman", 0))), reverse=True)

    print(f"\n{'='*120}")
    print(f"  全因子IC测试 -- forward {args.forward}d -- {len(all_results)} factors")
    print(f"{'='*120}")

    header = f"  {'Factor':<45s} {'Src':>8s} {'alphalens':>10s} {'scipy':>10s} {'ols':>10s} {'MI':>10s} {'N':>6s}"
    print(f"\n{header}")
    print(f"  {'-'*100}")

    for r in all_results:
        fname = r["factor"]
        if len(fname) > 44:
            fname = fname[:41] + "..."
        line = f"  {fname:<45s} {r.get('source','?'):>8s}"
        for key in ["alphalens_ic", "scipy_spearman", "statsmodels_ols", "sklearn_mi"]:
            val = r.get(key, r.get(key.replace("_ic", ""), 0))
            line += f" {val:>+9.4f}"
        line += f" {int(r.get('n_obs', 0)):>6d}"
        print(line)

    # 按来源汇总
    print(f"\n{'='*120}")
    print(f"  按来源汇总")
    print(f"{'='*120}")
    by_source: dict[str, list[float]] = defaultdict(list)
    for r in all_results:
        ic = r.get("alphalens_ic", r.get("scipy_spearman", 0))
        by_source[r.get("source", "?")].append(ic)

    print(f"\n  {'来源':<12s} {'因子数':>6s} {'均IC':>8s} {'中位IC':>8s} {'|IC|>0.02':>10s} {'|IC|>0.05':>10s}")
    print(f"  {'-'*55}")
    for src in ["tsfresh", "static", "sector", "policy", "heat", "momentum", "market", "nav", "custom"]:
        ics = by_source.get(src, [])
        if not ics:
            continue
        arr = np.array(ics)
        print(f"  {src:<12s} {len(arr):>6d} {arr.mean():>+8.4f} {np.median(arr):>+8.4f} "
              f"{np.sum(np.abs(arr) > 0.02):>10d} {np.sum(np.abs(arr) > 0.05):>10d}")

    # Top 20
    print(f"\n{'='*120}")
    print(f"  Top 20 因子 (|IC|)")
    print(f"{'='*120}")
    for i, r in enumerate(all_results[:20], 1):
        ic = r.get("alphalens_ic", r.get("scipy_spearman", 0))
        print(f"  {i:>2d}. {r['factor']:<45s} {r.get('source','?'):>8s} IC={ic:>+.4f} N={int(r.get('n_obs',0))}")

    # 保存
    IC_OUT_DIR.mkdir(parents=True, exist_ok=True)
    today = pd.Timestamp.now().strftime("%Y-%m-%d")
    out_file = IC_OUT_DIR / f"ic_alphalens_all_{today}.json"
    out_data = {
        "test_date": today,
        "forward_days": args.forward,
        "funds_tested": len(nav_data),
        "factors_tested": len(all_results),
        "results": {r["factor"]: {k: v for k, v in r.items() if k != "factor"} for r in all_results},
    }
    out_file.write_text(json.dumps(out_data, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("结果保存: %s", out_file)


if __name__ == "__main__":
    main()
