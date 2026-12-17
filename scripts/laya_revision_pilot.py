"""Pair public earnings forecasts and run the isolated Laya review pilot."""

import argparse
import csv
import hashlib
import json
import os
import subprocess
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/research/earnings_forecast_2019_2026/forecast_raw"
OUT = ROOT / "reports/laya_revision_pilot"
REVISION = "814e3248ffd0f3498e61968341eb7ecf45c32446"
WEIGHTS = "9d628fd971b700382ac6f65920a86f149777b2e748e0c955fb3b19695aa8f204"
QUESTION = {
    "type": "choice",
    "instructions": "只比较新旧原因。新版是否新增明确的主营业务变化解释？相同原因换个说法不算新增。只判断文本，不预测股票。",
    "criteria": {
        "yes": "新增具体主营收入、订单、销量、价格、成本、效率或项目交付变化，可与旧文区分",
        "no": "主要是减值、补助、投资、公允价值、会计处理，或新版没有新增明确主营解释",
        "unclear": "信息不足或不能区分",
    },
}
REVIEW_BUDGET = 5


def prepare(folder):
    groups = defaultdict(lambda: defaultdict(set))
    rows = 0
    for path in sorted(folder.glob("*.csv")):
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for r in csv.DictReader(stream):
                rows += 1
                key = (r["股票代码"], r["报告期"])
                groups[key][date.fromisoformat(r["公告日期"])].add(
                    (r["业绩变动幅度"], r["业绩变动原因"].strip())
                )
    pairs = []
    for (code, period), versions in groups.items():
        if len(versions) < 2:
            continue
        first, second = sorted(versions)[-2:]
        if len(versions[first]) != 1 or len(versions[second]) != 1:
            continue
        (a, old), (b, new) = next(iter(versions[first])), next(iter(versions[second]))
        if not a or not b or not old or not new or old == new:
            continue
        change = Decimal(b) - Decimal(a)
        if not change.is_finite() or not change:
            continue
        pairs.append(
            {
                "id": f"{code}/{period}",
                "old_date": first.isoformat(),
                "new_date": second.isoformat(),
                "old_reason": old,
                "new_reason": new,
                "change_pp": str(change),
            }
        )
    sample = []
    for is_up in (True, False):
        side = [r for r in pairs if (Decimal(r["change_pp"]) > 0) == is_up]
        sample.extend(
            sorted(side, key=lambda r: (r["new_date"], r["id"]), reverse=True)[:8]
        )
    # Sort blind rows independently of the numeric baseline.
    sample.sort(key=lambda r: r["id"])
    return {
        "raw_rows": rows,
        "multi_date_groups": sum(len(days) > 1 for days in groups.values()),
        "single_metric_candidates": len(pairs),
        "sample": sample,
    }


def infer(sample):
    installed = Path(os.environ["LOCALAPPDATA"]) / "FinResearch/laya"
    request = {
        "texts": [
            f"旧版原因：{r['old_reason']}\n新版原因：{r['new_reason']}" for r in sample
        ],
        "questions": {"new_operating_driver": QUESTION},
        "model_dir": str(installed / "models" / REVISION),
        "weights_sha256": WEIGHTS,
    }
    result = subprocess.run(
        [
            str(installed / ".venv/Scripts/python.exe"),
            "-I",
            "-B",
            "-X",
            "utf8",
            str(ROOT / "scripts/laya_predict.py"),
        ],
        input=json.dumps(request),
        capture_output=True,
        encoding="utf-8",
        check=True,
        timeout=180,
    )
    response = json.loads(result.stdout)
    return {
        "revision": REVISION,
        "weights_sha256": WEIGHTS,
        "laya_version": response["laya_version"],
        "predictions": {
            row["id"]: pred["answers"]["new_operating_driver"]
            for row, pred in zip(sample, response["predictions"], strict=True)
        },
    }


def write(name, result):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def compare(sample, predictions, labels):
    keys = {row["id"] for row in sample}
    if keys != predictions.keys() or keys != labels.keys():
        raise ValueError("Samples, predictions and blind labels must have matching IDs")
    for row in sample:
        label, quote, _ = labels[row["id"]]
        choice = predictions[row["id"]]["choice"]
        if label not in QUESTION["criteria"] or choice not in QUESTION["criteria"]:
            raise ValueError(f"Invalid label or model answer: {row['id']}")
        if not quote or quote not in row["new_reason"]:
            raise ValueError(f"Blind label evidence not found: {row['id']}")
    numeric = sorted(sample, key=lambda r: (-abs(Decimal(r["change_pp"])), r["id"]))
    # Stable tie-break preserves the baseline ordering inside each Laya class.
    with_laya = sorted(
        numeric,
        key=lambda r: {"yes": 0, "unclear": 1, "no": 2}[predictions[r["id"]]["choice"]],
    )
    output = {}
    for name, ranked in (
        ("numeric_baseline", numeric),
        ("numeric_plus_laya", with_laya),
    ):
        shortlist = [r["id"] for r in ranked[:REVIEW_BUDGET]]
        output[name] = {
            "shortlist": shortlist,
            "yes": sum(labels[key][0] == "yes" for key in shortlist),
            "no": sum(labels[key][0] == "no" for key in shortlist),
            "unclear": sum(labels[key][0] == "unclear" for key in shortlist),
        }
    return {
        "scope": "offline_pilot_only",
        "reference": "AI blind annotation; independent human review pending",
        "market_surprise": None,
        "sample_size": len(sample),
        "review_budget": REVIEW_BUDGET,
        "laya_matches_ai_reference": sum(
            predictions[key]["choice"] == labels[key][0] for key in keys
        ),
        "results": output,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("prepare", "infer", "compare"))
    phase = parser.parse_args().phase
    if phase == "prepare":
        result = prepare(SOURCE)
        write("sample.json", result)
        write(
            "blind_review.json",
            [
                {
                    k: r[k]
                    for k in ("id", "old_date", "new_date", "old_reason", "new_reason")
                }
                for r in result["sample"]
            ],
        )
    elif phase == "infer":
        source = (OUT / "sample.json").read_bytes()
        result = infer(json.loads(source)["sample"])
        result["sample_sha256"] = hashlib.sha256(source).hexdigest()
        write("predictions.json", result)
    else:
        source = (OUT / "sample.json").read_bytes()
        predictions = json.loads((OUT / "predictions.json").read_bytes())
        if hashlib.sha256(source).hexdigest() != predictions["sample_sha256"]:
            raise ValueError("Predictions do not match frozen sample bytes")
        raw_labels = (OUT / "ai_blind_review.json").read_bytes()
        result = compare(
            json.loads(source)["sample"],
            predictions["predictions"],
            json.loads(raw_labels),
        )
        result["sample_sha256"] = predictions["sample_sha256"]
        result["ai_labels_sha256"] = hashlib.sha256(raw_labels).hexdigest()
        write("comparison.json", result)


if __name__ == "__main__":
    main()
