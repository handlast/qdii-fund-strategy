"""公共因子计算：NAV因子、静态因子、JSON因子、因子方向映射。

消除 ic_rolling_test.py / ic_rolling_audit.py / robust_combine.py 的代码重复。
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from core.config import DATA_DIR
from core.metrics import NAV_CANDIDATE_COLUMNS, select_nav_series, validate_nav_dataframe

log = logging.getLogger(__name__)

# ── 路径 ──────────────────────────────────────────────────────────────────────

HISTORICAL_DIR = DATA_DIR / "historical"
NAV_DIR = HISTORICAL_DIR / "nav"

def load_nav_data(
    min_len: int = 60, max_funds: int = 0,
) -> dict[str, pd.DataFrame]:
    # max_funds > 0 时只加载行数最多的 N 只基金（先扫描行数再加载）。
    if max_funds > 0:
        file_lens: list[tuple[Path, int]] = []
        for f in NAV_DIR.glob('*.csv'):
            try:
                with open(f, encoding='utf-8', errors='replace') as fh:
                    n = sum(1 for _ in fh) - 1
                if n >= min_len:
                    file_lens.append((f, n))
            except Exception:
                continue
        file_lens.sort(key=lambda x: x[1], reverse=True)
        selected = file_lens[:max_funds]
    else:
        selected = [(f, 0) for f in NAV_DIR.glob('*.csv')]

    nav_data: dict[str, pd.DataFrame] = {}
    for f, _ in selected:
        try:
            df = validate_nav_dataframe(pd.read_csv(f), context=f'load_nav_data:{f}')
            if len(df) >= min_len:
                selection = select_nav_series(df, usage='return_metric', context=f'load_nav_data:{f}')
                df.attrs['return_nav_selection'] = selection.to_metadata()
                df.attrs['return_basis'] = selection.return_basis
                df.attrs['dividend_adjusted'] = selection.dividend_adjusted
                nav_data[f.stem] = df
        except Exception:
            continue
    return nav_data


# ── 因子方向映射 ──────────────────────────────────────────────────────────────

FACTOR_DIRECTION: dict[str, int] = {
    "sharpe": 1, "sortino": 1, "calmar": 1, "max_dd": -1,
    "volatility": -1, "ann_ret": 1,
    "mom_1m": 1, "mom_3m": 1, "mom_6m": 1, "mom_12m": 1,
    "mom_weighted": 1, "vol_adj_mom": 1,
    "pain_index": -1, "recovery_speed": 1,
    "dd_frequency": -1, "ulcer_index": -1,
    "max_streak": 1, "consistency": 1, "skewness": 1,
    "omega_ratio": 1, "tail_ratio": 1, "hit_rate": 1,
    "max_dd_duration": -1, "return_autocorr": 1, "hurst": 1,
    "rolling_calmar_2y": 1, "avg_monthly_ret": 1,
    "positive_month_pct": 1, "downside_vol_ratio": -1, "gain_loss_ratio": 1,
}

# 静态因子方向
STATIC_FACTOR_DIRECTION: dict[str, int] = {
    "manager_best_return": 1, "avg_rating": 1, "star5_count": 1,
    "risk_reward_peer_3y": 1, "risk_reward_peer_1y": 1, "sharpe_xq_1y": 1,
    "profit_prob_1y": 1, "profit_prob_3y": 1,
    "fee_rate": -1, "rank_pct_1y": -1, "rank_pct_3m": -1,
}

# 合并
ALL_FACTOR_DIRECTION: dict[str, int] = {**FACTOR_DIRECTION, **STATIC_FACTOR_DIRECTION}

# 兼容旧名（待清理）
FACTOR_DIR = FACTOR_DIRECTION
STATIC_FACTOR_DIR = STATIC_FACTOR_DIRECTION
ALL_FACTOR_DIR = ALL_FACTOR_DIRECTION

SKIP_JSON_FIELDS = frozenset({"date", "top_sectors", "active_sectors"})


# ── NAV因子计算 ───────────────────────────────────────────────────────────────

def compute_nav_factors(
    nav: np.ndarray | pd.Series | pd.DataFrame,
    min_nav: int = 252,
) -> dict[str, float]:
    """从NAV序列计算30个因子。

    Args:
        nav: 净值序列（按日期升序）。传入含 date/NAV 候选列的 DataFrame 时，
            使用 return_metric/momentum 口径选择规则。
        min_nav: 最少天数，不足返回空dict。

    Returns:
        {因子名: 值} 字典，或空dict（数据不足）。
    """
    if isinstance(nav, pd.DataFrame) and 'date' in nav.columns and any(c in nav.columns for c in NAV_CANDIDATE_COLUMNS):
        selection = select_nav_series(nav, usage='momentum', context='compute_nav_factors')
        nav_arr = selection.series.to_numpy(dtype=float)
    elif isinstance(nav, pd.Series):
        nav_arr = pd.to_numeric(nav, errors='coerce').to_numpy(dtype=float)
    else:
        nav_arr = np.asarray(nav, dtype=float)

    nav = nav_arr[np.isfinite(nav_arr)]
    n = len(nav)
    if n < min_nav:
        return {}

    dr = np.diff(nav) / np.clip(nav[:-1], 1e-10, None)
    years = n / 252

    # 基础收益风险
    ann_ret = (nav[-1] / nav[0]) ** (1 / max(years, 0.1)) - 1
    ann_vol = float(np.std(dr, ddof=1) * np.sqrt(252))
    sharpe = (ann_ret - 0.02) / ann_vol if ann_vol > 0 else 0

    # 回撤
    peak = np.maximum.accumulate(nav)
    dd = (nav - peak) / np.clip(peak, 1e-10, None)
    max_dd = float(np.min(dd))
    calmar = ann_ret / abs(max_dd) if abs(max_dd) > 1e-8 else 0

    # Sortino
    ds = dr[dr < 0]
    ds_std = float(np.std(ds, ddof=1) * np.sqrt(252)) if len(ds) > 10 else ann_vol
    sortino = (ann_ret - 0.02) / ds_std if ds_std > 0 else 0

    # 动量
    mom_1m = float(nav[-1] / nav[-20] - 1) if n >= 20 else 0.0
    mom_3m = float(nav[-1] / nav[-60] - 1) if n >= 60 else 0.0
    mom_6m = float(nav[-1] / nav[-120] - 1) if n >= 120 else 0.0
    mom_12m = float(nav[-1] / nav[-252] - 1) if n >= 252 else 0.0
    mom_weighted = 0.5 * mom_12m + 0.3 * mom_6m + 0.2 * mom_3m if n >= 252 else mom_3m
    vol_adj_mom = mom_6m / ann_vol if ann_vol > 0 else 0.0

    # pain_index (回撤面积)
    in_dd = dd < -0.01
    pain = 0.0
    if in_dd.any():
        pain = float(np.mean(np.abs(dd[in_dd])) * np.sum(in_dd) / max(years, 0.5))

    # recovery_speed
    recovery_speeds: list[float] = []
    i = 0
    while i < len(nav):
        if dd[i] >= -0.03:
            i += 1
            continue
        trough_idx = i
        trough_val = dd[i]
        while i < len(nav) and dd[i] < -0.03:
            if dd[i] < trough_val:
                trough_val = dd[i]
                trough_idx = i
            i += 1
        for j in range(trough_idx, len(nav)):
            if nav[j] >= peak[trough_idx]:
                recovery_speeds.append(abs(trough_val) / max(j - trough_idx, 1))
                break
    recovery_speed = float(np.mean(recovery_speeds)) if recovery_speeds else 0.0

    # dd_frequency
    dd_count = 0
    i = 0
    while i < len(nav):
        if dd[i] >= -0.05:
            i += 1
            continue
        dd_count += 1
        while i < len(nav) and dd[i] < -0.05:
            i += 1
    dd_frequency = dd_count / max(years, 0.5)

    # ulcer_index
    ulcer = float(np.sqrt(np.mean(dd ** 2)))

    # 连胜
    monthly_ret = np.array([nav[min(i + 20, n - 1)] / nav[i] - 1 for i in range(0, n - 20, 20)])
    streak = 0
    max_streak = 0
    for r in monthly_ret:
        if r > 0:
            streak += 1
            max_streak = max(max_streak, streak)
        else:
            streak = 0

    # consistency
    consistency = float(np.mean(monthly_ret > 0)) if len(monthly_ret) > 3 else 0.0

    # skewness
    skew = float(np.mean(((dr - np.mean(dr)) / max(np.std(dr), 1e-8)) ** 3))

    # omega_ratio
    gains = dr[dr > 0]
    losses = dr[dr < 0]
    omega = float(np.sum(gains) / abs(np.sum(losses))) if len(losses) > 0 and abs(np.sum(losses)) > 1e-8 else 1.0

    # tail_ratio
    p95 = np.percentile(dr, 95)
    p5 = abs(np.percentile(dr, 5))
    tail_ratio = float(p95 / p5) if p5 > 1e-8 else 1.0

    # hit_rate
    hit_rate = float(np.mean(dr > 0))

    # max_dd_duration
    max_dd_dur = 0
    cur_dur = 0
    for d in dd:
        if d < -0.01:
            cur_dur += 1
            max_dd_dur = max(max_dd_dur, cur_dur)
        else:
            cur_dur = 0

    # return_autocorr
    autocorr = float(np.corrcoef(dr[:-1], dr[1:])[0, 1]) if len(dr) > 60 else 0.0

    # hurst
    def _hurst(rs_data: np.ndarray) -> float:
        if len(rs_data) < 100:
            return 0.5
        lags = [10, 20, 50, 100]
        rs_vals: list[tuple[float, float]] = []
        for lag in lags:
            if lag >= len(rs_data):
                continue
            chunks = [rs_data[i:i + lag] for i in range(0, len(rs_data) - lag, lag)]
            rs_list: list[float] = []
            for chunk in chunks:
                mean_c = np.mean(chunk)
                dev = np.cumsum(chunk - mean_c)
                R = np.max(dev) - np.min(dev)
                S = np.std(chunk, ddof=1)
                if S > 1e-8:
                    rs_list.append(R / S)
            if rs_list:
                rs_vals.append((np.log(lag), np.log(np.mean(rs_list))))
        if len(rs_vals) < 2:
            return 0.5
        x, y = zip(*rs_vals)
        return float(np.polyfit(x, y, 1)[0])

    hurst = _hurst(dr)

    # rolling_calmar_2y
    rolling_calmar = 0.0
    if n >= 504:
        r2 = (nav[-1] / nav[-504]) ** (252 / 504) - 1
        p2 = np.maximum.accumulate(nav[-504:])
        dd2 = (nav[-504:] - p2) / np.clip(p2, 1e-10, None)
        mdd2 = float(np.min(dd2))
        rolling_calmar = r2 / abs(mdd2) if abs(mdd2) > 1e-8 else 0.0

    # avg_monthly_ret / positive_month_pct / downside_vol_ratio / gain_loss_ratio
    avg_monthly_ret = float(np.mean(monthly_ret)) if len(monthly_ret) > 0 else 0.0
    positive_month_pct = float(np.mean(monthly_ret > 0)) if len(monthly_ret) > 0 else 0.5
    downside_vol_ratio = float(ds_std / ann_vol) if ann_vol > 0 else 0.0
    gain_loss_ratio = float(np.mean(gains) / np.mean(np.abs(losses))) if len(losses) > 0 else 10.0

    return {
        "sharpe": sharpe, "sortino": sortino, "calmar": calmar,
        "max_dd": max_dd, "volatility": ann_vol, "ann_ret": ann_ret,
        "mom_1m": mom_1m, "mom_3m": mom_3m, "mom_6m": mom_6m, "mom_12m": mom_12m,
        "mom_weighted": mom_weighted, "vol_adj_mom": vol_adj_mom,
        "pain_index": pain, "recovery_speed": recovery_speed,
        "dd_frequency": dd_frequency, "ulcer_index": ulcer,
        "max_streak": max_streak, "consistency": consistency, "skewness": skew,
        "omega_ratio": omega, "tail_ratio": tail_ratio, "hit_rate": hit_rate,
        "max_dd_duration": max_dd_dur, "return_autocorr": autocorr, "hurst": hurst,
        "rolling_calmar_2y": rolling_calmar, "avg_monthly_ret": avg_monthly_ret,
        "positive_month_pct": positive_month_pct,
        "downside_vol_ratio": downside_vol_ratio, "gain_loss_ratio": gain_loss_ratio,
    }


# ── 静态因子 ──────────────────────────────────────────────────────────────────

def load_static_factors(code: str) -> dict[str, float]:
    """加载雪球+经理因子（extra_factors.csv + xq_factors.csv）。

    Args:
        code: 6位基金代码。

    Returns:
        {因子名: 值} 字典。
    """
    result: dict[str, float] = {}

    ef_path = DATA_DIR / "historical" / "extra_factors.csv"
    if ef_path.exists():
        ef = pd.read_csv(ef_path)
        ef["fund_code"] = ef["fund_code"].astype(str).str.zfill(6)
        row = ef[ef["fund_code"] == code]
        if not row.empty:
            for col in ["manager_tenure_days", "manager_aum", "manager_best_return",
                        "avg_rating", "star5_count", "fee_rate"]:
                if col in row.columns and pd.notna(row.iloc[0][col]):
                    result[col] = float(row.iloc[0][col])

    xq_path = DATA_DIR / "historical" / "xq_factors.csv"
    if xq_path.exists():
        xq = pd.read_csv(xq_path)
        xq["code"] = xq["code"].astype(str).str.zfill(6)
        row = xq[xq["code"] == code]
        if not row.empty:
            for col in ["risk_reward_peer_1y", "risk_resist_peer_1y", "sharpe_xq_1y",
                        "risk_reward_peer_3y", "rank_pct_3m", "rank_pct_1y",
                        "profit_prob_1y", "profit_prob_3y"]:
                if col in row.columns and pd.notna(row.iloc[0][col]):
                    result[col] = float(row.iloc[0][col])

    return result


# ── JSON因子加载 ──────────────────────────────────────────────────────────────

def load_json_factors(
    source: str,
    dir_path: Path,
    max_months: int = 12,
) -> dict[str, dict[str, dict[str, float]]]:
    """加载JSON因子文件，返回 {因子名: {日期: {fund_code: 值}}}。

    Args:
        source: 来源标识（如 "policy", "heat"）。
        dir_path: JSON文件目录。
        max_months: 最多加载最近N个月。

    Returns:
        {因子名: {日期str: {"_m": 值}}} 字典。
    """
    result: dict[str, dict[str, dict[str, float]]] = {}
    files = sorted(dir_path.glob("*.json"))

    if not files:
        log.warning("  %s: 无JSON文件 (%s)", source, dir_path)
        return result

    # 按月分组取最新文件
    by_month: dict[str, list[Path]] = {}
    for f in files:
        dt = f.stem[:10]  # YYYY-MM-DD
        month_key = dt[:7]  # YYYY-MM
        by_month.setdefault(month_key, []).append(f)

    recent_months = sorted(by_month.keys())[-max_months:]
    selected_files: list[Path] = []
    for m in recent_months:
        selected_files.append(by_month[m][-1])  # 每月取最新

    all_keys: set[str] = set()
    for f in selected_files:
        try:
            data = json.loads(f.read_text("utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            log.debug("  skip %s: %s", f.name, e)
            continue
        for k, v in data.items():
            if k in SKIP_JSON_FIELDS or not isinstance(v, (int, float)):
                continue
            all_keys.add(k)
            result.setdefault(k, {}).setdefault(data["date"], {})["_m"] = float(v)

    log.info("  %s: %d 因子, %d 月", source, len(all_keys), len(recent_months))
    return result


# ── 基金池 ────────────────────────────────────────────────────────────────────

def load_universe(universe_path: Path | None = None) -> dict[str, str]:
    """返回 {code6: pool} 映射。

    Args:
        universe_path: CSV路径，默认 data/historical/funds_universe.csv。

    Returns:
        {6位代码: 池名} 字典。
    """
    path = universe_path or HISTORICAL_DIR / "funds_universe.csv"
    if not path.exists():
        log.error("基金池文件不存在: %s", path)
        return {}

    df = pd.read_csv(path)
    df["code6"] = df["code"].astype(str).str.zfill(6)

    pool_map = {
        "bond": "qdii", "passive": "qdii", "active": "qdii", "other": "qdii",
        "policy_other": "policy", "policy_消费": "policy",
    }
    df["pool"] = df["type"].map(pool_map).fillna("other")
    return dict(zip(df["code6"], df["pool"]))
