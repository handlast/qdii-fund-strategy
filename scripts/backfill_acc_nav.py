"""受控小批量累计净值回填入口。

默认只做 dry-run；写入必须显式传入 --write。
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Sequence

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.data_fetcher import fetch_fund_nav_from_akshare
from scripts import check_acc_nav_backfill_guard as guard

DEFAULT_ALLOWLIST_POLICY = guard.DEFAULT_POLICY_PATH
HISTORICAL_NAV_DIR = DATA_DIR / "historical" / "nav"
OUTPUT_COLUMNS = ("date", "nav", "unit_nav", "daily_return_pct", "acc_nav")


class BackfillPolicyError(ValueError):
    """Raised when a requested backfill is blocked before any fetch."""


@dataclass(frozen=True)
class BackfillResult:
    fund_code: str
    fetched_rows: int
    existing_rows: int
    latest_date: str
    has_acc_nav: bool
    would_write: bool
    skip_reason: str
    wrote: bool = False


def _normalize_codes(
    codes: str | Sequence[str] | None,
    *,
    require_codes: bool = True,
) -> list[str]:
    if codes is None:
        parts: list[str] = []
    elif isinstance(codes, str):
        parts = [part.strip() for part in codes.split(",")]
    else:
        parts = [str(part).strip() for part in codes]

    normalized: list[str] = []
    for code in parts:
        if not code:
            continue
        code = code.zfill(6)
        if code not in normalized:
            normalized.append(code)
    if require_codes and not normalized:
        raise ValueError("必须显式提供 --codes；默认不会隐式抓取")

    return normalized


def _allowlist_policy_result(
    codes: str | Sequence[str] | None = None,
    *,
    allowlist_policy: str | Path = DEFAULT_ALLOWLIST_POLICY,
    require_codes: bool = True,
) -> guard.GuardResult:
    requested = _normalize_codes(codes, require_codes=require_codes)
    policy_path = Path(allowlist_policy)
    policy_rows = guard.read_policy(policy_path)
    coverage_rows = guard.coverage.build_coverage_rows()
    return guard.evaluate_guard(
        coverage_rows,
        policy_rows,
        requested_codes=requested,
        policy_path=policy_path,
    )


def _preflight_allowlist(
    codes: str | Sequence[str] | None,
    *,
    allowlist_policy: str | Path = DEFAULT_ALLOWLIST_POLICY,
) -> list[str]:
    requested = _normalize_codes(codes, require_codes=True)
    try:
        result = _allowlist_policy_result(
            requested,
            allowlist_policy=allowlist_policy,
            require_codes=True,
        )
    except (guard.GuardError, guard.coverage.CoverageError) as exc:
        raise BackfillPolicyError(str(exc)) from exc
    if not result.ok:
        raise BackfillPolicyError(result.summary.strip())
    return requested


def _existing_rows(path: Path) -> int:
    if not path.exists():
        return 0
    return len(pd.read_csv(path))


def _has_verified_acc_nav_source(df: pd.DataFrame) -> bool:
    return (
        df.attrs.get("acc_nav_available") is True
        and df.attrs.get("return_basis") == "acc_nav"
        and bool(df.attrs.get("acc_nav_source_indicator"))
    )


def _validate_frame(df: pd.DataFrame, existing_rows: int) -> tuple[pd.DataFrame | None, str, str, bool]:
    fetched_rows = len(df)
    latest_date = ""
    has_acc_nav = "acc_nav" in df.columns

    if fetched_rows == 0:
        return None, latest_date, has_acc_nav, "empty_fetch"
    if "adjusted_nav" in df.columns:
        return None, latest_date, has_acc_nav, "adjusted_nav_not_allowed"

    required = {"date", "nav", "unit_nav"}
    missing = sorted(required - set(df.columns))
    if missing:
        return None, latest_date, has_acc_nav, f"missing_required_columns:{','.join(missing)}"
    if not has_acc_nav:
        return None, latest_date, has_acc_nav, "missing_acc_nav"

    out = df.copy()
    dates = pd.to_datetime(out["date"], errors="coerce").dt.normalize()
    if dates.isna().any():
        return None, latest_date, has_acc_nav, "invalid_date"
    if dates.duplicated().any():
        return None, latest_date, has_acc_nav, "duplicate_date"
    if not dates.is_monotonic_increasing:
        return None, latest_date, has_acc_nav, "date_not_ascending"
    latest_date = dates.iloc[-1].strftime("%Y-%m-%d")

    nav = pd.to_numeric(out["nav"], errors="coerce")
    unit_nav = pd.to_numeric(out["unit_nav"], errors="coerce")
    if nav.isna().any() or unit_nav.isna().any() or (nav <= 0).any() or (unit_nav <= 0).any():
        return None, latest_date, has_acc_nav, "invalid_nav"
    if not np.allclose(nav.to_numpy(), unit_nav.to_numpy(), rtol=0, atol=1e-12):
        return None, latest_date, has_acc_nav, "nav_unit_nav_mismatch"

    acc_nav = pd.to_numeric(out["acc_nav"], errors="coerce")
    if acc_nav.isna().any():
        return None, latest_date, has_acc_nav, "acc_nav_incomplete"
    if (acc_nav <= 0).any():
        return None, latest_date, has_acc_nav, "acc_nav_non_positive"
    if np.allclose(acc_nav.to_numpy(), unit_nav.to_numpy(), rtol=0, atol=1e-12) and not _has_verified_acc_nav_source(df):
        return None, latest_date, has_acc_nav, "acc_nav_matches_unit_nav"

    if fetched_rows < existing_rows:
        return None, latest_date, has_acc_nav, "fetched_rows_less_than_existing"

    out["date"] = dates.dt.strftime("%Y-%m-%d")
    out["nav"] = nav.astype(float)
    out["unit_nav"] = unit_nav.astype(float)
    out["acc_nav"] = acc_nav.astype(float)
    if "daily_return_pct" in out.columns:
        out["daily_return_pct"] = pd.to_numeric(out["daily_return_pct"], errors="coerce")

    keep_cols = [col for col in OUTPUT_COLUMNS if col in out.columns]
    return out[keep_cols], latest_date, has_acc_nav, ""


def _backfill_one_after_policy(fund_code: str, write: bool = False, nav_dir: Path | None = None) -> BackfillResult:
    target_dir = nav_dir or HISTORICAL_NAV_DIR
    target_path = target_dir / f"{fund_code}.csv"
    existing_rows = _existing_rows(target_path)

    try:
        fetched = fetch_fund_nav_from_akshare(fund_code)
    except Exception as exc:
        return BackfillResult(
            fund_code=fund_code,
            fetched_rows=0,
            existing_rows=existing_rows,
            latest_date="",
            has_acc_nav=False,
            would_write=False,
            skip_reason=f"fetch_error:{exc}",
        )

    valid, latest_date, has_acc_nav, skip_reason = _validate_frame(fetched, existing_rows)
    would_write = valid is not None
    wrote = False
    if write and valid is not None:
        target_dir.mkdir(parents=True, exist_ok=True)
        valid.to_csv(target_path, index=False, encoding="utf-8")
        wrote = True

    return BackfillResult(
        fund_code=fund_code,
        fetched_rows=len(fetched),
        existing_rows=existing_rows,
        latest_date=latest_date,
        has_acc_nav=has_acc_nav,
        would_write=would_write,
        skip_reason="" if would_write else skip_reason,
        wrote=wrote,
    )


def backfill_one(
    fund_code: str,
    write: bool = False,
    nav_dir: Path | None = None,
    allowlist_policy: str | Path = DEFAULT_ALLOWLIST_POLICY,
) -> BackfillResult:
    code = _preflight_allowlist([fund_code], allowlist_policy=allowlist_policy)[0]
    return _backfill_one_after_policy(code, write=write, nav_dir=nav_dir)


def run_backfill(
    codes: str | Sequence[str] | None = None,
    write: bool = False,
    nav_dir: Path | None = None,
    allowlist_policy: str | Path = DEFAULT_ALLOWLIST_POLICY,
) -> list[BackfillResult]:
    requested = _preflight_allowlist(codes, allowlist_policy=allowlist_policy)
    return [_backfill_one_after_policy(code, write=write, nav_dir=nav_dir) for code in requested]


def _print_policy_error(exc: Exception) -> None:
    print(f"error: {exc}", file=sys.stderr)


def _print_policy_only_error(exc: Exception) -> None:
    sys.stdout.write(
        "acc_nav backfill policy-only\n"
        "writes: false\n"
        "network: false\n"
        "backfill_invoked: false\n"
        "errors:\n"
        f"  - {exc}\n"
        "status: FAIL\n"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="小批量 acc_nav 回填；默认 dry-run，不写文件")
    parser.add_argument("--codes", default=None, help="基金代码，逗号分隔；fetch/write 路径必须显式传入")
    parser.add_argument(
        "--allowlist-policy",
        type=Path,
        default=DEFAULT_ALLOWLIST_POLICY,
        help="allowlist policy CSV，默认 docs/qdii_nav_backfill_allowlist.csv",
    )
    parser.add_argument(
        "--policy-only",
        action="store_true",
        help="只做 allowlist / requested codes / coverage guard 校验；不 fetch、不写文件",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", dest="write", action="store_false", help="只检查和打印摘要，不写文件（默认）")
    mode.add_argument("--write", dest="write", action="store_true", help="显式写入 data/historical/nav")
    parser.set_defaults(write=False)
    args = parser.parse_args(argv)

    if args.policy_only:
        try:
            result = _allowlist_policy_result(
                args.codes,
                allowlist_policy=args.allowlist_policy,
                require_codes=False,
            )
        except (guard.GuardError, guard.coverage.CoverageError, ValueError) as exc:
            _print_policy_only_error(exc)
            return 1
        sys.stdout.write(result.summary)
        return 0 if result.ok else 1

    if args.codes is None:
        _print_policy_error(ValueError("必须显式提供 --codes；默认不会隐式抓取"))
        return 2

    try:
        _preflight_allowlist(args.codes, allowlist_policy=args.allowlist_policy)
        results = run_backfill(
            args.codes,
            write=args.write,
            allowlist_policy=args.allowlist_policy,
        )
    except (BackfillPolicyError, ValueError) as exc:
        _print_policy_error(exc)
        return 2

    for result in results:
        print(json.dumps(asdict(result), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
