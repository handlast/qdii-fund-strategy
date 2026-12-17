"""Generate frozen base-Laya predictions for all labeled reports."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import run_laya_full3000_v1 as v1  # noqa: E402
from scripts import run_laya_full3000_v2 as v2  # noqa: E402


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    os.environ.update(v2._runtime_env())
    source_path = v2.V1_DIR / "labels.jsonl"
    rows = v1.load_jsonl(source_path)
    native = v2._historical_native_rows()
    model, tokenizer, _config, device, max_len, head_max_len = v2._load_model_bundle()
    items, skipped = v2._build_validation_items(
        tokenizer, native, max_len, head_max_len
    )
    if skipped or any(len(group) != len(rows) for group in items.values()):
        raise RuntimeError(f"incomplete item construction: {skipped}")
    model.eval()
    raw: dict[str, dict[str, object]] = {}
    for task, task_items in items.items():
        task_raw = v2._evaluate_items(
            model, tokenizer, {task: task_items}, device, max_len, head_max_len
        )
        for report_id, values in task_raw.items():
            raw.setdefault(report_id, {}).update(values)
        print(f"completed {task}: {len(task_raw)}", flush=True)
    predictions = v2._prediction_rows(rows, raw)
    output = v2.ROOT / "reports/laya_gold_timing/base_laya_predictions.jsonl"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in predictions),
        encoding="utf-8",
    )
    summary = {
        "status": "verified",
        "source_sha256": sha256(source_path),
        "prediction_sha256": sha256(output),
        "count": len(predictions),
        "model_dir": str(v2._laya_paths()[1]),
        "model_weights_sha256": sha256(v2._laya_paths()[1] / "model.safetensors"),
        "task_items": len(predictions) * len(v2.TASKS),
        "skipped": {},
    }
    summary_path = output.with_suffix(".summary.json")
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
