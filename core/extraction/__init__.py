"""提取框架：统一从raw报告提取结构化字段 + LLM评分。"""

from __future__ import annotations

import logging
from datetime import date, timedelta

log = logging.getLogger(__name__)

_EXTRACTOR_CLASSES: dict[str, type] = {}


def _register() -> None:
    from core.extraction.rule_extractors import NoticesExtractor, ReportExtractor, YjbbExtractor, YjygExtractor
    from core.extraction.llm_extractors import PolicyLLMExtractor
    _EXTRACTOR_CLASSES.update({
        "yjbb": YjbbExtractor,
        "yjyg": YjygExtractor,
        "notices": NoticesExtractor,
        "report": ReportExtractor,
        "policy": PolicyLLMExtractor,
    })


def _get_extractors() -> dict:
    if not _EXTRACTOR_CLASSES:
        _register()
    return {name: cls() for name, cls in _EXTRACTOR_CLASSES.items()}


def extract_by_type(type_name: str, target_date: date) -> dict:
    """单类型提取。"""
    extractors = _get_extractors()
    ext = extractors.get(type_name)
    if not ext:
        log.error("未知提取器: %s (可选: %s)", type_name, list(extractors.keys()))
        return {}
    return ext.run(target_date)


def extract_all(target_date: date, skip_llm: bool = False) -> dict:
    """全量提取：所有类型 + 聚合。"""
    from core.extraction.base import LLMExtractor
    from core.extraction.aggregator import aggregate_all

    extractors = _get_extractors()
    results = {}
    for name, ext in extractors.items():
        if skip_llm and isinstance(ext, LLMExtractor):
            log.info("  跳过LLM提取器: %s", name)
            continue
        results[name] = ext.run(target_date)

    agg = aggregate_all(target_date)
    results["aggregator"] = agg
    return results


def backfill(start_date: date, end_date: date, type_name: str | None = None,
             skip_llm: bool = False) -> list[dict]:
    """回填日期范围。"""
    results = []
    current = start_date
    while current <= end_date:
        log.info("=== %s ===", current)
        if type_name:
            r = extract_by_type(type_name, current)
        else:
            r = extract_all(current, skip_llm=skip_llm)
        results.append({"date": str(current), "results": r})
        current += timedelta(days=1)
    return results


__all__ = [
    "extract_by_type",
    "extract_all",
    "backfill",
]
