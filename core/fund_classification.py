"""Research-only fund industry classification and policy scoping.

The module deliberately has no dependency on the trading databases.  It
contains the small amount of deterministic classification logic used by the
research API and a SQLite repository whose default path is
``data/research/fund_classification.sqlite``.

AKShare is an input adapter only.  Its responses are kept with hashes and
source metadata; they are never promoted to official evidence, a Gate
unlock, or a production permission.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 1
CLASSIFICATION_VERSION = "fund-classification-v1"
INDUSTRY_DICTIONARY_VERSION = "industry-ths-v1"
POLICY_THEME_VERSION = "policy-theme-v1"
DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "research" / "fund_classification.sqlite"
DEFAULT_MANIFEST_ROOT = DEFAULT_DB_PATH.parent / "fund_classification" / "runs"

RESEARCH_FLAGS: dict[str, object] = {
    "research_only": True,
    "gate_unlock": False,
    "production_allowed": False,
}

OFFICIAL_POLICY_LANE = "official_policy"
SILICONFLOW_POLICY_LANE = "siliconflow"
CLASSIFICATION_SOURCE_LANES = frozenset({"akshare", OFFICIAL_POLICY_LANE, SILICONFLOW_POLICY_LANE})
OFFICIAL_POLICY_BASE_URL = "https://ai-pixel.online/v1"
OFFICIAL_POLICY_MODEL = "gpt-5.6-luna"
OFFICIAL_POLICY_REASONING_EFFORT = "high"
OFFICIAL_POLICY_API_KEY_ENV = "AI_PIXEL_API_KEY"
OFFICIAL_POLICY_REEXTRACT_COUNT = 500

# SHA-256 of the bundled vendor documentation snapshots used as the adapter
# reference.  The snapshots are documentation only, never official evidence.
AKSHARE_FUND_PUBLIC_SNAPSHOT_SHA256 = "d735ad7dcf3946d5226c48137e3d8db371e8d7bb6e043c83e4353ea3aeba33ba"
AKSHARE_STOCK_SNAPSHOT_SHA256 = "9b52a78ec51848f4512f21b8816f320f43da826b666861a788872260ceb07eeb"


class ClassificationError(RuntimeError):
    """Base error for the research classification lane."""


class ClassificationConflictError(ClassificationError):
    """Raised when an immutable research record is reused with new content."""


class RosterError(ClassificationError):
    """Raised when a frozen roster would silently lose or merge a fund."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json_default(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if hasattr(value, "to_dict"):
        return value.to_dict()
    return str(value)


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=_json_default,
    )


def response_hash(value: Any) -> str:
    """Return a reproducible SHA-256 for a source response or row payload."""

    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def normalize_fund_code(value: object) -> str:
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    if not text.isdigit() or len(text) > 6 or not text:
        raise RosterError(f"invalid fund code: {value!r}")
    return text.zfill(6)


def normalize_industry_code(value: object) -> str:
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    if not re.fullmatch(r"881\d{3}", text):
        raise ClassificationError(f"invalid THS industry code: {value!r}")
    return text


def _optional_fund_code(value: object) -> str | None:
    try:
        return normalize_fund_code(value)
    except RosterError:
        return None


def _field(row: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if name in row:
            return row[name]
    normalized = {
        re.sub(r"[\s_\-]", "", str(key)).lower(): value
        for key, value in row.items()
    }
    for name in names:
        key = re.sub(r"[\s_\-]", "", name).lower()
        if key in normalized:
            return normalized[key]
    return None


def _records(rows: Any) -> list[dict[str, Any]]:
    if rows is None:
        return []
    if hasattr(rows, "to_dict"):
        try:
            value = rows.to_dict("records")
            if isinstance(value, list):
                return [dict(item) for item in value if isinstance(item, Mapping)]
        except (TypeError, ValueError):
            pass
    if isinstance(rows, Mapping):
        nested = rows.get("rows")
        if isinstance(nested, (list, tuple)):
            return [dict(item) for item in nested if isinstance(item, Mapping)]
        return [dict(rows)]
    try:
        return [dict(item) for item in rows if isinstance(item, Mapping)]
    except TypeError:
        return []


def _mapping(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    converter = getattr(value, "to_dict", None)
    if callable(converter):
        converted = converter()
        if isinstance(converted, Mapping):
            return converted
    raise ClassificationError("policy claim must be a mapping or expose to_dict()")


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "")
    if not text or text in {"-", "--", "nan", "NaN", "None"}:
        return None
    if text.endswith("%"):
        text = text[:-1]
    try:
        return float(text)
    except ValueError:
        return None


def _date_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if not text:
        return None
    compact = re.search(r"(20\d{2})(\d{2})(\d{2})", text)
    match = None if compact is not None else re.search(
        r"(20\d{2})\s*(?:[-/.年]|年)?\s*(\d{1,2})\s*(?:[-/.月]|月)?\s*(\d{1,2})?",
        text,
    )
    if compact is not None:
        match = compact
    if match is None:
        return None
    try:
        month = int(match.group(2))
        day = int(match.group(3) or 1)
        return date(int(match.group(1)), month, day).isoformat()
    except ValueError:
        return None


def _latest_date(rows: Sequence[Mapping[str, Any]]) -> str | None:
    values = [
        _date_text(_field(row, "report_date", "报告日期", "截止时间", "日期", "季度", "date"))
        for row in rows
    ]
    values = [value for value in values if value]
    return max(values) if values else None


def _share_class(name: str) -> str | None:
    text = str(name or "").strip()
    suffix = re.search(r"([AC])$", text, flags=re.IGNORECASE)
    if suffix:
        return suffix.group(1).upper()
    match = re.search(r"(?:^|[（(\s])([AC])(?:[）)\s]|$)", text, flags=re.IGNORECASE)
    if match:
        return match.group(1).upper()
    match = re.search(r"([AC])类$", text, flags=re.IGNORECASE)
    return match.group(1).upper() if match else None


# The codes are the existing THS-style 881xxx research identifiers.  Names
# and aliases are intentionally versioned with the dictionary, so a future
# taxonomy can coexist without changing old runs.
INDUSTRY_DEFINITIONS: dict[str, dict[str, Any]] = {
    "881101": {"name": "种植业", "aliases": ("农业综合", "种植", "农业")},
    "881102": {"name": "养殖业", "aliases": ("畜牧业", "养殖", "畜牧")},
    "881103": {"name": "饲料", "aliases": ("动物饲料", "农产品加工")},
    "881105": {"name": "煤炭开采", "aliases": ("煤炭",)},
    "881107": {"name": "油气开采", "aliases": ("石油", "油气", "天然气")},
    "881108": {"name": "化学原料", "aliases": ("基础化工", "化工")},
    "881109": {"name": "化学制品", "aliases": ("化学制品",)},
    "881112": {"name": "钢铁", "aliases": ("普钢",)},
    "881114": {"name": "金属新材料", "aliases": ("新材料", "稀土")},
    "881115": {"name": "水泥建材", "aliases": ("建材", "水泥", "玻璃玻纤")},
    "881116": {"name": "基础建设", "aliases": ("基建", "建筑", "工程建设")},
    "881117": {"name": "通用设备", "aliases": ("通用机械", "机器人")},
    "881118": {"name": "专用设备", "aliases": ("专用机械", "装备制造")},
    "881121": {"name": "半导体", "aliases": ("芯片", "集成电路")},
    "881122": {"name": "元件", "aliases": ("电子元件",)},
    "881123": {"name": "光学光电子", "aliases": ("光学", "光电子")},
    "881124": {"name": "消费电子", "aliases": ("消费电子",)},
    "881125": {"name": "乘用车", "aliases": ("汽车整车", "乘用车")},
    "881126": {"name": "商用车", "aliases": ("商用车",)},
    "881128": {"name": "汽车服务及零部件", "aliases": ("汽车服务", "汽车零部件", "汽配")},
    "881129": {"name": "通信设备", "aliases": ("通信设备", "通信")},
    "881130": {"name": "计算机设备", "aliases": ("计算机", "软件", "云计算")},
    "881131": {"name": "白色家电", "aliases": ("白色家电",)},
    "881132": {"name": "黑色家电", "aliases": ("黑色家电",)},
    "881133": {"name": "饮料", "aliases": ("饮料乳品", "白酒", "酒")},
    "881134": {"name": "食品加工", "aliases": ("食品饮料", "食品")},
    "881135": {"name": "纺织制造", "aliases": ("纺织制造", "纺织")},
    "881136": {"name": "服装家纺", "aliases": ("服装家纺", "服装")},
    "881137": {"name": "造纸", "aliases": ("造纸",)},
    "881138": {"name": "包装印刷", "aliases": ("包装印刷", "印刷")},
    "881139": {"name": "家居用品", "aliases": ("家居", "家用轻工")},
    "881140": {"name": "化学制药", "aliases": ("化学制药",)},
    "881141": {"name": "生物制品", "aliases": ("生物医药", "生物制品")},
    "881142": {"name": "医疗器械", "aliases": ("医疗器械",)},
    "881143": {"name": "医疗服务", "aliases": ("医疗服务",)},
    "881144": {"name": "中药", "aliases": ("中药",)},
    "881145": {"name": "电力", "aliases": ("公用事业", "绿色电力", "电力设备")},
    "881146": {"name": "燃气", "aliases": ("燃气",)},
    "881148": {"name": "港口航运", "aliases": ("港口", "航运")},
    "881149": {"name": "铁路公路", "aliases": ("铁路", "公路", "交通运输")},
    "881151": {"name": "航空机场", "aliases": ("航空", "机场")},
    "881152": {"name": "物流", "aliases": ("物流")},
    "881153": {"name": "房地产开发", "aliases": ("房地产", "地产")},
    "881155": {"name": "银行", "aliases": ("银行业",)},
    "881156": {"name": "保险", "aliases": ("保险业",)},
    "881157": {"name": "证券", "aliases": ("券商",)},
    "881158": {"name": "一般零售", "aliases": ("零售", "商业百货")},
    "881159": {"name": "专业服务", "aliases": ("商务服务",)},
    "881160": {"name": "旅游及景区", "aliases": ("旅游", "酒店餐饮", "酒店")},
    "881162": {"name": "通信服务", "aliases": ("通信服务", "5G")},
    "881164": {"name": "传媒", "aliases": ("传媒", "文化")},
    "881165": {"name": "综合", "aliases": ("综合",)},
    "881166": {"name": "航天装备", "aliases": ("军工", "国防军工", "航天")},
    "881167": {"name": "玻璃玻纤", "aliases": ("玻璃",)},
    "881168": {"name": "有色金属", "aliases": ("有色", "金属")},
    "881169": {"name": "贵金属", "aliases": ("黄金", "贵金属")},
    "881170": {"name": "小金属", "aliases": ("小金属",)},
    "881171": {"name": "自动化设备", "aliases": ("自动化", "工业母机")},
    "881172": {"name": "电子化学品", "aliases": ("电子化学品",)},
    "881173": {"name": "家电零部件", "aliases": ("家用电器", "家电")},
    "881174": {"name": "小家电", "aliases": ("小家电",)},
    "881175": {"name": "医药商业", "aliases": ("医药商业",)},
    "881177": {"name": "互联网电商", "aliases": ("互联网电商", "电商")},
    "881178": {"name": "教育", "aliases": ("教育",)},
    "881179": {"name": "文化体育及专业服务", "aliases": ("体育", "专业服务")},
    "881180": {"name": "炼化及贸易", "aliases": ("炼化",)},
    "881181": {"name": "环境治理", "aliases": ("环保", "环境保护")},
    "881182": {"name": "美容护理", "aliases": ("美容", "个护用品")},
    "881263": {"name": "化肥", "aliases": ("化肥", "农化")},
    "881264": {"name": "化纤", "aliases": ("化纤",)},
    "881265": {"name": "塑料", "aliases": ("塑料",)},
    "881266": {"name": "橡胶", "aliases": ("橡胶", "轮胎")},
    "881267": {"name": "能源金属", "aliases": ("能源金属", "锂")},
    "881268": {"name": "工程机械", "aliases": ("工程机械",)},
    "881269": {"name": "轨交设备", "aliases": ("轨交设备", "轨道交通")},
    "881270": {"name": "电子", "aliases": ("电子",)},
    "881271": {"name": "软件开发", "aliases": ("软件开发", "人工智能")},
    "881272": {"name": "IT服务", "aliases": ("IT服务", "信息技术")},
    "881273": {"name": "白酒", "aliases": ("白酒",)},
    "881274": {"name": "影视院线", "aliases": ("影视", "院线")},
    "881275": {"name": "游戏", "aliases": ("游戏", "动漫")},
    "881276": {"name": "军工", "aliases": ("军工",)},
    "881277": {"name": "电机", "aliases": ("电机",)},
    "881278": {"name": "电网设备", "aliases": ("电网",)},
    "881279": {"name": "光伏设备", "aliases": ("光伏",)},
    "881280": {"name": "风电设备", "aliases": ("风电",)},
    "881281": {"name": "电池", "aliases": ("电池", "储能", "锂电")},
    "881282": {"name": "电源设备", "aliases": ("电源设备",)},
    "881283": {"name": "多元金融", "aliases": ("多元金融",)},
    "881284": {"name": "环境治理", "aliases": ("环境治理",)},
}


POLICY_TARGET_SUBSETS: dict[str, tuple[str, ...]] = {
    "agriculture": ("881101", "881102", "881103"),
    "agri_machinery": ("881118",),
    "feed": ("881102", "881103"),
    "seed": ("881101",),
    "vet_drug": ("881140", "881142", "881143"),
    "aquatic": ("881102", "881103"),
    "grain": ("881101", "881103"),
    "livestock": ("881102",),
    "automotive": ("881125", "881126", "881128"),
    "new_energy": ("881279", "881280", "881281", "881282"),
    "technology": ("881121", "881129", "881130", "881162", "881271", "881272"),
    "healthcare": ("881140", "881141", "881142", "881143", "881144", "881175"),
    "finance": ("881153", "881155", "881156", "881157", "881283"),
}

POLICY_TARGET_NAME_TO_ID: dict[str, str] = {
    "农业": "agriculture",
    "农林牧渔": "agriculture",
    "汽车": "automotive",
    "汽车行业": "automotive",
    "新能源汽车": "new_energy",
    "新能源": "new_energy",
    "科技": "technology",
    "医药": "healthcare",
    "医疗": "healthcare",
    "金融": "finance",
}

DEFAULT_POLICY_THEMES: tuple[dict[str, Any], ...] = (
    {"theme_id": "agriculture", "name": "农业", "target_ids": ["agriculture"]},
    {"theme_id": "automotive", "name": "汽车", "target_ids": ["automotive"]},
    {"theme_id": "new_energy", "name": "新能源", "target_ids": ["new_energy"]},
    {"theme_id": "technology", "name": "科技", "target_ids": ["technology"]},
)

# AKShare's allocation endpoint reports broad national-economic sectors,
# while the factor lane uses THS-style detail codes.  These are explicit
# research mappings; an unmapped broad sector remains unknown.
ALLOCATION_SECTOR_TO_INDUSTRY_CODES: dict[str, tuple[str, ...]] = {
    "农林牧渔业": POLICY_TARGET_SUBSETS["agriculture"],
    "农、林、牧、渔业": POLICY_TARGET_SUBSETS["agriculture"],
    "金融业": ("881155", "881156", "881157", "881283"),
    "房地产业": ("881153",),
    "采矿业": ("881105", "881107", "881112", "881168"),
    "信息传输、软件和信息技术服务业": ("881129", "881130", "881162", "881271", "881272"),
    "电力、热力、燃气及水生产和供应业": ("881145",),
    "批发和零售业": ("881158",),
    "交通运输、仓储和邮政业": ("881148", "881149", "881152"),
    "建筑业": ("881116",),
    "水利、环境和公共设施管理业": ("881181", "881284"),
    "租赁和商务服务业": ("881159",),
    "住宿和餐饮业": ("881160",),
    "文化、体育和娱乐业": ("881164", "881274", "881275"),
    "科学研究和技术服务业": ("881179",),
    "卫生和社会工作": ("881175", "881143"),
}


def industry_codes_for_name(value: object) -> tuple[str, ...]:
    text = str(value or "").strip()
    if not text:
        return ()
    if re.fullmatch(r"881\d{3}", text):
        return (text,)
    if text in ALLOCATION_SECTOR_TO_INDUSTRY_CODES:
        return ALLOCATION_SECTOR_TO_INDUSTRY_CODES[text]
    for code, definition in INDUSTRY_DEFINITIONS.items():
        if text == definition["name"] or text in definition["aliases"]:
            return (code,)
    if text in {"汽车", "汽车行业", "汽车制造业"}:
        return POLICY_TARGET_SUBSETS["automotive"]
    if text in {"农业", "农林牧渔业", "农、林、牧、渔业"}:
        return POLICY_TARGET_SUBSETS["agriculture"]
    if "新能源汽车" in text:
        return POLICY_TARGET_SUBSETS["new_energy"]
    if "汽车" in text:
        return POLICY_TARGET_SUBSETS["automotive"]
    if "农业" in text or "种植" in text:
        return ("881101",)
    if "养殖" in text or "畜牧" in text:
        return ("881102",)
    return ()


def industry_codes_for_target(value: object) -> tuple[str, ...]:
    text = str(value or "").strip()
    if not text:
        return ()
    direct = re.findall(r"881\d{3}", text)
    if direct:
        return tuple(dict.fromkeys(direct))
    subset_id = text if text in POLICY_TARGET_SUBSETS else POLICY_TARGET_NAME_TO_ID.get(text)
    if subset_id:
        return POLICY_TARGET_SUBSETS[subset_id]
    return industry_codes_for_name(text)


@dataclass(frozen=True)
class FundRecord:
    code: str
    name: str
    fund_type: str
    share_class: str | None = None
    rank: int | None = None
    as_of: str | None = None
    source: str = "akshare.fund_open_fund_rank_em"
    response_hash: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", normalize_fund_code(self.code))
        if self.share_class is None:
            object.__setattr__(self, "share_class", _share_class(self.name))

    def to_dict(self) -> dict[str, Any]:
        return {
            "fund_code": self.code,
            "fund_name": self.name,
            "fund_type": self.fund_type,
            "share_class": self.share_class,
            "rank": self.rank,
            "as_of": self.as_of,
            "source": self.source,
            "response_hash": self.response_hash,
        }

    @property
    def fund_code(self) -> str:
        return self.code

    @property
    def fund_name(self) -> str:
        return self.name


def _fund_record(row: Mapping[str, Any], *, source: str = "akshare.fund_open_fund_rank_em", response_hash_value: str = "") -> FundRecord:
    code = _field(row, "fund_code", "基金代码", "代码", "code")
    name = _field(row, "fund_name", "基金简称", "基金名称", "名称", "name")
    fund_type = _field(row, "fund_type", "基金类型", "类型", "类别") or ""
    rank_value = _number(_field(row, "rank", "序号"))
    return FundRecord(
        code=normalize_fund_code(code),
        name=str(name or "").strip(),
        fund_type=str(fund_type).strip(),
        rank=int(rank_value) if rank_value is not None else None,
        as_of=_date_text(_field(row, "as_of", "日期", "date")),
        source=source,
        response_hash=response_hash_value,
    )


def _is_mixed_equity(fund_type: str, name: str) -> bool:
    text = re.sub(r"[\s_]+", "", str(fund_type or "")).lower()
    if ("混合型" in text or "mixed" in text) and ("偏股" in text or "equity" in text or "stock" in text):
        return True
    return text in {"混合型-偏股", "混合型偏股", "mixed-equity"}


def filter_mixed_equity_funds(rows: Any) -> list[FundRecord]:
    """Freeze only ``混合型-偏股`` records without merging A/C shares."""

    result: list[FundRecord] = []
    seen: set[str] = set()
    for raw in _records(rows):
        try:
            record = _fund_record(raw)
        except RosterError:
            raise
        if not _is_mixed_equity(record.fund_type, record.name):
            continue
        if not record.name:
            raise RosterError(f"fund {record.code} has no name")
        if record.code in seen:
            raise RosterError(f"duplicate eligible fund code: {record.code}")
        seen.add(record.code)
        result.append(record)
    return result


def freeze_mixed_equity_funds(rows: Any) -> list[FundRecord]:
    return filter_mixed_equity_funds(rows)


freeze_mixed_equity_roster = freeze_mixed_equity_funds


def build_roster_manifest(records: Sequence[FundRecord], *, source_response_hash: str = "") -> dict[str, Any]:
    codes = [record.code for record in records]
    return {
        "schema_version": SCHEMA_VERSION,
        "classification_version": CLASSIFICATION_VERSION,
        "industry_dictionary_version": INDUSTRY_DICTIONARY_VERSION,
        "expected_count": len(records),
        "fund_codes": codes,
        "fund_code_hash": response_hash(codes),
        "share_class_counts": {
            "A": sum(record.share_class == "A" for record in records),
            "C": sum(record.share_class == "C" for record in records),
            "other": sum(record.share_class not in {"A", "C"} for record in records),
        },
        "source_response_hash": source_response_hash,
        **RESEARCH_FLAGS,
    }


@dataclass(frozen=True)
class IndustryExposure:
    industry_code: str
    weight_pct: float | None
    report_date: str | None
    evidence_type: str
    source: str
    response_hash: str
    evidence_complete: bool = False
    explicit_zero: bool = False
    mapping_note: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "industry_code", normalize_industry_code(self.industry_code))

    def to_dict(self) -> dict[str, Any]:
        return {
            "industry_code": self.industry_code,
            "weight_pct": self.weight_pct,
            "report_date": self.report_date,
            "evidence_type": self.evidence_type,
            "source": self.source,
            "response_hash": self.response_hash,
            "evidence_complete": self.evidence_complete,
            "explicit_zero": self.explicit_zero,
            "mapping_note": self.mapping_note,
        }


@dataclass(frozen=True)
class ClassificationResult:
    fund_code: str
    status: str
    evidence_type: str
    exposures: tuple[IndustryExposure, ...] = ()
    report_date: str | None = None
    source: str = ""
    response_hash: str = ""
    evidence_complete: bool = False
    warnings: tuple[str, ...] = ()
    error_code: str | None = None
    error_message: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "fund_code", normalize_fund_code(self.fund_code))
        if self.status not in {"resolved", "partial", "unknown", "failed"}:
            raise ClassificationError(f"invalid classification status: {self.status}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "fund_code": self.fund_code,
            "status": self.status,
            "evidence_type": self.evidence_type,
            "exposures": [item.to_dict() for item in self.exposures],
            "report_date": self.report_date,
            "source": self.source,
            "response_hash": self.response_hash,
            "evidence_complete": self.evidence_complete,
            "warnings": list(self.warnings),
            "error_code": self.error_code,
            "error_message": self.error_message,
            **RESEARCH_FLAGS,
        }


def _allocation_code(row: Mapping[str, Any]) -> tuple[str, ...]:
    explicit = _field(row, "industry_code", "行业代码", "ths_code", "THS代码")
    if explicit not in (None, "") and str(explicit).strip().lower() not in {"nan", "none", "null"}:
        try:
            return (normalize_industry_code(explicit),)
        except ClassificationError:
            return ()
    return industry_codes_for_name(_field(row, "industry_name", "行业类别", "行业名称", "industry", "sector"))


def _weight(row: Mapping[str, Any]) -> float | None:
    return _number(_field(row, "weight_pct", "占净值比例", "占净值比", "权重", "weight", "比例", "占比", "pct"))


def _latest_rows(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    latest = _latest_date(rows)
    if latest is None:
        return [dict(row) for row in rows]
    selected = []
    for row in rows:
        row_date = _date_text(_field(row, "report_date", "报告日期", "截止时间", "日期", "季度", "date"))
        if row_date is None or row_date == latest:
            selected.append(dict(row))
    return selected


def _parse_exposures(
    rows: Any,
    *,
    evidence_type: str,
    source: str,
    source_hash: str,
    complete: bool | None,
    holding_lookup: Mapping[str, Any] | Callable[[Mapping[str, Any]], Any] | None = None,
) -> tuple[tuple[IndustryExposure, ...], bool, tuple[str, ...], str | None, str]:
    raw_rows = _latest_rows(_records(rows))
    if not raw_rows:
        return (), False, (), None, source_hash
    hash_value = source_hash or response_hash(raw_rows)
    latest_report_date = _latest_date(raw_rows)
    totals: dict[str, float | None] = {}
    explicit_zero: dict[str, bool] = {}
    notes: dict[str, set[str]] = {}
    warnings: list[str] = []
    for row in raw_rows:
        codes = _allocation_code(row)
        if not codes and holding_lookup is not None:
            candidate: Any = None
            if callable(holding_lookup):
                candidate = holding_lookup(row)
            else:
                candidate = holding_lookup.get(
                    str(_field(row, "股票代码", "stock_code", "code") or "").strip()
                )
                if candidate is None:
                    candidate = holding_lookup.get(str(_field(row, "股票名称", "stock_name", "name") or "").strip())
            if isinstance(candidate, str):
                codes = industry_codes_for_target(candidate)
            elif isinstance(candidate, (list, tuple, set)):
                codes = tuple(
                    code for item in candidate
                    for code in (industry_codes_for_target(item) or ())
                )
        if not codes:
            warnings.append("unmapped_industry_row")
            continue
        weight = _weight(row)
        if weight is None:
            warnings.append("missing_weight")
        share = weight / len(codes) if weight is not None and codes else None
        for code in dict.fromkeys(codes):
            if code not in totals:
                totals[code] = share
            elif totals[code] is not None and share is None:
                totals[code] = None
            elif totals[code] is not None and share is not None:
                totals[code] += share
            explicit_zero[code] = explicit_zero.get(code, False) or share == 0.0
            notes.setdefault(code, set()).update(
                str(value)
                for value in (
                    _field(row, "mapping_note", "映射说明"),
                )
                if value
            )
    if not totals:
        return (), False, tuple(sorted(set(warnings))), latest_report_date, hash_value
    is_complete = (
        bool(complete) and not warnings
        if complete is not None
        else not warnings and all(value is not None for value in totals.values())
    )
    exposures = tuple(
        IndustryExposure(
            industry_code=code,
            weight_pct=None if value is None else round(value, 8),
            report_date=latest_report_date,
            evidence_type=evidence_type,
            source=source,
            response_hash=hash_value,
            evidence_complete=is_complete,
            explicit_zero=bool(explicit_zero.get(code) and value == 0.0),
            mapping_note="; ".join(sorted(notes.get(code, set()))) or None,
        )
        for code, value in sorted(totals.items())
    )
    return exposures, is_complete, tuple(sorted(set(warnings))), latest_report_date, hash_value


NAME_WEAK_TAGS: dict[str, tuple[str, ...]] = {
    "汽车": POLICY_TARGET_SUBSETS["automotive"],
    "乘用车": ("881125",),
    "商用车": ("881126",),
    "汽配": ("881128",),
    "农业": POLICY_TARGET_SUBSETS["agriculture"],
    "种业": ("881101",),
    "养殖": ("881102",),
    "新能源": POLICY_TARGET_SUBSETS["new_energy"],
    "光伏": ("881279",),
    "风电": ("881280",),
    "电池": ("881281",),
    "半导体": ("881121",),
    "芯片": ("881121",),
    "医药": POLICY_TARGET_SUBSETS["healthcare"],
}


def _name_tags(name: str) -> tuple[str, ...]:
    text = str(name or "")
    codes: list[str] = []
    for keyword, values in NAME_WEAK_TAGS.items():
        if keyword in text:
            codes.extend(values)
    return tuple(dict.fromkeys(codes))


def classify_fund_evidence(
    fund_code: object,
    fund_name: str = "",
    *,
    industry_allocation: Any = None,
    holdings: Any = None,
    source: str = "",
    response_hash_value: str = "",
    allocation_complete: bool | None = None,
    holdings_complete: bool | None = None,
    holding_industry_lookup: Mapping[str, Any] | Callable[[Mapping[str, Any]], Any] | None = None,
    source_error: BaseException | None = None,
) -> ClassificationResult:
    """Classify using allocation, then look-through holdings, then name tags.

    A name tag is deliberately partial and has no synthetic zero weight.  An
    empty/unsupported result is ``unknown``; it is never represented as a
    no-exposure result.
    """

    code = normalize_fund_code(fund_code)
    if source_error is not None and industry_allocation is None and holdings is None:
        hash_value = response_hash_value or response_hash({
            "fund_code": code,
            "source": source,
            "error_type": type(source_error).__name__,
            "error": str(source_error),
        })
        return ClassificationResult(
            fund_code=code,
            status="failed",
            evidence_type="fetch_failed",
            source=source,
            response_hash=hash_value,
            error_code=type(source_error).__name__,
            error_message=str(source_error),
        )

    if _records(industry_allocation):
        exposures, complete, warnings, report_date, hash_value = _parse_exposures(
            industry_allocation,
            evidence_type="industry_allocation",
            source=source or "akshare.fund_portfolio_industry_allocation_em",
            source_hash=response_hash_value,
            complete=allocation_complete,
        )
        if exposures:
            return ClassificationResult(
                fund_code=code,
                status="resolved" if complete else "partial",
                evidence_type="industry_allocation",
                exposures=exposures,
                report_date=report_date,
                source=source or "akshare.fund_portfolio_industry_allocation_em",
                response_hash=hash_value,
                evidence_complete=complete,
                warnings=warnings,
            )

    if _records(holdings):
        exposures, complete, warnings, report_date, hash_value = _parse_exposures(
            holdings,
            evidence_type="holdings_lookthrough",
            source=source or "akshare.fund_portfolio_hold_em",
            source_hash=response_hash_value,
            complete=holdings_complete,
            holding_lookup=holding_industry_lookup,
        )
        if exposures:
            return ClassificationResult(
                fund_code=code,
                status="resolved" if complete else "partial",
                evidence_type="holdings_lookthrough",
                exposures=exposures,
                report_date=report_date,
                source=source or "akshare.fund_portfolio_hold_em",
                response_hash=hash_value,
                evidence_complete=complete,
                warnings=warnings,
            )

    tags = _name_tags(fund_name)
    if tags:
        hash_value = response_hash_value or response_hash({"fund_code": code, "fund_name": fund_name})
        exposures = tuple(
            IndustryExposure(
                industry_code=industry_code,
                weight_pct=None,
                report_date=None,
                evidence_type="name_weak_label",
                source=source or "fund_name_weak_label",
                response_hash=hash_value,
                evidence_complete=False,
                explicit_zero=False,
            )
            for industry_code in tags
        )
        return ClassificationResult(
            fund_code=code,
            status="partial",
            evidence_type="name_weak_label",
            exposures=exposures,
            source=source or "fund_name_weak_label",
            response_hash=hash_value,
            evidence_complete=False,
            warnings=("name_only_weak_evidence",),
        )

    hash_value = response_hash_value or response_hash({
        "fund_code": code,
        "fund_name": fund_name,
        "source": source,
        "status": "unknown",
    })
    return ClassificationResult(
        fund_code=code,
        status="unknown",
        evidence_type="no_evidence",
        source=source,
        response_hash=hash_value,
        warnings=("no_classification_evidence",),
    )


classify_fund = classify_fund_evidence
classify_fund_exposure = classify_fund_evidence


def policy_relationship(
    weight_pct: float | None,
    *,
    evidence_status: str = "resolved",
    explicit_zero: bool = False,
    complete_evidence: bool = False,
) -> str:
    """Map observed exposure to the policy relationship thresholds."""

    if evidence_status in {"unknown", "failed"} or weight_pct is None:
        return "unknown"
    weight = float(weight_pct)
    if weight < 0:
        raise ClassificationError("exposure weight cannot be negative")
    if weight >= 20:
        return "direct"
    if weight >= 5:
        return "related"
    if weight > 0:
        return "weak"
    if explicit_zero and complete_evidence:
        return "none"
    return "unknown"


classify_policy_relationship = policy_relationship


def _result_mapping(result: ClassificationResult | Mapping[str, Any]) -> tuple[str, str, list[Mapping[str, Any]], bool]:
    if isinstance(result, ClassificationResult):
        return result.fund_code, result.status, [item.to_dict() for item in result.exposures], result.evidence_complete
    code = normalize_fund_code(result.get("fund_code") or result.get("code"))
    return code, str(result.get("status") or "unknown"), [item for item in result.get("exposures", []) if isinstance(item, Mapping)], bool(result.get("evidence_complete"))


def _claim_identity(claim: Mapping[str, Any]) -> tuple[str, str]:
    claim_id = str(claim.get("claim_id") or claim.get("policy_claim_id") or claim.get("id") or "").strip()
    policy_id = str(claim.get("policy_id") or claim.get("policy") or claim_id).strip()
    return policy_id, claim_id


def claim_target_industries(
    claim: Mapping[str, Any],
    *,
    mapping_overrides: Iterable[Mapping[str, Any]] = (),
) -> tuple[str, ...]:
    claim = _mapping(claim)
    policy_id, claim_id = _claim_identity(claim)
    codes: list[str] = []
    target_type = str(claim.get("target_type") or "").strip().lower()
    target_is_industry = target_type not in {
        "actor", "administrative_actor", "agency", "government", "department"
    }
    for key in ("industry_codes", "target_industry_codes", "industry_code"):
        value = claim.get(key)
        if isinstance(value, str):
            value = [value]
        if isinstance(value, (list, tuple, set)):
            for item in value:
                codes.extend(industry_codes_for_target(item))
    if target_is_industry:
        for key in ("target_id", "target_name", "target_raw", "target", "sector"):
            value = claim.get(key)
            if isinstance(value, (list, tuple, set)):
                for item in value:
                    codes.extend(industry_codes_for_target(item))
            elif value:
                codes.extend(industry_codes_for_target(value))
    attributes = claim.get("attributes")
    if isinstance(attributes, Mapping):
        for key in ("industry_codes", "target_industry_codes", "target_id", "target_name"):
            value = attributes.get(key)
            if value:
                if isinstance(value, (list, tuple, set)):
                    for item in value:
                        codes.extend(industry_codes_for_target(item))
                else:
                    codes.extend(industry_codes_for_target(value))
    for override in mapping_overrides:
        if not isinstance(override, Mapping):
            continue
        if str(override.get("policy_id") or "") not in {"", policy_id}:
            continue
        if str(override.get("claim_id") or "") not in {"", claim_id}:
            continue
        code = override.get("industry_code")
        if code:
            codes.extend(industry_codes_for_target(code))
    return tuple(dict.fromkeys(code for code in codes if re.fullmatch(r"881\d{3}", code)))


def classify_policy_claim_funds(
    claim: Mapping[str, Any],
    fund_results: Iterable[ClassificationResult | Mapping[str, Any]] | Mapping[str, ClassificationResult | Mapping[str, Any]],
    *,
    target_codes: Sequence[str] | None = None,
    mapping_overrides: Iterable[Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    """Produce a claim-by-fund table without a market-wide fallback."""

    claim = _mapping(claim)
    policy_id, claim_id = _claim_identity(claim)
    codes = tuple(target_codes or claim_target_industries(claim, mapping_overrides=mapping_overrides))
    values = fund_results.values() if isinstance(fund_results, Mapping) else fund_results
    output: list[dict[str, Any]] = []
    for raw in values:
        fund_code, status, exposures, complete = _result_mapping(raw)
        matching = [
            exposure for exposure in exposures
            if str(exposure.get("industry_code") or "") in codes
        ]
        known_weights = [
            float(exposure["weight_pct"])
            for exposure in matching
            if exposure.get("weight_pct") is not None
        ]
        weight = sum(known_weights) if known_weights else None
        explicit_zero = bool(matching) and all(
            bool(exposure.get("explicit_zero")) for exposure in matching
        )
        relationship = policy_relationship(
            weight,
            evidence_status=status if codes else "unknown",
            explicit_zero=explicit_zero,
            complete_evidence=complete and bool(matching),
        )
        output.append(
            {
                "policy_id": policy_id,
                "claim_id": claim_id,
                "claim_ref": claim_id,
                "fund_code": fund_code,
                "industry_codes": list(codes),
                "weight_pct": None if weight is None else round(weight, 8),
                "relationship": relationship,
                "evidence_status": status if codes else "unknown",
                "evidence_type": sorted({str(item.get("evidence_type") or "") for item in matching if item.get("evidence_type")}),
            }
        )
    return output


def aggregate_policy_theme(
    theme: Mapping[str, Any],
    claims: Iterable[Mapping[str, Any]],
    fund_results: Iterable[ClassificationResult | Mapping[str, Any]] | Mapping[str, ClassificationResult | Mapping[str, Any]],
    *,
    mapping_overrides: Iterable[Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    """Aggregate claim relationships while retaining every claim reference."""

    theme_id = str(theme.get("theme_id") or theme.get("id") or theme.get("name") or "").strip()
    if isinstance(fund_results, Mapping):
        fund_values = list(fund_results.values())
    else:
        fund_values = list(fund_results)
    theme_codes: list[str] = []
    for key in ("industry_codes", "target_ids", "target_names", "subset_ids"):
        values = theme.get(key) or []
        if isinstance(values, str):
            values = [values]
        for value in values:
            theme_codes.extend(industry_codes_for_target(value))
    rows: list[dict[str, Any]] = []
    for claim in claims:
        claim = _mapping(claim)
        claim_codes = claim_target_industries(claim, mapping_overrides=mapping_overrides)
        if theme_codes:
            claim_codes = tuple(code for code in claim_codes if code in set(theme_codes))
        if claim_codes:
            rows.extend(
                classify_policy_claim_funds(
                    claim,
                    fund_values,
                    target_codes=claim_codes,
                    mapping_overrides=mapping_overrides,
                )
            )
    grouped: dict[str, dict[str, Any]] = {}
    priority = {"unknown": 0, "none": 1, "weak": 2, "related": 3, "direct": 4}
    for row in rows:
        fund_code = row["fund_code"]
        current = grouped.setdefault(
            fund_code,
            {
                "theme_id": theme_id,
                "theme_version": POLICY_THEME_VERSION,
                "fund_code": fund_code,
                "relationship": "unknown",
                "weight_pct": None,
                "evidence_status": "unknown",
                "claim_refs": [],
            },
        )
        if row["claim_id"] not in current["claim_refs"]:
            current["claim_refs"].append(row["claim_id"])
        if priority[row["relationship"]] > priority[current["relationship"]]:
            current["relationship"] = row["relationship"]
        if row["weight_pct"] is not None:
            current["weight_pct"] = max(float(current["weight_pct"] or 0), float(row["weight_pct"]))
        if row["evidence_status"] == "resolved":
            current["evidence_status"] = "resolved"
        elif current["evidence_status"] == "unknown":
            current["evidence_status"] = row["evidence_status"]
    return sorted(grouped.values(), key=lambda row: row["fund_code"])


@dataclass(frozen=True)
class OfficialPolicyLaneConfig:
    base_url: str = OFFICIAL_POLICY_BASE_URL
    model: str = OFFICIAL_POLICY_MODEL
    reasoning_effort: str = OFFICIAL_POLICY_REASONING_EFFORT
    api_key_env: str = OFFICIAL_POLICY_API_KEY_ENV
    lane: str = OFFICIAL_POLICY_LANE
    expected_count: int = OFFICIAL_POLICY_REEXTRACT_COUNT

    def __post_init__(self) -> None:
        if self.base_url != OFFICIAL_POLICY_BASE_URL or self.model != OFFICIAL_POLICY_MODEL or self.reasoning_effort != "high":
            raise ClassificationError("official policy lane configuration drift")
        if self.api_key_env != OFFICIAL_POLICY_API_KEY_ENV:
            raise ClassificationError("official policy lane must use its dedicated credential environment")
        if self.lane != OFFICIAL_POLICY_LANE or self.expected_count != OFFICIAL_POLICY_REEXTRACT_COUNT:
            raise ClassificationError("official policy lane must remain the fixed 500-item lane")

    def to_dict(self) -> dict[str, Any]:
        return {
            "base_url": self.base_url,
            "model": self.model,
            "reasoning_effort": self.reasoning_effort,
            "api_key_env": self.api_key_env,
            "lane": self.lane,
            "expected_count": self.expected_count,
        }


def official_policy_api_key(config: OfficialPolicyLaneConfig | None = None) -> str:
    """Read the official-lane credential from one environment variable."""

    lane = config or OfficialPolicyLaneConfig()
    value = os.environ.get(lane.api_key_env, "").strip()
    if not value:
        raise ClassificationError(f"missing official policy credential: {lane.api_key_env}")
    return value


def freeze_official_policy_claims(claims: Iterable[Mapping[str, Any]], *, expected_count: int = OFFICIAL_POLICY_REEXTRACT_COUNT) -> list[dict[str, Any]]:
    values = [dict(item) for item in claims if isinstance(item, Mapping)]
    values.sort(key=lambda item: str(item.get("claim_id") or item.get("candidate_id") or item.get("id") or ""))
    if len(values) != expected_count:
        raise ClassificationError(f"need exactly {expected_count} frozen policy items, found {len(values)}")
    ids = [str(item.get("claim_id") or item.get("candidate_id") or item.get("id") or "") for item in values]
    if not all(ids) or len(set(ids)) != len(ids):
        raise ClassificationError("frozen policy items must have unique IDs")
    return values


def build_official_policy_reextract_config(claims: Iterable[Mapping[str, Any]]) -> OfficialPolicyLaneConfig:
    freeze_official_policy_claims(claims)
    return OfficialPolicyLaneConfig()


@dataclass(frozen=True)
class ReextractSummary:
    expected_count: int
    processed_count: int
    failed_count: int
    output_path: str
    complete: bool
    red_head_count: int = 0
    skipped_non_red_head_count: int = 0
    luna_call_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "expected_count": self.expected_count,
            "processed_count": self.processed_count,
            "failed_count": self.failed_count,
            "output_path": self.output_path,
            "complete": self.complete,
            "red_head_count": self.red_head_count,
            "skipped_non_red_head_count": self.skipped_non_red_head_count,
            "luna_call_count": self.luna_call_count,
            **RESEARCH_FLAGS,
        }


def run_official_policy_reextract(
    claims: Iterable[Mapping[str, Any]],
    *,
    extractor: Callable[[Mapping[str, Any], OfficialPolicyLaneConfig], Mapping[str, Any]],
    output_path: Path | str,
    resume: bool = True,
    red_head_decisions: Mapping[str, Mapping[str, Any]] | None = None,
) -> ReextractSummary:
    """Run the fixed official lane; errors never fall through to SiliconFlow.

    When ``red_head_decisions`` is supplied, non-red-head records are persisted
    as skips and never reach ``extractor``.  The input count remains 500 so the
    manifest accounts for every frozen record.
    """

    frozen = freeze_official_policy_claims(claims)
    config = OfficialPolicyLaneConfig()
    path = Path(output_path)
    existing: dict[str, dict[str, Any]] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = json.loads(line)
                if isinstance(item, dict):
                    record_id = str(item.get("record_id") or "")
                    if record_id in existing and existing[record_id].get("input_hash") != item.get("input_hash"):
                        raise ClassificationConflictError(f"official policy record conflict: {record_id}")
                    existing[record_id] = item
    records: list[dict[str, Any]] = []
    red_head_count = 0
    skipped_count = 0
    luna_call_count = 0
    for claim in frozen:
        record_id = str(claim.get("claim_id") or claim.get("candidate_id") or claim.get("id"))
        prior = existing.get(record_id)
        input_hash = response_hash(claim)
        if prior is not None and prior.get("input_hash") not in (None, input_hash):
            raise ClassificationConflictError(f"official policy input conflict: {record_id}")
        decision = None
        if red_head_decisions is not None:
            decision = dict(red_head_decisions.get(record_id) or {
                "is_red_head": False,
                "decision": "not_red_head",
                "reason_codes": ["red_head_decision_missing"],
                "decision_version": "unknown",
            })
            if bool(decision.get("is_red_head")):
                red_head_count += 1
            else:
                skipped_count += 1
            if prior is not None and prior.get("red_head_decision") is not None:
                if canonical_json(prior["red_head_decision"]) != canonical_json(decision):
                    raise ClassificationConflictError(f"red-head decision conflict: {record_id}")
        can_reuse = (
            resume
            and prior is not None
            and prior.get("status") != "failed"
            and (
                red_head_decisions is None
                or prior.get("red_head_decision") is not None
            )
        )
        if can_reuse:
            records.append(prior)
            continue
        attempt = int(prior.get("attempt", 0)) + 1 if prior else 1
        if decision is not None and not bool(decision.get("is_red_head")):
            records.append({
                "record_id": record_id,
                "input_hash": input_hash,
                "lane": OFFICIAL_POLICY_LANE,
                "attempt": attempt,
                "status": "skipped_non_red_head",
                "luna_called": False,
                "red_head_decision": decision,
                "config": config.to_dict(),
                **RESEARCH_FLAGS,
            })
            continue
        luna_call_count += 1
        try:
            result = dict(extractor(claim, config))
            result.update({"record_id": record_id, "input_hash": input_hash, "lane": OFFICIAL_POLICY_LANE, "config": config.to_dict(), "attempt": attempt, "luna_called": True, **({"red_head_decision": decision} if decision is not None else {}), **RESEARCH_FLAGS})
        except Exception as exc:  # one item must not abort the whole research batch
            result = {
                "record_id": record_id,
                "input_hash": input_hash,
                "lane": OFFICIAL_POLICY_LANE,
                "attempt": attempt,
                "status": "failed",
                "luna_called": True,
                **({"red_head_decision": decision} if decision is not None else {}),
                "error_type": type(exc).__name__,
                "error": str(exc),
                "config": config.to_dict(),
                **RESEARCH_FLAGS,
            }
        records.append(result)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing_lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    known = {
        (str(json.loads(line).get("record_id") or ""), str(json.loads(line).get("input_hash") or ""), str(json.loads(line).get("attempt") or ""))
        for line in existing_lines
        if line.strip()
    }
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        for record in records:
            key = (str(record["record_id"]), str(record.get("input_hash") or ""), str(record.get("attempt") or ""))
            if key in known:
                continue
            handle.write(canonical_json(record) + "\n")
            known.add(key)
    failed = sum(record.get("status") == "failed" for record in records)
    if red_head_decisions is None:
        red_head_count = len(records)
    return ReextractSummary(
        expected_count=len(frozen),
        processed_count=len(records),
        failed_count=failed,
        output_path=str(path),
        complete=len(records) == len(frozen) and failed == 0,
        red_head_count=red_head_count,
        skipped_non_red_head_count=skipped_count,
        luna_call_count=luna_call_count,
    )


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    classification_version TEXT NOT NULL,
    industry_dictionary_version TEXT NOT NULL,
    source_lane TEXT NOT NULL,
    status TEXT NOT NULL,
    expected_count INTEGER NOT NULL,
    processed_count INTEGER NOT NULL DEFAULT 0,
    success_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    manifest_path TEXT,
    manifest_hash TEXT,
    research_only INTEGER NOT NULL DEFAULT 1,
    gate_unlock INTEGER NOT NULL DEFAULT 0,
    production_allowed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS industry_dictionary (
    dictionary_version TEXT NOT NULL,
    industry_code TEXT NOT NULL,
    name TEXT NOT NULL,
    aliases_json TEXT NOT NULL,
    source TEXT NOT NULL,
    source_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (dictionary_version, industry_code)
);
CREATE TABLE IF NOT EXISTS fund_roster (
    run_id TEXT NOT NULL,
    fund_code TEXT NOT NULL,
    fund_name TEXT NOT NULL,
    fund_type TEXT NOT NULL,
    share_class TEXT,
    rank INTEGER,
    as_of TEXT,
    source TEXT NOT NULL,
    response_hash TEXT NOT NULL,
    row_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (run_id, fund_code)
);
CREATE TABLE IF NOT EXISTS fund_classifications (
    classification_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    fund_code TEXT NOT NULL,
    revision INTEGER NOT NULL,
    status TEXT NOT NULL,
    evidence_type TEXT NOT NULL,
    report_date TEXT,
    source TEXT NOT NULL,
    response_hash TEXT NOT NULL,
    evidence_complete INTEGER NOT NULL DEFAULT 0,
    warnings_json TEXT NOT NULL,
    error_code TEXT,
    error_message TEXT,
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (run_id, fund_code, revision)
);
CREATE TABLE IF NOT EXISTS fund_industry_exposures (
    run_id TEXT NOT NULL,
    fund_code TEXT NOT NULL,
    classification_id TEXT NOT NULL,
    industry_code TEXT NOT NULL,
    weight_pct REAL,
    report_date TEXT,
    evidence_type TEXT NOT NULL,
    source TEXT NOT NULL,
    response_hash TEXT NOT NULL,
    evidence_complete INTEGER NOT NULL DEFAULT 0,
    explicit_zero INTEGER NOT NULL DEFAULT 0,
    mapping_note TEXT,
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (run_id, fund_code, classification_id, industry_code, evidence_type)
);
CREATE TABLE IF NOT EXISTS classification_overrides (
    override_id TEXT PRIMARY KEY,
    run_id TEXT,
    fund_code TEXT NOT NULL,
    industry_code TEXT NOT NULL,
    weight_pct REAL,
    status TEXT NOT NULL,
    evidence_type TEXT NOT NULL,
    report_date TEXT,
    source TEXT NOT NULL,
    response_hash TEXT NOT NULL,
    operator TEXT NOT NULL,
    reason TEXT NOT NULL,
    version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    content_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS policy_claims (
    run_id TEXT NOT NULL,
    policy_id TEXT NOT NULL,
    claim_id TEXT NOT NULL,
    claim_ref TEXT NOT NULL,
    target_industry_codes_json TEXT NOT NULL,
    source TEXT NOT NULL,
    source_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (run_id, claim_id)
);
CREATE TABLE IF NOT EXISTS policy_target_overrides (
    override_id TEXT PRIMARY KEY,
    policy_id TEXT NOT NULL,
    claim_id TEXT,
    industry_code TEXT NOT NULL,
    operator TEXT NOT NULL,
    reason TEXT NOT NULL,
    version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    content_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS policy_fund_exposures (
    run_id TEXT NOT NULL,
    policy_id TEXT NOT NULL,
    claim_id TEXT NOT NULL,
    fund_code TEXT NOT NULL,
    industry_codes_json TEXT NOT NULL,
    weight_pct REAL,
    relationship TEXT NOT NULL,
    evidence_status TEXT NOT NULL,
    evidence_type_json TEXT NOT NULL,
    claim_ref TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (run_id, policy_id, claim_id, fund_code)
);
CREATE TABLE IF NOT EXISTS policy_themes (
    theme_id TEXT NOT NULL,
    theme_version TEXT NOT NULL,
    name TEXT NOT NULL,
    target_ids_json TEXT NOT NULL,
    industry_codes_json TEXT NOT NULL,
    claim_refs_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (theme_id, theme_version)
);
CREATE TABLE IF NOT EXISTS policy_theme_fund_exposures (
    run_id TEXT NOT NULL,
    theme_id TEXT NOT NULL,
    theme_version TEXT NOT NULL,
    fund_code TEXT NOT NULL,
    weight_pct REAL,
    relationship TEXT NOT NULL,
    evidence_status TEXT NOT NULL,
    claim_refs_json TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (run_id, theme_id, theme_version, fund_code)
);
CREATE TABLE IF NOT EXISTS source_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    fund_code TEXT,
    source TEXT NOT NULL,
    endpoint TEXT,
    response_hash TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    payload_json TEXT
);
CREATE TABLE IF NOT EXISTS failures (
    failure_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    fund_code TEXT,
    stage TEXT NOT NULL,
    error_type TEXT NOT NULL,
    error_message TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS run_manifests (
    run_id TEXT NOT NULL,
    manifest_hash TEXT NOT NULL,
    manifest_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (run_id, manifest_hash)
);
"""


class ClassificationRepository:
    """SQLite repository for immutable research inputs and derived results."""

    def __init__(self, path: Path | str = DEFAULT_DB_PATH) -> None:
        self.path = Path(path)
        self.initialize()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(self.path), timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=30000")
        return connection

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(SCHEMA_SQL)
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("INSERT OR IGNORE INTO schema_meta(key, value) VALUES (?, ?)", ("schema_version", str(SCHEMA_VERSION)))
            now = _now()
            for code, definition in INDUSTRY_DEFINITIONS.items():
                connection.execute(
                    """INSERT OR IGNORE INTO industry_dictionary
                    (dictionary_version, industry_code, name, aliases_json, source, source_hash, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        INDUSTRY_DICTIONARY_VERSION,
                        code,
                        definition["name"],
                        canonical_json(list(definition["aliases"])),
                        "THS-style research dictionary carried by project",
                        response_hash({code: definition}),
                        now,
                    ),
                )

    def create_run(self, run_id: str, expected_count: int, *, source_lane: str = "akshare") -> dict[str, Any]:
        run_id = str(run_id).strip()
        if not run_id or expected_count < 0 or source_lane not in CLASSIFICATION_SOURCE_LANES:
            raise ClassificationError("run_id and non-negative expected_count are required")
        with self._connect() as connection:
            prior = connection.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if prior is not None:
                if int(prior["expected_count"]) != expected_count or prior["source_lane"] != source_lane:
                    raise ClassificationConflictError(f"run configuration conflict: {run_id}")
                return dict(prior)
            connection.execute(
                """INSERT INTO runs
                (run_id, classification_version, industry_dictionary_version, source_lane, status,
                 expected_count, created_at, research_only, gate_unlock, production_allowed)
                VALUES (?, ?, ?, ?, 'in_progress', ?, ?, 1, 0, 0)""",
                (run_id, CLASSIFICATION_VERSION, INDUSTRY_DICTIONARY_VERSION, source_lane, expected_count, _now()),
            )
        return self.get_run(run_id) or {}

    def write_roster(self, run_id: str, record: FundRecord) -> bool:
        payload = record.to_dict()
        row_hash = response_hash(payload)
        with self._connect() as connection:
            prior = connection.execute(
                "SELECT row_hash FROM fund_roster WHERE run_id = ? AND fund_code = ?",
                (run_id, record.code),
            ).fetchone()
            if prior is not None:
                if prior["row_hash"] != row_hash:
                    raise ClassificationConflictError(f"roster row conflict: {run_id}/{record.code}")
                return False
            connection.execute(
                """INSERT INTO fund_roster
                (run_id, fund_code, fund_name, fund_type, share_class, rank, as_of, source,
                 response_hash, row_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    run_id, record.code, record.name, record.fund_type, record.share_class,
                    record.rank, record.as_of, record.source, record.response_hash, row_hash, _now(),
                ),
            )
        return True

    def add_source_snapshot(
        self,
        run_id: str,
        *,
        source: str,
        response_hash_value: str,
        endpoint: str | None = None,
        fund_code: str | None = None,
        payload: Any = None,
        retrieved_at: str | None = None,
    ) -> str:
        if not response_hash_value:
            response_hash_value = response_hash(payload)
        snapshot_id = response_hash({"run_id": run_id, "fund_code": fund_code, "source": source, "response_hash": response_hash_value})
        with self._connect() as connection:
            prior = connection.execute("SELECT response_hash FROM source_snapshots WHERE snapshot_id = ?", (snapshot_id,)).fetchone()
            if prior is not None and prior["response_hash"] != response_hash_value:
                raise ClassificationConflictError(f"source snapshot conflict: {snapshot_id}")
            if prior is None:
                connection.execute(
                    """INSERT INTO source_snapshots
                    (snapshot_id, run_id, fund_code, source, endpoint, response_hash, retrieved_at, payload_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (snapshot_id, run_id, fund_code, source, endpoint, response_hash_value, retrieved_at or _now(), canonical_json(payload) if payload is not None else None),
                )
        return snapshot_id

    def write_classification(self, run_id: str, result: ClassificationResult) -> str:
        payload = result.to_dict()
        content_hash = response_hash(payload)
        with self._connect() as connection:
            prior = connection.execute(
                "SELECT classification_id FROM fund_classifications WHERE run_id = ? AND fund_code = ? AND content_hash = ?",
                (run_id, result.fund_code, content_hash),
            ).fetchone()
            if prior is not None:
                return str(prior["classification_id"])
            revision_row = connection.execute(
                "SELECT COALESCE(MAX(revision), 0) AS revision FROM fund_classifications WHERE run_id = ? AND fund_code = ?",
                (run_id, result.fund_code),
            ).fetchone()
            revision = int(revision_row["revision"]) + 1
            classification_id = hashlib.sha256(f"{run_id}\x1f{result.fund_code}\x1f{content_hash}".encode()).hexdigest()
            connection.execute(
                """INSERT INTO fund_classifications
                (classification_id, run_id, fund_code, revision, status, evidence_type, report_date,
                 source, response_hash, evidence_complete, warnings_json, error_code, error_message,
                 content_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    classification_id, run_id, result.fund_code, revision, result.status, result.evidence_type,
                    result.report_date, result.source, result.response_hash, int(result.evidence_complete),
                    canonical_json(list(result.warnings)), result.error_code, result.error_message, content_hash, _now(),
                ),
            )
            for exposure in result.exposures:
                exposure_hash = response_hash(exposure.to_dict())
                connection.execute(
                    """INSERT INTO fund_industry_exposures
                    (run_id, fund_code, classification_id, industry_code, weight_pct, report_date,
                     evidence_type, source, response_hash, evidence_complete, explicit_zero,
                     mapping_note, content_hash, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        run_id, result.fund_code, classification_id, exposure.industry_code, exposure.weight_pct,
                        exposure.report_date, exposure.evidence_type, exposure.source, exposure.response_hash,
                        int(exposure.evidence_complete), int(exposure.explicit_zero), exposure.mapping_note,
                        exposure_hash, _now(),
                    ),
                )
        return classification_id

    def record_failure(
        self,
        run_id: str,
        *,
        fund_code: str | None,
        stage: str,
        error: BaseException | str,
        attempt: int = 1,
    ) -> str:
        error_type = type(error).__name__ if isinstance(error, BaseException) else "ClassificationError"
        message = str(error)
        failure_id = hashlib.sha256(f"{run_id}\x1f{fund_code}\x1f{stage}\x1f{error_type}\x1f{message}\x1f{attempt}".encode()).hexdigest()
        with self._connect() as connection:
            connection.execute(
                """INSERT OR IGNORE INTO failures
                (failure_id, run_id, fund_code, stage, error_type, error_message, attempt, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (failure_id, run_id, fund_code, stage, error_type, message, attempt, _now()),
            )
        return failure_id

    def _latest_classification_row(self, run_id: str, fund_code: str) -> sqlite3.Row | None:
        with self._connect() as connection:
            return connection.execute(
                """SELECT * FROM fund_classifications
                WHERE run_id = ? AND fund_code = ?
                ORDER BY revision DESC LIMIT 1""",
                (run_id, fund_code),
            ).fetchone()

    def has_classification(self, run_id: str, fund_code: str, *, include_failed: bool = True) -> bool:
        row = self._latest_classification_row(run_id, normalize_fund_code(fund_code))
        return row is not None and (include_failed or row["status"] != "failed")

    def _exposures_for(self, run_id: str, fund_code: str, classification_id: str | None) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = []
            if classification_id:
                rows = connection.execute(
                    """SELECT * FROM fund_industry_exposures
                    WHERE run_id = ? AND fund_code = ? AND classification_id = ?
                    ORDER BY industry_code""",
                    (run_id, fund_code, classification_id),
                ).fetchall()
            values = [dict(row) for row in rows]
            override_rows = connection.execute(
                """SELECT * FROM classification_overrides
                WHERE (run_id IS NULL OR run_id = ?) AND fund_code = ?
                ORDER BY version""",
                (run_id, fund_code),
            ).fetchall()
        latest_overrides: dict[str, sqlite3.Row] = {}
        for row in override_rows:
            latest_overrides[str(row["industry_code"])] = row
        if latest_overrides:
            values = [
                value
                for value in values
                if str(value.get("industry_code") or "") not in latest_overrides
            ]
        for row in latest_overrides.values():
            values.append(
                {
                    "industry_code": row["industry_code"],
                    "weight_pct": row["weight_pct"],
                    "report_date": row["report_date"],
                    "evidence_type": row["evidence_type"],
                    "source": row["source"],
                    "response_hash": row["response_hash"],
                    "evidence_complete": True,
                    "explicit_zero": row["weight_pct"] == 0,
                    "mapping_note": f"manual override {row['override_id']}",
                    "override_id": row["override_id"],
                    "override_version": row["version"],
                }
            )
        return values

    def _fund_item(self, roster: sqlite3.Row, run_id: str) -> dict[str, Any]:
        classification = self._latest_classification_row(run_id, roster["fund_code"])
        classification_dict = dict(classification) if classification is not None else {
            "status": "unknown",
            "evidence_type": "no_evidence",
            "evidence_complete": 0,
        }
        if isinstance(classification_dict.get("warnings_json"), str):
            try:
                classification_dict["warnings"] = json.loads(classification_dict["warnings_json"])
            except json.JSONDecodeError:
                classification_dict["warnings"] = []
            classification_dict.pop("warnings_json", None)
        if "evidence_complete" in classification_dict:
            classification_dict["evidence_complete"] = bool(classification_dict["evidence_complete"])
        for key in ("classification_id", "run_id", "content_hash", "created_at"):
            classification_dict.pop(key, None)
        classification_dict.update(RESEARCH_FLAGS)
        exposures = self._exposures_for(run_id, roster["fund_code"], classification["classification_id"] if classification else None)
        for item in exposures:
            item.pop("run_id", None)
            item.pop("fund_code", None)
            item.pop("classification_id", None)
            item.pop("content_hash", None)
            item.pop("created_at", None)
            item["evidence_complete"] = bool(item.get("evidence_complete"))
            item["explicit_zero"] = bool(item.get("explicit_zero"))
        return {
            "fund_code": roster["fund_code"],
            "fund_name": roster["fund_name"],
            "fund_type": roster["fund_type"],
            "share_class": roster["share_class"],
            "rank": roster["rank"],
            "as_of": roster["as_of"],
            "classification": classification_dict,
            "classification_status": classification_dict.get("status", "unknown"),
            "industries": exposures,
            "industry_exposures": exposures,
            **RESEARCH_FLAGS,
        }

    def latest_run_id(self) -> str | None:
        with self._connect() as connection:
            row = connection.execute("SELECT run_id FROM runs ORDER BY created_at DESC LIMIT 1").fetchone()
        return str(row["run_id"]) if row else None

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        result.update({key: bool(result[key]) for key in ("research_only", "gate_unlock", "production_allowed")})
        result["complete"] = result["status"] == "completed"
        return result

    def list_runs(self, *, limit: int = 20, offset: int = 0) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM runs ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (max(1, min(limit, 1_000_000)), max(0, offset)),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item.update({key: bool(item[key]) for key in ("research_only", "gate_unlock", "production_allowed")})
            item["complete"] = item["status"] == "completed"
            result.append(item)
        return result

    def count_runs(self) -> int:
        with self._connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS count FROM runs").fetchone()
        return int(row["count"]) if row else 0

    def list_funds(
        self,
        *,
        run_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
        status: str | None = None,
        industry_code: str | None = None,
        query: str | None = None,
    ) -> tuple[int, list[dict[str, Any]]]:
        selected_run = run_id or self.latest_run_id()
        if not selected_run:
            return 0, []
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM fund_roster WHERE run_id = ? ORDER BY fund_code", (selected_run,)).fetchall()
        values = [self._fund_item(row, selected_run) for row in rows]
        if status:
            values = [item for item in values if item["classification_status"] == status]
        if industry_code:
            code = normalize_industry_code(industry_code)
            values = [item for item in values if any(row.get("industry_code") == code for row in item["industries"])]
        if query:
            needle = query.strip().lower()
            values = [item for item in values if needle in item["fund_code"].lower() or needle in item["fund_name"].lower()]
        total = len(values)
        return total, values[max(0, offset): max(0, offset) + max(1, min(limit, 1_000_000))]

    def get_fund(self, fund_code: str, *, run_id: str | None = None) -> dict[str, Any] | None:
        selected_run = run_id or self.latest_run_id()
        if not selected_run:
            return None
        code = normalize_fund_code(fund_code)
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM fund_roster WHERE run_id = ? AND fund_code = ?", (selected_run, code)).fetchone()
        return self._fund_item(row, selected_run) | {"run_id": selected_run} if row else None

    def fund_codes_for_industry_scope(self, industry_codes: Sequence[str], *, run_id: str | None = None) -> dict[str, tuple[str, ...]]:
        selected_run = run_id or self.latest_run_id()
        if not selected_run:
            return {"in_scope": (), "unknown": (), "not_applicable": ()}
        codes = {normalize_industry_code(code) for code in industry_codes}
        total, values = self.list_funds(run_id=selected_run, limit=200000)
        in_scope: list[str] = []
        unknown: list[str] = []
        not_applicable: list[str] = []
        for item in values:
            matching = [row for row in item["industries"] if row.get("industry_code") in codes]
            positive = any(row.get("weight_pct") is not None and float(row["weight_pct"]) > 0 for row in matching)
            explicit_none = bool(matching) and all(
                row.get("explicit_zero") and row.get("evidence_complete") for row in matching
            )
            if positive:
                in_scope.append(item["fund_code"])
            elif explicit_none or (item["classification_status"] == "resolved" and item["classification"].get("evidence_complete")):
                not_applicable.append(item["fund_code"])
            else:
                unknown.append(item["fund_code"])
        return {
            "in_scope": tuple(sorted(in_scope)),
            "unknown": tuple(sorted(unknown)),
            "not_applicable": tuple(sorted(not_applicable)),
        }

    def funds_for_industry(self, industry_code: str, *, run_id: str | None = None, include_unknown: bool = False) -> list[dict[str, Any]]:
        code = normalize_industry_code(industry_code)
        selected_run = run_id or self.latest_run_id()
        if not selected_run:
            return []
        _, values = self.list_funds(run_id=selected_run, limit=200000)
        result = []
        for item in values:
            rows = [row for row in item["industries"] if row.get("industry_code") == code]
            if rows and any(row.get("weight_pct") is not None and float(row["weight_pct"]) > 0 for row in rows):
                result.append(item)
            elif include_unknown and item["classification_status"] in {"unknown", "partial", "failed"}:
                result.append(item | {"scope_label": "unknown"})
        return result

    def write_policy_claim(self, run_id: str, claim: Mapping[str, Any], *, mapping_overrides: Iterable[Mapping[str, Any]] = ()) -> bool:
        policy_id, claim_id = _claim_identity(claim)
        if not claim_id:
            raise ClassificationError("policy claim_id is required")
        codes = claim_target_industries(claim, mapping_overrides=mapping_overrides)
        payload_hash = response_hash({"claim": dict(claim), "codes": codes})
        with self._connect() as connection:
            prior = connection.execute("SELECT source_hash FROM policy_claims WHERE run_id = ? AND claim_id = ?", (run_id, claim_id)).fetchone()
            if prior is not None:
                if prior["source_hash"] != payload_hash:
                    raise ClassificationConflictError(f"policy claim conflict: {run_id}/{claim_id}")
                return False
            connection.execute(
                """INSERT INTO policy_claims
                (run_id, policy_id, claim_id, claim_ref, target_industry_codes_json, source,
                 source_hash, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    run_id, policy_id, claim_id, claim_id, canonical_json(list(codes)),
                    str(claim.get("source") or claim.get("doc_id") or "official_policy"), payload_hash,
                    canonical_json(dict(claim)), _now(),
                ),
            )
        return True

    def append_classification_override(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        fund_code = normalize_fund_code(payload.get("fund_code") or payload.get("code"))
        industry_code = normalize_industry_code(payload.get("industry_code"))
        weight = _number(payload.get("weight_pct"))
        if weight is not None and weight < 0:
            raise ClassificationError("override weight cannot be negative")
        operator = str(payload.get("operator") or payload.get("actor") or "").strip()
        reason = str(payload.get("reason") or "").strip()
        if not operator or not reason:
            raise ClassificationError("override operator and reason are required")
        run_id = str(payload.get("run_id") or "").strip() or None
        content = {
            "run_id": run_id, "fund_code": fund_code, "industry_code": industry_code,
            "weight_pct": weight, "status": str(payload.get("status") or "resolved"),
            "evidence_type": "manual_override", "report_date": _date_text(payload.get("report_date")),
            "source": str(payload.get("source") or "human_override"), "operator": operator, "reason": reason,
        }
        if content["status"] not in {"resolved", "partial", "unknown", "failed"}:
            raise ClassificationError("override status must be resolved, partial, unknown or failed")
        content_hash = response_hash(content)
        override_id = str(payload.get("override_id") or uuid.uuid4().hex)
        with self._connect() as connection:
            prior = connection.execute("SELECT content_hash FROM classification_overrides WHERE override_id = ?", (override_id,)).fetchone()
            if prior is not None:
                if prior["content_hash"] != content_hash:
                    raise ClassificationConflictError(f"override conflict: {override_id}")
                return dict(content, override_id=override_id, idempotent=True, **RESEARCH_FLAGS)
            version_row = connection.execute(
                "SELECT COALESCE(MAX(version), 0) AS version FROM classification_overrides WHERE fund_code = ? AND industry_code = ?",
                (fund_code, industry_code),
            ).fetchone()
            version = int(version_row["version"]) + 1
            connection.execute(
                """INSERT INTO classification_overrides
                (override_id, run_id, fund_code, industry_code, weight_pct, status, evidence_type,
                 report_date, source, response_hash, operator, reason, version, created_at, content_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    override_id, run_id, fund_code, industry_code, weight, content["status"], "manual_override",
                    content["report_date"], content["source"], content_hash, operator, reason, version, _now(), content_hash,
                ),
            )
        return dict(content, override_id=override_id, version=version, idempotent=False, **RESEARCH_FLAGS)

    def append_policy_target_override(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        policy_id = str(payload.get("policy_id") or "").strip()
        claim_id = str(payload.get("claim_id") or "").strip() or None
        industry_code = normalize_industry_code(payload.get("industry_code"))
        operator = str(payload.get("operator") or payload.get("actor") or "").strip()
        reason = str(payload.get("reason") or "").strip()
        if not policy_id or not operator or not reason:
            raise ClassificationError("policy_id, operator and reason are required")
        content = {"policy_id": policy_id, "claim_id": claim_id, "industry_code": industry_code, "operator": operator, "reason": reason}
        content_hash = response_hash(content)
        override_id = str(payload.get("override_id") or uuid.uuid4().hex)
        with self._connect() as connection:
            prior = connection.execute("SELECT content_hash FROM policy_target_overrides WHERE override_id = ?", (override_id,)).fetchone()
            if prior is not None:
                if prior["content_hash"] != content_hash:
                    raise ClassificationConflictError(f"policy mapping conflict: {override_id}")
                return dict(content, override_id=override_id, idempotent=True, **RESEARCH_FLAGS)
            version_row = connection.execute(
                "SELECT COALESCE(MAX(version), 0) AS version FROM policy_target_overrides WHERE policy_id = ? AND COALESCE(claim_id, '') = COALESCE(?, '') AND industry_code = ?",
                (policy_id, claim_id, industry_code),
            ).fetchone()
            version = int(version_row["version"]) + 1
            connection.execute(
                """INSERT INTO policy_target_overrides
                (override_id, policy_id, claim_id, industry_code, operator, reason, version, created_at, content_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (override_id, policy_id, claim_id, industry_code, operator, reason, version, _now(), content_hash),
            )
        return dict(content, override_id=override_id, version=version, idempotent=False, **RESEARCH_FLAGS)

    def policy_mapping_overrides(self, *, policy_id: str | None = None, claim_id: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM policy_target_overrides WHERE 1=1"
        params: list[Any] = []
        if policy_id:
            query += " AND policy_id = ?"
            params.append(policy_id)
        if claim_id:
            query += " AND claim_id = ?"
            params.append(claim_id)
        query += " ORDER BY version, created_at"
        with self._connect() as connection:
            return [dict(row) for row in connection.execute(query, params).fetchall()]

    def write_policy_outputs(self, run_id: str, claim_rows: Iterable[Mapping[str, Any]], theme: Mapping[str, Any] | None = None, theme_rows: Iterable[Mapping[str, Any]] = ()) -> None:
        claims = list(claim_rows)
        theme_values = list(theme_rows) if theme is not None else []
        with self._connect() as connection:
            for row in claims:
                policy_id = str(row.get("policy_id") or "")
                claim_id = str(row.get("claim_id") or "")
                fund_code = normalize_fund_code(row.get("fund_code"))
                content_hash = response_hash(dict(row))
                prior = connection.execute(
                    "SELECT content_hash FROM policy_fund_exposures WHERE run_id = ? AND policy_id = ? AND claim_id = ? AND fund_code = ?",
                    (run_id, policy_id, claim_id, fund_code),
                ).fetchone()
                if prior is not None:
                    if prior["content_hash"] != content_hash:
                        raise ClassificationConflictError(f"policy exposure conflict: {run_id}/{claim_id}/{fund_code}")
                    continue
                connection.execute(
                    """INSERT INTO policy_fund_exposures
                    (run_id, policy_id, claim_id, fund_code, industry_codes_json, weight_pct, relationship,
                     evidence_status, evidence_type_json, claim_ref, content_hash, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        run_id, policy_id, claim_id, fund_code, canonical_json(row.get("industry_codes") or []),
                        row.get("weight_pct"), str(row.get("relationship") or "unknown"), str(row.get("evidence_status") or "unknown"),
                        canonical_json(row.get("evidence_type") or []), str(row.get("claim_ref") or claim_id), content_hash, _now(),
                    ),
                )
            if theme is not None:
                theme_id = str(theme.get("theme_id") or theme.get("id") or theme.get("name") or "")
                theme_codes = []
                for value in theme.get("industry_codes") or theme.get("target_ids") or []:
                    theme_codes.extend(industry_codes_for_target(value))
                theme_version = str(theme.get("theme_version") or POLICY_THEME_VERSION)
                theme_claim_refs = list(theme.get("claim_refs") or [])
                if not theme_claim_refs:
                    theme_claim_refs = sorted(
                        {
                            str(reference)
                            for row in theme_values
                            for reference in (
                                row.get("claim_refs")
                                if isinstance(row.get("claim_refs"), (list, tuple, set))
                                else [row.get("claim_id") or row.get("claim_ref")]
                            )
                            if reference
                        }
                    )
                theme_payload = {
                    "theme_id": theme_id,
                    "theme_version": theme_version,
                    "name": str(theme.get("name") or theme_id),
                    "target_ids": list(theme.get("target_ids") or []),
                    "industry_codes": list(dict.fromkeys(theme_codes)),
                    "claim_refs": theme_claim_refs,
                }
                theme_definition_hash = response_hash({
                    key: theme_payload[key]
                    for key in ("theme_id", "theme_version", "name", "target_ids", "industry_codes")
                })
                prior_theme = connection.execute(
                    """SELECT target_ids_json, industry_codes_json, claim_refs_json, name
                    FROM policy_themes WHERE theme_id = ? AND theme_version = ?""",
                    (theme_id, theme_version),
                ).fetchone()
                if prior_theme is not None:
                    prior_payload = {
                        "theme_id": theme_id,
                        "theme_version": theme_version,
                        "name": prior_theme["name"],
                        "target_ids": json.loads(prior_theme["target_ids_json"]),
                        "industry_codes": json.loads(prior_theme["industry_codes_json"]),
                    }
                    if response_hash(prior_payload) != theme_definition_hash:
                        raise ClassificationConflictError(f"policy theme conflict: {theme_id}/{theme_version}")
                else:
                    connection.execute(
                        """INSERT INTO policy_themes
                    (theme_id, theme_version, name, target_ids_json, industry_codes_json, claim_refs_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (
                            theme_id, theme_version, theme_payload["name"],
                            canonical_json(theme_payload["target_ids"]), canonical_json(theme_payload["industry_codes"]),
                            canonical_json(theme_payload["claim_refs"]), _now(),
                        ),
                    )
                version = theme_version
                for row in theme_values:
                    fund_code = normalize_fund_code(row.get("fund_code"))
                    content_hash = response_hash(dict(row))
                    prior = connection.execute(
                        "SELECT content_hash FROM policy_theme_fund_exposures WHERE run_id = ? AND theme_id = ? AND theme_version = ? AND fund_code = ?",
                        (run_id, theme_id, version, fund_code),
                    ).fetchone()
                    if prior is not None:
                        if prior["content_hash"] != content_hash:
                            raise ClassificationConflictError(f"policy theme exposure conflict: {run_id}/{theme_id}/{fund_code}")
                        continue
                    connection.execute(
                        """INSERT INTO policy_theme_fund_exposures
                        (run_id, theme_id, theme_version, fund_code, weight_pct, relationship, evidence_status,
                         claim_refs_json, content_hash, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            run_id, theme_id, version, fund_code, row.get("weight_pct"), str(row.get("relationship") or "unknown"),
                            str(row.get("evidence_status") or "unknown"), canonical_json(row.get("claim_refs") or []), content_hash, _now(),
                        ),
                    )

    def funds_for_policy(self, policy_id: str, *, run_id: str | None = None, relationship: str | None = None) -> list[dict[str, Any]]:
        selected_run = run_id or self.latest_run_id()
        if not selected_run:
            return []
        query = "SELECT * FROM policy_fund_exposures WHERE run_id = ? AND policy_id = ?"
        params: list[Any] = [selected_run, policy_id]
        if relationship:
            query += " AND relationship = ?"
            params.append(relationship)
        query += " ORDER BY fund_code, claim_id"
        with self._connect() as connection:
            rows = [dict(row) for row in connection.execute(query, params).fetchall()]
        for row in rows:
            row["industry_codes"] = json.loads(row.pop("industry_codes_json"))
            row["evidence_type"] = json.loads(row.pop("evidence_type_json"))
            row.pop("content_hash", None)
            row.pop("created_at", None)
        return rows

    def finalize_run(self, run_id: str, *, manifest_root: Path | str | None = DEFAULT_MANIFEST_ROOT) -> dict[str, Any]:
        with self._connect() as connection:
            roster_count = int(connection.execute("SELECT COUNT(*) AS count FROM fund_roster WHERE run_id = ?", (run_id,)).fetchone()["count"])
            latest = connection.execute(
                """SELECT fc.* FROM fund_classifications fc
                JOIN (SELECT fund_code, MAX(revision) AS revision FROM fund_classifications WHERE run_id = ? GROUP BY fund_code) latest
                ON latest.fund_code = fc.fund_code AND latest.revision = fc.revision
                WHERE fc.run_id = ?""",
                (run_id, run_id),
            ).fetchall()
            processed = len(latest)
            failed = sum(row["status"] == "failed" for row in latest)
            success = processed - failed
            missing = [
                row["fund_code"] for row in connection.execute(
                    "SELECT fund_code FROM fund_roster WHERE run_id = ? AND fund_code NOT IN (SELECT fund_code FROM fund_classifications WHERE run_id = ?)",
                    (run_id, run_id),
                ).fetchall()
            ]
            failed_codes = sorted(row["fund_code"] for row in latest if row["status"] == "failed")
            status_counts: dict[str, int] = {}
            classification_hashes: dict[str, str] = {}
            for row in latest:
                status_counts[row["status"]] = status_counts.get(row["status"], 0) + 1
                classification_hashes[row["fund_code"]] = row["response_hash"]
            status = "completed" if processed == roster_count and roster_count == int((connection.execute("SELECT expected_count FROM runs WHERE run_id = ?", (run_id,)).fetchone() or {"expected_count": -1})["expected_count"]) and failed == 0 else "incomplete"
            finished_at = _now()
            connection.execute(
                """UPDATE runs SET status = ?, processed_count = ?, success_count = ?, failed_count = ?, finished_at = ? WHERE run_id = ?""",
                (status, processed, success, failed, finished_at, run_id),
            )
            roster_rows = connection.execute(
                "SELECT fund_code, share_class FROM fund_roster WHERE run_id = ? ORDER BY fund_code",
                (run_id,),
            ).fetchall()
            roster_codes = [row["fund_code"] for row in roster_rows]
            roster_share_classes = [row["share_class"] for row in roster_rows]
            source_snapshot_count = int(
                connection.execute("SELECT COUNT(*) AS count FROM source_snapshots WHERE run_id = ?", (run_id,)).fetchone()["count"]
            )
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "run_id": run_id,
            "classification_version": CLASSIFICATION_VERSION,
            "industry_dictionary_version": INDUSTRY_DICTIONARY_VERSION,
            "status": status,
            "complete": status == "completed",
            "expected_count": int((self.get_run(run_id) or {}).get("expected_count", len(roster_codes))),
            "roster_count": len(roster_codes),
            "processed_count": processed,
            "success_count": success,
            "failed_count": failed,
            "missing_fund_codes": sorted(missing),
            "failed_fund_codes": failed_codes,
            "classification_status_counts": status_counts,
            "classification_response_hashes": classification_hashes,
            "source_snapshot_count": source_snapshot_count,
            "roster_hash": response_hash(roster_codes),
            "fund_codes": roster_codes,
            "share_class_counts": {
                "A": sum(value == "A" for value in roster_share_classes),
                "C": sum(value == "C" for value in roster_share_classes),
                "other": sum(value not in {"A", "C"} for value in roster_share_classes),
            },
            "finished_at": finished_at,
            "source_lane": (self.get_run(run_id) or {}).get("source_lane"),
            "official_policy_lane": {
                "base_url": OFFICIAL_POLICY_BASE_URL,
                "model": OFFICIAL_POLICY_MODEL,
                "reasoning_effort": OFFICIAL_POLICY_REASONING_EFFORT,
                "lane": OFFICIAL_POLICY_LANE,
                "expected_count": OFFICIAL_POLICY_REEXTRACT_COUNT,
            },
            **RESEARCH_FLAGS,
        }
        manifest_hash = response_hash(manifest)
        with self._connect() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO run_manifests(run_id, manifest_hash, manifest_json, created_at) VALUES (?, ?, ?, ?)",
                (run_id, manifest_hash, canonical_json(manifest), _now()),
            )
            connection.execute("UPDATE runs SET manifest_hash = ? WHERE run_id = ?", (manifest_hash, run_id))
        if manifest_root is not None:
            root = Path(manifest_root) / run_id
            root.mkdir(parents=True, exist_ok=True)
            path = root / "manifest.json"
            actual_path = path
            if not path.exists():
                path.write_text(canonical_json(manifest) + "\n", encoding="utf-8")
            elif response_hash(json.loads(path.read_text(encoding="utf-8"))) != manifest_hash:
                actual_path = root / f"manifest.{manifest_hash[:12]}.json"
                if not actual_path.exists():
                    actual_path.write_text(canonical_json(manifest) + "\n", encoding="utf-8")
            else:
                actual_path = path
            with self._connect() as connection:
                connection.execute("UPDATE runs SET manifest_path = ? WHERE run_id = ?", (str(actual_path), run_id))
        return manifest


FundClassificationStore = ClassificationRepository


class AKShareClassificationSource:
    """Lazy AKShare adapter with deterministic source hashes."""

    @staticmethod
    def _is_empty_shape_error(error: BaseException) -> bool:
        """Recognize AKShare's malformed empty-table response for new funds."""

        return "Length mismatch: Expected axis has 1 elements, new values have 17 elements" in str(error)

    def __init__(self, *, rank_symbol: str = "混合型", lookback_years: int = 3, holding_industry_lookup: Mapping[str, Any] | Callable[[Mapping[str, Any]], Any] | None = None) -> None:
        self.rank_symbol = rank_symbol
        self.lookback_years = max(1, lookback_years)
        self.holding_industry_lookup = holding_industry_lookup
        self.last_snapshots: list[dict[str, Any]] = []
        self.last_roster_response_hash = ""

    @staticmethod
    def _akshare() -> Any:
        try:
            import akshare as ak
        except Exception as exc:
            raise ClassificationError("AKShare is required for the online roster/source adapter") from exc
        return ak

    def fetch_fund_roster(self) -> list[FundRecord]:
        ak = self._akshare()
        rank_frame = ak.fund_open_fund_rank_em(symbol=self.rank_symbol)
        rank_rows = _records(rank_frame)
        rating_rows: list[dict[str, Any]] = []
        rating_fn = getattr(ak, "fund_rating_all", None)
        if rating_fn is not None:
            try:
                rating_rows = _records(rating_fn())
            except Exception:
                rating_rows = []
        rating_by_code: dict[str, Mapping[str, Any]] = {}
        for row in rating_rows:
            code = _optional_fund_code(_field(row, "基金代码", "代码", "fund_code", "code"))
            if code:
                rating_by_code[code] = row
        enriched: list[dict[str, Any]] = []
        for row in rank_rows:
            code = _optional_fund_code(_field(row, "基金代码", "代码", "fund_code", "code"))
            if not code:
                raise RosterError("AKShare rank response contains a row without a fund code")
            merged = dict(row)
            rating = rating_by_code.get(code)
            rating_type = _field(rating, "类型", "基金类型", "fund_type") if rating else None
            rank_type = _field(merged, "基金类型", "类型", "fund_type")
            if rating_type and (not rank_type or "偏股" in str(rating_type) or "equity" in str(rating_type).lower()):
                merged["基金类型"] = rating_type
            enriched.append(merged)
        combined_hash = response_hash({"rank": rank_rows, "rating": rating_rows})
        records = filter_mixed_equity_funds(enriched)
        if not records:
            raise RosterError("AKShare response did not produce any mixed-equity fund records")
        self.last_roster_response_hash = combined_hash
        self.last_snapshots = [
            {
                "source": "akshare.fund_open_fund_rank_em+fund_rating_all",
                "endpoint": "fund_open_fund_rank_em(symbol='混合型')",
                "response_hash": combined_hash,
                "payload": {"rank": rank_rows, "rating": rating_rows},
            }
        ]
        return [
            FundRecord(
                code=record.code,
                name=record.name,
                fund_type=record.fund_type,
                share_class=record.share_class,
                rank=record.rank,
                as_of=record.as_of,
                source="akshare.fund_open_fund_rank_em+fund_rating_all",
                response_hash=combined_hash,
            )
            for record in records
        ]

    def classify_fund(self, fund: FundRecord) -> ClassificationResult:
        ak = self._akshare()
        self.last_snapshots = []
        errors: list[BaseException] = []
        responses: list[dict[str, Any]] = []
        year = datetime.now(timezone.utc).year
        allocation_fn = getattr(ak, "fund_portfolio_industry_allocation_em", None)
        if allocation_fn is not None:
            for offset in range(self.lookback_years):
                endpoint = f"fund_portfolio_industry_allocation_em(symbol='{fund.code}', date='{year - offset}')"
                try:
                    frame = allocation_fn(symbol=fund.code, date=str(year - offset))
                    rows = _records(frame)
                    hash_value = response_hash(rows)
                    snapshot = {
                        "source": "akshare.fund_portfolio_industry_allocation_em",
                        "endpoint": endpoint,
                        "fund_code": fund.code,
                        "response_hash": hash_value,
                        "payload": rows,
                    }
                    responses.append(snapshot)
                    self.last_snapshots.append(snapshot)
                    if rows:
                        return classify_fund_evidence(
                            fund.code,
                            fund.name,
                            industry_allocation=rows,
                            source="akshare.fund_portfolio_industry_allocation_em",
                            response_hash_value=hash_value,
                            allocation_complete=True,
                        )
                except Exception as exc:
                    error_hash = response_hash({
                        "fund_code": fund.code,
                        "endpoint": endpoint,
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                    })
                    error_snapshot = {
                        "source": "akshare.fund_portfolio_industry_allocation_em",
                        "endpoint": endpoint,
                        "fund_code": fund.code,
                        "response_hash": error_hash,
                        "payload": {
                            "response_available": False,
                            "error_type": type(exc).__name__,
                            "error": str(exc),
                        },
                    }
                    responses.append(error_snapshot)
                    self.last_snapshots.append(error_snapshot)
                    errors.append(exc)
        holdings_fn = getattr(ak, "fund_portfolio_hold_em", None)
        if holdings_fn is not None:
            for offset in range(self.lookback_years):
                try:
                    frame = holdings_fn(symbol=fund.code, date=str(year - offset))
                    rows = _records(frame)
                    hash_value = response_hash(rows)
                    snapshot = {
                        "source": "akshare.fund_portfolio_hold_em",
                        "endpoint": f"fund_portfolio_hold_em(symbol='{fund.code}', date='{year - offset}')",
                        "fund_code": fund.code,
                        "response_hash": hash_value,
                        "payload": rows,
                    }
                    responses.append(snapshot)
                    self.last_snapshots.append(snapshot)
                    if rows:
                        return classify_fund_evidence(
                            fund.code,
                            fund.name,
                            holdings=rows,
                            source="akshare.fund_portfolio_hold_em",
                            response_hash_value=hash_value,
                            holdings_complete=False,
                            holding_industry_lookup=self.holding_industry_lookup,
                        )
                except Exception as exc:
                    errors.append(exc)
        if errors:
            if all(self._is_empty_shape_error(error) for error in errors):
                return classify_fund_evidence(
                    fund.code,
                    fund.name,
                    source="akshare.fund_portfolio_industry_allocation_em+fund_portfolio_hold_em",
                    response_hash_value=response_hash({"responses": responses, "errors": [str(error) for error in errors]}),
                )
            return classify_fund_evidence(
                fund.code,
                fund.name,
                source="akshare.fund_portfolio_industry_allocation_em+fund_portfolio_hold_em",
                response_hash_value=response_hash({"responses": responses, "errors": [str(error) for error in errors]}),
                source_error=errors[-1],
            )
        return classify_fund_evidence(
            fund.code,
            fund.name,
            source="akshare.fund_portfolio_industry_allocation_em+fund_portfolio_hold_em",
            response_hash_value=response_hash(responses) if responses else "",
        )


@dataclass(frozen=True)
class BatchSummary:
    run_id: str
    status: str
    expected_count: int
    processed_count: int
    success_count: int
    failed_count: int
    manifest: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "expected_count": self.expected_count,
            "processed_count": self.processed_count,
            "success_count": self.success_count,
            "failed_count": self.failed_count,
            "manifest": self.manifest,
            **RESEARCH_FLAGS,
        }


def _coerce_classification_result(fund: FundRecord, value: ClassificationResult | Mapping[str, Any]) -> ClassificationResult:
    if isinstance(value, ClassificationResult):
        return value
    exposures = tuple(
        item if isinstance(item, IndustryExposure) else IndustryExposure(
            industry_code=item["industry_code"],
            weight_pct=_number(item.get("weight_pct")),
            report_date=_date_text(item.get("report_date")),
            evidence_type=str(item.get("evidence_type") or "unknown"),
            source=str(item.get("source") or ""),
            response_hash=str(item.get("response_hash") or ""),
            evidence_complete=bool(item.get("evidence_complete")),
            explicit_zero=bool(item.get("explicit_zero")),
            mapping_note=item.get("mapping_note"),
        )
        for item in value.get("exposures", [])
        if isinstance(item, Mapping)
    )
    return ClassificationResult(
        fund_code=fund.code,
        status=str(value.get("status") or "unknown"),
        evidence_type=str(value.get("evidence_type") or "no_evidence"),
        exposures=exposures,
        report_date=_date_text(value.get("report_date")),
        source=str(value.get("source") or ""),
        response_hash=str(value.get("response_hash") or response_hash(value)),
        evidence_complete=bool(value.get("evidence_complete")),
        warnings=tuple(str(item) for item in value.get("warnings", []) or []),
        error_code=value.get("error_code"),
        error_message=value.get("error_message"),
    )


class ClassificationBatchRunner:
    """Resumable, per-fund-isolated classification batch."""

    def __init__(self, repository: ClassificationRepository, source: Any, *, manifest_root: Path | str | None = DEFAULT_MANIFEST_ROOT) -> None:
        self.repository = repository
        self.source = source
        self.manifest_root = manifest_root

    def run(
        self,
        roster: Iterable[FundRecord | Mapping[str, Any]] | None = None,
        *,
        run_id: str | None = None,
        source_lane: str = "akshare",
        resume: bool = True,
        retry_failed: bool = True,
        policy_claims: Iterable[Mapping[str, Any]] = (),
        policy_themes: Iterable[Mapping[str, Any]] = (),
    ) -> BatchSummary:
        if roster is None:
            roster = self.source.fetch_fund_roster()
        records = [
            item if isinstance(item, FundRecord) else _fund_record(item, source="akshare.fund_open_fund_rank_em", response_hash_value=getattr(self.source, "last_roster_response_hash", ""))
            for item in roster
        ]
        codes = [record.code for record in records]
        if len(codes) != len(set(codes)):
            raise RosterError("batch roster contains duplicate fund codes")
        if run_id is None:
            run_id = f"fund-classification-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{response_hash(codes)[:10]}"
        self.repository.create_run(run_id, len(records), source_lane=source_lane)
        for record in records:
            self.repository.write_roster(run_id, record)
        for snapshot in getattr(self.source, "last_snapshots", []) or []:
            self.repository.add_source_snapshot(
                run_id,
                source=str(snapshot.get("source") or ""),
                response_hash_value=str(snapshot.get("response_hash") or ""),
                endpoint=snapshot.get("endpoint"),
                fund_code=snapshot.get("fund_code"),
                payload=snapshot.get("payload"),
            )
        for record in records:
            if resume and self.repository.has_classification(run_id, record.code, include_failed=not retry_failed):
                continue
            try:
                raw_result = self.source.classify_fund(record)
                result = _coerce_classification_result(record, raw_result)
                self.repository.write_classification(run_id, result)
                if result.status == "failed":
                    self.repository.record_failure(
                        run_id,
                        fund_code=record.code,
                        stage="classify_fund",
                        error=result.error_message or result.error_code or "classification failed",
                    )
                for snapshot in getattr(self.source, "last_snapshots", []) or []:
                    self.repository.add_source_snapshot(
                        run_id,
                        source=str(snapshot.get("source") or ""),
                        response_hash_value=str(snapshot.get("response_hash") or ""),
                        endpoint=snapshot.get("endpoint"),
                        fund_code=snapshot.get("fund_code") or record.code,
                        payload=snapshot.get("payload"),
                    )
            except Exception as exc:
                for snapshot in getattr(self.source, "last_snapshots", []) or []:
                    self.repository.add_source_snapshot(
                        run_id,
                        source=str(snapshot.get("source") or ""),
                        response_hash_value=str(snapshot.get("response_hash") or ""),
                        endpoint=snapshot.get("endpoint"),
                        fund_code=snapshot.get("fund_code") or record.code,
                        payload=snapshot.get("payload"),
                    )
                failed = ClassificationResult(
                    fund_code=record.code,
                    status="failed",
                    evidence_type="batch_failed",
                    source="classification_batch",
                    response_hash=response_hash({
                        "fund_code": record.code,
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                        "snapshots": getattr(self.source, "last_snapshots", []) or [],
                    }),
                    error_code=type(exc).__name__,
                    error_message=str(exc),
                )
                self.repository.write_classification(run_id, failed)
                self.repository.record_failure(run_id, fund_code=record.code, stage="classify_fund", error=exc)
        claims = [dict(item) for item in policy_claims if isinstance(item, Mapping)]
        themes = [dict(item) for item in policy_themes if isinstance(item, Mapping)] or [
            dict(item) for item in DEFAULT_POLICY_THEMES
        ]
        if claims:
            _, fund_items = self.repository.list_funds(run_id=run_id, limit=200000)
            fund_results = [
                {
                    "fund_code": item["fund_code"],
                    "status": item["classification_status"],
                    "evidence_complete": bool(item["classification"].get("evidence_complete")),
                    "exposures": item["industries"],
                }
                for item in fund_items
            ]
            for claim in claims:
                overrides = self.repository.policy_mapping_overrides(
                    policy_id=_claim_identity(claim)[0],
                    claim_id=_claim_identity(claim)[1],
                )
                self.repository.write_policy_claim(run_id, claim, mapping_overrides=overrides)
                rows = classify_policy_claim_funds(claim, fund_results, mapping_overrides=overrides)
                self.repository.write_policy_outputs(run_id, rows)
                for theme in themes:
                    theme_rows = aggregate_policy_theme(theme, claims, fund_results, mapping_overrides=overrides)
                    self.repository.write_policy_outputs(run_id, (), theme=theme, theme_rows=theme_rows)
        manifest = self.repository.finalize_run(run_id, manifest_root=self.manifest_root)
        return BatchSummary(
            run_id=run_id,
            status=str(manifest["status"]),
            expected_count=int(manifest["expected_count"]),
            processed_count=int(manifest["processed_count"]),
            success_count=int(manifest["success_count"]),
            failed_count=int(manifest["failed_count"]),
            manifest=manifest,
        )


def run_classification_batch(
    *,
    repository: ClassificationRepository | None = None,
    source: Any | None = None,
    roster: Iterable[FundRecord | Mapping[str, Any]] | None = None,
    run_id: str | None = None,
    manifest_root: Path | str | None = DEFAULT_MANIFEST_ROOT,
    **kwargs: Any,
) -> BatchSummary:
    repo = repository or ClassificationRepository()
    adapter = source or AKShareClassificationSource()
    return ClassificationBatchRunner(repo, adapter, manifest_root=manifest_root).run(roster, run_id=run_id, **kwargs)


__all__ = [
    "AKShareClassificationSource",
    "BatchSummary",
    "CLASSIFICATION_VERSION",
    "ClassificationBatchRunner",
    "ClassificationConflictError",
    "ClassificationError",
    "ClassificationRepository",
    "ClassificationResult",
    "DEFAULT_DB_PATH",
    "DEFAULT_MANIFEST_ROOT",
    "DEFAULT_POLICY_THEMES",
    "FundClassificationStore",
    "FundRecord",
    "INDUSTRY_DEFINITIONS",
    "INDUSTRY_DICTIONARY_VERSION",
    "IndustryExposure",
    "OFFICIAL_POLICY_BASE_URL",
    "OFFICIAL_POLICY_LANE",
    "OFFICIAL_POLICY_MODEL",
    "OFFICIAL_POLICY_REASONING_EFFORT",
    "OFFICIAL_POLICY_API_KEY_ENV",
    "CLASSIFICATION_SOURCE_LANES",
    "OfficialPolicyLaneConfig",
    "SCHEMA_VERSION",
    "POLICY_THEME_VERSION",
    "AKSHARE_FUND_PUBLIC_SNAPSHOT_SHA256",
    "AKSHARE_STOCK_SNAPSHOT_SHA256",
    "ALLOCATION_SECTOR_TO_INDUSTRY_CODES",
    "POLICY_TARGET_SUBSETS",
    "ReextractSummary",
    "RosterError",
    "SILICONFLOW_POLICY_LANE",
    "aggregate_policy_theme",
    "build_official_policy_reextract_config",
    "build_roster_manifest",
    "canonical_json",
    "claim_target_industries",
    "classify_fund",
    "classify_fund_evidence",
    "classify_fund_exposure",
    "classify_policy_claim_funds",
    "classify_policy_relationship",
    "filter_mixed_equity_funds",
    "freeze_mixed_equity_funds",
    "freeze_mixed_equity_roster",
    "freeze_official_policy_claims",
    "industry_codes_for_name",
    "industry_codes_for_target",
    "normalize_fund_code",
    "normalize_industry_code",
    "policy_relationship",
    "official_policy_api_key",
    "response_hash",
    "run_classification_batch",
    "run_official_policy_reextract",
]
