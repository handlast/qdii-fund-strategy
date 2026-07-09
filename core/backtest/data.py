"""回测数据层：统一数据加载和容器。

复用 scripts/_backtest_common.py 的加载函数，提供懒加载容器。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from core.config import DATA_DIR
from core.metrics import classify_nav_basis, select_nav_series, validate_nav_dataframe

log = logging.getLogger(__name__)

NAV_DIR: Path = DATA_DIR / "historical" / "nav"
UNIVERSE_FILE: Path = DATA_DIR / "historical" / "funds_universe.csv"
HOLDINGS_FILE: Path = DATA_DIR / "reports" / "fund_holdings.csv"
FACTOR_DAILY_DIR: Path = DATA_DIR / "factor" / "daily"
NEWS_DAILY_DIR: Path = DATA_DIR / "news" / "daily"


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


@dataclass(frozen=True)
class PositionedFund:
    """已分配仓位的基金。"""
    code: str
    name: str
    sector: str | None
    quality_score: float
    position_pct: float           # 仓位系数 0-1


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


@dataclass
class BacktestData:
    """回测数据容器，按需懒加载。"""
    universe: dict[str, str] = field(default_factory=dict)
    nav_cache: dict[str, pd.Series] = field(default_factory=dict)
    holdings: pd.DataFrame = field(default_factory=pd.DataFrame)
    _holdings_as_of: str | None = field(default=None, repr=False)
    signals: dict[str, PolicySignal] = field(default_factory=dict)
    market_index: pd.Series = field(default_factory=pd.Series)
    _nav_loaded: bool = field(default=False, repr=False)
    factor_cache: object | None = field(default=None, repr=False)  # FactorPanelCache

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

    def load_nav(self, code: str) -> pd.Series | None:
        """加载单只基金NAV。

        Args:
            code: 6位基金代码。

        Returns:
            以date为index的NAV序列，或None（文件不存在/数据不足）。
        """
        if not code or not isinstance(code, str):
            return None
        if code in self.nav_cache:
            return self.nav_cache[code]
        f = NAV_DIR / f"{code}.csv"
        if not f.exists():
            return None
        try:
            df = validate_nav_dataframe(pd.read_csv(f), context=f"BacktestData.load_nav:{f}")
            selection = select_nav_series(
                df,
                usage="return_metric",
                context=f"BacktestData.load_nav:{f}",
            )
            basis = classify_nav_basis(df, context=f"BacktestData.load_nav:{f}")
        except Exception:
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
        self.nav_cache[code] = series
        return series

    def load_all_nav(self, min_days: int = 60) -> dict[str, pd.Series]:
        """批量加载所有NAV。

        Args:
            min_days: 最少NAV天数，低于此值的基金跳过。

        Returns:
            {code: NAV series} 字典。
        """
        if self._nav_loaded:
            return self.nav_cache
        universe = self.load_universe()
        loaded = 0
        for code in universe:
            if code not in self.nav_cache:
                self.load_nav(code)
                if code in self.nav_cache:
                    loaded += 1
        self._nav_loaded = True
        log.info("NAV加载: %d 只（新增 %d）", len(self.nav_cache), loaded)
        return self.nav_cache

    def load_holdings(self, as_of: str | None = None) -> pd.DataFrame:
        """加载持仓数据，优先使用季度快照。

        Args:
            as_of: 截止日期 "YYYY-MM-DD"，用于选择最近的季度持仓快照。
                   为None时使用静态文件。

        Returns:
            DataFrame[fund_code, stock_code, stock_name, weight_pct]。
            文件不存在时返回空DataFrame。
        """
        # 缓存命中：同一as_of直接返回
        if not self.holdings.empty and as_of == self._holdings_as_of:
            return self.holdings

        # 尝试加载季度持仓快照 (data/reports/holdings_YYYYQN.csv)
        if as_of:
            quarterly = self._load_quarterly_holdings(as_of)
            if not quarterly.empty:
                self.holdings = quarterly
                self._holdings_as_of = as_of
                return quarterly

        # 回退到静态文件
        if not HOLDINGS_FILE.exists():
            log.warning("持仓文件不存在: %s", HOLDINGS_FILE)
            return pd.DataFrame()
        df = pd.read_csv(HOLDINGS_FILE, dtype={"fund_code": str, "stock_code": str})
        df["fund_code"] = df["fund_code"].str.zfill(6)
        df["stock_code"] = df["stock_code"].str.zfill(6)
        df["weight_pct"] = pd.to_numeric(df["weight_pct"], errors="coerce").fillna(0.0)
        self.holdings = df
        self._holdings_as_of = as_of
        log.info("持仓(静态): %d 行", len(df))
        return df

    def _load_quarterly_holdings(self, as_of: str) -> pd.DataFrame:
        """加载最近的季度持仓快照。

        扫描 data/reports/ 目录下 holdings_YYYYQN.csv 文件，
        选择 <= as_of 的最近季度。

        Args:
            as_of: 截止日期 "YYYY-MM-DD"。

        Returns:
            DataFrame 或空DataFrame（无季度文件时）。
        """
        import re
        reports_dir = DATA_DIR / "reports"
        pattern = re.compile(r"holdings_(\d{4})Q(\d)\.csv")

        # 扫描可用的季度文件
        available: list[tuple[int, int, Path]] = []
        for f in reports_dir.glob("holdings_*Q*.csv"):
            m = pattern.match(f.name)
            if m:
                year, quarter = int(m.group(1)), int(m.group(2))
                available.append((year, quarter, f))

        if not available:
            return pd.DataFrame()

        # 计算 as_of 所在季度
        dt = pd.Timestamp(as_of)
        as_of_q = (dt.month - 1) // 3 + 1
        as_of_key = (dt.year, as_of_q)

        # 选择 <= as_of 的最近季度
        available.sort(key=lambda x: (x[0], x[1]))
        best = None
        for year, quarter, path in available:
            if (year, quarter) <= as_of_key:
                best = (year, quarter, path)
            else:
                break

        if best is None:
            return pd.DataFrame()

        year, quarter, path = best
        try:
            df = pd.read_csv(path, dtype={"fund_code": str, "stock_code": str})
            df["fund_code"] = df["fund_code"].str.zfill(6)
            df["stock_code"] = df["stock_code"].str.zfill(6)
            df["weight_pct"] = pd.to_numeric(df["weight_pct"], errors="coerce").fillna(0.0)
            log.info("持仓(季度): %s Q%d, %d 行", year, quarter, len(df))
            return df
        except Exception as e:
            log.warning("季度持仓加载失败: %s -> %s", path, e)
            return pd.DataFrame()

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
        if self.signals:
            return self.signals

        if not date_range or len(date_range) != 2:
            log.warning("date_range 格式错误: %s", date_range)
            return {}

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
        f = NAV_DIR / f"{index_code}.csv"
        if not f.exists():
            for alt in ["沪深300", "中证500", "000300.SH"]:
                alt_f = NAV_DIR / f"{alt}.csv"
                if alt_f.exists():
                    f = alt_f
                    break
        if f.exists():
            try:
                df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
                self.market_index = df.set_index("date")["nav"]
            except Exception:
                pass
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
        as_of: str,
        factor_weights: dict[str, float],
        codes: set[str] | None = None,
    ) -> dict[str, float] | None:
        """从因子缓存计算加权评分。

        Args:
            as_of: 截止日期 "YYYY-MM-DD"，取 <= 此日期的最近快照。
            factor_weights: {因子名: 权重}。
            codes: 可选过滤集，只返回这些基金的评分。

        Returns:
            {code: weighted_score} 或 None（缓存不可用/无数据）。
        """
        cache = self.factor_cache
        if cache is None:
            return None
        raw: dict[str, float] = {}
        for fname, w in factor_weights.items():
            panel = cache.get(fname)
            if panel is None:
                continue
            available = sorted(d for d in panel if d <= as_of)
            if not available:
                continue
            closest = available[-1]
            for code, val in panel[closest].items():
                if val is not None and val == val:  # skip NaN
                    if codes is None or code in codes:
                        raw[code] = raw.get(code, 0) + val * w
        return raw or None

    @classmethod
    def load(cls, date_range: tuple[str, str], min_confidence: float = 0.3) -> BacktestData:
        """工厂方法：一次性加载所有数据。

        Args:
            date_range: (start_date, end_date) 格式 "YYYY-MM-DD"。
            min_confidence: 最低信号置信度。

        Returns:
            已加载完所有数据的 BacktestData 实例。
        """
        data = cls()
        data.load_universe()
        data.load_all_nav()
        data.load_holdings()
        data.load_signals(date_range, min_confidence)
        data.load_market_index()
        data.load_factor_cache()
        return data
