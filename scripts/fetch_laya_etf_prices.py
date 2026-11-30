"""Fetch a frozen research-only ETF market-price snapshot for Laya validation."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time

import akshare as ak
import pandas as pd


ROOT = Path(__file__).resolve().parent.parent
MAP_PATH = ROOT / "data" / "research" / "industry_etf_map.json"
NAV_DIR = ROOT / "data" / "historical" / "nav"
OUTPUT_DIR = (
    ROOT
    / "reports"
    / "laya_finetune"
    / "full3000-unfreeze-v2"
    / "historical_market"
    / "etf_market_sina"
)
SOURCE_ID = "akshare_fund_etf_hist_sina"
SOURCE_INTERFACE = "fund_etf_hist_sina"
REQUEST_DELAY_SECONDS = 0.3


def sha256_bytes(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def sina_symbol(code: str) -> str:
    return ("sh" if code.startswith(("5", "6")) else "sz") + code


def source_url(code: str) -> str:
    symbol = sina_symbol(code)
    return (
        f"https://finance.sina.com.cn/realstock/company/{symbol}/hisdata_klc2/klc_kl.js"
    )


def select_targets() -> list[dict[str, object]]:
    mapping = json.loads(MAP_PATH.read_text(encoding="utf-8"))
    grouped: dict[str, dict[str, object]] = {}
    for ths_code, value in sorted(mapping.items()):
        if not value.get("nav_ok"):
            continue
        code = str(value["code"]).zfill(6)
        path = NAV_DIR / f"{code}.csv"
        if not path.is_file():
            continue
        first_line = path.read_text(encoding="utf-8").splitlines()[1]
        if first_line.split(",", 1)[0] > "2022-12-31":
            continue
        target = grouped.setdefault(
            code,
            {
                "target_id": code,
                "etf_code": code,
                "etf_name": str(value["name"]),
                "sina_symbol": sina_symbol(code),
                "ths_codes": [],
                "url": source_url(code),
                "allowed_hosts": ["finance.sina.com.cn"],
                "source_kind": "public_market_history",
                "source_id": SOURCE_ID,
            },
        )
        target["ths_codes"].append(ths_code)
    return [grouped[code] for code in sorted(grouped)]


def normalize_frame(raw: pd.DataFrame, target: dict[str, object]) -> pd.DataFrame:
    required = {"date", "open", "high", "low", "close", "volume", "amount"}
    if not required.issubset(raw.columns):
        raise ValueError(
            f"Sina response lacks columns: {sorted(required - set(raw.columns))}"
        )
    frame = raw[list(required)].copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="raise")
    for column in ("open", "high", "low", "close", "volume", "amount"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["date", "open", "high", "low", "close"])
    frame = frame.sort_values("date").drop_duplicates("date", keep="last")
    frame = frame[
        (frame["date"] >= pd.Timestamp("2023-01-01"))
        & (frame["date"] <= pd.Timestamp("2026-12-31"))
    ].copy()
    if frame.empty:
        raise ValueError("Sina response has no rows in 2023-2026")
    if (frame[["open", "high", "low", "close"]] <= 0).any().any():
        raise ValueError("Sina response has non-positive prices")
    if frame["date"].min() > pd.Timestamp("2023-01-10"):
        raise ValueError("Sina response does not cover the start of 2023")
    frame["etf_code"] = str(target["etf_code"])
    frame["etf_name"] = str(target["etf_name"])
    frame["pct_change_pct"] = frame["close"].pct_change().mul(100.0)
    return frame.reset_index(drop=True)


def fetch_target(target: dict[str, object]) -> pd.DataFrame:
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            raw = ak.fund_etf_hist_sina(symbol=str(target["sina_symbol"]))
            if raw.empty:
                raise ValueError("Sina returned an empty ETF history")
            return normalize_frame(raw, target)
        except Exception as exc:
            last_error = exc
            if attempt == 0:
                time.sleep(1.0)
    assert last_error is not None
    raise last_error


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    frame_dir = OUTPUT_DIR / "frames"
    frame_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = OUTPUT_DIR / "source_manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        manifest = {
            "schema": "laya-etf-market-prices/2",
            "run_id": "laya_etf_market_sina_20261130",
            "status": "HARVEST_COMPLETED_NO_ADMISSION",
            "research_only": True,
            "gate_unlock": False,
            "production_allowed": False,
            "source_id": SOURCE_ID,
            "source_interface": SOURCE_INTERFACE,
            "source_kind": "public_market_history",
            "price_basis": "unadjusted_market_close",
            "start_date": "2023-01-01",
            "end_date": "2026-12-31",
            "targets": select_targets(),
        }
        write_json(manifest_path, manifest)

    records = []
    frames = []
    for target in manifest["targets"]:
        code = str(target["etf_code"])
        frame_path = frame_dir / f"{code}.csv"
        status = "reused"
        try:
            if frame_path.is_file():
                frame = pd.read_csv(frame_path, parse_dates=["date"])
            else:
                frame = fetch_target(target)
                frame.to_csv(
                    frame_path,
                    index=False,
                    encoding="utf-8",
                    date_format="%Y-%m-%d",
                )
                status = "fetched"
                time.sleep(REQUEST_DELAY_SECONDS)
        except Exception as exc:
            records.append(
                {
                    "target_id": target["target_id"],
                    "status": "transport_or_parse_failed",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            print(f"{code} FAILED {type(exc).__name__}: {exc}", flush=True)
            continue
        frames.append(frame)
        records.append(
            {
                "target_id": target["target_id"],
                "status": status,
                "frame_sha256": sha256_file(frame_path),
                "row_count": len(frame),
                "start_date": frame["date"].min().date().isoformat(),
                "end_date": frame["date"].max().date().isoformat(),
                "frame_path": str(frame_path.relative_to(OUTPUT_DIR)),
            }
        )
        print(
            f"{code} {target['etf_name']} {len(frame)} "
            f"{frame['date'].min().date()}..{frame['date'].max().date()}",
            flush=True,
        )

    failed = [row for row in records if row["status"] == "transport_or_parse_failed"]
    if len(frames) < 10:
        write_json(
            OUTPUT_DIR / "fetch_records.json",
            {
                "schema": "laya-etf-market-prices-records/2",
                "status": "BLOCKED_INSUFFICIENT_INPUT",
                "target_count": len(manifest["targets"]),
                "success_count": len(frames),
                "failed": failed,
                "records": records,
                "research_only": True,
                "gate_unlock": False,
                "production_allowed": False,
            },
        )
        raise SystemExit(f"only {len(frames)} ETF histories succeeded")
    frame_paths = [
        OUTPUT_DIR / row["frame_path"]
        for row in records
        if row["status"] in {"fetched", "reused"}
    ]
    combined = pd.concat(
        [pd.read_csv(path, parse_dates=["date"]) for path in frame_paths],
        ignore_index=True,
    ).sort_values(["date", "etf_code"])
    price_path = OUTPUT_DIR / "etf_close.csv"
    combined.to_csv(price_path, index=False, encoding="utf-8", date_format="%Y-%m-%d")
    status = (
        "HARVEST_COMPLETED_NO_ADMISSION"
        if not failed
        else "PARTIAL_HARVEST_REPAIR_PENDING"
    )
    result = {
        "schema": "laya-etf-market-prices-records/2",
        "status": status,
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "source_id": SOURCE_ID,
        "source_interface": SOURCE_INTERFACE,
        "price_basis": "unadjusted_market_close",
        "target_count": len(manifest["targets"]),
        "success_count": len(frames),
        "failed_count": len(failed),
        "unique_etf_count": int(combined["etf_code"].nunique()),
        "row_count": len(combined),
        "start_date": combined["date"].min().date().isoformat(),
        "end_date": combined["date"].max().date().isoformat(),
        "manifest_sha256": sha256_file(manifest_path),
        "price_sha256": sha256_file(price_path),
        "records": records,
        "failed": failed,
    }
    write_json(OUTPUT_DIR / "fetch_records.json", result)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
