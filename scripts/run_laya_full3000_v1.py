"""Prepare, fine-tune and independently evaluate the full3000 Laya V1 model."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import stat
import subprocess
import sys
import tempfile
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
REPORT_DIR = ROOT / "reports" / "laya_finetune" / "full3000"
FULL950_DIR = ROOT / "reports" / "laya_finetune" / "full950"
RUNTIME_DIR = ROOT / "reports" / "laya_finetune" / "runtime"
CHECKPOINT_DIR = RUNTIME_DIR / "checkpoints" / "full3000-risk3x-v1"
LOG_DIR = RUNTIME_DIR / "logs"

SEED = 42
EXPECTED_TOTAL = 3000
EXPECTED_OLD = 950
EXPECTED_NEW = 2050
EXPECTED_TRAIN = 2400
EXPECTED_VAL = 600
NEW_VAL_SIZE = 410
TREND_LABELS = ("恶化", "持平", "改善")


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), 1
    ):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_number}: invalid JSON") from exc
        if not isinstance(row, dict):
            raise ValueError(f"{path}:{line_number}: row must be an object")
        rows.append(row)
    return rows


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        newline="\n",
        dir=path.parent,
        delete=False,
    ) as stream:
        stream.write(text)
        temporary = Path(stream.name)
    os.replace(temporary, path)


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        newline="\n",
        dir=path.parent,
        delete=False,
    ) as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
        temporary = Path(stream.name)
    os.replace(temporary, path)


def row_id(row: dict[str, Any]) -> str:
    value = str(row.get("report_id") or "").strip()
    if not value:
        raise ValueError("row is missing report_id")
    return value


def unique_by_id(rows: list[dict[str, Any]], label: str) -> dict[str, dict[str, Any]]:
    indexed = {row_id(row): row for row in rows}
    if len(indexed) != len(rows):
        raise ValueError(f"{label} contains duplicate report_id values")
    return indexed


def distribution(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    rows = list(rows)
    risk = {"false": 0, "true": 0}
    trend = {label: 0 for label in TREND_LABELS}
    evidence = {str(score): 0 for score in range(1, 6)}
    joint = {
        "false": {label: 0 for label in TREND_LABELS},
        "true": {label: 0 for label in TREND_LABELS},
    }
    for row in rows:
        label = row["label"]
        risk_key = "true" if bool(label["risk_alert"]) else "false"
        trend_key = str(label["trend_direction"])
        evidence_key = str(int(label["evidence_score"]))
        if trend_key not in trend or evidence_key not in evidence:
            raise ValueError(f"unsupported label in {row_id(row)}")
        risk[risk_key] += 1
        trend[trend_key] += 1
        evidence[evidence_key] += 1
        joint[risk_key][trend_key] += 1
    return {
        "count": len(rows),
        "risk_alert": risk,
        "trend_direction": trend,
        "joint": joint,
        "evidence_score": evidence,
    }


def stratified_new_split(
    rows: list[dict[str, Any]], val_size: int = NEW_VAL_SIZE, seed: int = SEED
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (validation, training, quota rows) using exact largest-remainder quotas."""
    if not 0 < val_size < len(rows):
        raise ValueError("validation size must be between zero and the row count")

    strata: dict[tuple[bool, str], list[dict[str, Any]]] = {}
    for row in rows:
        label = row["label"]
        trend = str(label["trend_direction"])
        if trend not in TREND_LABELS:
            raise ValueError(f"unsupported trend in {row_id(row)}: {trend}")
        key = (bool(label["risk_alert"]), trend)
        strata.setdefault(key, []).append(row)

    raw_quotas = {
        key: len(stratum) * val_size / len(rows) for key, stratum in strata.items()
    }
    quotas = {key: math.floor(value) for key, value in raw_quotas.items()}
    remaining = val_size - sum(quotas.values())
    ranked = sorted(
        strata,
        key=lambda key: (
            -(raw_quotas[key] - quotas[key]),
            "true" if key[0] else "false",
            TREND_LABELS.index(key[1]),
        ),
    )
    for key in ranked[:remaining]:
        quotas[key] += 1

    selected_ids: set[str] = set()
    quota_rows: list[dict[str, Any]] = []
    for key in sorted(
        strata, key=lambda item: (not item[0], TREND_LABELS.index(item[1]))
    ):
        stratum = sorted(strata[key], key=row_id)
        random.Random(f"full3000:{seed}:{key[0]!s}:{key[1]}").shuffle(stratum)
        selected = stratum[: quotas[key]]
        selected_ids.update(row_id(row) for row in selected)
        quota_rows.append(
            {
                "risk_alert": key[0],
                "trend_direction": key[1],
                "source_count": len(strata[key]),
                "validation_count": quotas[key],
                "training_count": len(strata[key]) - quotas[key],
                "exact_raw_quota": raw_quotas[key],
            }
        )

    if len(selected_ids) != val_size:
        raise AssertionError("stratified validation selection has the wrong size")
    validation = [row for row in rows if row_id(row) in selected_ids]
    training = [row for row in rows if row_id(row) not in selected_ids]
    return validation, training, quota_rows


def report_state(row: dict[str, Any]) -> str:
    from scripts import research_laya

    wrapped = json.dumps({"items": [row]}, ensure_ascii=False)
    items = list(research_laya.input_rows("report-audit", wrapped, ROOT))
    if len(items) != 1:
        raise ValueError(f"could not build exactly one model input for {row_id(row)}")
    return items[0][1]


def training_row(row: dict[str, Any]) -> dict[str, Any]:
    from scripts import research_laya

    label = row["label"]
    questions = {
        key: value
        for key, value in research_laya.QUESTIONS["report-audit"].items()
        if key != "hit_policy_signal"
    }
    return {
        "report_id": row_id(row),
        "state": report_state(row),
        "questions": questions,
        "expected": {
            "risk_alert": "true" if bool(label["risk_alert"]) else "false",
            "trend_direction": str(label["trend_direction"]),
            # Teacher scores are 1-5; Laya's native score head is 0-4.
            "evidence_score": int(label["evidence_score"]) - 1,
        },
    }


def oversample_risk(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    positives = [row for row in rows if row["expected"]["risk_alert"] == "true"]
    output = list(rows)
    for row in positives:
        risk_only = {
            **row,
            "questions": {"risk_alert": row["questions"]["risk_alert"]},
            "expected": {"risk_alert": "true"},
        }
        output.extend((dict(risk_only), dict(risk_only)))
    return output, len(positives)


def normalized_state(value: str) -> str:
    return " ".join(value.split())


def _unlock_readonly(path: Path) -> None:
    if path.exists():
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)


def prepare(force: bool = False) -> dict[str, Any]:
    labels_path = REPORT_DIR / "labels.jsonl"
    old_labels_path = FULL950_DIR / "labels.jsonl"
    old_train_path = FULL950_DIR / "train.jsonl"
    old_val_path = FULL950_DIR / "val_gold.jsonl"
    train_path = REPORT_DIR / "train.jsonl"
    val_path = REPORT_DIR / "val_gold_600.jsonl"
    risk_path = REPORT_DIR / "train_risk_3x.jsonl"
    summary_path = REPORT_DIR / "split_summary.json"

    labels = load_jsonl(labels_path)
    labels_index = unique_by_id(labels, "full3000 labels")
    old_labels = load_jsonl(old_labels_path)
    old_index = unique_by_id(old_labels, "full950 labels")
    old_train = load_jsonl(old_train_path)
    old_train_index = unique_by_id(old_train, "full950 train")
    old_val = load_jsonl(old_val_path)
    old_val_index = unique_by_id(old_val, "full950 validation")

    if len(labels) != EXPECTED_TOTAL or len(old_labels) != EXPECTED_OLD:
        raise ValueError("source row counts do not match the confirmed corpus")
    if (
        len(old_train) != 760
        or len(old_train_index) + len(old_val_index) != EXPECTED_OLD
    ):
        raise ValueError("full950 split sizes are inconsistent")
    if set(old_train_index) & set(old_val_index):
        raise ValueError("full950 train and validation IDs overlap")
    if set(old_index) != set(old_train_index) | set(old_val_index):
        raise ValueError("full950 source is not exactly train plus validation")
    if not set(old_index) <= set(labels_index):
        raise ValueError("full3000 is missing full950 report IDs")
    for identifier, source in old_index.items():
        if canonical(source) != canonical(labels_index[identifier]):
            raise ValueError(
                f"full3000 changed the confirmed full950 row: {identifier}"
            )
    for identifier in old_train_index:
        if old_train_index[identifier].get("report_id") != identifier:
            raise ValueError(f"full950 train ID mismatch: {identifier}")

    new_ids = set(labels_index) - set(old_index)
    if len(new_ids) != EXPECTED_NEW:
        raise ValueError(f"expected {EXPECTED_NEW} new rows, found {len(new_ids)}")
    new_rows = [
        labels_index[identifier] for identifier in labels_index if identifier in new_ids
    ]
    new_val, new_train, quota_rows = stratified_new_split(new_rows)

    val_labels = list(old_val) + new_val
    train_source_rows = [labels_index[row_id(row)] for row in old_train] + new_train
    if len(train_source_rows) != EXPECTED_TRAIN or len(val_labels) != EXPECTED_VAL:
        raise ValueError("merged split sizes are incorrect")
    if len(new_val) != NEW_VAL_SIZE or len(new_train) != EXPECTED_NEW - NEW_VAL_SIZE:
        raise ValueError("new-data stratified split sizes are incorrect")

    train_ids = {row_id(row) for row in train_source_rows}
    val_ids = {row_id(row) for row in val_labels}
    if train_ids & val_ids:
        raise ValueError("train and validation IDs overlap")
    if train_ids | val_ids != set(labels_index):
        raise ValueError("train and validation do not cover the full3000 corpus")
    if not set(old_val_index) <= val_ids:
        raise ValueError(
            "the original 190-row frozen validation set was not fully retained"
        )

    train_rows = list(old_train) + [training_row(row) for row in new_train]
    for old_row in old_train:
        rebuilt = training_row(labels_index[row_id(old_row)])
        if canonical(old_row) != canonical(rebuilt):
            raise ValueError(
                f"full950 training row cannot be reproduced from frozen labels: "
                f"{row_id(old_row)}"
            )
    normalized_train = {normalized_state(row["state"]) for row in train_rows}
    normalized_val = {normalized_state(report_state(row)) for row in val_labels}
    body_overlap = len(normalized_train & normalized_val)
    if body_overlap:
        raise ValueError(
            f"normalized model inputs overlap across split: {body_overlap}"
        )

    oversampled, risk_positive = oversample_risk(train_rows)
    if len(oversampled) != EXPECTED_TRAIN + 2 * risk_positive:
        raise ValueError("risk-only oversampling produced an unexpected row count")

    targets = (train_path, val_path, risk_path, summary_path)
    if any(path.exists() for path in targets) and not force:
        raise FileExistsError(
            "full3000 V1 split outputs already exist; pass --force to replace"
        )
    if force:
        for path in targets:
            _unlock_readonly(path)
    write_jsonl(train_path, train_rows)
    write_jsonl(risk_path, oversampled)
    write_jsonl(val_path, val_labels)
    os.chmod(val_path, stat.S_IREAD)

    summary = {
        "schema": "laya-full3000-risk3x-v1-split",
        "seed": SEED,
        "strata": ["risk_alert", "trend_direction"],
        "source": {
            "labels": str(labels_path.resolve()),
            "labels_sha256": sha256_file(labels_path),
            "full950_labels_sha256": sha256_file(old_labels_path),
            "full950_train_sha256": sha256_file(old_train_path),
            "full950_val_sha256": sha256_file(old_val_path),
        },
        "counts": {
            "full3000": len(labels),
            "old_950": len(old_labels),
            "new_2050": len(new_rows),
            "new_train_1640": len(new_train),
            "new_validation_410": len(new_val),
            "train_2400": len(train_source_rows),
            "validation_600": len(val_labels),
        },
        "new_data_stratum_quotas": quota_rows,
        "train": distribution(train_source_rows),
        "validation": distribution(val_labels),
        "oversampling": {
            "strategy": "two extra risk-only tasks for every risk_alert=true training row",
            "base_rows": len(train_rows),
            "risk_positive_rows": risk_positive,
            "added_risk_only_rows": 2 * risk_positive,
            "output_rows": len(oversampled),
            "risk_task_count": EXPECTED_TRAIN + 2 * risk_positive,
            "trend_task_count": EXPECTED_TRAIN,
            "evidence_task_count": EXPECTED_TRAIN,
        },
        "checks": {
            "id_overlap": 0,
            "normalized_model_input_overlap": body_overlap,
            "original_190_retained": True,
            "full950_rows_unchanged_in_full3000": True,
            "train_plus_validation_cover_full3000": True,
        },
        "artifacts": {
            "train": str(train_path.resolve()),
            "train_risk_3x": str(risk_path.resolve()),
            "val_gold_600": str(val_path.resolve()),
            "train_sha256": sha256_file(train_path),
            "train_risk_3x_sha256": sha256_file(risk_path),
            "val_gold_600_sha256": sha256_file(val_path),
        },
        "val_gold_600_readonly": not bool(os.stat(val_path).st_mode & stat.S_IWRITE),
    }
    write_json(summary_path, summary)
    write_json(
        REPORT_DIR / "source_audit.json",
        {
            "full950_validation_sha256": sha256_file(old_val_path),
            "full3000_labels_sha256": sha256_file(labels_path),
            "full950_label_rows_checked": len(old_labels),
            "full950_rows_unchanged_by_id": True,
            "original_validation_ids": len(old_val),
            "new_ids": len(new_rows),
            "id_overlap": len(train_ids & val_ids),
            "normalized_model_input_overlap": body_overlap,
        },
    )
    return summary


def laya_paths() -> tuple[Path, Path]:
    install = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FinResearch" / "laya"
    python = Path(
        os.environ.get("LAYA_PYTHON", install / ".venv" / "Scripts" / "python.exe")
    )
    base = Path(
        os.environ.get(
            "LAYA_MODEL_DIR",
            install / "models" / "814e3248ffd0f3498e61968341eb7ecf45c32446",
        )
    )
    if not python.is_file():
        raise FileNotFoundError(f"Laya interpreter not found: {python}")
    if not (base / "model.safetensors").is_file():
        raise FileNotFoundError(f"Laya base checkpoint not found: {base}")
    return python.resolve(), base.resolve()


def laya_environment() -> dict[str, str]:
    cache = RUNTIME_DIR / "cache"
    temporary = RUNTIME_DIR / "temp"
    for folder in (cache, temporary, CHECKPOINT_DIR.parent, LOG_DIR):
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


def train_config() -> Any:
    from laya.train import TrainConfig

    return TrainConfig(
        epochs=2,
        micro_batch=2,
        grad_accum=8,
        loss="soft-ce",
        freeze_encoder=True,
        seed=SEED,
        calib_max=0,
    )


def dry_run() -> dict[str, Any]:
    from dataclasses import asdict

    from laya.train import dry_run as run_dry_run

    _, base = laya_paths()
    data = REPORT_DIR / "train_risk_3x.jsonl"
    config = train_config()
    result = run_dry_run(str(data), str(base), config=config)
    if result["skipped"]:
        raise ValueError(f"dry-run skipped tasks: {result['skipped']}")
    result = {
        **result,
        "config": asdict(config),
        "device": "cpu",
        "base_model": str(base),
        "base_model_sha256": sha256_file(base / "model.safetensors"),
        "data_sha256": sha256_file(data),
    }
    output = LOG_DIR / "full3000_train_dry_run.json"
    write_json(output, result)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return result


def train() -> dict[str, Any]:
    from dataclasses import asdict

    import torch
    from laya.train import finetune

    python, base = laya_paths()
    del python
    if CHECKPOINT_DIR.exists() and any(CHECKPOINT_DIR.iterdir()):
        raise FileExistsError(f"checkpoint output already exists: {CHECKPOINT_DIR}")
    dry_run_path = LOG_DIR / "full3000_train_dry_run.json"
    if not dry_run_path.is_file():
        raise FileNotFoundError(
            "successful dry-run evidence is required before training"
        )
    dry = json.loads(dry_run_path.read_text(encoding="utf-8"))
    if dry.get("skipped"):
        raise ValueError("dry-run evidence contains skipped tasks")
    data = REPORT_DIR / "train_risk_3x.jsonl"
    if sha256_file(data) != dry["data_sha256"]:
        raise ValueError("risk oversampling data changed after dry-run")
    if sha256_file(base / "model.safetensors") != dry["base_model_sha256"]:
        raise ValueError("base weights changed after dry-run")

    torch.set_num_threads(4)
    config = train_config()
    result = finetune(
        str(data), str(base), str(CHECKPOINT_DIR), config=config, device="cpu"
    )
    if result["skipped"]:
        raise ValueError(f"training skipped tasks: {result['skipped']}")
    summary = {
        "schema": "laya-full3000-risk3x-v1-training",
        "status": "verified",
        "base_model": str(base),
        "base_model_sha256": sha256_file(base / "model.safetensors"),
        "data": str(data.resolve()),
        "data_sha256": sha256_file(data),
        "config": asdict(config),
        "device": "cpu",
        "checkpoint": str(CHECKPOINT_DIR.resolve()),
        "checkpoint_weights_sha256": sha256_file(CHECKPOINT_DIR / "model.safetensors"),
        "train_items": result["train_items"],
        "calibration_items": result["calibration_items"],
        "epoch_loss": result["epoch_loss"],
        "skipped": result["skipped"],
        "temperature": result["temperature"],
        "torch_version": torch.__version__,
    }
    write_json(REPORT_DIR / "training_summary.json", summary)
    write_json(LOG_DIR / "full3000_train_result.json", summary)
    print(json.dumps(summary, ensure_ascii=False, allow_nan=False))
    return summary


def average_ranks(values: list[float]) -> list[float]:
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


def spearman(gold: list[float], predicted: list[float]) -> float | None:
    if len(gold) != len(predicted) or not gold:
        raise ValueError("Spearman inputs must be non-empty and equally sized")
    gold_rank = average_ranks(gold)
    predicted_rank = average_ranks(predicted)
    gold_mean = sum(gold_rank) / len(gold_rank)
    predicted_mean = sum(predicted_rank) / len(predicted_rank)
    numerator = sum(
        (gold_value - gold_mean) * (predicted_value - predicted_mean)
        for gold_value, predicted_value in zip(gold_rank, predicted_rank, strict=True)
    )
    gold_ss = sum((value - gold_mean) ** 2 for value in gold_rank)
    predicted_ss = sum((value - predicted_mean) ** 2 for value in predicted_rank)
    denominator = math.sqrt(gold_ss * predicted_ss)
    return None if denominator == 0 else numerator / denominator


def metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        raise ValueError("cannot compute metrics for an empty row set")
    tp = fp = tn = fn = 0
    confusion = {
        gold: {predicted: 0 for predicted in TREND_LABELS} for gold in TREND_LABELS
    }
    gold_evidence: list[float] = []
    predicted_evidence: list[float] = []
    for row in rows:
        gold = row["gold"]
        predicted = row["predicted"]
        gold_risk = bool(gold["risk_alert"])
        predicted_risk = bool(predicted["risk_alert"])
        if gold_risk and predicted_risk:
            tp += 1
        elif not gold_risk and predicted_risk:
            fp += 1
        elif not gold_risk and not predicted_risk:
            tn += 1
        else:
            fn += 1
        gold_trend = str(gold["trend_direction"])
        predicted_trend = str(predicted["trend_direction"])
        confusion[gold_trend][predicted_trend] += 1
        gold_evidence.append(float(gold["evidence_score"]))
        predicted_evidence.append(float(predicted["evidence_raw_score"]))

    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2.0 * precision * recall / (precision + recall) if precision + recall else 0.0
    false_positive_rate = fp / (fp + tn) if fp + tn else None
    f1_by_class: dict[str, float] = {}
    for label in TREND_LABELS:
        label_tp = confusion[label][label]
        label_fp = sum(confusion[gold][label] for gold in TREND_LABELS if gold != label)
        label_fn = sum(
            confusion[label][predicted]
            for predicted in TREND_LABELS
            if predicted != label
        )
        class_precision = (
            label_tp / (label_tp + label_fp) if label_tp + label_fp else 0.0
        )
        class_recall = label_tp / (label_tp + label_fn) if label_tp + label_fn else 0.0
        f1_by_class[label] = (
            2.0 * class_precision * class_recall / (class_precision + class_recall)
            if class_precision + class_recall
            else 0.0
        )
    return {
        "count": len(rows),
        "risk_alert": {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "false_positive_rate": false_positive_rate,
            "predicted_positive": tp + fp,
            "predicted_negative": tn + fn,
            "all_predictions_negative": tp + fp == 0,
            "tp": tp,
            "fp": fp,
            "tn": tn,
            "fn": fn,
        },
        "trend_direction": {
            "macro_f1": sum(f1_by_class.values()) / len(TREND_LABELS),
            "f1_by_class": f1_by_class,
            "confusion_matrix_rows_gold_columns_prediction": confusion,
        },
        "evidence_raw_score": {
            "spearman_rho": spearman(gold_evidence, predicted_evidence)
        },
    }


def _laya_prediction_rows(
    val_rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    from scripts import research_laya

    wrapped = json.dumps({"items": val_rows}, ensure_ascii=False)
    inputs = list(research_laya.input_rows("report-audit", wrapped, ROOT))
    if len(inputs) != len(val_rows):
        raise ValueError("model input construction did not cover every validation row")
    questions = dict(research_laya.QUESTIONS["report-audit"])
    python, _ = laya_paths()
    weight_path = CHECKPOINT_DIR / "model.safetensors"
    request = {
        "texts": [text for _, text, _ in inputs],
        "questions": questions,
        "model_dir": str(CHECKPOINT_DIR.resolve()),
        "weights_sha256": sha256_file(weight_path),
    }
    process = subprocess.run(
        [
            str(python),
            "-I",
            "-B",
            "-X",
            "utf8",
            str(ROOT / "scripts" / "laya_predict.py"),
        ],
        input=json.dumps(request, ensure_ascii=False),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=laya_environment(),
        check=False,
    )
    if process.returncode:
        raise RuntimeError(
            "V1 inference failed:\n"
            + (process.stderr or process.stdout or f"exit {process.returncode}")
        )
    response = json.loads(process.stdout)
    predictions = response["predictions"]
    if len(predictions) != len(val_rows):
        raise ValueError("model prediction count does not match validation row count")

    original_validation_ids = {
        row_id(row) for row in load_jsonl(FULL950_DIR / "val_gold.jsonl")
    }
    output: list[dict[str, Any]] = []
    for (identifier, text, meta), prediction, source in zip(
        inputs, predictions, val_rows, strict=True
    ):
        if identifier != row_id(source):
            raise ValueError("model prediction order no longer matches validation rows")
        answers = prediction["answers"]
        risk_answer = answers["risk_alert"]
        trend_answer = answers["trend_direction"]
        native_score = float(answers["evidence_score"]["score"])
        output.append(
            {
                "report_id": identifier,
                "title": source["title"],
                "published_at": source.get("published_at"),
                "sw_name": source.get("sw_name"),
                "sampling_group": source.get("sampling_group"),
                "excerpt": source["excerpt"],
                "source_url": source.get("source_url"),
                "input_text": text,
                "model_truncated": bool(prediction["usage"].get("truncated")),
                "gold": source["label"],
                "predicted": {
                    "risk_alert": risk_answer["choice"] == "true",
                    "risk_true_probability": float(
                        risk_answer.get("probabilities", {}).get("true", 0.0)
                    ),
                    "trend_direction": trend_answer["choice"],
                    "laya_native_raw_score": round(native_score, 6),
                    "evidence_raw_score": round(
                        max(1.0, min(5.0, native_score + 1.0)), 6
                    ),
                    "hit_policy_signal": answers["hit_policy_signal"]["choice"]
                    == "true",
                },
                "answers": answers,
                "is_original_val_gold_190": identifier in original_validation_ids,
            }
        )
    metadata = {
        "model_dir": str(CHECKPOINT_DIR.resolve()),
        "weights_sha256": request["weights_sha256"],
        "laya_version": response["laya_version"],
        "torch_version": response["torch_version"],
        "truncated": sum(row["model_truncated"] for row in output),
    }
    return output, metadata


def _baseline_rows(
    val_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    baseline = unique_by_id(
        load_jsonl(FULL950_DIR / "baseline_predictions.jsonl"),
        "full950 baseline predictions",
    )
    original = [row for row in val_rows if row_id(row) in baseline]
    if len(original) != 190 or len(baseline) != 190:
        raise ValueError("baseline and original validation coverage are not both 190")
    output = []
    for row in original:
        identifier = row_id(row)
        source = baseline[identifier]
        output.append(
            {
                "report_id": identifier,
                "gold": row["label"],
                "predicted": {
                    "risk_alert": bool(source["risk_alert"]),
                    "trend_direction": source["trend_direction"],
                    "evidence_raw_score": float(source["evidence_raw_score"]),
                },
            }
        )
    return output


def _mean_delta(v1: float | None, baseline: float | None) -> float | None:
    if v1 is None or baseline is None:
        return None
    return v1 - baseline


def _pct(value: float | None) -> str:
    return "N/A" if value is None else f"{value * 100:.2f}%"


def _delta_pct(value: float | None) -> str:
    return "N/A" if value is None else f"{value * 100:+.2f} pp"


def _rho(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.4f}"


def _delta_rho(delta: float | None) -> str:
    return "N/A" if delta is None else f"{delta:+.4f}"


def _risk_error_cases(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    errors = [
        row
        for row in rows
        if bool(row["gold"]["risk_alert"]) != bool(row["predicted"]["risk_alert"])
    ]

    def priority(row: dict[str, Any]) -> tuple[int, float, str]:
        false_negative = bool(row["gold"]["risk_alert"])
        probability = float(row["predicted"]["risk_true_probability"])
        return (
            0 if false_negative else 1,
            probability if false_negative else -probability,
            row["report_id"],
        )

    selected = sorted(errors, key=priority)[:5]
    for row in selected:
        row["error_type"] = "漏报" if row["gold"]["risk_alert"] else "误报"
    return selected


def _confusion_markdown(confusion: dict[str, dict[str, int]]) -> str:
    header = "| gold \\ pred | " + " | ".join(TREND_LABELS) + " |"
    separator = "| --- |" + " ---: |" * len(TREND_LABELS)
    rows = [
        "| "
        + label
        + " | "
        + " | ".join(str(confusion[label][column]) for column in TREND_LABELS)
        + " |"
        for label in TREND_LABELS
    ]
    return "\n".join((header, separator, *rows))


def evaluate(reuse_predictions: bool = False) -> dict[str, Any]:
    val_path = REPORT_DIR / "val_gold_600.jsonl"
    split_path = REPORT_DIR / "split_summary.json"
    predictions_path = REPORT_DIR / "v1_predictions.jsonl"
    val_rows = load_jsonl(val_path)
    if len(val_rows) != EXPECTED_VAL:
        raise ValueError("validation row count is not 600")
    split = json.loads(split_path.read_text(encoding="utf-8"))
    if sha256_file(val_path) != split["artifacts"]["val_gold_600_sha256"]:
        raise ValueError("frozen validation SHA-256 changed")

    if reuse_predictions:
        if not predictions_path.is_file():
            raise FileNotFoundError("cannot reuse missing V1 predictions")
        v1_rows = load_jsonl(predictions_path)
        if len(v1_rows) != EXPECTED_VAL:
            raise ValueError("existing V1 predictions do not contain 600 rows")
        if {row_id(row) for row in v1_rows} != {row_id(row) for row in val_rows}:
            raise ValueError(
                "existing V1 predictions do not cover the frozen validation IDs"
            )
        model = {
            "model_dir": str(CHECKPOINT_DIR.resolve()),
            "weights_sha256": sha256_file(CHECKPOINT_DIR / "model.safetensors"),
            "reused_completed_batch": True,
        }
    else:
        v1_rows, model = _laya_prediction_rows(val_rows)
    if any(row["model_truncated"] for row in v1_rows):
        raise ValueError("V1 inference produced truncated model inputs")
    if not reuse_predictions:
        write_jsonl(predictions_path, v1_rows)

    baseline_rows = _baseline_rows(val_rows)
    baseline_metrics = metrics(baseline_rows)
    v1_a = metrics([row for row in v1_rows if row["is_original_val_gold_190"]])
    v1_b = metrics(v1_rows)
    cross_year_rows = [
        row for row in v1_rows if row["sampling_group"] == "cross_year_balance"
    ]
    if not cross_year_rows:
        raise ValueError("validation has no cross_year_balance subset")
    cross_year_metrics = metrics(cross_year_rows)

    expected_baseline = json.loads(
        (FULL950_DIR / "baseline_metrics.json").read_text(encoding="utf-8")
    )
    for field in ("precision", "recall", "f1", "false_positive_rate"):
        if (
            abs(
                baseline_metrics["risk_alert"][field]
                - expected_baseline["risk_alert"][field]
            )
            > 1e-12
        ):
            raise ValueError(
                f"recomputed baseline risk {field} does not match frozen metrics"
            )
    if (
        abs(
            baseline_metrics["trend_direction"]["macro_f1"]
            - expected_baseline["trend_direction"]["macro_f1"]
        )
        > 1e-12
    ):
        raise ValueError(
            "recomputed baseline trend metric does not match frozen metrics"
        )
    if (
        abs(
            baseline_metrics["evidence_raw_score"]["spearman_rho"]
            - expected_baseline["evidence_raw_score"]["spearman_rho"]
        )
        > 1e-12
    ):
        raise ValueError(
            "recomputed baseline evidence metric does not match frozen metrics"
        )

    table_a = {
        "status": "verified",
        "subset": "original full950 val_gold_190",
        "count": 190,
        "baseline": baseline_metrics,
        "v1": v1_a,
        "delta": {
            "risk_precision": _mean_delta(
                v1_a["risk_alert"]["precision"],
                baseline_metrics["risk_alert"]["precision"],
            ),
            "risk_recall": _mean_delta(
                v1_a["risk_alert"]["recall"], baseline_metrics["risk_alert"]["recall"]
            ),
            "risk_f1": _mean_delta(
                v1_a["risk_alert"]["f1"], baseline_metrics["risk_alert"]["f1"]
            ),
            "risk_false_positive_rate": _mean_delta(
                v1_a["risk_alert"]["false_positive_rate"],
                baseline_metrics["risk_alert"]["false_positive_rate"],
            ),
            "trend_macro_f1": _mean_delta(
                v1_a["trend_direction"]["macro_f1"],
                baseline_metrics["trend_direction"]["macro_f1"],
            ),
            "evidence_spearman_rho": _mean_delta(
                v1_a["evidence_raw_score"]["spearman_rho"],
                baseline_metrics["evidence_raw_score"]["spearman_rho"],
            ),
        },
    }
    table_b = {
        "status": "verified",
        "subset": "all val_gold_600",
        "count": 600,
        "v1": v1_b,
        "cross_year_balance_risk": {
            "definition": "sampling_group == cross_year_balance",
            "count": len(cross_year_rows),
            **cross_year_metrics["risk_alert"],
        },
    }
    write_json(REPORT_DIR / "metrics_A_val_gold_190.json", table_a)
    write_json(REPORT_DIR / "metrics_B_val_gold_600.json", table_b)

    cases = _risk_error_cases(v1_rows)
    write_jsonl(REPORT_DIR / "risk_error_cases_5.jsonl", cases)

    lines = [
        "# full3000 Laya V1 双口径验收",
        "",
        "研究用途，未触发 Gate、交易或生产权限。",
        "",
        "## 口径 A：原 `val_gold_190` 子集",
        "",
        "| 指标 | 原版 Laya 0.5.5 | V1 | V1 − 基线 |",
        "| --- | ---: | ---: | ---: |",
    ]
    comparison_rows = (
        (
            "risk_alert Precision",
            baseline_metrics["risk_alert"]["precision"],
            v1_a["risk_alert"]["precision"],
            _delta_pct,
            _pct,
        ),
        (
            "risk_alert Recall",
            baseline_metrics["risk_alert"]["recall"],
            v1_a["risk_alert"]["recall"],
            _delta_pct,
            _pct,
        ),
        (
            "risk_alert F1",
            baseline_metrics["risk_alert"]["f1"],
            v1_a["risk_alert"]["f1"],
            _delta_pct,
            _pct,
        ),
        (
            "risk_alert 误报率",
            baseline_metrics["risk_alert"]["false_positive_rate"],
            v1_a["risk_alert"]["false_positive_rate"],
            _delta_pct,
            _pct,
        ),
        (
            "trend_direction Macro-F1",
            baseline_metrics["trend_direction"]["macro_f1"],
            v1_a["trend_direction"]["macro_f1"],
            _delta_pct,
            _pct,
        ),
        (
            "evidence Spearman ρ",
            baseline_metrics["evidence_raw_score"]["spearman_rho"],
            v1_a["evidence_raw_score"]["spearman_rho"],
            _delta_rho,
            _rho,
        ),
    )
    for name, base_value, v1_value, delta_formatter, value_formatter in comparison_rows:
        delta = _mean_delta(v1_value, base_value)
        lines.append(
            f"| {name} | {value_formatter(base_value)} | "
            f"{value_formatter(v1_value)} | {delta_formatter(delta)} |"
        )
    lines.extend(
        [
            "",
            f"风险混淆计数：V1 TP/FP/TN/FN = "
            f"{v1_a['risk_alert']['tp']}/{v1_a['risk_alert']['fp']}/"
            f"{v1_a['risk_alert']['tn']}/{v1_a['risk_alert']['fn']}；"
            f"基线 = {baseline_metrics['risk_alert']['tp']}/"
            f"{baseline_metrics['risk_alert']['fp']}/"
            f"{baseline_metrics['risk_alert']['tn']}/"
            f"{baseline_metrics['risk_alert']['fn']}。",
            f"V1 风险正预测数 = {v1_a['risk_alert']['predicted_positive']}；"
            + (
                "风险头全判负，0% 误报率不代表误报压力改善，而是不存在正预测。"
                if v1_a["risk_alert"]["all_predictions_negative"]
                else "风险头存在正预测，误报率具有通常含义。"
            ),
            "",
            "## 口径 B：全量 `val_gold_600`",
            "",
            "| 任务 | 指标 | V1 |",
            "| --- | --- | ---: |",
            f"| risk_alert | Precision | {_pct(v1_b['risk_alert']['precision'])} |",
            f"| risk_alert | Recall | {_pct(v1_b['risk_alert']['recall'])} |",
            f"| risk_alert | F1 | {_pct(v1_b['risk_alert']['f1'])} |",
            f"| risk_alert | 误报率 | {_pct(v1_b['risk_alert']['false_positive_rate'])} |",
            f"| trend_direction | Macro-F1 | {_pct(v1_b['trend_direction']['macro_f1'])} |",
            f"| evidence | Spearman ρ | {_rho(v1_b['evidence_raw_score']['spearman_rho'])} |",
            "",
            f"风险混淆计数：TP/FP/TN/FN = "
            f"{v1_b['risk_alert']['tp']}/{v1_b['risk_alert']['fp']}/"
            f"{v1_b['risk_alert']['tn']}/{v1_b['risk_alert']['fn']}。",
            f"V1 风险正预测数 = {v1_b['risk_alert']['predicted_positive']}；"
            + (
                "风险头全判负，FPR 的零值属于退化结果。"
                if v1_b["risk_alert"]["all_predictions_negative"]
                else "风险头存在正预测。"
            ),
            "",
            "趋势混淆矩阵（行=gold，列=prediction）：",
            "",
            _confusion_markdown(
                v1_b["trend_direction"]["confusion_matrix_rows_gold_columns_prediction"]
            ),
            "",
            "## 跨年均衡组风险误报压力",
            "",
            f"`sampling_group=cross_year_balance` 子集 {len(cross_year_rows)} 篇；"
            f"风险 TP/FP/TN/FN = {cross_year_metrics['risk_alert']['tp']}/"
            f"{cross_year_metrics['risk_alert']['fp']}/"
            f"{cross_year_metrics['risk_alert']['tn']}/"
            f"{cross_year_metrics['risk_alert']['fn']}；"
            f"误报率 {_pct(cross_year_metrics['risk_alert']['false_positive_rate'])}；"
            f"风险正预测数 {cross_year_metrics['risk_alert']['predicted_positive']}。"
            + (
                " 该组同样全判负，因此 FPR=0 是退化结果。"
                if cross_year_metrics["risk_alert"]["all_predictions_negative"]
                else ""
            ),
            "",
            "## V1 风险错误抽样",
            "",
            f"按漏报优先、再按高置信误报排序，共抽取 {len(cases)} 篇；"
            "逐条信息见 `risk_error_cases_5.jsonl`。",
            "",
        ]
    )
    for index, row in enumerate(cases, 1):
        lines.extend(
            [
                f"### {index}. {row['error_type']} · `{row['report_id']}`",
                "",
                f"- 标题：{row['title']}",
                f"- 日期/行业/分组：{row.get('published_at')} / "
                f"{row.get('sw_name')} / {row.get('sampling_group')}",
                f"- gold / V1：risk_alert={row['gold']['risk_alert']} / "
                f"{row['predicted']['risk_alert']}；risk=true 概率="
                f"{row['predicted']['risk_true_probability']:.4f}",
                f"- 老师理由：{row['gold'].get('reason', '')}",
                f"- 摘要片段：{row['excerpt'][:320]}",
                "",
            ]
        )
    report = "\n".join(lines)
    (REPORT_DIR / "acceptance_report.md").write_text(
        report, encoding="utf-8", newline="\n"
    )

    summary = {
        "schema": "laya-full3000-risk3x-v1-acceptance",
        "status": "verified",
        "research_only": True,
        "market_execution": False,
        "production_allowed": False,
        "gate_unlock": False,
        "validation_file": str(val_path.resolve()),
        "validation_sha256": sha256_file(val_path),
        "model": model,
        "prediction_count": len(v1_rows),
        "original_subset_count": sum(
            bool(row["is_original_val_gold_190"]) for row in v1_rows
        ),
        "metrics_A": table_a,
        "metrics_B": table_b,
        "risk_error_cases": len(cases),
        "diagnostics": {
            "risk_alert_all_predictions_negative": v1_b["risk_alert"][
                "all_predictions_negative"
            ],
            "risk_alert_predicted_positive": v1_b["risk_alert"]["predicted_positive"],
            "risk_alert_false_negative": v1_b["risk_alert"]["fn"],
            "zero_fpr_is_vacuous": v1_b["risk_alert"]["all_predictions_negative"],
        },
        "artifacts": {
            "predictions": str(predictions_path.resolve()),
            "predictions_sha256": sha256_file(predictions_path),
            "metrics_A": str((REPORT_DIR / "metrics_A_val_gold_190.json").resolve()),
            "metrics_B": str((REPORT_DIR / "metrics_B_val_gold_600.json").resolve()),
            "report": str((REPORT_DIR / "acceptance_report.md").resolve()),
            "risk_error_cases": str(
                (REPORT_DIR / "risk_error_cases_5.jsonl").resolve()
            ),
        },
    }
    write_json(REPORT_DIR / "acceptance_summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, allow_nan=False))
    return summary


def verify() -> dict[str, Any]:
    train_rows = load_jsonl(REPORT_DIR / "train.jsonl")
    risk_rows = load_jsonl(REPORT_DIR / "train_risk_3x.jsonl")
    val_rows = load_jsonl(REPORT_DIR / "val_gold_600.jsonl")
    old_val_rows = load_jsonl(FULL950_DIR / "val_gold.jsonl")
    predictions = load_jsonl(REPORT_DIR / "v1_predictions.jsonl")
    split = json.loads((REPORT_DIR / "split_summary.json").read_text(encoding="utf-8"))
    dry = json.loads(
        (LOG_DIR / "full3000_train_dry_run.json").read_text(encoding="utf-8")
    )
    training = json.loads(
        (REPORT_DIR / "training_summary.json").read_text(encoding="utf-8")
    )
    acceptance = json.loads(
        (REPORT_DIR / "acceptance_summary.json").read_text(encoding="utf-8")
    )

    train_ids = {row_id(row) for row in train_rows}
    val_ids = {row_id(row) for row in val_rows}
    prediction_ids = {row_id(row) for row in predictions}
    old_val_by_id = unique_by_id(old_val_rows, "full950 validation")
    val_by_id = unique_by_id(val_rows, "full3000 validation")
    train_positive = sum(row["expected"]["risk_alert"] == "true" for row in train_rows)
    added_risk_rows = risk_rows[len(train_rows) :]
    checks = {
        "train_rows_2400": len(train_rows) == EXPECTED_TRAIN,
        "validation_rows_600": len(val_rows) == EXPECTED_VAL,
        "train_reason_removed": all("reason" not in row for row in train_rows),
        "train_native_fields_exact": all(
            set(row) == {"report_id", "state", "questions", "expected"}
            for row in train_rows
        ),
        "train_evidence_encoded_0_to_4": all(
            0 <= row["expected"]["evidence_score"] <= 4 for row in train_rows
        ),
        "validation_preserves_full_fields": all(
            {
                "report_id",
                "title",
                "published_at",
                "sw_name",
                "sw_code",
                "excerpt",
                "source_url",
                "sampling_group",
                "model",
                "label",
            }
            <= set(row)
            for row in val_rows
        ),
        "original_190_records_exact": all(
            canonical(val_by_id[identifier]) == canonical(row)
            for identifier, row in old_val_by_id.items()
        ),
        "risk_prefix_reuses_training_rows": risk_rows[:EXPECTED_TRAIN] == train_rows,
        "risk_extras_are_risk_only": len(added_risk_rows) == 2 * train_positive
        and all(
            set(row["questions"]) == {"risk_alert"}
            and row["expected"] == {"risk_alert": "true"}
            for row in added_risk_rows
        ),
        "risk_oversampled_rows_exact": len(risk_rows)
        == EXPECTED_TRAIN + 2 * train_positive,
        "validation_file_readonly": not bool(
            os.stat(REPORT_DIR / "val_gold_600.jsonl").st_mode & stat.S_IWRITE
        ),
        "validation_hash_matches_split": sha256_file(REPORT_DIR / "val_gold_600.jsonl")
        == split["artifacts"]["val_gold_600_sha256"],
        "id_overlap_zero": not bool(train_ids & val_ids),
        "split_covers_full3000": len(train_ids | val_ids) == EXPECTED_TOTAL,
        "dry_run_no_skips": dry["skipped"] == {},
        "training_no_skips": training["skipped"] == {},
        "training_epochs_2": training["config"]["epochs"] == 2,
        "encoder_frozen": training["config"]["freeze_encoder"] is True,
        "checkpoint_hash_matches": sha256_file(CHECKPOINT_DIR / "model.safetensors")
        == training["checkpoint_weights_sha256"],
        "prediction_coverage_600": prediction_ids == val_ids
        and len(predictions) == EXPECTED_VAL,
        "no_truncated_predictions": all(
            row["model_truncated"] is False for row in predictions
        ),
        "metrics_A_190": acceptance["metrics_A"]["count"] == 190,
        "metrics_B_600": acceptance["metrics_B"]["count"] == 600,
        "five_error_cases": acceptance["risk_error_cases"] == 5,
    }
    failed = [name for name, passed in checks.items() if not passed]
    result = {
        "schema": "laya-full3000-risk3x-v1-verification",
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
        choices=("prepare", "dry-run", "train", "evaluate", "verify"),
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace existing split artifacts during prepare",
    )
    parser.add_argument(
        "--reuse-predictions",
        action="store_true",
        help="reuse a completed 600-row prediction file during evaluate",
    )
    args = parser.parse_args(argv)
    if args.force and args.phase != "prepare":
        parser.error("--force is valid only with prepare")
    if args.reuse_predictions and args.phase != "evaluate":
        parser.error("--reuse-predictions is valid only with evaluate")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.phase in ("dry-run", "train"):
        os.environ.update(laya_environment())
    if args.phase == "prepare":
        prepare(force=args.force)
    elif args.phase == "dry-run":
        dry_run()
    elif args.phase == "train":
        train()
    elif args.phase == "evaluate":
        evaluate(reuse_predictions=args.reuse_predictions)
    elif args.phase == "verify":
        verify()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
