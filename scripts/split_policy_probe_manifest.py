"""Split a frozen policy-probe manifest into disjoint immutable parts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def _read(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number} must contain an object")
        rows.append(value)
    return rows


def split_manifest(source: Path, outputs: list[Path]) -> list[int]:
    rows = _read(source)
    ids = [str(row.get("candidate_id") or "") for row in rows]
    if any(not candidate_id for candidate_id in ids):
        raise ValueError("source manifest contains a missing candidate_id")
    if len(ids) != len(set(ids)):
        raise ValueError("source manifest contains duplicate candidate_id values")
    if len(rows) % len(outputs) != 0 and len(rows) < len(outputs):
        raise ValueError("source manifest is smaller than the requested part count")
    parts = [[] for _ in outputs]
    for index, row in enumerate(rows):
        parts[index % len(outputs)].append(row)
    counts: list[int] = []
    for path, part in zip(outputs, parts):
        content = b"".join(
            (json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
            for row in part
        )
        if path.exists():
            if path.read_bytes() != content:
                raise ValueError(f"refusing to overwrite a different artifact: {path}")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        counts.append(len(part))
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, action="append", required=True)
    args = parser.parse_args()
    counts = split_manifest(args.source, args.output)
    print(json.dumps({"source": str(args.source), "outputs": [str(p) for p in args.output], "counts": counts}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
