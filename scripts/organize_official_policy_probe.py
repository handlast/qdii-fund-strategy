"""Build the research-only review queue for an official-policy probe."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.official_policy_probe import PROBE_MANIFEST  # noqa: E402
from core.official_policy_probe_triage import (  # noqa: E402
    TRIAGE_MANIFEST,
    write_triage_manifest,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Organize official-policy probe records for research review")
    parser.add_argument("--input", type=Path, default=PROBE_MANIFEST)
    parser.add_argument("--output", type=Path, default=TRIAGE_MANIFEST)
    args = parser.parse_args()
    summary, created = write_triage_manifest(args.input, args.output)
    print(json.dumps({**summary, "output_path": str(args.output), "created": created}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

