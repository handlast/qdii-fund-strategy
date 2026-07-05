"""Research-only GP validation for A-share market_state DCA multipliers.

This script is deliberately isolated from production daily_strategy code. It
only reads existing sidecar JSON and historical NAV CSV files, then writes
research outputs under results/research/.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR, RESULTS_DIR


STATE_DIR = DATA_DIR / "factor" / "daily" / "a_share_market_state"
NAV_DIR = DATA_DIR / "historical" / "nav"
FUND_NAMES = DATA_DIR / "fund_names.json"
OUT_DIR = RESULTS_DIR / "research"

TRAIN_START = pd.Timestamp("2021-01-01")
TRAIN_END = pd.Timestamp("2023-12-31")
VAL_START = pd.Timestamp("2024-01-01")
VAL_END = pd.Timestamp("2024-12-31")
TEST_START = pd.Timestamp("2025-01-01")
TEST_END = pd.Timestamp("2026-12-31")

MAIN_THEMES = [
    "其他主动/混合",
    "科技成长",
    "新能源",
    "金融/红利/周期",
    "宽基/指数主题",
]
STABILITY_THEMES = ["新能源", "科技成长", "宽基/指数主题"]

FEATURE_BASE = [
    "a_share_score",
    "a_share_regime_ord",
    "trend_score",
    "breadth_score",
    "liquidity_score",
    "style_score",
    "risk_score",
    "score_pctile_252",
    "risk_breadth_x",
    "trend_style_x",
    "regime_panic",
    "regime_weak",
    "regime_neutral",
    "regime_strong",
]
COMPONENTS = ["trend_score", "breadth_score", "liquidity_score", "style_score", "risk_score"]
OPS = ("add", "sub", "mul", "div", "neg")
CONST_TERMS = (-1.0, -0.5, 0.0, 0.5, 1.0)
MIN_INVESTED_RATIO = 0.95
MIN_THEME_STABLE_COUNT = 2
SIGNIFICANT_CALMAR_MULTIPLE = 1.10
HARD_REJECT_FITNESS = -1e9
MIN_HALF_RATE = 0.02
MAX_HALF_RATE = (1.0 - MIN_INVESTED_RATIO) * 2.0 + 1e-6


@dataclass(frozen=True)
class FundInfo:
    code: str
    name: str
    norm_name: str
    theme: str
    nav_len: int


@dataclass(frozen=True)
class GPNode:
    kind: str
    value: str | float
    children: tuple["GPNode", ...] = ()

    def eval(self, features: pd.DataFrame) -> np.ndarray:
        if self.kind == "feature":
            return features[str(self.value)].to_numpy(dtype=float)
        if self.kind == "const":
            return np.full(len(features), float(self.value), dtype=float)

        vals = [child.eval(features) for child in self.children]
        if self.value == "add":
            out = vals[0] + vals[1]
        elif self.value == "sub":
            out = vals[0] - vals[1]
        elif self.value == "mul":
            out = vals[0] * vals[1]
        elif self.value == "div":
            out = np.divide(vals[0], vals[1], out=np.zeros_like(vals[0]), where=np.abs(vals[1]) > 1e-8)
        elif self.value == "neg":
            out = -vals[0]
        else:
            out = np.zeros(len(features), dtype=float)
        return np.nan_to_num(out, nan=0.0, posinf=0.0, neginf=0.0)

    def depth(self) -> int:
        if not self.children:
            return 1
        return 1 + max(child.depth() for child in self.children)

    def nodes(self) -> int:
        return 1 + sum(child.nodes() for child in self.children)

    def expr(self) -> str:
        if self.kind == "feature":
            return str(self.value)
        if self.kind == "const":
            return f"{float(self.value):.1f}"
        if self.value == "neg":
            return f"neg({self.children[0].expr()})"
        return f"{self.value}({self.children[0].expr()}, {self.children[1].expr()})"

    def infix(self) -> str:
        if self.kind == "feature":
            return str(self.value)
        if self.kind == "const":
            return f"{float(self.value):.1f}"
        if self.value == "neg":
            return f"-({self.children[0].infix()})"
        symbols = {"add": "+", "sub": "-", "mul": "*", "div": "/"}
        return f"({self.children[0].infix()} {symbols.get(str(self.value), str(self.value))} {self.children[1].infix()})"


@dataclass(frozen=True)
class Rule:
    node: GPNode
    direction: str
    threshold: float
    train_fitness: float

    def key(self) -> str:
        return f"{self.node.expr()}|{self.direction}|{self.threshold:.8g}"

    def multiplier(self, features: pd.DataFrame) -> pd.Series:
        values = self.node.eval(features)
        if self.direction == "low":
            half = values <= self.threshold
        else:
            half = values >= self.threshold
        raw = pd.Series(np.where(half, 0.5, 1.0), index=features.index)
        return shift_to_next_trade(raw)

    def description(self) -> str:
        op = "<=" if self.direction == "low" else ">="
        return f"half when {self.node.infix()} {op} {self.threshold:.4f}; otherwise 1.0"


def load_json_text(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def finite(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def rolling_percentile(series: pd.Series, window: int = 252, min_periods: int = 60) -> pd.Series:
    def rank_last(values: np.ndarray) -> float:
        cur = values[-1]
        if not np.isfinite(cur):
            return np.nan
        valid = values[np.isfinite(values)]
        if len(valid) < min_periods:
            return np.nan
        return float((valid <= cur).mean())

    return series.rolling(window, min_periods=min_periods).apply(rank_last, raw=True)


def load_state_features() -> tuple[pd.DataFrame, pd.DataFrame]:
    rows: list[dict[str, Any]] = []
    for path in sorted(STATE_DIR.glob("*.json")):
        if path.name.startswith("_"):
            continue
        payload = load_json_text(path)
        if not isinstance(payload, dict):
            continue
        row = {
            "date": pd.to_datetime(payload.get("date"), errors="coerce"),
            "a_share_score": finite(payload.get("a_share_score"), np.nan),
            "a_share_regime": str(payload.get("a_share_regime") or ""),
            "trend_score": finite(payload.get("trend_score"), np.nan),
            "breadth_score": finite(payload.get("breadth_score"), np.nan),
            "liquidity_score": finite(payload.get("liquidity_score"), np.nan),
            "style_score": finite(payload.get("style_score"), np.nan),
            "risk_score": finite(payload.get("risk_score"), np.nan),
            "top_style": str(payload.get("top_style") or ""),
        }
        rows.append(row)

    raw = pd.DataFrame(rows).dropna(subset=["date"]).sort_values("date").drop_duplicates("date")
    raw = raw.set_index("date")
    regime_ord = {"panic": 0.0, "weak": 1.0, "neutral": 2.0, "strong": 3.0}
    raw["a_share_regime_ord"] = raw["a_share_regime"].map(regime_ord).fillna(1.5)
    for regime in ("panic", "weak", "neutral", "strong"):
        raw[f"regime_{regime}"] = (raw["a_share_regime"] == regime).astype(float)

    for col in ["a_share_score", *COMPONENTS]:
        raw[f"{col}_chg_5d"] = raw[col].diff(5) / 100.0
        raw[f"{col}_chg_20d"] = raw[col].diff(20) / 100.0
        raw[f"{col}_pctile_252"] = rolling_percentile(raw[col])

    raw["score_pctile_252"] = raw["a_share_score_pctile_252"]
    raw["risk_breadth_x"] = ((raw["risk_score"] - 50.0) / 50.0) * ((raw["breadth_score"] - 50.0) / 50.0)
    raw["trend_style_x"] = ((raw["trend_score"] - 50.0) / 50.0) * ((raw["style_score"] - 50.0) / 50.0)

    top_styles = pd.get_dummies(raw["top_style"], prefix="top_style", dtype=float)
    top_styles.columns = [sanitize_feature_name(c) for c in top_styles.columns]
    raw = pd.concat([raw, top_styles], axis=1)

    feature_cols = list(FEATURE_BASE)
    for col in COMPONENTS:
        feature_cols.extend([f"{col}_chg_5d", f"{col}_chg_20d", f"{col}_pctile_252"])
    feature_cols.extend(list(top_styles.columns))
    feature_cols = [c for c in feature_cols if c in raw.columns]

    raw[feature_cols] = raw[feature_cols].astype(float)
    raw[feature_cols] = raw[feature_cols].ffill().fillna(0.0)

    train = raw.loc[(raw.index >= TRAIN_START) & (raw.index <= TRAIN_END), feature_cols]
    means = train.mean()
    stds = train.std(ddof=0).replace(0.0, 1.0).fillna(1.0)
    z = ((raw[feature_cols] - means) / stds).clip(-5.0, 5.0)
    z.columns = feature_cols
    return raw, z


def sanitize_feature_name(value: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z_\u4e00-\u9fff]+", "_", value)
    return cleaned.strip("_")


def reject_fund(name: str) -> bool:
    upper = name.upper()
    exclude_terms = [
        "QDII",
        "FOF",
        "REIT",
        "REITS",
        "货币",
        "现金",
        "理财",
        "同业存单",
        "债",
        "短融",
        "固收",
        "绝对收益",
        "黄金",
        "白银",
        "商品",
        "豆粕",
        "油气",
        "原油",
        "香港",
        "港股",
        "恒生",
        "美国",
        "全球",
        "海外",
        "亚太",
        "日本",
        "德国",
        "印度",
        "越南",
        "纳斯达克",
        "纳指",
        "标普",
        "MSCI",
        "美元",
    ]
    return any(term in upper or term in name for term in exclude_terms)


def allow_fund(name: str) -> bool:
    allow_terms = [
        "混合",
        "股票",
        "指数",
        "ETF",
        "联接",
        "增强",
        "量化",
        "行业",
        "主题",
        "成长",
        "价值",
        "中证",
        "沪深",
        "创业板",
        "科创",
        "上证",
        "国证",
        "红利",
        "周期",
        "科技",
        "新能源",
        "消费",
        "医药",
        "金融",
    ]
    upper = name.upper()
    return any(term in name or term in upper for term in allow_terms)


def normalize_name(name: str) -> str:
    s = name
    s = re.sub(r"\([^)]*(后端|A类|C类|B类|人民币|美元|场外|场内)[^)]*\)", "", s, flags=re.I)
    s = re.sub(r"(发起式|人民币|场外|场内|后端)", "", s)
    s = re.sub(r"[\s·（）()_-]+", "", s)
    s = re.sub(r"(A|B|C|D|E|I|Y|R|A/B|A类|B类|C类|D类|E类|I类|Y类)$", "", s, flags=re.I)
    s = re.sub(r"(联接|连接)(A|C)$", r"\1", s, flags=re.I)
    return s


def classify_theme(name: str) -> str:
    if any(k in name for k in ["消费", "食品", "饮料", "白酒", "医药", "医疗", "生物", "健康", "创新药"]):
        return "消费/医药"
    if any(k in name for k in ["新能源", "光伏", "锂", "电池", "碳中和", "低碳", "环保", "电动车", "智能汽车"]):
        return "新能源"
    if any(k in name for k in ["科技", "半导体", "芯片", "电子", "信息", "计算机", "软件", "互联网", "通信", "人工智能", "数字", "机器人", "TMT", "科创", "高端制造", "先进制造"]):
        return "科技成长"
    if any(k in name for k in ["金融", "银行", "证券", "保险", "红利", "周期", "有色", "煤炭", "钢铁", "石油", "化工", "资源", "地产", "基建", "建材", "机械", "军工"]):
        return "金融/红利/周期"
    if any(k in name for k in ["沪深300", "中证500", "中证1000", "中证800", "中证A500", "上证50", "创业板", "科创50", "宽基", "指数", "ETF", "增强", "联接", "上证综指"]):
        return "宽基/指数主题"
    return "其他主动/混合"


def load_fund_names() -> dict[str, str]:
    raw = load_json_text(FUND_NAMES)
    return {str(k).zfill(6): str(v) for k, v in raw.items()}


def pick_universe(fund_names: dict[str, str]) -> tuple[list[FundInfo], dict[str, pd.DataFrame]]:
    candidates: list[FundInfo] = []
    nav_data: dict[str, pd.DataFrame] = {}
    for path in sorted(NAV_DIR.glob("*.csv")):
        code = path.stem.zfill(6)
        name = fund_names.get(code)
        if not name or reject_fund(name) or not allow_fund(name):
            continue
        try:
            df = pd.read_csv(path, parse_dates=["date"], usecols=["date", "nav"])
        except Exception:
            continue
        df = df.dropna(subset=["date", "nav"]).sort_values("date").drop_duplicates("date")
        df["nav"] = pd.to_numeric(df["nav"], errors="coerce")
        df = df.dropna(subset=["nav"])
        if len(df) < 250:
            continue
        norm = normalize_name(name)
        candidates.append(FundInfo(code, name, norm, classify_theme(name), len(df)))
        nav_data[code] = df

    best_by_name: dict[str, FundInfo] = {}
    for info in candidates:
        old = best_by_name.get(info.norm_name)
        if old is None:
            best_by_name[info.norm_name] = info
            continue
        old_score = (old.nav_len, 1 if old.name.endswith("A") else 0, -int(old.code))
        new_score = (info.nav_len, 1 if info.name.endswith("A") else 0, -int(info.code))
        if new_score > old_score:
            best_by_name[info.norm_name] = info

    universe = sorted(best_by_name.values(), key=lambda x: x.code)
    keep = {info.code for info in universe}
    nav_data = {code: nav_data[code] for code in keep}
    return universe, nav_data


def build_nav_matrix(
    nav_data: dict[str, pd.DataFrame],
    state_dates: pd.DatetimeIndex,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    frames: dict[str, pd.Series] = {}
    for code, df in nav_data.items():
        s = df.set_index("date")["nav"].sort_index()
        frames[code] = s
    nav = pd.DataFrame(frames).reindex(state_dates)
    valid = nav.notna()
    nav_ffill = nav.ffill()
    return nav_ffill, valid


def build_theme_navs(
    nav_ffill: pd.DataFrame,
    valid: pd.DataFrame,
    universe: list[FundInfo],
) -> tuple[pd.DataFrame, pd.DataFrame, list[FundInfo]]:
    meta = pd.DataFrame([info.__dict__ for info in universe]).set_index("code")
    theme_navs: dict[str, pd.Series] = {}
    theme_valid: dict[str, pd.Series] = {}
    infos: list[FundInfo] = []
    for theme in MAIN_THEMES:
        codes = [code for code in meta.index if meta.loc[code, "theme"] == theme and code in nav_ffill.columns]
        if not codes:
            continue
        rets = nav_ffill[codes].pct_change(fill_method=None)
        rets = rets.where(valid[codes]).mean(axis=1, skipna=True).fillna(0.0)
        theme_navs[theme] = (1.0 + rets).cumprod()
        theme_valid[theme] = valid[codes].any(axis=1)
        infos.append(FundInfo(theme, theme, theme, theme, int(theme_valid[theme].sum())))
    return pd.DataFrame(theme_navs), pd.DataFrame(theme_valid), infos


def shift_to_next_trade(raw_multiplier: pd.Series) -> pd.Series:
    return raw_multiplier.shift(1).fillna(1.0).clip(lower=0.5, upper=1.0)


def strategy_multipliers(raw_state: pd.DataFrame, train_score_threshold: float) -> dict[str, pd.Series]:
    baseline = pd.Series(1.0, index=raw_state.index)
    weak_panic = pd.Series(
        np.where(raw_state["a_share_regime"].isin(["weak", "panic"]), 0.5, 1.0),
        index=raw_state.index,
    )
    weak_only = pd.Series(
        np.where(raw_state["a_share_regime"].eq("weak"), 0.5, 1.0),
        index=raw_state.index,
    )
    score_bottom = pd.Series(
        np.where(raw_state["a_share_score"] <= train_score_threshold, 0.5, 1.0),
        index=raw_state.index,
    )
    return {
        "baseline_fixed": baseline,
        "regime_weak_panic_half": shift_to_next_trade(weak_panic),
        "regime_weak_half_panic_normal": shift_to_next_trade(weak_only),
        "score_bottom_tercile_half": shift_to_next_trade(score_bottom),
    }


def simulate_matrix(
    nav_ffill: pd.DataFrame,
    valid: pd.DataFrame,
    multiplier: pd.Series,
    start: pd.Timestamp,
    end: pd.Timestamp,
    infos: list[FundInfo],
    strategy: str,
    segment: str,
) -> pd.DataFrame:
    dates = nav_ffill.index
    mask = (dates >= start) & (dates <= end)
    if not mask.any():
        return pd.DataFrame()

    codes = [info.code for info in infos if info.code in nav_ffill.columns]
    nav = nav_ffill.loc[mask, codes].to_numpy(dtype=float)
    is_valid = valid.loc[mask, codes].to_numpy(dtype=bool) & np.isfinite(nav) & (nav > 0)
    mult = multiplier.reindex(dates).ffill().fillna(1.0).loc[mask].to_numpy(dtype=float).reshape(-1, 1)
    planned_step = is_valid.astype(float)
    invest_step = planned_step * mult
    cash_step = planned_step * (1.0 - mult)

    units = np.cumsum(np.divide(invest_step, nav, out=np.zeros_like(nav), where=is_valid), axis=0)
    cash = np.cumsum(cash_step, axis=0)
    planned = np.cumsum(planned_step, axis=0)
    invested = np.cumsum(invest_step, axis=0)
    total_value = units * nav + cash
    fund_value = units * nav
    ratio = np.divide(total_value, planned, out=np.full_like(total_value, np.nan), where=planned > 0)
    ratio_for_cummax = np.where(np.isfinite(ratio), ratio, -np.inf)
    roll_max = np.maximum.accumulate(ratio_for_cummax, axis=0)
    dd = np.divide(ratio, roll_max, out=np.full_like(ratio, np.nan), where=roll_max > 0) - 1.0

    planned_total = planned[-1]
    invested_total = invested[-1]
    final_total = total_value[-1]
    final_fund = fund_value[-1]
    with np.errstate(invalid="ignore", divide="ignore"):
        total_return = final_total / planned_total - 1.0
        invested_return = final_fund / invested_total - 1.0
        invested_ratio = invested_total / planned_total
    max_dd = np.full(dd.shape[1], np.nan, dtype=float)
    has_dd = np.isfinite(dd).any(axis=0)
    if has_dd.any():
        max_dd[has_dd] = np.nanmin(dd[:, has_dd], axis=0)
    n_days = max((pd.Timestamp(end) - pd.Timestamp(start)).days, 1)
    ann_return = np.where(
        total_return > -0.999,
        np.power(1.0 + total_return, 365.0 / n_days) - 1.0,
        np.nan,
    )
    calmar = np.divide(ann_return, np.abs(max_dd), out=np.zeros_like(ann_return), where=np.abs(max_dd) > 1e-8)
    ret_dd = np.divide(total_return, np.abs(max_dd), out=np.zeros_like(total_return), where=np.abs(max_dd) > 1e-8)

    info_map = {info.code: info for info in infos}
    rows: list[dict[str, Any]] = []
    for i, code in enumerate(codes):
        if planned_total[i] <= 0 or not np.isfinite(total_return[i]):
            continue
        info = info_map[code]
        rows.append(
            {
                "segment": segment,
                "strategy": strategy,
                "fund_code": code,
                "fund_name": info.name,
                "theme": info.theme,
                "total_return": float(total_return[i]),
                "max_drawdown": float(max_dd[i]) if np.isfinite(max_dd[i]) else np.nan,
                "return_drawdown": float(ret_dd[i]) if np.isfinite(ret_dd[i]) else np.nan,
                "invested_ratio": float(invested_ratio[i]) if np.isfinite(invested_ratio[i]) else np.nan,
                "invested_return": float(invested_return[i]) if np.isfinite(invested_return[i]) else np.nan,
                "annualized_return": float(ann_return[i]) if np.isfinite(ann_return[i]) else np.nan,
                "calmar": float(calmar[i]) if np.isfinite(calmar[i]) else np.nan,
                "planned_units": float(planned_total[i]),
            }
        )
    return pd.DataFrame(rows)


def summarize(metrics: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    baseline = metrics[metrics["strategy"] == "baseline_fixed"][
        ["segment", "fund_code", "total_return", "calmar", "invested_return"]
    ].rename(
        columns={
            "total_return": "baseline_total_return",
            "calmar": "baseline_calmar",
            "invested_return": "baseline_invested_return",
        }
    )
    enriched = metrics.merge(baseline, on=["segment", "fund_code"], how="left")
    enriched["win_vs_baseline"] = enriched["total_return"] >= enriched["baseline_total_return"]

    agg_cols = [
        "total_return",
        "max_drawdown",
        "return_drawdown",
        "invested_ratio",
        "invested_return",
        "annualized_return",
        "calmar",
        "win_vs_baseline",
    ]
    theme = (
        enriched.groupby(["segment", "strategy", "theme"], as_index=False)
        .agg({**{c: "mean" for c in agg_cols}, "fund_code": "count"})
        .rename(columns={"fund_code": "n_funds", "win_vs_baseline": "win_rate_vs_baseline"})
    )

    overall_rows: list[dict[str, Any]] = []
    for (segment, strategy), group in theme[theme["theme"].isin(MAIN_THEMES)].groupby(["segment", "strategy"]):
        row: dict[str, Any] = {"segment": segment, "strategy": strategy, "theme": "ALL_THEME_EQUAL"}
        for col in agg_cols:
            out_col = "win_rate_vs_baseline" if col == "win_vs_baseline" else col
            src_col = "win_rate_vs_baseline" if col == "win_vs_baseline" else col
            row[out_col] = float(group[src_col].mean())
        row["n_funds"] = int(group["n_funds"].sum())
        overall_rows.append(row)
    overall = pd.DataFrame(overall_rows)
    return overall, theme


def random_leaf(rng: random.Random, feature_cols: list[str]) -> GPNode:
    if rng.random() < 0.85:
        return GPNode("feature", rng.choice(feature_cols))
    return GPNode("const", rng.choice(CONST_TERMS))


def random_tree(rng: random.Random, feature_cols: list[str], max_depth: int) -> GPNode:
    if max_depth <= 1 or rng.random() < 0.28:
        return random_leaf(rng, feature_cols)
    op = rng.choice(OPS)
    if op == "neg":
        return GPNode("op", op, (random_tree(rng, feature_cols, max_depth - 1),))
    return GPNode(
        "op",
        op,
        (
            random_tree(rng, feature_cols, max_depth - 1),
            random_tree(rng, feature_cols, max_depth - 1),
        ),
    )


def collect_paths(node: GPNode, prefix: tuple[int, ...] = ()) -> list[tuple[int, ...]]:
    paths = [prefix]
    for i, child in enumerate(node.children):
        paths.extend(collect_paths(child, prefix + (i,)))
    return paths


def subtree_at(node: GPNode, path: tuple[int, ...]) -> GPNode:
    cur = node
    for idx in path:
        cur = cur.children[idx]
    return cur


def replace_subtree(node: GPNode, path: tuple[int, ...], replacement: GPNode) -> GPNode:
    if not path:
        return replacement
    idx = path[0]
    children = list(node.children)
    children[idx] = replace_subtree(children[idx], path[1:], replacement)
    return GPNode(node.kind, node.value, tuple(children))


def crossover(rng: random.Random, left: GPNode, right: GPNode, max_depth: int) -> GPNode:
    lp = rng.choice(collect_paths(left))
    rp = rng.choice(collect_paths(right))
    child = replace_subtree(left, lp, subtree_at(right, rp))
    if child.depth() > max_depth:
        return left
    return child


def mutate(rng: random.Random, node: GPNode, feature_cols: list[str], max_depth: int) -> GPNode:
    path = rng.choice(collect_paths(node))
    replacement = random_tree(rng, feature_cols, max_depth=max(1, max_depth - len(path)))
    child = replace_subtree(node, path, replacement)
    if child.depth() > max_depth:
        return node
    return child


def evaluate_rule_metrics(
    multiplier: pd.Series,
    nav_ffill: pd.DataFrame,
    valid: pd.DataFrame,
    infos: list[FundInfo],
    segment: str,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> dict[str, float]:
    tmp = simulate_matrix(nav_ffill, valid, multiplier, start, end, infos, "candidate", segment)
    if tmp.empty:
        return {}
    return {
        "total_return": float(tmp["total_return"].mean()),
        "max_drawdown": float(tmp["max_drawdown"].mean()),
        "return_drawdown": float(tmp["return_drawdown"].mean()),
        "invested_ratio": float(tmp["invested_ratio"].mean()),
        "invested_return": float(tmp["invested_return"].mean()),
        "annualized_return": float(tmp["annualized_return"].mean()),
        "calmar": float(tmp["calmar"].mean()),
    }


def count_switches(multiplier: pd.Series, start: pd.Timestamp, end: pd.Timestamp) -> int:
    sub = multiplier.loc[(multiplier.index >= start) & (multiplier.index <= end)]
    if sub.empty:
        return 0
    return int((sub != sub.shift()).sum() - 1)


def fitness_from_metrics(
    candidate: dict[str, float],
    baseline: dict[str, float],
    complexity: int,
    switch_count: int,
    n_days: int,
) -> float:
    if not candidate:
        return HARD_REJECT_FITNESS
    calmar_imp = candidate["calmar"] - baseline["calmar"]
    invested_imp = candidate["invested_return"] - baseline["invested_return"]
    total_imp = candidate["total_return"] - baseline["total_return"]
    if candidate["invested_ratio"] < MIN_INVESTED_RATIO:
        return HARD_REJECT_FITNESS
    if total_imp < 0:
        return HARD_REJECT_FITNESS + total_imp
    if calmar_imp > 0 and candidate["total_return"] <= baseline["total_return"]:
        return HARD_REJECT_FITNESS + total_imp
    switch_rate = switch_count / max(n_days / 252.0, 0.1)
    low_invest_penalty = max(0.0, 1.0 - candidate["invested_ratio"]) * 1.5
    cash_only_penalty = 0.50 if calmar_imp > 0 and invested_imp <= 0 else 0.0
    return (
        1.60 * total_imp
        + 0.90 * calmar_imp
        + 0.20 * max(invested_imp, 0.0)
        - 0.010 * complexity
        - 0.004 * switch_rate
        - low_invest_penalty
        - cash_only_penalty
    )


def best_rule_for_node(
    node: GPNode,
    features: pd.DataFrame,
    theme_nav: pd.DataFrame,
    theme_valid: pd.DataFrame,
    theme_infos: list[FundInfo],
    baseline_train: dict[str, float],
) -> Rule | None:
    if node.nodes() > 15 or node.depth() > 5:
        return None
    values = pd.Series(node.eval(features), index=features.index).replace([np.inf, -np.inf], np.nan).fillna(0.0)
    train_values = values.loc[(values.index >= TRAIN_START) & (values.index <= TRAIN_END)]
    if train_values.nunique() < 5 or float(train_values.std(ddof=0)) < 1e-8:
        return None
    thresholds = sorted(set(float(train_values.quantile(q)) for q in (0.05, 0.10, 0.20, 0.33, 0.50, 0.67, 0.80, 0.90, 0.95)))
    best: Rule | None = None
    best_fit = -1e9
    for threshold in thresholds:
        for direction in ("low", "high"):
            half = values <= threshold if direction == "low" else values >= threshold
            raw = pd.Series(np.where(half, 0.5, 1.0), index=features.index)
            mult = shift_to_next_trade(raw)
            train_mult = mult.loc[(mult.index >= TRAIN_START) & (mult.index <= TRAIN_END)]
            half_rate = float((train_mult == 0.5).mean())
            if half_rate < MIN_HALF_RATE or half_rate > MAX_HALF_RATE:
                continue
            switches = count_switches(mult, TRAIN_START, TRAIN_END)
            train_metrics = evaluate_rule_metrics(
                mult,
                theme_nav,
                theme_valid,
                theme_infos,
                "train",
                TRAIN_START,
                TRAIN_END,
            )
            fit = fitness_from_metrics(
                train_metrics,
                baseline_train,
                node.nodes(),
                switches,
                max(len(train_mult), 1),
            )
            if fit > best_fit:
                best_fit = fit
                best = Rule(node, direction, threshold, fit)
    return best


def evolve_gp(
    features: pd.DataFrame,
    theme_nav: pd.DataFrame,
    theme_valid: pd.DataFrame,
    theme_infos: list[FundInfo],
    baseline_train: dict[str, float],
    baseline_val: dict[str, float],
    population_size: int,
    generations: int,
    seed: int,
) -> tuple[Rule | None, pd.DataFrame]:
    rng = random.Random(seed)
    feature_cols = list(features.columns)
    population = [random_tree(rng, feature_cols, max_depth=4) for _ in range(population_size)]
    seen: dict[str, dict[str, Any]] = {}
    seen_rules: dict[str, Rule] = {}

    def evaluate_node(node: GPNode) -> tuple[float, Rule | None, dict[str, Any] | None]:
        rule = best_rule_for_node(node, features, theme_nav, theme_valid, theme_infos, baseline_train)
        if rule is None:
            return -1e9, None, None
        mult = rule.multiplier(features)
        val_metrics = evaluate_rule_metrics(
            mult,
            theme_nav,
            theme_valid,
            theme_infos,
            "validation",
            VAL_START,
            VAL_END,
        )
        val_switches = count_switches(mult, VAL_START, VAL_END)
        val_fit = fitness_from_metrics(
            val_metrics,
            baseline_val,
            rule.node.nodes(),
            val_switches,
            int(((features.index >= VAL_START) & (features.index <= VAL_END)).sum()),
        )
        rec = {
            "expression": rule.node.expr(),
            "infix": rule.node.infix(),
            "direction": rule.direction,
            "threshold": rule.threshold,
            "nodes": rule.node.nodes(),
            "depth": rule.node.depth(),
            "train_fitness": rule.train_fitness,
            "validation_fitness": val_fit,
            "validation_switches": val_switches,
            **{f"validation_{k}": v for k, v in val_metrics.items()},
        }
        key = rule.key()
        old = seen.get(key)
        if old is None or val_fit > float(old["validation_fitness"]):
            seen[key] = rec
            seen_rules[key] = rule
        return rule.train_fitness, rule, rec

    scored: list[tuple[float, GPNode]] = []
    for gen in range(generations):
        scored = []
        for node in population:
            fit, _rule, _rec = evaluate_node(node)
            scored.append((fit, node))
        scored.sort(key=lambda item: item[0], reverse=True)
        print(f"GP generation {gen + 1}/{generations}: best_train_fitness={scored[0][0]:.6f}", flush=True)
        elites = [node for _, node in scored[: max(4, population_size // 10)]]
        next_pop = elites[:]
        while len(next_pop) < population_size:
            if rng.random() < 0.65:
                p1 = tournament(rng, scored)
                p2 = tournament(rng, scored)
                child = crossover(rng, p1, p2, max_depth=5)
            else:
                child = tournament(rng, scored)
            if rng.random() < 0.35:
                child = mutate(rng, child, feature_cols, max_depth=5)
            next_pop.append(child)
        population = next_pop

    for node in population:
        evaluate_node(node)

    candidates = pd.DataFrame(seen.values())
    if candidates.empty:
        return None, candidates
    candidates["_rule_key"] = candidates.apply(candidate_rule_key, axis=1)
    candidates["validation_theme_stable_count"] = candidates["_rule_key"].map(
        lambda key: validation_theme_stable_count(
            seen_rules.get(str(key)),
            theme_nav,
            theme_valid,
            theme_infos,
            features,
        )
    )
    candidates = candidates.sort_values("validation_fitness", ascending=False).reset_index(drop=True)
    eligible = candidates[
        (candidates["validation_fitness"] > HARD_REJECT_FITNESS / 2)
        & (candidates["validation_invested_ratio"] >= MIN_INVESTED_RATIO)
        & (candidates["validation_total_return"] >= baseline_val["total_return"])
        & (candidates["validation_theme_stable_count"] >= MIN_THEME_STABLE_COUNT)
    ]
    if eligible.empty:
        candidates = candidates.drop(columns=["_rule_key"], errors="ignore")
        return None, candidates
    candidates = eligible.reset_index(drop=True)
    top = candidates.iloc[0]
    best_rule = seen_rules.get(str(top["_rule_key"]))
    candidates = candidates.drop(columns=["_rule_key"], errors="ignore")
    if best_rule is None:
        return None, candidates
    return best_rule, candidates


def candidate_rule_key(row: pd.Series) -> str:
    return f"{row['expression']}|{row['direction']}|{float(row['threshold']):.8g}"


def theme_stability_rows(
    theme: pd.DataFrame,
    segment: str,
    candidate_strategy: str,
) -> list[dict[str, Any]]:
    stable = []
    for th in STABILITY_THEMES:
        b = theme[(theme["segment"] == segment) & (theme["strategy"] == "baseline_fixed") & (theme["theme"] == th)]
        g = theme[(theme["segment"] == segment) & (theme["strategy"] == candidate_strategy) & (theme["theme"] == th)]
        if b.empty or g.empty:
            continue
        br = b.iloc[0]
        gr = g.iloc[0]
        ok = (
            gr["invested_ratio"] >= MIN_INVESTED_RATIO
            and gr["total_return"] >= br["total_return"]
            and gr["calmar"] >= br["calmar"] * SIGNIFICANT_CALMAR_MULTIPLE
        )
        stable.append(
            {
                "theme": th,
                "stable": bool(ok),
                "total_return_alpha": float(gr["total_return"] - br["total_return"]),
                "calmar_alpha": float(gr["calmar"] - br["calmar"]),
                "invested_ratio": float(gr["invested_ratio"]),
            }
        )
    return stable


def validation_theme_stable_count(
    rule: Rule | None,
    theme_nav: pd.DataFrame,
    theme_valid: pd.DataFrame,
    theme_infos: list[FundInfo],
    features: pd.DataFrame,
) -> int:
    if rule is None:
        return 0
    mult = rule.multiplier(features)
    frames = [
        simulate_matrix(theme_nav, theme_valid, pd.Series(1.0, index=features.index), VAL_START, VAL_END, theme_infos, "baseline_fixed", "validation_2024"),
        simulate_matrix(theme_nav, theme_valid, mult, VAL_START, VAL_END, theme_infos, "candidate", "validation_2024"),
    ]
    _overall, theme = summarize(pd.concat(frames, ignore_index=True))
    stable = theme_stability_rows(theme, "validation_2024", "candidate")
    return sum(1 for row in stable if row["stable"])


def tournament(rng: random.Random, scored: list[tuple[float, GPNode]], k: int = 4) -> GPNode:
    picks = [rng.choice(scored) for _ in range(k)]
    picks.sort(key=lambda item: item[0], reverse=True)
    return picks[0][1]


def run_all_metrics(
    nav_ffill: pd.DataFrame,
    valid: pd.DataFrame,
    universe: list[FundInfo],
    strategies: dict[str, pd.Series],
) -> pd.DataFrame:
    segments = {
        "train_2021_2023": (TRAIN_START, TRAIN_END),
        "validation_2024": (VAL_START, VAL_END),
        "test_2025_2026": (TEST_START, TEST_END),
    }
    frames = []
    for segment, (start, end) in segments.items():
        for name, multiplier in strategies.items():
            frames.append(simulate_matrix(nav_ffill, valid, multiplier, start, end, universe, name, segment))
    return pd.concat(frames, ignore_index=True)


def acceptance(
    overall: pd.DataFrame,
    theme: pd.DataFrame,
    best_rule: Rule | None,
) -> dict[str, Any]:
    test = overall[(overall["segment"] == "test_2025_2026") & (overall["theme"] == "ALL_THEME_EQUAL")]
    base = test[test["strategy"] == "baseline_fixed"].iloc[0].to_dict()
    gp_rows = test[test["strategy"] == "gp_best_rule"]
    if gp_rows.empty or best_rule is None:
        return {"passed": False, "reason": "no_gp_rule"}
    gp = gp_rows.iloc[0].to_dict()
    stable = theme_stability_rows(theme, "test_2025_2026", "gp_best_rule")
    cash_breakdown = cash_cushion_breakdown(base, gp)

    checks = {
        "total_return_not_below_baseline": gp["total_return"] >= base["total_return"],
        "invested_ratio_at_least_95": gp["invested_ratio"] >= MIN_INVESTED_RATIO,
        "max_drawdown_not_obviously_worse": gp["max_drawdown"] >= base["max_drawdown"] - 0.01,
        "calmar_clearly_better_without_return_loss": (
            gp["calmar"] >= base["calmar"] * SIGNIFICANT_CALMAR_MULTIPLE
            and gp["total_return"] >= base["total_return"]
        ),
        "two_of_three_key_themes_stable": sum(1 for x in stable if x["stable"]) >= MIN_THEME_STABLE_COUNT,
        "simple_interpretable_rule": best_rule.node.nodes() <= 15 and best_rule.node.depth() <= 5,
        "not_cash_cushion_only": not bool(cash_breakdown["cash_cushion_suspect"]),
    }
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "theme_stability": stable,
        "baseline_test": base,
        "gp_test": gp,
        "cash_cushion_breakdown": cash_breakdown,
        "cash_cushion_attribution": infer_cash_cushion(base, gp),
    }


def cash_cushion_breakdown(base: dict[str, Any], gp: dict[str, Any]) -> dict[str, Any]:
    total_alpha = float(gp["total_return"] - base["total_return"])
    invested_alpha = float(gp["invested_return"] - base["invested_return"])
    calmar_alpha = float(gp["calmar"] - base["calmar"])
    drawdown_alpha = float(gp["max_drawdown"] - base["max_drawdown"])
    return {
        "total_return_alpha": total_alpha,
        "invested_return_alpha": invested_alpha,
        "calmar_alpha": calmar_alpha,
        "max_drawdown_alpha": drawdown_alpha,
        "invested_ratio_gap": float(gp["invested_ratio"] - 1.0),
        "cash_cushion_suspect": bool(
            gp["invested_ratio"] < MIN_INVESTED_RATIO
            or total_alpha < 0
            or (calmar_alpha > 0 and total_alpha <= 0)
        ),
    }


def infer_cash_cushion(base: dict[str, Any], gp: dict[str, Any]) -> str:
    if gp["total_return"] < base["total_return"]:
        return "存在：总收益低于 baseline，即使投入收益率更高也判定为少投现金垫嫌疑"
    if gp["invested_ratio"] < MIN_INVESTED_RATIO:
        return "存在：投入比例低于 95% 硬约束，回撤或 Calmar 改善不可视为择时有效"
    if gp["invested_ratio"] >= 0.98:
        return "未见明显少投现金垫"
    if gp["invested_return"] <= base["invested_return"]:
        return "存在：投入收益率未超过 baseline，改善若有主要来自少投"
    if gp["calmar"] > base["calmar"] and gp["max_drawdown"] > base["max_drawdown"]:
        return "部分存在：回撤改善受少投现金垫影响，但收益端未完全失效"
    return "未构成主要归因"


def pct(x: float) -> str:
    if not np.isfinite(x):
        return ""
    return f"{x * 100:.2f}%"


def render_markdown(
    overall: pd.DataFrame,
    theme: pd.DataFrame,
    candidates: pd.DataFrame,
    best_rule: Rule | None,
    universe: list[FundInfo],
    acc: dict[str, Any],
    out_path: Path,
) -> None:
    lines: list[str] = []
    lines.append("# A股 market_state GP research-only 验证")
    lines.append("")
    lines.append("## 结论")
    passed = bool(acc.get("passed"))
    if passed:
        lines.append("GP 规则通过 2025-2026 样本外验收，但本脚本仍不授权生产或 shadow mode 接入。")
    else:
        lines.append("GP 未通过 2025-2026 样本外验收。A股 market_state 继续只做旁路观察，不进入交易。")
    lines.append("")
    if best_rule is not None:
        lines.append("## 最佳 GP 规则")
        lines.append(f"- 规则: `{best_rule.description()}`")
        lines.append(f"- 表达式: `{best_rule.node.expr()}`")
        lines.append(f"- 复杂度: nodes={best_rule.node.nodes()}, depth={best_rule.node.depth()}")
        lines.append("- 说明: GP 特征使用 2021-2023 train 均值/标准差做 z-score，规则信号再顺延到下一交易日执行，避免同日未来收益泄漏。")
        lines.append("")

    lines.append("## 基金池")
    theme_counts = pd.Series([info.theme for info in universe]).value_counts().to_dict()
    lines.append(f"- 清洗去重后基金数: {len(universe)}")
    lines.append(f"- 主题分布: {theme_counts}")
    lines.append("")

    lines.append("## 分段总览（主题等权）")
    show_cols = ["segment", "strategy", "total_return", "max_drawdown", "return_drawdown", "invested_ratio", "invested_return", "annualized_return", "calmar", "win_rate_vs_baseline", "n_funds"]
    lines.extend(markdown_table(overall[show_cols]))
    lines.append("")

    lines.append("## 2025-2026 分主题")
    test_theme = theme[theme["segment"].eq("test_2025_2026")]
    test_theme = test_theme[test_theme["strategy"].isin(["baseline_fixed", "gp_best_rule"])]
    lines.extend(markdown_table(test_theme[["theme", "strategy", "total_return", "max_drawdown", "invested_ratio", "invested_return", "calmar", "win_rate_vs_baseline", "n_funds"]]))
    lines.append("")

    lines.append("## 验收检查")
    for key, value in acc.get("checks", {}).items():
        lines.append(f"- {key}: {'PASS' if value else 'FAIL'}")
    lines.append(f"- cash_cushion_attribution: {acc.get('cash_cushion_attribution', '')}")
    if acc.get("cash_cushion_breakdown"):
        lines.append(f"- cash_cushion_breakdown: {acc['cash_cushion_breakdown']}")
    lines.append("")

    if not candidates.empty:
        lines.append("## Validation Top Candidates")
        top = candidates.head(10).copy()
        candidate_cols = [
            "validation_fitness",
            "expression",
            "direction",
            "threshold",
            "nodes",
            "depth",
            "validation_total_return",
            "validation_invested_ratio",
            "validation_invested_return",
            "validation_calmar",
            "validation_theme_stable_count",
            "validation_switches",
        ]
        lines.extend(markdown_table(top[[c for c in candidate_cols if c in top.columns]]))
        lines.append("")

    out_path.write_text("\n".join(lines), encoding="utf-8")


def markdown_table(df: pd.DataFrame) -> list[str]:
    if df.empty:
        return ["_empty_"]
    display = df.copy()
    pct_cols = [
        "total_return",
        "max_drawdown",
        "return_drawdown",
        "invested_ratio",
        "invested_return",
        "annualized_return",
        "win_rate_vs_baseline",
    ]
    for col in pct_cols:
        if col in display.columns:
            display[col] = display[col].map(lambda x: pct(float(x)) if pd.notna(x) else "")
    if "calmar" in display.columns:
        display["calmar"] = display["calmar"].map(lambda x: f"{float(x):.3f}" if pd.notna(x) else "")
    if "threshold" in display.columns:
        display["threshold"] = display["threshold"].map(lambda x: f"{float(x):.4f}" if pd.notna(x) else "")
    if "validation_fitness" in display.columns:
        display["validation_fitness"] = display["validation_fitness"].map(lambda x: f"{float(x):.5f}" if pd.notna(x) else "")
    display = display.fillna("")
    headers = list(display.columns)
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    for _, row in display.iterrows():
        lines.append("| " + " | ".join(str(row[h]) for h in headers) + " |")
    return lines


def save_outputs(
    metrics: pd.DataFrame,
    overall: pd.DataFrame,
    theme: pd.DataFrame,
    candidates: pd.DataFrame,
    best_rule: Rule | None,
    acc: dict[str, Any],
    universe: list[FundInfo],
    raw_state: pd.DataFrame,
    strategies: dict[str, pd.Series],
) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    metrics.to_csv(OUT_DIR / "a_share_market_state_gp_fund_metrics.csv", index=False, encoding="utf-8-sig")
    overall.to_csv(OUT_DIR / "a_share_market_state_gp_segment_summary.csv", index=False, encoding="utf-8-sig")
    theme.to_csv(OUT_DIR / "a_share_market_state_gp_theme_summary.csv", index=False, encoding="utf-8-sig")
    candidates.to_csv(OUT_DIR / "a_share_market_state_gp_candidates.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame([info.__dict__ for info in universe]).to_csv(OUT_DIR / "a_share_market_state_gp_universe.csv", index=False, encoding="utf-8-sig")
    signals = pd.DataFrame(index=raw_state.index)
    signals["a_share_score"] = raw_state["a_share_score"]
    signals["a_share_regime"] = raw_state["a_share_regime"]
    for name, mult in strategies.items():
        signals[name] = mult
    signals.to_csv(OUT_DIR / "a_share_market_state_gp_daily_multipliers.csv", encoding="utf-8-sig")

    best_payload = None
    if best_rule is not None:
        raw_threshold_hint = ""
        if best_rule.node.kind == "feature" and str(best_rule.node.value) in raw_state.columns:
            feature = str(best_rule.node.value)
            train_values = raw_state.loc[(raw_state.index >= TRAIN_START) & (raw_state.index <= TRAIN_END), feature].astype(float)
            raw_threshold = float(train_values.mean() + best_rule.threshold * train_values.std(ddof=0))
            raw_threshold_hint = f"{feature} raw threshold ~= {raw_threshold:.4f}"
        best_payload = {
            "description": best_rule.description(),
            "expression": best_rule.node.expr(),
            "infix": best_rule.node.infix(),
            "direction": best_rule.direction,
            "threshold": best_rule.threshold,
            "threshold_basis": "train_2021_2023_zscore",
            "raw_threshold_hint": raw_threshold_hint,
            "nodes": best_rule.node.nodes(),
            "depth": best_rule.node.depth(),
            "train_fitness": best_rule.train_fitness,
        }
    payload = {
        "best_rule": best_payload,
        "acceptance": acc,
        "outputs": {
            "fund_metrics": str(OUT_DIR / "a_share_market_state_gp_fund_metrics.csv"),
            "segment_summary": str(OUT_DIR / "a_share_market_state_gp_segment_summary.csv"),
            "theme_summary": str(OUT_DIR / "a_share_market_state_gp_theme_summary.csv"),
            "candidates": str(OUT_DIR / "a_share_market_state_gp_candidates.csv"),
            "daily_multipliers": str(OUT_DIR / "a_share_market_state_gp_daily_multipliers.csv"),
        },
    }
    (OUT_DIR / "a_share_market_state_gp_report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    render_markdown(
        overall,
        theme,
        candidates,
        best_rule,
        universe,
        acc,
        OUT_DIR / "a_share_market_state_gp_report.md",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Research-only GP validation for A-share market_state DCA")
    parser.add_argument("--population", type=int, default=120)
    parser.add_argument("--generations", type=int, default=18)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    raw_state, features = load_state_features()
    if raw_state.empty:
        raise RuntimeError("no a_share_market_state JSON found")
    print(f"Loaded state days: {len(raw_state)} ({raw_state.index.min().date()} ~ {raw_state.index.max().date()})", flush=True)

    fund_names = load_fund_names()
    universe, nav_data = pick_universe(fund_names)
    if not universe:
        raise RuntimeError("no eligible funds after filters")
    print(f"Eligible funds after filters/dedupe: {len(universe)}", flush=True)

    nav_ffill, valid = build_nav_matrix(nav_data, raw_state.index)
    theme_nav, theme_valid, theme_infos = build_theme_navs(nav_ffill, valid, universe)
    if theme_nav.empty:
        raise RuntimeError("no theme NAVs built")

    train_score_threshold = float(raw_state.loc[(raw_state.index >= TRAIN_START) & (raw_state.index <= TRAIN_END), "a_share_score"].quantile(0.3333))
    strategies = strategy_multipliers(raw_state, train_score_threshold)

    base_train = evaluate_rule_metrics(strategies["baseline_fixed"], theme_nav, theme_valid, theme_infos, "train", TRAIN_START, TRAIN_END)
    base_val = evaluate_rule_metrics(strategies["baseline_fixed"], theme_nav, theme_valid, theme_infos, "validation", VAL_START, VAL_END)

    best_rule, candidates = evolve_gp(
        features,
        theme_nav,
        theme_valid,
        theme_infos,
        base_train,
        base_val,
        population_size=args.population,
        generations=args.generations,
        seed=args.seed,
    )
    if best_rule is not None:
        strategies["gp_best_rule"] = best_rule.multiplier(features)
        print(f"Best GP rule: {best_rule.description()}", flush=True)
    else:
        print("No GP rule survived constraints", flush=True)

    metrics = run_all_metrics(nav_ffill, valid, universe, strategies)
    overall, theme = summarize(metrics)
    acc = acceptance(overall, theme, best_rule)
    save_outputs(metrics, overall, theme, candidates, best_rule, acc, universe, raw_state, strategies)

    print(f"Acceptance passed: {acc.get('passed')}", flush=True)
    print(f"Report: {OUT_DIR / 'a_share_market_state_gp_report.md'}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
