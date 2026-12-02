from datetime import date, datetime, time
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import random
import sqlite3
import subprocess
import sys

import numpy as np
import pytest

from core.backtest import paper_ledger
from core.backtest.lookahead import audit_lookahead
from core.backtest.paper_ledger import redemption_pricing_date, run_paper_batch


def event(event_id, kind, at, **fields):
    return {"event_id": event_id, "kind": kind, "at": f"2026-12-{at}+08:00", **fields}


OPEN = [
    event("deposit", "cashflow", "02T09:00:00", amount=1000),
    event(
        "buy",
        "place",
        "02T09:01:00",
        order_id="b",
        code="F",
        side="buy",
        quantity=300,
        reserve=300,
    ),
    event("buy-fill", "fill", "02T09:02:00", order_id="b", quantity=300, price=1),
    event(
        "submit",
        "redeem_submit",
        "02T14:59:59",
        order_id="r",
        code="F",
        quantity=300,
        cutoff="15:00:00",
        trading_dates=["2026-12-02", "2026-12-03"],
        pricing_date="2026-12-02",
    ),
]
VISIBLE_AT = "2026-12-02T20:00:00+08:00"
NAV = event(
    "nav",
    "publish_nav",
    "02T20:00:00",
    code="F",
    pricing_date="2026-12-02",
    nav_available_at=VISIBLE_AT,
    nav="1.04",
)
CONFIRM = event("confirm", "redeem_confirm", "03T10:00:00", order_id="r", fee=3)
SETTLE = event("settle", "redeem_settle", "04T10:00:00", order_id="r")


@pytest.mark.parametrize(
    "local_time,expected",
    [
        ("14:59:59", "2026-12-02"),
        ("15:00:00", "2026-12-03"),
        ("15:00:01", "2026-12-03"),
    ],
)
def test_pricing_cutoff(local_time, expected):
    dates = [date(2026, 12, 2), date(2026, 12, 3)]
    at = datetime.fromisoformat(f"2026-12-02T{local_time}+08:00")
    assert redemption_pricing_date(at, time(15), dates).isoformat() == expected


def assert_reconciled(report):
    for audit in report["events_applied"]:
        b = {k: Decimal(v) for k, v in audit["balances"].items()}
        assert b["total_equity"] == (
            b["available_cash"]
            + b["frozen_cash"]
            + b["holdings_value_incl_frozen"]
            + b["receivables"]
            - b["payables"]
        )
        assert b["total_equity"] - Decimal(audit["equity_before"]) == sum(
            Decimal(audit[key])
            for key in ("revaluation_pnl", "fees", "external_cashflows")
        )


@pytest.mark.parametrize("previously_marked", [True, False])
def test_nonzero_nav_reconciliation_without_repeat_revaluation(
    tmp_path, previously_marked
):
    if previously_marked:
        events = [*OPEN, NAV]
        marked = run_paper_batch(events, tmp_path)
        assert Decimal(marked["balances"]["holdings_value_incl_frozen"]) == 312
        confirm = CONFIRM
    else:
        events = OPEN
        confirm = {**CONFIRM, "nav": "1.04", "nav_available_at": VISIBLE_AT}

    confirmed = run_paper_batch([*events, confirm], tmp_path)
    confirmation = confirmed["events_applied"][-1]
    assert Decimal(confirmation["revaluation_pnl"]) == (0 if previously_marked else 12)
    assert Decimal(confirmation["fees"]) == -3
    assert Decimal(confirmed["balances"]["receivables"]) == 309
    assert Decimal(confirmed["balances"]["available_cash"]) == 700
    settled = run_paper_batch([SETTLE, SETTLE], tmp_path)
    assert len(settled["events_applied"]) == 1
    assert Decimal(settled["balances"]["available_cash"]) == 1009
    assert Decimal(settled["balances"]["receivables"]) == 0
    assert Decimal(settled["balances"]["total_equity"]) == 1009
    order = settled["orders"]["r"]
    assert order["status"] == "settled"
    assert order["pricing_date"] == "2026-12-02"
    assert order["nav_available_at"] == "2026-12-02T12:00:00+00:00"
    assert order["confirmed_at"] == "2026-12-03T02:00:00+00:00"
    assert order["settled_at"] == "2026-12-04T02:00:00+00:00"
    assert settled["production_allowed"] is False
    assert settled["reproducibility"]["status"] == "not_run"
    assert_reconciled(confirmed)
    assert_reconciled(settled)


def test_early_nav_and_out_of_order_transitions_rollback(tmp_path):
    before = run_paper_batch(OPEN, tmp_path)
    assert Decimal(before["balances"]["holdings_value_incl_frozen"]) == 300
    assert before["orders"]["r"]["nav_available_at"] is None
    premature = {**NAV, "at": "2026-12-02T19:59:59+08:00"}
    with pytest.raises(ValueError, match="not yet available"):
        run_paper_batch([premature], tmp_path)
    with pytest.raises(ValueError, match="published pricing NAV"):
        run_paper_batch([CONFIRM], tmp_path)
    with pytest.raises(ValueError, match="confirmed redemption"):
        run_paper_batch([SETTLE], tmp_path)
    assert _event_count(tmp_path) == len(OPEN)


def test_after_cutoff_order_does_not_lock_the_previous_pricing_nav(tmp_path):
    submission = {
        **OPEN[-1],
        "at": "2026-12-02T15:00:01+08:00",
        "pricing_date": "2026-12-03",
    }
    report = run_paper_batch([*OPEN[:3], submission, NAV], tmp_path)
    order = report["orders"]["r"]
    assert order["pricing_date"] == "2026-12-03"
    assert order["nav_available_at"] is None
    assert order["locked_nav"] is None
    assert Decimal(report["balances"]["holdings_value_incl_frozen"]) == 312
    with pytest.raises(ValueError, match="published pricing NAV"):
        run_paper_batch([CONFIRM], tmp_path)


def test_newer_mark_does_not_reprice_locked_shares(tmp_path):
    opening = [*OPEN[:2], {**OPEN[2], "quantity": 300}, {**OPEN[3], "quantity": 200}]
    later_nav = event(
        "nav2",
        "publish_nav",
        "03T20:00:00",
        code="F",
        pricing_date="2026-12-03",
        nav_available_at="2026-12-03T20:00:00+08:00",
        nav="1.20",
    )
    marked = run_paper_batch([*opening, NAV, later_nav], tmp_path)
    assert Decimal(marked["balances"]["holdings_value_incl_frozen"]) == 328
    confirmed = run_paper_batch(
        [{**CONFIRM, "at": "2026-12-04T09:00:00+08:00"}], tmp_path
    )
    assert Decimal(confirmed["balances"]["holdings_value_incl_frozen"]) == 120
    assert Decimal(confirmed["balances"]["receivables"]) == 205
    assert Decimal(confirmed["events_applied"][0]["revaluation_pnl"]) == 0
    assert_reconciled(confirmed)


@pytest.mark.parametrize("side", ["buy", "sell"])
def test_exchange_partial_fill_and_cancel_releases_only_remainder(tmp_path, side):
    place = event(
        "order2",
        "place",
        "02T10:00:00",
        order_id="m",
        code="F",
        quantity=100,
        side=side,
        reserve=120,
    )
    fill = event(
        "fill2", "fill", "02T10:01:00", order_id="m", quantity=40, price="1.10", fee=1
    )
    partial = run_paper_batch([*OPEN[:3], place, fill, fill], tmp_path)
    assert Decimal(partial["orders"]["m"]["remaining"]) == 60
    assert Decimal(partial["holdings"]["F"]["total_shares"]) == (
        340 if side == "buy" else 260
    )
    assert Decimal(partial["balances"]["frozen_cash"]) == (75 if side == "buy" else 0)
    assert Decimal(partial["holdings"]["F"]["frozen_shares"]) == (
        0 if side == "buy" else 60
    )
    with pytest.raises(ValueError, match="conflicting payload"):
        run_paper_batch([{**fill, "quantity": 41}], tmp_path)
    cancel = event("cancel2", "cancel", "02T10:02:00", order_id="m")
    final = run_paper_batch([fill, cancel], tmp_path)
    assert len(final["events_applied"]) == 1
    assert Decimal(final["balances"]["frozen_cash"]) == 0
    assert Decimal(final["holdings"]["F"]["frozen_shares"]) == 0
    assert final["balances"]["total_equity"] == partial["balances"]["total_equity"]
    assert_reconciled(partial)
    assert_reconciled(final)


def _event_count(root):
    with sqlite3.connect(root / "paper_ledger.sqlite3") as db:
        return db.execute("SELECT count(*) FROM paper_events").fetchone()[0]


def crash_worker(root, phase):
    """Invoke the real writer in a subprocess and terminate without stack unwinding."""
    import os

    if phase == "before_commit":
        connect = sqlite3.connect

        class CrashConnection(sqlite3.Connection):
            def commit(self):
                os._exit(81)

        paper_ledger.sqlite3.connect = lambda *a, **kw: connect(
            *a, **kw, factory=CrashConnection
        )
    else:
        temporary = paper_ledger.tempfile.NamedTemporaryFile

        class HalfWritten:
            def __init__(self, handle):
                self.handle = handle
                self.name = handle.name

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.handle.close()

            def write(self, value):
                self.handle.write(value[: len(value) // 2])
                self.handle.flush()
                os.fsync(self.handle.fileno())
                os._exit(82)

        def half_write_report(*args, **kwargs):
            handle = temporary(*args, **kwargs)
            return (
                HalfWritten(handle) if kwargs["prefix"] == ".report.json." else handle
            )

        paper_ledger.tempfile.NamedTemporaryFile = half_write_report
    run_paper_batch([SETTLE], Path(root))


@pytest.mark.parametrize(
    "phase,exit_code", [("before_commit", 81), ("half_report", 82)]
)
def test_process_crash_recovers_committed_ledger_and_complete_reports(
    tmp_path, phase, exit_code
):
    existing = run_paper_batch([*OPEN, NAV, CONFIRM], tmp_path)
    before = _event_count(tmp_path)
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import runpy,sys; runpy.run_path(sys.argv[1])['crash_worker'](*sys.argv[2:])",
            str(Path(__file__).resolve()),
            str(tmp_path),
            phase,
        ],
        cwd=Path(__file__).resolve().parents[1],
        check=False,
        timeout=30,
    )
    assert proc.returncode == exit_code
    assert _event_count(tmp_path) == before + (phase == "half_report")
    assert len(list(tmp_path.glob("*/report.json"))) == 1
    if phase == "half_report":
        assert len(list(tmp_path.glob("*/.report.json.*"))) == 1

    inputs = tmp_path / "settle_input.json"
    inputs.write_text(json.dumps([SETTLE]), encoding="utf-8")
    recovered = subprocess.run(
        [
            sys.executable,
            "-m",
            "core.backtest.paper_ledger",
            str(inputs),
            str(tmp_path),
        ],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    output = tmp_path / recovered.stdout.strip()
    result = json.loads((output / "report.json").read_bytes())
    assert output.name == result["commit_id"]
    assert (
        sha256((output / "input_snapshot.json").read_bytes()).hexdigest()
        == result["input_snapshot_sha256"]
    )
    assert result["commit_id"] in (output / "report.md").read_text(encoding="utf-8")
    assert (tmp_path / existing["commit_id"] / "report.json").is_file()
    assert Decimal(result["balances"]["available_cash"]) == 1009
    assert Decimal(result["balances"]["receivables"]) == 0
    assert _event_count(tmp_path) == before + 1
    assert run_paper_batch([SETTLE], tmp_path) == result
    assert _event_count(tmp_path) == before + 1


CUTOFF = datetime.fromisoformat("2026-12-02T12:00:00+00:00")
VINTAGES = [
    {"asset": "F", "value": 1.0, "available_at": "2026-12-01T12:00:00+00:00"},
    {"asset": "F", "value": 9.0, "available_at": "2026-12-03T12:00:00+00:00"},
]


def _audit(pipeline):
    return audit_lookahead(
        VINTAGES,
        pipeline,
        assets_by_time={CUTOFF: ["F"]},
        warmup_start=datetime.fromisoformat("2026-12-01T00:00:00+00:00"),
        exact_columns=["selected"],
        seed=42,
    )


def test_replay_keeps_asof_vintage_seed_and_universe():
    def pipeline(rows, context):
        assert context["assets_by_time"] == {CUTOFF.isoformat(): ["F"]}
        assert context["threads"] == 1
        visible = [
            row for row in rows if datetime.fromisoformat(row["available_at"]) <= CUTOFF
        ]
        point = visible[-1]["value"] + random.random() + float(np.random.random())
        return {"fit": {("F", CUTOFF): {"factor": point}}}

    result = _audit(pipeline)
    assert result["status"] == "pass"
    assert result["cutoffs"][0]["rows_available"] == 1
    assert result["cutoffs"][0]["assets_evaluated"] == 1


def test_replay_reports_first_future_dependent_stage_and_column():
    def pipeline(rows, _):
        return {"fit": {("F", CUTOFF): {"factor": rows[-1]["value"]}}}

    result = _audit(pipeline)
    assert result["status"] == "candidate_difference"
    first = result["cutoffs"][0]["first_difference"]
    assert (first["stage"], first["column"], first["baseline"], first["replay"]) == (
        "fit",
        "factor",
        9.0,
        1.0,
    )


def test_replay_distinguishes_nondeterministic_outputs():
    unseeded = iter([1.0, 2.0])
    result = _audit(lambda *_: {"fit": {("F", CUTOFF): {"factor": next(unseeded)}}})
    assert result["status"] == "non_deterministic"
    assert result["cutoffs"] == []


def test_replay_detects_signal_flip_inside_float_tolerance():
    def pipeline(rows, _):
        value = 5e-12 if len(rows) == 2 else -5e-12
        return {
            "fit": {("F", CUTOFF): {"factor": value}},
            "signal": {("F", CUTOFF): {"selected": value > 0}},
        }

    result = _audit(pipeline)
    flip = result["cutoffs"][0]["signal_flip"]
    assert flip["kind"] == "signal_flip_within_tolerance"
    assert flip["column"] == "selected"
    assert flip["nearby_float"]["column"] == "factor"


def test_replay_requires_final_stage_coverage():
    result = _audit(lambda *_: {"fit": {("F", CUTOFF): {"factor": 1.0}}, "signal": {}})
    assert result["status"] == "not_evaluable"
