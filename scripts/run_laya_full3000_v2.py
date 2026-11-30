"""Diagnose full3000 V1 probabilities and train/evaluate a class-weighted V2."""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import random
import statistics
import sys
import time
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_laya_full3000_v1 import (  # noqa: E402
    load_jsonl,
    sha256_file,
    spearman,
    write_json,
    write_jsonl,
)

V1_DIR = ROOT / "reports" / "laya_finetune" / "full3000"
FULL950_DIR = ROOT / "reports" / "laya_finetune" / "full950"
REPORT_DIR = ROOT / "reports" / "laya_finetune" / "full3000-unfreeze-v2"
RUNTIME_DIR = ROOT / "reports" / "laya_finetune" / "runtime"
CHECKPOINT_DIR = RUNTIME_DIR / "checkpoints" / "full3000-unfreeze-v2"
LOG_DIR = RUNTIME_DIR / "logs" / "full3000-unfreeze-v2"
VENV_DIR = RUNTIME_DIR / "venvs" / "full3000-unfreeze-v2"

BASE_REVISION = "814e3248ffd0f3498e61968341eb7ecf45c32446"
BASE_WEIGHTS_SHA256 = "9d628fd971b700382ac6f65920a86f149777b2e748e0c955fb3b19695aa8f204"
TRAIN_SHA256 = "116efe318f208fabfb61000da9b7ad412baf271e2b5069d74aba7146aa92aa45"
VAL_SHA256 = "003de2e389bff6a771bb42651c30580f1a456e9a4d00386ac295ef304c2d1dd3"
SEED = 42
EPOCHS = 4
MICRO_BATCH = 1
GRAD_ACCUM = 16
EVAL_BATCH = 2
ENCODER_LR = 2e-5
HEAD_LR = 1e-4
WARMUP_RATIO = 0.10
THRESHOLDS = (0.3, 0.4, 0.5, 0.6)
LOW_THRESHOLDS = (0.01, 0.03, 0.05, 0.10, 0.15, 0.20)
TOP_PERCENTILES = (0.01, 0.03, 0.05)
TASKS = ("risk_alert", "trend_direction", "evidence_score")
TRENDS = ("恶化", "持平", "改善")


def _path(value: str) -> Path:
    return Path(value).resolve()


def _laya_paths() -> tuple[Path, Path]:
    python = Path(os.environ.get("LAYA_V2_PYTHON", VENV_DIR / "Scripts" / "python.exe"))
    install = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FinResearch" / "laya"
    base = Path(os.environ.get("LAYA_MODEL_DIR", install / "models" / BASE_REVISION))
    if not python.is_file():
        raise FileNotFoundError(f"V2 Python not found: {python}")
    if sha256_file(base / "model.safetensors") != BASE_WEIGHTS_SHA256:
        raise ValueError("base model weights do not match the frozen revision")
    return python.resolve(), base.resolve()


def _runtime_env() -> dict[str, str]:
    cache = RUNTIME_DIR / "cache"
    temporary = RUNTIME_DIR / "temp"
    for folder in (cache, temporary, CHECKPOINT_DIR, LOG_DIR):
        folder.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update(
        {
            "HF_HOME": str(cache / "huggingface"),
            "HF_HUB_CACHE": str(cache / "huggingface" / "hub"),
            "HF_DATASETS_CACHE": str(cache / "huggingface" / "datasets"),
            "TORCH_HOME": str(cache / "torch"),
            "TRITON_CACHE_DIR": str(cache / "triton"),
            "XDG_CACHE_HOME": str(cache),
            "TEMP": str(temporary),
            "TMP": str(temporary),
            "TMPDIR": str(temporary),
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1",
        }
    )
    return env


def _is_readonly(path: Path) -> bool:
    return not bool(path.stat().st_mode & 0o200)


def _min_median_max(values: Sequence[float]) -> dict[str, float]:
    if not values:
        raise ValueError("cannot summarize an empty probability list")
    return {
        "min": float(min(values)),
        "median": float(statistics.median(values)),
        "max": float(max(values)),
    }


def average_ranks(values: Sequence[float]) -> list[float]:
    ordered = sorted(range(len(values)), key=lambda index: values[index])
    ranks = [0.0] * len(values)
    start = 0
    while start < len(ordered):
        end = start + 1
        while end < len(ordered) and values[ordered[end]] == values[ordered[start]]:
            end += 1
        rank = (start + 1 + end) / 2.0
        for index in ordered[start:end]:
            ranks[index] = rank
        start = end
    return ranks


def roc_auc(labels: Sequence[bool], probabilities: Sequence[float]) -> float | None:
    if len(labels) != len(probabilities):
        raise ValueError("ROC-AUC inputs must have equal length")
    positives = sum(labels)
    negatives = len(labels) - positives
    if positives == 0 or negatives == 0:
        return None
    ranks = average_ranks(probabilities)
    positive_rank_sum = sum(rank for rank, label in zip(ranks, labels) if label)
    return (positive_rank_sum - positives * (positives + 1) / 2.0) / (
        positives * negatives
    )


def average_precision(
    labels: Sequence[bool], probabilities: Sequence[float]
) -> float | None:
    """Threshold-grouped average precision with linear precision-recall interpolation."""
    if len(labels) != len(probabilities):
        raise ValueError("PR-AUC inputs must have equal length")
    positives = sum(labels)
    if positives == 0:
        return None
    ordered = sorted(zip(probabilities, labels), key=lambda item: item[0], reverse=True)
    true_positive = false_positive = 0
    previous_recall = 0.0
    area = 0.0
    start = 0
    while start < len(ordered):
        end = start + 1
        while end < len(ordered) and ordered[end][0] == ordered[start][0]:
            end += 1
        group = ordered[start:end]
        true_positive += sum(label for _, label in group)
        false_positive += sum(not label for _, label in group)
        recall = true_positive / positives
        precision = true_positive / (true_positive + false_positive)
        area += (recall - previous_recall) * precision
        previous_recall = recall
        start = end
    return area


def diagnose_v1() -> dict[str, Any]:
    rows = load_jsonl(V1_DIR / "v1_predictions.jsonl")
    if len(rows) != 600:
        raise ValueError("V1 prediction file does not contain 600 rows")
    labels = [bool(row["gold"]["risk_alert"]) for row in rows]
    probabilities = [float(row["predicted"]["risk_true_probability"]) for row in rows]
    positives = [p for p, label in zip(probabilities, labels) if label]
    negatives = [p for p, label in zip(probabilities, labels) if not label]
    auc = roc_auc(labels, probabilities)
    ap = average_precision(labels, probabilities)
    if auc is None:
        diagnosis = "undefined"
    elif auc < 0.55:
        diagnosis = "ranking_largely_failed"
    elif auc < 0.70:
        diagnosis = "weak_ranking_and_threshold_mismatch"
    else:
        diagnosis = "ranking_present_but_threshold_misaligned"
    result = {
        "schema": "laya-full3000-v1-risk-probability-diagnostic",
        "research_only": True,
        "source": str((V1_DIR / "v1_predictions.jsonl").resolve()),
        "source_sha256": sha256_file(V1_DIR / "v1_predictions.jsonl"),
        "count": len(rows),
        "positive": len(positives),
        "negative": len(negatives),
        "roc_auc": auc,
        "pr_auc": ap,
        "positive_probability": _min_median_max(positives),
        "negative_probability": _min_median_max(negatives),
        "threshold_0_5_positive_predictions": sum(p >= 0.5 for p in probabilities),
        "diagnosis": diagnosis,
    }
    write_json(REPORT_DIR / "v1_probability_diagnostic.json", result)
    lines = [
        "# V1 risk_alert 概率诊断",
        "",
        "只读检查 V1 已完成的 600 篇验证预测，不重新训练或修改验证集。",
        "",
        f"- ROC-AUC：`{auc:.6f}`",
        f"- PR-AUC：`{ap:.6f}`",
        f"- 正例 15 篇 min/median/max：`{positives and min(positives):.6f}` / "
        f"`{statistics.median(positives):.6f}` / `{max(positives):.6f}`",
        f"- 负例 585 篇 min/median/max：`{min(negatives):.6f}` / "
        f"`{statistics.median(negatives):.6f}` / `{max(negatives):.6f}`",
        f"- 0.5 阈值正预测：`{result['threshold_0_5_positive_predictions']}`",
        "",
        "判定：排序信号很弱，但并非完全没有排序；正例整体略高于负例，同时两组"
        "大幅重叠。全判负的直接原因是未校准的 0.5 阈值，但仅平移阈值无法解决"
        "低精度和重叠问题。",
        "",
    ]
    (REPORT_DIR / "v1_probability_diagnostic.md").write_text(
        "\n".join(lines), encoding="utf-8", newline="\n"
    )
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return result


def _class_key(task: str, expected: Any) -> str:
    if task == "risk_alert":
        return str(expected)
    if task == "trend_direction":
        value = str(expected)
        if value not in TRENDS:
            raise ValueError(f"unsupported trend target: {value}")
        return value
    if task == "evidence_score":
        return str(int(expected))
    raise ValueError(f"unsupported task: {task}")


def class_weight_spec(train_rows: list[dict[str, Any]]) -> dict[str, Any]:
    counts: dict[str, dict[str, int]] = {task: {} for task in TASKS}
    for row in train_rows:
        for task in TASKS:
            key = _class_key(task, row["expected"][task])
            counts[task][key] = counts[task].get(key, 0) + 1

    weights: dict[str, dict[str, float]] = {}
    for task in ("risk_alert", "trend_direction"):
        classes = counts[task]
        total = sum(classes.values())
        weights[task] = {
            key: total / (len(classes) * count) for key, count in classes.items()
        }
    weights["evidence_score"] = {key: 1.0 for key in counts["evidence_score"]}

    checks: dict[str, Any] = {}
    for task in TASKS:
        weighted_total = sum(
            counts[task][key] * weights[task][key] for key in counts[task]
        )
        checks[task] = {
            "source_count": sum(counts[task].values()),
            "weighted_total": weighted_total,
            "balanced": math.isclose(
                weighted_total, float(sum(counts[task].values())), rel_tol=1e-12
            )
            if task != "evidence_score"
            else all(value == 1.0 for value in weights[task].values()),
        }
    return {
        "schema": "laya-full3000-unfreeze-v2-class-weights",
        "method": "inverse-frequency; risk and trend task totals normalized to 2400",
        "counts": counts,
        "weights": weights,
        "checks": checks,
    }


def prepare() -> dict[str, Any]:
    train_path = V1_DIR / "train.jsonl"
    val_path = V1_DIR / "val_gold_600.jsonl"
    if sha256_file(train_path) != TRAIN_SHA256:
        raise ValueError("frozen 2400-row training file hash changed")
    if sha256_file(val_path) != VAL_SHA256:
        raise ValueError("frozen 600-row validation file hash changed")
    if not _is_readonly(val_path):
        raise ValueError("validation file is not read-only")
    split = json.loads((V1_DIR / "split_summary.json").read_text(encoding="utf-8"))
    if split["artifacts"]["train_sha256"] != TRAIN_SHA256:
        raise ValueError("split summary does not match frozen training hash")
    if split["artifacts"]["val_gold_600_sha256"] != VAL_SHA256:
        raise ValueError("split summary does not match frozen validation hash")

    train_rows = load_jsonl(train_path)
    weights = class_weight_spec(train_rows)
    if not all(check["balanced"] for check in weights["checks"].values()):
        raise ValueError("class-weight balancing check failed")
    config = {
        "schema": "laya-full3000-unfreeze-v2-config",
        "base_model": {
            "revision": BASE_REVISION,
            "weights_sha256": BASE_WEIGHTS_SHA256,
        },
        "data": {
            "train": str(train_path.resolve()),
            "train_sha256": TRAIN_SHA256,
            "train_rows": len(train_rows),
            "validation": str(val_path.resolve()),
            "validation_sha256": VAL_SHA256,
            "validation_rows": 600,
            "validation_readonly": True,
            "oversampling": False,
        },
        "training": {
            "epochs": EPOCHS,
            "micro_batch": MICRO_BATCH,
            "grad_accum": GRAD_ACCUM,
            "effective_batch": MICRO_BATCH * GRAD_ACCUM,
            "encoder_lr": ENCODER_LR,
            "head_lr": HEAD_LR,
            "encoder_frozen": False,
            "warmup_ratio": WARMUP_RATIO,
            "scheduler": "linear_warmup_then_cosine",
            "loss": "task_specific_class_weighted_cross_entropy",
            "optimizer": "Adafactor",
            "weight_decay": 0.01,
            "grad_clip": 1.0,
            "amp": "bf16",
            "gradient_checkpointing": True,
            "seed": SEED,
            "device": "cuda",
        },
        "checkpoint_selection": {
            "primary": "risk-aware composite across risk, trend and evidence",
            "score": "risk_pr_auc + trend_macro_f1 + max(evidence_spearman_rho, 0)",
            "tie_breakers": [
                "risk ROC-AUC",
                "risk F1 at 0.5",
                "higher epoch",
            ],
        },
    }
    write_json(REPORT_DIR / "v2_config.json", config)
    write_json(REPORT_DIR / "class_weights.json", weights)
    audit = {
        "base_weights_verified": True,
        "train_hash_verified": True,
        "validation_hash_verified": True,
        "validation_readonly_verified": True,
        "train_task_items_expected": len(train_rows) * len(TASKS),
        "validation_task_items_expected": 600 * len(TASKS),
    }
    write_json(REPORT_DIR / "source_audit.json", audit)
    result = {"config": config, "class_weights": weights}
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return result


def report_state(row: dict[str, Any]) -> str:
    title = str(row.get("title") or "").strip()
    excerpt = str(row.get("excerpt") or "").strip()
    points = row.get("policy_verify_signals") or []
    if isinstance(points, str):
        points = [points]
    policy_text = "；".join(point.strip() for point in points if point.strip()) or "无"
    return (
        f"报告标题：{title}\n核心摘要：{excerpt[:600]}\n参考政策验证点：{policy_text}"
    )


def _training_questions() -> dict[str, dict[str, Any]]:
    rows = load_jsonl(V1_DIR / "train.jsonl")
    questions = rows[0]["questions"]
    if set(questions) != set(TASKS):
        raise ValueError("training questions do not match the V2 task contract")
    return {task: questions[task] for task in TASKS}


def _validation_native_rows() -> list[dict[str, Any]]:
    questions = _training_questions()
    output = []
    for row in load_jsonl(V1_DIR / "val_gold_600.jsonl"):
        label = row["label"]
        output.append(
            {
                "report_id": row["report_id"],
                "state": report_state(row),
                "questions": questions,
                "expected": {
                    "risk_alert": ("true" if bool(label["risk_alert"]) else "false"),
                    "trend_direction": str(label["trend_direction"]),
                    "evidence_score": int(label["evidence_score"]) - 1,
                },
            }
        )
    if len(output) != 600:
        raise ValueError("native validation view does not contain 600 rows")
    return output


def _historical_native_rows() -> list[dict[str, Any]]:
    questions = _training_questions()
    labels = load_jsonl(V1_DIR / "labels.jsonl")
    if len(labels) != 3000:
        raise ValueError(f"expected 3000 historical labels, got {len(labels)}")
    identifiers = {str(row.get("report_id") or "") for row in labels}
    if "" in identifiers or len(identifiers) != len(labels):
        raise ValueError("historical labels have missing or duplicate report IDs")
    output = []
    for row in labels:
        published_at = str(row.get("published_at") or "")
        if not ("2023-01-01" <= published_at <= "2026-12-31"):
            raise ValueError(f"historical report is outside 2023-2026: {published_at}")
        label = row["label"]
        output.append(
            {
                "report_id": row["report_id"],
                "state": report_state(row),
                "questions": questions,
                "expected": {
                    "risk_alert": ("true" if bool(label["risk_alert"]) else "false"),
                    "trend_direction": str(label["trend_direction"]),
                    "evidence_score": int(label["evidence_score"]) - 1,
                },
            }
        )
    return output


def _class_weight_for(spec: dict[str, Any], task: str, expected: Any) -> float:
    key = _class_key(task, expected)
    return float(spec["weights"][task][key])


def _build_training_items(
    tok,
    rows: list[dict[str, Any]],
    weights: dict[str, Any],
    max_len: int,
    head_max_len: int,
):
    from laya.train import items_from_rows

    items = []
    skipped: dict[str, int] = {}
    for row in rows:
        native_row = {
            "state": row["state"],
            "questions": {task: row["questions"][task] for task in TASKS},
            "expected": {task: row["expected"][task] for task in TASKS},
        }
        row_items, row_skipped = items_from_rows(
            tok, [native_row], max_len, head_max_len, label_smoothing=0.0
        )
        for reason, count in row_skipped.items():
            skipped[reason] = skipped.get(reason, 0) + count
        if row_skipped or len(row_items) != len(TASKS):
            raise ValueError(
                f"training row {row.get('report_id')} yielded {len(row_items)} items "
                f"with skips {row_skipped}"
            )
        for task, item in zip(TASKS, row_items, strict=True):
            item["report_id"] = row["report_id"]
            item["task"] = task
            item["sample_weight"] = _class_weight_for(
                weights, task, row["expected"][task]
            )
            items.append(item)
    return items, skipped


def _build_validation_items(
    tok, rows: list[dict[str, Any]], max_len: int, head_max_len: int
):
    from laya.train import items_from_rows

    by_task: dict[str, list[dict[str, Any]]] = {}
    skipped: dict[str, int] = {}
    for task in TASKS:
        task_items = []
        for row in rows:
            single = {
                "state": row["state"],
                "questions": {task: row["questions"][task]},
                "expected": {task: row["expected"][task]},
            }
            items, item_skipped = items_from_rows(
                tok, [single], max_len, head_max_len, label_smoothing=0.0
            )
            for reason, count in item_skipped.items():
                skipped[reason] = skipped.get(reason, 0) + count
            if item_skipped or len(items) != 1:
                raise ValueError(
                    f"validation row {row['report_id']} task {task} was skipped: "
                    f"{item_skipped}"
                )
            item = items[0]
            item["report_id"] = row["report_id"]
            item["task"] = task
            task_items.append(item)
        by_task[task] = task_items
    return by_task, skipped


def _load_model_bundle(model_dir: Path | None = None):
    import torch
    from laya.train import load_checkpoint

    if model_dir is None:
        _, model_dir = _laya_paths()
    model_dir = Path(model_dir).resolve()
    model, tokenizer, config = load_checkpoint(str(model_dir))
    device = torch.device("cuda")
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable in the V2 interpreter")
    model.to(device)
    max_len = int(config.get("max_len", 1024))
    head_max_len = int(config.get("head_max_len", 256))
    return model, tokenizer, config, device, max_len, head_max_len


def _enable_full_finetune(model) -> None:
    for parameter in model.parameters():
        parameter.requires_grad_(True)
    if hasattr(model.encoder, "gradient_checkpointing_enable"):
        model.encoder.gradient_checkpointing_enable(
            gradient_checkpointing_kwargs={"use_reentrant": False}
        )
    model.head_checkpointing = True


def _optimizer(model):
    import torch

    encoder_parameters = [
        parameter
        for name, parameter in model.named_parameters()
        if name.startswith("encoder.") and parameter.requires_grad
    ]
    head_parameters = [
        parameter
        for name, parameter in model.named_parameters()
        if not name.startswith("encoder.") and parameter.requires_grad
    ]
    return torch.optim.Adafactor(
        [
            {"params": encoder_parameters, "lr": ENCODER_LR},
            {"params": head_parameters, "lr": HEAD_LR},
        ],
        beta2_decay=-0.8,
        eps=(None, 1e-3),
        d=1.0,
        weight_decay=0.01,
        foreach=False,
    )


def _scheduler(optimizer, train_items: int):
    import torch
    from laya.train import optimizer_updates

    total_updates = optimizer_updates(train_items, MICRO_BATCH, GRAD_ACCUM, EPOCHS)
    warmup_updates = max(1, math.ceil(total_updates * WARMUP_RATIO))
    cosine_updates = max(1, total_updates - warmup_updates)
    warmup = torch.optim.lr_scheduler.LinearLR(
        optimizer, start_factor=0.1, total_iters=warmup_updates
    )
    cosine = torch.optim.lr_scheduler.CosineAnnealingLR(
        optimizer, T_max=cosine_updates, eta_min=1e-6
    )
    return (
        torch.optim.lr_scheduler.SequentialLR(
            optimizer, schedulers=[warmup, cosine], milestones=[warmup_updates]
        ),
        total_updates,
        warmup_updates,
    )


def _weighted_ce(logits, batch, mask):
    import torch

    log_probabilities = torch.log_softmax(logits.masked_fill(~mask, -1e4), -1)
    target = batch["target"].to(logits.device)
    per_item = -(target * log_probabilities * mask).sum(-1)
    sample_weights = torch.tensor(
        [float(meta["sample_weight"]) for meta in batch["meta"]],
        dtype=per_item.dtype,
        device=per_item.device,
    )
    return (per_item * sample_weights).sum() / sample_weights.sum()


def _forward_v2(model, batch, device):
    import torch

    args = (
        batch["input_ids"].to(device),
        batch["attention_mask"].to(device),
        batch["marker_pos"].to(device),
        batch["marker_mask"].to(device),
        batch["qtype"].to(device),
    )
    with torch.autocast(device_type="cuda", dtype=torch.bfloat16):
        logits, _ = model(*args, detach_encoder=False)
    return logits.float()


def _encode_training_items(tokenizer, items, max_len, head_max_len):
    from laya.train import encode_item

    encoded = []
    for item in items:
        row = encode_item(tokenizer, item, max_len, head_max_len, parallel=False)
        for key in ("task", "report_id", "sample_weight"):
            row[key] = item[key]
        encoded.append(row)
    return encoded


def _evaluate_items(model, tokenizer, items_by_task, device, max_len, head_max_len):
    import numpy as np
    import torch
    from laya.train import calibration_records

    model.eval()
    predictions: dict[str, dict[str, Any]] = {}
    for task, items in items_by_task.items():
        records = calibration_records(
            model,
            tokenizer,
            items,
            device,
            max_len,
            head_max_len,
            batch_size=EVAL_BATCH,
            parallel=False,
        )
        for item, (_qtype, logits, _target, k) in zip(items, records, strict=True):
            probabilities = torch.softmax(
                torch.from_numpy(np.asarray(logits[:k], dtype=float)), dim=0
            ).numpy()
            identifier = str(item["report_id"])
            record = predictions.setdefault(identifier, {})
            if task == "risk_alert":
                record["risk_probabilities"] = {
                    "true": float(probabilities[0]),
                    "false": float(probabilities[1]),
                }
            elif task == "trend_direction":
                record["trend_probabilities"] = {
                    label: float(probabilities[index])
                    for index, label in enumerate(TRENDS)
                }
            elif task == "evidence_score":
                record["evidence_score_probabilities"] = [
                    float(value) for value in probabilities
                ]
    return predictions


def _prediction_rows(
    source_rows: list[dict[str, Any]], raw: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    original_ids = {
        row["report_id"] for row in load_jsonl(FULL950_DIR / "val_gold.jsonl")
    }
    output = []
    for source in source_rows:
        identifier = source["report_id"]
        prediction = raw[identifier]
        risk_probability = prediction["risk_probabilities"]["true"]
        trend_probabilities = prediction["trend_probabilities"]
        evidence_probabilities = prediction["evidence_score_probabilities"]
        predicted_trend = max(TRENDS, key=lambda label: trend_probabilities[label])
        evidence_raw = 1.0 + sum(
            index * probability
            for index, probability in enumerate(evidence_probabilities)
        )
        output.append(
            {
                "report_id": identifier,
                "title": source.get("title"),
                "published_at": source.get("published_at"),
                "sw_name": source.get("sw_name"),
                "sampling_group": source.get("sampling_group"),
                "is_original_val_gold_190": identifier in original_ids,
                "gold": source["label"],
                "predicted": {
                    "risk_alert": risk_probability >= 0.5,
                    "risk_true_probability": risk_probability,
                    "trend_direction": predicted_trend,
                    "trend_probabilities": trend_probabilities,
                    "evidence_raw_score": evidence_raw,
                    "evidence_score_probabilities": evidence_probabilities,
                },
            }
        )
    return output


def infer_historical() -> dict[str, Any]:
    source_path = V1_DIR / "labels.jsonl"
    source_rows = load_jsonl(source_path)
    source_sha256 = sha256_file(source_path)
    best = json.loads((REPORT_DIR / "best_checkpoint.json").read_text(encoding="utf-8"))
    checkpoint = Path(best["path"]).resolve()
    weights_path = checkpoint / "model.safetensors"
    if not weights_path.is_file():
        raise FileNotFoundError(f"best checkpoint weights are missing: {weights_path}")
    weights_sha256 = sha256_file(weights_path)
    if weights_sha256 != best["weights_sha256"]:
        raise ValueError("best checkpoint hash does not match best_checkpoint.json")

    output_dir = REPORT_DIR / "historical_market"
    task_dir = output_dir / "inference"
    task_dir.mkdir(parents=True, exist_ok=True)
    predictions_path = output_dir / "v2_all3000_predictions.jsonl"
    summary_path = output_dir / "inference_summary.json"
    if summary_path.is_file() and predictions_path.is_file():
        existing = json.loads(summary_path.read_text(encoding="utf-8"))
        if (
            existing.get("status") == "verified"
            and existing.get("count") == 3000
            and existing.get("source_sha256") == source_sha256
            and existing.get("model_weights_sha256") == weights_sha256
            and existing.get("prediction_sha256") == sha256_file(predictions_path)
        ):
            print(json.dumps(existing, ensure_ascii=False, allow_nan=False))
            return existing

    native_rows = _historical_native_rows()
    model, tokenizer, _base_config, device, max_len, head_max_len = _load_model_bundle(
        checkpoint
    )
    items_by_task, skipped = _build_validation_items(
        tokenizer, native_rows, max_len, head_max_len
    )
    if skipped or any(len(items) != 3000 for items in items_by_task.values()):
        raise ValueError(
            "historical item construction failed: "
            f"counts={[len(items) for items in items_by_task.values()]}, skipped={skipped}"
        )
    model.eval()
    expected_ids = [row["report_id"] for row in source_rows]
    task_files: dict[str, Path] = {}
    for task, items in items_by_task.items():
        target = task_dir / f"{task}.jsonl"
        existing_rows = load_jsonl(target) if target.is_file() else []
        if existing_rows and (
            len(existing_rows) != 3000
            or [row.get("report_id") for row in existing_rows] != expected_ids
        ):
            raise ValueError(f"incomplete historical inference shard: {target}")
        if existing_rows:
            task_files[task] = target
            print(f"reuse {task}: {len(existing_rows)}", flush=True)
            continue
        started = time.time()
        raw = _evaluate_items(
            model,
            tokenizer,
            {task: items},
            device,
            max_len,
            head_max_len,
        )
        records = []
        for identifier in expected_ids:
            record = raw.get(identifier)
            if record is None:
                raise ValueError(f"historical inference missed {task}/{identifier}")
            records.append({"report_id": identifier, **record})
        write_jsonl(target, records)
        task_files[task] = target
        print(
            f"complete {task}: {len(records)} rows in {time.time() - started:.1f}s",
            flush=True,
        )

    combined: dict[str, dict[str, Any]] = {}
    for path in task_files.values():
        for row in load_jsonl(path):
            identifier = row["report_id"]
            record = combined.setdefault(identifier, {})
            for key, value in row.items():
                if key != "report_id":
                    record[key] = value
    required = {
        "risk_probabilities",
        "trend_probabilities",
        "evidence_score_probabilities",
    }
    if set(combined) != set(expected_ids) or any(
        set(record) != required for record in combined.values()
    ):
        raise ValueError("combined historical inference is incomplete")

    predictions = _prediction_rows(source_rows, combined)
    write_jsonl(predictions_path, predictions)
    years: dict[str, int] = {}
    for row in predictions:
        year = str(row["published_at"])[:4]
        years[year] = years.get(year, 0) + 1
    summary = {
        "schema": "laya-full3000-unfreeze-v2-historical-inference",
        "status": "verified",
        "research_only": True,
        "model_epoch": best["epoch"],
        "model_dir": str(checkpoint),
        "model_weights_sha256": weights_sha256,
        "source_sha256": source_sha256,
        "prediction_sha256": sha256_file(predictions_path),
        "count": len(predictions),
        "years": years,
        "task_items": len(predictions) * len(TASKS),
        "skipped": {},
        "max_len": max_len,
        "head_max_len": head_max_len,
    }
    write_json(summary_path, summary)
    print(json.dumps(summary, ensure_ascii=False, allow_nan=False))
    return summary


def _threshold_risk(rows: Sequence[dict[str, Any]], threshold: float) -> dict[str, Any]:
    tp = fp = tn = fn = 0
    for row in rows:
        gold = bool(row["gold"]["risk_alert"])
        predicted = float(row["predicted"]["risk_true_probability"]) >= threshold
        if gold and predicted:
            tp += 1
        elif not gold and predicted:
            fp += 1
        elif not gold and not predicted:
            tn += 1
        else:
            fn += 1
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "threshold": threshold,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "false_positive_rate": fp / (fp + tn) if fp + tn else None,
        "predicted_positive": tp + fp,
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "all_predictions_negative": tp + fp == 0,
    }


def _top_fraction_cutoffs(
    rows: Sequence[dict[str, Any]], fractions: Sequence[float]
) -> list[dict[str, float | int]]:
    probabilities = sorted(
        (float(row["predicted"]["risk_true_probability"]) for row in rows),
        reverse=True,
    )
    if not probabilities:
        raise ValueError("cannot select top fractions from no predictions")
    output = []
    for fraction in fractions:
        if not 0 < fraction <= 1:
            raise ValueError(f"invalid top fraction: {fraction}")
        requested_count = max(1, math.ceil(len(probabilities) * fraction))
        output.append(
            {
                "fraction": fraction,
                "requested_count": requested_count,
                "cutoff": probabilities[requested_count - 1],
            }
        )
    return output


def scan_low_probability() -> dict[str, Any]:
    rows = load_jsonl(REPORT_DIR / "v2_predictions.jsonl")
    if len(rows) != 600:
        raise ValueError(f"expected 600 V2 predictions, got {len(rows)}")
    cross_year = [
        row for row in rows if row.get("sampling_group") == "cross_year_balance"
    ]
    if not cross_year:
        raise ValueError("V2 validation has no cross-year balance rows")

    fixed_rows = []
    for threshold in LOW_THRESHOLDS:
        fixed_rows.append(
            {
                "kind": "fixed_threshold",
                "threshold": threshold,
                "all_600": _threshold_risk(rows, threshold),
                "cross_year_balance": {
                    "count": len(cross_year),
                    **_threshold_risk(cross_year, threshold),
                },
            }
        )

    percentile_rows = []
    for cutoff in _top_fraction_cutoffs(rows, TOP_PERCENTILES):
        threshold = float(cutoff["cutoff"])
        percentile_rows.append(
            {
                "kind": "top_fraction",
                **cutoff,
                "threshold": threshold,
                "all_600": _threshold_risk(rows, threshold),
                "cross_year_balance": {
                    "count": len(cross_year),
                    **_threshold_risk(cross_year, threshold),
                },
            }
        )

    labels = [bool(row["gold"]["risk_alert"]) for row in rows]
    probabilities = [float(row["predicted"]["risk_true_probability"]) for row in rows]
    result = {
        "schema": "laya-full3000-unfreeze-v2-low-probability-scan",
        "status": "verified",
        "research_only": True,
        "source": str((REPORT_DIR / "v2_predictions.jsonl").resolve()),
        "source_sha256": sha256_file(REPORT_DIR / "v2_predictions.jsonl"),
        "count": len(rows),
        "positive": sum(labels),
        "negative": len(rows) - sum(labels),
        "roc_auc": roc_auc(labels, probabilities),
        "pr_auc": average_precision(labels, probabilities),
        "fixed_thresholds": fixed_rows,
        "top_fractions": percentile_rows,
        "tie_policy": (
            "predict risk_alert=true when probability >= cutoff; tied scores can "
            "make predicted_positive exceed requested_count"
        ),
    }
    write_json(REPORT_DIR / "low_probability_scan.json", result)

    lines = [
        "# Laya V2 低概率区间风险扫描",
        "",
        "只读复扫冻结的 600 篇验证预测；未重训，未修改训练集或验证集。",
        "",
        f"- 风险 ROC-AUC：`{result['roc_auc']:.6f}`",
        f"- 风险 PR-AUC：`{result['pr_auc']:.6f}`",
        f"- 正例 / 负例：`{result['positive']} / {result['negative']}`",
        "",
        "## 固定阈值",
        "",
        "| 阈值 | Precision | Recall | F1 | FPR | 正预测 | TP/FP/TN/FN | "
        "跨年组 Recall | 跨年组 FPR | 跨年组正预测 |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: |",
    ]
    for item in fixed_rows:
        risk = item["all_600"]
        cross = item["cross_year_balance"]
        lines.append(
            f"| {item['threshold']:.2f} | "
            f"{risk['precision'] * 100:.2f}% | {risk['recall'] * 100:.2f}% | "
            f"{risk['f1'] * 100:.2f}% | {risk['false_positive_rate'] * 100:.2f}% | "
            f"{risk['predicted_positive']} | "
            f"{risk['tp']}/{risk['fp']}/{risk['tn']}/{risk['fn']} | "
            f"{cross['recall'] * 100:.2f}% | "
            f"{cross['false_positive_rate'] * 100:.2f}% | "
            f"{cross['predicted_positive']} |"
        )
    lines.extend(
        [
            "",
            "## Top 分位",
            "",
            "| 分位 | 请求选中 | 概率切点 | 实际正预测 | Precision | Recall | "
            "F1 | FPR | TP/FP/TN/FN | 跨年组 Recall | 跨年组 FPR |",
            "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | "
            "---: | ---: |",
        ]
    )
    for item in percentile_rows:
        risk = item["all_600"]
        cross = item["cross_year_balance"]
        lines.append(
            f"| {item['fraction'] * 100:.0f}% | {item['requested_count']} | "
            f"{item['threshold']:.6f} | {risk['predicted_positive']} | "
            f"{risk['precision'] * 100:.2f}% | {risk['recall'] * 100:.2f}% | "
            f"{risk['f1'] * 100:.2f}% | {risk['false_positive_rate'] * 100:.2f}% | "
            f"{risk['tp']}/{risk['fp']}/{risk['tn']}/{risk['fn']} | "
            f"{cross['recall'] * 100:.2f}% | "
            f"{cross['false_positive_rate'] * 100:.2f}% |"
        )
    lines.extend(
        [
            "",
            "分位规则按连续概率降序选择；若切点存在并列，实际正预测数可超过请求选中数。",
            "该 600 篇已用于 V2 模型选择，不能把这里的阈值当作独立样本校准结果。",
            "",
        ]
    )
    (REPORT_DIR / "low_probability_scan.md").write_text(
        "\n".join(lines), encoding="utf-8", newline="\n"
    )
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return result


def _metrics(rows: Sequence[dict[str, Any]], threshold: float = 0.5) -> dict[str, Any]:
    labels = [bool(row["gold"]["risk_alert"]) for row in rows]
    probabilities = [float(row["predicted"]["risk_true_probability"]) for row in rows]
    confusion = {gold: {predicted: 0 for predicted in TRENDS} for gold in TRENDS}
    evidence_gold = []
    evidence_predicted = []
    for row in rows:
        gold_trend = str(row["gold"]["trend_direction"])
        predicted_trend = str(row["predicted"]["trend_direction"])
        confusion[gold_trend][predicted_trend] += 1
        evidence_gold.append(float(row["gold"]["evidence_score"]))
        evidence_predicted.append(float(row["predicted"]["evidence_raw_score"]))
    f1_by_class = {}
    for label in TRENDS:
        tp = confusion[label][label]
        fp = sum(confusion[gold][label] for gold in TRENDS if gold != label)
        fn = sum(
            confusion[label][predicted] for predicted in TRENDS if predicted != label
        )
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1_by_class[label] = (
            2 * precision * recall / (precision + recall) if precision + recall else 0.0
        )
    return {
        "count": len(rows),
        "risk_alert": {
            **_threshold_risk(rows, threshold),
            "roc_auc": roc_auc(labels, probabilities),
            "pr_auc": average_precision(labels, probabilities),
        },
        "trend_direction": {
            "macro_f1": sum(f1_by_class.values()) / len(TRENDS),
            "f1_by_class": f1_by_class,
            "confusion_matrix_rows_gold_columns_prediction": confusion,
        },
        "evidence_raw_score": {
            "spearman_rho": spearman(evidence_gold, evidence_predicted)
        },
    }


def _original_subset(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    subset = [row for row in rows if row["is_original_val_gold_190"]]
    if len(subset) != 190:
        raise ValueError("original validation subset is not 190 rows")
    return list(subset)


def _selection_score(metrics: dict[str, Any]) -> float:
    evidence = max(float(metrics["evidence_raw_score"]["spearman_rho"] or 0.0), 0.0)
    return (
        float(metrics["risk_alert"]["pr_auc"] or 0.0)
        + float(metrics["trend_direction"]["macro_f1"])
        + evidence
    )


def _save_checkpoint(model, tokenizer, base_config, epoch, metrics, items, updates):
    from laya.train import save_checkpoint

    target = CHECKPOINT_DIR / f"epoch-{epoch:02d}"
    if target.exists():
        raise FileExistsError(f"epoch checkpoint already exists: {target}")
    config = dict(base_config)
    config.update(
        {
            "max_len": int(base_config.get("max_len", 1024)),
            "head_max_len": int(base_config.get("head_max_len", 256)),
            "fine_tuned": True,
            "training": {
                **dict(base_config.get("training") or {}),
                "full3000_unfreeze_v2": {
                    "epoch": epoch,
                    "epochs": EPOCHS,
                    "encoder_lr": ENCODER_LR,
                    "head_lr": HEAD_LR,
                    "encoder_frozen": False,
                    "optimizer": "Adafactor",
                    "loss": "task_specific_class_weighted_cross_entropy",
                    "warmup_ratio": WARMUP_RATIO,
                    "scheduler": "linear_warmup_then_cosine",
                    "micro_batch": MICRO_BATCH,
                    "grad_accum": GRAD_ACCUM,
                    "train_items": items,
                    "optimizer_updates_total": updates,
                    "validation_metrics": metrics,
                },
            },
        }
    )
    save_checkpoint(model, tokenizer, config, str(target))
    return {
        "path": str(target.resolve()),
        "weights_sha256": sha256_file(target / "model.safetensors"),
    }


def evaluate_base() -> dict[str, Any]:
    prepare()

    model, tokenizer, _config, device, max_len, head_max_len = _load_model_bundle()
    val_rows = load_jsonl(V1_DIR / "val_gold_600.jsonl")
    native_rows = _validation_native_rows()
    eval_items, skipped = _build_validation_items(
        tokenizer, native_rows, max_len, head_max_len
    )
    if skipped:
        raise ValueError(f"base evaluation skipped items: {skipped}")
    raw = _evaluate_items(model, tokenizer, eval_items, device, max_len, head_max_len)
    predictions = _prediction_rows(val_rows, raw)
    write_jsonl(REPORT_DIR / "base_predictions_600.jsonl", predictions)
    metrics_a = _metrics(_original_subset(predictions))
    metrics_b = _metrics(predictions)
    write_json(REPORT_DIR / "base_metrics_A.json", metrics_a)
    write_json(REPORT_DIR / "base_metrics_B.json", metrics_b)
    result = {
        "checkpoint": str(_laya_paths()[1]),
        "weights_sha256": BASE_WEIGHTS_SHA256,
        "predictions": len(predictions),
        "metrics_A": metrics_a,
        "metrics_B": metrics_b,
    }
    write_json(REPORT_DIR / "base_evaluation.json", result)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return result


def smoke() -> dict[str, Any]:
    prepare()
    import torch
    from laya.train import collate_items

    model, tokenizer, _config, device, max_len, head_max_len = _load_model_bundle()
    _enable_full_finetune(model)
    model.to(device).train()
    train_rows = load_jsonl(V1_DIR / "train.jsonl")
    weights = json.loads(
        (REPORT_DIR / "class_weights.json").read_text(encoding="utf-8")
    )
    items, skipped = _build_training_items(
        tokenizer, train_rows, weights, max_len, head_max_len
    )
    if skipped or len(items) != len(train_rows) * len(TASKS):
        raise ValueError(
            f"V2 training item construction failed: items={len(items)}, skipped={skipped}"
        )
    optimizer = _optimizer(model)
    chunk = _encode_training_items(
        tokenizer, items[:MICRO_BATCH], max_len, head_max_len
    )
    batch = collate_items([chunk], tokenizer.pad_token_id)
    mask = batch["marker_mask"].to(device)

    optimizer.zero_grad(set_to_none=True)
    logits = _forward_v2(model, batch, device)
    loss = _weighted_ce(logits, batch, mask)
    loss.backward()
    encoder_grad_tensors = [
        parameter.grad
        for name, parameter in model.named_parameters()
        if name.startswith("encoder.") and parameter.grad is not None
    ]
    head_grad_tensors = [
        parameter.grad
        for name, parameter in model.named_parameters()
        if not name.startswith("encoder.") and parameter.grad is not None
    ]
    encoder_grad_abs_sum = sum(
        float(gradient.detach().float().abs().sum(dtype=torch.float64).cpu())
        for gradient in encoder_grad_tensors
    )
    head_grad_abs_sum = sum(
        float(gradient.detach().float().abs().sum(dtype=torch.float64).cpu())
        for gradient in head_grad_tensors
    )
    if encoder_grad_abs_sum <= 0 or head_grad_abs_sum <= 0:
        raise RuntimeError(
            "full fine-tuning smoke did not produce both encoder and head gradients"
        )
    torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
    optimizer.step()
    torch.cuda.synchronize()
    result = {
        "status": "verified",
        "torch": torch.__version__,
        "cuda": torch.version.cuda,
        "device": torch.cuda.get_device_name(0),
        "train_items": len(items),
        "skipped": skipped,
        "micro_batch": MICRO_BATCH,
        "loss": float(loss.detach().cpu()),
        "encoder_grad_tensors": len(encoder_grad_tensors),
        "head_grad_tensors": len(head_grad_tensors),
        "encoder_grad_abs_sum": encoder_grad_abs_sum,
        "head_grad_abs_sum": head_grad_abs_sum,
        "max_memory_allocated_mb": round(
            torch.cuda.max_memory_allocated() / 1024**2, 2
        ),
        "max_memory_reserved_mb": round(torch.cuda.max_memory_reserved() / 1024**2, 2),
        "train_sha256": TRAIN_SHA256,
        "validation_sha256": VAL_SHA256,
        "base_weights_sha256": BASE_WEIGHTS_SHA256,
    }
    write_json(REPORT_DIR / "checkpoint_selftest.json", result)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return result


def _run_epoch(
    model,
    tokenizer,
    items,
    optimizer,
    scheduler,
    device,
    max_len,
    head_max_len,
    epoch,
):
    import torch
    from laya.train import collate_items, optimizer_updates

    model.train()
    if hasattr(model.encoder, "gradient_checkpointing_enable"):
        model.encoder.train()
    model.head_checkpointing = True
    ordered = list(items)
    random.Random(SEED + epoch).shuffle(ordered)
    steps_per_epoch = math.ceil(len(ordered) / MICRO_BATCH)
    total_updates = optimizer_updates(len(ordered), MICRO_BATCH, GRAD_ACCUM, EPOCHS)
    step = optimizer_step = 0
    loss_sum = 0.0
    started = time.time()
    optimizer.zero_grad(set_to_none=True)
    for start in range(0, len(ordered), MICRO_BATCH):
        chunk_items = ordered[start : start + MICRO_BATCH]
        chunk = _encode_training_items(tokenizer, chunk_items, max_len, head_max_len)
        batch = collate_items([chunk], tokenizer.pad_token_id)
        mask = batch["marker_mask"].to(device)
        logits = _forward_v2(model, batch, device)
        loss = _weighted_ce(logits, batch, mask)
        if not torch.isfinite(loss):
            raise FloatingPointError(f"non-finite loss at epoch {epoch} step {step}")
        window_start = (step // GRAD_ACCUM) * GRAD_ACCUM
        window_size = min(GRAD_ACCUM, steps_per_epoch - window_start)
        (loss / window_size).backward()
        step += 1
        if step % GRAD_ACCUM == 0 or start + MICRO_BATCH >= len(ordered):
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad(set_to_none=True)
            optimizer_step += 1
            if (
                optimizer_step == 1
                or optimizer_step % 25 == 0
                or optimizer_step == total_updates
            ):
                lrs = [group["lr"] for group in optimizer.param_groups]
                print(
                    f"epoch {epoch}/{EPOCHS} update {optimizer_step}/{total_updates} "
                    f"loss {loss.item():.6f} encoder_lr {lrs[0]:.3e} head_lr {lrs[1]:.3e}",
                    flush=True,
                )
        loss_sum += loss.item()
    elapsed = time.time() - started
    return {
        "mean_loss": loss_sum / max(1, step),
        "microbatch_steps": step,
        "optimizer_updates": optimizer_step,
        "elapsed_seconds": elapsed,
        "peak_memory_allocated_mb": round(
            torch.cuda.max_memory_allocated() / 1024**2, 2
        ),
        "peak_memory_reserved_mb": round(torch.cuda.max_memory_reserved() / 1024**2, 2),
    }


def train() -> dict[str, Any]:
    prepare()
    smoke_path = REPORT_DIR / "checkpoint_selftest.json"
    if not smoke_path.is_file():
        raise FileNotFoundError("successful GPU smoke test is required before training")
    smoke_result = json.loads(smoke_path.read_text(encoding="utf-8"))
    if smoke_result.get("status") != "verified" or smoke_result.get("skipped"):
        raise ValueError("GPU smoke evidence is not clean")
    if any(CHECKPOINT_DIR.glob("epoch-*")):
        raise FileExistsError("V2 epoch checkpoints already exist")

    import torch

    torch.manual_seed(SEED)
    torch.cuda.manual_seed_all(SEED)
    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.allow_tf32 = True

    model, tokenizer, base_config, device, max_len, head_max_len = _load_model_bundle()
    _enable_full_finetune(model)
    model.to(device).train()
    weights = json.loads(
        (REPORT_DIR / "class_weights.json").read_text(encoding="utf-8")
    )
    train_rows = load_jsonl(V1_DIR / "train.jsonl")
    train_items, train_skipped = _build_training_items(
        tokenizer, train_rows, weights, max_len, head_max_len
    )
    if train_skipped or len(train_items) != 7200:
        raise ValueError(
            f"training item construction failed: items={len(train_items)}, "
            f"skipped={train_skipped}"
        )
    native_validation = _validation_native_rows()
    val_items, val_skipped = _build_validation_items(
        tokenizer, native_validation, max_len, head_max_len
    )
    if val_skipped or any(len(items) != 600 for items in val_items.values()):
        raise ValueError(f"validation item construction failed: {val_skipped}")
    item_summary = {
        "train_rows": len(train_rows),
        "train_task_items": len(train_items),
        "train_skipped": train_skipped,
        "validation_rows": len(native_validation),
        "validation_task_items": sum(len(items) for items in val_items.values()),
        "validation_skipped": val_skipped,
        "max_len": max_len,
        "head_max_len": head_max_len,
    }
    write_json(REPORT_DIR / "item_summary.json", item_summary)

    optimizer = _optimizer(model)
    scheduler, total_updates, warmup_updates = _scheduler(optimizer, len(train_items))
    epoch_results = []
    best = None
    for epoch in range(1, EPOCHS + 1):
        train_metrics = _run_epoch(
            model,
            tokenizer,
            train_items,
            optimizer,
            scheduler,
            device,
            max_len,
            head_max_len,
            epoch,
        )
        raw = _evaluate_items(
            model, tokenizer, val_items, device, max_len, head_max_len
        )
        predictions = _prediction_rows(load_jsonl(V1_DIR / "val_gold_600.jsonl"), raw)
        metrics = _metrics(predictions)
        selection_score = _selection_score(metrics)
        epoch_result = {
            "epoch": epoch,
            "train": train_metrics,
            "validation": metrics,
            "selection_score": selection_score,
        }
        write_jsonl(
            REPORT_DIR / "epoch_predictions" / f"epoch_{epoch:02d}.jsonl",
            predictions,
        )
        write_json(
            REPORT_DIR / "epoch_metrics" / f"epoch_{epoch:02d}.json",
            epoch_result,
        )
        checkpoint = _save_checkpoint(
            model,
            tokenizer,
            base_config,
            epoch,
            metrics,
            len(train_items),
            total_updates,
        )
        epoch_result["checkpoint"] = checkpoint
        write_json(
            REPORT_DIR / "epoch_metrics" / f"epoch_{epoch:02d}.json",
            epoch_result,
        )
        epoch_results.append(epoch_result)
        key = (
            selection_score,
            float(metrics["risk_alert"]["roc_auc"] or 0.0),
            float(metrics["risk_alert"]["f1"]),
            epoch,
        )
        if best is None or key > best[0]:
            best = (key, epoch_result, predictions)
        write_json(
            REPORT_DIR / "training_progress.json",
            {
                "completed_epochs": epoch,
                "epochs": EPOCHS,
                "results": epoch_results,
                "best_epoch_so_far": best[1]["epoch"],
            },
        )
        print(json.dumps(epoch_result, ensure_ascii=False, allow_nan=False), flush=True)

    assert best is not None
    best_result = best[1]
    write_jsonl(REPORT_DIR / "v2_predictions.jsonl", best[2])
    best_manifest = {
        "schema": "laya-full3000-unfreeze-v2-best-checkpoint",
        "epoch": best_result["epoch"],
        "path": best_result["checkpoint"]["path"],
        "weights_sha256": best_result["checkpoint"]["weights_sha256"],
        "selection_rule": (
            "maximize risk_pr_auc + trend_macro_f1 + max(evidence_spearman_rho, 0); "
            "tie-break ROC-AUC, risk F1 at 0.5, then higher epoch"
        ),
        "selection_score": best_result["selection_score"],
        "validation_metrics": best_result["validation"],
    }
    write_json(CHECKPOINT_DIR / "best.json", best_manifest)
    write_json(REPORT_DIR / "best_checkpoint.json", best_manifest)
    training_summary = {
        "schema": "laya-full3000-unfreeze-v2-training",
        "base_model": str(_laya_paths()[1]),
        "base_weights_sha256": BASE_WEIGHTS_SHA256,
        "train_sha256": TRAIN_SHA256,
        "validation_sha256": VAL_SHA256,
        "epochs": EPOCHS,
        "total_updates": total_updates,
        "warmup_updates": warmup_updates,
        "item_summary": item_summary,
        "class_weights": weights,
        "epoch_results": epoch_results,
        "best": best_manifest,
    }
    write_json(REPORT_DIR / "training_summary.json", training_summary)
    write_json(LOG_DIR / "full3000-unfreeze-v2.train-result.json", training_summary)
    print(json.dumps(training_summary, ensure_ascii=False, allow_nan=False))
    return training_summary


def _comparison_metric(value: float | None) -> str:
    return "N/A" if value is None else f"{float(value):.6f}"


def _comparison_pct(value: float | None) -> str:
    return "N/A" if value is None else f"{float(value) * 100:.2f}%"


def finalize() -> dict[str, Any]:
    base_rows = load_jsonl(REPORT_DIR / "base_predictions_600.jsonl")
    v1_rows = load_jsonl(V1_DIR / "v1_predictions.jsonl")
    v2_rows = load_jsonl(REPORT_DIR / "v2_predictions.jsonl")
    base_a = _metrics(_original_subset(base_rows))
    v1_a = _metrics(_original_subset(v1_rows))
    v2_a = _metrics(_original_subset(v2_rows))
    base_b = _metrics(base_rows)
    v1_b = _metrics(v1_rows)
    v2_b = _metrics(v2_rows)
    training = json.loads(
        (REPORT_DIR / "training_summary.json").read_text(encoding="utf-8")
    )
    comparison = {
        "A": {"baseline": base_a, "v1": v1_a, "v2": v2_a},
        "B": {"baseline": base_b, "v1": v1_b, "v2": v2_b},
    }
    write_json(REPORT_DIR / "metrics_comparison.json", comparison)

    threshold_rows = []
    cross_year = [
        row for row in v2_rows if row["sampling_group"] == "cross_year_balance"
    ]
    if not cross_year:
        raise ValueError("V2 validation has no cross-year balance rows")
    for threshold in THRESHOLDS:
        all_metrics = _threshold_risk(v2_rows, threshold)
        cross_metrics = _threshold_risk(cross_year, threshold)
        threshold_rows.append(
            {
                "threshold": threshold,
                "all_600": all_metrics,
                "cross_year_balance": {
                    "count": len(cross_year),
                    **cross_metrics,
                },
            }
        )
    write_json(REPORT_DIR / "threshold_sweep.json", threshold_rows)

    lines = [
        "# Laya full3000 V2 双口径验收与阈值扫描",
        "",
        "研究用途。V2 使用原版权重全量解冻、类别加权 CE、差分学习率、"
        "warmup+cosine 和 4 epochs；验证集未修改。",
        "",
        f"最佳综合 checkpoint：`epoch-{training['best']['epoch']:02d}`，"
        f"选择分数 `{training['best']['selection_score']:.6f}`。",
        "",
        "## 每轮验证",
        "",
        "| Epoch | Train mean loss | ROC-AUC | PR-AUC | F1@0.5 | "
        "Trend Macro-F1 | Evidence ρ | Composite |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for epoch in training["epoch_results"]:
        metrics = epoch["validation"]
        lines.append(
            f"| {epoch['epoch']} | {epoch['train']['mean_loss']:.6f} | "
            f"{metrics['risk_alert']['roc_auc']:.6f} | "
            f"{metrics['risk_alert']['pr_auc']:.6f} | "
            f"{metrics['risk_alert']['f1'] * 100:.2f}% | "
            f"{metrics['trend_direction']['macro_f1'] * 100:.2f}% | "
            f"{metrics['evidence_raw_score']['spearman_rho']:.6f} | "
            f"{epoch['selection_score']:.6f} |"
        )
    lines.extend(
        [
            "",
            "## 口径 A：原 190 篇",
            "",
            "| 指标 | 原版 | V1 | V2 |",
            "| --- | ---: | ---: | ---: |",
        ]
    )
    for label, getter, formatter in (
        (
            "risk Precision",
            lambda value: value["risk_alert"]["precision"],
            _comparison_pct,
        ),
        (
            "risk Recall",
            lambda value: value["risk_alert"]["recall"],
            _comparison_pct,
        ),
        ("risk F1", lambda value: value["risk_alert"]["f1"], _comparison_pct),
        (
            "risk FPR",
            lambda value: value["risk_alert"]["false_positive_rate"],
            _comparison_pct,
        ),
        (
            "risk ROC-AUC",
            lambda value: value["risk_alert"]["roc_auc"],
            _comparison_metric,
        ),
        (
            "risk PR-AUC",
            lambda value: value["risk_alert"]["pr_auc"],
            _comparison_metric,
        ),
        (
            "trend Macro-F1",
            lambda value: value["trend_direction"]["macro_f1"],
            _comparison_pct,
        ),
        (
            "evidence Spearman ρ",
            lambda value: value["evidence_raw_score"]["spearman_rho"],
            _comparison_metric,
        ),
    ):
        lines.append(
            f"| {label} | {formatter(getter(base_a))} | "
            f"{formatter(getter(v1_a))} | {formatter(getter(v2_a))} |"
        )
    lines.extend(
        [
            "",
            "## 口径 B：全量 600 篇",
            "",
            "| 指标 | 原版（同口径重评） | V1 | V2 |",
            "| --- | ---: | ---: | ---: |",
        ]
    )
    for label, getter, formatter in (
        (
            "risk Precision",
            lambda value: value["risk_alert"]["precision"],
            _comparison_pct,
        ),
        (
            "risk Recall",
            lambda value: value["risk_alert"]["recall"],
            _comparison_pct,
        ),
        ("risk F1", lambda value: value["risk_alert"]["f1"], _comparison_pct),
        (
            "risk FPR",
            lambda value: value["risk_alert"]["false_positive_rate"],
            _comparison_pct,
        ),
        (
            "risk ROC-AUC",
            lambda value: value["risk_alert"]["roc_auc"],
            _comparison_metric,
        ),
        (
            "risk PR-AUC",
            lambda value: value["risk_alert"]["pr_auc"],
            _comparison_metric,
        ),
        (
            "trend Macro-F1",
            lambda value: value["trend_direction"]["macro_f1"],
            _comparison_pct,
        ),
        (
            "evidence Spearman ρ",
            lambda value: value["evidence_raw_score"]["spearman_rho"],
            _comparison_metric,
        ),
    ):
        lines.append(
            f"| {label} | {formatter(getter(base_b))} | "
            f"{formatter(getter(v1_b))} | {formatter(getter(v2_b))} |"
        )
    lines.extend(
        [
            "",
            "## V2 风险阈值扫描",
            "",
            "| 阈值 | Precision | Recall | F1 | FPR | 正预测 | TP/FP/TN/FN | "
            "跨年组 FPR | 跨年组正预测 |",
            "| ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: |",
        ]
    )
    for item in threshold_rows:
        all_risk = item["all_600"]
        cross_risk = item["cross_year_balance"]
        lines.append(
            f"| {item['threshold']:.1f} | {_comparison_pct(all_risk['precision'])} | "
            f"{_comparison_pct(all_risk['recall'])} | "
            f"{_comparison_pct(all_risk['f1'])} | "
            f"{_comparison_pct(all_risk['false_positive_rate'])} | "
            f"{all_risk['predicted_positive']} | "
            f"{all_risk['tp']}/{all_risk['fp']}/{all_risk['tn']}/{all_risk['fn']} | "
            f"{_comparison_pct(cross_risk['false_positive_rate'])} | "
            f"{cross_risk['predicted_positive']} |"
        )
    lines.extend(
        [
            "",
            f"V2 风险排序在 600 篇上达到 ROC-AUC `{v2_b['risk_alert']['roc_auc']:.6f}`、"
            f"PR-AUC `{v2_b['risk_alert']['pr_auc']:.6f}`；相对 V1 明显恢复，"
            "但 0.5 阈值召回仍只有 "
            f"{v2_b['risk_alert']['recall'] * 100:.2f}%。",
            "0.3–0.6 扫描中全量 600 篇的最高 F1 出现在 0.6（"
            f"{threshold_rows[-1]['all_600']['f1'] * 100:.2f}%）；"
            "召回在所有列出阈值下均为 "
            f"{threshold_rows[0]['all_600']['recall'] * 100:.2f}%，说明仍有 13 个正例"
            "得分低于 0.3，排序改善不等于已校准为可部署分类器。",
            "跨年均衡组 201 篇在所有扫描阈值下 predicted_positive 均为 0、2 篇正例全部漏报；"
            "因此该组 FPR=0 是零正预测的退化值，不能解释为自然分布误报压力已解决。",
            "阈值是在同一验证集上扫描，只用于后续独立校准研究，不构成独立测试结果。",
            "",
        ]
    )
    (REPORT_DIR / "acceptance_report.md").write_text(
        "\n".join(lines), encoding="utf-8", newline="\n"
    )
    summary = {
        "schema": "laya-full3000-unfreeze-v2-acceptance",
        "status": "verified",
        "research_only": True,
        "metrics": comparison,
        "threshold_sweep": threshold_rows,
        "best_checkpoint": json.loads(
            (REPORT_DIR / "best_checkpoint.json").read_text(encoding="utf-8")
        ),
    }
    write_json(REPORT_DIR / "acceptance_summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, allow_nan=False))
    return summary


def verify() -> dict[str, Any]:
    train_sha = sha256_file(V1_DIR / "train.jsonl")
    val_path = V1_DIR / "val_gold_600.jsonl"
    val_sha = sha256_file(val_path)
    base_predictions = load_jsonl(REPORT_DIR / "base_predictions_600.jsonl")
    v2_predictions = load_jsonl(REPORT_DIR / "v2_predictions.jsonl")
    thresholds = json.loads(
        (REPORT_DIR / "threshold_sweep.json").read_text(encoding="utf-8")
    )
    training = json.loads(
        (REPORT_DIR / "training_summary.json").read_text(encoding="utf-8")
    )
    best = json.loads((REPORT_DIR / "best_checkpoint.json").read_text(encoding="utf-8"))
    expected_ids = {row["report_id"] for row in load_jsonl(val_path)}
    epoch_dirs = sorted(CHECKPOINT_DIR.glob("epoch-*"))
    checks = {
        "train_sha_unchanged": train_sha == TRAIN_SHA256,
        "validation_sha_unchanged": val_sha == VAL_SHA256,
        "validation_readonly": _is_readonly(val_path),
        "base_predictions_600": len(base_predictions) == 600,
        "v2_predictions_600": len(v2_predictions) == 600
        and {row["report_id"] for row in v2_predictions} == expected_ids,
        "four_epoch_checkpoints": len(epoch_dirs) == EPOCHS,
        "best_checkpoint_exists": Path(best["path"]).is_dir(),
        "best_hash_matches": sha256_file(Path(best["path"]) / "model.safetensors")
        == best["weights_sha256"],
        "no_oversampling": training["item_summary"]["train_rows"] == 2400
        and training["item_summary"]["train_task_items"] == 7200,
        "class_weights_balanced": all(
            check["balanced"] for check in training["class_weights"]["checks"].values()
        ),
        "thresholds_exact": [row["threshold"] for row in thresholds]
        == list(THRESHOLDS),
        "acceptance_exists": (REPORT_DIR / "acceptance_report.md").is_file(),
    }
    failed = [name for name, passed in checks.items() if not passed]
    result = {
        "schema": "laya-full3000-unfreeze-v2-verification",
        "status": "verified" if not failed else "in_progress",
        "passed": len(checks) - len(failed),
        "total": len(checks),
        "checks": checks,
        "failed": failed,
    }
    write_json(REPORT_DIR / "verification.json", result)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    if failed:
        raise SystemExit(1)
    return result


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "phase",
        choices=(
            "diagnose-v1",
            "prepare",
            "evaluate-base",
            "smoke",
            "train",
            "finalize",
            "low-scan",
            "infer-all",
            "verify",
        ),
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.phase in ("evaluate-base", "smoke", "train", "infer-all"):
        os.environ.update(_runtime_env())
    if args.phase == "diagnose-v1":
        diagnose_v1()
    elif args.phase == "prepare":
        prepare()
    elif args.phase == "evaluate-base":
        evaluate_base()
    elif args.phase == "smoke":
        smoke()
    elif args.phase == "train":
        train()
    elif args.phase == "finalize":
        finalize()
    elif args.phase == "low-scan":
        scan_low_probability()
    elif args.phase == "infer-all":
        infer_historical()
    elif args.phase == "verify":
        verify()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
