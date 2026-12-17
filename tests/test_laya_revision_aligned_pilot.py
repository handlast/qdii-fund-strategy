import pandas as pd

from scripts.laya_revision_aligned_pilot import (
    _evaluate_ranking,
    _json_object,
    _reason_match_chars,
    build_pairs,
)


def source_row(
    code,
    day,
    metric,
    growth,
    reason,
    prior=-100.0,
):
    return {
        "股票代码": code,
        "报告期": "20201231",
        "预测指标": metric,
        "业绩变动": "",
        "预测数值": 10.0,
        "业绩变动幅度": growth,
        "业绩变动原因": reason,
        "预告类型": "预增",
        "上年同期值": prior,
        "公告日期": day,
    }


def test_build_pairs_aligns_profit_metrics_by_prior_year_value():
    frame = pd.DataFrame(
        [
            source_row("000001", "2020-10-01", "净利润", 10, "旧原因"),
            source_row(
                "000001",
                "2021-01-01",
                "归属于上市公司股东的净利润",
                20,
                "新原因",
            ),
            source_row(
                "000002",
                "2020-10-01",
                "净利润",
                10,
                "旧原因",
                prior=-200,
            ),
            source_row(
                "000002",
                "2021-01-01",
                "归属于上市公司股东的净利润",
                20,
                "新原因",
                prior=-100,
            ),
        ]
    )
    pairs, stats = build_pairs(frame)
    assert stats["candidate_pairs"] == 1
    assert pairs[0]["code"] == "000001"
    assert pairs[0]["growth_delta_pp"] == "10"


def test_build_pairs_rejects_ambiguous_same_day_rows():
    frame = pd.DataFrame(
        [
            source_row("000001", "2020-10-01", "净利润", 10, "原因甲"),
            source_row("000001", "2020-10-01", "净利润", 12, "原因乙"),
            source_row(
                "000001",
                "2021-01-01",
                "归属于上市公司股东的净利润",
                20,
                "新原因",
            ),
        ]
    )
    pairs, stats = build_pairs(frame)
    assert pairs == []
    assert stats["duplicate_or_ambiguous_metric_dates"] == 1


def test_reason_match_and_label_json_parsing():
    text = "公告正文\n新版原因：订单增长，成本下降。"
    assert _reason_match_chars(text, "订单增长, 成本下降") >= 8
    assert _json_object('```json\n{"label":"yes"}\n```') == {"label": "yes"}


def test_ranking_prefers_more_independent_yes_labels():
    rows = [
        {
            "id": str(index),
            "label": "yes" if index < 5 else "no",
            "laya_p_yes": (10 - index) / 10,
            "laya_choice": "yes",
            "input_truncated": False,
            "growth_delta_pp": "0",
            "old_reason": "旧",
            "new_reason": "新",
        }
        for index in range(10)
    ]
    scores = _evaluate_ranking(rows)
    assert scores["rankings"]["laya_p_yes"]["yes"] == 5
    assert scores["laya_yes_auc"] == 1.0
