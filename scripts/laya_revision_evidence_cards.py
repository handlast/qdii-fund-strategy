"""Build grounded evidence cards for pre-selected earnings-forecast revisions."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PILOT_DIR = ROOT / "reports/laya_revision_aligned_pilot_v2"
PAIRS_PATH = PILOT_DIR / "pairs.jsonl"
VERIFICATION_PATH = PILOT_DIR / "document_verification.json"
OUT_DIR = ROOT / "reports/laya_revision_evidence_cards_v1"
LAYA_REVISION = "814e3248ffd0f3498e61968341eb7ecf45c32446"
LAYA_WEIGHTS = "9d628fd971b700382ac6f65920a86f149777b2e748e0c955fb3b19695aa8f204"
MAX_EVIDENCE_SPANS = 8

CHANGE_RELATION = {
    "type": "choice",
    "instructions": "判断新版原因相对旧版原因发生了什么文本变化。",
    "criteria": {
        "new_fact": "新增旧版没有的具体事实、事件、金额或机制。",
        "changed_explanation": "旧原因仍在，但新增了会改变理解的具体信息。",
        "rephrased": "只有措辞、格式或指标名称变化，没有新事实。",
        "removed_detail": "新版删除了旧版中的具体事实或解释。",
        "unclear": "无法稳定比较。",
    },
}

DRIVER_CLASS = {
    "type": "choice",
    "instructions": "只根据原因文本，判断本次文本变化最接近哪类驱动。",
    "criteria": {
        "operations": "收入、订单、销量、价格、成本、毛利、产能或交付。",
        "accounting": "会计政策、会计处理或列报口径。",
        "asset_loss": "减值、坏账、存货、商誉或资产损失。",
        "legal": "诉讼、仲裁、担保、处罚或赔偿。",
        "investment_financing": "投资、公允价值、汇率、融资、利息或补助。",
        "no_clear_driver": "没有可归类的具体变化。",
    },
}

EVIDENCE_QUESTION = {
    "type": "choice",
    "instructions": (
        "判断给出的待评原文片段是否具体支撑本次业绩预告修订。"
        "优先选择包含具体原因、事件、金额或机制，而不是泛化复述的片段。"
    ),
    "criteria": {
        "supportive": "片段具体支撑本次修订。",
        "not_supportive": "片段泛化、重复、无关或不足以支撑。",
    },
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def load_jsonl(path: Path) -> list[dict[str, object]]:
    if not path.is_file():
        raise FileNotFoundError(path)
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not rows:
        raise ValueError(f"no rows in {path}")
    return rows


def load_verification(
    path: Path = VERIFICATION_PATH,
) -> dict[str, dict[str, object]]:
    if not path.is_file():
        return {}
    report = json.loads(path.read_text(encoding="utf-8"))
    return {row["id"]: row for row in report["documents"]}


def evidence_spans(text: str, *, max_spans: int = MAX_EVIDENCE_SPANS) -> list[str]:
    if max_spans < 1:
        raise ValueError("max_spans must be positive")
    if not text.strip():
        return []
    boundaries = [match.end() for match in re.finditer(r"[。！？；;\n]+", text)]
    starts = [0, *boundaries]
    ends = [*boundaries, len(text)]
    spans = [
        (start, end)
        for start, end in zip(starts, ends, strict=True)
        if text[start:end].strip()
    ]
    if len(spans) > max_spans:
        grouped = []
        for index in range(max_spans):
            first = index * len(spans) // max_spans
            last = (index + 1) * len(spans) // max_spans
            grouped.append((spans[first][0], spans[last - 1][1]))
        spans = grouped
    return [text[start:end].strip() for start, end in spans]


def record_text(row: dict[str, object]) -> str:
    return (
        f"股票代码：{row['code']}\n"
        f"报告期：{row['period']}\n"
        f"旧预测：{row['old_forecast_text']}\n"
        f"新预测：{row['new_forecast_text']}\n"
        f"旧版原因：{row['old_reason']}\n"
        f"新版原因：{row['new_reason']}"
    )


def evidence_item_text(row: dict[str, object], role: str, span: str) -> str:
    side = "新版" if role == "new" else "旧版"
    return record_text(row) + f"\n\n待评{side}片段：\n{span}"


def build_inference_items(
    rows: list[dict[str, object]],
) -> tuple[list[dict[str, object]], dict[str, dict[str, list[str]]]]:
    items = []
    spans_by_id: dict[str, dict[str, list[str]]] = {}
    for row in rows:
        spans = {
            "new": evidence_spans(str(row["new_reason"])),
            "old": evidence_spans(str(row["old_reason"])),
        }
        spans_by_id[row["id"]] = spans
        for role, values in spans.items():
            for index, span in enumerate(values):
                items.append(
                    {
                        "key": f"quote::{row['id']}::{role}::{index}",
                        "text": evidence_item_text(row, role, span),
                        "questions": {"evidence_strength": EVIDENCE_QUESTION},
                        "max_len": 8192,
                    }
                )
        items.append(
            {
                "key": f"class::{row['id']}",
                "text": record_text(row),
                "questions": {
                    "change_relation": CHANGE_RELATION,
                    "driver_class": DRIVER_CLASS,
                },
                "max_len": 8192,
            }
        )
    return items, spans_by_id


def infer_cards(rows: list[dict[str, object]]) -> dict[str, object]:
    installed = Path(os.environ["LOCALAPPDATA"]) / "FinResearch/laya"
    items, spans_by_id = build_inference_items(rows)
    request = {
        "items": [
            {
                "text": item["text"],
                "questions": item["questions"],
                "max_len": item["max_len"],
            }
            for item in items
        ],
        "model_dir": str(installed / "models" / LAYA_REVISION),
        "weights_sha256": LAYA_WEIGHTS,
    }
    process = subprocess.run(
        [
            str(installed / ".venv/Scripts/python.exe"),
            "-I",
            "-B",
            "-X",
            "utf8",
            str(ROOT / "scripts/laya_predict.py"),
        ],
        input=json.dumps(request, ensure_ascii=False),
        capture_output=True,
        encoding="utf-8",
        check=True,
        timeout=300,
    )
    response = json.loads(process.stdout)
    if len(response["predictions"]) != len(items):
        raise ValueError("Laya card prediction count does not match candidates")
    predictions = {
        item["key"]: {
            "answers": prediction["answers"],
            "usage": prediction.get("usage", {}),
        }
        for item, prediction in zip(items, response["predictions"], strict=True)
    }
    return {
        "schema": "laya-revision-evidence-card-predictions-v1",
        "research_only": True,
        "model_revision": LAYA_REVISION,
        "weights_sha256": LAYA_WEIGHTS,
        "question_definitions": {
            "change_relation": CHANGE_RELATION,
            "driver_class": DRIVER_CLASS,
            "evidence_strength": EVIDENCE_QUESTION,
        },
        "evidence_spans": spans_by_id,
        "predictions": predictions,
    }


def _best_span(
    identifier: str,
    role: str,
    spans: list[str],
    predictions: dict[str, dict[str, object]],
) -> dict[str, object]:
    if not spans:
        return {
            "quote": None,
            "evidence_exact": False,
            "support_probability": None,
            "answer_confidence": None,
            "input_truncated": False,
        }
    scored = []
    truncated = False
    for index, span in enumerate(spans):
        prediction = predictions[f"quote::{identifier}::{role}::{index}"]
        answer = prediction["answers"]["evidence_strength"]
        probability = float(answer.get("probabilities", {}).get("supportive", 0.0))
        scored.append((probability, -index, span, answer))
        truncated = truncated or bool(prediction.get("usage", {}).get("truncated"))
    probability, _, quote, answer = max(scored)
    if quote not in spans:
        raise ValueError("selected evidence is not an exact source substring")
    return {
        "quote": quote,
        "evidence_exact": True,
        "support_probability": probability,
        "answer_confidence": answer.get("answer_confidence"),
        "probabilities": answer.get("probabilities", {}),
        "input_truncated": truncated,
    }


def assemble_card(
    row: dict[str, object],
    predictions: dict[str, dict[str, object]],
    spans: dict[str, list[str]],
    *,
    selection_rank: int,
) -> dict[str, object]:
    identifier = str(row["id"])
    new_evidence = _best_span(identifier, "new", spans["new"], predictions)
    old_evidence = _best_span(identifier, "old", spans["old"], predictions)
    classification = predictions[f"class::{identifier}"]
    answers = classification["answers"]
    quote_text = " ".join(
        value for value in (new_evidence["quote"], old_evidence["quote"]) if value
    )
    numbers = re.findall(
        r"\d[\d,.]*(?:%|个百分点|万元|亿元|元)?",
        quote_text,
    )
    truncated = bool(
        new_evidence["input_truncated"]
        or old_evidence["input_truncated"]
        or classification.get("usage", {}).get("truncated")
    )
    low_signal = any(
        value["support_probability"] is None
        or float(value["support_probability"]) < 0.5
        for value in (new_evidence, old_evidence)
    )
    return {
        "id": row["id"],
        "code": row["code"],
        "period": row["period"],
        "selection": {
            "rank": selection_rank,
            "method": "deterministic_simple_text_rule",
            "review_budget": None,
        },
        "forecast": {
            "old_date": row["old_date"],
            "new_date": row["new_date"],
            "old_forecast": row["old_forecast_text"],
            "new_forecast": row["new_forecast_text"],
            "growth_delta_pp": row["growth_delta_pp"],
        },
        "laya": {
            "change_relation_hint": answers["change_relation"]["choice"],
            "driver_class_hint": answers["driver_class"]["choice"],
            "new_evidence": new_evidence,
            "old_evidence": old_evidence,
            "numeric_anchors": numbers,
            "change_relation_confidence": answers["change_relation"].get(
                "answer_confidence"
            ),
            "driver_class_confidence": answers["driver_class"].get("answer_confidence"),
        },
        "validation": {
            "quotes_exact": (
                new_evidence["evidence_exact"] and old_evidence["evidence_exact"]
            ),
            "numeric_anchors_grounded": all(number in quote_text for number in numbers),
            "relevance_human_verified": False,
            "input_truncated": truncated,
            "low_evidence_signal": low_signal,
            "status": (
                "needs_manual_quote_check"
                if truncated or low_signal
                else "quote_grounded"
            ),
        },
    }


def _blockquote(value: str | None) -> str:
    if not value:
        return "> 无"
    return "\n".join(f"> {line}" for line in value.splitlines())


def write_outputs(
    cards: list[dict[str, object]],
    *,
    pairs_sha256: str,
    prediction_sha256: str,
) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    result = {
        "schema": "laya-revision-evidence-cards-v1",
        "research_only": True,
        "status": "retired_historical",
        "decision_role": "evidence_pointer_only",
        "queue_ordering_by_laya": False,
        "financial_decision_output": False,
        "human_review_required": True,
        "pairs_sha256": pairs_sha256,
        "prediction_sha256": prediction_sha256,
        "count": len(cards),
        "cards": cards,
    }
    (OUT_DIR / "cards.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    lines = [
        "# Laya 业绩预告修订证据卡",
        "",
        "历史研究。Laya 已于 2026-12-02 退出当前研究路线。"
        "本报告仅保留可复现证据。候选由确定性规则先选出；Laya 只负责从原文中指出候选片段，"
        "不能决定谁进入复核名单，也不能确认片段是否真正相关。"
        "所有引文均由程序回填并逐字校验；变化关系和驱动类别只是模型提示，不是结论。",
        "",
        "仅在历史复现时运行："
        "`python -B -X utf8 scripts/laya_revision_evidence_cards.py "
        "--historical-replay --limit 5`",
        "",
    ]
    for card in cards:
        lines.extend(
            [
                f"## {card['selection']['rank']}. {card['code']} / {card['period']}",
                "",
                f"- 修订日期：{card['forecast']['old_date']} → "
                f"{card['forecast']['new_date']}",
                f"- 预告增幅变化：{card['forecast']['growth_delta_pp']} 个百分点",
                f"- 变化关系提示：`{card['laya']['change_relation_hint']}`",
                f"- 驱动类别提示：`{card['laya']['driver_class_hint']}`",
                f"- 引文支持概率：新版 "
                f"`{card['laya']['new_evidence']['support_probability']}`；旧版 "
                f"`{card['laya']['old_evidence']['support_probability']}`",
                f"- 校验状态：`{card['validation']['status']}`",
                "",
                "**新版证据**",
                "",
                _blockquote(card["laya"]["new_evidence"]["quote"]),
                "",
                "**旧版对应证据**",
                "",
                _blockquote(card["laya"]["old_evidence"]["quote"]),
                "",
                f"**原文数字**：{', '.join(card['laya']['numeric_anchors']) or '无'}",
                "",
            ]
        )
        sources = card.get("sources") or {}
        if sources.get("old"):
            lines.append(
                f"- 旧公告：[{sources['old']['title']}]({sources['old']['url']})"
            )
        if sources.get("new"):
            lines.append(
                f"- 新公告：[{sources['new']['title']}]({sources['new']['url']})"
            )
        lines.append("")
    (OUT_DIR / "cards.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument(
        "--historical-replay",
        action="store_true",
        help="required acknowledgement before replaying this retired Laya workflow",
    )
    parser.add_argument(
        "--allow-unverified",
        action="store_true",
        help="also use candidates whose old and new announcement reasons were not both verified",
    )
    args = parser.parse_args()
    if not args.historical_replay:
        raise SystemExit(
            "Laya was retired on 2026-12-02; pass --historical-replay "
            "only for reproduction."
        )
    from scripts.laya_revision_aligned_pilot import (
        select_simple_review_candidates,
    )

    rows = load_jsonl(PAIRS_PATH)
    verification = load_verification()
    verified = {
        identifier
        for identifier, item in verification.items()
        if item.get("both_reasons_verified")
    }
    if verified and not args.allow_unverified:
        rows = [row for row in rows if row["id"] in verified]
    selected = select_simple_review_candidates(rows, limit=args.limit)
    if not selected:
        raise ValueError("no candidates available for evidence cards")
    predictions = infer_cards(selected)
    prediction_path = OUT_DIR / "predictions.json"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    prediction_path.write_text(
        json.dumps(predictions, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    cards = [
        assemble_card(
            row,
            predictions["predictions"],
            predictions["evidence_spans"][row["id"]],
            selection_rank=index,
        )
        for index, row in enumerate(selected, 1)
    ]
    for card in cards:
        card["selection"]["review_budget"] = args.limit
        documents = verification.get(card["id"], {})
        card["sources"] = {
            "old": documents.get("old_document"),
            "new": documents.get("new_document"),
        }
    write_outputs(
        cards,
        pairs_sha256=sha256_file(PAIRS_PATH),
        prediction_sha256=sha256_file(prediction_path),
    )
    print(
        json.dumps(
            {
                "cards": len(cards),
                "output": str((OUT_DIR / "cards.md").resolve()),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
