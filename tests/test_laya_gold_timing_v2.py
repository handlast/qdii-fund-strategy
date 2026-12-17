from __future__ import annotations

import math
import unittest
from datetime import date

from scripts import laya_gold_timing_v2 as v2


def _row(
    day: str,
    price: float,
    safe: float,
    score: float | None,
    *,
    macro_score: float | None = None,
) -> dict[str, object]:
    return {
        "date": date.fromisoformat(day),
        "fund_nav": price,
        "safe_nav": safe,
        "full_score": score,
        "macro_score": score if macro_score is None else macro_score,
        "laya_report_count": 1 if score is not None else 0,
        "laya_last_report_age_days": 1 if score is not None else None,
    }


class LayaGoldTimingV2Tests(unittest.TestCase):
    def test_same_day_report_is_not_visible(self) -> None:
        report = {
            "published_at": date(2024, 1, 5),
            "bull_score": 0.8,
            "risk_probability": 0.1,
            "evidence_score": 4.0,
        }
        same_day = v2._laya_feature([report], date(2024, 1, 5))
        next_day = v2._laya_feature([report], date(2024, 1, 8))
        self.assertIsNone(same_day["laya_score"])
        self.assertEqual(same_day["laya_report_count"], 0)
        self.assertIsNotNone(next_day["laya_score"])
        self.assertEqual(next_day["laya_report_count"], 1)

    def test_fred_value_waits_two_business_days(self) -> None:
        available = v2._fred_available_series({date(2024, 1, 5): 1.25})
        self.assertEqual(available, [(date(2024, 1, 9), 1.25)])
        self.assertIsNone(v2._asof(available, date(2024, 1, 8)))
        self.assertEqual(v2._asof(available, date(2024, 1, 9)), (date(2024, 1, 9), 1.25))

    def test_eastmoney_timestamp_uses_shanghai_calendar_date(self) -> None:
        self.assertEqual(
            v2.eastmoney_timestamp_date(1796054400000),
            date(2026, 12, 1),
        )

    def test_compound_objective_is_log_growth(self) -> None:
        ledger = [
            {
                "nav": 100.0,
                "total_gold_weight": 0.1,
                "tactical_weight": 0.0,
                "gross_trade_amount": 0.0,
                "fee": 0.0,
            },
            {
                "nav": 110.0,
                "total_gold_weight": 0.1,
                "tactical_weight": 0.0,
                "gross_trade_amount": 0.0,
                "fee": 0.0,
            },
            {
                "nav": 99.0,
                "total_gold_weight": 0.1,
                "tactical_weight": 0.0,
                "gross_trade_amount": 0.0,
                "fee": 0.0,
            },
        ]
        result = v2.performance(ledger)
        expected = (math.log(1.10) + math.log(0.9)) / 2 * 252
        self.assertAlmostEqual(result["annualized_log_growth"], expected)

    def test_policy_rejects_invalid_bounds(self) -> None:
        with self.assertRaises(ValueError):
            v2.StrategyPolicy(entry_score=0.0, exit_score=0.0)
        with self.assertRaises(ValueError):
            v2.StrategyPolicy(
                entry_score=0.1, exit_score=0.0, tactical_weight=0.051
            )

    def test_forced_rebalance_keeps_observed_gold_below_buffer(self) -> None:
        dates = [
            (date(2024, 1, 2).toordinal() + offset)
            for offset in range(100)
        ]
        rows = []
        for offset, ordinal in enumerate(dates):
            day = date.fromordinal(ordinal)
            if day.weekday() >= 5:
                continue
            rows.append(
                _row(
                    day.isoformat(),
                    10.0 * (1.015**offset),
                    1.0,
                    0.5 if offset < 2 else 0.0,
                )
            )
        policy = v2.StrategyPolicy(
            entry_score=0.1,
            exit_score=-0.1,
            trailing_stop=None,
            min_holding_days=0,
        )
        result = v2.run_tactical(
            rows,
            policy,
            start=rows[0]["date"],
            end=rows[-1]["date"],
        )
        self.assertLessEqual(
            result.metrics["max_total_gold_weight"],
            v2.FORCED_REBALANCE_WEIGHT + 1e-9,
        )
        self.assertEqual(result.metrics["days_above_forced_rebalance"], 0)
        for trade in result.trades:
            if (
                trade["reason"] == "risk_cap_trim"
                and float(trade["amount"]) < policy.min_trade_amount
            ):
                self.assertGreaterEqual(
                    float(trade["total_gold_weight_before"]),
                    v2.FORCED_REBALANCE_WEIGHT - 1e-9,
                )

    def test_stale_laya_holds_instead_of_guessing(self) -> None:
        panel = [
            _row("2026-12-01", 4.0, 1.4, None),
        ]
        policy = v2.StrategyPolicy(entry_score=0.1, exit_score=-0.1)
        result = v2._latest_recommendation(
            panel,
            policy,
            portfolio_value=10_000.0,
            gold_value=1_500.0,
            tactical_cost=4.0,
            tactical_peak_price=4.0,
            last_buy_date=None,
        )
        self.assertEqual(result["action"], "HOLD")
        self.assertEqual(result["reason"], "data_stale_hold")
        self.assertEqual(result["buy_amount"], 0.0)
        self.assertEqual(result["sell_amount"], 0.0)

    def test_recommendation_cannot_sell_below_strategic_core(self) -> None:
        panel = [_row("2026-12-01", 4.0, 1.4, -0.5)]
        policy = v2.StrategyPolicy(entry_score=0.1, exit_score=-0.1)
        result = v2._latest_recommendation(
            panel,
            policy,
            portfolio_value=10_000.0,
            gold_value=1_000.0,
            tactical_cost=None,
            tactical_peak_price=None,
            last_buy_date=None,
        )
        self.assertEqual(result["action"], "HOLD")
        self.assertEqual(result["sell_amount"], 0.0)
        self.assertGreaterEqual(result["target_total_gold_weight"], 0.10)


if __name__ == "__main__":
    unittest.main()
