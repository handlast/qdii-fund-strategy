from __future__ import annotations

import pytest
from sklearn.metrics import average_precision_score, roc_auc_score

from scripts import run_laya_full3000_v2 as v2


def _prediction(risk: float, trend: str = "持平", evidence: float = 3.0) -> dict:
    return {
        "gold": {
            "risk_alert": risk >= 0.5,
            "trend_direction": trend,
            "evidence_score": 3,
        },
        "predicted": {
            "risk_true_probability": risk,
            "trend_direction": trend,
            "evidence_raw_score": evidence,
        },
    }


def test_historical_native_rows_cover_all_years(monkeypatch) -> None:
    labels = [
        {
            "report_id": f"R{index}",
            "title": f"title {index}",
            "excerpt": "excerpt",
            "published_at": f"{2023 + index % 4}-01-01",
            "sw_name": "半导体",
            "label": {
                "risk_alert": False,
                "trend_direction": "持平",
                "evidence_score": 3,
            },
        }
        for index in range(3000)
    ]
    monkeypatch.setattr(v2, "load_jsonl", lambda _path: labels)
    monkeypatch.setattr(
        v2,
        "_training_questions",
        lambda: {
            "risk_alert": {"type": "choice"},
            "trend_direction": {"type": "choice"},
            "evidence_score": {"type": "score"},
        },
    )

    rows = v2._historical_native_rows()

    assert len(rows) == 3000
    assert rows[0]["report_id"] == "R0"
    assert rows[-1]["expected"]["trend_direction"] == "持平"


def test_class_weights_rebalance_risk_and_trend_tasks() -> None:
    rows = []
    for risk, trend in (
        (True, "恶化"),
        (False, "持平"),
        (False, "持平"),
        (False, "改善"),
    ):
        rows.append(
            {
                "expected": {
                    "risk_alert": "true" if risk else "false",
                    "trend_direction": trend,
                    "evidence_score": 2,
                }
            }
        )

    result = v2.class_weight_spec(rows)

    assert result["checks"]["risk_alert"]["balanced"] is True
    assert result["checks"]["trend_direction"]["balanced"] is True
    assert (
        result["weights"]["risk_alert"]["true"]
        > result["weights"]["risk_alert"]["false"]
    )
    assert (
        result["weights"]["trend_direction"]["持平"]
        < result["weights"]["trend_direction"]["恶化"]
    )


def test_roc_auc_and_average_precision_for_separable_ranking() -> None:
    labels = [True, True, False, False]
    probabilities = [0.9, 0.8, 0.2, 0.1]

    assert v2.roc_auc(labels, probabilities) == 1.0
    assert v2.average_precision(labels, probabilities) == 1.0


def test_auc_and_average_precision_match_sklearn_with_ties() -> None:
    labels = [False, True, False, True, True, False, False, True]
    probabilities = [0.10, 0.40, 0.40, 0.20, 0.80, 0.10, 0.60, 0.80]

    assert v2.roc_auc(labels, probabilities) == pytest.approx(
        roc_auc_score(labels, probabilities)
    )
    assert v2.average_precision(labels, probabilities) == pytest.approx(
        average_precision_score(labels, probabilities)
    )


def test_probability_diagnostic_summary_uses_robust_statistics() -> None:
    assert v2._min_median_max([0.1, 0.2, 0.9]) == {
        "min": 0.1,
        "median": 0.2,
        "max": 0.9,
    }


def test_threshold_metrics_track_counts_and_fpr() -> None:
    rows = [
        _prediction(0.9),
        _prediction(0.4),
        _prediction(0.3),
        _prediction(0.1),
    ]
    rows[0]["gold"]["risk_alert"] = True
    rows[1]["gold"]["risk_alert"] = False
    rows[2]["gold"]["risk_alert"] = True
    rows[3]["gold"]["risk_alert"] = False

    result = v2._threshold_risk(rows, 0.4)

    assert result["tp"] == 1
    assert result["fn"] == 1
    assert result["fp"] == 1
    assert result["tn"] == 1
    assert result["false_positive_rate"] == 0.5


def test_top_fraction_cutoffs_use_ranked_probabilities() -> None:
    rows = [_prediction(probability) for probability in (0.9, 0.8, 0.7, 0.2)]

    cutoffs = v2._top_fraction_cutoffs(rows, (0.01, 0.5))

    assert cutoffs == [
        {"fraction": 0.01, "requested_count": 1, "cutoff": 0.9},
        {"fraction": 0.5, "requested_count": 2, "cutoff": 0.8},
    ]


def test_selection_score_rewards_risk_trend_and_positive_evidence() -> None:
    rows = [
        {
            "gold": {
                "risk_alert": index < 2,
                "trend_direction": "持平",
                "evidence_score": index + 1,
            },
            "predicted": {
                "risk_true_probability": 0.9 if index < 2 else 0.1,
                "trend_direction": "持平",
                "evidence_raw_score": index + 1,
            },
        }
        for index in range(4)
    ]

    score = v2._selection_score(v2._metrics(rows))

    assert score > 2.0
