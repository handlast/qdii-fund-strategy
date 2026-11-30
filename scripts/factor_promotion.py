"""Review and explicitly register GP factor candidates.

Examples::

    python scripts/factor_promotion.py audit \
        --input data/factor/ic/gp_evolve_2026-08-21.json \
        --output data/research/gp_review.json

    # Edit the review JSON, set decision=approved and fill the approval
    # fields, then run this explicit second step:
    python scripts/factor_promotion.py register \
        --review data/research/gp_review.json \
        --output data/factor/gp/gp_factors.json

The second command writes a research registry only.  It does not unlock a
Gate or enable production execution.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.factor_promotion import (  # noqa: E402
    build_research_registry,
    build_review_manifest,
    validate_review_manifest,
)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"无法读取 JSON: {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise SystemExit(f"JSON 根节点必须是对象: {path}")
    return value


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="GP 因子候选审计与研究注册")
    subparsers = parser.add_subparsers(dest="command", required=True)

    audit = subparsers.add_parser("audit", help="从 GP 结果生成待审核清单")
    audit.add_argument("--input", type=Path, required=True)
    audit.add_argument("--output", type=Path, required=True)
    audit.add_argument("--min-oos-windows", type=int, default=3)
    audit.add_argument("--min-abs-oos-ic", type=float, default=0.01)
    audit.add_argument("--min-positive-pct", type=float, default=0.5)
    audit.add_argument("--max-complexity", type=int, default=12)

    register = subparsers.add_parser("register", help="仅注册已明确批准的研究候选")
    register.add_argument("--review", type=Path, required=True)
    register.add_argument("--output", type=Path, required=True)
    register.add_argument(
        "--source",
        type=Path,
        default=None,
        help="可选：重新校验 GP 源文件 SHA256，防止审核清单与源结果错配",
    )

    args = parser.parse_args()
    if args.command == "audit":
        payload = _read_json(args.input)
        manifest = build_review_manifest(
            payload,
            source_path=args.input,
            min_oos_windows=args.min_oos_windows,
            min_abs_oos_ic=args.min_abs_oos_ic,
            min_positive_pct=args.min_positive_pct,
            max_complexity=args.max_complexity,
        )
        _write_json(args.output, manifest)
        print(f"待审核清单: {args.output} ({manifest['candidate_count']} 个候选)")
        return 0

    manifest = _read_json(args.review)
    errors = validate_review_manifest(manifest, source_path=args.source)
    if errors:
        print("审核清单未通过契约校验: " + ", ".join(errors), file=sys.stderr)
        return 2
    registry = build_research_registry(manifest)
    if not registry["factors"]:
        print("没有 approved 候选；不会写入研究注册表。", file=sys.stderr)
        return 3
    _write_json(args.output, registry)
    print(f"研究注册表: {args.output} ({registry['count']} 个候选，Gate 保持锁定)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

