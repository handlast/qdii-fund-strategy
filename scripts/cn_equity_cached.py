"""Fast stdlib-only result reader for the A-share research cache."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys


CACHE_VERSION = 1
ROOT = Path(__file__).resolve().parent.parent
RESEARCH_SCRIPT = Path(__file__).with_name("cn_equity_research.py")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def file_identity(path: Path) -> dict[str, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def result_key(panel_hash: str, minimum: int, cutoffs: int) -> str:
    material = json.dumps(
        {
            "name": "result",
            "cache_version": CACHE_VERSION,
            "code_sha256": sha256_file(RESEARCH_SCRIPT),
            "panel_manifest_sha256": panel_hash,
            "minimum_cross_section": minimum,
            "lookahead_count": cutoffs,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(material.encode()).hexdigest()


def cache_hit(
    root: Path,
    destination: Path,
    manifest: dict,
    panel_hash: str,
    key: str,
) -> dict | None:
    meta_path = destination / "cache" / "result.meta.json"
    if not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if meta.get("key") != key or meta.get("panel_manifest_sha256") != panel_hash:
        return None
    tracked = {
        "manifest_panel.json": root / "manifest_panel.json",
        **{
            relative: root / relative for relative in sorted(manifest.get("shards", {}))
        },
        "result.json": destination / "result.json",
        "metrics.json": destination / "metrics.json",
        "period_ic.csv": destination / "period_ic.csv",
        "lookahead.json": destination / "lookahead.json",
        "summary.md": destination / "summary.md",
    }
    expected = meta.get("files", {})
    if any(
        expected.get(relative) != file_identity(path)
        for relative, path in tracked.items()
    ):
        return None
    result = json.loads((destination / "result.json").read_text(encoding="utf-8"))
    result["cache"] = {
        "enabled": True,
        "result": "fast_hit",
        "research_frame": "hit",
        "metrics": "hit",
        "lookahead": "hit",
    }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path("data/cn_equity_panel"),
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--min-cross-section", type=int, default=30)
    parser.add_argument("--lookahead-cutoffs", type=int, default=7)
    args = parser.parse_args()
    root = args.root
    destination = args.output or (root / "exploratory_results")
    manifest_path = root / "manifest_panel.json"
    if not manifest_path.is_file():
        raise SystemExit(f"missing panel manifest: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    panel_hash = sha256_file(manifest_path)
    key = result_key(
        panel_hash,
        args.min_cross_section,
        args.lookahead_cutoffs,
    )
    result = cache_hit(root, destination, manifest, panel_hash, key)
    if result is not None:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    command = [
        sys.executable,
        str(RESEARCH_SCRIPT),
        "--root",
        str(root),
        "--min-cross-section",
        str(args.min_cross_section),
        "--lookahead-cutoffs",
        str(args.lookahead_cutoffs),
    ]
    if args.output is not None:
        command.extend(["--output", str(args.output)])
    raise SystemExit(subprocess.run(command, cwd=ROOT, check=False).returncode)


if __name__ == "__main__":
    main()
