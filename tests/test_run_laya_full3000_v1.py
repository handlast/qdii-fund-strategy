from __future__ import annotations

from scripts import run_laya_full3000_v1 as pipeline


def _row(identifier: str, risk: bool, trend: str) -> dict:
    return {
        "report_id": identifier,
        "label": {
            "risk_alert": risk,
            "trend_direction": trend,
            "evidence_score": 3,
        },
    }


def test_stratified_new_split_uses_exact_total_and_all_strata() -> None:
    rows = [
        _row("r1", False, "恶化"),
        _row("r2", False, "持平"),
        _row("r3", False, "改善"),
        _row("r4", True, "恶化"),
        _row("r5", True, "持平"),
        _row("r6", True, "改善"),
    ]

    validation, training, quotas = pipeline.stratified_new_split(rows, val_size=2)

    assert len(validation) == 2
    assert len(training) == 4
    assert {row["report_id"] for row in validation} & {
        row["report_id"] for row in training
    } == set()
    assert sum(row["validation_count"] for row in quotas) == 2


def test_risk_oversampling_adds_two_risk_only_tasks_per_positive() -> None:
    question = {
        "type": "choice",
        "instructions": "risk",
        "criteria": {"true": "yes", "false": "no"},
    }
    rows = [
        {
            "report_id": "positive",
            "questions": {"risk_alert": question, "unused": question},
            "expected": {"risk_alert": "true", "unused": "false"},
        },
        {
            "report_id": "negative",
            "questions": {"risk_alert": question, "unused": question},
            "expected": {"risk_alert": "false", "unused": "false"},
        },
    ]

    output, positives = pipeline.oversample_risk(rows)

    assert positives == 1
    assert len(output) == 4
    assert [row["expected"] for row in output[2:]] == [
        {"risk_alert": "true"},
        {"risk_alert": "true"},
    ]
    assert all(row["questions"].keys() == {"risk_alert"} for row in output[2:])


def test_metrics_include_required_risk_trend_and_evidence_values() -> None:
    rows = [
        {
            "gold": {
                "risk_alert": True,
                "trend_direction": "恶化",
                "evidence_score": 3,
            },
            "predicted": {
                "risk_alert": True,
                "trend_direction": "恶化",
                "evidence_raw_score": 4.0,
            },
        },
        {
            "gold": {
                "risk_alert": False,
                "trend_direction": "持平",
                "evidence_score": 4,
            },
            "predicted": {
                "risk_alert": False,
                "trend_direction": "持平",
                "evidence_raw_score": 2.0,
            },
        },
    ]

    result = pipeline.metrics(rows)

    assert result["risk_alert"] == {
        "precision": 1.0,
        "recall": 1.0,
        "f1": 1.0,
        "false_positive_rate": 0.0,
        "predicted_positive": 1,
        "predicted_negative": 1,
        "all_predictions_negative": False,
        "tp": 1,
        "fp": 0,
        "tn": 1,
        "fn": 0,
    }
    assert result["trend_direction"]["macro_f1"] == 2 / 3
    assert result["evidence_raw_score"]["spearman_rho"] == -1.0


def test_spearman_uses_average_ranks_for_ties() -> None:
    assert pipeline.spearman([1, 2, 2, 3], [1, 2, 3, 4]) == 0.9486832980505138


def test_rho_delta_formatter_accepts_the_already_computed_delta() -> None:
    assert pipeline._delta_rho(0.125) == "+0.1250"
