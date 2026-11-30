"""Run the bounded research-only GLM policy-claim pilot."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.official_policy_probe import (  # noqa: E402
    DEFAULT_END,
    DEFAULT_START,
    DEFAULT_SAMPLE_SIZE,
    OFFICIAL_POLICY_CANDIDATE_MANIFEST,
    OFFICIAL_POLICY_SNAPSHOT_MANIFEST,
    PROBE_MANIFEST,
    run_official_policy_probe,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the fixed SiliconFlow GLM policy extraction probe")
    parser.add_argument("--candidate-manifest", type=Path, default=OFFICIAL_POLICY_CANDIDATE_MANIFEST)
    parser.add_argument("--snapshot-manifest", type=Path, default=OFFICIAL_POLICY_SNAPSHOT_MANIFEST)
    parser.add_argument("--output", type=Path, default=PROBE_MANIFEST)
    parser.add_argument("--start", type=date.fromisoformat, default=DEFAULT_START)
    parser.add_argument("--end", type=date.fromisoformat, default=DEFAULT_END)
    parser.add_argument("--sample-size", type=int, default=DEFAULT_SAMPLE_SIZE)
    args = parser.parse_args()
    summary = run_official_policy_probe(
        candidate_manifest=args.candidate_manifest,
        snapshot_manifest=args.snapshot_manifest,
        output_path=args.output,
        start=args.start,
        end=args.end,
        sample_size=args.sample_size,
    )
    print(json.dumps(summary.to_dict(), ensure_ascii=False, indent=2))
    return 0 if summary.gate_status == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())

