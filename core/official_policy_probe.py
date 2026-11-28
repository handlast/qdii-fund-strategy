"""Research-only official-policy claim extraction probe.

This module intentionally sits beside the official-source snapshot code.  It
reads an existing candidate/snapshot manifest, calls one fixed model, and
appends one immutable result per selected candidate to a separate JSONL file.
It does not write policy stores, factor outputs, backtests, or fund selections.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from core.official_policy_sources import (
    OFFICIAL_POLICY_CANDIDATE_MANIFEST,
    OFFICIAL_POLICY_RAW_DIR,
    OFFICIAL_POLICY_SNAPSHOT_MANIFEST,
)
from core.policy_contracts import PolicyClaim, PolicyDocument


PROBE_SCHEMA_VERSION = 1
PROMPT_VERSION = "official-policy-policy-claim-v7"
DEFAULT_SAMPLE_SIZE = 20
DEFAULT_START = date(2024, 1, 1)
DEFAULT_END = date(2025, 8, 7)
EXCLUDED_TITLE_TERMS = ("答复", "建议", "提案")

PROBE_PROVIDER = "openai"
PROBE_BASE_URL = "https://ai-pixel.online/v1"
PROBE_ALTERNATE_BASE_URL = "https://speed.ai-pixel.online/v1"
PROBE_ALLOWED_BASE_URLS = frozenset({PROBE_BASE_URL, PROBE_ALTERNATE_BASE_URL})
PROBE_MODEL = "gpt-5.6-luna"
PROBE_TRANSPORT_MODE = "direct_no_proxy"
PROBE_TEMPERATURE = 0.6
PROBE_TOP_P = 0.95
PROBE_TOP_K: int | None = None
PROBE_REQUEST_TIMEOUT_SECONDS = 300.0
PROBE_MAX_OUTPUT_TOKENS = 4096
PROBE_REASONING_EFFORT = "high"
PROBE_THINKING_BUDGET: int | None = None
PROBE_TRANSPORT_RETRIES = 2
PROBE_RETRY_BACKOFF_SECONDS = 10.0
OFFICIAL_POLICY_API_KEY_ENV = "AI_PIXEL_API_KEY"

RED_HEAD_SOURCE_IDS = frozenset({"gov_cn_policy", "moa_policy", "miit_policy"})
RED_HEAD_DECISION_VERSION = "official-policy-red-head-v1"
RED_HEAD_FORMAL_TYPES = frozenset({
    "通知", "意见", "公告", "规划", "方案", "办法", "决定", "批复",
    "通告", "通报", "报告", "条例", "规定", "细则", "纪要", "函",
})

PROBE_DIR = OFFICIAL_POLICY_RAW_DIR / "research_probe"
PROBE_MANIFEST = PROBE_DIR / "official_policy_gpt56_luna.v1.jsonl"
PROBE_TRIAL_MANIFEST = PROBE_DIR / "official_policy_gpt56_luna.trial.jsonl"

_DATE_RE = re.compile(
    r"(?<!\d)(20\d{2})\s*(?:[-/.年]\s*)?(\d{1,2})\s*(?:[-/.月]\s*)?(\d{1,2})\s*(?:日)?"
)
_NOISE_TAGS = frozenset(
    {"script", "style", "nav", "header", "footer", "form", "noscript", "iframe", "svg", "canvas", "aside"}
)
_BLOCK_TAGS = frozenset(
    {"address", "article", "blockquote", "br", "div", "dl", "h1", "h2", "h3", "h4", "h5", "h6", "li", "main", "ol", "p", "pre", "section", "table", "tr", "ul"}
)
_NOISE_MARKERS = (
    "navigation", "breadcrumb", "backtomoa", "footer", "header", "sidebar", "search", "toolbar",
    "menu", "nav", "share", "related", "ewm", "qrcode", "content_head", "xxgksearch", "nyb_fj",
)
_PREFERRED_MARKERS = {
    "gsj_htmlcon_bot": 0,
    "custom_unionstyle": 0,
    "trs_editor": 0,
    "article-content": 1,
    "article_content": 1,
    "content-body": 1,
    "content_body": 1,
}
_KNOWN_INDUSTRIES = frozenset(
    {
        "农林牧渔", "基础化工", "钢铁", "有色金属", "电子", "汽车", "家用电器", "食品饮料",
        "纺织服饰", "轻工制造", "医药生物", "公用事业", "交通运输", "房地产", "商贸零售", "社会服务",
        "银行", "非银金融", "综合", "建筑材料", "建筑装饰", "电力设备", "机械设备", "国防军工",
        "计算机", "传媒", "通信", "煤炭", "石油石化", "环保", "美容护理",
    }
)
# 文种 (document_type) is never extracted by the LLM; it is derived from the
# document title suffix so the value stays deterministic and reviewable.
_DOCUMENT_TYPE_SUFFIXES = (
    "通知", "意见", "公告", "规划", "方案", "办法", "决定", "批复",
    "通告", "通报", "报告", "条例", "规定", "细则", "纪要", "函",
)
_FUNDING_UNITS = frozenset({"元", "万元", "亿元"})

# Administrative-actor markers used only to classify the probe target_type
# label (actor vs industry) after extraction.  The LLM prompt never asks for
# target_type, so the default stays "industry"; a clear addressee phrase such
# as 各地/各单位/各省级农业农村部门 is relabeled "actor" so review lanes can
# tell industry signals apart from directed-action claims deterministically.
_ACTOR_TARGET_PREFIXES = (
    "各地", "各单位", "各部门", "各省级", "各省", "各市", "各县", "各级", "各地区",
    "有关省", "有关市", "有关县", "有关部门", "有关单位",
    "有关地区", "本部门", "本机关", "本级", "部属", "直属", "下级", "上级",
    "我部", "我厅", "我局", "我委", "我省", "我市", "我县",
)
_ACTOR_TARGET_SUFFIXES = (
    "农业农村部门", "行政部门", "主管部门", "政府部门", "机关部门",
    "部门", "单位", "机构", "政府", "委员会", "办公厅", "办公室",
    "部", "厅", "局", "委",
)


class ProbeError(RuntimeError):
    """Raised for a probe transport, manifest, or contract failure."""


class ProbeSelectionError(ProbeError):
    """Raised when the fixed sample cannot be selected deterministically."""


class ProbeManifestError(ProbeError):
    """Raised when the append-only probe manifest is malformed or conflicts."""


@dataclass(frozen=True)
class RedHeadDecision:
    """Conservative document-level decision for the expensive Luna lane."""

    is_red_head: bool
    decision: str
    reason_codes: tuple[str, ...]
    source_id: str
    title: str
    document_number: str | None = None
    evidence_field: str | None = None
    decision_version: str = RED_HEAD_DECISION_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_red_head": self.is_red_head,
            "decision": self.decision,
            "reason_codes": list(self.reason_codes),
            "source_id": self.source_id,
            "title": self.title,
            "document_number": self.document_number,
            "evidence_field": self.evidence_field,
            "decision_version": self.decision_version,
        }


class _LabelValueParser(HTMLParser):
    """Extract structured dt/dd pairs without scanning arbitrary body text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._active: str | None = None
        self._parts: list[str] = []
        self._label: str | None = None
        self.pairs: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in {"dt", "dd"}:
            self._active = tag
            self._parts = []

    def handle_data(self, data: str) -> None:
        if self._active is not None:
            self._parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag != self._active:
            return
        value = re.sub(r"\s+", " ", "".join(self._parts)).strip()
        if tag == "dt":
            self._label = value
        elif tag == "dd" and self._label is not None:
            self.pairs.append((self._label, value))
            self._label = None
        self._active = None
        self._parts = []


def _resolved_base_url() -> str:
    """Return the fixed endpoint, or one explicit research-only override.

    Overrides are read from the environment only (never stored in this
    repository) so a trial can use another OpenAI-compatible provider while
    every record still reports the base URL and model that actually ran.
    """

    override = os.environ.get("PROBE_BASE_URL_OVERRIDE", "").strip()
    return override if override else PROBE_BASE_URL


def _resolved_model() -> str:
    """Return the fixed probe model, or one explicit research-only override.

    The override is read from the environment only (never stored in this
    repository) so a trial can use another model on the same endpoint while
    every record still reports the model that actually ran.
    """

    override = os.environ.get("PROBE_MODEL_OVERRIDE", "").strip()
    return override if override else PROBE_MODEL


@dataclass(frozen=True)
class ProbeConfig:
    """The only model configuration permitted by this pilot."""

    provider: str = PROBE_PROVIDER
    base_url: str = PROBE_BASE_URL
    model: str = PROBE_MODEL
    transport_mode: str = PROBE_TRANSPORT_MODE
    temperature: float = PROBE_TEMPERATURE
    top_p: float = PROBE_TOP_P
    top_k: int | None = PROBE_TOP_K
    reasoning_effort: str = PROBE_REASONING_EFFORT
    thinking_budget: int | None = PROBE_THINKING_BUDGET

    def __post_init__(self) -> None:
        resolved_model = _resolved_model()
        resolved_base_url = _resolved_base_url()
        if self.model == PROBE_MODEL and resolved_model != PROBE_MODEL:
            object.__setattr__(self, "model", resolved_model)
        if self.base_url == PROBE_BASE_URL and resolved_base_url != PROBE_BASE_URL:
            object.__setattr__(self, "base_url", resolved_base_url)
        expected = {
            "provider": PROBE_PROVIDER,
            "base_url": resolved_base_url,
            "model": resolved_model,
            "transport_mode": PROBE_TRANSPORT_MODE,
            "temperature": PROBE_TEMPERATURE,
            "top_p": PROBE_TOP_P,
            "top_k": PROBE_TOP_K,
            "reasoning_effort": PROBE_REASONING_EFFORT,
            "thinking_budget": PROBE_THINKING_BUDGET,
        }
        for name, value in expected.items():
            if getattr(self, name) != value:
                raise ProbeError(f"probe configuration is fixed: {name} must be {value!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "base_url": self.base_url,
            "model": self.model,
            "transport_mode": self.transport_mode,
            "temperature": self.temperature,
            "top_p": self.top_p,
            "top_k": self.top_k,
            "reasoning_effort": self.reasoning_effort,
            "thinking_budget": self.thinking_budget,
        }


@dataclass(frozen=True)
class ParsedPolicyHTML:
    """Selected metadata and normalized body text from one official HTML page."""

    article_title: str
    pub_date: str | None
    description: str
    body_text: str
    effective_date: str | None = None

    @property
    def title(self) -> str:
        return self.article_title

    @property
    def published_at(self) -> str | None:
        return self.pub_date

    @property
    def body_hash(self) -> str:
        return hashlib.sha256(self.body_text.encode("utf-8")).hexdigest()

    def metadata(self) -> dict[str, Any]:
        return {
            "ArticleTitle": self.article_title,
            "PubDate": self.pub_date,
            "Description": self.description,
            "effective_date": self.effective_date,
            "body_hash": self.body_hash,
            "body_length": len(self.body_text),
        }


@dataclass(frozen=True)
class ProbeSummary:
    selected_count: int
    created_count: int
    idempotent_count: int
    json_success_count: int
    claim_count: int
    observed_claim_count: int
    evidence_mismatch_count: int
    failed_count: int
    validation_error_count: int
    gate_status: str
    output_path: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": PROBE_SCHEMA_VERSION,
            "selected_count": self.selected_count,
            "results_persisted": self.created_count + self.idempotent_count,
            "created_count": self.created_count,
            "idempotent_count": self.idempotent_count,
            "json_success_count": self.json_success_count,
            "claim_count": self.claim_count,
            "observed_claim_count": self.observed_claim_count,
            "evidence_mismatch_count": self.evidence_mismatch_count,
            "failed_count": self.failed_count,
            "validation_error_count": self.validation_error_count,
            "gate_status": self.gate_status,
            "output_path": self.output_path,
            "expansion_allowed": self.gate_status == "passed",
        }


def _normalise_text(value: str) -> str:
    value = value.replace("\xa0", " ").replace("\u200b", "").replace("\ufeff", "")
    value = re.sub(r"[ \t\f\v]+", " ", value)
    value = re.sub(r" *\n *", "\n", value)
    value = re.sub(r"\n{2,}", "\n", value)
    return value.strip()


def _normalise_scalar(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("\xa0", " ")).strip()


def _date_value(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = _normalise_scalar(str(value)) if value is not None else ""
    match = _DATE_RE.search(raw)
    if match is None:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _date_iso(value: Any) -> str | None:
    parsed = _date_value(value)
    return parsed.isoformat() if parsed else None


def _document_type_from_title(title: Any) -> str | None:
    """Derive the document type (文种) from the title suffix, never the LLM."""

    if not isinstance(title, str) or not title.strip():
        return None
    cleaned = title.strip()
    previous: str | None = None
    while cleaned != previous:
        previous = cleaned
        cleaned = re.sub(r"[(（](?:试行|暂行|征求意见稿)[)）]$", "", cleaned)
        cleaned = re.sub(r"[\s\u3000《》「」『』“”‘’\"'（）()【】\[\]、，。；：·—…]+$", "", cleaned)
    for suffix in sorted(_DOCUMENT_TYPE_SUFFIXES, key=len, reverse=True):
        if cleaned.endswith(suffix):
            return suffix
    return None


class _PolicyHTMLParser(HTMLParser):
    """Small HTML parser that keeps body text separate from site chrome."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.metadata: dict[str, str] = {}
        self._stack: list[tuple[str, bool, int | None, str]] = []
        self._fallback: list[str] = []
        self._preferred: dict[int, list[str]] = {}
        self._title_parts: list[str] = []
        self._heading_parts: list[str] = []
        self._pub_parts: list[str] = []
        self._effective_parts: list[str] = []
        self._body_seen = False

    @staticmethod
    def _attrs(attrs: list[tuple[str, str | None]]) -> dict[str, str]:
        return {str(key).lower(): (value or "") for key, value in attrs}

    @staticmethod
    def _marker(attrs: Mapping[str, str]) -> str:
        return " ".join(attrs.get(key, "") for key in ("id", "class", "role", "name")).lower()

    @classmethod
    def _noise(cls, tag: str, marker: str) -> bool:
        return tag in _NOISE_TAGS or any(token in marker for token in _NOISE_MARKERS)

    @staticmethod
    def _priority(tag: str, marker: str) -> int | None:
        for token, priority in _PREFERRED_MARKERS.items():
            if token in marker:
                return priority
        if tag in {"article", "main"}:
            return 1
        return None

    def _inside_body(self) -> bool:
        if any(tag == "body" for tag, *_ in self._stack):
            return True
        return not self._body_seen and not any(tag == "head" for tag, *_ in self._stack)

    def _active_priority(self) -> int | None:
        values = [priority for _, ignored, priority, _ in self._stack if not ignored and priority is not None]
        return min(values) if values else None

    @staticmethod
    def _separator(target: list[str]) -> None:
        if target and not target[-1].endswith("\n"):
            target.append("\n")

    def _separate_active(self) -> None:
        priority = self._active_priority()
        if priority is not None:
            target = self._preferred.setdefault(priority, [])
            self._separator(target)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attributes = self._attrs(attrs)
        name = attributes.get("name", "").lower()
        content = attributes.get("content", "")
        if name in {"articletitle", "pubdate", "publishdate", "description", "effectivedate", "effective_date"}:
            self.metadata[name] = _normalise_scalar(content)
        if tag == "body":
            self._body_seen = True

        parent_ignored = self._stack[-1][1] if self._stack else False
        marker = self._marker(attributes)
        ignored = parent_ignored or self._noise(tag, marker)
        priority = None if ignored else self._priority(tag, marker)
        if not ignored and self._inside_body() and tag in _BLOCK_TAGS:
            self._separator(self._fallback)
            self._separate_active()
        self._stack.append((tag, ignored, priority, marker))
        if not ignored and tag in _BLOCK_TAGS:
            self._separate_active()

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data: str) -> None:
        if not data or not self._inside_body() or any(ignored for _, ignored, *_ in self._stack):
            return
        self._fallback.append(data)
        priority = self._active_priority()
        if priority is not None:
            self._preferred.setdefault(priority, []).append(data)

        tags = [tag for tag, *_ in self._stack]
        markers = [marker for *_, marker in self._stack]
        if "title" in tags:
            self._title_parts.append(data)
        if any("xxgk_title" in marker or "article-title" in marker for marker in markers):
            self._heading_parts.append(data)
        if any("pubtime" in marker or "publish-time" in marker for marker in markers):
            self._pub_parts.append(data)
        if any("effective" in marker for marker in markers):
            self._effective_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if not self._stack:
            return
        index = next((i for i in range(len(self._stack) - 1, -1, -1) if self._stack[i][0] == tag), None)
        if index is None:
            return
        # Document-structure closers (</html>/</head>/</body>) that appear
        # while deeper elements are still open are template artifacts (e.g.
        # gov.cn pages embed </html> mid-body); ignoring them preserves the
        # body context so the document text is not dropped.
        if tag in {"html", "head", "body"} and index + 1 < len(self._stack):
            return
        current = self._stack[index]
        if not current[1] and self._inside_body() and tag in _BLOCK_TAGS:
            self._separator(self._fallback)
            self._separate_active()
        del self._stack[index:]

    def result(self) -> ParsedPolicyHTML:
        title = self.metadata.get("articletitle", "")
        if not title:
            title = _normalise_scalar("".join(self._heading_parts))
        if not title:
            title = _normalise_scalar("".join(self._title_parts))

        preferred = ""
        if self._preferred:
            preferred = "".join(self._preferred[min(self._preferred)])
        body = _normalise_text(preferred or "".join(self._fallback))
        pub_raw = self.metadata.get("pubdate") or self.metadata.get("publishdate") or "".join(self._pub_parts)
        effective_raw = self.metadata.get("effectivedate") or self.metadata.get("effective_date") or "".join(self._effective_parts)
        return ParsedPolicyHTML(
            article_title=_normalise_scalar(title),
            pub_date=_date_iso(pub_raw),
            description=_normalise_scalar(self.metadata.get("description", "")),
            body_text=body,
            effective_date=_date_iso(effective_raw),
        )


def parse_official_policy_html(html: str) -> ParsedPolicyHTML:
    """Parse the required metadata and normalized, evidence-addressable body."""

    if not isinstance(html, str):
        raise ProbeError("HTML input must be text")
    parser = _PolicyHTMLParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception as exc:
        raise ProbeError(f"HTML parsing failed: {exc}") from exc
    return parser.result()


# Short alias for callers that do not need the source-specific name.
parse_policy_html = parse_official_policy_html


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise ProbeManifestError(f"manifest does not exist: {path}")
    records: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ProbeManifestError(f"cannot read manifest: {path}") from exc
    for line_number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ProbeManifestError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise ProbeManifestError(f"manifest record at {path}:{line_number} must be an object")
        records.append(value)
    return records


def _candidate_date(record: Mapping[str, Any]) -> date:
    parsed = _date_value(record.get("published_at"))
    if parsed is None:
        raise ProbeSelectionError(f"candidate has no valid published_at: {record.get('candidate_id')!r}")
    return parsed


def select_probe_candidates(
    candidates: Iterable[Mapping[str, Any]],
    *,
    start: date = DEFAULT_START,
    end: date = DEFAULT_END,
    sample_size: int = DEFAULT_SAMPLE_SIZE,
    excluded_title_terms: tuple[str, ...] = EXCLUDED_TITLE_TERMS,
) -> list[dict[str, Any]]:
    """Select a deterministic time-spread sample from an existing manifest."""

    if end < start:
        raise ProbeSelectionError("end must not be before start")
    if sample_size <= 0:
        raise ProbeSelectionError("sample_size must be positive")

    eligible: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for raw in candidates:
        if not isinstance(raw, Mapping):
            raise ProbeSelectionError("candidate record must be an object")
        candidate = dict(raw)
        candidate_id = str(candidate.get("candidate_id", "")).strip()
        if not candidate_id:
            raise ProbeSelectionError("candidate_id must be present")
        published = _candidate_date(candidate)
        title = str(candidate.get("title", ""))
        if not (start <= published <= end):
            continue
        if any(term in title for term in excluded_title_terms):
            continue
        if candidate_id in seen_ids:
            raise ProbeSelectionError(f"duplicate eligible candidate_id: {candidate_id}")
        seen_ids.add(candidate_id)
        eligible.append(candidate)

    eligible.sort(key=lambda value: (_candidate_date(value), str(value["candidate_id"])))
    if len(eligible) < sample_size:
        raise ProbeSelectionError(f"need {sample_size} eligible candidates, found {len(eligible)}")
    if sample_size == 1:
        positions = [(len(eligible) - 1) // 2]
    else:
        last = len(eligible) - 1
        divisor = sample_size - 1
        positions = [(index * last + divisor // 2) // divisor for index in range(sample_size)]
    return [dict(eligible[position]) for position in positions]


# Explicit alias used by some batch callers.
select_uniform_policy_candidates = select_probe_candidates


def _safe_raw_path(root: Path, raw_path: str) -> Path:
    candidate = (root / raw_path).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError as exc:
        raise ProbeManifestError(f"snapshot raw_path escapes manifest directory: {raw_path!r}") from exc
    return candidate


_FORMAL_DOCUMENT_NUMBER_RE = re.compile(
    r"(?:[〔\[\(（]\d{4}[〕\]\)）]\d+(?:号|字)?|第\d+(?:号|字)|\d{4}年\d+号)"
)


def _normalise_document_number(value: object) -> str | None:
    if value is None:
        return None
    value = unicodedata.normalize("NFKC", str(value))
    value = re.sub(r"\s+", "", value).strip()
    return value or None


def _is_formal_document_number(value: object) -> bool:
    normalized = _normalise_document_number(value)
    return bool(normalized and _FORMAL_DOCUMENT_NUMBER_RE.search(normalized))


def _structured_document_number(html: str) -> tuple[str | None, str | None]:
    """Read only a labelled document-number field from the source HTML."""

    parser = _LabelValueParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        parser.pairs = []
    for label, value in parser.pairs:
        label_key = re.sub(r"[\s\u3000:：]", "", label)
        if label_key in {"文号", "发文字号"} and _is_formal_document_number(value):
            return _normalise_document_number(value), label_key

    # gov.cn uses a labelled text block rather than the MOA dt/dd template.
    # This fallback is still anchored to 发文字号, never to arbitrary body
    # occurrences such as 产品批准文号.
    plain = unescape(re.sub(r"<[^>]+>", " ", html))
    plain = re.sub(r"\s+", " ", plain)
    match = re.search(r"发文字号\s*[:：]?\s*([^\s]{2,80})", plain)
    if match and _is_formal_document_number(match.group(1)):
        return _normalise_document_number(match.group(1)), "发文字号"
    return None, None


def identify_red_head_document(
    candidate: Mapping[str, Any],
    *,
    html: str | None = None,
    snapshot: Mapping[str, Any] | None = None,
) -> RedHeadDecision:
    """Identify a formal red-head document without using an LLM.

    The positive gate requires an allow-listed official source, a non-empty
    title, and a formally formatted value in a labelled ``文号``/
    ``发文字号`` field of the raw document.  Missing or ambiguous evidence is
    fail-closed.  A reply can still be a formal red-head document; semantic
    relevance is handled by claim classification, not by this identity gate.
    """

    candidate = dict(candidate)
    snapshot_value = dict(snapshot or {})
    source_id = str(candidate.get("source_id") or snapshot_value.get("source_id") or "").strip()
    title = str(candidate.get("title") or "").strip()
    document_number: str | None = None
    evidence_field: str | None = None
    reasons: list[str] = []

    if html is not None:
        try:
            parsed = parse_official_policy_html(html)
            title = parsed.article_title or title
        except ProbeError:
            reasons.append("html_parse_failed")
        document_number, evidence_field = _structured_document_number(html)
    else:
        reasons.append("raw_html_not_available")
        # A caller may pass a previously verified structured field for a
        # manifest-only audit, but an unverified candidate field is never
        # enough when raw HTML is available.
        document_number = _normalise_document_number(
            candidate.get("document_number")
            or candidate.get("doc_number")
            or candidate.get("发文字号")
            or candidate.get("文号")
        )
        if document_number:
            evidence_field = "candidate_manifest"

    if source_id not in RED_HEAD_SOURCE_IDS:
        reasons.append("source_not_allowlisted")
    else:
        reasons.append("official_source_allowlisted")
    if not title:
        reasons.append("title_missing")
    else:
        reasons.append("title_present")
    if document_number is None:
        reasons.append("structured_document_number_missing")
    elif not _is_formal_document_number(document_number):
        reasons.append("document_number_format_unverified")
    else:
        reasons.extend(("structured_document_number", "formal_document_number"))

    positive = (
        source_id in RED_HEAD_SOURCE_IDS
        and bool(title)
        and evidence_field in {"文号", "发文字号"}
        and _is_formal_document_number(document_number)
    )
    return RedHeadDecision(
        is_red_head=positive,
        decision="red_head" if positive else "not_red_head",
        reason_codes=tuple(dict.fromkeys(reasons)),
        source_id=source_id,
        title=title,
        document_number=document_number,
        evidence_field=evidence_field,
    )


def red_head_decision_from_snapshot(
    candidate: Mapping[str, Any],
    snapshot: Mapping[str, Any] | None,
    *,
    snapshot_root: Path,
) -> RedHeadDecision:
    """Resolve and inspect one immutable snapshot for the red-head gate."""

    if not isinstance(snapshot, Mapping):
        return RedHeadDecision(
            is_red_head=False,
            decision="not_red_head",
            reason_codes=("snapshot_missing",),
            source_id=str(candidate.get("source_id") or ""),
            title=str(candidate.get("title") or ""),
        )
    raw_path = snapshot.get("raw_path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        return RedHeadDecision(
            is_red_head=False,
            decision="not_red_head",
            reason_codes=("snapshot_raw_path_missing",),
            source_id=str(candidate.get("source_id") or snapshot.get("source_id") or ""),
            title=str(candidate.get("title") or ""),
        )
    try:
        path = _safe_raw_path(snapshot_root, raw_path)
        html = path.read_text(encoding="utf-8", errors="replace")
    except (OSError, ProbeError) as exc:
        return RedHeadDecision(
            is_red_head=False,
            decision="not_red_head",
            reason_codes=("snapshot_raw_read_failed", type(exc).__name__),
            source_id=str(candidate.get("source_id") or snapshot.get("source_id") or ""),
            title=str(candidate.get("title") or ""),
        )
    return identify_red_head_document(candidate, html=html, snapshot=snapshot)


def select_red_head_candidates(
    candidates: Iterable[Mapping[str, Any]],
    snapshots: Iterable[Mapping[str, Any]],
    *,
    snapshot_root: Path,
    start: date = DEFAULT_START,
    end: date = DEFAULT_END,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Return only candidates proven red-head plus an auditable decision map."""

    if end < start:
        raise ProbeSelectionError("end must not be before start")
    snapshots_by_id: dict[str, dict[str, Any]] = {}
    for snapshot in snapshots:
        if not isinstance(snapshot, Mapping):
            raise ProbeSelectionError("snapshot record must be an object")
        snapshot_id = str(snapshot.get("snapshot_id") or "").strip()
        if not snapshot_id:
            raise ProbeSelectionError("snapshot_id must be present")
        if snapshot_id in snapshots_by_id:
            raise ProbeSelectionError(f"duplicate snapshot_id: {snapshot_id}")
        snapshots_by_id[snapshot_id] = dict(snapshot)

    selected: list[dict[str, Any]] = []
    decisions: dict[str, dict[str, Any]] = {}
    seen_ids: set[str] = set()
    for raw in candidates:
        if not isinstance(raw, Mapping):
            raise ProbeSelectionError("candidate record must be an object")
        candidate = dict(raw)
        candidate_id = str(candidate.get("candidate_id") or "").strip()
        if not candidate_id:
            raise ProbeSelectionError("candidate_id must be present")
        if candidate_id in seen_ids:
            raise ProbeSelectionError(f"duplicate candidate_id: {candidate_id}")
        seen_ids.add(candidate_id)
        published = _candidate_date(candidate)
        if not start <= published <= end:
            continue
        snapshot_id = str(candidate.get("document_snapshot_id") or candidate_id)
        decision = red_head_decision_from_snapshot(
            candidate,
            snapshots_by_id.get(snapshot_id),
            snapshot_root=snapshot_root,
        )
        decisions[candidate_id] = decision.to_dict()
        if decision.is_red_head:
            candidate["red_head_decision"] = decision.to_dict()
            selected.append(candidate)
    return selected, decisions


def count_red_head_candidates(
    candidate_manifest: Path | str,
    snapshot_manifest: Path | str,
    *,
    start: date = DEFAULT_START,
    end: date = DEFAULT_END,
) -> int:
    candidates = _read_jsonl(Path(candidate_manifest))
    snapshots = _read_jsonl(Path(snapshot_manifest))
    selected, _ = select_red_head_candidates(
        candidates,
        snapshots,
        snapshot_root=Path(snapshot_manifest).parent,
        start=start,
        end=end,
    )
    return len(selected)


def _json_canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _record_id(candidate_id: str, snapshot_id: str, body_hash: str, config: ProbeConfig) -> str:
    identity = "\x1f".join(
        (
            candidate_id,
            snapshot_id,
            body_hash,
            PROMPT_VERSION,
            _json_canonical(config.to_dict()),
            str(PROBE_REQUEST_TIMEOUT_SECONDS),
            str(PROBE_MAX_OUTPUT_TOKENS),
        )
    )
    return "probe:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _prompt_system() -> str:
    return (
        "你是官方政策文件结构化抽取器。只输出严格 JSON 对象，不要 Markdown、解释或额外键。"
        "对象结构必须是 {\"document\": {...}, \"claims\": [...]}。"
        "document 字段：doc_number（文号，逐字保留原文，无则 null）、effective_from（施行日期，ISO 日期或 null）、"
        "effective_to（废止日期，ISO 日期或 null；未声明废止时为 null）、total_funding_value（全文资金总额，"
        "能归一的单一 JSON 数字，多口径无法归一或非金额时为 null）、total_funding_unit（只能是 元、万元、亿元 "
        "之一或 null）。发文机关、发布日期和 URL 不需要输出。"
        "claims 每个元素是一个 PolicyClaim 候选，字段必须包含：target_raw、target_type、target_status、action、"
        "direction、instrument、scope、quant_value、quant_unit、deadline、implementation_stage、funding_source、"
        "evidence_spans、extraction_confidence、strength_score、status。target_type 只能是 industry 或 actor"
        "（industry=行业/产品/主体类型等作用对象，actor=行政收文主体）。target_status 只能是 normalized、"
        "temporary、ambiguous、unresolved；status 只能是 observed、ambiguous、rejected。target_raw 必须保留正文中的"
        "原始行业/对象名称，必须是政策作用的对象（行业、产品、主体类型等）；不要把收文主体或发文对象"
        "（如 各地、各单位、各省级农业农村部门、我部 等）作为 target_raw，若作用对象就是收文主体本身，"
        "请写出其职责涉及的具体对象，找不到时用 target_status=unresolved；不能确认标准行业时使用 temporary "
        "或 ambiguous，不要改写成别的行业。除 quant_value、quant_unit、deadline 外，所有字段都必须填写："
        "字符串字段不能为 null 或空字符串，无法从原文确定时使用与原文最接近的连续短语并用 status=ambiguous 标记。"
        "direction 只能使用 positive、negative、neutral、mixed、unknown 之一（不使用数字）；不确定时使用 unknown，"
        "不要使用 to、by、to_public、none、引导、推动等其他值。scope=政策目标或预期效果（原文短语，"
        "如“提高农产品质量品质”“降低粮食用量占比”），无明确目标时用与原文最接近的连续短语。quant_value "
        "只能是 JSON 数字或 null；无法表示为单一数字的日期区间或文字数量使用 null，并把原文保留在 scope。"
        "quant_unit 只能是标准计量单位（%、万元、亿元、万吨、个、家、项、年、月、日、天、次、卷等）或 null；"
        "禁止在 quant_unit 中放描述性文本（日期区间、流程要求、字数限制等），此类内容放 scope 或 evidence_spans。"
        "funding_source=资金来源（如“超长期特别国债”“中央财政”“地方财政”“自筹”）；原文未提及资金来源时为 null。"
        "deadline 使用 ISO 日期或 ISO datetime；extraction_confidence 使用 0 到 1 的数值。"
        "strength_score 必须是 0 到 10 的数值，按档位给分：0-2=仅方向性表态（如 鼓励、支持、倡导，"
        "无具体抓手）；3-5=引导性要求或倡导性任务；6-8=具体任务、指标、时限或明确约束；"
        "9-10=直接资金支持或强制约束（禁止、必须、罚款等）。整段只有方向表态时给 0-2 的低分；"
        "无法判断时给保守值，不要输出 0 到 10 之外的值。"
        "evidence_spans 必须是正文中的精确原文，使用 [{\"text\":\"...\"}]；必须逐字符复制连续子串，"
        "包括中文标点、空格和括号，不得翻译、概括、拼接或改写；引用不能跳过括号或插入语"
        "（如（以下简称“××”）），若想省略插入语，就选择正文中不含该插入语的更短完整子串；"
        "半角/全角标点必须与正文逐字符一致。无法逐字符找到时输出空数组并使用 ambiguous。"
        "没有政策主张就输出 {\"document\": {...}, \"claims\": []}。"
    )


def build_policy_claim_prompt(candidate: Mapping[str, Any], document: ParsedPolicyHTML) -> str:
    """Build the versioned prompt sent to the fixed model."""

    metadata = {
        "candidate_id": candidate.get("candidate_id"),
        "source_id": candidate.get("source_id"),
        "document_url": candidate.get("document_url"),
        "ArticleTitle": document.article_title,
        "PubDate": document.pub_date,
        "Description": document.description,
    }
    return (
        f"prompt_version={PROMPT_VERSION}\n"
        f"元数据：{_json_canonical(metadata)}\n"
        "以下是规范化正文，证据必须逐字符引用其中的连续子串：\n"
        "<正文开始>\n"
        f"{document.body_text}\n"
        "<正文结束>"
    )


def parse_structured_model_output(raw_output: str) -> dict[str, Any]:
    """Parse the v4 document+claims object; malformed output is a hard failure.

    Returns ``{"document": <dict or None>, "claims": [<dict>, ...]}``.  A
    missing or invalid ``document`` block is reported as ``None`` so the probe
    record can still carry claim extraction plus a validation error instead of
    failing the whole document.
    """

    if not isinstance(raw_output, str):
        raise ProbeError("model output must be a JSON string")
    try:
        parsed = json.loads(raw_output)
    except json.JSONDecodeError as exc:
        raise ProbeError(f"JSON parse failed: {exc.msg}") from exc
    if not isinstance(parsed, dict):
        raise ProbeError("model output must be a JSON object")
    raw_claims = parsed.get("claims")
    if not isinstance(raw_claims, list):
        raise ProbeError("model output claims must be a JSON array")
    if any(not isinstance(item, dict) for item in raw_claims):
        raise ProbeError("each model claim must be a JSON object")
    raw_document = parsed.get("document")
    document = dict(raw_document) if isinstance(raw_document, Mapping) else None
    return {"document": document, "claims": [dict(item) for item in raw_claims]}


def bind_evidence_spans(body_text: str, spans: Any) -> tuple[list[dict[str, Any]], list[str]]:
    """Bind model evidence to exact normalized-body offsets."""

    if not isinstance(spans, (list, tuple)):
        return [], ["evidence_spans must be a list"]
    if not spans:
        return [], ["evidence_spans is empty"]

    bound: list[dict[str, Any]] = []
    errors: list[str] = []
    for index, span in enumerate(spans):
        if isinstance(span, str):
            text = span
            start = None
            end = None
        elif isinstance(span, Mapping):
            text = span.get("text") or span.get("quote")
            start = span.get("start")
            end = span.get("end")
        else:
            errors.append(f"evidence_spans[{index}] must be a string or object")
            continue
        if not isinstance(text, str) or not text:
            errors.append(f"evidence_spans[{index}] text is empty")
            continue
        if start is None and end is None:
            start = body_text.find(text)
            end = start + len(text) if start >= 0 else None
        elif isinstance(start, int) and end is None:
            end = start + len(text)
        elif not isinstance(start, int) or not isinstance(end, int):
            errors.append(f"evidence_spans[{index}] start/end must be integers together")
            continue
        if not isinstance(start, int) or not isinstance(end, int) or start < 0 or end < start:
            errors.append(f"evidence_spans[{index}] has invalid offsets")
            continue
        if body_text[start:end] != text:
            errors.append(f"evidence_spans[{index}] is not an exact body substring")
            continue
        bound.append({"text": text, "start": start, "end": end})
    return (bound if not errors else []), errors


def _text_field(raw: Mapping[str, Any], name: str) -> str:
    value = raw.get(name)
    return value.strip() if isinstance(value, str) else ""


_DIRECTION_VALUES = frozenset({"positive", "negative", "neutral", "mixed", "unknown"})
_NUMERIC_TEXT_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")
_DESCRIPTIVE_QUANT_UNIT_RE = re.compile(
    r"[，；。：:、]|\d|不少于|不超过|不小于|左右|以上|以下|至|到|—|~"
)


_NUMERIC_DIRECTION_LABELS = {-1: "negative", 0: "neutral", 1: "positive"}


def _normalise_direction(value: Any) -> tuple[str, bool]:
    """Normalize model direction to string labels; numeric forms are mapped silently."""

    if value is None or value == "":
        return "unknown", False
    if isinstance(value, bool):
        return "unknown", True
    if isinstance(value, int) and value in _NUMERIC_DIRECTION_LABELS:
        return _NUMERIC_DIRECTION_LABELS[value], False
    if isinstance(value, float) and value == int(value) and int(value) in _NUMERIC_DIRECTION_LABELS:
        return _NUMERIC_DIRECTION_LABELS[int(value)], False
    if isinstance(value, str):
        value = value.strip()
        if value in _DIRECTION_VALUES:
            return value, False
        if value in {"-1", "0", "1"}:
            return _NUMERIC_DIRECTION_LABELS[int(value)], False
    return "unknown", True


def _normalise_quant_value(value: Any) -> tuple[int | float | None, bool]:
    """Retain scalar quantities; do not invent a number from a text range."""

    if value is None or value == "":
        return None, False
    if isinstance(value, bool):
        return None, True
    if isinstance(value, (int, float)):
        return value, False
    if isinstance(value, str):
        value = value.strip()
        if _NUMERIC_TEXT_RE.fullmatch(value):
            number = float(value)
            return (int(number) if number.is_integer() else number), True
    return None, True


def _normalise_strength_score(value: Any) -> tuple[float | None, bool]:
    """Keep a 0-10 strength score; clear anything else for review."""

    if value is None or value == "":
        return None, False
    if isinstance(value, bool):
        return None, True
    if isinstance(value, (int, float)):
        score = float(value)
        return (score, False) if 0 <= score <= 10 else (None, True)
    if isinstance(value, str):
        value = value.strip()
        if _NUMERIC_TEXT_RE.fullmatch(value):
            score = float(value)
            return (score, False) if 0 <= score <= 10 else (None, True)
    return None, True


def _build_claim(
    raw: Mapping[str, Any],
    *,
    candidate: Mapping[str, Any],
    snapshot: Mapping[str, Any],
    document: ParsedPolicyHTML,
    document_metadata: Mapping[str, Any],
    claim_index: int,
    config: ProbeConfig,
) -> tuple[dict[str, Any] | None, list[str], bool, bool]:
    """Return (claim, validation errors, evidence mismatch, observed downgrade)."""

    def classify_target_type(target_raw: str, model_target_type: str) -> str:
        """Return a deterministic target_type label for the raw target phrase.

        The prompt does not ask the model for target_type, so the default is
        "industry".  Administrative-actor phrases (addressees such as 各地/
        各单位/各省级农业农村部门) are relabeled "actor" so review lanes can
        tell industry signals apart from directed-action claims without
        another LLM call.  A non-empty model value is kept as-is.
        """

        if model_target_type:
            return model_target_type
        text = target_raw.strip()
        if not text:
            return "industry"
        if text.startswith(_ACTOR_TARGET_PREFIXES) or text.endswith(_ACTOR_TARGET_SUFFIXES):
            return "actor"
        return "industry"

    target_raw = _text_field(raw, "target_raw")
    model_target_status = _text_field(raw, "target_status")
    claim_errors: list[str] = []
    model_warnings: list[str] = []
    if model_target_status not in {"normalized", "temporary", "ambiguous", "unresolved"}:
        model_warnings.append("target_status from model is invalid")

    if target_raw in _KNOWN_INDUSTRIES:
        target_status = "normalized"
        target_id: str | None = target_raw
    else:
        target_status = model_target_status if model_target_status in {"temporary", "ambiguous", "unresolved"} else "temporary"
        target_id = None

    evidence, evidence_errors = bind_evidence_spans(document.body_text, raw.get("evidence_spans"))
    claim_errors.extend(evidence_errors)
    model_status = raw.get("status", "ambiguous")
    if model_status not in {"observed", "ambiguous", "rejected"}:
        model_warnings.append("status from model is invalid")
        model_status = "ambiguous"

    raw_direction = raw.get("direction", "unknown")
    direction, direction_warning = _normalise_direction(raw_direction)
    raw_quant = raw.get("quant_value")
    quant_value, quant_warning = _normalise_quant_value(raw_quant)
    normalization_warnings: list[str] = []
    if direction_warning:
        normalization_warnings.append("direction was normalized to unknown")
    if quant_warning:
        normalization_warnings.append("non-scalar quant_value was cleared")
    model_warnings.extend(normalization_warnings)
    claim_errors.extend(normalization_warnings)
    raw_strength = raw.get("strength_score")
    strength_score, strength_warning = _normalise_strength_score(raw_strength)
    if strength_warning:
        claim_errors.append("strength_score was cleared because it was not a valid 0-10 number")
    raw_quant_unit = raw.get("quant_unit")
    if raw_quant_unit in (None, ""):
        quant_unit = None
    elif isinstance(raw_quant_unit, str):
        quant_unit = raw_quant_unit.strip() or None
    else:
        quant_unit = None
        normalization_warnings.append("quant_unit was cleared because it was not a string")
        model_warnings.append("quant_unit was cleared because it was not a string")
        claim_errors.append("quant_unit was cleared because it was not a string")
    if quant_unit and _DESCRIPTIVE_QUANT_UNIT_RE.search(quant_unit):
        quant_unit = None
        normalization_warnings.append("quant_unit was cleared because it is descriptive")
        model_warnings.append("quant_unit was cleared because it is descriptive")
        claim_errors.append("quant_unit was cleared because it is descriptive")
    raw_funding_source = raw.get("funding_source")
    if raw_funding_source in (None, ""):
        funding_source = None
    elif isinstance(raw_funding_source, str):
        funding_source = raw_funding_source.strip() or None
    else:
        funding_source = None
        normalization_warnings.append("funding_source was cleared because it was not a string")
        model_warnings.append("funding_source was cleared because it was not a string")
        claim_errors.append("funding_source was cleared because it was not a string")
    claim_errors.extend(model_warnings)
    observed_downgrade = model_status == "observed" and bool(evidence_errors or model_warnings)
    status = "ambiguous" if observed_downgrade else model_status
    raw_deadline = raw.get("deadline")
    deadline: Any = None if raw_deadline in (None, "") else raw_deadline
    snapshot_id = str(snapshot.get("snapshot_id") or candidate.get("document_snapshot_id") or "")
    claim_id = hashlib.sha256(
        f"{candidate.get('candidate_id')}\x1f{snapshot_id}\x1f{document.body_hash}\x1f{claim_index}".encode("utf-8")
    ).hexdigest()
    attributes = {
        "source": "official_policy_glm_probe",
        "source_ref": candidate.get("document_url", ""),
        "model_target_status": model_target_status,
        "effective_from_source": document_metadata.get("effective_from_source"),
        "available_at_source": "snapshot.retrieved_at",
    }
    target_type = classify_target_type(target_raw, _text_field(raw, "target_type"))
    review_hints: list[str] = []
    if target_type == "actor":
        review_hints.append("target_raw is an administrative actor/addressee, not an industry")
    if strength_score is not None and strength_score >= 8 and quant_value is None:
        review_hints.append("strength_score >= 8 without quant_value; verify the 0-10 scale in review")
    if review_hints:
        attributes["review_hints"] = review_hints
    if model_warnings:
        attributes["model_normalization_warnings"] = model_warnings
    claim = PolicyClaim(
        claim_id=f"probe-claim:{claim_id}",
        doc_id=snapshot_id,
        target_type=target_type,
        target_id=target_id,
        target_raw=target_raw,
        target_status=target_status,
        action=_text_field(raw, "action"),
        direction=direction,
        instrument=_text_field(raw, "instrument"),
        scope=_text_field(raw, "scope"),
        quant_value=quant_value,
        quant_unit=quant_unit,
        deadline=deadline,
        implementation_stage=_text_field(raw, "implementation_stage"),
        strength_score=strength_score,
        funding_source=funding_source,
        attributes=attributes,
        evidence_spans=tuple(evidence),
        extraction_confidence=raw.get("extraction_confidence", 0.0),
        extractor_version=f"{PROMPT_VERSION}:{config.model}",
        status=status,
    )
    try:
        claim.validate()
    except Exception as exc:
        claim_errors.extend(str(exc).split("; "))
        return None, sorted(set(claim_errors)), bool(evidence_errors), observed_downgrade
    return claim.to_dict(), sorted(set(claim_errors)), bool(evidence_errors), observed_downgrade


def _normalise_document_extraction(
    raw_document: Mapping[str, Any] | None,
    *,
    parsed: ParsedPolicyHTML,
    candidate: Mapping[str, Any],
    snapshot: Mapping[str, Any],
    published_at: str,
    effective_from: str,
    effective_from_source: str,
) -> tuple[dict[str, Any], list[str]]:
    """Normalize the LLM document block into the reviewable extraction record.

    Issuer, published date and URL come from the snapshot/candidate manifests;
    ``document_type`` comes from the title-suffix rule; only ``doc_number``,
    ``effective_from``/``effective_to`` and the total-funding pair come from
    the LLM.  A missing block is recorded as ``status=missing`` with a
    validation error instead of blocking the manifest write.
    """

    errors: list[str] = []
    title = parsed.article_title or str(candidate.get("title") or "")
    document_type = _document_type_from_title(title)
    issuer = str(candidate.get("issuer") or snapshot.get("issuer") or "")
    document_url = str(candidate.get("document_url") or snapshot.get("final_url") or "")
    published_at_source = "html_PubDate" if parsed.pub_date else "candidate_manifest"
    if not isinstance(raw_document, Mapping):
        return {
            "status": "missing",
            "doc_number": None,
            "document_type": document_type,
            "document_type_source": "title_suffix_rule",
            "effective_from": effective_from,
            "effective_from_source": effective_from_source,
            "effective_to": None,
            "effective_to_source": None,
            "total_funding_value": None,
            "total_funding_unit": None,
            "issuer": issuer,
            "published_at": published_at,
            "published_at_source": published_at_source,
            "document_url": document_url,
        }, ["document_extraction is missing from model output"]

    doc_number = raw_document.get("doc_number")
    if doc_number in (None, ""):
        doc_number = None
    elif isinstance(doc_number, str):
        doc_number = doc_number.strip() or None
    else:
        errors.append("doc_number was cleared because it was not a string")
        doc_number = None

    if raw_document.get("effective_from") not in (None, ""):
        model_effective_from = _date_iso(raw_document.get("effective_from"))
        if model_effective_from is None:
            errors.append("effective_from from model is not a valid ISO date; kept existing fallback")
        else:
            effective_from = model_effective_from
            effective_from_source = "model_extraction"

    effective_to: str | None = None
    effective_to_source: str | None = None
    if raw_document.get("effective_to") not in (None, ""):
        effective_to = _date_iso(raw_document.get("effective_to"))
        if effective_to is None:
            errors.append("effective_to from model is not a valid ISO date; cleared to null")
        else:
            effective_to_source = "model_extraction"
    if effective_to is not None and effective_to < effective_from:
        errors.append("effective_to from model precedes effective_from; cleared to null")
        effective_to = None
        effective_to_source = None

    raw_funding_value = raw_document.get("total_funding_value")
    total_funding_value, funding_value_warning = _normalise_quant_value(raw_funding_value)
    if raw_funding_value not in (None, "") and total_funding_value is None:
        errors.append("total_funding_value was cleared because it was not a single number")
    elif funding_value_warning and total_funding_value is not None:
        errors.append("total_funding_value was parsed from a numeric string")
    total_funding_unit = raw_document.get("total_funding_unit")
    if total_funding_unit in (None, ""):
        total_funding_unit = None
    elif isinstance(total_funding_unit, str):
        unit = total_funding_unit.strip()
        if unit in _FUNDING_UNITS:
            total_funding_unit = unit
        else:
            errors.append("total_funding_unit was cleared because it is not one of 元/万元/亿元")
            total_funding_unit = None
    else:
        errors.append("total_funding_unit was cleared because it was not a string")
        total_funding_unit = None
    if total_funding_value is not None and total_funding_unit is None:
        errors.append("total_funding_unit is required when total_funding_value is present")
    elif total_funding_value is None:
        total_funding_unit = None

    return {
        "status": "completed",
        "doc_number": doc_number,
        "document_type": document_type,
        "document_type_source": "title_suffix_rule",
        "effective_from": effective_from,
        "effective_from_source": effective_from_source,
        "effective_to": effective_to,
        "effective_to_source": effective_to_source,
        "total_funding_value": total_funding_value,
        "total_funding_unit": total_funding_unit,
        "issuer": issuer,
        "published_at": published_at,
        "published_at_source": published_at_source,
        "document_url": document_url,
    }, errors


def _common_record(candidate: Mapping[str, Any], snapshot: Mapping[str, Any], config: ProbeConfig) -> dict[str, Any]:
    candidate_id = str(candidate.get("candidate_id", ""))
    snapshot_id = str(snapshot.get("snapshot_id") or candidate.get("document_snapshot_id") or "")
    record = {
        "schema_version": PROBE_SCHEMA_VERSION,
        "record_id": _record_id(candidate_id, snapshot_id, "", config),
        "candidate_id": candidate_id,
        "snapshot_id": snapshot_id,
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "factor_proposal_created": False,
        "provider": config.provider,
        "model": config.model,
        "temperature": config.temperature,
        "top_p": config.top_p,
        "top_k": config.top_k,
        "request_timeout_seconds": PROBE_REQUEST_TIMEOUT_SECONDS,
        "max_output_tokens": PROBE_MAX_OUTPUT_TOKENS,
        "transport_retry_count": 0,
        "config": config.to_dict(),
        "prompt_version": PROMPT_VERSION,
    }
    if isinstance(candidate.get("red_head_decision"), Mapping):
        record["red_head_decision"] = dict(candidate["red_head_decision"])
    return record


def _failed_record(
    common: Mapping[str, Any],
    *,
    reason: str,
    parsed: ParsedPolicyHTML | None = None,
    raw_model_output: Any = None,
    json_parse_ok: bool | None = None,
) -> dict[str, Any]:
    record = dict(common)
    if parsed is not None:
        record.update({"document": parsed.metadata(), "body_hash": parsed.body_hash})
    record.update(
        {
            "status": "failed",
            "json_parse_ok": json_parse_ok,
            "raw_model_output": raw_model_output,
            "parsed_model_output": None,
            "document_extraction": {"status": "missing", "reason": reason},
            "claims": [],
            "claim_count": 0,
            "failure_reason": reason,
            "failure_reasons": [reason],
            "validation_ok": False,
            "luna_called": False,
        }
    )
    return record


def _process_candidate(
    candidate: Mapping[str, Any],
    snapshot: Mapping[str, Any],
    *,
    snapshot_root: Path,
    chat_fn: Callable[..., str],
    config: ProbeConfig,
) -> dict[str, Any]:
    common = _common_record(candidate, snapshot, config)
    raw_path_value = snapshot.get("raw_path")
    if not isinstance(raw_path_value, str) or not raw_path_value:
        return _failed_record(common, reason="snapshot raw_path is missing")
    try:
        raw_path = _safe_raw_path(snapshot_root, raw_path_value)
        html = raw_path.read_text(encoding="utf-8", errors="replace")
        parsed = parse_official_policy_html(html)
        if not parsed.article_title:
            candidate_title = str(candidate.get("title") or "").strip()
            if candidate_title:
                parsed = replace(parsed, article_title=candidate_title)
    except Exception as exc:
        return _failed_record(common, reason=f"document_parse_failed: {exc}")

    record = dict(common)
    record.update(
        {
            "record_id": _record_id(
                str(candidate.get("candidate_id", "")),
                str(snapshot.get("snapshot_id") or candidate.get("document_snapshot_id") or ""),
                parsed.body_hash,
                config,
            ),
            "document": parsed.metadata(),
            "body_hash": parsed.body_hash,
            "snapshot_content_hash": snapshot.get("content_hash"),
            "retrieved_at": snapshot.get("retrieved_at"),
            "document_url": candidate.get("document_url") or snapshot.get("final_url"),
            "luna_called": False,
        }
    )
    candidate_published = _date_iso(candidate.get("published_at"))
    published_at = parsed.pub_date or candidate_published
    if published_at is None:
        return _failed_record(record, reason="published_at has no valid date", parsed=parsed)
    retrieved_at = snapshot.get("retrieved_at")
    source_ref = str(candidate.get("document_url") or snapshot.get("final_url") or "")
    effective_from = parsed.effective_date or published_at
    effective_from_source = "html_effective_date" if parsed.effective_date else "published_at_fallback"
    try:
        policy_document = PolicyDocument(
            doc_id=str(snapshot.get("snapshot_id") or candidate.get("document_snapshot_id") or ""),
            issuer=str(candidate.get("issuer") or snapshot.get("issuer") or "official_policy"),
            document_type="official_policy_html",
            document_status="research_only",
            published_at=published_at,
            available_at=retrieved_at,
            effective_from=effective_from,
            content_hash=str(snapshot.get("content_hash") or parsed.body_hash),
            source_ref=source_ref,
            retrieved_at=retrieved_at,
        )
        policy_document.validate()
    except Exception as exc:
        return _failed_record(record, reason=f"document_validation_failed: {exc}", parsed=parsed)

    document_metadata = {
        "published_at": published_at,
        "published_at_source": "html_PubDate" if parsed.pub_date else "candidate_manifest",
        "available_at": retrieved_at,
        "available_at_source": "snapshot.retrieved_at",
        "effective_from": effective_from,
        "effective_from_source": effective_from_source,
    }
    record["document_timestamps"] = document_metadata
    record.update(
        {
            "published_at": published_at,
            "available_at": retrieved_at,
            "available_at_source": "snapshot.retrieved_at",
            "effective_from": effective_from,
            "effective_from_source": effective_from_source,
        }
    )
    prompt = build_policy_claim_prompt(candidate, parsed)
    raw_output: Any = None
    model_output: dict[str, Any] | None = None
    last_error: Exception | None = None
    transport_retries = 0
    for attempt in range(PROBE_TRANSPORT_RETRIES + 1):
        try:
            raw_output = chat_fn(
                system="",
                user=_prompt_system() + "\n\n" + prompt,
                model=config.model,
                temperature=config.temperature,
                top_p=config.top_p,
                top_k=config.top_k,
            )
            record["luna_called"] = True
            model_output = parse_structured_model_output(raw_output)
            break
        except ProbeError as exc:
            last_error = exc
            break
        except Exception as exc:
            last_error = exc
            if attempt >= PROBE_TRANSPORT_RETRIES or not _is_transport_error(exc):
                break
            transport_retries += 1
            time.sleep(PROBE_RETRY_BACKOFF_SECONDS * (attempt + 1))
    record["transport_retry_count"] = transport_retries
    if model_output is None:
        return _failed_record(
            record,
            reason=f"llm_or_json_failed: {last_error}",
            parsed=parsed,
            raw_model_output=raw_output,
            json_parse_ok=False,
        )

    document_extraction, document_extraction_errors = _normalise_document_extraction(
        model_output.get("document"),
        parsed=parsed,
        candidate=candidate,
        snapshot=snapshot,
        published_at=published_at,
        effective_from=effective_from,
        effective_from_source=effective_from_source,
    )
    raw_claims = model_output["claims"]
    claims: list[dict[str, Any]] = []
    validation_errors: list[str] = [f"document_extraction: {error}" for error in document_extraction_errors]
    evidence_mismatch_count = 0
    observed_downgrades: list[int] = []
    for index, raw_claim in enumerate(raw_claims):
        claim, errors, evidence_mismatch, downgraded = _build_claim(
            raw_claim,
            candidate=candidate,
            snapshot=snapshot,
            document=parsed,
            document_metadata=document_metadata,
            claim_index=index,
            config=config,
        )
        if claim is not None:
            claims.append(claim)
        if errors:
            validation_errors.extend([f"claim[{index}]: {error}" for error in errors])
        if evidence_mismatch:
            evidence_mismatch_count += 1
        if downgraded:
            observed_downgrades.append(index)

    record.update(
        {
            "status": "completed",
            "json_parse_ok": True,
            "raw_model_output": raw_output,
            "parsed_model_output": model_output,
            "document_extraction": document_extraction,
            "claims": claims,
            "claim_count": len(claims),
            "raw_claim_count": len(raw_claims),
            "validation_ok": not validation_errors,
            "validation_errors": sorted(set(validation_errors)),
            "evidence_mismatch_count": evidence_mismatch_count,
            "observed_downgraded_indices": observed_downgrades,
        }
    )
    return record


def _make_siliconflow_chat(config: ProbeConfig) -> Callable[..., str]:
    """Build exactly one OpenAI-compatible client; never select another model."""

    try:
        from openai import OpenAI
    except Exception as exc:
        raise ProbeError(f"cannot initialize SiliconFlow OpenAI client: {exc}") from exc
    api_key = os.environ.get("LLM_API_KEY") or os.environ.get("SILICONFLOW_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise ProbeError("missing LLM_API_KEY (or SILICONFLOW_API_KEY/OPENAI_API_KEY)")
    try:
        client = OpenAI(
            api_key=api_key,
            base_url=config.base_url,
            timeout=PROBE_REQUEST_TIMEOUT_SECONDS,
            max_retries=0,
        )
    except Exception as exc:
        raise ProbeError(f"cannot initialize SiliconFlow OpenAI client: {exc}") from exc

    def call(**kwargs: Any) -> str:
        extra_body: dict[str, Any] = {}
        if config.top_k is not None:
            extra_body["top_k"] = config.top_k
        if config.thinking_budget is not None:
            extra_body["thinking_budget"] = config.thinking_budget
        response = client.chat.completions.create(
            model=config.model,
            max_tokens=PROBE_MAX_OUTPUT_TOKENS,
            temperature=config.temperature,
            top_p=config.top_p,
            reasoning_effort=config.reasoning_effort,
            messages=[
                {"role": "user", "content": str(kwargs["user"])},
            ],
            extra_body=extra_body,
        )
        message = response.choices[0].message
        return message.content or getattr(message, "reasoning_content", "") or ""

    return call


def make_official_policy_chat(
    config: ProbeConfig,
    *,
    strict_official: bool = False,
) -> Callable[..., str]:
    """Build the official Luna client with its dedicated credential only."""

    if strict_official and (
        config.base_url not in PROBE_ALLOWED_BASE_URLS
        or config.model != PROBE_MODEL
        or config.reasoning_effort != PROBE_REASONING_EFFORT
    ):
        raise ProbeError(
            "formal official lane requires an approved Luna endpoint plus the fixed Luna model and reasoning effort"
        )

    try:
        from openai import OpenAI
    except Exception as exc:
        raise ProbeError(f"cannot initialize official OpenAI client: {exc}") from exc
    try:
        import httpx
    except Exception as exc:
        raise ProbeError(f"cannot initialize direct official HTTP client: {exc}") from exc
    api_key = os.environ.get(OFFICIAL_POLICY_API_KEY_ENV, "").strip()
    if not api_key:
        raise ProbeError(f"missing {OFFICIAL_POLICY_API_KEY_ENV}")
    try:
        http_client = httpx.Client(
            timeout=PROBE_REQUEST_TIMEOUT_SECONDS,
            trust_env=False,
        )
        client = OpenAI(
            api_key=api_key,
            base_url=config.base_url,
            timeout=PROBE_REQUEST_TIMEOUT_SECONDS,
            max_retries=0,
            http_client=http_client,
        )
    except Exception as exc:
        raise ProbeError(f"cannot initialize official OpenAI client: {exc}") from exc

    def call(**kwargs: Any) -> str:
        extra_body: dict[str, Any] = {}
        if config.top_k is not None:
            extra_body["top_k"] = config.top_k
        if config.thinking_budget is not None:
            extra_body["thinking_budget"] = config.thinking_budget
        response = client.chat.completions.create(
            model=config.model,
            max_tokens=PROBE_MAX_OUTPUT_TOKENS,
            temperature=config.temperature,
            top_p=config.top_p,
            reasoning_effort=config.reasoning_effort,
            messages=[
                {"role": "user", "content": str(kwargs["user"])},
            ],
            extra_body=extra_body,
        )
        message = response.choices[0].message
        return message.content or getattr(message, "reasoning_content", "") or ""

    return call


def _is_transport_error(exc: Exception) -> bool:
    """Return True for transient transport/server failures worth retrying."""

    status = getattr(exc, "status_code", None)
    if isinstance(status, int) and (status == 429 or 500 <= status < 600):
        return True
    return type(exc).__name__ in {"APIConnectionError", "APITimeoutError"}


class ProbeManifestStore:
    """Append-only, record-id keyed store for research probe results."""

    def __init__(self, path: Path | str = PROBE_MANIFEST) -> None:
        self.path = Path(path)

    def append(self, record: Mapping[str, Any]) -> bool:
        value = dict(record)
        record_id = str(value.get("record_id", ""))
        if not record_id:
            raise ProbeManifestError("probe record_id is required")
        existing: dict[str, dict[str, Any]] = {}
        if self.path.exists():
            for item in _read_jsonl(self.path):
                prior_id = str(item.get("record_id", ""))
                if prior_id in existing:
                    raise ProbeManifestError(f"duplicate probe record_id: {prior_id}")
                existing[prior_id] = item
        prior = existing.get(record_id)
        if prior is not None:
            if _json_canonical(prior) != _json_canonical(value):
                raise ProbeManifestError(f"probe record conflict: {record_id}")
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(_json_canonical(value) + "\n")
        return True


def _forbidden_output(path: Path) -> bool:
    parts = {part.lower() for part in path.parts}
    return (
        ("factor" in parts and "daily" in parts)
        or "factor_proposals" in parts
        or "signals" in parts
        or "backtest" in parts
        or "selection" in parts
    )


def run_official_policy_probe(
    *,
    candidate_manifest: Path | str = OFFICIAL_POLICY_CANDIDATE_MANIFEST,
    snapshot_manifest: Path | str = OFFICIAL_POLICY_SNAPSHOT_MANIFEST,
    output_path: Path | str = PROBE_MANIFEST,
    start: date = DEFAULT_START,
    end: date = DEFAULT_END,
    sample_size: int = DEFAULT_SAMPLE_SIZE,
    excluded_title_terms: tuple[str, ...] = EXCLUDED_TITLE_TERMS,
    resume_existing: bool = True,
    red_head_only: bool = False,
    chat_fn: Callable[..., str] | None = None,
    config: ProbeConfig | None = None,
) -> ProbeSummary:
    """Run the bounded pilot and persist one result for every selected file."""

    if config is None:
        config = ProbeConfig()
    output = Path(output_path)
    if _forbidden_output(output):
        raise ProbeError(f"probe output is outside the research-only lane: {output}")
    candidates = _read_jsonl(Path(candidate_manifest))
    snapshots = _read_jsonl(Path(snapshot_manifest))
    if red_head_only:
        candidates, _ = select_red_head_candidates(
            candidates,
            snapshots,
            snapshot_root=Path(snapshot_manifest).parent,
            start=start,
            end=end,
        )
    selected = select_probe_candidates(
        candidates,
        start=start,
        end=end,
        sample_size=sample_size,
        excluded_title_terms=excluded_title_terms,
    )
    snapshots_by_id: dict[str, dict[str, Any]] = {}
    for item in snapshots:
        snapshot_id = str(item.get("snapshot_id", ""))
        if snapshot_id in snapshots_by_id:
            raise ProbeManifestError(f"duplicate snapshot_id: {snapshot_id}")
        snapshots_by_id[snapshot_id] = item
    snapshot_root = Path(snapshot_manifest).parent

    initialization_error: Exception | None = None
    if chat_fn is None:
        try:
            chat_fn = _make_siliconflow_chat(config)
        except Exception as exc:
            initialization_error = exc

            def unavailable_chat(**_: Any) -> str:
                raise ProbeError(str(initialization_error))

            chat_fn = unavailable_chat

    store = ProbeManifestStore(output)
    existing_by_key: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    if resume_existing and output.exists():
        for prior in _read_jsonl(output):
            if prior.get("status") != "completed":
                continue
            key = (
                str(prior.get("candidate_id") or ""),
                str(prior.get("snapshot_id") or ""),
                _json_canonical(prior.get("config") or {}),
                str(prior.get("prompt_version") or ""),
            )
            previous = existing_by_key.get(key)
            if previous is not None and _json_canonical(previous) != _json_canonical(prior):
                raise ProbeManifestError(
                    f"completed probe record conflict for candidate: {key[0]}"
                )
            existing_by_key[key] = prior
    records: list[dict[str, Any]] = []
    created = 0
    idempotent = 0
    for candidate in selected:
        snapshot_id = str(candidate.get("document_snapshot_id") or candidate.get("candidate_id") or "")
        snapshot = snapshots_by_id.get(snapshot_id)
        resume_key = (
            str(candidate.get("candidate_id") or ""),
            snapshot_id,
            _json_canonical(config.to_dict()),
            PROMPT_VERSION,
        )
        prior = existing_by_key.get(resume_key)
        if prior is not None and (
            not red_head_only or prior.get("red_head_decision") is not None
        ):
            records.append(prior)
            idempotent += 1
            continue
        if snapshot is None:
            common = _common_record(candidate, {"snapshot_id": snapshot_id}, config)
            record = _failed_record(common, reason=f"snapshot not found: {snapshot_id}")
        else:
            record = _process_candidate(candidate, snapshot, snapshot_root=snapshot_root, chat_fn=chat_fn, config=config)
        records.append(record)
        if store.append(record):
            created += 1
        else:
            idempotent += 1

    json_success = sum(1 for record in records if record.get("json_parse_ok") is True)
    claim_count = sum(int(record.get("claim_count", 0)) for record in records)
    observed_count = sum(
        sum(1 for claim in record.get("claims", []) if isinstance(claim, Mapping) and claim.get("status") == "observed")
        for record in records
    )
    evidence_mismatches = sum(int(record.get("evidence_mismatch_count", 0)) for record in records)
    failed = sum(1 for record in records if record.get("status") == "failed")
    validation_errors = sum(1 for record in records if record.get("validation_ok") is False)
    passed = (
        len(records) == sample_size
        and created + idempotent == sample_size
        and (json_success == len(records) if red_head_only else sample_size == DEFAULT_SAMPLE_SIZE and json_success >= 18)
        and (failed == 0 if red_head_only else True)
        and evidence_mismatches == 0
        and all(
            claim.get("status") != "observed" or not record.get("validation_errors")
            for record in records
            for claim in record.get("claims", [])
            if isinstance(claim, Mapping)
        )
    )
    return ProbeSummary(
        selected_count=len(records),
        created_count=created,
        idempotent_count=idempotent,
        json_success_count=json_success,
        claim_count=claim_count,
        observed_claim_count=observed_count,
        evidence_mismatch_count=evidence_mismatches,
        failed_count=failed,
        validation_error_count=validation_errors,
        gate_status="passed" if passed else "pause_expansion",
        output_path=str(output),
    )


# Convenient short alias for scripts and tests.
run_policy_probe = run_official_policy_probe
