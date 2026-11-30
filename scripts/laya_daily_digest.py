"""Render a human-only daily digest from Laya V2 prediction JSONL."""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = (
    ROOT
    / "reports/laya_finetune/full3000-unfreeze-v2"
    / "historical_market/v2_all3000_predictions.jsonl"
)
DEFAULT_OUTPUT = ROOT / "reports/laya_digest/digest_latest.md"
EVIDENCE_THRESHOLD = Decimal("3.5")
RISK_THRESHOLD = Decimal("0.05")
DIRECTION_ORDER = ("改善", "恶化", "中性", "持平")


def _as_decimal(value: Any, field: str, report_id: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{report_id}: invalid {field}: {value!r}") from None
    if not result.is_finite():
        raise ValueError(f"{report_id}: invalid {field}: {value!r}")
    return result


def _report_date(value: Any, line_number: int) -> date:
    text = str(value or "")[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(
            f"input line {line_number} has an invalid report date: {value!r}"
        ) from None


def _flatten(row: dict[str, Any]) -> dict[str, Any]:
    """Support current nested predictions and already-flat future records."""
    result = dict(row)
    predicted = row.get("predicted")
    if isinstance(predicted, dict):
        result.update(predicted)
    return result


def load_reports(path: Path) -> list[dict[str, Any]]:
    reports: list[dict[str, Any]] = []
    with path.open(encoding="utf-8-sig") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"input line {line_number} is invalid JSON: {exc.msg}"
                ) from exc
            if not isinstance(raw, dict):
                raise ValueError(f"input line {line_number} is not a JSON object")

            row = _flatten(raw)
            report_id = str(row.get("report_id", "")).strip()
            if not report_id:
                raise ValueError(f"input line {line_number} has no report_id")
            published = _report_date(row.get("published_at"), line_number)
            score = _as_decimal(
                row.get("evidence_raw_score"),
                "evidence_raw_score",
                report_id,
            )
            risk = _as_decimal(
                row.get("risk_true_probability"),
                "risk_true_probability",
                report_id,
            )
            direction = str(row.get("trend_direction", "")).strip() or "未分类"
            reports.append(
                {
                    **row,
                    "report_id": report_id,
                    "_published_date": published,
                    "_evidence_score": score,
                    "_risk_probability": risk,
                    "_trend_direction": direction,
                }
            )
    if not reports:
        raise ValueError(f"no dated reports in {path}")
    return reports


def select_date(
    reports: Sequence[dict[str, Any]], requested: str | None = None
) -> tuple[str, list[dict[str, Any]]]:
    if requested is None:
        selected_date = max(report["_published_date"] for report in reports)
    else:
        try:
            selected_date = date.fromisoformat(requested)
        except ValueError:
            raise ValueError("--date must use YYYY-MM-DD") from None

    selected = [
        report for report in reports if report["_published_date"] == selected_date
    ]
    if not selected:
        raise ValueError(f"no reports found for {selected_date.isoformat()}")
    return selected_date.isoformat(), selected


def select_high_evidence(
    reports: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    selected = [
        report for report in reports if report["_evidence_score"] >= EVIDENCE_THRESHOLD
    ]
    return sorted(
        selected,
        key=lambda report: (
            -report["_evidence_score"],
            str(report.get("title", report["report_id"])),
        ),
    )


def _grouped(
    reports: Sequence[dict[str, Any]],
) -> list[tuple[str, list[dict[str, Any]]]]:
    groups = {direction: [] for direction in DIRECTION_ORDER}
    for report in reports:
        groups.setdefault(report["_trend_direction"], []).append(report)
    for rows in groups.values():
        rows.sort(key=lambda report: -report["_evidence_score"])
    return [(direction, groups[direction]) for direction in groups]


def render_digest(
    reports: Sequence[dict[str, Any]],
    selected_date: str,
    input_path: Path,
) -> str:
    selected = select_high_evidence(reports)
    lines = [
        "# Laya V2 人工研报精选日报",
        "",
        "仅供人工阅读，不生成交易开关，不连接策略或券商。",
        "",
        f"- 日期：{selected_date}",
        f"- 总研报数：{len(reports)}",
        f"- 过滤后精选数：{len(selected)}",
        "- 筛选规则：证据分 ≥ 3.5；风险概率 ≥ 0.05 标记 `[风险预警]`。",
        f"- 输入：`{input_path}`",
    ]
    if not selected:
        lines.extend(["", "本日无达到证据阈值的研报。"])
        return "\n".join(lines) + "\n"

    for direction, rows in _grouped(selected):
        if not rows:
            continue
        lines.extend(["", f"## {direction}", ""])
        for report in rows:
            risk_tag = (
                "[风险预警] " if report["_risk_probability"] >= RISK_THRESHOLD else ""
            )
            title = str(report.get("title", report["report_id"]))
            industry = str(report.get("sw_name", "")).strip()
            details = [
                f"证据 {report['_evidence_score']:.3f}",
                f"风险概率 {report['_risk_probability']:.3f}",
            ]
            if industry:
                details.insert(0, industry)
            details.append(f"研报 ID {report['report_id']}")
            lines.append(f"- {risk_tag}**{title}**（{'；'.join(details)}）")
    return "\n".join(lines) + "\n"


def generate_digest(
    input_path: Path,
    output_path: Path,
    requested_date: str | None = None,
) -> tuple[Path, str, int, int]:
    reports = load_reports(input_path)
    selected_date, daily = select_date(reports, requested_date)
    selected_count = len(select_high_evidence(daily))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        render_digest(daily, selected_date, input_path),
        encoding="utf-8",
    )
    return output_path, selected_date, len(daily), selected_count


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--date", help="Report date in YYYY-MM-DD form")
    args = parser.parse_args(argv)

    output, selected_date, total, selected = generate_digest(
        args.input,
        args.output,
        args.date,
    )
    print(
        f"{output}: date={selected_date}, total={total}, selected={selected}, "
        "mode=human_only"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
