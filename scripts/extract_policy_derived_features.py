"""Research-only derived features for official-policy probe claims.

Reads a probe manifest (default: v7), the snapshot manifest, and the raw
MOA HTML bodies, then derives four conservative features per observed claim:

- ``policy_delta``: marginal direction (+1 / -1 / 0 / null) from evidence
  text (fallback: action).  Rule order: numeric 由X..Y comparison first,
  then positive words, negative words, then goal statements (0).  Missing
  marginal language yields null.  Suspicious rule hits are recorded in
  ``attributes.review_hints``, never as validation errors.
- ``has_attachment`` / ``attachments``: attachment titles after an
  ``附件:`` marker in the document body.
- ``legal_basis``: superior document citations (根据/依据/按照《...》) in
  the first 600 characters of the body.
- ``applicable_scope``: all / conditional / pilot / null from
  target_raw + scope + evidence markers.

Everything stays in the research_probe lane: nothing is written to
``policy_store``, no factor is registered, no signal or backtest is
produced, and ``production_allowed=false`` is untouched.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.official_policy_probe import (  # noqa: E402
    PROBE_DIR,
    _safe_raw_path,
    parse_official_policy_html,
)
from core.official_policy_sources import (  # noqa: E402
    OFFICIAL_POLICY_RAW_DIR,
    OFFICIAL_POLICY_SNAPSHOT_MANIFEST,
)

DERIVED_VERSION = "derived-features-v5"
DEFAULT_MANIFEST = PROBE_DIR / "official_policy_gpt56_luna.v7.jsonl"

_LEGAL_BASIS_HEAD_LENGTH = 600
# v2: one trigger word (根据/依据/按照) followed by a citation chain of
# 《...》 titles joined by 、/，/和/及/以及.  Only titles directly chained
# to the trigger are captured; a later 《...》 elsewhere in the sentence
# (e.g. 我部制定了《X》) is not a superior-document citation.
_LEGAL_BASIS_TRIGGER_RE = re.compile(r"根据|依据|按照")
_LEGAL_BASIS_JOINER_RE = re.compile(r"(?:以及|和|及|[、，,])\s*")
# v3: a bare generic document noun inside 《》 (《通知》/《导则》/《意见》...) is a
# shorthand reference to a document already named earlier in the body, not a
# superior-document citation; it must not be extracted.
_LEGAL_BASIS_GENERIC_TITLES = frozenset({
    "一览表",
    "任务",
    "公告",
    "公示",
    "决定",
    "准则",
    "函",
    "制度",
    "办法",
    "名单",
    "备案",
    "守则",
    "导则",
    "意见",
    "批复",
    "报告",
    "指南",
    "措施",
    "政策",
    "文件",
    "方案",
    "条例",
    "条款",
    "标准",
    "清单",
    "目录",
    "章程",
    "纪要",
    "细则",
    "要求",
    "要点",
    "规划",
    "规则",
    "规定",
    "规程",
    "规范",
    "计划",
    "通则",
    "通知",
})
_ATTACHMENT_HEADER_RE = re.compile(r"附件\s*[:：]\s*")
_ATTACHMENT_ITEM_RE = re.compile(r"^\s*\d+\s*[.、．]\s*")
# Wrapped attachment-title continuation must stop before a date line, the
# embedded 附件 content header, or an issuer line (农业农村部办公厅 etc).
_ATTACHMENT_CONTINUATION_STOP_RE = re.compile(r"^\d{4}\s*年|^附件")
_ATTACHMENT_ISSUER_SUFFIXES = ("办公厅", "办公室", "部", "厅", "局", "委", "行", "署", "司", "室", "办")
# v4: a whole-line parenthetical suffix continues an *unnumbered* attachment
# title (附件：…实施方案\n（试行）); conservative whitelist so section
# headings like （一） are never stitched.
_ATTACHMENT_PAREN_SUFFIX_RE = re.compile(
    r"^（(?:试行|暂行|征求意见稿|送审稿|草案|\d{4}\s*[—\-~]\s*\d{4}\s*年?)）$"
)
# v6: an *unnumbered* attachment title whose first line ends mid-title (e.g.
# 29d3dece "...实施情\n况汇总表") continues onto the next line only when the
# continuation plausibly completes a document-style title: not a date / 附件
# header / numbered item / issuer line, and it ends with a title-completing
# suffix. The accumulated title must not already look complete (strong
# suffix), so a following 2nd unnumbered attachment or an annotation line is
# never stitched.
_ATTACHMENT_TITLE_STRONG_SUFFIXES = (
    "汇总表", "统计表", "一览表", "申报表", "推荐表", "登记表", "确认表",
    "监测表", "分解表", "计划表", "名单", "目录", "清单", "台账",
    "批准书", "通知书", "意见", "办法", "规定", "规程", "规范", "标准",
    "细则", "条例", "指南", "手册", "方案", "计划", "规划", "预案",
    "摘要", "通知", "公告", "通报", "报告", "批复", "决定", "证书",
    "证明", "案例", "情况", "结果", "信息",
)
_ATTACHMENT_TITLE_FRAGMENT_SUFFIXES = (
    "表", "单", "录", "志", "书", "报", "案", "划", "函", "知", "告",
    "证", "照", "卡", "册", "样", "稿",
)

_NUMBER = r"(\d+(?:\.\d+)?)\s*(万元|亿元|元|个|家|项|户|吨|万吨|公斤|亩|万亩|%|％|倍)?"
_DELTA_CONNECTOR = r"(提高到|提高至|调整为|调整到|下调至|下调到|降低至|降低到|到)"
_NUMERIC_DELTA_RE = re.compile(rf"由\s*{_NUMBER}\s*{_DELTA_CONNECTOR}\s*{_NUMBER}")

# Word rules are intentionally conservative: a bare 提高/降低/增加 is not a
# marginal signal, only the explicit subsidy/standard/scale patterns below.
_DELTA_POSITIVE_WORDS = (
    "提高补贴", "提高标准", "提高范围", "提高额", "提高上限", "提高比例",
    "扩大", "新增", "延长", "上调",
)
_DELTA_NEGATIVE_WORDS = (
    "降低补贴", "降低标准", "降低支持", "取消", "缩减", "收紧", "下调", "压减",
)
# Goal statements (提高质量/效率/能力/水平...) are policy objectives, not
# marginal direction; they map to 0.  The separator class keeps the phrase
# from crossing sentence boundaries (e.g. 提高办案质量).
_DELTA_GOAL_RE = re.compile(r"(?:提高|提升)[^\s，。；：、（）()]{0,8}?(?:质量|效率|能力|水平)")

# 取消/降低标准/提高标准 are only marginal signals when followed by an
# incentive or standard object.  "取消资格" (an enforcement outcome) or
# "提高标准化水平" (a goal) are not policy deltas and must not be reported.
_CANCEL_OBJECT_RE = re.compile(r"取消(?:补贴|补助|奖励|支持|优惠|贴息|资金|项目|政策)")
_STANDARD_WORD_GUARD = re.compile(r"(?:提高|降低)标准(?!化)")
_NEGATION_PREFIXES = ("不得", "不能", "不应", "不再", "尚未", "未", "严禁", "禁止", "停止", "防止", "避免")

_SCOPE_CONDITIONAL_MARKERS = ("符合条件的", "经认定", "通过核验")
_SCOPE_ALL_MARKERS = ("全部", "各地", "全覆盖")
# 所有 must not match inside 所有权/所有人 (ownership), which is not an
# "all subjects" scope marker (e.g. 车辆所有权人).  Trade-off: 所有人员 is
# also skipped (conservative miss over false positive).
_SCOPE_ALL_PATTERN = re.compile(r"所有(?!权|人)")
_SCOPE_PILOT_PATTERNS = (
    re.compile(r"试点"),
    # 示范/先行 alone are too broad (示范带动/示范引领 are not pilot scope),
    # so pilot is only reported with a concrete pilot noun.
    re.compile(r"示范(?:县|区|点|场|基地|社|主体|户|乡|镇|村|园|项目|企业)"),
    re.compile(r"先行(?:先试|区|试点)"),
)
_SCOPE_PRIORITY = {"conditional": 0, "pilot": 1, "all": 2}


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"manifest does not exist: {path}")
    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise ValueError(f"JSONL record at {path}:{line_number} must be an object")
        records.append(value)
    return records


def load_snapshot_index(path: Path) -> dict[str, dict[str, Any]]:
    """Map snapshot_id -> snapshot record, rejecting duplicates."""
    index: dict[str, dict[str, Any]] = {}
    for record in _read_jsonl(path):
        snapshot_id = str(record.get("snapshot_id") or "").strip()
        if not snapshot_id:
            raise ValueError(f"snapshot record without snapshot_id: {record!r}")
        if snapshot_id in index:
            raise ValueError(f"duplicate snapshot_id in {path}: {snapshot_id}")
        index[snapshot_id] = record
    return index


def _evidence_texts(claim: Mapping[str, Any]) -> tuple[list[str], dict[str, Any] | None]:
    texts: list[str] = []
    first_ref: dict[str, Any] | None = None
    for span in claim.get("evidence_spans") or []:
        if not isinstance(span, Mapping):
            continue
        text = span.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        texts.append(text)
        if first_ref is None:
            first_ref = {
                "text": text,
                "start": span.get("start"),
                "end": span.get("end"),
            }
    return texts, first_ref


def _clean_attachment_item(raw: str) -> str:
    cleaned = re.sub(r"\s+", " ", raw).strip()
    return re.sub(r"[。．；;、，,\s]+$", "", cleaned)


def _extract_attachments(body_text: str) -> list[str]:
    """Attachment titles after 附件: markers.

    v2 also stitches wrapped continuation lines of numbered titles (e.g.
    "3. …监督抽查\n　　计划统计表" → one title), stopping before a date
    line, the embedded 附件 content header, or an issuer line.
    """
    items: list[str] = []
    for match in _ATTACHMENT_HEADER_RE.finditer(body_text):
        lines = body_text[match.end():].split("\n")
        first = _clean_attachment_item(lines[0]) if lines else ""
        if first:
            items.append(_ATTACHMENT_ITEM_RE.sub("", first).strip())
        last_was_numbered = bool(lines) and _ATTACHMENT_ITEM_RE.match(lines[0]) is not None
        for line in lines[1:]:
            item_match = _ATTACHMENT_ITEM_RE.match(line)
            if item_match is not None:
                item = _clean_attachment_item(line[item_match.end():])
                if item:
                    items.append(item)
                    last_was_numbered = True
                continue
            stripped = line.strip()
            if (
                not last_was_numbered
                and stripped
                and items
                and (
                    _ATTACHMENT_PAREN_SUFFIX_RE.match(stripped)
                    or (
                        _ATTACHMENT_CONTINUATION_STOP_RE.match(stripped) is None
                        and _ATTACHMENT_ITEM_RE.match(stripped) is None
                        and not stripped.endswith(_ATTACHMENT_ISSUER_SUFFIXES)
                        and not _clean_attachment_item(items[-1]).endswith(
                            _ATTACHMENT_TITLE_STRONG_SUFFIXES
                        )
                        and stripped.endswith(
                            _ATTACHMENT_TITLE_STRONG_SUFFIXES
                            + _ATTACHMENT_TITLE_FRAGMENT_SUFFIXES
                        )
                    )
                )
            ):
                items[-1] = _clean_attachment_item(items[-1] + stripped)
                continue
            if not last_was_numbered or not stripped:
                break
            if _ATTACHMENT_CONTINUATION_STOP_RE.match(stripped) or stripped.endswith(
                _ATTACHMENT_ISSUER_SUFFIXES
            ):
                break
            items[-1] = _clean_attachment_item(items[-1] + stripped)
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _extract_legal_basis(body_text: str) -> list[str]:
    """Superior-document titles in the head, including chained citations."""
    head = body_text[:_LEGAL_BASIS_HEAD_LENGTH]
    titles: list[str] = []
    for trigger in _LEGAL_BASIS_TRIGGER_RE.finditer(head):
        pos = trigger.end()
        # v4: allow whitespace between the trigger word and 《 (e.g.
        # 依据\n\u3000\u3000《中华人民共和国安全生产法》); without this the
        # whole citation chain was silently missed (95048042).
        while pos < len(head) and head[pos].isspace():
            pos += 1
        if pos >= len(head) or head[pos] != "《":
            continue
        while pos < len(head):
            if head[pos] != "《":
                break
            end = head.find("》", pos + 1)
            if end < 0:
                break
            title = head[pos + 1:end].strip()
            if title and title not in _LEGAL_BASIS_GENERIC_TITLES:
                titles.append(title)
            pos = end + 1
            joiner = _LEGAL_BASIS_JOINER_RE.match(head, pos)
            if joiner is None:
                # v4: whitespace-separated citation lists (依据《X》\n　　《Y》).
                # Continue only when the next non-blank char is another 《,
                # so prose between citations still breaks the chain.
                skip = pos
                while skip < len(head) and head[skip].isspace():
                    skip += 1
                if skip >= len(head) or head[skip] != "《":
                    break
                pos = skip
            else:
                pos = joiner.end()
    seen: set[str] = set()
    result: list[str] = []
    for title in titles:
        if title not in seen:
            seen.add(title)
            result.append(title)
    return result


def extract_doc_features(body_text: str) -> dict[str, Any]:
    attachments = _extract_attachments(body_text)
    return {
        "has_attachment": bool(attachments),
        "attachments": attachments,
        "legal_basis": _extract_legal_basis(body_text),
    }


def _doc_features(
    record: Mapping[str, Any],
    snapshot_index: Mapping[str, Mapping[str, Any]],
    raw_root: Path,
    cache: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    snapshot_id = str(record.get("snapshot_id") or record.get("doc_id") or "")
    if snapshot_id in cache:
        return cache[snapshot_id]
    snapshot = snapshot_index.get(snapshot_id)
    if snapshot is None:
        raise ValueError(f"snapshot_id not found in snapshot manifest: {snapshot_id}")
    raw_path = snapshot.get("raw_path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ValueError(f"snapshot {snapshot_id} has no raw_path")
    raw_file = _safe_raw_path(raw_root, raw_path)
    if not raw_file.exists():
        raise FileNotFoundError(f"raw HTML missing for snapshot {snapshot_id}: {raw_file}")
    document = parse_official_policy_html(raw_file.read_text(encoding="utf-8"))
    features = extract_doc_features(document.body_text)
    cache[snapshot_id] = features
    return features


def _near_negation(text: str, start: int) -> bool:
    window = text[max(0, start - 4):start]
    if "未来" in window:
        # 未 inside 未来 is not a negation (未来三年逐步提高补贴标准).
        prefixes = tuple(prefix for prefix in _NEGATION_PREFIXES if prefix != "未")
    else:
        prefixes = _NEGATION_PREFIXES
    return any(prefix in window for prefix in prefixes)


def extract_policy_delta(claim: Mapping[str, Any]) -> dict[str, Any]:
    """Return {"value", "trigger", "review_hints"} for one claim.

    ``value`` is +1 / -1 / 0 / None (null).  Evidence text wins; when no
    non-empty evidence span exists the action field is the fallback source.
    """
    evidence_texts, evidence_ref = _evidence_texts(claim)
    if evidence_texts:
        text = " ".join(evidence_texts)
        source = "evidence"
    else:
        text = str(claim.get("action") or "").strip()
        source = "action"
        evidence_ref = None
    review_hints: list[str] = []

    numeric = _NUMERIC_DELTA_RE.search(text)
    if numeric is not None:
        value_x = float(numeric.group(1))
        value_y = float(numeric.group(4))
        unit_x = numeric.group(2) or ""
        unit_y = numeric.group(5) or ""
        connector = numeric.group(3)
        year_like = (
            1900 <= value_x <= 2100
            and 1900 <= value_y <= 2100
            and not unit_x
            and not unit_y
        )
        if not year_like:
            if value_x < value_y:
                delta_value: int | None = 1
            elif value_x > value_y:
                delta_value = -1
            else:
                delta_value = 0
            if unit_x and unit_y and unit_x != unit_y:
                review_hints.append(f"numeric delta units differ ({unit_x} vs {unit_y}); verify")
            connector_direction = (
                1 if connector.startswith(("提高", "上调")) else
                -1 if connector.startswith(("降低", "下调")) else None
            )
            if connector_direction is not None and connector_direction != delta_value:
                review_hints.append(
                    f"numeric delta {numeric.group(0)!r} conflicts with connector direction; verify"
                )
            return {
                "value": delta_value,
                "trigger": {
                    "source": source,
                    "rule": "numeric",
                    "matched": numeric.group(0),
                    "evidence_ref": evidence_ref,
                },
                "review_hints": review_hints,
            }

    positive, positive_guarded = _first_word_hit(text, _DELTA_POSITIVE_WORDS)
    negative, negative_guarded = _first_word_hit(text, _DELTA_NEGATIVE_WORDS)
    guarded = positive_guarded + negative_guarded
    if positive and negative:
        return {
            "value": None,
            "trigger": {
                "source": source,
                "rule": "conflict",
                "matched": positive["word"],
                "evidence_ref": evidence_ref,
            },
            "review_hints": [
                f"conflicting delta keywords {positive['word']!r} and {negative['word']!r}; verify"
            ],
        }
    if positive is not None:
        if _near_negation(text, positive["start"]):
            return {
                "value": None,
                "trigger": {
                    "source": source,
                    "rule": "positive-word",
                    "matched": positive["word"],
                    "evidence_ref": evidence_ref,
                },
                "review_hints": [f"delta keyword {positive['word']!r} appears negated; verify"],
            }
        return {
            "value": 1,
            "trigger": {
                "source": source,
                "rule": "positive-word",
                "matched": positive["word"],
                "evidence_ref": evidence_ref,
            },
            "review_hints": [],
        }
    if negative is not None:
        if _near_negation(text, negative["start"]):
            return {
                "value": None,
                "trigger": {
                    "source": source,
                    "rule": "negative-word",
                    "matched": negative["word"],
                    "evidence_ref": evidence_ref,
                },
                "review_hints": [f"delta keyword {negative['word']!r} appears negated; verify"],
            }
        return {
            "value": -1,
            "trigger": {
                "source": source,
                "rule": "negative-word",
                "matched": negative["word"],
                "evidence_ref": evidence_ref,
            },
            "review_hints": [],
        }

    goal = _DELTA_GOAL_RE.search(text)
    if goal is not None:
        return {
            "value": 0,
            "trigger": {
                "source": source,
                "rule": "goal",
                "matched": goal.group(0),
                "evidence_ref": evidence_ref,
            },
            "review_hints": [],
        }
    if guarded:
        review_hints.append(
            f"delta keyword {', '.join(guarded)} present without a marginal object; verify"
        )
    return {"value": None, "trigger": None, "review_hints": review_hints}


def _first_word_hit(
    text: str, words: tuple[str, ...]
) -> tuple[dict[str, Any] | None, list[str]]:
    """Return (earliest word hit, guarded words that were skipped)."""
    best: dict[str, Any] | None = None
    guarded: list[str] = []
    for word in words:
        start = text.find(word)
        if start < 0:
            continue
        if word in ("提高标准", "降低标准") and _STANDARD_WORD_GUARD.match(text, start) is None:
            guarded.append(word)
            continue
        if word == "取消" and _CANCEL_OBJECT_RE.match(text, start) is None:
            guarded.append(word)
            continue
        if word == "扩大" and text.startswith("扩大会议", start):
            guarded.append(word)
            continue
        if best is None or start < best["start"]:
            best = {"word": word, "start": start}
    return best, guarded


def extract_applicable_scope(claim: Mapping[str, Any]) -> dict[str, Any]:
    """Return {"value", "triggers", "review_hints"} for one claim."""
    evidence_texts, _ = _evidence_texts(claim)
    fields = (
        ("target_raw", str(claim.get("target_raw") or "")),
        ("scope", str(claim.get("scope") or "")),
        ("evidence", " ".join(evidence_texts)),
    )
    triggers: list[dict[str, str]] = []
    for field, text in fields:
        if not text:
            continue
        for marker in _SCOPE_CONDITIONAL_MARKERS:
            if marker in text:
                triggers.append({"value": "conditional", "marker": marker, "field": field})
        for marker in _SCOPE_ALL_MARKERS:
            if marker in text:
                triggers.append({"value": "all", "marker": marker, "field": field})
        all_match = _SCOPE_ALL_PATTERN.search(text)
        if all_match is not None:
            triggers.append({"value": "all", "marker": all_match.group(0), "field": field})
        for pattern in _SCOPE_PILOT_PATTERNS:
            match = pattern.search(text)
            if match is not None:
                triggers.append({"value": "pilot", "marker": match.group(0), "field": field})

    classes = {trigger["value"] for trigger in triggers}
    review_hints: list[str] = []
    if len(classes) > 1:
        review_hints.append(
            f"multiple applicable_scope classes matched ({', '.join(sorted(classes))}); verify"
        )
    if not classes:
        return {"value": None, "triggers": [], "review_hints": review_hints}
    return {
        "value": min(classes, key=lambda value: _SCOPE_PRIORITY[value]),
        "triggers": triggers,
        "review_hints": review_hints,
    }


def _record_id(
    claim_id: str,
    delta: dict[str, Any],
    scope: dict[str, Any],
    doc_features: dict[str, Any],
) -> str:
    content = {
        "policy_delta": delta["value"],
        "delta_trigger": delta["trigger"],
        "has_attachment": doc_features["has_attachment"],
        "attachments": doc_features["attachments"],
        "legal_basis": doc_features["legal_basis"],
        "applicable_scope": scope["value"],
        "scope_triggers": scope["triggers"],
    }
    identity = f"{DERIVED_VERSION}\x1f{claim_id}\x1f{_canonical_json(content)}"
    return "derived:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()


def build_derived_records(
    records: list[dict[str, Any]],
    snapshot_index: Mapping[str, Mapping[str, Any]],
    raw_root: Path,
) -> tuple[list[dict[str, Any]], int]:
    """Build one derived record per observed claim.

    Returns ``(records, docs_total)`` where ``docs_total`` counts every
    document processed (including documents with no observed claims).
    """
    out: list[dict[str, Any]] = []
    cache: dict[str, dict[str, Any]] = {}
    for record in records:
        doc_features = _doc_features(record, snapshot_index, raw_root, cache)
        for claim in record.get("claims") or []:
            if not isinstance(claim, Mapping) or claim.get("status") != "observed":
                continue
            delta = extract_policy_delta(claim)
            scope = extract_applicable_scope(claim)
            review_hints = delta["review_hints"] + scope["review_hints"]
            derived = {
                "record_id": _record_id(
                    str(claim.get("claim_id") or ""), delta, scope, doc_features
                ),
                "schema_version": 1,
                "derived_version": DERIVED_VERSION,
                "source_manifest": record.get("record_id"),
                "claim_id": claim.get("claim_id"),
                "doc_id": claim.get("doc_id"),
                "policy_delta": delta["value"],
                "delta_trigger": delta["trigger"],
                "has_attachment": doc_features["has_attachment"],
                "attachments": list(doc_features["attachments"]),
                "legal_basis": list(doc_features["legal_basis"]),
                "applicable_scope": scope["value"],
                "scope_triggers": list(scope["triggers"]),
            }
            if review_hints:
                derived["attributes"] = {"review_hints": review_hints}
            out.append(derived)
    return out, len(cache)


def compute_stats(
    records: list[dict[str, Any]],
    *,
    source_manifest: str | None = None,
    docs_total: int | None = None,
) -> dict[str, Any]:
    """Aggregate delta / attachment / legal-basis / scope / hint stats."""
    docs = {record["doc_id"] for record in records}
    if docs_total is None:
        docs_total = len(docs)
    docs_with_attachment = {
        record["doc_id"] for record in records if record["has_attachment"]
    }
    docs_with_legal_basis = {
        record["doc_id"] for record in records if record["legal_basis"]
    }
    delta_counter = Counter(
        "+1" if record["policy_delta"] == 1
        else "-1" if record["policy_delta"] == -1
        else "0" if record["policy_delta"] == 0
        else "null"
        for record in records
    )
    delta_source_counter = Counter(
        record["delta_trigger"]["source"]
        for record in records
        if record["delta_trigger"] is not None
    )
    scope_counter = Counter(
        record["applicable_scope"] if record["applicable_scope"] is not None else "null"
        for record in records
    )
    legal_counter: Counter[str] = Counter()
    for record in records:
        for basis in record["legal_basis"]:
            legal_counter[basis] += 1
    hint_counter: Counter[str] = Counter()
    for record in records:
        for hint in record.get("attributes", {}).get("review_hints") or []:
            hint_counter[hint] += 1
    return {
        "derived_version": DERIVED_VERSION,
        "source_manifest": source_manifest,
        "claim_records": len(records),
        "docs_total": docs_total,
        "policy_delta": {
            "total": len(records),
            "+1": delta_counter.get("+1", 0),
            "-1": delta_counter.get("-1", 0),
            "0": delta_counter.get("0", 0),
            "null": delta_counter.get("null", 0),
            "source": dict(sorted(delta_source_counter.items())),
        },
        "attachments": {
            "docs_with_attachment": len(docs_with_attachment),
            "docs_without_attachment": docs_total - len(docs_with_attachment),
        },
        "legal_basis": {
            "docs_with_legal_basis": len(docs_with_legal_basis),
            "docs_without_legal_basis": docs_total - len(docs_with_legal_basis),
            "refs": dict(sorted(legal_counter.items())),
        },
        "applicable_scope": {
            "total": len(records),
            "all": scope_counter.get("all", 0),
            "conditional": scope_counter.get("conditional", 0),
            "pilot": scope_counter.get("pilot", 0),
            "null": scope_counter.get("null", 0),
        },
        "review_hints": {
            "total": sum(hint_counter.values()),
            "by_hint": dict(sorted(hint_counter.items())),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--snapshot-manifest", type=Path, default=OFFICIAL_POLICY_SNAPSHOT_MANIFEST)
    parser.add_argument("--raw-root", type=Path, default=OFFICIAL_POLICY_RAW_DIR)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)

    snapshot_index = load_snapshot_index(args.snapshot_manifest)
    records = _read_jsonl(args.manifest)
    derived, docs_total = build_derived_records(records, snapshot_index, args.raw_root)
    stats = compute_stats(
        derived, source_manifest=args.manifest.name, docs_total=docs_total
    )

    version_suffix = DERIVED_VERSION.rsplit("-", 1)[-1]
    output = args.output or args.manifest.with_name(
        f"{args.manifest.stem}.derived_features.{version_suffix}.jsonl"
    )
    jsonl_path = Path(output)
    stats_path = Path(f"{jsonl_path}.stats.json")
    with jsonl_path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in derived:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    with stats_path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(stats, ensure_ascii=False, indent=2) + "\n")

    delta = stats["policy_delta"]
    print(
        f"claims: total={delta['total']} +1={delta['+1']} -1={delta['-1']} "
        f"0={delta['0']} null={delta['null']}"
    )
    print(
        f"docs: total={stats['docs_total']} with_attachment="
        f"{stats['attachments']['docs_with_attachment']} with_legal_basis="
        f"{stats['legal_basis']['docs_with_legal_basis']}"
    )
    scope = stats["applicable_scope"]
    print(
        f"scope: all={scope['all']} conditional={scope['conditional']} "
        f"pilot={scope['pilot']} null={scope['null']}"
    )
    print(f"review_hints: {stats['review_hints']['total']}")
    print(f"wrote {len(derived)} records -> {jsonl_path}")
    print(f"wrote stats -> {stats_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
