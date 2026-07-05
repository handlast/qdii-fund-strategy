"""Daily operational pipeline: fetch data, then generate the daily signal.

This keeps the user-facing "one click" flow backend-owned. The two heavy
steps run sequentially, so the daily signal only starts after fetch succeeds.
"""

from __future__ import annotations

import argparse
import csv
import os
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR, FUNDS, LOCAL_VALUATION_CSV


@dataclass(frozen=True)
class SignalTarget:
    code: str
    name: str
    output_prefix: str
    extra_args: tuple[str, ...]
    source: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Daily fetch + daily signal pipeline")
    parser.add_argument("profile", nargs="?", default="daily", choices=("daily", "midday", "signals", "market"))
    parser.add_argument("--days", type=int, default=1)
    parser.add_argument("--min-reports", type=int, default=3)
    parser.add_argument("--market-start-date", default=None, help="Explicit market backfill start date YYYY-MM-DD")
    parser.add_argument("--market-end-date", default=None, help="Explicit market backfill end date YYYY-MM-DD")
    parser.add_argument("--stock-code", action="append", default=[])
    parser.add_argument("--skip-llm", action="store_true")
    parser.add_argument("--skip-market", action="store_true")
    parser.add_argument("--only", nargs="+", default=[])
    parser.add_argument("--skip", nargs="+", default=[])
    parser.add_argument("--fail-fast", action="store_true")
    parser.add_argument("--signal-fund", default="", help="Optional fund code passed to daily_strategy.py --fund")
    parser.add_argument(
        "--fast-daily",
        action="store_true",
        help="Pass --fast-daily to daily_strategy.py when running signal generation",
    )
    parser.add_argument(
        "--signals-only",
        action="store_true",
        help="Run signal generation directly without daily_fetch; only valid with the signals profile",
    )
    return parser.parse_args()


def _normalize_fund_code(value: object) -> str:
    code = str(value or "").strip()
    if code.isdigit():
        code = code.zfill(6)
    return code if len(code) == 6 and code.isdigit() else ""


def _float(value: object) -> float:
    try:
        text = str(value if value is not None else "").strip().replace(",", "")
        if not text:
            return 0.0
        return float(text)
    except (TypeError, ValueError):
        return 0.0


def _configured_funds() -> dict[str, dict[str, object]]:
    return {_normalize_fund_code(f.get("code")): f for f in FUNDS if _normalize_fund_code(f.get("code"))}


def _output_prefix_for_fund(code: str, fund: dict[str, object] | None) -> str:
    if not fund:
        return "fund_dca"
    latest_file = str(fund.get("latest_file") or "")
    suffix = f"_{code}_today_buy_amount.csv"
    if latest_file.endswith(suffix):
        return latest_file[: -len(suffix)]
    return str(fund.get("output_prefix") or "fund_dca")


def _signal_target(code: str, source: str) -> SignalTarget:
    fund = _configured_funds().get(code)
    return SignalTarget(
        code=code,
        name=str(fund.get("name") or code) if fund else code,
        output_prefix=_output_prefix_for_fund(code, fund),
        extra_args=tuple(str(v) for v in (fund.get("signal_args") or ())) if fund else (),
        source=source,
    )


def _add_code(codes: dict[str, str], code: object, source: str) -> None:
    normalized = _normalize_fund_code(code)
    if normalized and normalized not in codes:
        codes[normalized] = source


def _active_funds_from_position_csvs() -> dict[str, str]:
    codes: dict[str, str] = {}
    positions_dir = DATA_DIR / "positions"
    if not positions_dir.exists():
        return codes

    for path in sorted(positions_dir.glob("*_position.csv")):
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.DictReader(fh))
        except OSError as exc:
            print(f"[pipeline] skip unreadable position file {path.name}: {exc}", flush=True)
            continue
        if not rows:
            continue
        row = rows[-1]
        code = row.get("fund_code") or path.stem.replace("_position", "")
        shares = _float(row.get("total_shares"))
        market_value = _float(row.get("current_value") or row.get("market_value"))
        if shares > 1e-8 or market_value > 1e-6:
            _add_code(codes, code, f"position_csv:{path.name}")
    return codes


def _active_funds_from_ledger_csvs() -> dict[str, str]:
    codes: dict[str, str] = {}
    positions_dir = DATA_DIR / "positions"
    if not positions_dir.exists():
        return codes

    for path in sorted(positions_dir.glob("*_ledger.csv")):
        code = _normalize_fund_code(path.stem.replace("_ledger", ""))
        if not code:
            continue
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.DictReader(fh))
        except OSError as exc:
            print(f"[pipeline] skip unreadable ledger file {path.name}: {exc}", flush=True)
            continue
        shares = 0.0
        for row in rows:
            action = str(row.get("action", "")).strip()
            row_shares = _float(row.get("shares"))
            if action == "买入":
                shares += row_shares
            elif action == "卖出":
                shares -= row_shares
        if shares > 1e-8:
            _add_code(codes, code, f"ledger_csv:{path.name}")
    return codes


def _active_funds_from_db() -> dict[str, str]:
    codes: dict[str, str] = {}
    db_path = DATA_DIR / "positions.db"
    if not db_path.exists():
        return codes

    try:
        with sqlite3.connect(str(db_path)) as conn:
            try:
                rows = conn.execute(
                    """
                    SELECT s.fund_code
                    FROM daily_snapshots s
                    JOIN (
                        SELECT fund_code, MAX(snapshot_date) AS snapshot_date
                        FROM daily_snapshots
                        GROUP BY fund_code
                    ) latest
                    ON latest.fund_code = s.fund_code
                    AND latest.snapshot_date = s.snapshot_date
                    WHERE COALESCE(s.total_shares, 0) > 0
                       OR COALESCE(s.market_value, 0) > 0
                    """
                ).fetchall()
                for (code,) in rows:
                    _add_code(codes, code, "positions_db:snapshot")
            except sqlite3.OperationalError:
                pass

            try:
                rows = conn.execute(
                    """
                    SELECT fund_code,
                           SUM(CASE
                               WHEN action = '买入' THEN shares
                               WHEN action = '卖出' THEN -shares
                               ELSE 0
                           END) AS total_shares
                    FROM trades
                    GROUP BY fund_code
                    HAVING total_shares > 0
                    """
                ).fetchall()
                for code, _shares in rows:
                    _add_code(codes, code, "positions_db:trades")
            except sqlite3.OperationalError:
                pass
    except sqlite3.DatabaseError as exc:
        print(f"[pipeline] skip unreadable positions db: {exc}", flush=True)

    return codes


def _active_holding_codes() -> dict[str, str]:
    codes: dict[str, str] = {}
    for loader in (
        _active_funds_from_position_csvs,
        _active_funds_from_db,
        _active_funds_from_ledger_csvs,
    ):
        for code, source in loader().items():
            _add_code(codes, code, source)
    return codes


def resolve_signal_targets(signal_fund: str = "") -> tuple[SignalTarget, ...]:
    explicit = _normalize_fund_code(signal_fund)
    if str(signal_fund or "").strip() and not explicit:
        raise ValueError(f"invalid signal fund code: {signal_fund}")
    if explicit:
        return (_signal_target(explicit, "request"),)

    active = _active_holding_codes()
    if not active:
        active = {
            _normalize_fund_code(f.get("code")): "configured_fallback"
            for f in FUNDS
            if _normalize_fund_code(f.get("code"))
        }

    priority = {
        _normalize_fund_code(f.get("code")): int(f.get("priority") or 9999)
        for f in FUNDS
        if _normalize_fund_code(f.get("code"))
    }
    ordered_codes = sorted(active, key=lambda code: (priority.get(code, 9999), code))
    return tuple(_signal_target(code, active[code]) for code in ordered_codes)


def _stream_command(label: str, command: list[str]) -> int:
    print(f"[pipeline] start {label}: {' '.join(command)}", flush=True)
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.Popen(
        command,
        cwd=str(_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
    )
    assert proc.stdout is not None
    for raw in iter(proc.stdout.readline, b""):
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        print(line, flush=True)
    proc.wait()
    print(f"[pipeline] done {label}: exit={proc.returncode}", flush=True)
    return int(proc.returncode or 0)


def _signal_command(target: SignalTarget, fast_daily: bool = False) -> list[str]:
    command = [
        sys.executable,
        str(_ROOT / "strategies" / "daily_strategy.py"),
        "--fund",
        target.code,
        "--output-prefix",
        target.output_prefix,
        "--valuation-csv",
        str(LOCAL_VALUATION_CSV),
    ]
    if target.name:
        command.extend(["--fund-name", target.name])
    if fast_daily:
        command.append("--fast-daily")
    command.extend(target.extra_args)
    return command


def _run_daily_signals(targets: tuple[SignalTarget, ...], fast_daily: bool = False) -> int:
    if not targets:
        print("[pipeline] no daily_signal targets resolved", flush=True)
        return 1

    print("[pipeline] daily_signal targets:", flush=True)
    for target in targets:
        print(
            f"[pipeline]   {target.code} {target.name} "
            f"prefix={target.output_prefix} source={target.source}",
            flush=True,
        )

    failures: list[tuple[str, int]] = []
    successful: list[SignalTarget] = []
    for target in targets:
        rc = _stream_command(f"daily_signal:{target.code}", _signal_command(target, fast_daily=fast_daily))
        if rc != 0:
            failures.append((target.code, rc))
        else:
            successful.append(target)

    if successful:
        if failures:
            print("[pipeline] postprocess limited to successful daily_signal targets", flush=True)
            for target in successful:
                snapshot_rc = _stream_command(
                    f"position_snapshot:{target.code}",
                    [
                        sys.executable,
                        str(_ROOT / "strategies" / "position_tracker.py"),
                        "snapshot",
                        "--fund",
                        target.code,
                    ],
                )
                if snapshot_rc != 0:
                    failures.append((f"position_snapshot:{target.code}", snapshot_rc))
        else:
            snapshot_cmd = [sys.executable, str(_ROOT / "strategies" / "position_tracker.py"), "snapshot"]
            if len(targets) == 1:
                snapshot_cmd.extend(["--fund", targets[0].code])
            snapshot_rc = _stream_command("position_snapshot", snapshot_cmd)
            if snapshot_rc != 0:
                failures.append(("position_snapshot", snapshot_rc))

            configured_codes = set(_configured_funds())
            target_codes = {target.code for target in targets}
            if len(targets) > 1 and configured_codes and configured_codes.issubset(target_codes):
                portfolio_rc = _stream_command("portfolio_summary", [sys.executable, str(_ROOT / "portfolio.py")])
                if portfolio_rc != 0:
                    failures.append(("portfolio_summary", portfolio_rc))

    if failures:
        print(
            "[pipeline] daily_signal failures: "
            + ", ".join(f"{name}=exit{rc}" for name, rc in failures),
            flush=True,
        )
        return failures[0][1] or 1
    return 0


def main() -> int:
    args = parse_args()

    if args.signals_only:
        if args.profile != "signals":
            print("[pipeline] --signals-only is only valid with the signals profile", flush=True)
            return 2
        return _run_daily_signals(resolve_signal_targets(args.signal_fund), fast_daily=args.fast_daily)

    fetch_cmd = [
        sys.executable,
        str(_ROOT / "scripts" / "daily_fetch.py"),
        args.profile,
        "--days",
        str(args.days),
        "--min-reports",
        str(args.min_reports),
    ]
    if args.market_start_date:
        fetch_cmd.extend(["--market-start-date", args.market_start_date])
    if args.market_end_date:
        fetch_cmd.extend(["--market-end-date", args.market_end_date])
    for code in args.stock_code:
        fetch_cmd.extend(["--stock-code", code])
    if args.skip_llm:
        fetch_cmd.append("--skip-llm")
    if args.skip_market:
        fetch_cmd.append("--skip-market")
    if args.fail_fast:
        fetch_cmd.append("--fail-fast")
    if args.only:
        fetch_cmd.append("--only")
        fetch_cmd.extend(args.only)
    if args.skip:
        fetch_cmd.append("--skip")
        fetch_cmd.extend(args.skip)

    rc = _stream_command("daily_fetch", fetch_cmd)
    if rc != 0:
        print("[pipeline] daily_signal skipped because daily_fetch failed", flush=True)
        return rc

    return _run_daily_signals(resolve_signal_targets(args.signal_fund), fast_daily=args.fast_daily)


if __name__ == "__main__":
    raise SystemExit(main())
