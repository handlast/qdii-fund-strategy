"""Deterministic generalization verification for derived-features v2.

Reads the candidate + snapshot manifests and the raw MOA HTML bodies, then:

1. Asserts the fixed 12-doc sampled expectations (attachments + legal_basis)
   against ``extract_doc_features`` output -- all 12 must pass.
2. Runs ``extract_doc_features`` over *every* local snapshot and reports
   coverage stats (attachment / legal-basis hit rates) plus any doc-level
   parse or extraction failures.

Pure local read-only lane: no API calls, no model rerun, nothing written to
``policy_store``, no factor registration.  Optional ``--report`` writes a
human-readable report under the research_probe lane.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.official_policy_probe import _safe_raw_path, parse_official_policy_html
from core.official_policy_sources import (
    OFFICIAL_POLICY_CANDIDATE_MANIFEST,
    OFFICIAL_POLICY_RAW_DIR,
    OFFICIAL_POLICY_SNAPSHOT_MANIFEST,
)
from scripts.extract_policy_derived_features import extract_doc_features

# Fixed 12-doc sample (2024-01-08 .. 2025-07-30, uniformly spread over the
# non-v7 candidate pool).  Expectations were verified against the original
# body text on 2026-08-09.
SAMPLE_EXPECTATIONS: dict[str, dict[str, list[str]]] = {
    "428823e1": {
        "attachments": ["第五批全国农村公共服务典型案例名单"],
        "legal_basis": [],
    },
    "4e733ab9": {
        "attachments": ["2024年病虫害统防统治计划分解表"],
        "legal_basis": [],
    },
    "5e83aa0d": {
        "attachments": [
            "农业品牌精品培育计划区域公用品牌申报书",
            "农业品牌精品培育计划区域公用品牌核心授权使用主体和产品推荐表",
        ],
        "legal_basis": ["农业农村部办公厅关于印发〈农业品牌精品培育计划(2022—2025年)〉的通知"],
    },
    "2ab55ac8": {"attachments": [], "legal_basis": []},
    "7779a0e3": {"attachments": [], "legal_basis": []},
    "eff8749b": {
        "attachments": ["2024年农业品牌精品培育名单"],
        "legal_basis": ["农业品牌精品培育计划(2022—2025年)"],
    },
    "f87da0c8": {
        "attachments": ["第六批全国新型农业经营主体典型案例名单"],
        "legal_basis": [],
    },
    "927bfd5d": {"attachments": [], "legal_basis": []},
    "074c5f72": {
        "attachments": [
            "“中国渔政亮剑2025”指挥部副指挥长、成员及联络员名单",
            "“中国渔政亮剑2025”力量投入调度汇总表",
            "“中国渔政亮剑2025”检查事项调度汇总表",
            "“中国渔政亮剑2025”查办案件调度汇总表",
        ],
        "legal_basis": [
            "中华人民共和国渔业法",
            "中华人民共和国长江保护法",
            "中华人民共和国黄河保护法",
            "中华人民共和国野生动物保护法",
            "中华人民共和国海上交通安全法",
        ],
    },
    "d618db71": {"attachments": [], "legal_basis": []},
    "8b2b9504": {"attachments": [], "legal_basis": []},
    "dfe69c0e": {"attachments": [], "legal_basis": []},
    # Round 3 (seed 20260811, 25-doc sample, manually verified 2026-08-09):
    # four new doc shapes - 兽药抽检通报 (space-formatted + wrapped numbered
    # titles), 案例通报, 名单通知, 一览表印发通知.
    "4f08ec7f": {
        "attachments": [
            "2025年第二季度部级监督抽检不合格兽用生物制品汇总表",
            "2025年第二季度省级监督抽检不合格非生物制品类兽药产品汇总表",
            "2025年第二季度部级跟踪检验不合格非生物制品类兽药产品汇总表",
            "不符合兽药追溯二维码监管要求情况汇总表",
        ],
        "legal_basis": ["2025年兽药质量监督抽检和风险监测计划"],
    },
    "56267df1": {
        "attachments": ["2023年农产品质量安全监管执法典型案例"],
        "legal_basis": [],
    },
    "b15f6a63": {
        "attachments": ["2024年国家畜禽核心育种场增补名单等信息"],
        "legal_basis": [],
    },
    "bf3ce937": {
        "attachments": ["提高标准后的中央资金最高报废补贴额一览表"],
        "legal_basis": [],
    },
    # Round 4 (gov.cn 国务院政策源, 24-doc sample, manually verified 2026-08-09):
    # cross-source shapes - 立法计划附件, 行动计划依据, 表彰名单, 修改废止决定,
    # 批复附件+依据, 条例/办法依据. Requires the parser's mid-body </html>
    # tolerance (gov.cn templates embed </html> before the document body).
    "cc9eede2": {
        "attachments": ["《国务院2024年度立法工作计划》明确的立法项目及负责起草的单位"],
        "legal_basis": [],
    },
    "38cf0c98": {
        "attachments": [],
        "legal_basis": ["国家新型城镇化规划（2021—2035年）"],
    },
    "7089b962": {
        "attachments": ["“全国民族团结进步模范集体”名单", "“全国民族团结进步模范个人”名单"],
        "legal_basis": [],
    },
    "8c36dae2": {
        "attachments": ["国务院决定修改的行政法规", "国务院决定废止的行政法规"],
        "legal_basis": [],
    },
    "f617cc6c": {
        "attachments": ["国务院决定在中国（上海）自由贸易试验区临港新片区暂时调整适用的有关行政法规规定目录"],
        "legal_basis": ["国务院关于印发中国（上海）自由贸易试验区临港新片区总体方案的通知"],
    },
    "da5c38e8": {
        "attachments": [],
        "legal_basis": ["中华人民共和国民法典"],
    },
    "a5c85874": {
        "attachments": [],
        "legal_basis": ["中国共产党章程"],
    },
    "b7772849": {
        "attachments": [],
        "legal_basis": ["国家突发事件总体应急预案", "中华人民共和国突发事件应对法"],
    },
}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSONL at {path}:{line_number}") from exc
        records.append(value)
    return records


def _run_sample_assertions(
    candidates: dict[str, dict[str, Any]],
    snapshots: dict[str, dict[str, Any]],
    raw_root: Path,
) -> tuple[list[str], list[str]]:
    """Return (pass_lines, failure_lines) for the fixed 12-doc sample."""
    passed: list[str] = []
    failed: list[str] = []
    for prefix, expected in SAMPLE_EXPECTATIONS.items():
        candidate = candidates[prefix]
        snapshot = snapshots[candidate["document_snapshot_id"]]
        raw = _safe_raw_path(raw_root, snapshot["raw_path"])
        body = parse_official_policy_html(raw.read_text(encoding="utf-8")).body_text
        got = extract_doc_features(body)
        ok = got["attachments"] == expected["attachments"] and got["legal_basis"] == expected["legal_basis"]
        line = f"[{'PASS' if ok else 'FAIL'}] {prefix} {candidate['title'][:36]}"
        if ok:
            passed.append(line)
        else:
            failed.append(line)
            failed.append(f"    attachments got={got['attachments']!r} exp={expected['attachments']!r}")
            failed.append(f"    legal_basis got={got['legal_basis']!r} exp={expected['legal_basis']!r}")
    return passed, failed


def _run_full_coverage(
    candidates: dict[str, dict[str, Any]],
    snapshots: dict[str, dict[str, Any]],
    raw_root: Path,
) -> tuple[Counter[str, int], list[str], list[str]]:
    """Run extraction over every local snapshot.

    Returns (stats, failure_lines, sample_lines_for_report).
    """
    stats: Counter[str, int] = Counter()
    failures: list[str] = []
    by_source: Counter[str, int] = Counter()
    for candidate in candidates.values():
        source = str(candidate.get("source_id") or "unknown")
        by_source[source] += 1
        stats["docs"] += 1
        snapshot = snapshots.get(candidate.get("document_snapshot_id") or "")
        if snapshot is None:
            stats["docs_missing_snapshot"] += 1
            failures.append(f"candidate {candidate['candidate_id'][:8]} has no snapshot record")
            continue
        try:
            raw = _safe_raw_path(raw_root, snapshot["raw_path"])
            body = parse_official_policy_html(raw.read_text(encoding="utf-8")).body_text
            features = extract_doc_features(body)
        except Exception as exc:  # noqa: BLE001 - report per-doc extraction failure
            stats["docs_extract_error"] += 1
            failures.append(f"candidate {candidate['candidate_id'][:8]} extraction failed: {exc!r}")
            continue
        if features["has_attachment"]:
            stats["docs_with_attachment"] += 1
            stats["attachment_items"] += len(features["attachments"])
        if features["legal_basis"]:
            stats["docs_with_legal_basis"] += 1
            stats["legal_basis_items"] += len(features["legal_basis"])
    stats["sources"] = len(by_source)
    return stats, failures, [f"  {source}: {count} docs" for source, count in sorted(by_source.items())]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidates", type=Path, default=OFFICIAL_POLICY_CANDIDATE_MANIFEST)
    parser.add_argument("--snapshots", type=Path, default=OFFICIAL_POLICY_SNAPSHOT_MANIFEST)
    parser.add_argument("--raw-root", type=Path, default=OFFICIAL_POLICY_RAW_DIR)
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args(argv)

    candidates = {str(rec["candidate_id"])[:8]: rec for rec in _read_jsonl(args.candidates)}
    snapshots = {str(rec["snapshot_id"]): rec for rec in _read_jsonl(args.snapshots)}

    passed, sample_failed = _run_sample_assertions(candidates, snapshots, args.raw_root)
    stats, coverage_failures, source_lines = _run_full_coverage(candidates, snapshots, args.raw_root)

    lines: list[str] = []
    lines.append("=" * 72)
    lines.append("派生特征 v2 泛化验证（12 篇抽样断言 + 全量覆盖统计）")
    lines.append("=" * 72)
    lines.append("")
    lines.append("## 1. 12 篇抽样断言（固定样本，期望逐条对照原文确认）")
    lines.extend(passed)
    if sample_failed:
        lines.extend(sample_failed)
    lines.append("")
    ok = not sample_failed and not coverage_failures
    total = len(SAMPLE_EXPECTATIONS)
    lines.append(f"{total}-doc assertion: {len(passed)}/{total} passed" + (" (OK)" if ok else " (FAILED)"))
    lines.append("")
    lines.append("## 2. 全量覆盖统计（本地快照逐篇提取）")
    lines.append(f"docs: {stats['docs']}")
    lines.extend(source_lines)
    lines.append(f"with_attachment: {stats['docs_with_attachment']} ({stats['docs_with_attachment'] * 100.0 / stats['docs']:.1f}%)")
    lines.append(f"attachment_items: {stats['attachment_items']}")
    lines.append(f"with_legal_basis: {stats['docs_with_legal_basis']} ({stats['docs_with_legal_basis'] * 100.0 / stats['docs']:.1f}%)")
    lines.append(f"legal_basis_items: {stats['legal_basis_items']}")
    lines.append(f"missing_snapshot: {stats['docs_missing_snapshot']}")
    lines.append(f"extract_errors: {stats['docs_extract_error']}")
    if coverage_failures:
        lines.append("")
        lines.append("## 3. 失败明细")
        lines.extend(coverage_failures)

    text = "\n".join(lines) + "\n"
    sys.stdout.write(text)
    if args.report is not None:
        report = Path(args.report)
        report.write_text(text, encoding="utf-8")
        print(f"wrote report -> {report}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
