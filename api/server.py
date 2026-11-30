"""FastAPI demo — 因子库 + NAV + 回测 + 策略引擎 可视化前端。

启动: uvicorn api.server:app --reload --port 8900
访问: http://localhost:8900
"""
from __future__ import annotations

import csv
import json
import logging
import os
import re
import sqlite3
import time
from datetime import date as dt_date, datetime as dt_datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from fastapi import FastAPI, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

# orjson 加速 JSON 序列化（~10x faster than stdlib json）
try:
    import orjson

    class OrjsonResponse(JSONResponse):
        def render(self, content) -> bytes:
            return orjson.dumps(content, option=orjson.OPT_NON_STR_KEYS | orjson.OPT_SERIALIZE_NUMPY)
except ImportError:
    OrjsonResponse = JSONResponse

log = logging.getLogger("api")

from api.tasks import (
    TASK_REGISTRY,
    TaskBlockedError,
    get_all_tasks,
    get_task,
    start_task,
    poll_messages,
)
from scripts.check_backtest_eligibility import evaluate_formal_gate
from core.daily_fetch import (
    PROFILE_STEPS,
    STEP_REGISTRY,
    load_factor_snapshot,
)
from portfolio import (
    CONTRACT_FUND_CODES,
    evaluate_contract_recommendation_row,
    find_contract_recommendation_file,
)

_ROOT = Path(__file__).resolve().parent.parent
DATA = _ROOT / "data"
FUND_CLASSIFICATION_DB_PATH = DATA / "research" / "fund_classification.sqlite"
RESULTS_DIR = _ROOT / "results"
RESEARCH_RESULTS_DIR = RESULTS_DIR / "research"
RESEARCH_WALKFORWARD_ROOT = Path(
    os.environ.get("QDII_WALKFORWARD_ARTIFACT_ROOT", "D:/tmp")
)
A_SHARE_MARKET_STATE_DIR = DATA / "factor" / "daily" / "a_share_market_state"
A_SHARE_GP_REPORT_JSON = _ROOT / "results" / "research" / "a_share_market_state_gp_report.json"
A_SHARE_GP_REPORT_MD = _ROOT / "results" / "research" / "a_share_market_state_gp_report.md"
PROJECT_MEMORY_MD = _ROOT / "docs" / "project_memory.md"
DAILY_SIGNAL_STALE_DAYS = 5
DAILY_SIGNAL_SEVERE_STALE_DAYS = 10

_A_SHARE_GP_LOOSE_RULE = (
    "style_score >= 1.1998z 半额（宽松口径失败结果；存在少投现金垫失真风险）"
)
_A_SHARE_DISPLAY_SUFFIX = "旁路观察；不改变买入金额；历史与 GP/GA 验证未证明其可作为稳定买入信号"
_TFR_FALSE_FLAGS = {
    "is_trading_signal": False,
    "affects_buy_amount": False,
    "production_allowed": False,
}
_TFR_DATE_STEM = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TFR_OUTCOME_WINDOWS = ("5D", "20D", "60D")
_TFR_A_SHARE_ROUTE_DEFS = [
    {
        "route_id": "a_share_tech_growth",
        "route_name": "A股科技成长",
        "fund_pool": "科技成长",
        "keywords": [
            "科技",
            "半导体",
            "芯片",
            "人工智能",
            "AI",
            "数字经济",
            "软件",
            "电子",
            "通信",
            "计算机",
            "科创",
            "创新",
            "高端制造",
        ],
        "caveats": [
            "仅观察科技成长基金池，不输出买入建议。",
            "政策与研报热度可能混入泛创新标签，需要后续 5D/20D/60D 后验观察。",
        ],
    },
    {
        "route_id": "a_share_financial_dividend_cycle",
        "route_name": "A股金融红利周期",
        "fund_pool": "金融/红利/周期",
        "keywords": [
            "央企",
            "国资",
            "国企",
            "红利",
            "银行",
            "保险",
            "券商",
            "证券",
            "非银金融",
            "周期",
            "有色",
            "煤炭",
            "地产",
            "基建",
        ],
        "caveats": [
            "仅观察金融/红利/周期基金池，不输出买入建议。",
            "央国企和红利周期更偏慢变量，短期状态不能写成风险偏好指令。",
        ],
    },
]
_TFR_QDII_ROUTE_DEFS = [
    {
        "route_id": "qdii_us_tech_cross_market",
        "route_name": "QDII美国科技跨市场",
        "fund_pool": "美国科技/纳指 QDII",
        "source_ids": ["qqq_proxy", "dxy", "us10y", "tips10y", "vix", "credit_spread"],
        "caveats": [
            "QQQ/Nasdaq/SPY 只能作为本地 proxy，不是真实指数验证。",
            "QDII NAV 存在海外日历、汇率和净值披露滞后，不能按当日交易信号使用。",
        ],
    },
    {
        "route_id": "qdii_global_growth_cross_market",
        "route_name": "QDII全球成长跨市场",
        "fund_pool": "全球成长/全球配置 QDII",
        "source_ids": ["dxy", "usdcny", "us10y", "tips10y", "credit_spread", "vix"],
        "caveats": [
            "宏观变量只解释环境压力，不区分当地市场收益和人民币汇率贡献。",
            "不混同股票型成长 QDII 与债券/配置型 QDII 的真实收益目标。",
        ],
    },
    {
        "route_id": "qdii_hk_tech_fx_rate",
        "route_name": "QDII港股科技汇率利率",
        "fund_pool": "港股科技/港股互联网 QDII",
        "source_ids": ["usdcny", "dxy", "us10y", "tips10y"],
        "caveats": [
            "缺本地 HSTECH proxy 时，不能声称验证了真实恒生科技因子。",
            "不能用 A 股 market_state 替代港股科技指数环境。",
        ],
    },
    {
        "route_id": "qdii_commodity_risk",
        "route_name": "QDII商品风险",
        "fund_pool": "商品/油气/黄金 QDII",
        "source_ids": ["crude_oil", "dxy", "vix", "credit_spread"],
        "caveats": [
            "商品/油气/黄金 QDII 小池只能 smoke observation，不能 robust IC。",
            "风险压力变量用于解释环境，不构成商品基金买卖建议。",
        ],
    },
]

app = FastAPI(title="QDII 因子仪表盘", default_response_class=OrjsonResponse)
app.add_middleware(GZipMiddleware, minimum_size=1000)

# ── 静态文件 ──────────────────────────────────────────────────────────────────
_static_dir = Path(__file__).parent / "static"
if _static_dir.is_dir():
    app.mount("/static", StaticFiles(directory=str(_static_dir)), name="static")

# ── 内存缓存 ─────────────────────────────────────────────────────────────────

_cache: dict[str, tuple[float, Any]] = {}
TTL = 300  # 5 分钟
MAX_CACHE_ENTRIES = 50


def _cached(key: str, loader) -> Any:
    entry = _cache.get(key)
    if entry and time.time() - entry[0] < TTL:
        return entry[1]
    # 清理过期条目
    now = time.time()
    expired = [k for k, (ts, _) in _cache.items() if now - ts >= TTL]
    for k in expired:
        del _cache[k]
    # 超过上限时清理最旧条目
    if len(_cache) >= MAX_CACHE_ENTRIES:
        oldest = min(_cache.items(), key=lambda x: x[1][0])[0]
        del _cache[oldest]
    try:
        val = loader()
    except Exception:
        log.exception("cache loader failed for %s", key)
        return {}
    _cache[key] = (now, val)
    return val


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}


def _relative_path(path: Path) -> str:
    try:
        return str(path.relative_to(_ROOT))
    except ValueError:
        return str(path)


def _latest_a_share_market_state_file(state_dir: Path | None = None) -> Path | None:
    if state_dir is None:
        state_dir = A_SHARE_MARKET_STATE_DIR
    if not state_dir.exists():
        return None
    try:
        files = sorted(state_dir.glob("*.json"))
    except OSError:
        return None
    if not files:
        return None
    return max(files, key=lambda p: p.stem)


def _a_share_scope_text(raw_csv_status: str) -> str:
    return f"breadth 是本地 A 股样本 proxy；raw CSV 状态={raw_csv_status}；不是完整市场绿灯。"


def _empty_a_share_market_state() -> dict[str, Any]:
    regime = "未使用"
    raw_csv_status = "missing"
    return {
        "available": False,
        "date": None,
        "a_share_score": None,
        "a_share_regime": regime,
        "top_style": None,
        "trend_score": None,
        "breadth_score": None,
        "liquidity_score": None,
        "style_score": None,
        "risk_score": None,
        "data_freshness": {},
        "stale_symbols": [],
        "raw_csv_status": raw_csv_status,
        "note": "未找到 data/factor/daily/a_share_market_state/*.json；未使用 A 股旁路状态。",
        "display_text": f"A股市场状态：{regime}（{_A_SHARE_DISPLAY_SUFFIX}）",
        "data_scope_text": _a_share_scope_text(raw_csv_status),
        "is_trading_signal": False,
        "affects_buy_amount": False,
    }


def _format_a_share_market_state(payload: dict[str, Any], source_path: Path) -> dict[str, Any]:
    freshness = payload.get("data_freshness")
    data_freshness = freshness if isinstance(freshness, dict) else {}
    raw_csv_status = str(payload.get("raw_csv_status") or data_freshness.get("raw_csv_status") or "unknown")
    regime = str(payload.get("a_share_regime") or "unknown")
    stale_symbols = payload.get("stale_symbols") if isinstance(payload.get("stale_symbols"), list) else []
    return {
        "available": True,
        "date": payload.get("date") or source_path.stem,
        "a_share_score": payload.get("a_share_score"),
        "a_share_regime": regime,
        "top_style": payload.get("top_style"),
        "trend_score": payload.get("trend_score"),
        "breadth_score": payload.get("breadth_score"),
        "liquidity_score": payload.get("liquidity_score"),
        "style_score": payload.get("style_score"),
        "risk_score": payload.get("risk_score"),
        "data_freshness": data_freshness,
        "stale_symbols": stale_symbols,
        "raw_csv_status": raw_csv_status,
        "note": "只读旁路观察，不进入 daily_strategy 买入金额或交易决策。",
        "display_text": f"A股市场状态：{regime}（{_A_SHARE_DISPLAY_SUFFIX}）",
        "data_scope_text": _a_share_scope_text(raw_csv_status),
        "is_trading_signal": False,
        "affects_buy_amount": False,
    }


def _parse_date_value(value: Any) -> dt_date | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return dt_date.fromisoformat(text[:10])
    except ValueError:
        return None


def _float_value(value: Any) -> float | None:
    try:
        text = str(value if value is not None else "").strip().replace(",", "")
        if not text:
            return None
        number = float(text)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(number):
        return None
    return number


def _display_amount(value: float | None) -> float | int | None:
    if value is None:
        return None
    return int(value) if float(value).is_integer() else value


def _normalize_fund_code(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.isdigit() and len(text) <= 6:
        return text.zfill(6)
    match = re.search(r"(?<!\d)(\d{6})(?!\d)", text)
    return match.group(1) if match else None


def _target_name(code: str, names: dict[str, Any], fallback: Any = "") -> str:
    return str(fallback or names.get(code) or "").strip()


def _target_priority(value: Any, default: int = 999) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _append_target(targets: list[dict[str, Any]], by_code: dict[str, dict[str, Any]], item: dict[str, Any]) -> None:
    code = _normalize_fund_code(item.get("code"))
    if not code:
        return
    item = dict(item)
    item["code"] = code
    existing = by_code.get(code)
    if existing is None:
        targets.append(item)
        by_code[code] = item
        return
    if not existing.get("name") and item.get("name"):
        existing["name"] = item["name"]
    for key in ("latest_file", "detail_file", "contract_file"):
        if not existing.get(key) and item.get(key):
            existing[key] = item[key]


def _configured_daily_fund_targets(fund_names: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        from core.config import FUNDS
    except Exception as exc:
        log.warning("failed to load configured daily funds: %s", exc)
        return []

    targets: list[dict[str, Any]] = []
    by_code: dict[str, dict[str, Any]] = {}
    for fund in FUNDS:
        if not isinstance(fund, dict):
            continue
        code = _normalize_fund_code(fund.get("code"))
        if not code:
            continue
        has_daily_signal_config = bool(
            fund.get("signal_args")
            or fund.get("latest_file")
            or fund.get("detail_file")
            or fund.get("contract_file")
            or fund.get("daily_purchase_limit") is not None
        )
        if not has_daily_signal_config:
            continue
        _append_target(
            targets,
            by_code,
            {
                "code": code,
                "name": _target_name(code, fund_names, fund.get("name")),
                "source": "configured",
                "priority": _target_priority(fund.get("priority")),
                "latest_file": fund.get("latest_file"),
                "detail_file": fund.get("detail_file"),
                "contract_file": fund.get("contract_file"),
            },
        )
    return sorted(targets, key=lambda item: (item.get("priority", 999), item["code"]))


def _held_funds_from_db(data_dir: Path, fund_names: dict[str, Any]) -> list[dict[str, Any]]:
    db_path = data_dir / "positions.db"
    if not db_path.exists():
        return []

    targets: list[dict[str, Any]] = []
    by_code: dict[str, dict[str, Any]] = {}
    try:
        conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    except sqlite3.Error as exc:
        log.warning("failed to open positions db read-only: %s", exc)
        return []

    try:
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                """
                SELECT fund_code, snapshot_date, total_shares, market_value
                FROM daily_snapshots
                WHERE fund_code IS NOT NULL
                ORDER BY fund_code, snapshot_date DESC, id DESC
                """
            ).fetchall()
        except sqlite3.Error:
            rows = []
        latest_seen: set[str] = set()
        for row in rows:
            code = _normalize_fund_code(row["fund_code"])
            if not code or code in latest_seen:
                continue
            latest_seen.add(code)
            shares = _float_value(row["total_shares"]) or 0.0
            market_value = _float_value(row["market_value"]) or 0.0
            if shares > 0 or market_value > 0:
                _append_target(
                    targets,
                    by_code,
                    {
                        "code": code,
                        "name": _target_name(code, fund_names),
                        "source": "held",
                        "priority": 0,
                    },
                )

        try:
            rows = conn.execute(
                """
                SELECT fund_code,
                       SUM(CASE
                           WHEN action = '买入' THEN shares
                           WHEN action = '卖出' THEN -shares
                           ELSE 0
                       END) AS total_shares
                FROM trades
                WHERE fund_code IS NOT NULL
                GROUP BY fund_code
                """
            ).fetchall()
        except sqlite3.Error:
            rows = []
        for row in rows:
            code = _normalize_fund_code(row["fund_code"])
            shares = _float_value(row["total_shares"]) or 0.0
            if code and shares > 0:
                _append_target(
                    targets,
                    by_code,
                    {
                        "code": code,
                        "name": _target_name(code, fund_names),
                        "source": "held",
                        "priority": 0,
                    },
                )
    finally:
        conn.close()
    return sorted(targets, key=lambda item: (item.get("priority", 999), item["code"]))


def _csv_rows(path: Path) -> list[dict[str, str]]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames:
                return []
            return [row for row in reader if any(str(v or "").strip() for v in row.values())]
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        log.warning("failed to read csv %s: %s", path.name, exc)
        return []


def _held_funds_from_csv(data_dir: Path, results_dir: Path, fund_names: dict[str, Any]) -> list[dict[str, Any]]:
    targets: list[dict[str, Any]] = []
    by_code: dict[str, dict[str, Any]] = {}
    positions_dir = data_dir / "positions"
    if positions_dir.exists():
        for path in sorted(positions_dir.glob("*_position.csv")):
            row, _error = _last_csv_row(path)
            if row is None:
                continue
            code = _normalize_fund_code(row.get("fund_code") or path.name)
            if not code:
                continue
            shares = _float_value(row.get("total_shares")) or 0.0
            value = _float_value(row.get("current_value") or row.get("market_value")) or 0.0
            if shares > 0 or value > 0:
                _append_target(
                    targets,
                    by_code,
                    {
                        "code": code,
                        "name": _target_name(code, fund_names, row.get("fund_name")),
                        "source": "held",
                        "priority": 0,
                    },
                )

    if results_dir.exists():
        for path in sorted(results_dir.glob("*_position_history.csv")):
            code = _normalize_fund_code(path.name)
            if not code:
                continue
            total_shares = 0.0
            for row in _csv_rows(path):
                shares = _float_value(row.get("shares")) or 0.0
                action = str(row.get("action") or "").strip()
                if "卖" in action:
                    total_shares -= abs(shares)
                elif "买" in action:
                    total_shares += abs(shares)
            if total_shares > 0:
                _append_target(
                    targets,
                    by_code,
                    {
                        "code": code,
                        "name": _target_name(code, fund_names),
                        "source": "held",
                        "priority": 0,
                    },
                )
    return sorted(targets, key=lambda item: (item.get("priority", 999), item["code"]))


def _held_fund_targets(data_dir: Path, results_dir: Path, fund_names: dict[str, Any]) -> list[dict[str, Any]]:
    targets: list[dict[str, Any]] = []
    by_code: dict[str, dict[str, Any]] = {}
    for item in _held_funds_from_db(data_dir, fund_names):
        _append_target(targets, by_code, item)
    for item in _held_funds_from_csv(data_dir, results_dir, fund_names):
        _append_target(targets, by_code, item)
    return sorted(targets, key=lambda item: (item.get("priority", 999), item["code"]))


def _actionable_daily_targets(fund_names: dict[str, Any]) -> list[dict[str, Any]]:
    targets: list[dict[str, Any]] = []
    by_code: dict[str, dict[str, Any]] = {}
    for item in _held_fund_targets(DATA, RESULTS_DIR, fund_names):
        _append_target(targets, by_code, item)
    for item in _configured_daily_fund_targets(fund_names):
        _append_target(targets, by_code, item)
    return sorted(
        [item for item in targets if item["code"] in CONTRACT_FUND_CODES],
        key=lambda item: (item.get("priority", 999), item["code"]),
    )


def _dynamic_pool_codes(payload: Any) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    for key in ("codes", "fund_codes", "funds", "items", "pool"):
        value = payload.get(key)
        if isinstance(value, list):
            return value
    return []


def _watchlist_funds(fund_names: dict[str, Any], actionable_codes: set[str]) -> list[dict[str, Any]]:
    paths = [
        DATA / "factor" / "daily" / "dynamic_pool.json",
        DATA / "policy" / "dynamic_pool.json",
        DATA / "dynamic_pool.json",
    ]
    watchlist: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path in paths:
        payload = _read_json(path)
        if not payload:
            continue
        for item in _dynamic_pool_codes(payload):
            if isinstance(item, dict):
                code = _normalize_fund_code(item.get("code") or item.get("fund_code"))
                name = item.get("name") or item.get("fund_name")
            else:
                code = _normalize_fund_code(item)
                name = ""
            if not code or code in actionable_codes or code in seen:
                continue
            seen.add(code)
            watchlist.append(
                {
                    "code": code,
                    "name": _target_name(code, fund_names, name),
                    "source": "dynamic_pool",
                    "action": "observe",
                    "reason": "关注池候选，不生成真实买入金额",
                }
            )
    return watchlist


def _contract_output_file(target: dict[str, Any], results_dir: Path) -> Path | None:
    """Locate only the shared contract recommendation source."""

    return find_contract_recommendation_file(target, results_dir)


def _last_csv_row(path: Path) -> tuple[dict[str, str] | None, str | None]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames:
                return None, "表头缺失"
            rows = [row for row in reader if any(str(v or "").strip() for v in row.values())]
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        log.warning("failed to read simple daily signal file %s: %s", path.name, exc)
        return None, "读取失败"
    if not rows:
        return None, "内容为空"
    return rows[-1], None


def _simple_fund_signal(
    target: dict[str, Any],
    fund_names: dict[str, Any],
    results_dir: Path,
    today: dt_date,
) -> tuple[dict[str, Any], list[str], bool, bool]:
    warnings: list[str] = []
    has_issue = False
    severe_issue = False
    code = str(target["code"])
    name = _target_name(code, fund_names, target.get("name"))
    target_source = str(target.get("source") or "configured")
    signal_source = "contract_recommendation"
    path = _contract_output_file(target, results_dir)
    if path is None:
        reason = "缺少合同 recommendation row；旧 raw amount 仅作诊断"
        return (
            {
                "code": code,
                "name": name,
                "source": target_source,
                "buy_amount": 0.0,
                "action": "unavailable",
                "latest_nav_date": None,
                "data_lag_days": None,
                "available": False,
                "reason": reason,
                "signal_source": None,
                "source_file": None,
            },
            [f"{code} {reason}"],
            True,
            False,
        )

    row, error = _last_csv_row(path)
    if row is None:
        reason = f"合同 recommendation row {error}；旧 raw amount 仅作诊断"
        return (
            {
                "code": code,
                "name": name,
                "source": target_source,
                "buy_amount": 0.0,
                "action": "unavailable",
                "latest_nav_date": None,
                "data_lag_days": None,
                "available": False,
                "reason": reason,
                "signal_source": signal_source,
                "source_file": _relative_path(path),
            },
            [f"{code} {reason}：{_relative_path(path)}"],
            True,
            False,
        )

    contract = evaluate_contract_recommendation_row(row, expected_code=code)
    amount = float(contract["amount"])
    if not bool(contract["valid"]):
        reason = str(contract["reason"])
        warnings.append(
            f"{code} {reason}；旧 raw amount 仅作诊断：{_relative_path(path)}"
        )
        has_issue = True

    date_text = str(contract.get("date") or "").strip()
    nav_date = _parse_date_value(date_text)
    lag_days = (today - nav_date).days if nav_date else None
    if nav_date is None:
        if bool(contract["valid"]):
            warnings.append(f"{code} 合同日期解析失败：{_relative_path(path)}")
            has_issue = True
    elif lag_days < 0:
        warnings.append(f"{code} 数据日期晚于今天：{date_text}")
        has_issue = True
        severe_issue = True
    elif lag_days > DAILY_SIGNAL_SEVERE_STALE_DAYS:
        warnings.append(f"{code} 数据严重滞后 {lag_days} 天")
        has_issue = True
        severe_issue = True
    elif lag_days > DAILY_SIGNAL_STALE_DAYS:
        warnings.append(f"{code} 数据滞后 {lag_days} 天")
        has_issue = True

    reason_text = str(contract["reason"])
    return (
        {
            "code": code,
            "name": _target_name(
                code,
                fund_names,
                str(contract.get("fund_name") or name),
            ),
            "source": target_source,
            "buy_amount": _display_amount(amount),
            "action": contract["action"],
            "latest_nav_date": date_text or None,
            "data_lag_days": lag_days,
            "available": bool(contract["available"]),
            "reason": reason_text,
            "signal_source": signal_source,
            "source_file": _relative_path(path),
        },
        warnings,
        has_issue,
        severe_issue,
    )


def _simple_a_share_context() -> tuple[dict[str, Any], str]:
    latest = _latest_a_share_market_state_file()
    if latest is None:
        state = _empty_a_share_market_state()
    else:
        payload = _read_json(latest)
        if payload:
            state = _format_a_share_market_state(payload, latest)
        else:
            state = _empty_a_share_market_state()
            state["note"] = f"无法读取最新 A 股旁路状态文件：{_relative_path(latest)}。"
    regime = state.get("a_share_regime") or "未使用"
    score = state.get("a_share_score")
    return (
        {
            "available": state.get("available", False),
            "date": state.get("date"),
            "regime": regime,
            "score": score,
            "a_share_regime": regime,
            "a_share_score": score,
            "is_trading_signal": False,
            "affects_buy_amount": False,
            "note": state.get("note"),
        },
        "A股状态仅旁路观察，不改变买入金额",
    )


def _dedupe_warnings(warnings: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for warning in warnings:
        if warning and warning not in seen:
            result.append(warning)
            seen.add(warning)
    return result


def _simple_gp_research_context() -> dict[str, Any]:
    report, report_path = _load_a_share_gp_report()
    acceptance = report.get("acceptance") if isinstance(report.get("acceptance"), dict) else {}
    reason = str(acceptance.get("reason") or report.get("reason") or "no_gp_rule")
    return {
        "status": "failed",
        "reason": reason,
        "production_allowed": False,
        "shadow_mode_allowed": False,
        "ga_allowed_now": False,
        "is_trading_signal": False,
        "summary_text": "GP/GA 验证未通过，不作为交易信号。",
        "report_path": _relative_path(report_path) if report_path else None,
    }


def _load_a_share_gp_report() -> tuple[dict[str, Any], Path | None]:
    data = _read_json(A_SHARE_GP_REPORT_JSON)
    if data:
        return data, A_SHARE_GP_REPORT_JSON
    if A_SHARE_GP_REPORT_MD.exists():
        return {}, A_SHARE_GP_REPORT_MD
    if PROJECT_MEMORY_MD.exists():
        return {}, PROJECT_MEMORY_MD
    return {}, None


def _tfr_flags() -> dict[str, bool]:
    return dict(_TFR_FALSE_FLAGS)


def _tfr_latest_date_json(source_name: str, directory: Path) -> tuple[dict[str, Any], Path | None, list[str]]:
    warnings: list[str] = []
    if not directory.exists():
        return {}, None, [f"{source_name} 本地目录缺失：{_relative_path(directory)}"]
    try:
        files = [path for path in directory.glob("*.json") if path.is_file()]
    except OSError as exc:
        return {}, None, [f"{source_name} 本地目录读取失败：{exc}"]

    candidates: list[tuple[dt_date, Path]] = []
    for path in files:
        if not _TFR_DATE_STEM.match(path.stem):
            continue
        try:
            candidates.append((dt_date.fromisoformat(path.stem), path))
        except ValueError:
            continue
    for _date_value, path in sorted(candidates, key=lambda item: item[0], reverse=True):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
            warnings.append(f"{source_name} 跳过坏日期 JSON：{_relative_path(path)} ({exc})")
            continue
        if isinstance(payload, dict):
            return payload, path, warnings
        warnings.append(f"{source_name} 跳过非对象日期 JSON：{_relative_path(path)}")
    if not candidates:
        warnings.append(f"{source_name} 未找到 YYYY-MM-DD.json")
    return {}, None, warnings


def _tfr_daily_json_sources() -> tuple[dict[str, dict[str, Any]], list[str]]:
    source_dirs = {
        "policy": DATA / "factor" / "daily",
        "report_heat": DATA / "factor" / "daily" / "report_heat",
        "sector_density": DATA / "factor" / "daily" / "sector_density",
        "report_momentum": DATA / "factor" / "daily" / "report_momentum",
        "market": DATA / "factor" / "daily" / "market",
        "a_share_market_state": DATA / "factor" / "daily" / "a_share_market_state",
    }
    sources: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    for name, directory in source_dirs.items():
        payload, path, source_warnings = _tfr_latest_date_json(name, directory)
        sources[name] = {"payload": payload, "path": path}
        warnings.extend(source_warnings)
    return sources, warnings


def _tfr_payload_date(payload: dict[str, Any], path: Path | None) -> str | None:
    text = str(payload.get("date") or "").strip()
    if text:
        return text[:10]
    if path is not None and _TFR_DATE_STEM.match(path.stem):
        return path.stem
    return None


def _tfr_text_list(value: Any) -> list[str]:
    if isinstance(value, list):
        result: list[str] = []
        for item in value:
            if isinstance(item, dict):
                text = item.get("sector") or item.get("name") or item.get("title")
            else:
                text = item
            if text is not None and str(text).strip():
                result.append(str(text).strip())
        return result
    if isinstance(value, dict):
        return [str(key).strip() for key in value if str(key).strip()]
    text = str(value or "").strip()
    if not text:
        return []
    return [part.strip() for part in re.split(r"[,，;；/\s]+", text) if part.strip()]


def _tfr_keyword_hits(text: Any, keywords: list[str]) -> list[str]:
    haystack = str(text or "").lower()
    return [keyword for keyword in keywords if keyword.lower() in haystack]


def _tfr_format_number(value: Any, digits: int = 3) -> str:
    number = _float_value(value)
    if number is None:
        return "-"
    return f"{number:.{digits}f}".rstrip("0").rstrip(".")


def _tfr_pct(value: Any) -> str:
    number = _float_value(value)
    if number is None:
        return "-"
    return f"{number * 100:.2f}%"


def _tfr_policy_evidence(payload: dict[str, Any], path: Path | None, keywords: list[str]) -> list[str]:
    date_text = _tfr_payload_date(payload, path) or "-"
    evidence: list[str] = []
    active_sectors = _tfr_text_list(payload.get("active_sectors"))
    sector_hits = sorted({hit for sector in active_sectors for hit in _tfr_keyword_hits(sector, keywords)})
    if sector_hits:
        evidence.append(f"policy {date_text}: active_sectors 命中 {', '.join(sector_hits[:4])}")

    items = payload.get("items")
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, dict):
                continue
            title_hits = _tfr_keyword_hits(item.get("title"), keywords)
            item_sectors = _tfr_text_list(item.get("sectors"))
            item_sector_hits = sorted(
                {hit for sector in item_sectors for hit in _tfr_keyword_hits(sector, keywords)}
            )
            hits = sorted(set(title_hits + item_sector_hits))
            if not hits:
                continue
            direction = item.get("direction") or "unknown"
            classification = item.get("classification") or "unknown"
            score = _tfr_format_number(item.get("adjusted_score"), 2)
            evidence.append(
                f"policy {date_text}: 命中 {', '.join(hits[:4])}; "
                f"direction={direction}; classification={classification}; adjusted_score={score}"
            )
            break
    return evidence


def _tfr_report_heat_evidence(payload: dict[str, Any], path: Path | None, keywords: list[str]) -> list[str]:
    top_sectors = payload.get("top_sectors")
    if not isinstance(top_sectors, dict):
        return []
    date_text = _tfr_payload_date(payload, path) or "-"
    matches: list[str] = []
    for sector, count in top_sectors.items():
        if _tfr_keyword_hits(sector, keywords):
            matches.append(f"{sector}={count}")
    if not matches:
        return []
    return [
        f"report_heat {date_text}: top_sectors {', '.join(matches[:3])}; "
        f"bull_ratio={_tfr_format_number(payload.get('bull_ratio'), 2)}"
    ]


def _tfr_sector_density_evidence(payload: dict[str, Any], path: Path | None, keywords: list[str]) -> list[str]:
    sectors = payload.get("sectors")
    if not isinstance(sectors, list):
        return []
    date_text = _tfr_payload_date(payload, path) or "-"
    evidence: list[str] = []
    for row in sectors:
        if not isinstance(row, dict):
            continue
        sector = str(row.get("sector") or "")
        if not _tfr_keyword_hits(sector, keywords):
            continue
        evidence.append(
            f"sector_density {date_text}: {sector} report_count={_tfr_format_number(row.get('report_count'), 0)}, "
            f"heat_7d={_tfr_format_number(row.get('heat_7d'), 3)}, "
            f"momentum={_tfr_format_number(row.get('momentum'), 3)}"
        )
        if len(evidence) >= 2:
            break
    return evidence


def _tfr_report_momentum_evidence(
    payload: dict[str, Any],
    path: Path | None,
    has_route_hit: bool,
) -> list[str]:
    if not has_route_hit:
        return []
    date_text = _tfr_payload_date(payload, path) or "-"
    return [
        f"report_momentum {date_text}: coverage={_tfr_format_number(payload.get('coverage_count'), 0)}, "
        f"upgrades={_tfr_format_number(payload.get('rating_upgrades'), 0)}, "
        f"downgrades={_tfr_format_number(payload.get('rating_downgrades'), 0)}"
    ]


def _tfr_a_share_evidence_for_source(
    source_name: str,
    payload: dict[str, Any],
    path: Path | None,
    keywords: list[str],
    has_route_hit: bool,
) -> list[str]:
    if source_name == "policy":
        return _tfr_policy_evidence(payload, path, keywords)
    if source_name == "report_heat":
        return _tfr_report_heat_evidence(payload, path, keywords)
    if source_name == "sector_density":
        return _tfr_sector_density_evidence(payload, path, keywords)
    if source_name == "report_momentum":
        return _tfr_report_momentum_evidence(payload, path, has_route_hit)
    return []


def _tfr_build_a_share_route(
    route_def: dict[str, Any],
    sources: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    source_names = ["policy", "report_heat", "sector_density", "report_momentum"]
    keywords = list(route_def["keywords"])
    signal_sources: list[str] = []
    dates: list[str] = []
    evidence: list[str] = []
    found_count = 0

    for source_name in source_names:
        source = sources.get(source_name) or {}
        payload = source.get("payload")
        path = source.get("path")
        if not isinstance(payload, dict) or not payload or not isinstance(path, Path):
            continue
        found_count += 1
        date_text = _tfr_payload_date(payload, path)
        if date_text:
            dates.append(date_text)
            signal_sources.append(f"{source_name}:{date_text}")
        source_evidence = _tfr_a_share_evidence_for_source(
            source_name,
            payload,
            path,
            keywords,
            bool(evidence),
        )
        evidence.extend(source_evidence)

    if found_count == 0:
        status = "unavailable"
        status_text = "本地 A 股 policy/report 日期 JSON 不可用，route 暂不可观察。"
    elif evidence:
        status = "active"
        status_text = "本地 research-only 源命中该基金池路由；仅做观察，不改变买入金额。"
    else:
        status = "neutral"
        status_text = "本地源可读，但未发现该路由的明确关键词命中；保持观察。"
        evidence = [f"已读取 {found_count} 个 A 股日期 JSON 源，但未命中 {route_def['route_name']} 关键词。"]

    source_status = "unavailable" if found_count == 0 else ("complete" if found_count == len(source_names) else "partial")
    caveats = list(route_def["caveats"])
    if source_status == "partial":
        caveats.append("部分 A 股源缺失，route 按 partial observation 展示。")
    return {
        "route_id": route_def["route_id"],
        "route_name": route_def["route_name"],
        "fund_pool": route_def["fund_pool"],
        "status": status,
        "source_status": source_status,
        "status_text": status_text,
        "latest_signal_date": max(dates) if dates else None,
        "signal_sources": signal_sources,
        "evidence": evidence[:3],
        "caveats": caveats,
        **_tfr_flags(),
    }


def _tfr_csv_specs() -> dict[str, dict[str, Any]]:
    macro = DATA / "raw" / "market" / "macro"
    etf = DATA / "raw" / "market" / "etf"
    return {
        "dxy": {
            "label": "DXY",
            "paths": [macro / "dxy.csv"],
            "columns": ["value", "dxy", "close"],
        },
        "usdcny": {
            "label": "USD/CNY",
            "paths": [macro / "usdcny.csv"],
            "columns": ["usdcny", "value", "close"],
        },
        "us10y": {
            "label": "US10Y",
            "paths": [macro / "us10y.csv", macro / "us10y_ak.csv"],
            "columns": ["value", "us10y", "close", "yield"],
        },
        "tips10y": {
            "label": "TIPS10Y",
            "paths": [macro / "tips10y.csv"],
            "columns": ["us10y_real_yield", "value", "tips10y", "close"],
        },
        "vix": {
            "label": "VIX",
            "paths": [macro / "vix.csv"],
            "columns": ["value", "vix", "close"],
        },
        "credit_spread": {
            "label": "credit_spread",
            "paths": [macro / "credit_spread.csv"],
            "columns": ["value", "credit_spread", "spread"],
        },
        "crude_oil": {
            "label": "crude_oil",
            "paths": [macro / "crude_oil.csv"],
            "columns": ["value", "crude_oil", "close"],
        },
        "qqq_proxy": {
            "label": "QQQ/Nasdaq proxy",
            "paths": [etf / "qqq.csv", etf / "nasdaq.csv", etf / "spy.csv"],
            "columns": ["qqq_close", "close", "value"],
            "proxy": True,
        },
    }


def _tfr_select_existing_path(paths: list[Path]) -> Path:
    for path in paths:
        if path.exists() and path.is_file():
            return path
    return paths[0]


def _tfr_read_csv_metric(source_id: str, spec: dict[str, Any]) -> dict[str, Any]:
    paths = list(spec["paths"])
    path = _tfr_select_existing_path(paths)
    metric: dict[str, Any] = {
        "source_id": source_id,
        "label": spec["label"],
        "source_file": _relative_path(path),
        "available": False,
        "proxy": bool(spec.get("proxy")),
    }
    if not path.exists():
        metric["reason"] = "missing"
        return metric
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            rows = [row for row in reader if row]
            fieldnames = reader.fieldnames or []
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        metric["reason"] = f"read_failed: {exc}"
        return metric

    value_col = next((col for col in spec["columns"] if col in fieldnames), None)
    if value_col is None:
        value_col = next((col for col in fieldnames if col.lower() != "date"), None)
    if value_col is None:
        metric["reason"] = "no_numeric_column"
        return metric

    series: list[tuple[dt_date, float]] = []
    for row in rows:
        date_value = _parse_date_value(row.get("date"))
        value = _float_value(row.get(value_col))
        if date_value is not None and value is not None:
            series.append((date_value, value))
    series.sort(key=lambda item: item[0])
    if not series:
        metric["reason"] = "no_valid_rows"
        return metric

    latest_date, latest_value = series[-1]
    values = [value for _date_value, value in series]
    metric.update(
        {
            "available": True,
            "date": latest_date.isoformat(),
            "value": latest_value,
            "column": value_col,
            "rows": len(series),
        }
    )
    for window in (20, 60):
        if len(values) > window and values[-window - 1] != 0:
            metric[f"change_{window}d"] = values[-1] / values[-window - 1] - 1
    if len(values) > 20:
        recent = values[-21:]
        returns = [
            recent[i] / recent[i - 1] - 1
            for i in range(1, len(recent))
            if recent[i - 1] != 0
        ]
        if returns:
            metric["vol_20d"] = float(np.std(returns, ddof=0))
    return metric


def _tfr_qdii_metrics() -> dict[str, dict[str, Any]]:
    return {
        source_id: _tfr_read_csv_metric(source_id, spec)
        for source_id, spec in _tfr_csv_specs().items()
    }


def _tfr_metric_evidence(source_id: str, metric: dict[str, Any]) -> str | None:
    if not metric.get("available"):
        return None
    label = str(metric.get("label") or source_id)
    date_text = str(metric.get("date") or "-")
    value = _tfr_format_number(metric.get("value"), 4)
    if source_id == "dxy":
        return f"{label} {date_text}: value={value}, 60D={_tfr_pct(metric.get('change_60d'))}"
    if source_id == "crude_oil":
        return f"{label} {date_text}: value={value}, crude_oil_vol_20d={_tfr_pct(metric.get('vol_20d'))}"
    if source_id == "qqq_proxy":
        return f"{label} {date_text}: value={value}, 20D={_tfr_pct(metric.get('change_20d'))} (proxy)"
    if source_id in {"us10y", "tips10y", "usdcny", "vix", "credit_spread"}:
        return f"{label} {date_text}: value={value}, 20D={_tfr_pct(metric.get('change_20d'))}"
    return f"{label} {date_text}: value={value}"


def _tfr_qdii_status(route_id: str, metrics: dict[str, dict[str, Any]], found_count: int) -> tuple[str, str]:
    if found_count == 0:
        return "unavailable", "本地 QDII 宏观/index proxy 源不可用，route 暂不可观察。"

    vix_value = _float_value(metrics.get("vix", {}).get("value"))
    credit_change = _float_value(metrics.get("credit_spread", {}).get("change_20d"))
    dxy_change = _float_value(metrics.get("dxy", {}).get("change_60d"))
    crude_vol = _float_value(metrics.get("crude_oil", {}).get("vol_20d"))
    qqq_change = _float_value(metrics.get("qqq_proxy", {}).get("change_20d"))
    risk_pressure = (
        (vix_value is not None and vix_value >= 25)
        or (credit_change is not None and credit_change > 0.03)
        or (dxy_change is not None and dxy_change > 0.02)
        or (route_id == "qdii_commodity_risk" and crude_vol is not None and crude_vol > 0.03)
    )
    if risk_pressure:
        return "risk", "本地宏观风险压力偏高；仅解释环境，不构成交易信号。"
    if route_id == "qdii_us_tech_cross_market" and qqq_change is not None and qqq_change > 0:
        return "active", "本地 proxy 与宏观源可读，适合 research-only 跟踪美国科技 QDII 环境。"
    return "neutral", "本地宏观源可读，当前作为 research-only 环境观察。"


def _tfr_has_hk_tech_proxy() -> bool:
    etf_dir = DATA / "raw" / "market" / "etf"
    names = ["hstech.csv", "hang_seng_tech.csv", "hengsheng_tech.csv", "hk_tech.csv"]
    return any((etf_dir / name).exists() for name in names)


def _tfr_build_qdii_route(
    route_def: dict[str, Any],
    metrics: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    source_ids = list(route_def["source_ids"])
    available_metrics = [metrics.get(source_id, {}) for source_id in source_ids if metrics.get(source_id, {}).get("available")]
    dates = [str(metric.get("date")) for metric in available_metrics if metric.get("date")]
    signal_sources = [
        f"{metric.get('source_id')}:{metric.get('date')}"
        for metric in available_metrics
        if metric.get("source_id") and metric.get("date")
    ]
    evidence = [
        item
        for item in (_tfr_metric_evidence(source_id, metrics.get(source_id, {})) for source_id in source_ids)
        if item
    ]
    status, status_text = _tfr_qdii_status(route_def["route_id"], metrics, len(available_metrics))
    source_status = (
        "unavailable"
        if not available_metrics
        else ("complete" if len(available_metrics) == len(source_ids) else "partial")
    )
    missing = [
        str(_tfr_csv_specs().get(source_id, {}).get("label") or source_id)
        for source_id in source_ids
        if not metrics.get(source_id, {}).get("available")
    ]
    caveats = list(route_def["caveats"])
    if route_def["route_id"] == "qdii_hk_tech_fx_rate" and not _tfr_has_hk_tech_proxy():
        caveats.append("当前未发现本地 HSTECH proxy 文件，不能声称验证了真实恒生科技因子。")
    if missing:
        caveats.append(f"缺少本地源：{', '.join(missing)}；按 partial observation 降级。")
    return {
        "route_id": route_def["route_id"],
        "route_name": route_def["route_name"],
        "fund_pool": route_def["fund_pool"],
        "status": status,
        "source_status": source_status,
        "status_text": status_text,
        "latest_signal_date": max(dates) if dates else None,
        "signal_sources": signal_sources,
        "evidence": evidence[:3] if evidence else ["未读到可用本地宏观/index proxy 源。"],
        "caveats": caveats,
        **_tfr_flags(),
    }


def _build_tfr_daily_observation() -> dict[str, Any]:
    daily_sources, warnings = _tfr_daily_json_sources()
    qdii_metrics = _tfr_qdii_metrics()
    routes = [
        *(_tfr_build_a_share_route(route_def, daily_sources) for route_def in _TFR_A_SHARE_ROUTE_DEFS),
        *(_tfr_build_qdii_route(route_def, qdii_metrics) for route_def in _TFR_QDII_ROUTE_DEFS),
    ]
    route_dates = [str(route.get("latest_signal_date")) for route in routes if route.get("latest_signal_date")]
    available = any(route.get("status") != "unavailable" for route in routes)
    observe_count = sum(1 for route in routes if route.get("status") in {"active", "risk"})
    summary_text = (
        f"今日有 {observe_count} 条 research-only 路由值得观察；不改变买入金额。"
        if available
        else "本地 TFR 观察源不足；所有 route 暂不可用，不改变买入金额。"
    )
    guardrail_warning = "TFR Daily Observation 仅研究观察，不构成交易建议，不改变买入金额。"
    return {
        "available": available,
        "as_of": max(route_dates) if route_dates else dt_date.today().isoformat(),
        **_tfr_flags(),
        "summary_text": summary_text,
        "routes": routes,
        "warnings": _dedupe_warnings([guardrail_warning, *warnings]),
    }


def _tfr_observation_history_dir() -> Path:
    return RESULTS_DIR / "research" / "tfr_observation_history"


def _tfr_pending_outcomes() -> dict[str, dict[str, str]]:
    return {window: {"status": "pending"} for window in _TFR_OUTCOME_WINDOWS}


def _tfr_snapshot_route(route: dict[str, Any]) -> dict[str, Any]:
    return {
        "route_id": route.get("route_id"),
        "status": route.get("status") or "unavailable",
        "status_text": route.get("status_text") or "",
        "latest_signal_date": route.get("latest_signal_date"),
        "evidence": list(route.get("evidence") or []),
        "caveats": list(route.get("caveats") or []),
        "pending_outcomes": _tfr_pending_outcomes(),
        **_tfr_flags(),
    }


def _build_tfr_observation_snapshot(observation: dict[str, Any]) -> dict[str, Any]:
    routes = observation.get("routes") if isinstance(observation.get("routes"), list) else []
    return {
        "available": bool(observation.get("available")),
        "as_of": str(observation.get("as_of") or dt_date.today().isoformat())[:10],
        "generated_at": dt_datetime.now(timezone.utc).isoformat(),
        **_tfr_flags(),
        "routes": [_tfr_snapshot_route(route) for route in routes if isinstance(route, dict)],
        "pending_outcomes": _tfr_pending_outcomes(),
    }


def _write_tfr_observation_snapshot(observation: dict[str, Any]) -> dict[str, Any]:
    snapshot = _build_tfr_observation_snapshot(observation)
    history_dir = _tfr_observation_history_dir()
    history_dir.mkdir(parents=True, exist_ok=True)
    as_of = str(snapshot.get("as_of") or dt_date.today().isoformat())[:10]
    if not _TFR_DATE_STEM.match(as_of):
        as_of = dt_date.today().isoformat()
    path = history_dir / f"{as_of}.json"
    path.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return {"recorded": True, "snapshot_path": _relative_path(path)}


def _read_tfr_observation_history(limit: int = 30) -> dict[str, Any]:
    history_dir = _tfr_observation_history_dir()
    if not history_dir.exists():
        return {
            "available": False,
            **_tfr_flags(),
            "history": [],
            "history_count": 0,
            "total_count": 0,
            "history_dir": _relative_path(history_dir),
        }
    try:
        files = [
            path
            for path in history_dir.glob("*.json")
            if path.is_file() and _TFR_DATE_STEM.match(path.stem)
        ]
    except OSError:
        files = []
    history: list[dict[str, Any]] = []
    for path in sorted(files, key=lambda item: item.stem, reverse=True)[:limit]:
        payload = _read_json(path)
        if not isinstance(payload, dict):
            continue
        routes = payload.get("routes") if isinstance(payload.get("routes"), list) else []
        history.append(
            {
                "available": bool(payload.get("available")),
                "as_of": str(payload.get("as_of") or path.stem)[:10],
                "generated_at": payload.get("generated_at"),
                **_tfr_flags(),
                "routes": [
                    _tfr_snapshot_route(route)
                    for route in routes
                    if isinstance(route, dict)
                ],
                "pending_outcomes": _tfr_pending_outcomes(),
            }
        )
    return {
        "available": bool(history),
        **_tfr_flags(),
        "history": history,
        "history_count": len(history),
        "total_count": len(files),
        "history_dir": _relative_path(history_dir),
    }


def _error(msg: str, status: int = 404) -> JSONResponse:
    return JSONResponse({"error": msg}, status_code=status)


def _research_gate_snapshot(value: Any = None) -> dict[str, object]:
    """Return a Gate snapshot that can never unlock research API output."""
    snapshot = dict(value) if isinstance(value, dict) else {}
    snapshot["gate_status"] = "BACKTEST_CREDIBILITY_BLOCKED"
    snapshot["gate_unlock"] = False
    snapshot["production_allowed"] = False
    return snapshot


def _research_result_payload(payload: Any) -> Any:
    """Keep stored factor results research-only without inventing NAV fields."""
    if not isinstance(payload, dict):
        return payload
    return {
        **payload,
        "gate_snapshot": _research_gate_snapshot(payload.get("gate_snapshot")),
        "research_only": True,
        "production_allowed": False,
    }


def _research_api_guard(payload: dict[str, Any] | None = None) -> dict[str, object]:
    """Build a fail-closed envelope for read-only research artifacts."""
    source = payload if isinstance(payload, dict) else {}
    return {
        "status": source.get("status") or "BACKTEST_CREDIBILITY_BLOCKED",
        "research_only": True,
        "gate_unlock": False,
        "optimization_allowed": False,
        "shadow_allowed": False,
        "production_allowed": False,
        "source_approval_status": "not_approved",
        "gate_snapshot": _research_gate_snapshot(source.get("gate_snapshot")),
    }


def _walkforward_artifact_dirs() -> list[Path]:
    """Find complete bounded QDII walk-forward artifacts without writing files."""
    root = RESEARCH_WALKFORWARD_ROOT
    try:
        if not root.is_dir():
            return []
        if (root / "manifest.json").is_file() and (root / "result.json").is_file():
            candidates = [root]
        else:
            candidates = [
                path
                for path in root.glob("qdii_factor_t_walkforward_*")
                if path.is_dir()
            ]
        complete = [
            path
            for path in candidates
            if (path / "manifest.json").is_file() and (path / "result.json").is_file()
        ]
        return sorted(
            complete,
            key=lambda path: (path.stat().st_mtime, path.name),
            reverse=True,
        )
    except OSError:
        return []


def _walkforward_artifact_for_run(run_id: str) -> Path | None:
    if not _safe_segment(run_id):
        return None
    return next(
        (path for path in _walkforward_artifact_dirs() if path.name == run_id),
        None,
    )


def _walkforward_run_item(path: Path) -> dict[str, Any]:
    manifest = _read_json(path / "manifest.json")
    result_path = path / "result.json"
    try:
        result_bytes = result_path.stat().st_size
        modified_at = dt_datetime.fromtimestamp(
            result_path.stat().st_mtime, tz=timezone.utc
        ).isoformat()
    except OSError:
        result_bytes = None
        modified_at = None
    return {
        "run_id": path.name,
        "artifact_type": manifest.get(
            "artifact_type", "RESEARCH_QDII_FACTOR_T_WALK_FORWARD"
        ),
        "status": manifest.get("status", "BACKTEST_CREDIBILITY_BLOCKED"),
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "date_range": manifest.get("date_range", {}),
        "config": manifest.get("config", {}),
        "fund_codes": manifest.get("fund_codes", []),
        "manifest_sha256": manifest.get("manifest_sha256"),
        "result_bytes": result_bytes,
        "modified_at": modified_at,
    }


def _walkforward_result_payload(
    path: Path,
    *,
    include_comparisons: bool = False,
    include_daily: bool = False,
) -> dict[str, Any] | None:
    include_comparisons = include_comparisons or include_daily
    manifest = _read_json(path / "manifest.json")
    result = _read_json(path / "result.json")
    if not isinstance(manifest, dict) or not isinstance(result, dict) or not result:
        return None

    metadata = {**manifest, **result}
    summary = {
        "oos": result.get("summaries", []),
        "holdout": result.get("holdout_summaries", []),
        "acceptance": result.get("acceptance", {}),
        "research_status": result.get("research_status"),
        "common_observation_count": result.get("common_observation_count"),
    }
    comparisons = result.get("comparisons")
    comparison_count = len(comparisons) if isinstance(comparisons, list) else 0
    payload: dict[str, Any] = {
        **_research_api_guard(metadata),
        "availability": "available",
        "artifact_type": result.get(
            "artifact_type", "RESEARCH_QDII_FACTOR_T_WALK_FORWARD"
        ),
        "run": _walkforward_run_item(path),
        "config": result.get("config") or manifest.get("config") or {},
        "summary": summary,
        "folds": result.get("folds") or [],
        "holdout": result.get("final_holdout") or result.get("holdout") or {},
        "funds": result.get("funds") or manifest.get("fund_codes") or [],
        "models": result.get("models") or [],
        "selection": result.get("selection") or {},
        "threshold_grid_summary": result.get("threshold_grid_summary") or {},
        "common_date_range": result.get("common_date_range") or manifest.get("date_range") or {},
        "comparison_count": comparison_count,
        "comparisons": [],
        "months": result.get("months") or [],
        "equity": result.get("equity") or result.get("equity_curve") or [],
        "trades": result.get("trades") or [],
        "input_provenance": result.get("input_provenance") or manifest.get("input_provenance") or {},
        "contract": result.get("contract") or {},
        "canonical_result_hash": result.get("canonical_result_hash"),
        "manifest_sha256": result.get("manifest_sha256") or manifest.get("manifest_sha256"),
    }
    if include_comparisons and isinstance(comparisons, list):
        payload["comparisons"] = [
            {
                key: value
                for key, value in comparison.items()
                if include_daily or key != "daily"
            }
            for comparison in comparisons
            if isinstance(comparison, dict)
        ]
    return payload


def _backtest_result_paths() -> dict[str, Path]:
    """Known read-only backtest artifacts; arbitrary filesystem paths stay private."""
    return {
        "unified": RESULTS_DIR / "unified_backtest.csv",
        "selection": RESULTS_DIR / "selection_backtest.csv",
        "policy_pool": RESULTS_DIR / "policy_pool_backtest.csv",
        "factor": RESULTS_DIR / "factor_backtest.csv",
        "factor_2025": RESULTS_DIR / "factor_backtest_2025.csv",
        "macro_regime": RESULTS_DIR / "macro_regime_backtest.json",
        "rolling_factor": RESULTS_DIR / "rolling_factor_results.json",
    }


def _backtest_result_item(result_id: str, path: Path) -> dict[str, Any]:
    try:
        stat = path.stat()
        return {
            "id": result_id,
            "format": path.suffix.lstrip(".") or "unknown",
            "path": _relative_path(path),
            "bytes": stat.st_size,
            "modified_at": dt_datetime.fromtimestamp(
                stat.st_mtime, tz=timezone.utc
            ).isoformat(),
        }
    except OSError:
        return {"id": result_id, "format": path.suffix.lstrip(".") or "unknown"}


def _read_backtest_result_rows(
    path: Path,
    *,
    limit: int,
    offset: int,
) -> tuple[list[dict[str, Any]], int, dict[str, Any] | None]:
    if path.suffix.lower() == ".csv":
        rows: list[dict[str, Any]] = []
        total = 0
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if total >= offset and len(rows) < limit:
                    rows.append(dict(row))
                total += 1
        return rows, total, None

    payload = _read_json(path)
    if not isinstance(payload, dict) or not payload:
        raise ValueError("backtest result is malformed")
    return [], 0, payload


def _formal_gate_blocked_response(scope: str, decision: dict[str, object]) -> JSONResponse:
    """Stable response shared by synchronous HTTP Gate boundaries."""
    return JSONResponse(
        {
            "status": "blocked",
            "reason": str(decision.get("reason") or "formal_gate_blocked"),
            "scope": scope,
            "task_id": None,
            "task_name": scope,
            "eligibility_status": str(decision.get("status") or "blocked"),
            "gate_status": str(decision.get("gate_status") or "BACKTEST_CREDIBILITY_BLOCKED"),
            "adjusted_nav_source_approved": bool(decision.get("adjusted_nav_source_approved", False)),
            "gate_unlock": bool(decision.get("gate_unlock", False)),
            "blockers": list(decision.get("blockers") or []),
        },
        status_code=409,
    )


def _legacy_route_fields(
    *,
    route: str,
    successor: str,
    disposition: str,
    reason: str,
) -> dict[str, object]:
    """Mark dual/orphan IC routes without changing business payloads."""
    return {
        "legacy_route": True,
        "legacy_route_path": route,
        "legacy_successor": successor,
        "legacy_disposition": disposition,
        "legacy_reason": reason,
        "research_only": True,
        "production_allowed": False,
    }


def _with_legacy_route_fields(payload: dict, **kwargs: object) -> dict:
    """Merge legacy route metadata into a successful JSON dict payload."""
    return {**payload, **_legacy_route_fields(**kwargs)}  # type: ignore[arg-type]


def _log_legacy_route_call(
    *,
    route: str,
    method: str,
    disposition: str = "retire_candidate",
) -> None:
    """Structured invoke log for retirement readiness only.

    Emits one stable event per real handler entry. Aggregation of call volume
    is the responsibility of the log sink / platform, not process memory.
    Never logs request bodies, tokens, cookies, query values, or user ids.
    """
    log.info(
        "legacy_route_call event=invoke route=%s method=%s disposition=%s "
        "research_only=true",
        route,
        method,
        disposition,
    )


def _legacy_route_gone_payload(
    *,
    route: str,
    successor: str,
    reason: str,
) -> dict[str, object]:
    """Stable JSON body for owner-authorized 410 retirement of legacy IC routes."""
    return {
        "error": "Gone: legacy route retired",
        "legacy_route": route,
        "legacy_successor": successor,
        "legacy_disposition": "retired_gone",
        "legacy_reason": reason,
        "research_only": True,
        "production_allowed": False,
    }


def _legacy_route_gone_response(
    *,
    route: str,
    method: str,
    successor: str,
    reason: str,
) -> JSONResponse:
    """Return HTTP 410 without executing retired IC/GA calculation code."""
    _log_legacy_route_call(
        route=route,
        method=method,
        disposition="retired_gone",
    )
    return JSONResponse(
        _legacy_route_gone_payload(
            route=route,
            successor=successor,
            reason=reason,
        ),
        status_code=410,
    )


def _formal_gate_response(scope: str) -> JSONResponse | None:
    decision = evaluate_formal_gate(scope)
    if decision.get("allowed", False):
        return None
    return _formal_gate_blocked_response(scope, decision)


GATE_CAPABILITY_SCOPES = (
    "factor_mine",
    "gp_evolve",
    "walkforward",
    "backtest_run",
    "backtest_unified",
    "backtest_dual",
    "backtest_compare",
    "gp_register",
    "ga_save",
    "factor_combine",
    "policy_backfill",
    "daily_signal",
    "daily_pipeline",
    "daily_fetch",
    "ic_full",
    "ic_rolling",
    "alphalens",
    "ic_test",
    "factor_eval",
    "register",
    "industry_daily",
)


def _capability_from_decision(decision: dict[str, object]) -> dict[str, object]:
    """Normalize evaluate_formal_gate output for UI pre-hints only."""
    permissions = decision.get("permissions") if isinstance(decision.get("permissions"), dict) else {}
    production_allowed = permissions.get("production_allowed") is True
    return {
        "allowed": decision.get("allowed") is True,
        "status": str(decision.get("status") or "blocked"),
        "reason": str(decision.get("reason") or ""),
        "blockers": list(decision.get("blockers") or []),
        "gate_status": str(decision.get("gate_status") or "BACKTEST_CREDIBILITY_BLOCKED"),
        "research_only": not production_allowed,
        "production_allowed": production_allowed,
        "adjusted_nav_source_approved": bool(decision.get("adjusted_nav_source_approved", False)),
        "gate_unlock": bool(decision.get("gate_unlock", False)),
    }


def _fail_closed_capability() -> dict[str, object]:
    return {
        "allowed": False,
        "status": "blocked",
        "reason": "formal_gate_blocked",
        "blockers": ["formal_gate_check_failed", "formal_gate_blocked"],
        "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
        "research_only": True,
        "production_allowed": False,
        "adjusted_nav_source_approved": False,
        "gate_unlock": False,
    }


@app.get("/api/gate/capabilities")
def api_gate_capabilities():
    """Read-only formal Gate capability summary for UI pre-hints.

    Does not create tasks, threads, subprocesses, or files. Existing POST/WS
    Gate boundaries remain the final enforcement layer.
    """
    try:
        capabilities: dict[str, object] = {}
        for scope in GATE_CAPABILITY_SCOPES:
            decision = evaluate_formal_gate(scope)
            capabilities[scope] = _capability_from_decision(decision)
        # Prefer a restricted-scope snapshot for global fields when present.
        sample = capabilities.get("factor_mine") or next(iter(capabilities.values()))
        if not isinstance(sample, dict):
            sample = _fail_closed_capability()
        return {
            "ok": True,
            "gate_status": sample.get("gate_status") or "BACKTEST_CREDIBILITY_BLOCKED",
            "research_only": sample.get("research_only") is not False,
            "adjusted_nav_source_approved": sample.get("adjusted_nav_source_approved") is True,
            "production_allowed": sample.get("production_allowed") is True,
            "gate_unlock": sample.get("gate_unlock") is True,
            "blockers": list(sample.get("blockers") or []),
            "capabilities": capabilities,
        }
    except Exception:
        closed = _fail_closed_capability()
        return {
            "ok": True,
            "gate_status": closed["gate_status"],
            "research_only": True,
            "adjusted_nav_source_approved": False,
            "production_allowed": False,
            "gate_unlock": False,
            "blockers": list(closed["blockers"]),
            "capabilities": {scope: dict(closed) for scope in GATE_CAPABILITY_SCOPES},
        }


# ponytail: simple regex guard, no full sanitiser library
_SAFE_SEGMENT = re.compile(r'^[A-Za-z0-9_\-]+$')
_SAFE_UNICODE = re.compile(r'^[^/\\\.]+$')  # 只排除路径遍历字符


def _safe_segment(val: str) -> bool:
    """Reject path traversal attempts in URL segments."""
    return bool(_SAFE_SEGMENT.match(val))


def _latest_daily_fetch_runs(limit: int = 20) -> list[dict[str, Any]]:
    run_dir = DATA / "fetch_runs"
    if not run_dir.exists():
        return []
    runs: list[dict[str, Any]] = []
    for path in sorted(run_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
        data = _read_json(path)
        if not data:
            continue
        runs.append({
            "id": path.stem,
            "file": path.name,
            "profile": data.get("profile", ""),
            "target_date": data.get("target_date", ""),
            "elapsed_sec": data.get("elapsed_sec", 0),
            "ok_count": data.get("ok_count", 0),
            "fail_count": data.get("fail_count", 0),
            "changes": data.get("changes", []),
            "mtime": path.stat().st_mtime,
        })
    return runs


def _daily_fetch_start_args(body: dict[str, Any]) -> list[str]:
    profile = str(body.get("profile") or "daily")
    if profile not in PROFILE_STEPS:
        raise ValueError(f"unknown profile: {profile}")

    args = [profile]
    days = int(body.get("days", 1))
    min_reports = int(body.get("min_reports", 3))
    if days < 1 or days > 3650:
        raise ValueError("days must be between 1 and 3650")
    if min_reports < 1 or min_reports > 100:
        raise ValueError("min_reports must be between 1 and 100")
    args.extend(["--days", str(days), "--min-reports", str(min_reports)])

    stock_codes = body.get("stock_codes") or []
    if not isinstance(stock_codes, list):
        raise ValueError("stock_codes must be a list")
    for code in stock_codes:
        code_str = str(code)
        if not re.match(r"^\d{6}$", code_str):
            raise ValueError(f"invalid stock code: {code_str}")
        args.extend(["--stock-code", code_str])

    if body.get("skip_llm"):
        args.append("--skip-llm")
    if body.get("skip_market"):
        args.append("--skip-market")
    if body.get("fail_fast"):
        args.append("--fail-fast")

    for field, flag in (("only_steps", "--only"), ("skip_steps", "--skip")):
        values = body.get(field) or []
        if not isinstance(values, list):
            raise ValueError(f"{field} must be a list")
        if values:
            unknown = [str(v) for v in values if str(v) not in STEP_REGISTRY]
            if unknown:
                raise ValueError(f"unknown step(s): {', '.join(unknown)}")
            args.append(flag)
            args.extend(str(v) for v in values)

    return args


def _daily_signal_start_args(body: dict[str, Any]) -> list[str]:
    fund = str(body.get("signal_fund") or "").strip()
    if not fund:
        return []
    if not re.match(r"^\d{6}$", fund):
        raise ValueError(f"invalid signal fund code: {fund}")
    return ["--signal-fund", fund]


# ── API ──────────────────────────────────────────────────────────────────────

@app.get("/api/factors")
def api_factors(
    stage: str | None = Query(default=None),
    source: str | None = Query(default=None),
    entity_level: str | None = Query(default=None),
    sort: str = Query(default="ic"),
    order: str = Query(default="desc"),
    min_abs_ic: float = Query(default=0.0, ge=0.0),
    min_wf_oos_ic: float = Query(default=0.0, ge=0.0),
    has_wf_oos: bool = Query(default=False),
    q: str | None = Query(default=None),
    limit: int = Query(default=0, ge=0, le=5000),
    offset: int = Query(default=0, ge=0),
):
    """因子注册表。

    - 无参数：返回 registered_factors.json 完整快照（兼容现有前端）。
    - stage=research_candidate|selection_eligible：研究候选/严格选择资格视图。
    - source/entity_level/q/min_abs_ic/min_wf_oos_ic/has_wf_oos/sort/order/
      limit/offset：过滤排序查询；实体级过滤合并 catalog 定义
      （market/sector/industry 等非基金级因子也能查到）。
    """
    stage = _plain_query(stage)
    source = _plain_query(source)
    entity_level = _plain_query(entity_level)
    q = _plain_query(q)
    # 直接调用（测试）时 Query 默认值未注入，先解包成原生类型
    min_abs_ic = float(min_abs_ic) if isinstance(min_abs_ic, (int, float)) else 0.0
    min_wf_oos_ic = float(min_wf_oos_ic) if isinstance(min_wf_oos_ic, (int, float)) else 0.0
    has_wf_oos = bool(has_wf_oos) if isinstance(has_wf_oos, bool) else False
    limit = int(limit) if isinstance(limit, int) else 0
    offset = int(offset) if isinstance(offset, int) else 0
    if not isinstance(sort, str):
        sort = "ic"
    if not isinstance(order, str):
        order = "desc"
    if stage is not None:
        from core.factor_registry import factor_to_dict, selection_eligible_factors

        registry = _api_factor_registry()
        if stage == "research_candidate":
            selected = {
                name: factor
                for name, factor in registry.items()
                if factor.proposal_id and factor.candidate_stage == "research_candidate"
            }
        elif stage == "selection_eligible":
            selected = selection_eligible_factors(registry)
        else:
            return _contract_error(
                "stage must be research_candidate or selection_eligible",
                400,
            )
        return {
            "schema_version": 1,
            "stage": stage,
            "count": len(selected),
            "factors": {name: factor_to_dict(factor) for name, factor in selected.items()},
        }

    has_filter = any([
        source is not None,
        entity_level is not None,
        q is not None,
        min_abs_ic > 0,
        min_wf_oos_ic > 0,
        has_wf_oos,
        sort != "ic",
        order != "desc",
        limit > 0,
        offset > 0,
    ])
    if not has_filter:
        def load_registered_factors():
            payload = _read_json(DATA / "factor" / "registered_factors.json")
            return {"schema_version": 1, **payload} if isinstance(payload, dict) else {
                "schema_version": 1, "factors": payload,
            }

        return _cached("factors", load_registered_factors)

    # 过滤视图：注册表（含 IC/OOS）叠加上内存注册表/catalog 元数据
    # （覆盖 market/sector/industry 等非基金级因子定义）。
    from core.factor_registry import factor_to_dict

    universe: dict[str, dict] = {}
    for name, fdef in _api_factor_registry().items():
        universe[name] = factor_to_dict(fdef)
    reg_payload = _read_json(DATA / "factor" / "registered_factors.json")
    if isinstance(reg_payload, dict):
        for name, info in reg_payload.get("factors", {}).items():
            if name in universe:
                universe[name].update(info)
            else:
                universe[name] = info

    items: list[tuple[str, dict]] = []
    for name, info in universe.items():
        if source and info.get("source") != source:
            continue
        if entity_level and info.get("entity_level") != entity_level:
            continue
        if min_abs_ic > 0 and abs(float(info.get("mean_ic", 0) or 0)) < min_abs_ic:
            continue
        if min_wf_oos_ic > 0 and abs(float(info.get("wf_oos_ic", 0) or 0)) < min_wf_oos_ic:
            continue
        if has_wf_oos and int(info.get("oos_months", 0) or 0) <= 0:
            continue
        if q and q.lower() not in name.lower() and q.lower() not in str(info.get("computation", "")).lower():
            continue
        items.append((name, info))

    if sort not in {"ic", "icir", "oos_ic", "name"}:
        return _contract_error("sort must be ic/icir/oos_ic/name", 400)
    descending = order == "desc"
    if sort == "name":
        items.sort(key=lambda x: x[0])
    elif sort == "ic":
        items.sort(key=lambda x: abs(float(x[1].get("mean_ic", 0) or 0)), reverse=descending)
    elif sort == "icir":
        items.sort(key=lambda x: abs(float(x[1].get("icir", 0) or 0)), reverse=descending)
    else:
        items.sort(key=lambda x: abs(float(x[1].get("wf_oos_ic", 0) or 0)), reverse=descending)

    total = len(items)
    if offset:
        items = items[offset:]
    if limit:
        items = items[:limit]
    return {
        "schema_version": 1,
        "count": len(items),
        "total": total,
        "filters": {
            "source": source,
            "entity_level": entity_level,
            "sort": sort,
            "order": order,
            "min_abs_ic": min_abs_ic,
            "min_wf_oos_ic": min_wf_oos_ic,
            "has_wf_oos": has_wf_oos,
            "q": q,
            "limit": limit,
            "offset": offset,
        },
        "factors": dict(items),
    }


def _latest_ic_entry(name: str) -> tuple[dict | None, str]:
    """最新全源 IC 条目；因子不在其中时回退 tsfresh as-of IC。"""
    ic_dir = DATA / "factor" / "ic"
    files = sorted(ic_dir.glob("ic_all_sources_*.json")) if ic_dir.exists() else []
    if files:
        data = _read_json(files[-1])
        results = data.get("results", data) if isinstance(data, dict) else {}
        if name in results:
            return results[name], str(files[-1])
    tsfresh_dir = DATA / "factor" / "tsfresh"
    tsf_files = sorted(tsfresh_dir.glob("tsfresh_ic_asof_*.json")) if tsfresh_dir.exists() else []
    if tsf_files:
        data = _read_json(tsf_files[-1])
        results = data.get("results", data) if isinstance(data, dict) else {}
        if name in results:
            return results[name], str(tsf_files[-1])
    return None, ""


def _latest_oos_entry(name: str) -> tuple[dict | None, str]:
    """最新逐因子 walk-forward OOS IC 条目。"""
    oos_dir = DATA / "factor" / "oos"
    files = sorted(oos_dir.glob("factor_oos_ic_*.json")) if oos_dir.exists() else []
    if files:
        data = _read_json(files[-1])
        results = data.get("results", {}) if isinstance(data, dict) else {}
        if name in results:
            return results[name], str(files[-1])
    return None, ""


@app.get("/api/factors/{name}")
def api_factor_detail(name: str):
    """单因子：注册信息 + 最新 IC/OOS 汇总 + 审计来源（供前端详情页）。"""
    if not name or "/" in name or "\\" in name:
        return _contract_error("invalid factor name", 400)

    reg_payload = _read_json(DATA / "factor" / "registered_factors.json")
    reg_factors = reg_payload.get("factors", {}) if isinstance(reg_payload, dict) else {}
    entry = reg_factors.get(name)

    metadata: dict = {}
    if entry is None:
        from core.factor_registry import factor_to_dict

        fdef = _api_factor_registry().get(name)
        if fdef is None:
            return _contract_error(f"factor not found: {name}", 404)
        metadata = factor_to_dict(fdef)

    ic_info, ic_source = _latest_ic_entry(name)
    oos_info, oos_source = _latest_oos_entry(name)
    return {
        "schema_version": 1,
        "name": name,
        "registered": entry,
        "metadata": metadata or (entry or {}),
        "ic": ic_info,
        "ic_source": ic_source,
        "oos": oos_info,
        "oos_source": oos_source,
        "audit": {
            "registered_at": reg_payload.get("date") if isinstance(reg_payload, dict) else None,
            "ic_source": reg_payload.get("ic_source") if isinstance(reg_payload, dict) else None,
            "oos_source": reg_payload.get("oos_source") if isinstance(reg_payload, dict) else None,
        },
    }


def _policy_claim_store():
    from core.policy_store import PolicyClaimStore

    return PolicyClaimStore(
        DATA / "policy" / "claims" / "policy_claims.v1.jsonl",
        document_path=DATA / "policy" / "documents" / "policy_documents.v1.jsonl",
        require_document=True,
    )


def _policy_document_store():
    from core.policy_store import PolicyDocumentStore

    return PolicyDocumentStore(DATA / "policy" / "documents" / "policy_documents.v1.jsonl")


def _factor_proposal_store():
    from core.policy_store import FactorProposalStore

    return FactorProposalStore(DATA / "factor" / "proposals" / "factor_proposals.v1.jsonl")


def _api_factor_registry():
    """Use the API data root for proposal views while preserving the singleton."""
    from core.factor_registry import build_registry, get_registry

    proposal_path = DATA / "factor" / "proposals" / "factor_proposals.v1.jsonl"
    if proposal_path.exists():
        return build_registry(proposal_path=proposal_path)
    return get_registry()


def _contract_error(message: str, status: int) -> JSONResponse:
    return JSONResponse({"schema_version": 1, "error": message}, status_code=status)


def _plain_query(value: Any) -> Any:
    """Keep route helpers usable in direct tests as well as FastAPI calls."""
    return value if isinstance(value, (str, int)) else None


@app.get("/api/policy/documents")
def api_policy_documents(
    doc_id: str | None = Query(default=None),
    document_status: str | None = Query(default=None),
    issuer: str | None = Query(default=None),
    source: str | None = Query(default=None),
):
    """Persisted policy-document metadata and immutable source hashes."""
    doc_id = _plain_query(doc_id)
    document_status = _plain_query(document_status)
    issuer = _plain_query(issuer)
    source = _plain_query(source)
    try:
        documents = _policy_document_store().list(
            doc_id=doc_id,
            document_status=document_status,
            issuer=issuer,
            source=source,
        )
    except Exception as exc:
        log.exception("failed to load policy documents")
        return _contract_error(f"policy documents store error: {exc}", 500)
    items = [document.to_dict() for document in documents]
    return {"schema_version": 1, "count": len(items), "documents": items, "items": items}


@app.get("/api/policy/documents/{doc_id}")
def api_policy_document_detail(doc_id: str):
    """Return one persisted document metadata record."""
    if not _safe_segment(doc_id):
        return _contract_error("invalid document id", 400)
    try:
        document = _policy_document_store().get(doc_id)
    except Exception as exc:
        log.exception("failed to load policy document %s", doc_id)
        return _contract_error(f"policy documents store error: {exc}", 500)
    if document is None:
        return _contract_error(f"document not found: {doc_id}", 404)
    item = document.to_dict()
    return {"schema_version": 1, **item, "document": item}


@app.post("/api/policy/documents")
def api_policy_document_create(body: dict):
    """Append validated document metadata; duplicate content is idempotent."""
    from core.policy_contracts import ContractValidationError, PolicyDocument
    from core.policy_store import RecordConflictError

    if not isinstance(body, dict):
        return _contract_error("document body must be an object", 400)
    raw = body.get("document") if isinstance(body.get("document"), dict) and "doc_id" not in body else body
    try:
        document = PolicyDocument.from_dict(raw)
        result = _policy_document_store().append(document)
    except ContractValidationError as exc:
        return _contract_error(str(exc), 400)
    except RecordConflictError as exc:
        return _contract_error(str(exc), 409)
    except (OSError, ValueError) as exc:
        return _contract_error(str(exc), 400)
    item = result.record.to_dict()
    return {
        "schema_version": 1,
        "created": result.created,
        "idempotent": result.idempotent,
        **item,
        "document": item,
    }


@app.get("/api/policy/claims")
def api_policy_claims(
    status: str | None = Query(default=None),
    doc_id: str | None = Query(default=None),
    target_type: str | None = Query(default=None),
    target_id: str | None = Query(default=None),
    source: str | None = Query(default=None),
    version: int | None = Query(default=None, ge=1),
):
    """Policy claims with evidence-bearing statuses and target filters."""
    status = _plain_query(status)
    doc_id = _plain_query(doc_id)
    target_type = _plain_query(target_type)
    target_id = _plain_query(target_id)
    source = _plain_query(source)
    version = version if isinstance(version, int) and not isinstance(version, bool) else None
    try:
        claims = _policy_claim_store().list(
            status=status,
            doc_id=doc_id,
            target_type=target_type,
            target_id=target_id,
            source=source,
            version=version,
        )
    except Exception as exc:
        log.exception("failed to load policy claims")
        return _contract_error(f"policy claims store error: {exc}", 500)
    items = [claim.to_dict() for claim in claims]
    return {"schema_version": 1, "count": len(items), "claims": items, "items": items}


@app.get("/api/policy/claims/{claim_id}")
def api_policy_claim_detail(claim_id: str):
    """Return one evidence-bearing policy claim."""
    if not _safe_segment(claim_id):
        return _contract_error("invalid claim id", 400)
    try:
        claim = _policy_claim_store().get(claim_id)
    except Exception as exc:
        log.exception("failed to load policy claim %s", claim_id)
        return _contract_error(f"policy claims store error: {exc}", 500)
    if claim is None:
        return _contract_error(f"claim not found: {claim_id}", 404)
    item = claim.to_dict()
    return {"schema_version": 1, **item, "claim": item}


@app.post("/api/policy/claims")
def api_policy_claim_create(body: dict):
    """Append a claim only after its PolicyDocument is persisted."""
    from core.policy_contracts import ContractValidationError, PolicyClaim
    from core.policy_store import EvidenceReferenceError, RecordConflictError

    if not isinstance(body, dict):
        return _contract_error("claim body must be an object", 400)
    raw = body.get("claim") if isinstance(body.get("claim"), dict) and "claim_id" not in body else body
    try:
        claim = PolicyClaim.from_dict(raw)
        result = _policy_claim_store().append(claim)
    except ContractValidationError as exc:
        return _contract_error(str(exc), 400)
    except EvidenceReferenceError as exc:
        return _contract_error(str(exc), 409)
    except RecordConflictError as exc:
        return _contract_error(str(exc), 409)
    except (OSError, ValueError) as exc:
        return _contract_error(str(exc), 400)
    item = result.record.to_dict()
    return {
        "schema_version": 1,
        "created": result.created,
        "idempotent": result.idempotent,
        **item,
        "claim": item,
    }


@app.get("/api/factor/proposals")
def api_factor_proposals(
    status: str | None = Query(default=None),
    target_type: str | None = Query(default=None),
    target_id: str | None = Query(default=None),
    source: str | None = Query(default=None),
    origin: str | None = Query(default=None),
    version: int | None = Query(default=None, ge=1),
):
    """Read-only proposal pool view; it never promotes proposal lifecycle."""
    status = _plain_query(status)
    target_type = _plain_query(target_type)
    target_id = _plain_query(target_id)
    source = _plain_query(source)
    origin = _plain_query(origin)
    version = version if isinstance(version, int) and not isinstance(version, bool) else None
    try:
        proposals = _factor_proposal_store().list(
            status=status,
            target_type=target_type,
            target_id=target_id,
            source=source,
            origin=origin,
            version=version,
        )
    except Exception as exc:
        log.exception("failed to load factor proposals")
        return _contract_error(f"factor proposals store error: {exc}", 500)
    items = [proposal.to_dict(include_content_hash=True) for proposal in proposals]
    return {"schema_version": 1, "count": len(items), "proposals": items, "items": items}


@app.get("/api/factor/proposals/{proposal_id}")
def api_factor_proposal_detail(proposal_id: str):
    """Return one proposal without allowing state transitions."""
    if not _safe_segment(proposal_id):
        return _contract_error("invalid proposal id", 400)
    try:
        proposal = _factor_proposal_store().get(proposal_id)
    except Exception as exc:
        log.exception("failed to load factor proposal %s", proposal_id)
        return _contract_error(f"factor proposals store error: {exc}", 500)
    if proposal is None:
        return _contract_error(f"proposal not found: {proposal_id}", 404)
    item = proposal.to_dict(include_content_hash=True)
    return {"schema_version": 1, **item, "proposal": item}


@app.post("/api/factor/proposals")
def api_factor_proposal_create(body: dict):
    """Append a validated research candidate; promotion is not an API action."""
    from core.policy_contracts import ContractValidationError, FactorProposal
    from core.policy_store import RecordConflictError

    if not isinstance(body, dict):
        return _contract_error("proposal body must be an object", 400)
    raw = body.get("proposal") if isinstance(body.get("proposal"), dict) and "proposal_id" not in body else body
    try:
        proposal = FactorProposal.from_dict(raw)
        result = _factor_proposal_store().append(proposal)
    except ContractValidationError as exc:
        return _contract_error(str(exc), 400)
    except RecordConflictError as exc:
        return _contract_error(str(exc), 409)
    except (OSError, ValueError) as exc:
        return _contract_error(str(exc), 400)

    # Proposal reads are now stale; the registry remains a read-only view.
    from core import factor_registry

    factor_registry.reset_registry()
    _cache.pop("factors", None)
    item = result.record.to_dict(include_content_hash=True)
    return {
        "schema_version": 1,
        "created": result.created,
        "idempotent": result.idempotent,
        **item,
        "proposal": item,
    }


@app.get("/api/factor_sources")
def api_factor_sources():
    """因子来源列表（供GA筛选下拉框用）。"""
    from core.factor_registry import get_registry
    reg = get_registry()
    counts: dict[str, int] = {}
    domain_counts: dict[str, int] = {}
    for f in reg.values():
        counts[f.source] = counts.get(f.source, 0) + 1
        if f.domain:
            domain_counts[f.domain] = domain_counts.get(f.domain, 0) + 1
    sources = [{"name": k, "count": v} for k, v in sorted(counts.items(), key=lambda x: -x[1])]
    domains = [{"name": k, "count": v} for k, v in sorted(domain_counts.items(), key=lambda x: -x[1])]
    return {"total": len(reg), "sources": sources, "domains": domains}


def _cache_axes_match(index: dict, fund_codes: list[str], date_strs: list[str]) -> bool:
    """A single factor may join a per-factor cache only when its axes match."""
    if not index.get("factors"):
        return True
    return (
        list(index.get("funds") or []) == list(fund_codes)
        and list(index.get("dates") or []) == list(date_strs)
    )


@app.get("/api/ic")
def api_ic(source: str = "all"):
    """IC 结果。

    - source=all（默认）：最新 ic_all_sources_*.json（gate 合规 panel IC）。
    - source=tsfresh：最新 tsfresh as-of 快照 IC（无前视）。
    - source=oos：最新逐因子 walk-forward OOS IC。
    """
    if source == "all":
        def load():
            ic_dir = DATA / "factor" / "ic"
            if not ic_dir.exists():
                return {}
            files = sorted(ic_dir.glob("ic_all_sources_*.json"))
            p = files[-1] if files else ic_dir / "ic_results.json"
            return _read_json(p)
        return _research_result_payload(_cached("ic_all", load))
    if source == "tsfresh":
        def load_tsfresh():
            tsfresh_dir = DATA / "factor" / "tsfresh"
            files = sorted(tsfresh_dir.glob("tsfresh_ic_asof_*.json")) if tsfresh_dir.exists() else []
            return _read_json(files[-1]) if files else {}
        return _research_result_payload(_cached("ic_tsfresh", load_tsfresh))
    if source == "oos":
        def load_oos():
            oos_dir = DATA / "factor" / "oos"
            files = sorted(oos_dir.glob("factor_oos_ic_*.json")) if oos_dir.exists() else []
            return _read_json(files[-1]) if files else {}
        return _research_result_payload(_cached("ic_oos", load_oos))
    return _error("source must be all/tsfresh/oos", 400)


@app.get("/api/ic/random_baseline")
def api_ic_random_baseline():
    """随机因子 IC 基线：置换/随机因子的 |IC| 零分布与真实因子假阳性率。

    产物: data/factor/random/random_factor_baseline_<date>.json
    (scripts/random_factor_baseline.py，研究用途，Gate 不变)。
    """
    def load():
        rnd_dir = DATA / "factor" / "random"
        if not rnd_dir.exists():
            return {}
        files = sorted(rnd_dir.glob("random_factor_baseline_*.json"))
        return _read_json(files[-1]) if files else {}
    return _research_result_payload(_cached("ic_random_baseline", load))


@app.get("/api/industry/factor_specificity")
def api_industry_factor_specificity():
    """行业因子按行业基金子池特异性 IC 矩阵（研究产物直读）。

    产物: results/research/industry_fund_ic_specificity.json
    (scripts/research_industry_fund_ic_specificity.py)。额外附带
    ths 行业代码->名称映射供前端热力图标签使用。
    """
    def load():
        path = RESEARCH_RESULTS_DIR / "industry_fund_ic_specificity.json"
        payload = _read_json(path)
        if not isinstance(payload, dict) or not payload:
            return {}
        ths_path = DATA / "reports" / "ths_industry_list.json"
        names: dict[str, str] = {}
        ths = _read_json(ths_path)
        industries = ths.get("industries") if isinstance(ths, dict) else {}
        if isinstance(industries, dict):
            names = {str(k): str(v) for k, v in industries.items()}
        payload["industry_names"] = names
        return payload
    return _research_result_payload(_cached("industry_factor_specificity", load))


@app.get("/api/nav/{code}")
def api_nav(code: str, days: int = Query(default=365, ge=30, le=3650)):
    """指定基金 NAV 历史（最近 N 天）。"""
    if not _safe_segment(code):
        return _error("invalid code", 400)
    p = DATA / "historical" / "nav" / f"{code}.csv"
    if not p.exists():
        return _error(f"NAV not found: {code}")
    try:
        rows: list[dict[str, str]] = []
        with open(p, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                rows.append(row)
    except Exception:
        log.exception("failed to read NAV %s", code)
        return _error(f"NAV read error: {code}", 500)
    if not rows:
        return _error(f"NAV empty: {code}")
    return {"code": code, "count": len(rows[-days:]), "data": rows[-days:]}


@app.get("/api/nav_list")
def api_nav_list():
    """所有可用 NAV 基金代码列表（含名称）。"""
    nav_dir = DATA / "historical" / "nav"
    if not nav_dir.exists():
        return {"count": 0, "codes": []}
    names = _cached("fund_names", lambda: _read_json(DATA / "fund_names.json"))
    codes = sorted(f.stem for f in nav_dir.glob("*.csv"))
    items = [{"code": c, "name": names.get(c, "")} for c in codes]
    return {"count": len(codes), "items": items}


@app.get("/api/walkforward")
def api_walkforward():
    """Walk-forward 回测结果。"""
    p = DATA / "factor" / "walkforward" / "walkforward_results.json"
    if not p.parent.exists():
        return {}
    return _research_result_payload(_cached("walkforward", lambda: _read_json(p)))


def _api_research_walkforward_latest(
    *, include_comparisons: bool = False, include_daily: bool = False
) -> dict[str, Any]:
    paths = _walkforward_artifact_dirs()
    path = paths[0] if paths else None
    if path is None:
        return {
            **_research_api_guard(),
            "availability": "unavailable",
            "artifact_type": "RESEARCH_QDII_FACTOR_T_WALK_FORWARD",
            "config": {},
            "summary": {},
            "folds": [],
            "comparisons": [],
            "months": [],
            "equity": [],
            "trades": [],
        }
    payload = _walkforward_result_payload(
        path,
        include_comparisons=include_comparisons,
        include_daily=include_daily,
    )
    if payload is None:
        return {
            **_research_api_guard(),
            "availability": "unavailable",
            "artifact_type": "RESEARCH_QDII_FACTOR_T_WALK_FORWARD",
            "config": {},
            "summary": {},
            "folds": [],
            "comparisons": [],
            "months": [],
            "equity": [],
            "trades": [],
        }
    return payload


@app.get("/api/research/walkforward")
def api_research_walkforward(
    include_comparisons: bool = False,
    include_daily: bool = False,
):
    """最新 bounded QDII/T Walk-forward 研究产物（只读、紧凑默认响应）。"""
    return _api_research_walkforward_latest(
        include_comparisons=include_comparisons,
        include_daily=include_daily,
    )


@app.get("/api/research/walkforward/latest")
def api_research_walkforward_latest(
    include_comparisons: bool = False,
    include_daily: bool = False,
):
    """最新 bounded QDII/T Walk-forward 研究产物的显式别名。"""
    return _api_research_walkforward_latest(
        include_comparisons=include_comparisons,
        include_daily=include_daily,
    )


@app.get("/api/research/walkforward/runs")
def api_research_walkforward_runs(
    limit: int = Query(default=20, ge=1, le=100),
):
    """列出可供前端选择的 bounded Walk-forward 研究运行。"""
    items = [_walkforward_run_item(path) for path in _walkforward_artifact_dirs()[:limit]]
    return {
        "status": "available" if items else "unavailable",
        "availability": "available" if items else "unavailable",
        "research_only": True,
        "gate_unlock": False,
        "optimization_allowed": False,
        "shadow_allowed": False,
        "production_allowed": False,
        "source_approval_status": "not_approved",
        "gate_snapshot": _research_gate_snapshot(),
        "config": {"limit": limit},
        "summary": {"count": len(items)},
        "count": len(items),
        "items": items,
    }


@app.get("/api/research/walkforward/runs/{run_id}")
def api_research_walkforward_run(
    run_id: str,
    include_comparisons: bool = False,
    include_daily: bool = False,
):
    """读取指定 bounded Walk-forward 运行；默认不返回逐日大数组。"""
    if not _safe_segment(run_id):
        return _error("invalid walkforward run id", 400)
    path = _walkforward_artifact_for_run(run_id)
    if path is None:
        return _error("walkforward run not found")
    payload = _walkforward_result_payload(
        path,
        include_comparisons=include_comparisons,
        include_daily=include_daily,
    )
    if payload is None:
        return _error("walkforward run is malformed", 500)
    return payload


@app.get("/api/ic_rolling")
def api_ic_rolling():
    """滚动IC审计结果（含窗口明细）。"""
    ic_dir = DATA / "factor" / "ic"
    if not ic_dir.exists():
        return {}

    def load():
        try:
            candidates = sorted(ic_dir.glob("ic_rolling_*.json"))
        except Exception:
            log.exception("glob ic_rolling failed")
            return {}
        candidates = [c for c in candidates if "_windows" not in c.name]
        if not candidates:
            return {}
        main = _read_json(candidates[-1])
        stem = candidates[-1].stem
        win_file = ic_dir / f"{stem}_windows.json"
        win = _read_json(win_file)
        main["windows_data"] = win.get("windows", {})
        return main

    return _research_result_payload(_cached("ic_rolling", load))


@app.get("/api/ga_result")
def api_ga_result(mode: str = ""):
    """GA/GP 因子挖掘最新结果。mode=gp 只返回GP，mode=ga 只返回GA，空=取最新。"""
    ic_dir = DATA / "factor" / "ic"
    if not ic_dir.exists():
        return {}
    try:
        ga_files = sorted(ic_dir.glob("ga_combine_*.json"), reverse=True)
        gp_files = sorted(ic_dir.glob("gp_evolve_*.json"), reverse=True)
    except Exception:
        log.exception("glob ga/gp result failed")
        return {}
    if mode == "gp":
        pool = gp_files
    elif mode == "ga":
        pool = ga_files
    else:
        pool = ga_files + gp_files
    if not pool:
        return {}
    # 优先选有数据的（n_windows > 0），再按时间排
    def _score(p: Path) -> tuple:
        d = _read_json(p)
        nw = d.get("result", {}).get("n_windows", 0) or d.get("n_windows", 0)
        return (1 if nw > 0 else 0, p.stat().st_mtime)
    latest = max(pool, key=_score)
    return _research_result_payload(_cached(f"ga_result_{mode}", lambda: _read_json(latest)))


@app.post("/api/ga_save")
async def api_ga_save(body: dict):
    """保存 GA/GP 结果到磁盘（流式结果持久化）。"""
    mode = body.get("mode", "")
    result = body.get("result")
    if not result or not isinstance(result, dict):
        return _error("result is required", 400)
    blocked = _formal_gate_response("ga_save")
    if blocked is not None:
        return blocked
    ic_dir = DATA / "factor" / "ic"
    ic_dir.mkdir(parents=True, exist_ok=True)
    prefix = "gp_evolve" if mode == "gp" else "ga_combine"
    out_file = ic_dir / f"{prefix}_{dt_date.today()}.json"
    out_data = {
        "date": str(dt_date.today()),
        "mode": mode,
        "params": body.get("params", {}),
        "result": result,
    }
    out_file.write_text(json.dumps(out_data, ensure_ascii=False, indent=2), encoding="utf-8")
    _cache.pop("ga_result", None)
    _cache.pop("ga_result_gp", None)
    _cache.pop("ga_result_ga", None)
    return {"ok": True, "file": str(out_file)}


def _resolve_factor_nav_inputs(
    nav_data: dict[str, pd.DataFrame],
    purpose: str = "factor_research",
) -> tuple[dict[str, pd.DataFrame], dict[str, pd.Series], dict[str, str], dict[str, str]]:
    """Resolve research NAV inputs from explicit metadata only."""
    from core.metrics import NavBasisError, resolve_nav_basis

    frames: dict[str, pd.DataFrame] = {}
    series_by_code: dict[str, pd.Series] = {}
    basis_by_code: dict[str, str] = {}
    exclusions: dict[str, str] = {}
    for raw_code, df in nav_data.items():
        code = str(raw_code)
        if not isinstance(df, pd.DataFrame):
            exclusions[code] = "invalid_nav_frame"
            continue
        attrs = df.attrs if isinstance(df.attrs, dict) else {}
        selected = dict(attrs.get("return_nav_selection") or {})
        resolved = dict(attrs.get("nav_resolution") or {})

        def _normalise_basis(value: Any) -> str:
            return {
                "adjusted_nav": "adjusted_nav_research_candidate",
                "acc_nav": "acc_nav_research_only",
                "nav": "unit_nav_unadjusted_research_only",
                "unit_nav": "unit_nav_unadjusted_research_only",
                "unit_nav_unadjusted": "unit_nav_unadjusted_research_only",
                "unit_nav_unadjusted_research_only": "unit_nav_unadjusted_research_only",
            }.get(str(value or ""), str(value or ""))

        declared_values = [
            _normalise_basis(selected.get("return_basis")),
            _normalise_basis(resolved.get("return_basis")),
        ]
        declared_values = [value for value in declared_values if value]
        if len(set(declared_values)) > 1:
            exclusions[code] = "conflicting_nav_resolution_metadata"
            continue
        declared = declared_values[0] if declared_values else ""
        if not declared:
            exclusions[code] = "missing_nav_resolution_metadata"
            continue
        source_metadata = dict(attrs.get("source_metadata") or {})
        for key in ("source_id", "source_version", "source_approved", "production_allowed"):
            if key not in source_metadata and resolved.get(key) not in (None, ""):
                source_metadata[key] = resolved[key]
        source_basis = _normalise_basis(source_metadata.get("return_basis"))
        if source_basis and source_basis != declared:
            exclusions[code] = "conflicting_nav_source_basis_metadata"
            continue
        if not source_metadata.get("source_id") or not source_metadata.get("source_version"):
            exclusions[code] = "missing_nav_source_identity_or_version"
            continue
        source_metadata["return_basis"] = declared
        gate_snapshot = attrs.get("gate_snapshot")
        if not isinstance(gate_snapshot, dict):
            candidate_gate = {
                key: resolved[key]
                for key in ("gate_status", "gate_unlock", "production_allowed")
                if key in resolved
            }
            gate_snapshot = candidate_gate if candidate_gate else None
        if not isinstance(gate_snapshot, dict):
            exclusions[code] = "missing_nav_gate_snapshot"
            continue
        try:
            resolution = resolve_nav_basis(
                df,
                purpose=purpose,
                mode="research_only",
                source_metadata=source_metadata,
                gate_snapshot=dict(gate_snapshot),
                code=code,
            )
        except (NavBasisError, ValueError, TypeError) as exc:
            exclusions[code] = str(exc)
            continue
        series = resolution.series
        frame = df.copy()
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce").dt.normalize()
        frame["nav"] = frame["date"].map(series)
        frame = frame.dropna(subset=["nav"])
        frame.attrs.update(attrs)
        frame.attrs["nav_resolution"] = resolution.to_metadata()
        frame.attrs["return_nav_selection"] = {
            **selected,
            "selected_column": resolution.selected_column,
            "return_basis": str(resolution.metadata["return_basis"]),
        }
        frame.attrs["source_metadata"] = dict(source_metadata)
        frame.attrs["gate_snapshot"] = dict(gate_snapshot)
        frames[code] = frame
        series_by_code[code] = series
        basis_by_code[code] = str(resolution.metadata["return_basis"])
    return frames, series_by_code, basis_by_code, exclusions


def _factor_nav_wide(
    nav_data: dict[str, pd.DataFrame],
) -> tuple[pd.DataFrame, dict[str, str], dict[str, str]]:
    resolved_frames, series_by_code, basis_by_code, exclusions = _resolve_factor_nav_inputs(nav_data)
    if len(set(basis_by_code.values())) > 1:
        from core.metrics import NavBasisError
        raise NavBasisError(
            f"factor NAV aggregate has mixed bases: {sorted(set(basis_by_code.values()))}"
        )
    gate_snapshots = [
        dict(frame.attrs["gate_snapshot"])
        for frame in resolved_frames.values()
        if isinstance(frame.attrs.get("gate_snapshot"), dict)
    ]
    if gate_snapshots and any(snapshot != gate_snapshots[0] for snapshot in gate_snapshots[1:]):
        from core.metrics import NavBasisError
        raise NavBasisError("factor NAV aggregate has mixed Gate snapshots")
    nav_wide = pd.DataFrame(series_by_code).sort_index()
    nav_wide.attrs["nav_basis_by_code"] = basis_by_code
    nav_wide.attrs["return_basis_by_code"] = basis_by_code
    nav_wide.attrs["nav_exclusion_reasons"] = exclusions
    nav_wide.attrs["nav_resolution_by_code"] = {
        code: dict(frame.attrs["nav_resolution"])
        for code, frame in resolved_frames.items()
        if isinstance(frame.attrs.get("nav_resolution"), dict)
    }
    nav_wide.attrs["gate_snapshot"] = _research_gate_snapshot(
        gate_snapshots[0] if gate_snapshots else None
    )
    return nav_wide, basis_by_code, exclusions


def _nav_contract_metadata(
    nav_wide: pd.DataFrame | None = None,
    *,
    basis_by_code: dict[str, str] | None = None,
    exclusions: dict[str, str] | None = None,
    gate_snapshot: dict[str, object] | None = None,
) -> dict[str, object]:
    attrs = nav_wide.attrs if isinstance(nav_wide, pd.DataFrame) else {}
    basis = basis_by_code if basis_by_code is not None else attrs.get("nav_basis_by_code")
    return_basis = attrs.get("return_basis_by_code") or basis
    excluded = exclusions if exclusions is not None else attrs.get("nav_exclusion_reasons")
    gate = gate_snapshot if gate_snapshot is not None else attrs.get("gate_snapshot")
    payload: dict[str, object] = {
        "nav_basis_by_code": dict(basis) if isinstance(basis, dict) else {},
        "return_basis_by_code": dict(return_basis) if isinstance(return_basis, dict) else {},
        "nav_exclusion_reasons": dict(excluded) if isinstance(excluded, dict) else {},
        "gate_snapshot": _research_gate_snapshot(gate),
        "research_only": True,
        "production_allowed": False,
    }
    resolutions = attrs.get("nav_resolution_by_code")
    if isinstance(resolutions, dict):
        payload["nav_resolution_by_code"] = dict(resolutions)
    return payload


def _no_valid_factor_response(
    method: str,
    factor_names: list[str],
    nav_wide: pd.DataFrame | None,
) -> dict[str, object]:
    return {
        "ok": True,
        "method": method,
        "factors": factor_names,
        "weights": {},
        "status": "no_valid_factor",
        "reason": "no_valid_factor",
        "cash_policy": "hold_cash_no_valid_factor",
        "cash_only": True,
        **_nav_contract_metadata(nav_wide),
    }


def _compute_gp_factor_array(
    expression: str, max_funds: int = 100,
) -> tuple[np.ndarray, list[str], list[str], list[float]]:
    """计算 GP 表达式在所有基金×月度日期上的因子值。

    Returns: (2D array [funds×dates], fund_codes, date_strs, ic_series)
    """
    import math
    from core.gp_parser import build_compute_fn, extract_factor_names
    from core.factor_utils import load_nav_data
    from core.ic_engine import build_monthly_dates
    from scripts.ga_factor_combine import tsfresh_columns
    from scipy.stats import spearmanr

    compute_fn = build_compute_fn(expression)
    needed = extract_factor_names(expression)
    tsf_cols = set(tsfresh_columns())
    needed_tsf = [name for name in needed if name in tsf_cols or name.startswith("tsf_")]
    needed_nav = [name for name in needed if name not in needed_tsf]
    tsf_row: dict[str, dict[str, float]] = {}
    if needed_tsf:
        tsfresh_csv = DATA / "factor" / "tsfresh" / "tsfresh_features.csv"
        if tsfresh_csv.exists():
            tsf_df = pd.read_csv(tsfresh_csv, index_col=0)
            tsf_df.index = tsf_df.index.astype(str).str.zfill(6)
            for code, row in tsf_df.iterrows():
                values = {
                    name: float(row[name])
                    for name in needed_tsf
                    if name in tsf_df.columns and pd.notna(row[name])
                }
                if values:
                    tsf_row[str(code)] = values
    nav_data = load_nav_data(min_len=60, max_funds=max_funds)
    if len(nav_data) < 10:
        raise ValueError(f"insufficient funds: {len(nav_data)}")

    frames, series_by_code, basis_by_code, exclusions = _resolve_factor_nav_inputs(nav_data)
    if len(frames) < 10:
        raise ValueError(f"insufficient resolved funds: {len(frames)}")
    # research_only 语义：允许 mixed basis（每只基金用自身 return_nav_selection 序列），
    # 与 GA/GP 面板口径一致；不做全池单 basis 强制（避免 NavBasisError）。
    nav_wide = pd.DataFrame(series_by_code).sort_index()
    monthly_dates = build_monthly_dates(nav_wide, min_nav=252)

    fund_codes = sorted(frames.keys())
    date_strs = [str(dt) for dt in monthly_dates]
    n_funds = len(fund_codes)
    n_dates = len(date_strs)

    from scripts.optimize_weights import compute_nav_factors as _compute_factors

    arr = np.full((n_funds, n_dates), np.nan, dtype=np.float64)
    ic_series: list[float] = []
    code_idx = {c: i for i, c in enumerate(fund_codes)}

    for j, dt in enumerate(monthly_dates):
        factor_vals: dict[str, float] = {}
        for code in fund_codes:
            metrics: dict[str, float] = {}
            if needed_nav:
                metrics = _compute_factors(nav_data[code], dt)
                if not metrics:
                    continue
            if code in tsf_row:
                metrics = {**metrics, **tsf_row[code]}
            if not metrics:
                continue
            try:
                val = compute_fn(metrics)
                if math.isfinite(val):
                    factor_vals[code] = val
            except Exception:
                continue

        # 填入数组
        for code, val in factor_vals.items():
            arr[code_idx[code], j] = val

        # 计算截面IC（前瞻20日收益）
        if len(factor_vals) < 30:
            continue
        future_dates = nav_wide.index[nav_wide.index > dt]
        if len(future_dates) < 20:
            continue
        fwd_dt = future_dates[19]
        common = [
            c for c in factor_vals
            if c in nav_wide.columns
            and pd.notna(nav_wide.loc[fwd_dt, c])
            and pd.notna(nav_wide.loc[dt, c])
            and nav_wide.loc[dt, c] > 0
        ]
        if len(common) < 30:
            continue
        vals = np.array([factor_vals[c] for c in common])
        rets = np.array([nav_wide.loc[fwd_dt, c] / nav_wide.loc[dt, c] - 1 for c in common])
        if np.std(vals) < 1e-10:
            continue
        ic, _ = spearmanr(vals, rets)
        if np.isfinite(ic):
            ic_series.append(float(ic))

    return arr, fund_codes, date_strs, ic_series


@app.post("/api/gp_register")
async def api_gp_register(body: dict):
    """注册 GP 进化表达式为新因子：计算因子值→缓存→注册。"""
    import numpy as np
    from core import factor_registry
    from core.factor_registry import save_gp_factor, reset_registry
    from core.gp_parser import extract_factor_names
    from core.factor_cache import CACHE_DIR, INDEX_PATH, reset_cache

    expression = body.get("expression", "").strip()
    name = body.get("name", "").strip()

    if not expression:
        return _error("expression is required", 400)
    if not name or len(name) > 64:
        return _error("name is required (max 64 chars)", 400)
    if not _safe_segment(name):
        return _error("name must be alphanumeric/underscore", 400)
    blocked = _formal_gate_response("gp_register")
    if blocked is not None:
        return blocked

    try:
        direction = 1 if int(body.get("direction", 1)) >= 0 else -1
        oos_ic = float(body.get("oos_ic", 0))
    except (ValueError, TypeError):
        return _error("direction/oos_ic must be numeric", 400)
    if not np.isfinite(oos_ic):
        return _error("oos_ic must be finite", 400)

    try:
        factors = extract_factor_names(expression)
    except Exception as e:
        return _error(f"invalid expression: {e}", 400)

    # 计算因子值 + IC
    try:
        max_funds = int(body.get("max_funds", 100))
    except (ValueError, TypeError):
        max_funds = 100

    try:
        arr, fund_codes, date_strs, ic_series = _compute_gp_factor_array(expression, max_funds)
    except Exception as e:
        return _error(f"factor computation failed: {e}", 500)

    # Validate every computed product before creating the cache directory or
    # touching the index/registry.  Missing/invalid values are not a real zero.
    if not isinstance(arr, np.ndarray) or arr.ndim != 2:
        return _error("factor computation produced an invalid array", 400)
    if arr.shape != (len(fund_codes), len(date_strs)):
        return _error("factor computation axes do not match array shape", 400)
    if arr.size == 0 or not np.isfinite(arr).any():
        return _error("factor computation produced no finite values", 400)
    # 先验证缓存轴，再写入任何因子文件。
    import json
    index: dict = {"funds": [], "dates": [], "factors": {}, "built_at": 0}
    if INDEX_PATH.exists():
        try:
            index = json.loads(INDEX_PATH.read_text("utf-8"))
        except Exception as e:
            return _error(f"invalid factor cache index: {e}", 409)
        if not isinstance(index, dict) or not isinstance(index.get("factors"), dict):
            return _error("invalid factor cache index", 409)
    if not _cache_axes_match(index, fund_codes, date_strs):
        return _error("factor cache axes differ; rebuild the cache before registering this GP factor", 409)

    valid_ics: list[float] = []
    for value in ic_series:
        try:
            parsed_ic = float(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if np.isfinite(parsed_ic):
            valid_ics.append(parsed_ic)
    if not valid_ics:
        return _error("factor computation produced no valid IC", 400)

    safe_name = name
    for ch in '<>:"/\\|?*':
        safe_name = safe_name.replace(ch, '_')
    npy_path = CACHE_DIR / f"{safe_name}.npy"
    registry_path = factor_registry.DATA_DIR / "factor" / "gp" / "gp_factors.json"
    snapshots: dict[Path, bytes | None] = {}
    for artifact_path in (npy_path, INDEX_PATH, registry_path):
        snapshots[artifact_path] = artifact_path.read_bytes() if artifact_path.exists() else None

    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        np.save(npy_path, arr)

        index["funds"] = fund_codes
        index["dates"] = date_strs
        index["factors"][name] = {"source": "gp", "direction": direction, "expression": expression}
        index["built_at"] = time.time()
        INDEX_PATH.write_text(json.dumps(index, ensure_ascii=False, indent=2), "utf-8")

        # 注册到因子注册表后再刷新 in-memory registries.
        save_gp_factor(name, expression, direction, oos_ic)
        if not registry_path.exists():
            raise OSError("GP factor registry was not written")
        registry_data = json.loads(registry_path.read_text("utf-8"))
        registered = any(
            isinstance(item, dict)
            and item.get("name") == name
            and item.get("expression") == expression
            for item in registry_data.get("factors", [])
        )
        if not registered:
            raise OSError("GP factor registry entry was not written")
        reset_cache()
        reset_registry()
    except Exception as e:
        for artifact_path, original in snapshots.items():
            try:
                if original is None:
                    artifact_path.unlink(missing_ok=True)
                else:
                    artifact_path.parent.mkdir(parents=True, exist_ok=True)
                    artifact_path.write_bytes(original)
            except OSError:
                log.exception("failed to roll back GP artifact %s", artifact_path)
        reset_cache()
        reset_registry()
        return _error(f"GP factor persistence failed: {e}", 500)

    # 计算IC统计
    ic_mean = float(np.mean(valid_ics))
    ic_std = float(np.std(valid_ics))
    ic_p = sum(1 for x in valid_ics if x > 0) / len(valid_ics)

    return {
        "ok": True, "name": name, "expression": expression, "factors": factors,
        "ic_mean": round(ic_mean, 6), "ic_std": round(ic_std, 6),
        "ic_positive_pct": round(ic_p, 4), "n_months": len(valid_ics),
        "n_funds": len(fund_codes), "n_dates": len(date_strs),
    }


@app.post("/api/ic_test")
async def api_ic_test_retired_gone():
    """Retired public route (HTTP 410). Successor: POST /api/ic/test + GET /api/ic/test_results.

    No request-body parameter on purpose: empty body, invalid JSON, and missing
    fields must all return 410 (not 422). Named distinctly from POST /api/ic/test
    handler `api_ic_test` to avoid Python attribute overwrite on the module.
    """
    return _legacy_route_gone_response(
        route="/api/ic_test",
        method="POST",
        successor="POST /api/ic/test + GET /api/ic/test_results",
        reason=(
            "Owner-authorized 410 retirement for personal-local project; "
            "14-day silent window waived by owner attestation; "
            "frontend/task path uses /api/ic/test."
        ),
    )


@app.get("/api/ga_ic_test")
def api_ga_ic_test():
    """Retired public route (HTTP 410). Successor: POST /api/gp_ic_test.

    No query parameters on purpose so typed query validation cannot return 422.
    """
    return _legacy_route_gone_response(
        route="/api/ga_ic_test",
        method="GET",
        successor="POST /api/gp_ic_test",
        reason=(
            "Owner-authorized 410 retirement for personal-local project; "
            "14-day silent window waived by owner attestation; "
            "GP live path uses /api/gp_ic_test."
        ),
    )


@app.post("/api/gp_ic_test")
async def api_gp_ic_test(body: dict):
    """GP 表达式 IC 显著性检验 — 从头计算截面 IC。

    body: {
        "expression": "add(mom_1m, sqrt(volatility))",
        "method": "newey_west",  // optional
        "alpha": 0.05,           // optional
        "max_funds": 100,        // optional
        "forward_days": 20       // optional
    }
    """
    import math
    from core.gp_parser import build_compute_fn, extract_factor_names
    from core.ic_significance import test_factor_ic
    from scipy.stats import spearmanr

    expression = body.get("expression", "").strip()
    if not expression:
        return _error("expression is required", 400)

    method = body.get("method", "newey_west")
    try:
        alpha = float(body.get("alpha", 0.05))
        max_funds = int(body.get("max_funds", 100))
        forward_days = int(body.get("forward_days", 20))
        n_factors_tested = int(body.get("n_factors_tested", 20))
    except (ValueError, TypeError):
        return _error("alpha/max_funds/forward_days/n_factors_tested must be numeric", 400)

    # 解析表达式
    try:
        compute_fn = build_compute_fn(expression)
        factor_names = extract_factor_names(expression)
    except Exception as e:
        return _error(f"invalid expression: {e}", 400)

    # 加载 NAV 数据
    from core.factor_utils import load_nav_data
    nav_data = load_nav_data(min_len=60, max_funds=max_funds)
    if len(nav_data) < 10:
        return _error(f"insufficient funds: {len(nav_data)}", 400)

    # 构建 NAV 宽表
    nav_data, _, basis_by_code, nav_exclusions = _resolve_factor_nav_inputs(nav_data)
    if len(nav_data) < 10:
        return _error(f"insufficient resolved funds: {len(nav_data)}", 400)
    nav_wide, basis_by_code, nav_exclusions = _factor_nav_wide(nav_data)

    # 计算原始因子值（复用 optimize_weights 的逻辑）
    from scripts.optimize_weights import compute_nav_factors as _compute_factors

    # 月度采样日期（每 20 个交易日）
    eval_dates = nav_wide.index[252::20]
    if len(eval_dates) < 5:
        return _error(f"insufficient eval dates: {len(eval_dates)}", 400)

    # 计算截面 IC 序列
    ics: list[float] = []
    for dt in eval_dates:
        # 每只基金的因子值
        factor_vals: dict[str, float] = {}
        for code in nav_data:
            if code not in nav_wide.columns:
                continue
            metrics = _compute_factors(nav_data[code], dt)
            if not metrics:
                continue
            # 评估 GP 表达式
            try:
                val = compute_fn(metrics)
                if math.isfinite(val):
                    factor_vals[code] = val
            except Exception:
                continue

        if len(factor_vals) < 30:
            continue

        # 前瞻收益
        future_dates = nav_wide.index[nav_wide.index > dt]
        if len(future_dates) < forward_days:
            continue
        fwd_dt = future_dates[forward_days - 1]

        common = [
            c for c in factor_vals
            if c in nav_wide.columns
            and pd.notna(nav_wide.loc[fwd_dt, c])
            and pd.notna(nav_wide.loc[dt, c])
            and nav_wide.loc[dt, c] > 0
        ]
        if len(common) < 30:
            continue

        vals = np.array([factor_vals[c] for c in common])
        rets = np.array([nav_wide.loc[fwd_dt, c] / nav_wide.loc[dt, c] - 1 for c in common])

        if np.std(vals) < 1e-10:
            continue

        ic, _ = spearmanr(vals, rets)
        if np.isfinite(ic):
            ics.append(float(ic))

    if len(ics) < 5:
        return _error(f"insufficient IC observations: {len(ics)}", 400)

    from core.ic_significance import bootstrap_ic_ci, deflated_sharpe_ratio, harvey_threshold_test

    n_factors_tested = int(body.get("n_factors_tested", 20))

    # 显著性检验
    nw_result = test_factor_ic(ics, method=method, alpha=alpha)

    # Bootstrap CI
    boot = bootstrap_ic_ci(ics)

    # Harvey t>3.0 threshold
    harvey = harvey_threshold_test(ics, n_factors_tested=n_factors_tested)

    # Deflated SR
    arr = np.array(ics)
    sr = float(arr.mean() / arr.std()) if arr.std() > 1e-10 else 0.0
    dsr = deflated_sharpe_ratio(sr, n_trials=n_factors_tested, n_obs=len(ics),
                                skewness=float(pd.Series(arr).skew()),
                                kurtosis=float(pd.Series(arr).kurtosis()) + 3)

    return {
        "ok": True, "expression": expression, "factor_names": factor_names,
        "newey_west": nw_result,
        "bootstrap_ci": boot,
        "harvey_test": harvey,
        "deflated_sr": dsr,
        "verdict": nw_result["verdict"],
        "p_value": nw_result["p_value"],
        "t_stat": nw_result["t_stat"],
        "mean_ic": nw_result["mean_ic"],
        "n_periods": nw_result["n_periods"],
    }


# ── 因子详情 / 相关性 / 组合 ──────────────────────────────────────────────────


@app.get("/api/ic/detail")
def api_ic_detail(factor: str = Query(..., min_length=1)):
    """单因子 IC 详情：IC 时序、ICIR、Pearson IC、来源、方向。"""
    ic_dir = DATA / "factor" / "ic"
    if not ic_dir.exists():
        return _error("no IC data")

    # 读最新 IC 全源结果
    files = sorted(ic_dir.glob("ic_all_sources_*.json"))
    if not files:
        return _error("no IC results")
    ic_data = _read_json(files[-1])
    results = ic_data.get("results", ic_data)
    ic_source_label = files[-1].name if files else ""

    if factor not in results:
        # tsfresh as-of IC 兜底（tsfresh 特征不在 ic_all_sources 中）
        tsfresh_dir = DATA / "factor" / "tsfresh"
        tsf_files = sorted(tsfresh_dir.glob("tsfresh_ic_asof_*.json")) if tsfresh_dir.exists() else []
        if tsf_files:
            tsf_data = _read_json(tsf_files[-1])
            tsf_results = tsf_data.get("results", tsf_data)
            if factor in tsf_results:
                results = tsf_results
                ic_source_label = tsf_files[-1].name
            else:
                return _error(f"factor not found: {factor}", 404)
        else:
            return _error(f"factor not found: {factor}", 404)

    entry = results[factor]

    # 读注册表获取额外元数据
    from core.factor_registry import get_registry
    reg = get_registry()
    fdef = reg.get(factor)

    # 提取所有 IC 方法的指标
    ic_methods = {}
    for method in ("spearman", "kendall", "pearson", "ols", "mi"):
        ic_val = entry.get(f"{method}_ic")
        if ic_val is not None:
            ic_methods[method] = {
                "ic": ic_val,
                "icir": entry.get(f"{method}_icir"),
                "pos_pct": entry.get(f"{method}_pos_pct"),
            }

    # direction 可能是 "+" / "-" 字符串或 1/-1 数字
    raw_dir = entry.get("direction", fdef.direction if fdef else 1)
    if isinstance(raw_dir, str):
        direction = 1 if raw_dir == "+" else -1
    else:
        direction = int(raw_dir) if raw_dir else 1

    # 注册表审计 + OOS 证据（与 /api/factors/{name} 对齐）
    reg_payload = _read_json(DATA / "factor" / "registered_factors.json")
    reg_factors = reg_payload.get("factors", {}) if isinstance(reg_payload, dict) else {}
    reg_entry = reg_factors.get(factor, {})
    oos_info, oos_source = _latest_oos_entry(factor)
    return {
        "name": factor,
        "spearman_ic": entry.get("spearman_ic"),
        "spearman_icir": entry.get("spearman_icir"),
        "spearman_pos_pct": entry.get("spearman_pos_pct"),
        "pearson_ic": entry.get("pearson_ic"),
        "pearson_icir": entry.get("pearson_icir"),
        "pearson_pos_pct": entry.get("pearson_pos_pct"),
        "n_periods": entry.get("n_periods"),
        "direction": direction,
        "source": entry.get("source", fdef.source if fdef else "-"),
        "category": fdef.category if fdef else "-",
        "domain": fdef.domain if fdef else "-",
        "family": fdef.family if fdef else "-",
        "entity_level": fdef.entity_level if fdef else "-",
        "kind": fdef.kind if fdef else "-",
        "timing_status": fdef.timing_status if fdef else "-",
        "lifecycle": reg_entry.get("lifecycle", fdef.lifecycle if fdef else "-"),
        "validation_status": fdef.validation_status if fdef else "-",
        "selection_status": fdef.selection_status if fdef else "-",
        "computation": fdef.computation if fdef else "",
        "producer": reg_entry.get("producer", ""),
        "oos_validation_status": reg_entry.get("oos_validation_status", "-"),
        "oos_months": reg_entry.get("oos_months", 0),
        "wf_oos_ic": reg_entry.get("wf_oos_ic") if "wf_oos_ic" in reg_entry else (oos_info or {}).get("wf_oos_ic"),
        "wf_oos_icir": reg_entry.get("wf_oos_icir") if "wf_oos_icir" in reg_entry else (oos_info or {}).get("wf_oos_icir"),
        "wf_oos_decay": reg_entry.get("wf_oos_decay") if "wf_oos_decay" in reg_entry else (oos_info or {}).get("wf_oos_decay"),
        "oos_n_periods": (oos_info or {}).get("oos_n_periods"),
        "ic_source": ic_source_label,
        "oos_source": oos_source,
        "registered_at": reg_payload.get("date") if isinstance(reg_payload, dict) else None,
        "ic_methods": ic_methods,
    }


@app.get("/api/factor/correlation")
def api_factor_correlation(max_factors: int = Query(default=50, ge=5, le=200)):
    """因子间 Pearson 相关性矩阵（基于截面因子值）。"""
    from core.factor_cache import get_cache

    cache = get_cache()
    cached = cache.get_all()
    using_cache = bool(cached) and not cache.is_stale()

    if using_cache:
        all_panels = cached
    else:
        return _error("factor cache not available, build first")

    # 取 top N 因子（按注册表 IC 排序）
    from core.factor_registry import get_registry
    reg = get_registry()
    sorted_factors = sorted(
        all_panels.keys(),
        key=lambda f: abs(reg[f].mean_ic) if f in reg else 0,
        reverse=True,
    )[:max_factors]

    if len(sorted_factors) < 2:
        return _error("need >= 2 factors")

    # 构建截面矩阵：每个日期每个因子的截面均值
    # 简化：用每个因子所有日期所有基金的值拼成向量，计算两两相关
    factor_vectors: dict[str, list[float]] = {f: [] for f in sorted_factors}
    # 按日期对齐
    all_dates = sorted(set().union(*(set(all_panels[f].keys()) for f in sorted_factors)))

    for dt in all_dates:
        for f in sorted_factors:
            vals = all_panels[f].get(dt, {})
            if vals:
                factor_vectors[f].append(sum(vals.values()) / len(vals))
            else:
                factor_vectors[f].append(0.0)

    # 计算相关矩阵（null = 样本不足无法计算）
    n = len(sorted_factors)
    matrix = [[None] * n for _ in range(n)]
    for i in range(n):
        matrix[i][i] = 1.0
        for j in range(i + 1, n):
            vi = factor_vectors[sorted_factors[i]]
            vj = factor_vectors[sorted_factors[j]]
            if len(vi) < 5:
                continue
            try:
                arr_i = np.array(vi)
                arr_j = np.array(vj)
                mask = np.isfinite(arr_i) & np.isfinite(arr_j)
                if mask.sum() < 5:
                    continue
                corr = float(np.corrcoef(arr_i[mask], arr_j[mask])[0, 1])
                if np.isfinite(corr):
                    matrix[i][j] = round(corr, 4)
                    matrix[j][i] = round(corr, 4)
            except Exception:
                pass

    return {
        "factors": sorted_factors,
        "matrix": matrix,
        "n_factors": n,
    }


@app.post("/api/factor/combine")
def api_factor_combine(body: dict):
    """因子组合：等权 / IC加权 / CVXPY优化。

    body: {
        "factor_names": ["sharpe", "calmar", ...],  // required
        "method": "equal" | "ic" | "cvxpy",          // optional, default "equal"
        "max_funds": 100                               // optional
    }
    """
    factor_names = body.get("factor_names") or []
    method = body.get("method", "equal")
    if method not in ("equal", "ic", "cvxpy"):
        return _error(f"invalid method: {method}", 400)
    try:
        max_funds = int(body.get("max_funds", 100))
    except (TypeError, ValueError):
        return _error("max_funds must be numeric", 400)

    if len(factor_names) < 2:
        return _error("need >= 2 factors", 400)

    blocked = _formal_gate_response("factor_combine")
    if blocked is not None:
        return blocked

    from core.factor_cache import get_cache
    from core.factor_utils import load_nav_data
    from core.ic_engine import compute_panel_ic_multi
    from scipy.stats import spearmanr

    cache = get_cache()
    cached = cache.get_all()
    using_cache = bool(cached) and not cache.is_stale()

    if not using_cache:
        return _error("factor cache not available, build first")

    # 过滤存在的因子
    valid_names = [f for f in factor_names if f in cached]
    if len(valid_names) < 2:
        return _error("insufficient valid factors in cache", 400)

    from core.factor_registry import get_registry as _get_reg
    _reg = _get_reg()
    direction_map = {
        fn: (1 if getattr(_reg.get(fn), 'direction', '+') == '+' else -1)
        for fn in valid_names
    }

    # 转换面板格式
    all_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {}
    for fname in valid_names:
        converted: dict[pd.Timestamp, dict[str, float]] = {}
        for dt_str, funds in cached[fname].items():
            try:
                converted[pd.Timestamp(dt_str)] = funds
            except Exception:
                continue
        if converted:
            all_panels[fname] = converted

    # NAV 宽表
    nav_data = load_nav_data(min_len=60, max_funds=max_funds)
    if len(nav_data) < 10:
        return _error(f"insufficient funds: {len(nav_data)}", 400)
    nav_wide, basis_by_code, nav_exclusions = _factor_nav_wide(nav_data)

    # 收集每个因子的截面均值序列 + IC
    monthly_dates = sorted(set().union(*(set(p.keys()) for p in all_panels.values())))
    factor_mean_series: dict[str, list[float]] = {f: [] for f in valid_names}
    factor_ics: dict[str, float] = {}

    for fname in valid_names:
        panels = all_panels[fname]
        direction = direction_map.get(fname, 1)
        res = compute_panel_ic_multi(
            panels, nav_wide, direction, 20,
            return_series=True,
        )
        sp = res.get("spearman", {})
        try:
            factor_ics[fname] = abs(float(sp.get("mean_ic"))) if sp.get("mean_ic") is not None else 0.0
        except (TypeError, ValueError):
            factor_ics[fname] = 0.0

        for dt in monthly_dates:
            vals = panels.get(dt, {})
            if vals:
                factor_mean_series[fname].append(sum(vals.values()) / len(vals))
            else:
                factor_mean_series[fname].append(0.0)

    # 组合
    if method == "ic":
        total_ic = sum(factor_ics.get(f, 0) for f in valid_names)
        if total_ic < 1e-10:
            return _no_valid_factor_response(method, valid_names, nav_wide)
        else:
            weights = {f: factor_ics.get(f, 0) / total_ic for f in valid_names}
    elif method == "cvxpy":
        try:
            import cvxpy as cp
            ic_vec = np.array([factor_ics.get(f, 0) for f in valid_names])
            w = cp.Variable(len(valid_names))
            objective = cp.Maximize(ic_vec @ w)
            constraints = [cp.sum(w) == 1, w >= 0, w <= 0.40]
            prob = cp.Problem(objective, constraints)
            prob.solve(solver=cp.SCS, verbose=False)
            if prob.status in ("optimal", "optimal_inaccurate") and w.value is not None:
                weights = {valid_names[i]: float(w.value[i]) for i in range(len(valid_names))}
            else:
                weights = {}
        except Exception:
            weights = {}
    else:
        weights = {f: 1.0 / len(valid_names) for f in valid_names}

    if not weights:
        return _no_valid_factor_response(method, valid_names, nav_wide)

    # 计算组合后的截面均值序列
    combined = []
    for i in range(len(monthly_dates)):
        val = sum(
            weights[f] * factor_mean_series[f][i]
            for f in valid_names
            if i < len(factor_mean_series[f])
        )
        combined.append(val)

    # 计算组合 IC（组合截面均值 vs 前瞻收益）
    # 用每个日期截面的组合因子值和基金收益算 IC
    forward_days = 20
    combo_ics: list[float] = []
    for dt in monthly_dates:
        # 每个基金的组合因子值
        fund_scores: dict[str, float] = {}
        all_funds = set()
        for fname in valid_names:
            vals = all_panels[fname].get(dt, {})
            all_funds.update(vals.keys())

        for code in all_funds:
            score = 0.0
            for fname in valid_names:
                v = all_panels[fname].get(dt, {}).get(code, 0.0)
                score += weights[fname] * v
            fund_scores[code] = score

        if len(fund_scores) < 30:
            continue

        # 前瞻收益
        future_dates = nav_wide.index[nav_wide.index > dt]
        if len(future_dates) < forward_days:
            continue
        fwd_dt = future_dates[forward_days - 1]

        common = [
            c for c in fund_scores
            if c in nav_wide.columns
            and pd.notna(nav_wide.loc[fwd_dt, c])
            and pd.notna(nav_wide.loc[dt, c])
            and nav_wide.loc[dt, c] > 0
        ]
        if len(common) < 30:
            continue

        vals_arr = np.array([fund_scores[c] for c in common])
        rets_arr = np.array([nav_wide.loc[fwd_dt, c] / nav_wide.loc[dt, c] - 1 for c in common])
        if np.std(vals_arr) < 1e-10:
            continue
        ic, _ = spearmanr(vals_arr, rets_arr)
        if np.isfinite(ic):
            combo_ics.append(float(ic))

    # No finite combination IC means no portfolio evidence; keep all cash.
    if not combo_ics:
        return _no_valid_factor_response(method, valid_names, nav_wide)

    # 汇总指标
    arr = np.array(combo_ics, dtype=float)
    mean_ic = float(arr.mean())
    ic_std = float(np.std(arr, ddof=1)) if len(arr) > 1 else None
    icir = float(arr.mean() / ic_std) if ic_std not in (None, 0) else None
    pos_pct = float((arr > 0).sum() / len(arr)) if len(arr) > 0 else 0.0

    # 年化收益估算（从组合截面均值序列）
    if len(combined) >= 2 and combined[0] > 0:
        total_ret = combined[-1] / combined[0] - 1
        n_periods = len(combined)
        ann_ret = (1 + total_ret) ** (12 / max(n_periods, 1)) - 1
    else:
        ann_ret = 0.0

    # 最大回撤
    peak = combined[0] if combined else 0
    max_dd = 0.0
    for v in combined:
        if v > peak:
            peak = v
        dd = (v - peak) / peak if peak > 0 else 0
        if dd < max_dd:
            max_dd = dd

    return {
        "ok": True,
        "method": method,
        "factors": valid_names,
        "weights": {f: round(w, 4) for f, w in weights.items()},
        "mean_ic": round(mean_ic, 4),
        "ic_std": round(ic_std, 4) if ic_std is not None else None,
        "icir": round(icir, 4) if icir is not None else None,
        "icir_status": (
            "zero_variance_undefined" if ic_std == 0
            else "defined" if icir is not None
            else "undefined"
        ),
        "positive_pct": round(pos_pct, 4),
        "annual_return": round(float(ann_ret), 4),
        "max_drawdown": round(float(max_dd), 4),
        "n_periods": len(combo_ics),
        "combo_ic_series": [round(x, 4) for x in combo_ics],
        "nav_basis_by_code": basis_by_code,
        "nav_exclusion_reasons": nav_exclusions,
        "gate_snapshot": nav_wide.attrs.get("gate_snapshot", {}),
        "research_only": True,
        "production_allowed": False,
    }


@app.get("/api/factor_cache/info")
def api_factor_cache_info():
    """因子面板缓存状态。"""
    from core.factor_cache import get_cache
    return get_cache().info()


@app.get("/api/factor_cache/factors")
def api_factor_cache_factors():
    """列出缓存中的因子名。"""
    from core.factor_cache import get_cache
    return {"factors": get_cache().list_factors()}


_build_progress: dict = {"status": "idle", "msg": "", "lines": []}

@app.post("/api/factor_cache/build")
def api_factor_cache_build(body: dict):
    """构建因子面板缓存（后台线程，通过 /build_progress 轮询进度）。"""
    import threading
    from core.factor_cache import get_cache

    if _build_progress["status"] == "running":
        return {"ok": False, "error": "构建已在进行中"}

    max_funds = int(body.get("max_funds", 100))
    sources = body.get("sources")
    factor_names = body.get("factor_names")

    def _run():
        _build_progress.update(status="running", msg="开始构建...", lines=[])
        def _cb(msg):
            _build_progress["msg"] = msg
            _build_progress["lines"].append(msg)
        try:
            cache = get_cache()
            result = cache.build(
                factor_names=factor_names, max_funds=max_funds,
                sources=sources, callback=_cb,
            )
            cache.save()
            _build_progress.update(status="done", msg=f"完成: {result['n_factors']}因子 {result['elapsed']}s")
        except Exception as e:
            log.exception("cache build failed")
            _build_progress.update(status="error", msg=str(e))

    threading.Thread(target=_run, daemon=True).start()
    return {"ok": True, "msg": "构建已启动，GET /api/factor_cache/build_progress 查看进度"}


@app.get("/api/factor_cache/build_progress")
def api_factor_cache_build_progress():
    """查询缓存构建进度。"""
    return _build_progress


@app.get("/api/cache/status")
def api_cache_status():
    """缓存健康检查 — 返回人类可读的缓存状态。"""
    from core.factor_cache import get_cache, CACHE_DIR, INDEX_PATH
    import time

    cache = get_cache()
    has_data = cache._data is not None and len(cache._factors) > 0
    stale = cache.is_stale() if has_data else True
    age_hours = (time.time() - cache._built_at) / 3600 if cache._built_at else None

    # 诊断缓存未命中原因
    reasons = []
    if not INDEX_PATH.exists():
        reasons.append("缓存索引不存在，需要先构建")
    elif not has_data:
        reasons.append("缓存文件存在但加载失败")
    elif stale:
        reasons.append(f"缓存已过期（{age_hours:.0f}小时前构建，超过24小时限制）")

    status = "ok" if (has_data and not stale) else "degraded"
    message = "缓存正常" if status == "ok" else "；".join(reasons) if reasons else "缓存不可用"

    return {
        "status": status,
        "message": message,
        "has_data": has_data,
        "is_stale": stale,
        "n_factors": len(cache._factors) if has_data else 0,
        "n_funds": len(cache._funds) if has_data else 0,
        "n_dates": len(cache._dates) if has_data else 0,
        "age_hours": round(age_hours, 1) if age_hours else None,
        "cache_file": str(INDEX_PATH),
        "cache_dir": str(CACHE_DIR),
        "cache_exists": INDEX_PATH.exists(),
    }


@app.post("/api/factor_cache/clear")
def api_factor_cache_clear():
    """清空因子面板缓存。"""
    from core.factor_cache import get_cache
    cache = get_cache()
    cache.clear()
    return {"ok": True}


@app.get("/api/system/memory")
def api_system_memory():
    """系统内存状态 — 前端可展示，非技术人员也能看懂。"""
    import psutil
    vm = psutil.virtual_memory()
    proc = psutil.Process()
    proc_mb = proc.memory_info().rss / 1024 / 1024

    # 判断状态
    if vm.percent > 90:
        status = "danger"
        tip = "内存严重不足，建议关闭其他程序或重启服务"
    elif vm.percent > 75:
        status = "warning"
        tip = "内存偏高，如果页面变慢可以刷新试试"
    else:
        status = "ok"
        tip = "内存正常"

    return {
        "status": status,
        "tip": tip,
        "total_mb": round(vm.total / 1024 / 1024),
        "used_mb": round(vm.used / 1024 / 1024),
        "free_mb": round(vm.free / 1024 / 1024),
        "percent": vm.percent,
        "server_mb": round(proc_mb),
    }


@app.get("/api/factor_cache/uncached")
def api_factor_cache_uncached():
    """返回未缓存的因子列表（对比注册表 vs 缓存）。"""
    from core.factor_cache import get_cache
    from core.factor_registry import get_registry

    registry = get_registry()
    cached = set(get_cache().list_factors())
    uncached_names = sorted(set(registry) - cached)

    by_source: dict[str, list[str]] = {}
    for name in uncached_names:
        src = registry[name].source
        by_source.setdefault(src, []).append(name)

    return {
        "total_registry": len(registry),
        "total_cached": len(cached),
        "total_uncached": len(uncached_names),
        "by_source": {src: {"count": len(names), "factors": names} for src, names in sorted(by_source.items())},
        "factors": uncached_names,
    }


@app.post("/api/factor_cache/build_missing")
def api_factor_cache_build_missing(body: dict | None = None):
    """构建所有未缓存因子（增量模式，跳过已有）。"""
    from core.factor_cache import get_cache
    from core.factor_registry import get_registry

    body = body or {}
    max_funds = int(body.get("max_funds", 100))

    registry = get_registry()
    cache = get_cache()
    cached = set(cache.list_factors())
    uncached = sorted(set(registry) - cached)

    if not uncached:
        return {"ok": True, "message": "所有因子已缓存", "computed": 0, "skipped": len(cached)}

    try:
        result = cache.build(
            factor_names=uncached,
            max_funds=max_funds,
            incremental=True,
        )
        cache.save()
    except Exception as e:
        log.exception("build_missing failed")
        return _error(f"build_missing failed: {e}", 500)

    return {"ok": True, "requested": len(uncached), **result}


@app.post("/api/batch_ic_significance")
async def api_batch_ic_significance(body: dict):
    """批量因子 IC 显著性检验（五重检验 + BH-FDR）。

    优先使用缓存面板，无缓存则实时计算。

    body: {
        "method": "newey_west",   // optional
        "alpha": 0.05,            // optional
        "max_funds": 100,         // optional
        "forward_days": 20,       // optional
        "factor_names": ["mom_1m", ...]  // optional: 空或缺省=全部
    }
    """
    from core.ic_engine import compute_panel_ic_multi, IC_METHODS
    from core.ic_significance import batch_test_factors
    from core.factor_cache import get_cache

    method = body.get("method", "newey_west")
    try:
        alpha = float(body.get("alpha", 0.05))
        max_funds = int(body.get("max_funds", 100))
        forward_days = int(body.get("forward_days", 20))
    except (ValueError, TypeError):
        return _error("alpha/max_funds/forward_days must be numeric", 400)

    requested = body.get("factor_names") or []

    # 优先读缓存
    cache = get_cache()
    cached_panels = cache.get_all()
    using_cache = bool(cached_panels) and not cache.is_stale()

    # 缓存诊断（前端可展示）
    cache_reason = "ok"
    if not cached_panels:
        cache_reason = "缓存为空，需要先构建（运行 /api/factor_cache/build_missing）"
    elif cache.is_stale():
        import time
        age_h = (time.time() - cache._built_at) / 3600 if cache._built_at else 0
        cache_reason = f"缓存已过期（{age_h:.0f}小时前构建）"

    if using_cache:
        all_panels_raw = cached_panels
        direction_map = {
            fn: cache._meta.get(fn, {}).get("direction", 1)
            for fn in all_panels_raw
        }
    else:
        # 实时计算（慢）
        from core.ic_engine import build_nav_factor_panels, build_monthly_dates
        from core.factor_utils import load_nav_data
        nav_data = load_nav_data(min_len=60, max_funds=max_funds)
        if len(nav_data) < 10:
            return _error(f"insufficient funds: {len(nav_data)}", 400)
        nav_data, _, _, _ = _resolve_factor_nav_inputs(nav_data)
        if len(nav_data) < 10:
            return _error(f"insufficient resolved funds: {len(nav_data)}", 400)
        nav_wide, basis_by_code, nav_exclusions = _factor_nav_wide(nav_data)
        monthly_dates = build_monthly_dates(nav_wide, min_nav=252)
        all_panels_raw, direction_map = build_nav_factor_panels(nav_data, monthly_dates)

    # 过滤 requested
    if requested:
        all_panels_raw = {k: v for k, v in all_panels_raw.items() if k in requested}
    if not all_panels_raw:
        return _error("no factors found", 400)

    # 构建 NAV 宽表（IC 计算需要）
    if not using_cache:
        pass  # nav_wide 已构建
    else:
        from core.factor_utils import load_nav_data as _load_nav
        nav_data2 = _load_nav(min_len=60, max_funds=max_funds)
        nav_data2, _, _, _ = _resolve_factor_nav_inputs(nav_data2)
        if len(nav_data2) < 10:
            return _error(f"insufficient resolved funds: {len(nav_data2)}", 400)
        nav_wide, basis_by_code, nav_exclusions = _factor_nav_wide(nav_data2)

    # 缓存格式: {factor: {date_str: {code: val}}}
    # compute_panel_ic_multi 需要: {factor: {Timestamp: {code: val}}}
    all_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {}
    for fname, panel in all_panels_raw.items():
        converted: dict[pd.Timestamp, dict[str, float]] = {}
        for dt_str, funds in panel.items():
            try:
                converted[pd.Timestamp(dt_str)] = funds
            except Exception:
                continue
        if converted:
            all_panels[fname] = converted

    # 计算 per-period IC + walk-forward
    from core.ic_engine import compute_walkforward_from_series
    factor_ics: dict[str, list[float]] = {}
    factor_stats: dict[str, dict] = {}
    method_key = method if method in IC_METHODS else "spearman"

    for fname, panels in all_panels.items():
        direction = direction_map.get(fname, 1)
        result = compute_panel_ic_multi(
            panels, nav_wide, direction, forward_days,
            return_series=True,
        )
        entry = result.get(method_key)
        if not entry or not entry.get("ic_series"):
            continue

        factor_ics[fname] = entry["ic_series"]
        factor_stats[fname] = {
            "mean_ic": entry["mean_ic"],
            "ic_std": entry.get("ic_std"),
            "icir": entry["icir"],
            "icir_status": entry.get("icir_status"),
            "positive_pct": entry["positive_pct"],
            "n_periods": entry["n_periods"],
            "n_total": entry.get("n_total"),
            "n_valid": entry.get("n_valid"),
            "n_invalid": entry.get("n_invalid"),
            "invalid_reason_counts": entry.get("invalid_reason_counts", {}),
            "direction": direction,
        }

        # walk-forward — 复用带 evaluation_date 的 IC observations，不压缩日期
        wf = compute_walkforward_from_series(
            entry.get("ic_observations", entry["ic_series"]), min_train=24
        )
        if wf.get("valid") and wf.get("strict_oos"):
            factor_stats[fname].update({
                "wf_ic": wf["oos_ic"],
                "wf_icir": wf["oos_icir"],
                "wf_is_ic": wf["is_ic"],
                "wf_is_icir": wf["is_icir"],
                "wf_decay": wf["oos_decay"],
                "wf_windows": wf["n_windows"],
            })
        factor_stats[fname]["wf_status"] = wf.get("status")
        factor_stats[fname]["wf_strict_oos"] = bool(wf.get("strict_oos", False))

    if not factor_ics:
        return _error("no valid IC series computed", 400)

    try:
        results = batch_test_factors(factor_ics, method=method, alpha=alpha)
    except Exception as e:
        log.exception("batch_ic_significance failed")
        return _error(f"significance test failed: {e}", 500)

    for fname in results:
        if fname in factor_stats:
            results[fname].update(factor_stats[fname])

    return {
        "ok": True,
        "method": method,
        "alpha": alpha,
        "n_factors": len(results),
        "using_cache": using_cache,
        "cache_reason": cache_reason,
        "nav_basis_by_code": basis_by_code,
        "nav_exclusion_reasons": nav_exclusions,
        "gate_snapshot": nav_wide.attrs.get("gate_snapshot", {}),
        "research_only": True,
        "production_allowed": False,
        "results": results,
    }


# ── IC 检验 + 因子库同步 ────────────────────────────────────────────────────

_IC_STATUS_FILE = DATA / "factor" / "ic" / "ic_test_status.json"


def _load_ic_status() -> dict:
    return _read_json(_IC_STATUS_FILE)


def _save_ic_status(status: dict) -> None:
    _IC_STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
    _IC_STATUS_FILE.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")


@app.get("/api/ic/factors")
def api_ic_factors():
    """因子库全部因子 + IC检验状态（pass/fail/untested）。"""
    from core.factor_registry import factor_to_dict

    registry = _api_factor_registry()
    status = _load_ic_status()

    factors = {}
    for name, fdef in registry.items():
        entry = factor_to_dict(fdef)
        entry["proposal_source"] = entry.get("proposal_origin", "")
        entry["candidate_stage"] = entry.get("candidate_stage", "")
        entry["formal_selection_eligible"] = bool(entry.get("selection_eligible", False))
        entry["ic_status"] = "untested"
        s = status.get(name)
        if s:
            entry["ic_status"] = s.get("verdict", "untested")
            entry["ic_test_mean_ic"] = s.get("mean_ic")
            entry["ic_test_t_stat"] = s.get("t_stat")
            entry["ic_test_p_value"] = s.get("p_value")
            entry["ic_test_adjusted_p"] = s.get("adjusted_p")
            entry["ic_test_fdr_significant"] = s.get("fdr_significant")
            entry["ic_test_n_periods"] = s.get("n_periods")
            entry["ic_tested_at"] = s.get("tested_at")
        factors[name] = entry

    counts = {"pass": 0, "fail": 0, "untested": 0}
    for e in factors.values():
        counts[e["ic_status"]] = counts.get(e["ic_status"], 0) + 1

    return {
        "schema_version": 1,
        "count": len(factors),
        "status_counts": counts,
        "factors": factors,
    }


@app.post("/api/ic/test")
async def api_ic_test(body: dict):
    """对因子库中指定因子运行 IC 显著性检验（异步任务，WebSocket 推送进度）。

    body: {
        "factor_names": ["sharpe", "calmar", ...],  // 空=全部
        "method": "newey_west",   // optional
        "alpha": 0.10,            // optional
        "max_funds": 100,         // optional
        "forward_days": 20        // optional
    }
    """
    method = body.get("method", "newey_west")
    alpha = body.get("alpha", 0.10)
    max_funds = body.get("max_funds", 100)
    forward_days = body.get("forward_days", 20)
    factor_names = body.get("factor_names") or []

    args = []
    if factor_names:
        args.extend(["--factors", ",".join(factor_names)])
    args.extend(["--method", str(method), "--alpha", str(alpha),
                 "--max-funds", str(max_funds), "--forward-days", str(forward_days)])

    try:
        tid = await start_task("ic_test", args)
    except TaskBlockedError as exc:
        return _formal_gate_blocked_response("ic_test", exc.decision)
    return {"ok": True, "task_id": tid, "msg": "IC检验已启动，通过 WebSocket /ws/task 订阅进度"}


@app.get("/api/ic/test_results")
def api_ic_test_results():
    """加载 IC 检验结果（从 ic_test_status.json）。"""
    status = _load_ic_status()
    if not status:
        return {"ok": True, "results": {}}
    # 转为 renderIcTestResults 期望的格式
    results = {}
    for fname, s in status.items():
        results[fname] = {
            "verdict": s.get("verdict", "fail"),
            "mean_ic": s.get("mean_ic", 0),
            "t_stat": s.get("t_stat", 0),
            "p_value": s.get("p_value", 1),
            "adjusted_p": s.get("adjusted_p", 1),
            "fdr_significant": s.get("fdr_significant", False),
            "n_periods": s.get("n_periods", 0),
        }
    return {"ok": True, "results": results}


# ── 因子评价（alphalens风格） ─────────────────────────────────────────────────


def _load_eval_data(max_funds: int = 0):
    """加载缓存面板 + NAV宽表（因子评价共用）。"""
    from core.factor_cache import get_cache
    from core.factor_utils import load_nav_data as _load_nav

    cache = get_cache()
    cached = cache.get_all()
    using_cache = bool(cached) and not cache.is_stale()

    direction_map: dict[str, int] = {}
    all_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {}

    if using_cache:
        for fname, panel in cached.items():
            converted: dict[pd.Timestamp, dict[str, float]] = {}
            for dt_str, funds in panel.items():
                try:
                    converted[pd.Timestamp(dt_str)] = funds
                except Exception:
                    continue
            if converted:
                all_panels[fname] = converted
            direction_map[fname] = cache._meta.get(fname, {}).get("direction", 1)
    else:
        from core.ic_engine import build_nav_factor_panels, build_monthly_dates
        nav_data = _load_nav(min_len=60, max_funds=max_funds)
        if len(nav_data) < 10:
            return None, None, None, False
        nav_data, _, _, _ = _resolve_factor_nav_inputs(nav_data)
        if len(nav_data) < 10:
            return None, None, None, False
        nav_wide, basis_by_code, nav_exclusions = _factor_nav_wide(nav_data)
        monthly_dates = build_monthly_dates(nav_wide, min_nav=252)
        all_panels, direction_map = build_nav_factor_panels(nav_data, monthly_dates)

    nav_data2 = _load_nav(min_len=60, max_funds=max_funds)
    nav_data2, _, _, _ = _resolve_factor_nav_inputs(nav_data2)
    if len(nav_data2) < 10:
        return None, None, None, False
    nav_wide, basis_by_code, nav_exclusions = _factor_nav_wide(nav_data2)
    nav_wide.attrs["nav_basis_by_code"] = basis_by_code
    nav_wide.attrs["nav_exclusion_reasons"] = nav_exclusions

    return all_panels, nav_wide, direction_map, using_cache


def _factor_eval_metadata(nav_wide: pd.DataFrame) -> dict[str, object]:
    return _nav_contract_metadata(nav_wide)


def _load_groupby():
    """加载基金分组。"""
    path = DATA / "historical" / "funds_universe.csv"
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path)
        df["code6"] = df["code"].astype(str).str.zfill(6)
        return df.set_index("code6")["type"]
    except Exception:
        return None


@app.post("/api/ic/multi_period")
def api_ic_multi_period(body: dict):
    """多期前瞻IC（1D/5D/20D）。

    body: {"factor_names": [...], "periods": [1,5,20], "max_funds": 0}
    """
    from core.ic_engine import compute_panel_ic_multi_period

    factor_names = body.get("factor_names") or []
    periods = body.get("periods") or [1, 5, 20]
    max_funds = body.get("max_funds", 0)

    all_panels, nav_wide, direction_map, using_cache = _load_eval_data(max_funds)
    if all_panels is None:
        return _error("insufficient data", 400)

    if factor_names:
        all_panels = {k: v for k, v in all_panels.items() if k in factor_names}
    if not all_panels:
        return _error("no factors found", 400)

    results: dict = {}
    for fname, panels in all_panels.items():
        direction = direction_map.get(fname, 1)
        r = compute_panel_ic_multi_period(panels, nav_wide, direction, periods)
        if r:
            results[fname] = r

    return _with_legacy_route_fields(
        {
            "ok": True,
            "periods": periods,
            "n_factors": len(results),
            "using_cache": using_cache,
            **_factor_eval_metadata(nav_wide),
            "results": results,
        },
        route="/api/ic/multi_period",
        successor="WS factor_eval + GET /api/ic/eval_results",
        disposition="keep_secondary",
        reason="Frontend primary path is factor_eval task; REST remains debug dual.",
    )


@app.post("/api/ic/quantile")
def api_ic_quantile(body: dict):
    """分位收益分析（Q1-Q5 + 多空收益 + 单调性）。

    body: {"factor_names": [...], "forward_days": 20, "quantiles": 5, "max_funds": 0}
    """
    from core.ic_engine import compute_quantile_returns

    factor_names = body.get("factor_names") or []
    forward_days = body.get("forward_days", 20)
    quantiles = body.get("quantiles", 5)
    max_funds = body.get("max_funds", 0)

    all_panels, nav_wide, direction_map, using_cache = _load_eval_data(max_funds)
    if all_panels is None:
        return _error("insufficient data", 400)

    if factor_names:
        all_panels = {k: v for k, v in all_panels.items() if k in factor_names}
    if not all_panels:
        return _error("no factors found", 400)

    results: dict = {}
    for fname, panels in all_panels.items():
        direction = direction_map.get(fname, 1)
        r = compute_quantile_returns(panels, nav_wide, direction, forward_days, quantiles)
        if r:
            results[fname] = r

    return _with_legacy_route_fields(
        {
            "ok": True,
            "forward_days": forward_days,
            "quantiles": quantiles,
            "n_factors": len(results),
            "using_cache": using_cache,
            **_factor_eval_metadata(nav_wide),
            "results": results,
        },
        route="/api/ic/quantile",
        successor="WS factor_eval + GET /api/ic/eval_results",
        disposition="keep_secondary",
        reason="Frontend primary path is factor_eval task; REST remains debug dual.",
    )


@app.post("/api/ic/group")
def api_ic_group(body: dict):
    """分组IC（按基金类型）。

    body: {"factor_names": [...], "forward_days": 20, "max_funds": 0}
    """
    from core.ic_engine import compute_group_ic

    factor_names = body.get("factor_names") or []
    forward_days = body.get("forward_days", 20)
    max_funds = body.get("max_funds", 0)

    all_panels, nav_wide, direction_map, using_cache = _load_eval_data(max_funds)
    if all_panels is None:
        return _error("insufficient data", 400)

    groupby = _load_groupby()
    if groupby is None:
        return _error("funds_universe.csv not found", 400)

    if factor_names:
        all_panels = {k: v for k, v in all_panels.items() if k in factor_names}
    if not all_panels:
        return _error("no factors found", 400)

    results: dict = {}
    for fname, panels in all_panels.items():
        direction = direction_map.get(fname, 1)
        r = compute_group_ic(panels, nav_wide, groupby, direction, forward_days)
        if r:
            results[fname] = r

    return _with_legacy_route_fields(
        {
            "ok": True,
            "forward_days": forward_days,
            "n_factors": len(results),
            "groups": sorted(groupby.dropna().unique().tolist()),
            "using_cache": using_cache,
            **_factor_eval_metadata(nav_wide),
            "results": results,
        },
        route="/api/ic/group",
        successor="WS factor_eval + GET /api/ic/eval_results",
        disposition="keep_secondary",
        reason="Frontend primary path is factor_eval task; REST remains debug dual.",
    )


@app.post("/api/ic/full_eval")
def api_ic_full_eval(body: dict):
    """综合因子评价（IC + 多期IC + 分位收益 + 分组IC）。

    body: {"factor_names": [...], "periods": [1,5,20], "quantiles": 5, "max_funds": 0}
    """
    from core.ic_engine import compute_factor_eval

    factor_names = body.get("factor_names") or []
    periods = body.get("periods") or [1, 5, 20]
    quantiles = body.get("quantiles", 5)
    max_funds = body.get("max_funds", 0)

    all_panels, nav_wide, direction_map, using_cache = _load_eval_data(max_funds)
    if all_panels is None:
        return _error("insufficient data", 400)

    groupby = _load_groupby()

    if factor_names:
        all_panels = {k: v for k, v in all_panels.items() if k in factor_names}
    if not all_panels:
        return _error("no factors found", 400)

    results: dict = {}
    for fname, panels in all_panels.items():
        direction = direction_map.get(fname, 1)
        r = compute_factor_eval(
            panels, nav_wide, direction,
            groupby=groupby, periods=periods, quantiles=quantiles,
        )
        results[fname] = r

    return _with_legacy_route_fields(
        {
            "ok": True,
            "periods": periods,
            "quantiles": quantiles,
            "n_factors": len(results),
            "groups": sorted(groupby.dropna().unique().tolist()) if groupby is not None else [],
            "using_cache": using_cache,
            **_factor_eval_metadata(nav_wide),
            "results": results,
        },
        route="/api/ic/full_eval",
        successor="WS factor_eval + GET /api/ic/eval_results",
        disposition="keep_secondary",
        reason="Frontend primary path is factor_eval task; REST remains debug dual.",
    )


@app.get("/api/ic/eval_results")
def api_ic_eval_results():
    """加载因子评价结果（从 factor_eval_status.json）。"""
    path = DATA / "factor" / "ic" / "factor_eval_status.json"
    data = _read_json(path)
    if not data:
        return {"ok": True, "results": {}}
    return {"ok": True, **data}


@app.get("/api/daily_fetch/meta")
def api_daily_fetch_meta():
    """每日抓取框架元数据：profile、step、默认执行顺序。"""
    return {
        "profiles": [
            {"name": name, "steps": list(steps)}
            for name, steps in PROFILE_STEPS.items()
        ],
        "steps": [
            {
                "id": step.step_id,
                "desc": step.desc,
                "group": step.group,
                "timeout": step.timeout,
            }
            for step in STEP_REGISTRY.values()
        ],
    }


@app.get("/api/daily_fetch/status")
def api_daily_fetch_status(
    date: str | None = Query(default=None),
    runs_limit: int = Query(default=5, ge=0, le=50),
):
    """每日抓取状态：当日关键因子文件、数值快照、最近运行摘要。"""
    if date is None:
        date = dt_date.today().isoformat()
    try:
        dt_date.fromisoformat(date)
    except ValueError:
        return _error("invalid date format, use YYYY-MM-DD", 400)

    files = {
        "policy": DATA / "factor" / "daily" / f"{date}.json",
        "report_heat": DATA / "factor" / "daily" / "report_heat" / f"{date}.json",
        "sector_density": DATA / "factor" / "daily" / "sector_density" / f"{date}.json",
        "report_momentum": DATA / "factor" / "daily" / "report_momentum" / f"{date}.json",
        "market": DATA / "factor" / "daily" / "market" / f"{date}.json",
    }
    outputs = [
        {
            "name": name,
            "exists": path.exists(),
            "path": str(path.relative_to(_ROOT)),
            "mtime": path.stat().st_mtime if path.exists() else None,
        }
        for name, path in files.items()
    ]
    return {
        "date": date,
        "snapshot": load_factor_snapshot(date),
        "outputs": outputs,
        "latest_runs": _latest_daily_fetch_runs(runs_limit),
    }


@app.get("/api/daily_fetch/runs")
def api_daily_fetch_runs(limit: int = Query(default=20, ge=1, le=100)):
    """每日抓取运行历史摘要。"""
    runs = _latest_daily_fetch_runs(limit)
    return {"count": len(runs), "items": runs}


@app.get("/api/daily_fetch/runs/{run_id}")
def api_daily_fetch_run_detail(run_id: str):
    """每日抓取单次运行详情。run_id 为 /api/daily_fetch/runs 返回的 id。"""
    if not _safe_segment(run_id):
        return _error("invalid run id", 400)
    path = DATA / "fetch_runs" / f"{run_id}.json"
    if not path.exists():
        return _error(f"run not found: {run_id}")
    data = _read_json(path)
    data["id"] = run_id
    data["file"] = path.name
    return data


@app.post("/api/daily_fetch/start")
async def api_daily_fetch_start(body: dict[str, Any]):
    """启动每日抓取任务，进度通过现有 WebSocket /ws/task 推送。"""
    try:
        args = _daily_fetch_start_args(body)
        signal_args = _daily_signal_start_args(body) if body.get("run_signal") else []
    except (TypeError, ValueError) as exc:
        return _error(str(exc), 400)

    task_name = "daily_pipeline" if body.get("run_signal") else "daily_fetch"
    try:
        task_id = await start_task(task_name, args + signal_args)
    except TaskBlockedError as exc:
        # Both daily_fetch (mixed ops+mine) and daily_pipeline (run_signal=true) are restricted.
        return _formal_gate_blocked_response(task_name, exc.decision)
    return {
        "ok": True,
        "task_id": task_id,
        "task_name": task_name,
        "args": args + signal_args,
        "ws": "/ws/task",
    }


@app.get("/api/a_share_market_state/latest")
def api_a_share_market_state_latest():
    """最新 A 股市场状态旁路展示；只读，不作为交易信号。"""
    latest = _latest_a_share_market_state_file()
    if latest is None:
        return _empty_a_share_market_state()

    payload = _read_json(latest)
    if not payload:
        result = _empty_a_share_market_state()
        result["note"] = f"无法读取最新 A 股旁路状态文件：{_relative_path(latest)}。"
        return result
    return _format_a_share_market_state(payload, latest)


@app.get("/api/research/a_share_market_state_gp")
def api_research_a_share_market_state_gp():
    """A 股 market_state GP/GA 研究结论；只读 guardrail。"""
    report, report_path = _load_a_share_gp_report()
    acceptance = report.get("acceptance") if isinstance(report.get("acceptance"), dict) else {}
    reason = str(acceptance.get("reason") or report.get("reason") or "no_gp_rule")
    return {
        "status": "failed",
        "reason": reason,
        "production_allowed": False,
        "shadow_mode_allowed": False,
        "ga_allowed_now": False,
        "best_loose_rule": report.get("best_loose_rule") or report.get("best_rule") or _A_SHARE_GP_LOOSE_RULE,
        "cash_cushion_risk": True,
        "summary_text": "GP/GA 研究未通过样本外和收紧口径验证；当前不允许进入生产或 shadow mode。",
        "report_path": _relative_path(report_path) if report_path else None,
    }


@app.get("/api/tfr/daily_observation")
def api_tfr_daily_observation(record: int = Query(default=0, ge=0, le=1)):
    """靶向因子今日观察；只读 research-only route card，不作为交易信号。"""
    observation = _build_tfr_daily_observation()
    if record:
        try:
            observation.update(_write_tfr_observation_snapshot(observation))
        except OSError as exc:
            observation["recorded"] = False
            observation["snapshot_error"] = str(exc)
            observation["warnings"] = _dedupe_warnings(
                list(observation.get("warnings") or []) + [f"TFR 观察历史写入失败：{exc}"]
            )
    return observation


@app.get("/api/tfr/daily_observation/history")
def api_tfr_daily_observation_history(limit: int = Query(default=30, ge=1, le=365)):
    """靶向因子观察历史；只读 research-only snapshots，不作为交易信号。"""
    return _read_tfr_observation_history(limit)


@app.get("/api/daily_signal/simple")
def api_daily_signal_simple():
    """懒人版每日总信号；只读既有 signals-only 输出，A 股状态仅旁路展示。"""
    today = dt_date.today()
    names = _cached("fund_names", lambda: _read_json(DATA / "fund_names.json"))
    actionable_funds: list[dict[str, Any]] = []
    warnings = ["信号基于最新可得净值下的信号，不是盘中实时数据"]
    has_issue = False
    severe_issue = False

    targets = _actionable_daily_targets(names)
    actionable_codes = {str(target["code"]) for target in targets}
    for target in targets:
        fund, fund_warnings, fund_issue, fund_severe = _simple_fund_signal(target, names, RESULTS_DIR, today)
        actionable_funds.append(fund)
        warnings.extend(fund_warnings)
        has_issue = has_issue or fund_issue
        severe_issue = severe_issue or fund_severe

    watchlist_funds = _watchlist_funds(names, actionable_codes)
    a_share_context, a_share_warning = _simple_a_share_context()
    warnings.append(a_share_warning)
    gp_context = _simple_gp_research_context()
    warnings.append("GP/GA 验证未通过，不作为交易信号")

    valid_funds = [
        fund for fund in actionable_funds
        if fund.get("available") and fund.get("buy_amount") is not None
    ]
    if not actionable_funds:
        signal = "no_action"
    elif not valid_funds:
        signal = "unavailable"
    elif severe_issue:
        signal = "unavailable"
    elif has_issue:
        signal = "cautious"
    elif all((_float_value(fund.get("buy_amount")) or 0.0) <= 0 for fund in valid_funds):
        signal = "hold"
    else:
        signal = "execute"

    signal_text = {
        "execute": "今日按计划执行",
        "cautious": "谨慎执行",
        "hold": "暂无需要执行的基金操作",
        "unavailable": "暂无有效信号",
        "no_action": "暂无需要执行的基金操作",
    }[signal]

    return {
        "available": signal != "unavailable",
        "date": today.isoformat(),
        "signal": signal,
        "signal_text": signal_text,
        "scope": "configured_or_held_funds",
        "actionable_funds": actionable_funds,
        "watchlist_funds": watchlist_funds,
        "funds": actionable_funds,
        "warnings": _dedupe_warnings(warnings),
        "context": {
            "a_share_market_state": a_share_context,
            "gp_research": gp_context,
        },
    }


@app.get("/api/daily_signals")
def api_daily_signals():
    """Legacy daily outputs exposed as diagnostics, never as executable signals."""
    results_dir = RESULTS_DIR
    if not results_dir.exists():
        return {"count": 0, "items": []}
    items: list[dict] = []
    for p in sorted(results_dir.glob("*_today_buy_amount.csv")):
        try:
            with open(p, encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    code = _normalize_fund_code(row.get("fund_code") or p.name)
                    if code not in CONTRACT_FUND_CODES:
                        continue
                    diagnostic = dict(row)
                    diagnostic["fund_code"] = code
                    diagnostic["diagnostic_buy_amount"] = (
                        row.get("buy_amount")
                        or row.get("primary_buy_amount")
                        or row.get("recommended_amount")
                    )
                    diagnostic["diagnostic_action"] = row.get("action")
                    diagnostic["buy_amount"] = 0
                    diagnostic["action"] = "unavailable"
                    diagnostic["actionable"] = False
                    diagnostic["signal_source"] = "legacy_diagnostic"
                    items.append(diagnostic)
        except Exception:
            log.warning("failed to read %s", p.name)
    # fund_names
    names = _cached("fund_names", lambda: _read_json(DATA / "fund_names.json"))
    for it in items:
        it["fund_name"] = names.get(it.get("fund_code", ""), "")
    return {"count": len(items), "items": items}


@app.get("/api/daily_backtest/{code}")
def api_daily_backtest(code: str):
    """指定基金的每日回测历史（NAV+评分+持仓+买卖）。"""
    if not _safe_segment(code):
        return _error("invalid code", 400)
    results_dir = _ROOT / "results"
    if not results_dir.exists():
        return _error("results dir not found")
    # 匹配 *_daily_backtest.csv（文件名含基金代码）
    matches = sorted(results_dir.glob(f"*{code}*_daily_backtest.csv"))
    if not matches:
        return _error(f"no daily_backtest for {code}")
    path = matches[-1]  # 取最新的
    rows: list[dict] = []
    try:
        with open(path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                rows.append(row)
    except Exception:
        log.exception("failed to read %s", path.name)
        return _error(f"read error: {path.name}", 500)
    names = _cached("fund_names", lambda: _read_json(DATA / "fund_names.json"))
    return {"code": code, "fund_name": names.get(code, ""), "count": len(rows), "data": rows}


@app.get("/api/trades")
def api_trades():
    """交易记录（trading/trades.csv）。"""
    path = _ROOT / "results" / "trading" / "trades.csv"
    if not path.exists():
        return {"count": 0, "items": []}
    rows: list[dict] = []
    try:
        with open(path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                rows.append(row)
    except Exception:
        log.exception("failed to read trades.csv")
        return _error("read error", 500)
    names = _cached("fund_names", lambda: _read_json(DATA / "fund_names.json"))
    for r in rows:
        r["fund_name"] = names.get(r.get("code", ""), "")
    return {"count": len(rows), "items": rows}


@app.get("/api/portfolio_nav")
def api_portfolio_nav():
    """组合净值曲线（trading/daily_nav.csv）。"""
    path = _ROOT / "results" / "trading" / "daily_nav.csv"
    if not path.exists():
        return {"count": 0, "data": []}
    rows: list[dict] = []
    try:
        with open(path, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                rows.append(row)
    except Exception:
        log.exception("failed to read daily_nav.csv")
        return _error("read error", 500)
    return {"count": len(rows), "data": rows}


@app.get("/api/daily_factor/{date}")
def api_daily_factor(date: str):
    """指定日期的因子数据（政策/热度/行业）。"""
    # date format: YYYY-MM-DD — allow digits and hyphens only
    if not re.match(r'^\d{4}-\d{2}-\d{2}$', date):
        return _error("invalid date format, use YYYY-MM-DD", 400)
    p = DATA / "factor" / "daily" / f"{date}.json"
    if not p.exists():
        return _error(f"no data for {date}")
    return _read_json(p)


@app.get("/api/daily_factor_range")
def api_daily_factor_range(
    start: str = Query(default="2026-01-01"),
    end: str = Query(default="2026-07-02"),
):
    """日期范围内的政策总分趋势。"""
    try:
        s = dt_date.fromisoformat(start)
        e = dt_date.fromisoformat(end)
    except ValueError:
        return _error("invalid date format, use YYYY-MM-DD", 400)
    if s > e:
        return _error("start must be <= end", 400)
    if (e - s).days > 3650:
        return _error("range too large, max 3650 days", 400)

    daily_dir = DATA / "factor" / "daily"
    result: list[dict] = []
    d = s
    while d <= e:
        p = daily_dir / f"{d.isoformat()}.json"
        if p.exists():
            obj = _read_json(p)
            if obj:
                result.append({
                    "date": obj.get("date", d.isoformat()),
                    "policy_total_score": obj.get("policy_total_score"),
                    "policy_composite_score": obj.get("policy_composite_score"),
                    "item_count": obj.get("item_count"),
                })
        d += timedelta(days=1)
    return {"count": len(result), "data": result}


@app.get("/api/policy/sector_trend")
def api_policy_sector_trend(days: int = Query(default=180, ge=7, le=3650)):
    """按行业拆分的每日政策得分趋势（堆叠面积图用）。"""
    return _cached(f"sector_trend_{days}", lambda: _build_sector_trend(days))


def _build_sector_trend(days: int) -> dict:
    end = dt_date.today()
    start = end - timedelta(days=days)
    daily_dir = DATA / "factor" / "daily"

    # {date: {sector: score}}
    raw: dict[str, dict[str, float]] = {}
    sector_set: set[str] = set()

    d = start
    while d <= end:
        p = daily_dir / f"{d.isoformat()}.json"
        if p.exists():
            obj = _read_json(p)
            items = obj.get("policy_items", obj.get("items", []))
            if items:
                dt_str = obj.get("date", d.isoformat())
                scores: dict[str, float] = {}
                for it in items:
                    cls = it.get("classification")
                    if cls and cls != "confirmed_real":
                        continue
                    direction = -1.0 if it.get("direction") == "negative" else 1.0
                    score = direction * it.get("adjusted_score", 0)
                    for sec in it.get("sectors", []):
                        scores[sec] = scores.get(sec, 0) + score
                        sector_set.add(sec)
                if scores:
                    raw[dt_str] = scores
        d += timedelta(days=1)

    dates = sorted(raw.keys())
    # 只保留出现过 N 次以上的行业，过滤噪声；数据少时降低阈值
    sector_freq: dict[str, int] = {}
    for scores in raw.values():
        for sec in scores:
            sector_freq[sec] = sector_freq.get(sec, 0) + 1
    min_freq = max(1, min(5, len(dates) // 3))
    sectors = sorted(s for s, c in sector_freq.items() if c >= min_freq)

    # 构建 series
    series_map: dict[str, list[float]] = {sec: [] for sec in sectors}
    for dt in dates:
        scores = raw.get(dt, {})
        for sec in sectors:
            series_map[sec].append(round(scores.get(sec, 0), 2))

    return {"dates": dates, "sectors": sectors, "series": series_map}


@app.get("/api/policy/heatmap")
def api_policy_heatmap(days: int = Query(default=180, ge=7, le=3650)):
    """行业信号热力图：按日期×行业聚合 sector_density。"""
    end = dt_date.today()
    start = end - timedelta(days=days)
    sd_dir = DATA / "factor" / "daily" / "sector_density"
    if not sd_dir.exists():
        return {"dates": [], "sectors": [], "matrix": []}

    dates: list[str] = []
    sector_set: set[str] = set()
    # {date: {sector: density_score}}
    raw: dict[str, dict[str, float]] = {}

    d = start
    while d <= end:
        p = sd_dir / f"{d.isoformat()}.json"
        if p.exists():
            obj = _read_json(p)
            sectors_list = obj.get("sectors", [])
            if sectors_list:
                dt_str = obj.get("date", d.isoformat())
                dates.append(dt_str)
                raw[dt_str] = {}
                for item in sectors_list:
                    sec = item.get("sector", "")
                    if not sec:
                        continue
                    sector_set.add(sec)
                    rc = item.get("report_count", 0)
                    br = item.get("bull_ratio", 0.5)
                    raw[dt_str][sec] = round(rc * br, 2)
        d += timedelta(days=1)

    sectors = sorted(sector_set)
    # 降采样：最多 120 列
    if len(dates) > 120:
        step = len(dates) // 120
        dates = dates[::step]

    matrix: list[list] = []
    for di, dt in enumerate(dates):
        for si, sec in enumerate(sectors):
            val = raw.get(dt, {}).get(sec, 0)
            if val > 0:
                matrix.append([di, si, val])

    return {"dates": dates, "sectors": sectors, "matrix": matrix}


@app.get("/api/policy/report_sentiment")
def api_report_sentiment(days: int = Query(default=180, ge=7, le=3650)):
    """研报情绪趋势：按行业聚合 sentiment 均值 + 研报数量。"""
    return _cached(f"report_sentiment_{days}", lambda: _build_report_sentiment(days))


def _build_report_sentiment(days: int) -> dict:
    end = dt_date.today()
    start = end - timedelta(days=days)
    sd_dir = DATA / "factor" / "daily" / "sector_density"
    if not sd_dir.exists():
        return {"dates": [], "sectors": [], "series": {}, "counts": {}}

    # 从 sector_density 读取 bull_ratio 作为情绪代理
    raw: dict[str, dict[str, list[float]]] = {}
    raw_counts: dict[str, dict[str, int]] = {}
    sector_set: set[str] = set()

    d = start
    while d <= end:
        p = sd_dir / f"{d.isoformat()}.json"
        if p.exists():
            obj = _read_json(p)
            sectors_list = obj.get("sectors", [])
            if sectors_list:
                dt_str = obj.get("date", d.isoformat())
                bucket: dict[str, list[float]] = {}
                cbucket: dict[str, int] = {}
                for item in sectors_list:
                    sec = item.get("sector", "")
                    if not sec:
                        continue
                    br = item.get("bull_ratio", 0.5)
                    rc = item.get("report_count", 0)
                    bucket.setdefault(sec, []).append(br)
                    cbucket[sec] = cbucket.get(sec, 0) + rc
                    sector_set.add(sec)
                if bucket:
                    raw[dt_str] = bucket
                    raw_counts[dt_str] = cbucket
        d += timedelta(days=1)

    dates = sorted(raw.keys())
    if not dates:
        return {"dates": [], "sectors": [], "series": {}, "counts": {}}

    # 只保留出现 >= 3 天的行业
    sector_freq: dict[str, int] = {}
    for bucket in raw.values():
        for sec in bucket:
            sector_freq[sec] = sector_freq.get(sec, 0) + 1
    min_freq = max(1, min(3, len(dates) // 5))
    sectors = sorted(s for s, c in sector_freq.items() if c >= min_freq)

    series: dict[str, list[float]] = {sec: [] for sec in sectors}
    counts: dict[str, list[int]] = {sec: [] for sec in sectors}
    for dt in dates:
        bucket = raw.get(dt, {})
        cbucket = raw_counts.get(dt, {})
        for sec in sectors:
            vals = bucket.get(sec, [])
            series[sec].append(round(sum(vals) / len(vals), 2) if vals else 0)
            counts[sec].append(cbucket.get(sec, 0))

    return {"dates": dates, "sectors": sectors, "series": series, "counts": counts}


# ponytail: 基金等权NAV缓存，10分钟过期
_fund_avg_cache: dict[str, object] = {"ts": 0, "data": None, "navs": None}
# ponytail: NAV原始数据也缓存，避免 sector_analysis 每次重读全部CSV

def _load_fund_avg_nav(start_date: str = "") -> tuple[dict[str, float], dict[str, dict[str, float]]]:
    """加载基金等权均值NAV，缓存10分钟。可按起始日期过滤减少内存。"""
    import time
    now = time.time()
    cache_key = start_date or "all"
    if _fund_avg_cache["data"] and now - _fund_avg_cache["ts"] < 600 and _fund_avg_cache.get("key") == cache_key:
        return _fund_avg_cache["data"], _fund_avg_cache["navs"]

    nav_dir = DATA / "historical" / "nav"
    fund_navs: dict[str, dict[str, float]] = {}
    if nav_dir.exists():
        for fp in nav_dir.glob("*.csv"):
            try:
                with open(fp, encoding="utf-8-sig") as f:
                    rows = {}
                    for row in csv.DictReader(f):
                        dt = row.get("date", "")
                        if start_date and dt < start_date:
                            continue
                        nv = float(row.get("nav", 0))
                        if nv > 0:
                            rows[dt] = nv
                    if rows:
                        fund_navs[fp.stem] = rows
            except Exception:
                continue

    # 等权均值
    all_dates = sorted(set().union(*(d.keys() for d in fund_navs.values()))) if fund_navs else []
    avg_nav: dict[str, float] = {}
    for dt in all_dates:
        vals = [fund_navs[c][dt] for c in fund_navs if dt in fund_navs[c]]
        if vals:
            avg_nav[dt] = sum(vals) / len(vals)

    _fund_avg_cache["ts"] = now
    _fund_avg_cache["data"] = avg_nav
    _fund_avg_cache["navs"] = fund_navs
    _fund_avg_cache["key"] = cache_key
    return avg_nav, fund_navs


def _load_index_close(name: str, fname: str) -> dict[str, float]:
    """读取指数收盘价序列。"""
    fp = DATA / "raw" / "market" / "index" / fname
    if not fp.exists():
        return {}
    closes: dict[str, float] = {}
    try:
        with open(fp, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                dt = row.get("date", "")
                cl = float(row.get("close", 0))
                if cl > 0:
                    closes[dt] = cl
    except Exception:
        pass
    return closes


def _cum_from_base(price_map: dict[str, float], base_date: str) -> list[dict]:
    """从 base_date 起算累计收益率%，只返回 >= base_date 的数据。"""
    if not price_map:
        return []
    # 找到 >= base_date 的最早可用日期作为基准
    sorted_dates = sorted(d for d in price_map if d >= base_date)
    if not sorted_dates:
        return []
    actual_base = sorted_dates[0]
    base = price_map[actual_base]
    return [{"date": dt, "ret": round((price_map[dt] / base - 1) * 100, 2)}
            for dt in sorted_dates]


@app.get("/api/policy/sector_analysis")
def api_policy_sector_analysis(
    sector: str = Query(..., min_length=1),
    days: int = Query(default=180, ge=7, le=3650),
):
    """行业信号 vs 基金收益 vs 指数收益 对比。"""
    if not _SAFE_UNICODE.match(sector):
        return _error("invalid sector", 400)

    try:
        end = dt_date.today()
        start = end - timedelta(days=days)
        start_str = start.isoformat()

        # ① 行业信号密度序列
        sector_signal: dict[str, float] = {}
        d = start
        sd_dir = DATA / "factor" / "daily" / "sector_density"
        while d <= end:
            p = sd_dir / f"{d.isoformat()}.json"
            if p.exists():
                obj = _read_json(p)
                for item in obj.get("sectors", []):
                    if item.get("sector") == sector:
                        rc = item.get("report_count", 0)
                        br = item.get("bull_ratio", 0.5)
                        sector_signal[d.isoformat()] = round(rc * br, 2)
                        break
            d += timedelta(days=1)
        log.info("[sector_analysis] sector=%s signal_days=%d", sector, len(sector_signal))

        # ② 基金等权均值 NAV（缓存）
        avg_nav, _fund_navs_raw = _load_fund_avg_nav(start_str)
        log.info("[sector_analysis] fund_navs=%d avg_dates=%d", len(_fund_navs_raw), len(avg_nav))

        # ②b 行业基金均值 NAV（按行业名称子串匹配基金名称）
        _sector_clean = sector.replace("Ⅱ", "").replace("Ⅲ", "").strip()
        _SECTOR_FUND_ALIASES: dict[str, tuple[str, ...]] = {
            "IT服务": ("信息技术", "IT", "计算机"),
            "软件开发": ("软件",),
            "计算机设备": ("计算机", "信息技术"),
            "化学制品": ("化工", "化学"),
            "光伏设备": ("光伏", "太阳能"),
            "电池": ("电池", "锂电"),
            "白酒": ("白酒", "酒"),
            "医疗器械": ("医疗", "器械"),
            "半导体": ("半导体", "芯片"),
            "汽车零部件": ("汽车零部件", "汽车"),
            "保险": ("保险",),
            "证券": ("证券", "券商"),
            "银行": ("银行",),
            "通用设备": ("设备", "机械"),
        }
        _aliases = _SECTOR_FUND_ALIASES.get(_sector_clean, (_sector_clean,))
        fund_names_map = _cached("fund_names", lambda: _read_json(DATA / "fund_names.json"))
        sector_fund_navs: dict[str, dict[str, float]] = {}
        for code, rows in _fund_navs_raw.items():
            fname = fund_names_map.get(code, code)
            if any(a in fname for a in _aliases):
                sector_fund_navs[code] = rows

        sector_avg_nav: dict[str, float] = {}
        if sector_fund_navs:
            sec_dates = sorted(set().union(*(d.keys() for d in sector_fund_navs.values())))
            for dt in sec_dates:
                vals = [sector_fund_navs[c][dt] for c in sector_fund_navs if dt in sector_fund_navs[c]]
                if vals:
                    sector_avg_nav[dt] = sum(vals) / len(vals)
        log.info("[sector_analysis] clean=%s aliases=%s matched_funds=%d avg_dates=%d",
                 _sector_clean, _aliases, len(sector_fund_navs), len(sector_avg_nav))

        # ③ 指数序列
        index_files = {
            "沪深300": "sh000300.csv",
            "上证指数": "sh000001.csv",
            "深证成指": "sz399001.csv",
            "创业板指": "sz399006.csv",
        }
        index_data = {name: _load_index_close(name, fname) for name, fname in index_files.items()}

        # ④ 公共起始日期
        common_dates = set(avg_nav.keys())
        for name, closes in index_data.items():
            common_dates &= set(closes.keys())
        common_start = min(common_dates) if common_dates else start_str
        log.info("[sector_analysis] common_start=%s", common_start)

        # 累计收益
        fund_cum = _cum_from_base(avg_nav, common_start)
        sector_fund_cum = _cum_from_base(sector_avg_nav, common_start) if sector_avg_nav else []
        index_series = {name: _cum_from_base(closes, common_start) for name, closes in index_data.items()}
        log.info("[sector_analysis] fund_cum=%d sector_fund_cum=%d", len(fund_cum), len(sector_fund_cum))

        return {
            "sector": sector,
            "sector_signal": [{"date": k, "value": v} for k, v in sorted(sector_signal.items())],
            "fund_avg_return": fund_cum,
            "sector_fund_avg_return": sector_fund_cum,
            "sector_fund_count": len(sector_fund_navs),
            "index_returns": index_series,
        }
    except Exception:
        log.exception("[sector_analysis] FAILED sector=%s days=%d", sector, days)
        return _error("sector_analysis failed", 500)


@app.get("/api/policy/llm_scores")
def api_policy_llm_scores(days: int = Query(default=90, ge=7, le=3650)):
    """LLM评分分布：按日期聚合 fundamental_llm 的评分。"""
    end = dt_date.today()
    start = end - timedelta(days=days)
    llm_dir = DATA / "factor" / "daily" / "fundamental_llm"

    result: list[dict] = []
    d = start
    while d <= end:
        p = llm_dir / f"{d.isoformat()}.json"
        if p.exists():
            obj = _read_json(p)
            items = obj.get("items", [])
            if items:
                scores = [it.get("llm_score", 0) for it in items]
                dist: dict[int, int] = {}
                for s in scores:
                    dist[int(s)] = dist.get(int(s), 0) + 1
                result.append({
                    "date": obj.get("date", d.isoformat()),
                    "item_count": len(items),
                    "mean_score": round(sum(scores) / len(scores), 2) if scores else 0,
                    "distribution": dist,
                    "positive": sum(1 for s in scores if s > 0),
                    "negative": sum(1 for s in scores if s < 0),
                    "neutral": sum(1 for s in scores if s == 0),
                })
        d += timedelta(days=1)

    # 汇总分布
    total_dist: dict[int, int] = {}
    for r in result:
        for k, v in r["distribution"].items():
            total_dist[k] = total_dist.get(k, 0) + v

    return {"count": len(result), "data": result, "total_distribution": total_dist}


@app.get("/api/policy/events")
def api_policy_events(days: int = Query(default=180, ge=7, le=3650)):
    """政策事件时间线：从 daily factor items 提取重要事件。"""
    end = dt_date.today()
    start = end - timedelta(days=days)
    daily_dir = DATA / "factor" / "daily"
    sd_dir = daily_dir / "sector_density"

    events: list[dict] = []
    d = start
    while d <= end:
        dt_str = d.isoformat()
        # 读当天 sector_density，找信号最强的行业
        sd_sectors: list[str] = []
        sd_p = sd_dir / f"{dt_str}.json"
        if sd_p.exists():
            sd_obj = _read_json(sd_p)
            sorted_sd = sorted(
                [(s.get("sector", ""), s.get("report_count", 0) * s.get("bull_ratio", 0.5))
                 for s in sd_obj.get("sectors", [])],
                key=lambda x: -x[1]
            )[:3]
            sd_sectors = [s[0] for s in sorted_sd]

        p = daily_dir / f"{dt_str}.json"
        if p.exists():
            obj = _read_json(p)
            for item in obj.get("items", []):
                score = item.get("adjusted_score", 0)
                if abs(score) >= 2.0:
                    events.append({
                        "date": dt_str,
                        "title": item.get("title", "")[:80],
                        "score": score,
                        "direction": item.get("direction", "neutral"),
                        "sectors": sd_sectors if sd_sectors else item.get("sectors", []),
                        "source": item.get("source", ""),
                    })
        d += timedelta(days=1)

    return {"count": len(events), "events": events}


@app.get("/api/policy/batch")
def api_policy_batch(days: int = Query(default=180, ge=7, le=3650)):
    """批量返回所有政策数据，减少请求数。"""
    return _cached(f"policy_batch_{days}", lambda: _build_policy_batch(days))


def _build_policy_batch(days: int) -> dict:
    end = dt_date.today()
    start = end - timedelta(days=days)
    daily_dir = DATA / "factor" / "daily"
    sd_dir = daily_dir / "sector_density"

    # 1. 行业信号热力图
    heatmap_dates: list[str] = []
    sector_set: set[str] = set()
    heatmap_raw: dict[str, dict[str, float]] = {}

    # 2. 研报情绪
    sentiment_raw: dict[str, dict[str, list[float]]] = {}
    count_raw: dict[str, dict[str, int]] = {}

    # 3. 事件
    events: list[dict] = []

    # 4. 行业趋势
    trend_raw: dict[str, dict[str, float]] = {}

    d = start
    while d <= end:
        dt_str = d.isoformat()

        # 读 sector_density
        p_sd = sd_dir / f"{dt_str}.json"
        if p_sd.exists():
            obj = _read_json(p_sd)
            sectors_list = obj.get("sectors", [])
            if sectors_list:
                heatmap_dates.append(dt_str)
                heatmap_raw[dt_str] = {}
                sent_bucket: dict[str, list[float]] = {}
                cnt_bucket: dict[str, int] = {}
                for item in sectors_list:
                    sec = item.get("sector", "")
                    if not sec:
                        continue
                    sector_set.add(sec)
                    rc = item.get("report_count", 0)
                    br = item.get("bull_ratio", 0.5)
                    heatmap_raw[dt_str][sec] = round(rc * br, 2)
                    sent_bucket.setdefault(sec, []).append(br)
                    cnt_bucket[sec] = cnt_bucket.get(sec, 0) + rc
                sentiment_raw[dt_str] = sent_bucket
                count_raw[dt_str] = cnt_bucket

        # 读 daily（事件 + 行业趋势）
        p_daily = daily_dir / f"{dt_str}.json"
        if p_daily.exists():
            obj = _read_json(p_daily)
            for item in obj.get("items", []):
                score = item.get("adjusted_score", 0)
                if abs(score) >= 2.0:
                    # 用当天 sector_density 信号最强的行业替代 item 自带的 sectors
                    sd_sectors = sorted(
                        heatmap_raw.get(dt_str, {}).items(),
                        key=lambda kv: -kv[1]
                    )[:3]
                    events.append({
                        "date": dt_str,
                        "title": item.get("title", "")[:80],
                        "score": score,
                        "direction": item.get("direction", "neutral"),
                        "sectors": [s[0] for s in sd_sectors] if sd_sectors else item.get("sectors", []),
                        "source": item.get("source", ""),
                    })
                cls = item.get("classification")
                if cls and cls != "confirmed_real":
                    continue
                direction = -1.0 if item.get("direction") == "negative" else 1.0
                sc = direction * item.get("adjusted_score", 0)
                for sec in item.get("sectors", []):
                    trend_raw.setdefault(dt_str, {})[sec] = trend_raw.get(dt_str, {}).get(sec, 0) + sc

        d += timedelta(days=1)

    # 构建热力图矩阵 — 只保留 top 40 行业
    sector_totals: dict[str, float] = {}
    for bucket in heatmap_raw.values():
        for sec, val in bucket.items():
            sector_totals[sec] = sector_totals.get(sec, 0) + val
    top_sectors = sorted(sector_totals, key=lambda s: -sector_totals[s])[:40]
    sectors = sorted(top_sectors)

    heatmap_dates_down = heatmap_dates
    if len(heatmap_dates_down) > 120:
        step = len(heatmap_dates_down) // 120
        heatmap_dates_down = heatmap_dates_down[::step]

    matrix: list[list] = []
    for di, dt in enumerate(heatmap_dates_down):
        for si, sec in enumerate(sectors):
            val = heatmap_raw.get(dt, {}).get(sec, 0)
            if val > 0:
                matrix.append([di, si, val])

    # 构建研报情绪 series — 只保留 top 15 行业
    sector_freq: dict[str, int] = {}
    for bucket in sentiment_raw.values():
        for sec in bucket:
            sector_freq[sec] = sector_freq.get(sec, 0) + 1
    sent_sectors = sorted(sector_freq, key=lambda s: -sector_freq[s])[:15]

    # 研报情绪：7日滚动均值平滑（原值是 0/1 二值太丑）
    sent_raw_series: dict[str, list[float]] = {sec: [] for sec in sent_sectors}
    cnt_series: dict[str, list[int]] = {sec: [] for sec in sent_sectors}
    for dt in heatmap_dates:
        bucket = sentiment_raw.get(dt, {})
        cbucket = count_raw.get(dt, {})
        for sec in sent_sectors:
            vals = bucket.get(sec, [])
            sent_raw_series[sec].append(sum(vals) / len(vals) if vals else 0)
            cnt_series[sec].append(cbucket.get(sec, 0))

    WIN = 7
    sent_series: dict[str, list[float]] = {}
    for sec in sent_sectors:
        raw = sent_raw_series[sec]
        smoothed = []
        for i in range(len(raw)):
            start = max(0, i - WIN + 1)
            smoothed.append(round(sum(raw[start:i + 1]) / (i - start + 1), 3))
        sent_series[sec] = smoothed

    # 构建行业趋势 series — 只保留 top 15
    trend_dates = sorted(trend_raw.keys())
    trend_sector_totals: dict[str, float] = {}
    for scores in trend_raw.values():
        for sec, val in scores.items():
            trend_sector_totals[sec] = trend_sector_totals.get(sec, 0) + abs(val)
    trend_sectors = sorted(trend_sector_totals, key=lambda s: -trend_sector_totals[s])[:15]

    trend_series: dict[str, list[float]] = {sec: [] for sec in trend_sectors}
    for dt in trend_dates:
        scores = trend_raw.get(dt, {})
        for sec in trend_sectors:
            trend_series[sec].append(round(scores.get(sec, 0), 2))

    return {
        "heatmap": {"dates": heatmap_dates_down, "sectors": sectors, "matrix": matrix},
        "sentiment": {"dates": heatmap_dates, "sectors": sent_sectors, "series": sent_series, "counts": cnt_series},
        "events": {"count": len(events), "events": events},
        "trend": {"dates": trend_dates, "sectors": trend_sectors, "series": trend_series},
    }


def _nav_file_contract_metadata(path: Path, code: str) -> dict[str, Any]:
    """Read persisted NAV contract metadata without classifying CSV columns."""
    candidates = (
        path.with_suffix(path.suffix + ".metadata.json"),
        path.with_suffix(".metadata.json"),
    )
    payload: dict[str, Any] = {}
    for metadata_path in candidates:
        if not metadata_path.exists():
            continue
        try:
            raw = _read_json(metadata_path)
        except Exception:
            raw = {}
        if isinstance(raw, dict):
            payload = raw
            break

    if not payload:
        manifest_path = _ROOT / "docs" / "nav_historical_manifest.csv"
        if manifest_path.exists() and path.resolve() == (_ROOT / "data" / "historical" / "nav" / f"{code}.csv").resolve():
            try:
                with open(manifest_path, encoding="utf-8", newline="") as handle:
                    for row in csv.DictReader(handle):
                        if str(row.get("code") or "").strip() == code:
                            payload = dict(row)
                            break
            except (OSError, csv.Error):
                payload = {}

    resolution = dict(payload.get("nav_resolution") or {})
    source = dict(payload.get("source_metadata") or {})
    basis = (
        payload.get("return_basis")
        or source.get("return_basis")
        or resolution.get("return_basis")
        or payload.get("nav_basis_used")
    )
    if basis not in (None, ""):
        source["return_basis"] = basis
    source.setdefault("source_id", payload.get("source_id"))
    source.setdefault("source_version", payload.get("source_version"))
    if not source.get("source_id") and payload.get("path"):
        source["source_id"] = f"nav_manifest:{payload['path']}"
    if not source.get("source_version"):
        source["source_version"] = payload.get("sha256") or payload.get("generated_from_commit")
    gate = payload.get("gate_snapshot") or resolution.get("gate_snapshot")
    return {
        "return_nav_selection": {"return_basis": basis} if basis not in (None, "") else {},
        "source_metadata": {key: value for key, value in source.items() if value not in (None, "")},
        "gate_snapshot": dict(gate) if isinstance(gate, dict) else _research_gate_snapshot(),
    }


def _load_policy_nav_inputs(
    nav_dir: Path,
    fund_code: str,
) -> tuple[dict[str, pd.DataFrame], dict[str, str]]:
    paths = [nav_dir / f"{fund_code}.csv"] if fund_code else sorted(nav_dir.glob("*.csv"))
    frames: dict[str, pd.DataFrame] = {}
    exclusions: dict[str, str] = {}
    for path in paths:
        code = path.stem
        if not path.exists():
            exclusions[code] = "missing_nav_file"
            continue
        try:
            frame = pd.read_csv(path)
        except Exception as exc:
            exclusions[code] = f"nav_read_error: {exc}"
            continue
        frame.attrs.update(_nav_file_contract_metadata(path, code))
        frames[code] = frame
    return frames, exclusions


@app.get("/api/policy/nav_correlation")
def api_policy_nav_correlation(
    fund_code: str = Query(default=""),
    days: int = Query(default=365, ge=30, le=1825),
):
    """政策信号与NAV相关性。fund_code 为空时取全部基金均值。"""
    if fund_code and not _safe_segment(fund_code):
        return _error("invalid fund_code", 400)

    end = dt_date.today()
    start = end - timedelta(days=days)
    daily_dir = DATA / "factor" / "daily"

    # 政策分数序列
    policy_series: list[dict] = []
    d = start
    while d <= end:
        p = daily_dir / f"{d.isoformat()}.json"
        if p.exists():
            obj = _read_json(p)
            ts = obj.get("policy_total_score")
            cs = obj.get("policy_composite_score")
            if ts is not None:
                policy_series.append({
                    "date": d.isoformat(),
                    "total_score": ts,
                    "composite_score": cs or 0,
                })
        d += timedelta(days=1)

    if not policy_series:
        return {
            "policy": [],
            "nav": [],
            "correlation": None,
            **_nav_contract_metadata(None),
        }

    # NAV 序列必须由 core.metrics resolver 按显式合同选择。
    nav_dir = DATA / "historical" / "nav"
    if fund_code and not nav_dir.exists():
        return _error(f"NAV not found: {fund_code}")
    if fund_code and not (nav_dir / f"{fund_code}.csv").exists():
        return _error(f"NAV not found: {fund_code}")
    nav_data, load_exclusions = _load_policy_nav_inputs(nav_dir, fund_code)
    _, series_by_code, basis_by_code, resolve_exclusions = _resolve_factor_nav_inputs(
        nav_data,
        purpose="signal_research",
    )
    exclusions = {**load_exclusions, **resolve_exclusions}
    gate_snapshots = [
        dict(frame.attrs["gate_snapshot"])
        for code, frame in nav_data.items()
        if code in series_by_code and isinstance(frame.attrs.get("gate_snapshot"), dict)
    ]
    gate_snapshot = gate_snapshots[0] if gate_snapshots else None

    nav_series: pd.Series | None = None
    if fund_code:
        nav_series = series_by_code.get(fund_code)
    elif len(set(basis_by_code.values())) > 1:
        exclusions["aggregate"] = "mixed_nav_basis"
    elif series_by_code:
        nav_wide = pd.DataFrame(series_by_code).sort_index()
        nav_series = nav_wide.mean(axis=1, skipna=True)

    nav_map = {}
    if nav_series is not None:
        nav_map = {
            pd.Timestamp(index).strftime("%Y-%m-%d"): float(value)
            for index, value in nav_series.items()
            if np.isfinite(float(value)) and float(value) > 0
        }

    # 对齐日期
    aligned: list[dict] = []
    for ps in policy_series:
        dt = ps["date"]
        nv = nav_map.get(dt)
        if nv is not None:
            aligned.append({**ps, "nav": nv})

    # 计算相关系数
    corr = None
    if len(aligned) >= 10:
        scores = [a["total_score"] for a in aligned]
        navs = [a["nav"] for a in aligned]
        try:
            from scipy.stats import spearmanr
            corr_val, p_val = spearmanr(scores, navs)
            corr = {"spearman": round(float(corr_val), 4), "p_value": round(float(p_val), 4)}
        except Exception:
            pass

    return {
        "fund_code": fund_code or "(均值)",
        "count": len(aligned),
        "data": aligned,
        "correlation": corr,
        **_nav_contract_metadata(
            basis_by_code=basis_by_code,
            exclusions=exclusions,
            gate_snapshot=gate_snapshot,
        ),
    }


# ── 政策因子补全 ──────────────────────────────────────────────────────────────


def _get_trading_days(start: dt_date, end: dt_date) -> list[dt_date]:
    """获取交易日列表。优先从指数CSV读取，fallback到weekday。"""
    idx_dir = DATA / "raw" / "market" / "index"
    for f in idx_dir.glob("*.csv"):
        try:
            df = pd.read_csv(f, usecols=["date"])
            days = sorted(
                dt_date.fromisoformat(str(d)[:10])
                for d in pd.to_datetime(df["date"]).dt.date
                if start <= d <= end
            )
            if days:
                return days
        except Exception:
            continue
    # fallback: weekday only
    days = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


@app.get("/api/policy/missing_dates")
def api_policy_missing_dates():
    """扫描因子缺失日期（排除周末/节假日）。"""
    daily_dir = DATA / "factor" / "daily"
    existing: set[str] = set()
    if daily_dir.exists():
        for f in daily_dir.glob("*.json"):
            if f.stem != "dynamic_pool":
                existing.add(f.stem)

    end = dt_date.today()
    start = end - timedelta(days=90)
    trading_days = _get_trading_days(start, end)

    missing = [d.isoformat() for d in trading_days if d.isoformat() not in existing]
    covered = len(trading_days) - len(missing)
    today_filled = end.isoformat() in existing

    return {
        "today_filled": today_filled,
        "missing": missing[-30:],  # 最多返回30条
        "total_trading_days": len(trading_days),
        "covered": covered,
        "coverage_pct": round(covered / max(len(trading_days), 1) * 100, 1),
    }


@app.post("/api/policy/backfill_today")
async def api_policy_backfill_today():
    """补全今日政策因子数据。调用 news_fetch + policy_mine。"""
    import asyncio

    blocked = _formal_gate_response("policy_backfill")
    if blocked is not None:
        return blocked

    today = dt_date.today()
    daily_dir = DATA / "factor" / "daily"
    out_path = daily_dir / f"{today.isoformat()}.json"

    if out_path.exists():
        return {"ok": True, "msg": f"今日数据已存在: {today}", "skipped": True}

    if today.weekday() >= 5:
        return {"ok": False, "msg": f"今日是周末 ({today}), 跳过"}

    def _run():
        from tools.news_fetch import run_daily as _run_daily
        from tools.policy_mine import run_daily_policy as _run_policy
        _run_daily()
        _run_policy()
        return out_path.exists()

    loop = asyncio.get_event_loop()
    try:
        success = await loop.run_in_executor(None, _run)
    except Exception as e:
        log.error("补全失败: %s", e)
        return _error(f"补全失败: {e}")

    if success:
        return {"ok": True, "msg": f"今日数据已补全: {today}"}
    return {"ok": False, "msg": "补全完成但未生成文件，请检查日志"}


# ── 策略对比 ──────────────────────────────────────────────────────────────────


@app.get("/api/research/backtests")
def api_research_backtests():
    """列出现有回测产物；只读，不触发回测引擎。"""
    items = [
        _backtest_result_item(result_id, path)
        for result_id, path in _backtest_result_paths().items()
        if path.is_file()
    ]
    return {
        "status": "available" if items else "unavailable",
        "availability": "available" if items else "unavailable",
        "research_only": True,
        "gate_unlock": False,
        "optimization_allowed": False,
        "shadow_allowed": False,
        "production_allowed": False,
        "source_approval_status": "not_approved",
        "gate_snapshot": _research_gate_snapshot(),
        "config": {},
        "summary": {"count": len(items)},
        "count": len(items),
        "items": items,
    }


@app.get("/api/research/backtests/{result_id}")
def api_research_backtest_result(
    result_id: str,
    limit: int = Query(default=1000, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
):
    """读取已生成回测产物；CSV 按行分页，绝不运行回测。"""
    if not _safe_segment(result_id):
        return _error("invalid backtest result id", 400)
    path = _backtest_result_paths().get(result_id)
    if path is None or not path.is_file():
        return _error("backtest result not found")
    try:
        rows, total, raw_payload = _read_backtest_result_rows(
            path, limit=limit, offset=offset
        )
    except (OSError, UnicodeDecodeError, ValueError, csv.Error):
        log.exception("failed to read backtest result %s", result_id)
        return _error("backtest result is malformed", 500)

    if raw_payload is not None:
        raw_rows = next(
            (
                raw_payload[key]
                for key in ("months", "periods", "data", "results")
                if isinstance(raw_payload.get(key), list)
            ),
            [],
        )
        total = len(raw_rows)
        rows = raw_rows[offset : offset + limit]
        source_payload = raw_payload
    else:
        source_payload = {}
    guard = _research_api_guard(source_payload)
    return {
        **guard,
        "availability": "available",
        "artifact_type": "BACKTEST_RESULT_ARTIFACT",
        "result_id": result_id,
        "source": _backtest_result_item(result_id, path),
        "config": source_payload.get("config", {}),
        "summary": {
            **(
                source_payload.get("summary", {})
                if isinstance(source_payload.get("summary"), dict)
                else {}
            ),
            "row_count": total,
            "offset": offset,
            "returned_count": len(rows),
        },
        "data": rows,
        "folds": source_payload.get("folds") or [],
        "months": rows,
        "equity": source_payload.get("equity") or [],
        "trades": source_payload.get("trades") or [],
        "result": source_payload if raw_payload is not None else None,
    }


@app.post("/api/backtest/compare")
def api_backtest_compare(body: dict):
    """策略对比：因子驱动 vs 评分驱动。

    body: {
        "fund_code": "000001",               // required
        "start": "2025-01-01",               // optional
        "end": "2026-06-30",                 // optional
        "initial_cash": 100000,              // optional
        "strategy_a": { ...因子驱动参数 },    // optional
        "strategy_b": { ...评分驱动参数 }     // optional
    }
    """
    fund_code = body.get("fund_code", "")
    if not fund_code:
        return _error("fund_code is required", 400)
    blocked = _formal_gate_response("backtest_compare")
    if blocked is not None:
        return blocked

    start = body.get("start", "2025-01-01")
    end = body.get("end", "2026-06-30")
    initial_cash = float(body.get("initial_cash", 100000))

    sa = body.get("strategy_a", {})
    sb = body.get("strategy_b", {})

    try:
        from core.trading.engine import run_trading, run_t_trading

        # A: 因子驱动
        factor_weights = sa.get("factor_weights", {
            "sharpe": 0.25, "calmar": 0.20, "ann_ret": 0.15,
            "consistency": 0.15, "max_dd": -0.15, "volatility": -0.10,
        })
        results_a = run_trading(
            fund_codes=[fund_code],
            factor_weights=factor_weights,
            date_range=(start, end),
            config=__import__("core.trading.executor", fromlist=["TradingConfig"]).TradingConfig(
                base_buy_amount=float(sa.get("base_buy_amount", 10000)),
                take_profit_pct=float(sa.get("take_profit_pct", 0.20)),
                stop_loss_pct=float(sa.get("stop_loss_pct", -0.10)),
            ),
            initial_cash=initial_cash,
        )

        # B: 评分驱动 (做T)
        results_b = run_t_trading(
            fund_codes=[fund_code],
            date_range=(start, end),
            initial_cash=initial_cash,
            base_buy_amount=float(sb.get("base_buy_amount", 10.0)),
            t_buy_score=float(sb.get("t_buy_score", 35.0)),
            t_sell_score=float(sb.get("t_sell_score", 65.0)),
            stop_loss_pct=float(sb.get("stop_loss_pct", -0.12)),
            take_profit_pct=float(sb.get("take_profit_pct", 0.08)),
            sell_pct=float(sb.get("sell_pct", 0.30)),
        )

        guard_metadata = {
            "backtest_credibility": "blocked",
            "source_approval_status": "not_approved",
            "gate_unlock": False,
            "production_allowed": False,
            "research_only": True,
        }

        def _extract(results):
            if not results:
                return {"dates": [], "nav": [], "trades": [], "metrics": {**guard_metadata}, **guard_metadata}
            dates = [r.date for r in results]
            nav = [r.portfolio_value for r in results]
            trades = []
            for r in results:
                for t in r.trades:
                    trades.append({
                        "date": t.date, "code": t.code, "action": t.action,
                        "amount": round(t.amount, 2), "shares": round(t.shares, 4),
                        "nav": round(t.nav, 6), "reason": t.reason,
                    })
            # 指标
            import numpy as np
            daily_rets = [r.daily_return for r in results]
            arr = np.array(daily_rets)
            total_ret = nav[-1] / nav[0] - 1 if nav[0] > 0 else 0.0
            sharpe = float(np.mean(arr) / max(np.std(arr), 1e-8) * (252 ** 0.5))
            peak = np.maximum.accumulate(nav)
            dd = (np.array(nav) - peak) / peak
            max_dd = float(dd.min())
            return {
                "dates": dates, "nav": nav, "trades": trades,
                "metrics": {
                    "total_return": round(total_ret, 4),
                    "sharpe": round(sharpe, 2),
                    "max_drawdown": round(max_dd, 4),
                    "trade_count": len(trades),
                    "final_value": round(nav[-1], 2) if nav else 0,
                    **guard_metadata,
                },
                **guard_metadata,
            }

        return {
            "fund_code": fund_code,
            "date_range": [start, end],
            "strategy_a": {**_extract(results_a), "name": "因子驱动"},
            "strategy_b": {**_extract(results_b), "name": "评分驱动(做T)"},
            **guard_metadata,
        }

    except Exception as e:
        log.exception("backtest compare failed")
        return _error(f"compare failed: {e}", 500)


@app.post("/api/backtest/run")
def api_backtest_run(body: dict):
    """单基金单策略回测。

    body: {
        "fund_code": "050025",
        "start": "2025-01-01",
        "end": "2026-06-30",
        "initial_cash": 100000,
        "strategy": "factor",          // "factor" | "score"
        "factor_weights": {...},       // optional, for "factor" strategy
        "base_buy_amount": 10000,
        "take_profit_pct": 0.20,
        "stop_loss_pct": -0.10
    }
    """
    fund_code = body.get("fund_code", "")
    if not fund_code:
        return _error("fund_code is required", 400)
    blocked = _formal_gate_response("backtest_run")
    if blocked is not None:
        return blocked

    start = body.get("start", "2025-01-01")
    end = body.get("end", "2026-06-30")
    initial_cash = float(body.get("initial_cash", 100000))
    strategy = body.get("strategy", "factor")

    try:
        from core.trading.engine import run_trading, run_t_trading

        if strategy == "score":
            results = run_t_trading(
                fund_codes=[fund_code],
                date_range=(start, end),
                initial_cash=initial_cash,
                base_buy_amount=float(body.get("base_buy_amount", 10.0)),
                t_buy_score=float(body.get("t_buy_score", 35.0)),
                t_sell_score=float(body.get("t_sell_score", 65.0)),
                stop_loss_pct=float(body.get("stop_loss_pct", -0.12)),
                take_profit_pct=float(body.get("take_profit_pct", 0.08)),
                sell_pct=float(body.get("sell_pct", 0.30)),
            )
        else:
            # 支持 factors+weights 数组格式（前端因子选择器用）
            factors = body.get("factors", [])
            weights = body.get("weights", [])
            if factors and weights and len(factors) == len(weights):
                factor_weights = {f: float(w) for f, w in zip(factors, weights)}
            else:
                factor_weights = body.get("factor_weights", {
                    "sharpe": 0.25, "calmar": 0.20, "ann_ret": 0.15,
                    "consistency": 0.15, "max_dd": -0.15, "volatility": -0.10,
                })
            results = run_trading(
                fund_codes=[fund_code],
                factor_weights=factor_weights,
                date_range=(start, end),
                config=__import__("core.trading.executor", fromlist=["TradingConfig"]).TradingConfig(
                    base_buy_amount=float(body.get("base_buy_amount", 10000)),
                    take_profit_pct=float(body.get("take_profit_pct", 0.20)),
                    stop_loss_pct=float(body.get("stop_loss_pct", -0.10)),
                ),
                initial_cash=initial_cash,
            )

        if not results:
            return _error("回测无结果", 400)

        dates = [r.date for r in results]
        nav = [r.portfolio_value for r in results]
        trades = []
        for r in results:
            for t in r.trades:
                trades.append({
                    "date": t.date, "code": t.code, "action": t.action,
                    "amount": round(t.amount, 2), "shares": round(t.shares, 4),
                    "nav": round(t.nav, 6), "reason": t.reason,
                })

        daily_rets = [r.daily_return for r in results]
        arr = np.array(daily_rets)
        total_ret = nav[-1] / nav[0] - 1 if nav[0] > 0 else 0.0
        sharpe = float(np.mean(arr) / max(np.std(arr), 1e-8) * (252 ** 0.5))
        peak = np.maximum.accumulate(nav)
        dd = (np.array(nav) - peak) / peak
        max_dd = float(dd.min())
        n_days = len(nav)
        ann_ret = (1 + total_ret) ** (252 / max(n_days, 1)) - 1 if n_days > 1 else 0.0

        guard_metadata = {
            "backtest_credibility": "blocked",
            "source_approval_status": "not_approved",
            "gate_unlock": False,
            "production_allowed": False,
            "research_only": True,
        }

        return {
            "fund_code": fund_code,
            "strategy": strategy,
            "date_range": [start, end],
            "dates": dates, "nav": nav, "trades": trades,
            "metrics": {
                "total_return": round(total_ret, 4),
                "annual_return": round(ann_ret, 4),
                "sharpe": round(sharpe, 2),
                "max_drawdown": round(max_dd, 4),
                "trade_count": len(trades),
                "final_value": round(nav[-1], 2) if nav else 0,
                "n_days": n_days,
                **guard_metadata,
            },
            **guard_metadata,
        }

    except Exception as e:
        log.exception("backtest run failed")
        return _error(f"backtest failed: {e}", 500)


@app.post("/api/backtest/unified")
def api_backtest_unified(body: dict):
    """统一回测框架（core/backtest/）。

    body: {
        "mode": "pipeline",          // pipeline | selection | policy_pool | factor_ic
        "start": "2025-12-31",
        "end": "2026-06-30",
        "top_k": 5,
        "cost_bps": 20,
        "min_confidence": 0.0,
        "factor_weights": {...}      // 仅 factor_ic 模式
    }
    """
    mode = body.get("mode", "pipeline")
    if mode not in ("pipeline", "selection", "policy_pool", "factor_ic"):
        return _error(f"invalid mode: {mode}", 400)
    blocked = _formal_gate_response("backtest_unified")
    if blocked is not None:
        return blocked

    start = body.get("start", "2025-12-31")
    end = body.get("end", "2026-06-30")
    try:
        top_k = int(body.get("top_k", 5))
        cost_bps = float(body.get("cost_bps", 20))
        min_confidence = float(body.get("min_confidence", 0.0))
    except (ValueError, TypeError):
        return _error("top_k/cost_bps/min_confidence must be numeric", 400)

    try:
        from core.backtest import (
            BacktestConfig, BacktestData, run_backtest,
            apply_regime, score_factors, score_quality,
            select_by_sector, select_universe,
        )

        if mode == "factor_ic":
            fw = body.get("factor_weights") or {
                "recovery_speed": 1.70, "tail_ratio": 1.24, "skewness": 1.04,
                "gain_loss_ratio": 0.91, "max_dd_duration": 0.90, "mom_12m": 0.89,
                "ann_ret": 0.84, "consistency": 0.82, "calmar": 0.78, "sortino": 0.77,
            }
            config = BacktestConfig(
                name="ICIR因子选基", date_range=(start, end), top_k=top_k,
                cost_bps=cost_bps, select_fn=select_universe,
                score_fn=score_factors, position_fn=apply_regime,
                score_kwargs={"factor_weights": fw},
            )
        elif mode == "selection":
            config = BacktestConfig(
                name="纯选基", date_range=(start, end), top_k=top_k,
                cost_bps=cost_bps, select_fn=select_universe,
                score_fn=score_quality, position_fn=apply_regime,
            )
        else:
            # pipeline / policy_pool
            config = BacktestConfig(
                name="红利因子" if mode == "pipeline" else "政策池",
                date_range=(start, end), top_k=top_k, cost_bps=cost_bps,
                min_confidence=min_confidence, select_fn=select_by_sector,
                score_fn=score_quality, position_fn=apply_regime,
            )

        data = BacktestData.load(config.date_range, config.min_confidence)
        results = run_backtest(config, data)

        guard_defaults = {
            "backtest_credibility": "blocked",
            "source_approval_status": "not_approved",
            "gate_unlock": False,
            "production_allowed": False,
            "research_only": True,
        }
        basis_count_keys = {
            "return_basis": "return_basis_counts",
            "nav_basis_used": "nav_basis_used_counts",
            "degraded_reason": "degraded_reason_counts",
        }

        def _metadata(result):
            metadata = getattr(result, "metadata", {})
            return metadata if isinstance(metadata, dict) else {}

        def _guard_value(result, key):
            default = guard_defaults[key]
            value = getattr(result, key, None)
            if value is None:
                value = _metadata(result).get(key)
            if isinstance(default, bool):
                return value if isinstance(value, bool) else default
            return str(value) if value not in (None, "") else default

        def _guard_payload(result):
            return {key: _guard_value(result, key) for key in guard_defaults}

        def _basis_payload(result):
            metadata = _metadata(result)
            payload = {
                key: metadata.get(key) or metadata.get(count_key) or {}
                for key, count_key in basis_count_keys.items()
            }
            for key in (
                "selected_fund_nav_basis",
                "return_basis_by_code",
                "nav_basis_used_by_code",
                "degraded_reason_by_code",
            ):
                if key in metadata:
                    payload[key] = metadata[key]
            return payload

        def _merge_basis_counts(key):
            count_key = basis_count_keys[key]
            merged = {}
            for result in results:
                metadata = _metadata(result)
                value = metadata.get(count_key) or metadata.get(key)
                if isinstance(value, dict):
                    for label, count in value.items():
                        if label in (None, ""):
                            continue
                        try:
                            merged[str(label)] = merged.get(str(label), 0) + int(count)
                        except (TypeError, ValueError):
                            merged[str(label)] = merged.get(str(label), 0) + 1
                elif value not in (None, ""):
                    merged[str(value)] = merged.get(str(value), 0) + 1
            return merged

        def _summary_guard_payload():
            month_states = [_guard_payload(result) for result in results]

            def _text_summary(key):
                default = guard_defaults[key]
                values = {state[key] for state in month_states if state[key] not in (None, "")}
                if default in values:
                    return default
                return ", ".join(sorted(str(value) for value in values)) if values else default

            return {
                "backtest_credibility": _text_summary("backtest_credibility"),
                "source_approval_status": _text_summary("source_approval_status"),
                "gate_unlock": all(state["gate_unlock"] is True for state in month_states) if month_states else False,
                "production_allowed": all(state["production_allowed"] is True for state in month_states) if month_states else False,
                "research_only": any(state["research_only"] is True for state in month_states) if month_states else True,
                "return_basis": _merge_basis_counts("return_basis"),
                "nav_basis_used": _merge_basis_counts("nav_basis_used"),
                "degraded_reason": _merge_basis_counts("degraded_reason"),
            }

        if not results:
            return {"ok": True, "config": {"mode": mode, "start": start, "end": end, "top_k": top_k},
                    "summary": {**guard_defaults, "return_basis": {}, "nav_basis_used": {}, "degraded_reason": {}},
                    "months": []}

        import numpy as _np

        s_rets = [r.strategy_return for r in results]
        b_rets = [r.benchmark_return for r in results]
        excess = [s - b for s, b in zip(s_rets, b_rets)]
        s_cum = float(_np.prod([1 + r for r in s_rets]) - 1)
        b_cum = float(_np.prod([1 + r for r in b_rets]) - 1)
        n_months = len(results)
        s_ann = float((1 + s_cum) ** (12 / max(n_months, 1)) - 1)
        win_rate = float(sum(1 for e in excess if e > 0) / max(len(excess), 1))
        excess_cum = _np.cumprod([1 + e for e in excess])
        peak = _np.maximum.accumulate(excess_cum)
        dd = (excess_cum - peak) / peak
        max_excess_dd = float(_np.min(dd))

        months = []
        for r in results:
            funds = []
            for f in r.selected_funds:
                funds.append({
                    "code": f.code, "name": f.name, "sector": f.sector,
                    "quality_score": f.quality_score, "position_pct": f.position_pct,
                    "forward_return": f.forward_return, "top_holdings": f.top_holdings,
                })
            months.append({
                "month": r.month,
                "strategy_return": round(r.strategy_return, 6),
                "benchmark_return": round(r.benchmark_return, 6),
                "excess_return": round(r.strategy_return - r.benchmark_return, 6),
                "regime": r.regime, "n_candidates": r.n_candidates,
                "n_selected": len(r.selected_funds), "funds": funds,
                **_guard_payload(r),
                **_basis_payload(r),
            })

        return {
            "ok": True,
            "config": {"mode": mode, "name": config.name, "start": start, "end": end,
                       "top_k": top_k, "cost_bps": cost_bps, "min_confidence": min_confidence},
            "summary": {
                "cum_return": round(s_cum, 4), "ann_return": round(s_ann, 4),
                "benchmark_cum": round(b_cum, 4), "excess_cum": round(s_cum - b_cum, 4),
                "win_rate": round(win_rate, 4), "max_excess_dd": round(max_excess_dd, 4),
                "n_months": n_months,
                **_summary_guard_payload(),
            },
            "months": months,
        }

    except Exception as e:
        log.exception("unified backtest failed")
        return _error(f"unified backtest failed: {e}", 500)


@app.post("/api/backtest/dual")
def api_backtest_dual(body: dict):
    """双策略并行回测：QDII海外 + 政策信号国内。

    body: {
        "start": "2025-12-31",
        "end": "2026-06-30",
        "top_k": 5,
        "cost_bps": 20,
        "domestic_weight": 0.6,    // 国内策略权重，默认0.6
        "qdii_weight": 0.4,        // QDII策略权重，默认0.4
        "domestic": {              // 国内策略配置
            "select": "sector",    // sector | universe | factor
            "score": "quality",    // quality | factor
            "position": "regime"   // regime | equal | quality
        },
        "qdii": {                  // QDII策略配置
            "score": "quality",
            "position": "regime"
        },
        "factor_weights": {...}    // 可选，domestic.select=factor 或 score=factor 时
    }
    """
    start = body.get("start", "2025-12-31")
    end = body.get("end", "2026-06-30")
    try:
        top_k = int(body.get("top_k", 5))
        cost_bps = float(body.get("cost_bps", 20))
        dom_w = float(body.get("domestic_weight", 0.6))
        qdii_w = float(body.get("qdii_weight", 0.4))
    except (ValueError, TypeError):
        return _error("top_k/cost_bps/weights must be numeric", 400)
    fw = body.get("factor_weights") or {}

    if top_k <= 0:
        return _error("top_k must be > 0", 400)
    if cost_bps < 0:
        return _error("cost_bps must be >= 0", 400)

    blocked = _formal_gate_response("backtest_dual")
    if blocked is not None:
        return blocked

    # 归一化权重
    total_w = dom_w + qdii_w
    if total_w <= 0:
        return _error("weights sum to 0", 400)
    dom_w /= total_w
    qdii_w /= total_w

    dom_cfg = body.get("domestic", {})
    qdii_cfg = body.get("qdii", {})

    try:
        from core.backtest import (
            BacktestConfig, BacktestData, run_backtest,
            apply_equal_weight, apply_quality_weight, apply_regime,
            score_combined, score_factors, score_quality,
            select_by_factor, select_by_sector, select_qdii, select_universe,
        )

        # 选基函数映射
        _select_map = {
            "sector": select_by_sector, "universe": select_universe,
            "factor": select_by_factor, "qdii": select_qdii,
        }
        _score_map = {
            "quality": score_quality, "factor": score_factors, "combined": score_combined,
        }
        _pos_map = {
            "regime": apply_regime, "equal": apply_equal_weight, "quality": apply_quality_weight,
        }

        def _build_config(name, select_key, score_key, pos_key, extra_kwargs=None):
            if select_key not in _select_map:
                return None, f"invalid select: {select_key} (must be one of {list(_select_map)})"
            if score_key not in _score_map:
                return None, f"invalid score: {score_key} (must be one of {list(_score_map)})"
            if pos_key not in _pos_map:
                return None, f"invalid position: {pos_key} (must be one of {list(_pos_map)})"
            sel_fn = _select_map[select_key]
            sc_fn = _score_map[score_key]
            pos_fn = _pos_map[pos_key]
            sc_kw = {}
            if score_key in ("factor", "combined") and fw:
                sc_kw["factor_weights"] = fw
            if extra_kwargs:
                sc_kw.update(extra_kwargs)
            return BacktestConfig(
                name=name, date_range=(start, end), top_k=top_k,
                cost_bps=cost_bps, select_fn=sel_fn, score_fn=sc_fn,
                position_fn=pos_fn, score_kwargs=sc_kw,
            ), None

        dom_config, err = _build_config(
            "国内策略", dom_cfg.get("select", "sector"),
            dom_cfg.get("score", "quality"), dom_cfg.get("position", "regime"),
        )
        if err:
            return _error(err, 400)
        qdii_config, err = _build_config(
            "QDII策略", "qdii",
            qdii_cfg.get("score", "quality"), qdii_cfg.get("position", "regime"),
        )
        if err:
            return _error(err, 400)

        log.info("双策略回测: %s~%s, top_k=%d, 国内=%s/%s/%s, QDII=%s/%s, 权重=%.0f/%.0f",
                 start, end, top_k,
                 dom_cfg.get("select", "sector"), dom_cfg.get("score", "quality"), dom_cfg.get("position", "regime"),
                 qdii_cfg.get("score", "quality"), qdii_cfg.get("position", "regime"),
                 dom_w * 100, qdii_w * 100)

        # 加载独立数据实例（run_backtest 会修改内部状态，不能共享）
        min_confidence = float(body.get("min_confidence", 0.0))
        data_dom = BacktestData.load(dom_config.date_range, min_confidence)
        data_qdii = BacktestData.load(qdii_config.date_range, min_confidence)

        dom_results = run_backtest(dom_config, data_dom)
        qdii_results = run_backtest(qdii_config, data_qdii)

        import numpy as _np

        guard_defaults = {
            "backtest_credibility": "blocked",
            "source_approval_status": "not_approved",
            "gate_unlock": False,
            "production_allowed": False,
            "research_only": True,
        }
        basis_count_keys = {
            "return_basis": "return_basis_counts",
            "nav_basis_used": "nav_basis_used_counts",
            "degraded_reason": "degraded_reason_counts",
        }

        def _metadata(result):
            metadata = getattr(result, "metadata", {})
            return metadata if isinstance(metadata, dict) else {}

        def _guard_value(result, key):
            default = guard_defaults[key]
            value = getattr(result, key, None)
            if value is None:
                value = _metadata(result).get(key)
            if isinstance(default, bool):
                return value if isinstance(value, bool) else default
            return str(value) if value not in (None, "") else default

        def _guard_payload(result):
            return {key: _guard_value(result, key) for key in guard_defaults}

        def _basis_payload(result):
            metadata = _metadata(result)
            payload = {
                key: metadata.get(key) or metadata.get(count_key) or {}
                for key, count_key in basis_count_keys.items()
            }
            for key in (
                "selected_fund_nav_basis",
                "return_basis_by_code",
                "nav_basis_used_by_code",
                "degraded_reason_by_code",
            ):
                if key in metadata:
                    payload[key] = metadata[key]
            return payload

        def _merge_basis_counts(results, key):
            count_key = basis_count_keys[key]
            merged = {}
            for result in results:
                metadata = _metadata(result)
                value = metadata.get(count_key) or metadata.get(key)
                if isinstance(value, dict):
                    for label, count in value.items():
                        if label in (None, ""):
                            continue
                        try:
                            merged[str(label)] = merged.get(str(label), 0) + int(count)
                        except (TypeError, ValueError):
                            merged[str(label)] = merged.get(str(label), 0) + 1
                elif value not in (None, ""):
                    merged[str(value)] = merged.get(str(value), 0) + 1
            return merged

        def _summary_guard_payload(results):
            month_states = [_guard_payload(result) for result in results]

            def _text_summary(key):
                default = guard_defaults[key]
                values = {state[key] for state in month_states if state[key] not in (None, "")}
                if default in values:
                    return default
                return ", ".join(sorted(str(value) for value in values)) if values else default

            return {
                "backtest_credibility": _text_summary("backtest_credibility"),
                "source_approval_status": _text_summary("source_approval_status"),
                "gate_unlock": all(state["gate_unlock"] is True for state in month_states) if month_states else False,
                "production_allowed": all(state["production_allowed"] is True for state in month_states) if month_states else False,
                "research_only": any(state["research_only"] is True for state in month_states) if month_states else True,
                "return_basis": _merge_basis_counts(results, "return_basis"),
                "nav_basis_used": _merge_basis_counts(results, "nav_basis_used"),
                "degraded_reason": _merge_basis_counts(results, "degraded_reason"),
            }

        def _blend_guard_payload(results):
            return {
                **guard_defaults,
                "return_basis": _merge_basis_counts(results, "return_basis"),
                "nav_basis_used": _merge_basis_counts(results, "nav_basis_used"),
                "degraded_reason": _merge_basis_counts(results, "degraded_reason"),
            }

        def _calc_summary(results):
            guard_payload = _summary_guard_payload(results)
            if not results:
                return {"cum_return": 0, "ann_return": 0, "win_rate": 0, "max_drawdown": 0, "n_months": 0,
                        **guard_payload}
            rets = [r.strategy_return for r in results]
            cum = float(_np.prod([1 + r for r in rets]) - 1)
            n = len(rets)
            ann = float((1 + cum) ** (12 / max(n, 1)) - 1)
            arr = _np.array(rets)
            peak = _np.maximum.accumulate(_np.cumprod(1 + arr))
            dd = (_np.cumprod(1 + arr) - peak) / peak
            return {
                "cum_return": round(cum, 4), "ann_return": round(ann, 4),
                "win_rate": round(float((arr > 0).mean()), 4),
                "max_drawdown": round(float(dd.min()), 4), "n_months": n,
                **guard_payload,
            }

        # 混合净值
        dom_months = {r.month: r.strategy_return for r in dom_results}
        qdii_months = {r.month: r.strategy_return for r in qdii_results}
        all_months = sorted(set(list(dom_months.keys()) + list(qdii_months.keys())))

        blend_nav = [1.0]
        blend_returns = []
        for m in all_months:
            dr = dom_months.get(m, 0.0)
            qr = qdii_months.get(m, 0.0)
            blended = dr * dom_w + qr * qdii_w
            blend_returns.append(blended)
            blend_nav.append(blend_nav[-1] * (1 + blended))

        b_cum = float(_np.prod([1 + r for r in blend_returns]) - 1) if blend_returns else 0
        b_ann = float((1 + b_cum) ** (12 / max(len(blend_returns), 1)) - 1) if blend_returns else 0
        b_arr = _np.array(blend_returns) if blend_returns else _np.array([0])
        b_peak = _np.maximum.accumulate(_np.cumprod(1 + b_arr))
        b_dd = (_np.cumprod(1 + b_arr) - b_peak) / b_peak
        dom_by_month = {r.month: r for r in dom_results}
        qdii_by_month = {r.month: r for r in qdii_results}

        def _serialize(results):
            out = []
            for r in results:
                funds = [{
                    "code": f.code, "name": f.name, "sector": f.sector,
                    "quality_score": f.quality_score, "position_pct": f.position_pct,
                    "forward_return": f.forward_return, "top_holdings": f.top_holdings,
                } for f in r.selected_funds]
                out.append({
                    "month": r.month,
                    "strategy_return": round(r.strategy_return, 6),
                    "benchmark_return": round(r.benchmark_return, 6),
                    "excess_return": round(r.strategy_return - r.benchmark_return, 6),
                    "regime": r.regime, "n_candidates": r.n_candidates,
                    "n_selected": len(r.selected_funds), "funds": funds,
                    **_guard_payload(r),
                    **_basis_payload(r),
                })
            return out

        def _blend_months():
            out = []
            for month, ret in zip(all_months, blend_returns):
                month_results = [
                    result for result in (dom_by_month.get(month), qdii_by_month.get(month))
                    if result is not None
                ]
                out.append({
                    "month": month,
                    "return": round(ret, 6),
                    **_blend_guard_payload(month_results),
                })
            return out

        blend_source_results = [*dom_results, *qdii_results]
        return {
            "ok": True,
            "config": {
                "start": start, "end": end, "top_k": top_k, "cost_bps": cost_bps,
                "domestic_weight": round(dom_w, 2), "qdii_weight": round(qdii_w, 2),
            },
            "domestic": {"summary": _calc_summary(dom_results), "months": _serialize(dom_results)},
            "qdii": {"summary": _calc_summary(qdii_results), "months": _serialize(qdii_results)},
            "blend": {
                "cum_return": round(b_cum, 4), "ann_return": round(b_ann, 4),
                "max_drawdown": round(float(b_dd.min()), 4),
                "n_months": len(blend_returns),
                "nav": [round(v, 4) for v in blend_nav],
                "returns": [round(r, 6) for r in blend_returns],
                "months": _blend_months(),
                **_blend_guard_payload(blend_source_results),
            },
        }

    except Exception as e:
        log.exception("dual backtest failed")
        return _error(f"dual backtest failed: {e}", 500)


# ── 任务管理 ──────────────────────────────────────────────────────────────────

@app.get("/api/tasks")
def api_tasks():
    """列出所有任务。"""
    return {"tasks": get_all_tasks()}


@app.get("/api/task/{task_id}")
def api_task(task_id: str):
    """查询单任务状态。"""
    t = get_task(task_id)
    if not t:
        return _error("task not found")
    return t


@app.post("/api/task/start/{task_name}")
async def api_start_task(task_name: str, args: str = Query(default="")):
    """启动任务。args 逗号分隔传给脚本。"""
    if task_name not in TASK_REGISTRY:
        return _error(f"unknown task: {task_name}", 400)
    arg_text = args if isinstance(args, str) else ""
    extra = [a.strip() for a in arg_text.split(",") if a.strip()] if arg_text else []
    try:
        tid = await start_task(task_name, extra)
    except TaskBlockedError as exc:
        return _formal_gate_blocked_response(task_name, exc.decision)
    return {"task_id": tid, "task_name": task_name}


@app.websocket("/ws/task")
async def ws_task(websocket: WebSocket):
    """WebSocket 任务进度推送。

    客户端发: {"action":"start","task":"daily_signal","args":[...]}
              {"action":"subscribe","task_id":"abc123"}
    服务端推: {"type":"started","task_id":"abc123"}
              {"type":"log","task_id":"...","line":"...","progress":45.0,"step":"..."}
              {"type":"done","task_id":"...","result":{...}}
              {"type":"error","task_id":"...","msg":"..."}
    """
    import asyncio as _aio

    await websocket.accept()
    watching: list[str] = []  # task_ids to poll

    async def poll_loop():
        while True:
            for tid in list(watching):  # ponytail: snapshot to avoid mutation during iteration
                try:
                    for msg in poll_messages(tid):
                        await websocket.send_json(msg)
                except Exception:
                    log.debug("poll_messages error for %s", tid)
            await _aio.sleep(0.2)

    fwd = _aio.create_task(poll_loop())

    try:
        while True:
            data = await websocket.receive_json()
            action = data.get("action")

            if action == "start":
                task_name = data.get("task", "")
                extra = data.get("args", [])
                if task_name not in TASK_REGISTRY:
                    await websocket.send_json({"type": "error", "msg": f"unknown task: {task_name}"})
                    continue
                try:
                    tid = await start_task(task_name, extra if isinstance(extra, list) else [])
                except TaskBlockedError as exc:
                    await websocket.send_json({
                        "type": "blocked",
                        "status": "blocked",
                        "reason": str(exc.decision.get("reason") or "formal_gate_blocked"),
                        "scope": task_name,
                        "task_id": None,
                        "task_name": task_name,
                        "eligibility_status": str(exc.decision.get("status") or "blocked"),
                        "gate_status": str(exc.decision.get("gate_status") or "BACKTEST_CREDIBILITY_BLOCKED"),
                        "adjusted_nav_source_approved": bool(exc.decision.get("adjusted_nav_source_approved", False)),
                        "gate_unlock": bool(exc.decision.get("gate_unlock", False)),
                        "blockers": list(exc.decision.get("blockers") or []),
                    })
                    continue
                watching.append(tid)
                await websocket.send_json({"type": "started", "task_id": tid, "task_name": task_name})

            elif action == "subscribe":
                tid = data.get("task_id", "")
                if tid not in watching:
                    watching.append(tid)
                await websocket.send_json({"type": "subscribed", "task_id": tid})

    except WebSocketDisconnect:
        pass
    finally:
        fwd.cancel()


# ── 前端页面 ─────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def index():
    html_path = Path(__file__).parent / "index.html"
    if not html_path.exists():
        return HTMLResponse("<h1>index.html not found</h1>", status_code=500)
    return html_path.read_text("utf-8")


@app.get("/test_e2e.html", response_class=HTMLResponse)
def test_e2e():
    html_path = Path(__file__).parent / "test_e2e.html"
    if not html_path.exists():
        return HTMLResponse("<h1>test_e2e.html not found</h1>", status_code=500)
    return html_path.read_text("utf-8")


def _candidate_result_path(target_date: str | None = None) -> Path | None:
    if target_date:
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", target_date):
            return None
        path = RESEARCH_RESULTS_DIR / f"research_candidates_{target_date}.json"
        return path if path.is_file() else None
    paths = sorted(
        RESEARCH_RESULTS_DIR.glob("research_candidates_*.json"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    return paths[0] if paths else None


@app.get("/api/research/candidates")
def api_research_candidates(target_date: str | None = Query(default=None, alias="date")):
    """Read-only research candidates and data-quality state."""
    path = _candidate_result_path(target_date)
    if path is None:
        return {
            "status": "unavailable",
            "research_only": True,
            "policy_candidates": [],
            "us_qdii_candidates": [],
            "issues": ["candidate scan result missing"],
            "issue_records": [
                {
                    "code": "SOURCE_MISSING",
                    "severity": "error",
                    "stage": "candidate_scan",
                    "message": "候选扫描结果不存在，请先运行 research_candidate_scan.py",
                    "recoverable": True,
                }
            ],
        }
    payload = _read_json(path)
    if not isinstance(payload, dict):
        return _error("candidate result is malformed", 500)
    payload["result_path"] = _relative_path(path)
    return payload


@app.get("/api/research/candidates/runs")
def api_research_candidate_runs(limit: int = Query(default=20, ge=1, le=100)):
    run_dir = RESEARCH_RESULTS_DIR / "runs"
    if not run_dir.exists():
        return {"count": 0, "items": []}
    items: list[dict[str, Any]] = []
    for path in sorted(run_dir.glob("research_candidates_*.json"), key=lambda item: item.stat().st_mtime, reverse=True)[:limit]:
        payload = _read_json(path)
        if not isinstance(payload, dict):
            continue
        items.append(
            {
                "run_id": path.stem,
                "date": payload.get("date"),
                "status": payload.get("status"),
                "issues": payload.get("issues") or [],
                "issue_records": payload.get("issue_records") or [],
                "mtime": path.stat().st_mtime,
            }
        )
    return {"count": len(items), "items": items}


@app.get("/api/research/candidates/runs/{run_id}")
def api_research_candidate_run(run_id: str):
    if not _safe_segment(run_id):
        return _error("invalid run id", 400)
    summary_path = RESEARCH_RESULTS_DIR / "runs" / f"{run_id}.json"
    if not summary_path.is_file():
        return _error("candidate run not found", 404)
    payload = _read_json(summary_path)
    if not isinstance(payload, dict):
        return _error("candidate run is malformed", 500)
    events_path = RESEARCH_RESULTS_DIR / "runs" / "logs" / f"{run_id}.jsonl"
    events: list[dict[str, Any]] = []
    if events_path.is_file():
        for line in events_path.read_text(encoding="utf-8").splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(event, dict):
                events.append(event)
    payload["events"] = events
    payload["events_path"] = _relative_path(events_path) if events_path.exists() else None
    return payload


# ── 基金行业/政策分类研究 API（独立 SQLite，永不进入交易链路）──────────────

def _fund_classification_repository():
    from core.fund_classification import ClassificationRepository

    configured = os.environ.get("FUND_CLASSIFICATION_DB_PATH", "").strip()
    return ClassificationRepository(Path(configured) if configured else FUND_CLASSIFICATION_DB_PATH)


def _fund_classification_envelope(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        **payload,
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
    }


def _fund_classification_error(message: str, status: int) -> JSONResponse:
    return JSONResponse(
        _fund_classification_envelope({"schema_version": 1, "error": message}),
        status_code=status,
    )


def _admin_token_from_request(request: Request | None) -> str:
    if request is None:
        return ""
    headers = getattr(request, "headers", {})
    token = str(headers.get("X-Fund-Classification-Admin-Token", "") or headers.get("X-Admin-Token", "")).strip()
    if not token:
        authorization = str(headers.get("Authorization", "")).strip()
        if authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
    return token


def _require_fund_classification_admin(request: Request | None) -> JSONResponse | None:
    import secrets

    expected = os.environ.get("FUND_CLASSIFICATION_ADMIN_TOKEN", "").strip()
    provided = _admin_token_from_request(request)
    if not expected or not provided or not secrets.compare_digest(provided, expected):
        return _fund_classification_error("fund classification admin token is not configured or invalid", 403)
    return None


@app.get("/api/research/fund-classification/runs")
def api_fund_classification_runs(
    limit: int = Query(default=20, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    try:
        repository = _fund_classification_repository()
        items = repository.list_runs(limit=limit, offset=offset)
        total = repository.count_runs()
    except Exception as exc:
        log.exception("failed to load fund classification runs")
        return _fund_classification_error(f"fund classification store error: {exc}", 500)
    return _fund_classification_envelope({
        "schema_version": 1,
        "status": "available" if items else "unavailable",
        "count": len(items),
        "total": total,
        "limit": limit,
        "offset": offset,
        "runs": items,
        "items": items,
    })


@app.get("/api/research/fund-classification/funds")
def api_fund_classification_funds(
    run_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    classification_status: str | None = Query(default=None),
    industry_code: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    try:
        repository = _fund_classification_repository()
        total, items = repository.list_funds(
            run_id=_plain_query(run_id),
            status=_plain_query(classification_status or status),
            industry_code=_plain_query(industry_code),
            query=_plain_query(q),
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        log.exception("failed to load fund classification funds")
        return _fund_classification_error(f"fund classification store error: {exc}", 400 if isinstance(exc, ValueError) else 500)
    return _fund_classification_envelope({
        "schema_version": 1,
        "status": "available" if total else "unavailable",
        "count": len(items),
        "total": total,
        "limit": limit,
        "offset": offset,
        "funds": items,
        "items": items,
    })


@app.get("/api/research/fund-classification/funds/{fund_code}")
def api_fund_classification_fund(
    fund_code: str,
    run_id: str | None = Query(default=None),
):
    from core.fund_classification import RosterError

    try:
        item = _fund_classification_repository().get_fund(fund_code, run_id=_plain_query(run_id))
    except Exception as exc:
        if isinstance(exc, (ValueError, RosterError)):
            return _fund_classification_error(str(exc), 400)
        log.exception("failed to load fund classification detail")
        return _fund_classification_error(f"fund classification store error: {exc}", 500)
    if item is None:
        return _fund_classification_error("fund classification not found", 404)
    return _fund_classification_envelope({"schema_version": 1, "status": "available", "item": item, **item})


@app.get("/api/research/fund-classification/industries/{industry_code}/funds")
def api_fund_classification_industry_funds(
    industry_code: str,
    run_id: str | None = Query(default=None),
    include_unknown: bool = Query(default=False),
):
    try:
        items = _fund_classification_repository().funds_for_industry(
            industry_code,
            run_id=_plain_query(run_id),
            include_unknown=include_unknown,
        )
    except Exception as exc:
        return _fund_classification_error(str(exc), 400 if isinstance(exc, ValueError) else 500)
    return _fund_classification_envelope({
        "schema_version": 1,
        "status": "available" if items else "unavailable",
        "industry_code": industry_code,
        "count": len(items),
        "items": items,
    })


@app.get("/api/research/fund-classification/policies/{policy_id}/funds")
def api_fund_classification_policy_funds(
    policy_id: str,
    run_id: str | None = Query(default=None),
    relationship: str | None = Query(default=None),
):
    if not policy_id.strip():
        return _fund_classification_error("policy_id is required", 400)
    try:
        items = _fund_classification_repository().funds_for_policy(
            policy_id.strip(),
            run_id=_plain_query(run_id),
            relationship=_plain_query(relationship),
        )
    except Exception as exc:
        log.exception("failed to load policy fund classification")
        return _fund_classification_error(f"fund classification store error: {exc}", 500)
    return _fund_classification_envelope({
        "schema_version": 1,
        "status": "available" if items else "unavailable",
        "policy_id": policy_id,
        "count": len(items),
        "items": items,
    })


@app.post("/api/research/fund-classification/admin/fund-overrides")
@app.post("/api/research/fund-classification/overrides/funds")
def api_fund_classification_fund_override(body: dict[str, Any], request: Request = None):
    denied = _require_fund_classification_admin(request)
    if denied is not None:
        return denied
    try:
        override = _fund_classification_repository().append_classification_override(body)
    except Exception as exc:
        status = 409 if exc.__class__.__name__ == "ClassificationConflictError" else 400
        return _fund_classification_error(str(exc), status)
    return _fund_classification_envelope({"schema_version": 1, "status": "created", "override": override})


@app.post("/api/research/fund-classification/funds/{fund_code}/override")
@app.post("/api/research/fund-classification/funds/{fund_code}/overrides")
def api_fund_classification_fund_override_for_code(fund_code: str, body: dict[str, Any], request: Request = None):
    payload = dict(body or {})
    payload.setdefault("fund_code", fund_code)
    return api_fund_classification_fund_override(payload, request)


@app.post("/api/research/fund-classification/admin/policy-target-overrides")
@app.post("/api/research/fund-classification/overrides/policy-targets")
def api_fund_classification_policy_target_override(body: dict[str, Any], request: Request = None):
    denied = _require_fund_classification_admin(request)
    if denied is not None:
        return denied
    try:
        override = _fund_classification_repository().append_policy_target_override(body)
    except Exception as exc:
        status = 409 if exc.__class__.__name__ == "ClassificationConflictError" else 400
        return _fund_classification_error(str(exc), status)
    return _fund_classification_envelope({"schema_version": 1, "status": "created", "override": override})


@app.post("/api/research/fund-classification/policies/{policy_id}/target-overrides")
@app.post("/api/research/fund-classification/policies/{policy_id}/target-override")
def api_fund_classification_policy_target_override_for_policy(policy_id: str, body: dict[str, Any], request: Request = None):
    payload = dict(body or {})
    payload.setdefault("policy_id", policy_id)
    return api_fund_classification_policy_target_override(payload, request)
