"""回测共享逻辑：三个回测脚本的公共常量和函数。"""

from __future__ import annotations

import numpy as np
import pandas as pd
from pathlib import Path
import sys
import hashlib
import json
from datetime import datetime, timezone
from collections.abc import Mapping, Sequence

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

import logging as _logging

from core.config import DATA_DIR
from core.backtest.canonical import (
    CanonicalJSONError,
    canonical_json_bytes,
    canonical_json_sha256,
    canonical_json_text,
    canonicalize_json,
    write_canonical_json,
)
from core.data_fetcher import load_nav_csv_with_metadata
from core.metrics import (
    DEFAULT_RETURN_BASIS,
    NavBasisError,
    classify_nav_basis,
    compute_period_return,
    load_nav_source_metadata,
    select_nav_series,
    validate_real_nav_source_contract,
    validate_nav_dataframe,
)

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


def load_nav(
    code: str,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> pd.Series | None:
    f = NAV_DIR / f"{code}.csv"
    if not f.exists():
        return None
    try:
        df = validate_nav_dataframe(
            load_nav_csv_with_metadata(f),
            context=f"load_nav:{f}",
        )
        source_metadata = dict(df.attrs.get("source_metadata") or {})
        if not source_metadata:
            source_metadata = load_nav_source_metadata(code, f)
        df.attrs["source_metadata"] = source_metadata
        selection = select_nav_series(
            df,
            usage="return_metric",
            context=f"load_nav:{f}",
            return_basis=return_basis,
        )
        basis = classify_nav_basis(
            df,
            context=f"load_nav:{f}",
            return_basis=return_basis,
        )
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
    series.attrs["return_basis_requested"] = return_basis
    series.attrs["source_metadata"] = dict(df.attrs.get("source_metadata") or {})
    series.attrs["source_path"] = str(f)
    series.attrs["missing_source_metadata"] = list(
        getattr(selection.series, "attrs", {}).get("missing_source_metadata") or []
    )
    return series


def nav_contract_rejected(
    code: str,
    reason: str,
    *,
    path: Path | None = None,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> dict[str, object]:
    """Build a stable, non-calculating exclusion record for real NAV data."""
    return {
        "status": "nav_contract_rejected",
        "code": str(code),
        "path": str(path) if path is not None else "",
        "reason": str(reason),
        "return_basis": str(return_basis),
        "research_only": True,
        "production_allowed": False,
        "gate_unlock": False,
        "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
    }


def validate_real_nav_series(
    code: str,
    series: pd.Series,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
    required_start: object | None = None,
    required_end: object | None = None,
) -> dict[str, object]:
    """Validate one loaded real-data series without calculating a result."""
    # The public loader attaches the explicit basis and source metadata.  A
    # caller that hands us a raw Series must not get a guessed source contract.
    if not isinstance(series, pd.Series):
        raise NavBasisError(f"{code}: nav_contract_rejected: expected NAV Series")
    attrs = series.attrs if isinstance(series.attrs, dict) else {}
    if not attrs.get("source_metadata"):
        raise NavBasisError(
            f"{code}: nav_contract_rejected: source metadata is missing"
        )
    declared = str(attrs.get("return_basis") or "")
    expected = {
        "adjusted_nav": "adjusted_nav_research_candidate",
        "acc_nav": "acc_nav_research_only",
        "unit_nav": DEFAULT_RETURN_BASIS,
        "unit_nav_unadjusted": DEFAULT_RETURN_BASIS,
    }.get(declared, declared)
    if expected != return_basis:
        raise NavBasisError(
            f"{code}: nav_contract_rejected: return basis mismatch; "
            f"expected {return_basis}, got {declared or '<missing>'}"
        )
    return validate_real_nav_source_contract(
        {str(code): series},
        context=f"real_nav:{code}",
        required_start=required_start,
        required_end=required_end,
    )


def load_nav_strict(
    code: str,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
    required_start: object | None = None,
    required_end: object | None = None,
) -> pd.Series | None:
    """Load a real historical NAV only when its source contract is closed."""
    series = load_nav(code, return_basis=return_basis)
    if series is None:
        return None
    validate_real_nav_series(
        code,
        series,
        return_basis=return_basis,
        required_start=required_start,
        required_end=required_end,
    )
    return series


def load_nav_frames_strict(
    *,
    nav_dir: Path = NAV_DIR,
    min_days: int = 60,
    return_basis: str = DEFAULT_RETURN_BASIS,
    required_start: object | None = None,
    required_end: object | None = None,
) -> tuple[dict[str, pd.DataFrame], dict[str, dict[str, object]]]:
    """Load real NAV frames and return accepted frames plus exclusions.

    ``nav_contract_rejected`` is data, not an exception at the universe level:
    one bad code is recorded and excluded while no partial return/IC result is
    produced for that code.
    """
    accepted: dict[str, pd.DataFrame] = {}
    rejected: dict[str, dict[str, object]] = {}
    for path in sorted(nav_dir.glob("*.csv"), key=lambda item: item.name):
        code = path.stem
        try:
            if path.parts and "raw" in {part.lower() for part in path.parts}:
                raise NavBasisError(
                    f"{code}: nav_contract_rejected: raw archive is outside the research NAV boundary"
                )
            raw = load_nav_csv_with_metadata(path, parse_dates=["date"])
            frame = validate_nav_dataframe(raw, context=f"load_nav_frames_strict:{path}")
            frame.attrs["code"] = code
            source_metadata = dict(frame.attrs.get("source_metadata") or {})
            if not source_metadata:
                source_metadata = load_nav_source_metadata(code, path)
            frame.attrs["source_metadata"] = source_metadata
            selection = select_nav_series(
                frame,
                usage="return_metric",
                context=f"load_nav_frames_strict:{path}",
                return_basis=return_basis,
            )
            series = selection.series
            series.attrs["source_metadata"] = source_metadata
            series.attrs["source_path"] = str(path)
            series.attrs["return_basis"] = selection.return_basis
            validate_real_nav_series(
                code,
                series,
                return_basis=return_basis,
                required_start=required_start,
                required_end=required_end,
            )
            if len(series) < min_days:
                raise NavBasisError(
                    f"{code}: nav_contract_rejected: only {len(series)} NAV rows; "
                    f"minimum is {min_days}"
                )
            out = frame.copy()
            out["date"] = pd.DatetimeIndex(series.index)
            out["nav"] = series.to_numpy(dtype=float)
            out.attrs.update(series.attrs)
            out.attrs["return_basis"] = selection.return_basis
            out.attrs["return_nav_selection"] = selection.to_metadata()
            accepted[code] = out.reset_index(drop=True)
        except (OSError, ValueError, NavBasisError) as exc:
            rejected[code] = nav_contract_rejected(
                code,
                str(exc),
                path=path,
                return_basis=return_basis,
            )
    return accepted, rejected


def select_return_nav_frame(
    nav_df: pd.DataFrame,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
    context: str = "return_nav_frame",
) -> pd.DataFrame:
    """Return a compatible ``date, nav`` frame under an explicit basis."""
    selection = select_nav_series(
        nav_df,
        usage="return_metric",
        context=context,
        return_basis=return_basis,
    )
    out = pd.DataFrame({"date": selection.series.index, "nav": selection.series.to_numpy()})
    out.attrs.update(selection.series.attrs)
    out.attrs["return_basis"] = selection.return_basis
    out.attrs["return_nav_selection"] = selection.to_metadata()
    return out


def classify_fund_sector(name: str) -> str | None:
    for sector, keywords in FUND_SECTOR_KEYWORDS.items():
        if any(kw in name for kw in keywords):
            return sector
    return None


def get_monthly_return(
    nav: pd.Series,
    year: int,
    month: int,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> float | None:
    """Return from the last pre-month decision NAV to month-end NAV."""
    month_start = pd.Timestamp(year=year, month=month, day=1)
    month_end_date = month_start + pd.offsets.MonthEnd(0)
    return compute_period_return(
        nav,
        month_start,
        month_end_date,
        return_basis=return_basis,
    )


def get_period_return(
    nav: pd.Series | pd.DataFrame,
    period_start: object,
    period_end: object,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> float | None:
    """Shared forward/holding-period return with decision-date semantics."""
    return compute_period_return(
        nav,
        period_start,
        period_end,
        return_basis=return_basis,
    )


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_research_run_manifest(
    *,
    run_id: str,
    return_basis: str = DEFAULT_RETURN_BASIS,
    input_paths: Sequence[Path] = (),
    sidecar_paths: Sequence[Path] = (),
    fee_bps: float | None = None,
    decision_rule: str = "last_real_nav_before_decision; last_real_nav_at_period_end",
    exclusions: Mapping[str, object] | None = None,
    run_dir: Path | None = None,
    canonical_result_sha256: str | None = None,
) -> dict[str, object]:
    """Create a reproducibility manifest; callers decide where to write it."""
    def _hashes(paths: Sequence[Path]) -> dict[str, str]:
        return {
            str(path): file_sha256(path)
            for path in sorted(paths, key=lambda item: str(item))
            if path.is_file()
        }

    manifest: dict[str, object] = {
        "run_id": str(run_id),
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "research_only": True,
        "production_allowed": False,
        "gate_unlock": False,
        "status": "BACKTEST_CREDIBILITY_BLOCKED",
        "return_basis": str(return_basis),
        "fee_bps": fee_bps,
        "decision_rule": decision_rule,
        "input_file_sha256": _hashes(input_paths),
        "sidecar_sha256": _hashes(sidecar_paths),
        "exclusions": dict(exclusions or {}),
    }
    if run_dir is not None:
        manifest["run_dir"] = str(run_dir)
    if canonical_result_sha256 is not None:
        manifest["canonical_result_sha256"] = str(canonical_result_sha256)
    return manifest


def write_research_run_manifest(
    output_dir: Path,
    manifest: Mapping[str, object],
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "run_manifest.json"
    path.write_text(
        json.dumps(dict(manifest), ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return path


def write_research_rejection_artifact(
    output_root: Path,
    label: str,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
    input_paths: Sequence[Path] = (),
    sidecar_paths: Sequence[Path] = (),
    exclusions: Mapping[str, object] | None = None,
    payload: Mapping[str, object] | None = None,
) -> tuple[str, Path, Path]:
    """Persist a versioned, non-calculating research rejection.

    Real-data callers must leave an auditable artifact when the NAV contract
    prevents a run.  This helper deliberately writes only a diagnostic JSON
    plus its hash manifest; it never creates a legacy result or computes a
    return/IC/portfolio value.
    """
    run_id, run_dir = versioned_research_output_dir(label, root=output_root)
    result_path = output_root / f"{run_id}.json"
    result = dict(payload or {})
    result.update(
        {
            "run_id": run_id,
            "return_basis": str(return_basis),
            "research_only": True,
            "production_allowed": False,
            "gate_unlock": False,
            "status": "BACKTEST_CREDIBILITY_BLOCKED",
            "calculation_status": "nav_contract_rejected",
            "nav_contract_rejected": True,
        }
    )
    output_root.mkdir(parents=True, exist_ok=True)
    result_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    write_research_run_manifest(
        run_dir,
        build_research_run_manifest(
            run_id=run_id,
            return_basis=return_basis,
            input_paths=input_paths,
            sidecar_paths=sidecar_paths,
            exclusions=exclusions,
        ),
    )
    return run_id, run_dir, result_path


def versioned_research_output_dir(
    label: str,
    *,
    root: Path | None = None,
    run_id: str | None = None,
) -> tuple[str, Path]:
    """Return a new research-only result directory without touching legacy files."""
    safe_label = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in label)
    generated_id = run_id or f"{safe_label}_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    base = root or (_ROOT / "results")
    return generated_id, base / "research_runs" / generated_id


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
