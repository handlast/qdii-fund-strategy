"""回测数据层：统一数据加载和容器。

复用 scripts/_backtest_common.py 的加载函数，提供懒加载容器。
"""

from __future__ import annotations

import json
import math
import logging
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from core.config import DATA_DIR
from core.data_fetcher import load_nav_csv_with_metadata
from core.metrics import (
    DEFAULT_RETURN_BASIS,
    classify_nav_basis,
    select_nav_series,
    validate_real_nav_source_contract,
    validate_nav_dataframe,
)

log = logging.getLogger(__name__)

NAV_DIR: Path = DATA_DIR / "historical" / "nav"
UNIVERSE_FILE: Path = DATA_DIR / "historical" / "funds_universe.csv"
HOLDINGS_FILE: Path = DATA_DIR / "reports" / "fund_holdings.csv"
FACTOR_DAILY_DIR: Path = DATA_DIR / "factor" / "daily"
NEWS_DAILY_DIR: Path = DATA_DIR / "news" / "daily"

# Required chronology columns for historical holdings visibility (fail-closed).
HOLDINGS_DATE_COLS: tuple[str, ...] = ("report_date", "publication_date", "available_date")
# Required chronology fields for historical factor-cache snapshot visibility.
FACTOR_SNAPSHOT_DATE_COLS: tuple[str, ...] = (
    "valuation_date",
    "publication_date",
    "available_date",
    "computation_date",
)
_HOLDINGS_CACHE_UNSET = object()


def _as_finite_float(value: object) -> float | None:
    """Parse a finite float; NaN/inf/non-numeric → None (fail-closed)."""
    try:
        fval = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(fval):
        return None
    return float(fval)


def _parse_as_of_timestamp(as_of: object) -> pd.Timestamp | None:
    """Parse decision-date boundary; invalid/NaT → None (fail-closed)."""
    if as_of is None:
        return None
    try:
        ts = pd.Timestamp(as_of)
    except (TypeError, ValueError):
        return None
    if pd.isna(ts):
        return None
    return ts


def _timestamp_is_aware(ts: pd.Timestamp) -> bool:
    return getattr(ts, "tzinfo", None) is not None


def _series_tz_kind(series: pd.Series) -> str:
    """Return naive | aware | mixed | empty for a datetime series."""
    non_na = series.dropna()
    if non_na.empty:
        return "empty"
    flags = [_timestamp_is_aware(pd.Timestamp(v)) for v in non_na]
    if all(flags):
        return "aware"
    if not any(flags):
        return "naive"
    return "mixed"


def filter_holdings_as_of(
    holdings: pd.DataFrame | None,
    as_of: object,
) -> pd.DataFrame:
    """Fail-closed holdings visibility filter as of a decision date.

    A row is visible only when it has parseable report_date, publication_date,
    and available_date satisfying::

        report_date <= publication_date <= available_date <= as_of

    Missing columns, NaT, chronology contradictions, or future
    publication/available dates are excluded. Quarter identity / filename is
    never used. When multiple report periods for one fund are visible, only
    rows from the latest visible report_date are kept.

    tz-aware and tz-naive values are never mixed in comparisons: awareness
    mismatch or mixed awareness fails closed to an empty DataFrame (no invented
    cross-timezone business-date conversion). Chronology TypeError also
    fails closed.
    """
    if holdings is None or not isinstance(holdings, pd.DataFrame) or holdings.empty:
        return pd.DataFrame()

    as_of_ts = _parse_as_of_timestamp(as_of)
    if as_of_ts is None:
        log.warning("holdings as_of 无法解析 (%r)，fail-closed 空持仓", as_of)
        return pd.DataFrame()

    missing = [c for c in HOLDINGS_DATE_COLS if c not in holdings.columns]
    if missing:
        log.warning(
            "holdings 缺少可见性日期列 %s，fail-closed 空持仓",
            missing,
        )
        return pd.DataFrame()

    df = holdings.copy()
    for col in HOLDINGS_DATE_COLS:
        df[col] = pd.to_datetime(df[col], errors="coerce")

    as_of_kind = "aware" if _timestamp_is_aware(as_of_ts) else "naive"
    for col in HOLDINGS_DATE_COLS:
        kind = _series_tz_kind(df[col])
        if kind == "mixed":
            log.warning(
                "holdings 列 %s 时区 aware/naive 混用，fail-closed 空持仓",
                col,
            )
            return pd.DataFrame()
        if kind not in ("empty", as_of_kind):
            log.warning(
                "holdings 列 %s 时区 awareness (%s) 与 as_of (%s) 不一致，"
                "fail-closed 空持仓（不跨时区转换）",
                col,
                kind,
                as_of_kind,
            )
            return pd.DataFrame()

    try:
        valid_dates = df[list(HOLDINGS_DATE_COLS)].notna().all(axis=1)
        chrono = (
            (df["report_date"] <= df["publication_date"])
            & (df["publication_date"] <= df["available_date"])
            & (df["available_date"] <= as_of_ts)
        )
        visible = df.loc[valid_dates & chrono].copy()
    except TypeError as exc:
        log.warning(
            "holdings 日期比较不兼容 (%s)，fail-closed 空持仓",
            exc,
        )
        return pd.DataFrame()

    if visible.empty:
        return pd.DataFrame()

    if "fund_code" not in visible.columns:
        return pd.DataFrame()

    visible["fund_code"] = visible["fund_code"].astype(str).str.zfill(6)
    try:
        latest = visible.groupby("fund_code", sort=False)["report_date"].transform("max")
        visible = visible.loc[visible["report_date"] == latest].copy()
    except TypeError as exc:
        log.warning(
            "holdings 最新报告期选择日期不兼容 (%s)，fail-closed 空持仓",
            exc,
        )
        return pd.DataFrame()

    if "stock_code" in visible.columns:
        visible["stock_code"] = visible["stock_code"].astype(str).str.zfill(6)
    if "weight_pct" in visible.columns:
        visible["weight_pct"] = pd.to_numeric(visible["weight_pct"], errors="coerce").fillna(0.0)

    return visible.reset_index(drop=True)



def _timestamp_awareness_kind(ts: pd.Timestamp) -> str:
    return "aware" if _timestamp_is_aware(ts) else "naive"


def resolve_factor_snapshot_metadata(
    factor_meta: object,
    panel_key: object,
) -> dict | None:
    """Return explicit snapshot chronology for a panel key, or None.

    Never invents valuation/publication/available/computation dates from the
    panel key, built_at, cache filename, or mtime. Lookup uses only the
    `snapshots` map stored in factor metadata (exact key or timestamp-equal
    key / valuation_date).
    """
    if not isinstance(factor_meta, dict):
        return None
    snapshots = factor_meta.get("snapshots")
    if not isinstance(snapshots, dict) or not snapshots:
        return None

    key_str = str(panel_key)
    direct = snapshots.get(key_str)
    if isinstance(direct, dict):
        return direct
    # Also try raw key if caller passed a non-str panel key present in map.
    if panel_key in snapshots and isinstance(snapshots[panel_key], dict):
        return snapshots[panel_key]

    pk_ts = _parse_as_of_timestamp(panel_key)
    if pk_ts is None:
        return None
    for snap_key, snap_meta in snapshots.items():
        if not isinstance(snap_meta, dict):
            continue
        sk_ts = _parse_as_of_timestamp(snap_key)
        if sk_ts is not None and sk_ts == pk_ts:
            return snap_meta
        vd_ts = _parse_as_of_timestamp(snap_meta.get("valuation_date"))
        if vd_ts is not None and vd_ts == pk_ts:
            return snap_meta
    return None


def factor_snapshot_is_visible(
    panel_key: object,
    snapshot_meta: object,
    as_of: object,
) -> bool:
    """Fail-closed visibility for one factor-cache snapshot.

    Requires parseable valuation_date / publication_date / available_date /
    computation_date with::

        panel_key == valuation_date
        valuation_date <= publication_date <= available_date
            <= computation_date <= as_of

    Missing fields, NaT, unparseable dates, chronology contradictions, future
    available/computation dates, and tz-aware/naive mismatches all fail closed
    without raising.
    """
    as_of_ts = _parse_as_of_timestamp(as_of)
    if as_of_ts is None:
        return False
    if not isinstance(snapshot_meta, dict):
        return False

    missing = [c for c in FACTOR_SNAPSHOT_DATE_COLS if c not in snapshot_meta]
    if missing:
        return False

    parsed: dict[str, pd.Timestamp] = {}
    for col in FACTOR_SNAPSHOT_DATE_COLS:
        ts = _parse_as_of_timestamp(snapshot_meta.get(col))
        if ts is None:
            return False
        parsed[col] = ts

    panel_ts = _parse_as_of_timestamp(panel_key)
    if panel_ts is None:
        return False

    kinds = {
        _timestamp_awareness_kind(panel_ts),
        _timestamp_awareness_kind(as_of_ts),
        *(_timestamp_awareness_kind(parsed[c]) for c in FACTOR_SNAPSHOT_DATE_COLS),
    }
    if len(kinds) != 1:
        return False

    try:
        if panel_ts != parsed["valuation_date"]:
            return False
        return (
            parsed["valuation_date"]
            <= parsed["publication_date"]
            <= parsed["available_date"]
            <= parsed["computation_date"]
            <= as_of_ts
        )
    except TypeError:
        return False



def _normalize_holdings_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Standardize fund/stock codes and weight; preserve any date columns."""
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    if "fund_code" in out.columns:
        out["fund_code"] = out["fund_code"].astype(str).str.zfill(6)
    if "stock_code" in out.columns:
        out["stock_code"] = out["stock_code"].astype(str).str.zfill(6)
    if "weight_pct" in out.columns:
        out["weight_pct"] = pd.to_numeric(out["weight_pct"], errors="coerce").fillna(0.0)
    return out


@dataclass(frozen=True)
class PolicySignal:
    """单月政策信号。"""
    month: str                    # YYYY-MM
    sectors: tuple[str, ...]      # 主题行业列表
    sentiment: float              # 总情绪分
    item_count: int               # 信号条数
    confidence: float             # 0-1, 有行业信号的比例


@dataclass(frozen=True)
class FundCandidate:
    """候选基金。"""
    code: str                     # 6位代码
    name: str
    sector: str | None            # 匹配到的行业
    match_method: str             # "name" | "holdings" | "factor" | "universe"


@dataclass(frozen=True)
class ScoredFund:
    """已评分基金。"""
    code: str
    name: str
    sector: str | None
    quality_score: float          # 0-1 百分位, -1 表示无数据
    score_status: str = "scored"
    route: str | None = None
    model_id: str | None = None
    reason_codes: tuple[str, ...] = ()
    valid_factors: tuple[str, ...] = ()
    not_applicable_factors: tuple[str, ...] = ()
    missing_factors: tuple[str, ...] = ()


@dataclass(frozen=True)
class PositionedFund:
    """已分配仓位的基金。"""
    code: str
    name: str
    sector: str | None
    quality_score: float
    position_pct: float           # 仓位系数 0-1
    score_status: str = "scored"
    route: str | None = None
    model_id: str | None = None
    reason_codes: tuple[str, ...] = ()
    valid_factors: tuple[str, ...] = ()
    not_applicable_factors: tuple[str, ...] = ()
    missing_factors: tuple[str, ...] = ()


@dataclass(frozen=True)
class FundDetail:
    """单只基金的回测明细。"""
    signal_month: str             # 信号月 YYYY-MM
    return_month: str             # 收益月 YYYY-MM
    code: str
    name: str
    sector: str | None
    quality_score: float
    position_pct: float
    forward_return: float         # 下月实际涨幅 (%)
    top_holdings: str             # "股票名(weight%), ..."
    score_status: str = "scored"
    route: str | None = None
    model_id: str | None = None
    reason_codes: tuple[str, ...] = ()
    valid_factors: tuple[str, ...] = ()
    not_applicable_factors: tuple[str, ...] = ()
    missing_factors: tuple[str, ...] = ()


@dataclass
class BacktestData:
    """回测数据容器，按需懒加载。"""
    universe: dict[str, str] = field(default_factory=dict)
    nav_cache: dict[str, pd.Series] = field(default_factory=dict)
    holdings: pd.DataFrame = field(default_factory=pd.DataFrame)
    _holdings_as_of: object = field(default=_HOLDINGS_CACHE_UNSET, repr=False)
    signals: dict[str, PolicySignal] = field(default_factory=dict)
    _signals_cache_key: tuple[tuple[str, str], float] | None = field(default=None, repr=False)
    market_index: pd.Series = field(default_factory=pd.Series)
    _nav_loaded: bool = field(default=False, repr=False)
    _nav_loaded_min_days: int | None = field(default=None, repr=False)
    factor_cache: object | None = field(default=None, repr=False)  # FactorPanelCache
    return_basis: str = DEFAULT_RETURN_BASIS
    nav_rejections: dict[str, dict[str, object]] = field(default_factory=dict, repr=False)

    def load_universe(self, include_historical: bool = True) -> dict[str, str]:
        """加载基金池。code → pool_name。

        Args:
            include_historical: 是否扫描NAV目录补充历史基金（减少存活者偏差）。

        Returns:
            {6位代码: 基金名称} 字典。文件不存在时返回空字典。
        """
        if self.universe:
            return self.universe
        if not UNIVERSE_FILE.exists():
            log.warning("基金池文件不存在: %s", UNIVERSE_FILE)
            return {}
        df = pd.read_csv(UNIVERSE_FILE)
        df["code6"] = df["code"].astype(str).str.zfill(6)
        self.universe = dict(zip(df["code6"], df.get("pool", df.get("name", "unknown"))))

        # 扫描NAV目录，补充不在universe中的历史基金（减少存活者偏差）
        if include_historical and NAV_DIR.exists():
            from scripts._backtest_common import QDII_KEYWORDS
            existing = set(self.universe)
            # 收集已知QDII代码，排除它们
            qdii_codes = {code for code, pool in self.universe.items()
                         if any(kw in pool for kw in QDII_KEYWORDS)}
            added = 0
            for f in NAV_DIR.glob("*.csv"):
                code = f.stem
                if code not in existing and code not in qdii_codes:
                    self.universe[code] = "historical"
                    added += 1
            if added > 0:
                log.info("补充历史基金: %d 只 (总计 %d)", added, len(self.universe))

        log.info("基金池: %d 只", len(self.universe))
        return self.universe

    def load_nav(self, code: str, min_days: int = 60) -> pd.Series | None:
        """加载单只基金NAV。

        Args:
            code: 6位基金代码。

        Returns:
            以date为index的NAV序列，或None（文件不存在/数据不足）。
        """
        if int(min_days) != min_days or min_days < 0:
            raise ValueError("min_days must be a non-negative integer")
        min_days = int(min_days)
        if not code or not isinstance(code, str):
            return None
        cached = self.nav_cache.get(code)
        if cached is not None and len(cached) >= min_days:
            return cached
        f = NAV_DIR / f"{code}.csv"
        if not f.exists():
            return None
        try:
            df = load_nav_csv_with_metadata(f, parse_dates=["date"])
            df = validate_nav_dataframe(df, context=f"BacktestData.load_nav:{f}")
            df.attrs["code"] = str(code)
            if "source_metadata" not in df.attrs:
                from core.metrics import load_nav_source_metadata

                df.attrs["source_metadata"] = load_nav_source_metadata(str(code), f)
            selection = select_nav_series(
                df,
                usage="return_metric",
                context=f"BacktestData.load_nav:{f}",
                return_basis=self.return_basis,
            )
            basis = classify_nav_basis(
                df,
                context=f"BacktestData.load_nav:{f}",
                return_basis=self.return_basis,
            )
        except Exception as exc:
            self.nav_rejections[code] = {
                "status": "nav_contract_rejected",
                "code": str(code),
                "reason": str(exc),
                "return_basis": self.return_basis,
                "research_only": True,
                "production_allowed": False,
                "gate_unlock": False,
            }
            log.warning("nav_contract_rejected %s: %s", code, exc)
            return None
        if len(df) < min_days:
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
        series.attrs["source_metadata"] = dict(df.attrs.get("source_metadata") or {})
        series.attrs["source_path"] = str(f)
        try:
            validate_real_nav_source_contract(
                {str(code): series},
                context=f"BacktestData.load_nav:{f}",
            )
        except Exception as exc:
            self.nav_rejections[code] = {
                "status": "nav_contract_rejected",
                "code": str(code),
                "reason": str(exc),
                "return_basis": self.return_basis,
                "research_only": True,
                "production_allowed": False,
                "gate_unlock": False,
            }
            log.warning("nav_contract_rejected %s: %s", code, exc)
            return None
        self.nav_cache[code] = series
        return series

    def load_all_nav(self, min_days: int = 60) -> dict[str, pd.Series]:
        """批量加载所有NAV。

        Args:
            min_days: 最少NAV天数，低于此值的基金跳过。

        Returns:
            {code: NAV series} 字典。
        """
        if int(min_days) != min_days or min_days < 0:
            raise ValueError("min_days must be a non-negative integer")
        min_days = int(min_days)
        if self._nav_loaded and (
            self._nav_loaded_min_days is not None
            and min_days >= self._nav_loaded_min_days
        ):
            return {
                code: series
                for code, series in self.nav_cache.items()
                if len(series) >= min_days
            }
        universe = self.load_universe()
        loaded = 0
        for code in universe:
            if code not in self.nav_cache or len(self.nav_cache[code]) < min_days:
                self.load_nav(code, min_days=min_days)
                if code in self.nav_cache:
                    loaded += 1
        self._nav_loaded = True
        self._nav_loaded_min_days = (
            min_days
            if self._nav_loaded_min_days is None
            else min(self._nav_loaded_min_days, min_days)
        )
        filtered = {
            code: series
            for code, series in self.nav_cache.items()
            if len(series) >= min_days
        }
        log.info("NAV加载: %d 只（新增 %d）", len(filtered), loaded)
        return filtered

    def load_holdings(self, as_of: str | None = None) -> pd.DataFrame:
        """加载持仓数据；历史路径按 as_of 做可见性过滤。

        Args:
            as_of: 决策日 "YYYY-MM-DD"。提供时仅返回
                report_date/publication_date/available_date 满足
                report_date <= publication_date <= available_date <= as_of
                的行；缺列、NaT、顺序矛盾或未来披露日期一律排除。
                不以 holdings_YYYYQN.csv 文件名认定可见。
                为 None 时加载静态文件（非历史匹配路径，可含无日期行）。

        Returns:
            DataFrame[fund_code, stock_code, stock_name, weight_pct, ...]。
            文件不存在或 as_of 过滤后无可见行时返回空 DataFrame。
        """
        cache_key = as_of
        if self._holdings_as_of is not _HOLDINGS_CACHE_UNSET and cache_key == self._holdings_as_of:
            return self.holdings

        if as_of is not None:
            raw = self._load_all_holdings_raw()
            visible = filter_holdings_as_of(raw, as_of)
            self.holdings = visible
            self._holdings_as_of = cache_key
            log.info("持仓(as_of=%s): %d 行可见", as_of, len(visible))
            return visible

        # as_of=None：非历史路径，允许静态无日期文件（不得用于历史 as_of 匹配）
        if not HOLDINGS_FILE.exists():
            log.warning("持仓文件不存在: %s", HOLDINGS_FILE)
            self.holdings = pd.DataFrame()
            self._holdings_as_of = cache_key
            return self.holdings
        try:
            df = pd.read_csv(HOLDINGS_FILE, dtype={"fund_code": str, "stock_code": str})
            df = _normalize_holdings_frame(df)
        except Exception as e:
            log.warning("静态持仓加载失败: %s -> %s", HOLDINGS_FILE, e)
            df = pd.DataFrame()
        self.holdings = df
        self._holdings_as_of = cache_key
        log.info("持仓(静态/无 as_of): %d 行", len(df))
        return df

    def _load_all_holdings_raw(self) -> pd.DataFrame:
        """加载全部 holdings 表（季度文件 + 静态），不按文件名做可见性判断。

        可见性仅由行内 report_date/publication_date/available_date 决定。
        不从文件名推导 publication/available 日期。
        """
        import re

        frames: list[pd.DataFrame] = []
        reports_dir = DATA_DIR / "reports"
        pattern = re.compile(r"holdings_\d{4}Q\d\.csv")

        if reports_dir.exists():
            for path in sorted(reports_dir.glob("holdings_*Q*.csv")):
                if not pattern.match(path.name):
                    continue
                try:
                    df = pd.read_csv(path, dtype={"fund_code": str, "stock_code": str})
                    frames.append(_normalize_holdings_frame(df))
                except Exception as e:
                    log.warning("持仓文件加载失败: %s -> %s", path, e)

        if HOLDINGS_FILE.exists():
            try:
                df = pd.read_csv(HOLDINGS_FILE, dtype={"fund_code": str, "stock_code": str})
                frames.append(_normalize_holdings_frame(df))
            except Exception as e:
                log.warning("静态持仓加载失败: %s -> %s", HOLDINGS_FILE, e)

        if not frames:
            return pd.DataFrame()
        return pd.concat(frames, ignore_index=True)

    def load_signals(
        self,
        date_range: tuple[str, str],
        min_confidence: float = 0.3,
    ) -> dict[str, PolicySignal]:
        """加载政策信号。

        Args:
            date_range: (start_date, end_date) 格式 "YYYY-MM-DD"。
            min_confidence: 最低置信度阈值，低于此值的月份跳过。

        Returns:
            {月份YYYY-MM: PolicySignal} 字典。
        """
        if not date_range or len(date_range) != 2:
            log.warning("date_range 格式错误: %s", date_range)
            return {}

        cache_key = (tuple(str(value) for value in date_range), float(min_confidence))
        if self._signals_cache_key is None and self.signals:
            # 保留调用方预置的信号字典兼容性；后续请求仍受完整 key 约束。
            self._signals_cache_key = cache_key
            return self.signals
        if self._signals_cache_key == cache_key:
            return self.signals

        # 日期范围或置信度变化时，不能复用上一请求的月度结果。
        self.signals = {}
        self._signals_cache_key = cache_key

        from scripts._backtest_common import map_sectors_to_thematic

        start_dt = pd.Timestamp(date_range[0])
        end_dt = pd.Timestamp(date_range[1])

        if start_dt > end_dt:
            log.warning("start > end: %s > %s", start_dt, end_dt)
            return {}

        # 按日期加载 items
        by_date: dict[str, list[dict]] = {}

        # factor/daily（LLM 过滤后）
        if FACTOR_DAILY_DIR.exists():
            for f in sorted(FACTOR_DAILY_DIR.glob("*.json")):
                if f.name == "dynamic_pool.json":
                    continue
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                except Exception:
                    continue
                file_date = data.get("date", f.stem)
                try:
                    dt = pd.Timestamp(file_date)
                except ValueError:
                    continue
                if dt < start_dt or dt > end_dt:
                    continue
                items = data.get("items", [])
                if isinstance(items, list) and items:
                    by_date[file_date] = items

        # news/daily 回退
        if NEWS_DAILY_DIR.exists():
            for f in sorted(NEWS_DAILY_DIR.glob("*.json")):
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                except Exception:
                    continue
                file_date = data.get("date", f.stem)
                if file_date in by_date:
                    continue
                try:
                    dt = pd.Timestamp(file_date)
                except ValueError:
                    continue
                if dt < start_dt or dt > end_dt:
                    continue
                items = data.get("items", [])
                if isinstance(items, list) and items:
                    by_date[file_date] = items

        if not by_date:
            log.warning("无信号数据 (factor=%s, news=%s)", FACTOR_DAILY_DIR, NEWS_DAILY_DIR)
            return {}

        # 按月聚合
        @dataclass
        class _MonthAgg:
            sectors: set[str]
            sentiment: float
            items_with_sectors: int
            total_items: int

        monthly: dict[str, _MonthAgg] = {}
        for file_date, items in by_date.items():
            month_key = file_date[:7]
            if month_key not in monthly:
                monthly[month_key] = _MonthAgg(sectors=set(), sentiment=0.0, items_with_sectors=0, total_items=0)
            agg = monthly[month_key]
            for item in items:
                agg.total_items += 1
                item_sectors = item.get("sectors", [])
                if item_sectors:
                    agg.items_with_sectors += 1
                    thematic = map_sectors_to_thematic(item_sectors)
                    for s in thematic:
                        agg.sectors.add(s)
                score = item.get("adjusted_score", 0)
                direction = item.get("direction", "positive")
                mult = -1.0 if direction == "negative" else 1.0
                agg.sentiment += mult * float(score) if score else float(item.get("sentiment", 0))

        for month_key, agg in sorted(monthly.items()):
            confidence = agg.items_with_sectors / agg.total_items if agg.total_items > 0 else 0.0
            if confidence < min_confidence:
                continue
            self.signals[month_key] = PolicySignal(
                month=month_key,
                sectors=tuple(sorted(agg.sectors)),
                sentiment=agg.sentiment,
                item_count=agg.total_items,
                confidence=confidence,
            )

        log.info("信号: %d 月", len(self.signals))
        return self.signals

    def load_market_index(self, index_code: str = "000300") -> pd.Series:
        """加载市场指数NAV。

        Args:
            index_code: 指数代码，默认沪深300。

        Returns:
            以date为index的NAV序列。找不到时返回空Series。
        """
        if not self.market_index.empty:
            return self.market_index
        candidates = [NAV_DIR / f"{index_code}.csv"]
        if str(index_code) in {"000300", "000300.SH", "沪深300"}:
            candidates.append(DATA_DIR / "historical" / "benchmark_csi300.csv")
        candidates.extend(
            NAV_DIR / f"{alt}.csv"
            for alt in ["沪深300", "中证500", "000300.SH"]
        )
        seen: set[Path] = set()
        for f in candidates:
            if f in seen or not f.exists():
                continue
            seen.add(f)
            try:
                df = pd.read_csv(f)
                value_column = next(
                    (column for column in ("nav", "close", "unit_nav") if column in df.columns),
                    None,
                )
                if value_column is None or "date" not in df.columns:
                    continue
                df["date"] = pd.to_datetime(df["date"], errors="coerce")
                df[value_column] = pd.to_numeric(df[value_column], errors="coerce")
                df = df.dropna(subset=["date", value_column]).sort_values("date")
                if df.empty:
                    continue
                self.market_index = df.set_index("date")[value_column]
                break
            except Exception:
                continue
        return self.market_index

    def load_factor_cache(self) -> object | None:
        """加载因子面板缓存（FactorPanelCache）。"""
        try:
            from core.factor_cache import get_cache
            cache = get_cache()
            if cache.list_factors():
                self.factor_cache = cache
                log.info("因子缓存: %d 个因子", len(cache.list_factors()))
            else:
                log.info("因子缓存为空，回退到实时计算")
        except Exception as e:
            log.info("因子缓存不可用: %s", e)
        return self.factor_cache

    def cache_weighted_scores(
        self,
        as_of: object | None,
        factor_weights: dict[str, float],
        codes: set[str] | None = None,
    ) -> dict[str, float] | None:
        """从因子缓存计算加权评分（历史路径 fail-closed）。

        仅使用带显式 snapshot chronology 的合格快照::

            panel_key == valuation_date
            valuation_date <= publication_date <= available_date
                <= computation_date <= as_of

        Args:
            as_of: 决策日边界；缺失/非法时返回 None（不读 cache 值）。
            factor_weights: {因子名: 权重}；每个 requested factor 都必须有
                至少一个合格快照，否则整体返回 None（禁止部分权重）。
                每个权重必须可转为有限 float；否则整体返回 None。
            codes: 可选过滤集，只返回这些基金的评分。

        Returns:
            {code: weighted_score} 或 None（as_of 非法、缓存不可用、opaque
            metadata、任一 requested factor 缺失/无合格快照、交集为空、
            权重非有限、或结果为空）。

        Per-code contract: a fund is scored only when it has a **finite** value
        in every requested factor's selected snapshot (full factor intersection).
        NaN / +inf / -inf / non-numeric values are treated as missing. Missing
        one factor never yields a half-weight score. Final scores must be
        finite or the code is dropped; an empty result is None.
        """
        as_of_ts = _parse_as_of_timestamp(as_of)
        if as_of_ts is None:
            return None
        if not factor_weights:
            return None

        finite_weights: dict[str, float] = {}
        for fname, w in factor_weights.items():
            fw = _as_finite_float(w)
            if fw is None:
                return None
            finite_weights[str(fname)] = fw

        cache = self.factor_cache
        if cache is None:
            return None

        get_meta = getattr(cache, "get_factor_metadata", None)
        # fname -> {code: finite value} at that factor's latest qualified snapshot
        per_factor_values: dict[str, dict[str, float]] = {}
        for fname, w in finite_weights.items():
            panel = cache.get(fname)
            if panel is None:
                return None

            factor_meta: object = None
            if callable(get_meta):
                try:
                    factor_meta = get_meta(fname)
                except Exception:
                    factor_meta = None
            if factor_meta is None and hasattr(cache, "_meta"):
                # Research caches without accessor remain opaque for backtest.
                factor_meta = getattr(cache, "_meta", {}).get(str(fname))

            qualified: list[tuple[pd.Timestamp, object]] = []
            for panel_key in panel:
                snap_meta = resolve_factor_snapshot_metadata(factor_meta, panel_key)
                if not factor_snapshot_is_visible(panel_key, snap_meta, as_of_ts):
                    continue
                key_ts = _parse_as_of_timestamp(panel_key)
                if key_ts is None:
                    continue
                qualified.append((key_ts, panel_key))

            if not qualified:
                return None

            qualified.sort(key=lambda item: item[0])
            closest = qualified[-1][1]
            values: dict[str, float] = {}
            for code, val in panel[closest].items():
                fval = _as_finite_float(val)
                if fval is None:
                    continue
                code_s = str(code)
                if codes is None or code_s in codes or code in codes:
                    values[code_s] = fval
            # Snapshot exists but no usable finite fund values still blocks.
            if not values:
                return None
            per_factor_values[str(fname)] = values

        # Full intersection: only codes with finite values in every requested factor.
        code_sets = [set(vals.keys()) for vals in per_factor_values.values()]
        if not code_sets:
            return None
        common_codes = set.intersection(*code_sets)
        if not common_codes:
            return None

        raw: dict[str, float] = {}
        for code in common_codes:
            score = 0.0
            for fname, fw in finite_weights.items():
                score += per_factor_values[fname][code] * fw
            if not math.isfinite(score):
                continue
            raw[code] = float(score)

        return raw or None

    @classmethod
    def load(
        cls,
        date_range_or_config: tuple[str, str] | object | None = None,
        min_confidence: float | None = None,
        *,
        return_basis: str = DEFAULT_RETURN_BASIS,
        date_range: tuple[str, str] | None = None,
    ) -> BacktestData:
        """工厂方法：一次性加载所有数据。

        Args:
            date_range: (start_date, end_date) 格式 "YYYY-MM-DD"。
            min_confidence: 最低信号置信度。

        Returns:
            已加载完所有数据的 BacktestData 实例。
        """
        if date_range is not None:
            if date_range_or_config is not None:
                raise TypeError("provide either date_range or a positional/config argument, not both")
            config: object = date_range
        else:
            config = date_range_or_config
        if config is None:
            raise TypeError("BacktestData.load requires a date range or BacktestConfig-like object")
        if isinstance(config, tuple) and len(config) == 2:
            selected_date_range = config
            confidence = 0.3 if min_confidence is None else min_confidence
        else:
            selected_date_range = getattr(config, "date_range", None)
            if not isinstance(selected_date_range, tuple) or len(selected_date_range) != 2:
                raise TypeError(
                    "BacktestData.load expects (start, end) or a BacktestConfig-like object"
                )
            config_confidence = getattr(config, "min_confidence", 0.3)
            confidence = config_confidence if min_confidence is None else min_confidence
            return_basis = str(getattr(config, "return_basis", return_basis) or return_basis)

        data = cls(return_basis=return_basis)
        data.load_universe()
        if isinstance(config, tuple):
            # Keep the legacy date-range factory call compatible with simple
            # no-argument load_all_nav test doubles; config objects carry the
            # explicit min_nav_days contract.
            data.load_all_nav()
        else:
            data.load_all_nav(int(getattr(config, "min_nav_days", 60)))
        data.load_holdings()
        data.load_signals(selected_date_range, float(confidence))
        data.load_market_index()
        data.load_factor_cache()
        return data
