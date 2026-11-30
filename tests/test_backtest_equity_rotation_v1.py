"""Focused offline checks for monthly rotation and execution."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from scripts import backtest_equity_rotation_v1 as rotation


class RotationTests(unittest.TestCase):
    @staticmethod
    def prices() -> pd.DataFrame:
        dates = pd.bdate_range("2023-01-03", periods=130)
        t = np.arange(len(dates), dtype=float)
        return pd.DataFrame(
            {
                f"{i:06d}": np.exp(
                    (i - 3) * 0.0003 * t + (i + 1) * 0.002 * np.sin(t / 5)
                )
                for i in range(7)
            },
            index=dates,
        )

    def test_signal_does_not_use_execution_day_prices(self) -> None:
        prices = self.prices()
        month_changes = (
            np.flatnonzero(
                prices.index.to_period("M")[1:] != prices.index.to_period("M")[:-1]
            )
            + 1
        )
        execution = int(next(i for i in month_changes if i - 1 >= rotation.LOOKBACK))
        for group in ("E1", "E2", "E3"):
            with self.subTest(group=group):
                changed = prices.copy()
                selected = rotation.select_equities(prices.iloc[:execution], group)
                code = (
                    next(c for c in prices.columns if c not in selected)
                    if group == "E1"
                    else selected[0]
                )
                changed.iloc[execution, changed.columns.get_loc(code)] *= (
                    1000 if group == "E1" else 0.001
                )
                self.assertNotEqual(
                    selected,
                    rotation.select_equities(changed.iloc[: execution + 1], group),
                )
                flows = np.ones(len(prices))
                bond = np.ones(len(prices))
                original_run = rotation.simulate(prices, bond, flows, group)
                changed_run = rotation.simulate(changed, bond, flows, group)
                date = str(prices.index[execution].date())
                original_event = next(
                    x
                    for x in original_run["rebalance_events"]
                    if x["execution_date"] == date
                )
                changed_event = next(
                    x
                    for x in changed_run["rebalance_events"]
                    if x["execution_date"] == date
                )
                self.assertEqual(original_event["selected"], selected)
                self.assertEqual(changed_event["selected"], selected)
                self.assertEqual(
                    original_event["signal_date"],
                    str(prices.index[execution - 1].date()),
                )

    def test_top_five_and_exact_post_cost_allocations(self) -> None:
        prices = self.prices()
        for group in ("B2", "E1", "E2", "E3"):
            with self.subTest(group=group):
                run = rotation.simulate(
                    prices, np.ones(len(prices)), np.ones(len(prices)), group
                )
                for event in run["rebalance_events"]:
                    weights = event["weights_after_cost"]
                    equities = {
                        code: weight
                        for code, weight in weights.items()
                        if code != rotation.v2.SAFE_CODE
                    }
                    expected = 7 if group == "B2" or event["warmup"] else 5
                    self.assertEqual(len(equities), expected)
                    self.assertEqual(len(event["selected"]), expected)
                    self.assertAlmostEqual(sum(equities.values()), 0.6, places=12)
                    self.assertAlmostEqual(
                        weights[rotation.v2.SAFE_CODE], 0.4, places=12
                    )
                    for weight in equities.values():
                        self.assertAlmostEqual(weight, 0.6 / expected, places=12)

    def test_cost_charged_on_sales_and_purchases(self) -> None:
        old = np.array([60.0, 40.0, 0.0])
        weights = np.array([0.0, 0.4, 0.6])
        values, turnover, cost = rotation.rebalance(old, 0.0, weights, rotation.FEE)
        self.assertAlmostEqual(turnover, np.abs(values - old).sum(), places=12)
        self.assertAlmostEqual(cost, rotation.FEE * turnover, places=12)
        self.assertAlmostEqual(values.sum() + cost, old.sum(), places=12)
        self.assertGreater(turnover, 100.0)

    def test_bond_only_never_selects_equities(self) -> None:
        prices = self.prices()
        run = rotation.simulate(
            prices, np.ones(len(prices)), np.ones(len(prices)), "Bond-Only"
        )
        self.assertEqual(run["rebalance_events"], [])
        np.testing.assert_allclose(
            run["portfolio"], np.arange(1, len(prices) + 1) / (1 + rotation.FEE)
        )
        np.testing.assert_allclose(run["costs"], rotation.FEE / (1 + rotation.FEE))

    def test_real_panel_rankings_and_offline_report(self) -> None:
        # An independent NumPy ranking checks every actual execution date.
        with (
            patch("socket.socket", side_effect=AssertionError("network access")),
            patch("sqlite3.connect", side_effect=AssertionError("database access")),
        ):
            report = rotation.build_report()
        self.assertEqual(report["per_etf_daily_contribution_range"], [15.0, 15.0])
        self.assertEqual(report["total_daily_contribution_range"], [405.0, 405.0])
        prices, _, _ = rotation.v2.load_hfq_data()
        close = prices.to_numpy()
        codes = np.asarray(prices.columns)
        for group in ("E1", "E2", "E3"):
            events = report["groups"][group]["rebalance_events"]
            self.assertEqual(len(events), 46)
            self.assertEqual(
                sum(
                    x["months"]
                    for x in report["groups"][group]["selection_frequency_2026"]
                ),
                55,
            )
            for event in events:
                t = prices.index.get_loc(event["signal_date"])
                self.assertEqual(
                    event["execution_date"], str(prices.index[t + 1].date())
                )
                self.assertNotEqual(prices.index[t].month, prices.index[t + 1].month)
                weights = event["weights_after_cost"]
                self.assertAlmostEqual(weights[rotation.v2.SAFE_CODE], 0.4, places=12)
                self.assertAlmostEqual(sum(weights.values()), 1.0, places=12)
                self.assertAlmostEqual(
                    event["transaction_cost"],
                    rotation.FEE * event["trade_notional"],
                    places=9,
                )
                if event["warmup"]:
                    self.assertLess(t, 60)
                    self.assertEqual(len(event["selected"]), 27)
                    continue
                window = close[t - 60 : t + 1]
                momentum = window[-1] / window[0] - 1
                volatility = np.std(window[1:] / window[:-1] - 1, axis=0, ddof=1)
                score = {"E1": momentum, "E2": volatility, "E3": momentum / volatility}[
                    group
                ]
                order = np.lexsort((codes, score if group == "E2" else -score))
                self.assertEqual(event["selected"], codes[order[:5]].tolist())
                self.assertEqual(len(weights), 6)

    def test_existing_reports_are_verified_or_protected(self) -> None:
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(rotation, "OUTPUT", Path(directory)),
            patch.object(rotation, "build_report", return_value={"test": True}),
            patch.object(rotation, "render", return_value="report\n"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            rotation.main()
            rotation.main()
            output = Path(directory) / "summary.md"
            output.write_text("previous report\n", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                rotation.main()
            self.assertEqual(output.read_text(encoding="utf-8"), "previous report\n")


if __name__ == "__main__":
    unittest.main()
