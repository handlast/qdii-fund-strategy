from scripts.laya_revision_evidence_cards import (
    assemble_card,
    build_inference_items,
    evidence_spans,
)


def sample_row():
    return {
        "id": "000001/20231231/2024-01-01_to_2024-02-01",
        "code": "000001",
        "period": "20231231",
        "old_date": "2024-01-01",
        "new_date": "2024-02-01",
        "old_reason": "旧原因：订单下降。",
        "new_reason": "新版原因：订单增长 10%。；同时成本下降。",
        "old_forecast_text": "预计下降 5%。",
        "new_forecast_text": "预计增长 10%。",
        "growth_delta_pp": "15",
    }


def test_evidence_spans_are_exact_substrings_and_bounded():
    text = "第一句。第二句；第三句！第四句？第五句。"
    spans = evidence_spans(text, max_spans=3)
    assert len(spans) == 3
    assert all(span in text for span in spans)


def test_build_inference_items_uses_only_source_spans_as_evidence():
    row = sample_row()
    items, spans = build_inference_items([row])
    assert all(span in row["new_reason"] for span in spans[row["id"]]["new"])
    assert all(span in row["old_reason"] for span in spans[row["id"]]["old"])
    assert any("待评新版片段" in item["text"] for item in items)


def test_assemble_card_keeps_quotes_verbatim_and_marks_truncation():
    row = sample_row()
    _, spans = build_inference_items([row])
    predictions = {
        f"quote::{row['id']}::new::{index}": {
            "answers": {
                "evidence_strength": {
                    "type": "choice",
                    "choice": "supportive",
                    "probabilities": {
                        "supportive": 0.9 if index == 0 else 0.2,
                        "not_supportive": 0.1 if index == 0 else 0.8,
                    },
                    "answer_confidence": 0.9 if index == 0 else 0.2,
                }
            },
            "usage": {"truncated": False},
        }
        for index in range(len(spans[row["id"]]["new"]))
    }
    predictions[f"quote::{row['id']}::old::0"] = {
        "answers": {
            "evidence_strength": {
                "type": "choice",
                "choice": "supportive",
                "probabilities": {"supportive": 0.8, "not_supportive": 0.2},
                "answer_confidence": 0.8,
            }
        },
        "usage": {"truncated": False},
    }
    predictions[f"class::{row['id']}"] = {
        "answers": {
            "change_relation": {
                "type": "choice",
                "choice": "new_fact",
                "probabilities": {"new_fact": 0.8, "rephrased": 0.2},
            },
            "driver_class": {
                "type": "choice",
                "choice": "operations",
                "probabilities": {"operations": 0.8, "accounting": 0.2},
            },
        },
        "usage": {"truncated": True},
    }
    card = assemble_card(
        row,
        predictions,
        spans[row["id"]],
        selection_rank=1,
    )
    assert card["laya"]["new_evidence"]["quote"] == spans[row["id"]]["new"][0]
    assert card["laya"]["old_evidence"]["quote"] == spans[row["id"]]["old"][0]
    assert card["laya"]["new_evidence"]["support_probability"] == 0.9
    assert card["laya"]["numeric_anchors"]
    assert card["validation"]["quotes_exact"] is True
    assert card["validation"]["input_truncated"] is True
    assert card["validation"]["status"] == "needs_manual_quote_check"
