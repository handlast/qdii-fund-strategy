"""Download one bounded snapshot from an allow-listed official policy source."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.official_policy_sources import (
    OFFICIAL_POLICY_RAW_DIR,
    OfficialSourceError,
    download_official_snapshot,
    get_official_source,
    list_official_sources,
    validate_official_url,
)


def main() -> None:
    sources = list_official_sources()
    parser = argparse.ArgumentParser(
        description="Download one public policy page or attachment from an approved official source"
    )
    parser.add_argument("--source-id", choices=[source.source_id for source in sources], required=True)
    parser.add_argument("--url", default=None, help="approved HTTPS URL; defaults to the source landing page")
    parser.add_argument("--output-dir", type=Path, default=OFFICIAL_POLICY_RAW_DIR)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--max-bytes", type=int, default=25 * 1024 * 1024)
    parser.add_argument("--dry-run", action="store_true", help="validate the URL without making a request")
    args = parser.parse_args()

    source = get_official_source(args.source_id)
    url = args.url or source.landing_url
    validate_official_url(url, source_id=args.source_id)
    if args.dry_run:
        print(json.dumps({"source_id": args.source_id, "url": url, "dry_run": True}, ensure_ascii=False))
        return
    result = download_official_snapshot(
        url,
        source_id=args.source_id,
        output_dir=args.output_dir,
        manifest_path=args.manifest,
        timeout=args.timeout,
        retries=args.retries,
        max_bytes=args.max_bytes,
    )
    print(json.dumps(result.snapshot.to_dict() | {"created": result.created, "idempotent": result.idempotent}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except OfficialSourceError as exc:
        raise SystemExit(str(exc)) from exc

