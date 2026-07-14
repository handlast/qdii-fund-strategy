"""规则提取器：业绩报表/业绩预告/公司公告/个股研报。"""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

from core.config import DATA_DIR
from core.extraction.base import RuleExtractor

log = logging.getLogger(__name__)

SIGNAL_DIR = DATA_DIR / "raw" / "signal"
NEWS_DIR = DATA_DIR / "news"


# ── 复用现有模块 ────────────────────────────────────────────────────────

def _get_extract_signals():
    """延迟导入 news_fetch._extract_signals。"""
    from tools.news_fetch import _extract_signals
    return _extract_signals


def _get_batch_scoring():
    """延迟导入 batch_reports 的 RATING_SCORE 和 TOP_BROKERS。"""
    from tools.batch_reports import RATING_SCORE, TOP_BROKERS
    return RATING_SCORE, TOP_BROKERS


def _safe_float(val: object, default: float = 0.0) -> float:
    """安全转 float，None/NaN/str → default。"""
    if val is None:
        return default
    try:
        f = float(val)
        return f if f == f else default  # NaN check
    except (ValueError, TypeError):
        return default


def _merge_fundamental(existing: list[dict], new_items: list[dict], source_tag: str) -> list[dict]:
    """合并fundamental文件中的items，按source去重。"""
    kept = [it for it in existing if it.get("source") != source_tag]
    for it in new_items:
        it["source"] = source_tag
    return kept + new_items


def _save_fundamental(target_date: date, items: list[dict], source_tag: str) -> Path:
    """保存到 fundamental/{date}.json，合并已有数据。"""
    out_dir = NEWS_DIR / "fundamental"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{target_date}.json"

    existing = []
    if out_path.exists():
        try:
            data = json.loads(out_path.read_text("utf-8"))
            existing = data.get("items", data) if isinstance(data, dict) else data
        except Exception:
            pass

    all_items = _merge_fundamental(existing, items, source_tag)
    out_path.write_text(json.dumps({
        "date": str(target_date),
        "item_count": len(all_items),
        "items": all_items,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


# ── 业绩报表提取器 ──────────────────────────────────────────────────────

class YjbbExtractor(RuleExtractor):
    name = "yjbb"
    fields = ("stock_code", "stock_name", "eps", "revenue", "revenue_yoy",
              "net_profit", "profit_yoy", "roe", "gross_margin", "sentiment")

    def load_raw(self, target_date: date) -> list[dict]:
        path = NEWS_DIR / "fundamental" / f"{target_date}.json"
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text("utf-8"))
            items = data.get("items", data) if isinstance(data, dict) else data
            return [it for it in items if it.get("source") == "业绩报表"]
        except Exception:
            return []

    def extract_one(self, raw_item: dict) -> dict:
        profit_yoy = _safe_float(raw_item.get("profit_yoy"))
        revenue_yoy = _safe_float(raw_item.get("revenue_yoy"))

        if profit_yoy > 50 or revenue_yoy > 30:
            sentiment = 3
        elif profit_yoy > 20:
            sentiment = 2
        elif profit_yoy > 10:
            sentiment = 1
        elif profit_yoy > 0:
            sentiment = 0
        elif profit_yoy > -20:
            sentiment = -1
        else:
            sentiment = -2

        return {
            "stock_code": raw_item.get("stock_code", ""),
            "stock_name": raw_item.get("stock_name", ""),
            "eps": _safe_float(raw_item.get("eps")),
            "revenue": _safe_float(raw_item.get("revenue")),
            "revenue_yoy": revenue_yoy,
            "net_profit": _safe_float(raw_item.get("net_profit")),
            "profit_yoy": profit_yoy,
            "roe": _safe_float(raw_item.get("roe")),
            "gross_margin": _safe_float(raw_item.get("gross_margin")),
            "sentiment": sentiment,
        }

    def save_results(self, target_date: date, items: list[dict]) -> Path:
        return _save_fundamental(target_date, items, "业绩报表")


# ── 业绩预告提取器 ──────────────────────────────────────────────────────

class YjygExtractor(RuleExtractor):
    name = "yjyg"
    fields = ("stock_code", "stock_name", "change_pct", "forecast_value",
              "pred_type", "reason", "sentiment")

    def load_raw(self, target_date: date) -> list[dict]:
        path = NEWS_DIR / "fundamental" / f"{target_date}.json"
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text("utf-8"))
            items = data.get("items", data) if isinstance(data, dict) else data
            return [it for it in items if it.get("source") == "业绩预告"]
        except Exception:
            return []

    def extract_one(self, raw_item: dict) -> dict:
        change_pct = _safe_float(raw_item.get("change_pct"))
        pred_type = raw_item.get("pred_type", "")

        if "扭亏" in pred_type or change_pct > 100:
            sentiment = 3
        elif change_pct > 50:
            sentiment = 2
        elif change_pct > 20:
            sentiment = 1
        elif change_pct > 0 or "续盈" in pred_type:
            sentiment = 0
        elif change_pct > -30:
            sentiment = -1
        else:
            sentiment = -2
        if "首亏" in pred_type:
            sentiment = min(sentiment, -2)

        return {
            "stock_code": raw_item.get("stock_code", ""),
            "stock_name": raw_item.get("stock_name", ""),
            "change_pct": change_pct,
            "forecast_value": _safe_float(raw_item.get("forecast_value")),
            "pred_type": pred_type,
            "reason": raw_item.get("reason", ""),
            "sentiment": sentiment,
        }

    def save_results(self, target_date: date, items: list[dict]) -> Path:
        return _save_fundamental(target_date, items, "业绩预告")


# ── 公告提取器 ──────────────────────────────────────────────────────────

class NoticesExtractor(RuleExtractor):
    name = "notices"
    fields = ("stock_code", "stock_name", "title", "notice_type",
              "sentiment", "bullish_count", "bearish_count", "sectors")

    def load_raw(self, target_date: date) -> list[dict]:
        path = SIGNAL_DIR / "notices" / f"{target_date}.json"
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text("utf-8"))
            return data.get("items", data) if isinstance(data, dict) else data
        except Exception:
            return []

    def extract_one(self, raw_item: dict) -> dict:
        title = raw_item.get("title", "")
        extract_signals = _get_extract_signals()
        signals = extract_signals(title)
        return {
            "stock_code": raw_item.get("stock_code", ""),
            "stock_name": raw_item.get("stock_name", ""),
            "title": title,
            "notice_type": raw_item.get("notice_type", ""),
            "sentiment": signals["sentiment"],
            "bullish_count": signals["bullish_count"],
            "bearish_count": signals["bearish_count"],
            "sectors": signals["sectors"],
        }

    def save_results(self, target_date: date, items: list[dict]) -> Path:
        out_dir = SIGNAL_DIR / "notices"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{target_date}.json"
        out_path.write_text(json.dumps({
            "date": str(target_date),
            "source": "公司公告",
            "item_count": len(items),
            "items": items,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return out_path


# ── 研报提取器 ──────────────────────────────────────────────────────────

class ReportExtractor(RuleExtractor):
    name = "report"
    fields = ("stock_code", "title", "rating", "rating_score", "broker",
              "broker_weight", "signal_score", "eps", "pe", "recency", "sectors")

    def load_raw(self, target_date: date) -> list[dict]:
        path = SIGNAL_DIR / "reports" / f"{target_date}.json"
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text("utf-8"))
            return data.get("items", data) if isinstance(data, dict) else data
        except Exception:
            return []

    def extract_one(self, raw_item: dict) -> dict:
        RATING_SCORE, TOP_BROKERS = _get_batch_scoring()

        rating = raw_item.get("rating", "")
        rating_score = RATING_SCORE.get(rating, 0)
        broker = raw_item.get("broker", "")
        broker_weight = 1.2 if broker in TOP_BROKERS else 1.0
        recency = _safe_float(raw_item.get("recency"), 1.0)

        # 复用 news_fetch 的信号提取（从标题+关键词中提取）
        extract_signals = _get_extract_signals()
        text = raw_item.get("title", "")
        keywords = raw_item.get("keywords", "")
        if keywords:
            text = f"{text} {keywords}"
        signals = extract_signals(text) if text else {"sentiment": 0, "sectors": []}
        kw_score = signals["sentiment"]

        signal_score = (rating_score + kw_score * 0.5) * broker_weight * recency

        return {
            "stock_code": raw_item.get("stock_code", ""),
            "title": raw_item.get("title", ""),
            "rating": rating,
            "rating_score": rating_score,
            "broker": broker,
            "broker_weight": broker_weight,
            "signal_score": round(signal_score, 3),
            "eps": _safe_float(raw_item.get("eps")),
            "pe": _safe_float(raw_item.get("pe")),
            "recency": recency,
            "sectors": signals["sectors"],
        }

    def save_results(self, target_date: date, items: list[dict]) -> Path:
        out_dir = SIGNAL_DIR / "reports"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{target_date}.json"
        out_path.write_text(json.dumps({
            "date": str(target_date),
            "source": "个股研报",
            "item_count": len(items),
            "items": items,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return out_path
