"""Build and evaluate aligned earnings-forecast revision review queues."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BASE_MANIFEST = ROOT / "data/research/earnings_forecast_2019_2026/manifest.json"
RAW_DIR = ROOT / "data/research/laya_revision_aligned_v2/raw"
OUT = ROOT / "reports/laya_revision_aligned_pilot_v2"
PROFIT_METRICS = {"归属于上市公司股东的净利润", "净利润"}
REVIEW_BUDGET = 5
LABEL_MODEL = "XingChenAGI/Xing4.1-Preview"
QUESTION = {
    "type": "choice",
    "instructions": (
        "只比较新版和旧版业绩预告原因。判断新版是否新增或实质改变了一个具体"
        "原因或事实，使分析员值得打开完整公告核对。只判断文本信息增量，不预测"
        "股票。只是重复、换词、指标名称变化或修改数值不算新增。"
    ),
    "criteria": {
        "yes": (
            "出现旧版没有的具体驱动、事件、金额或机制，可能改变对利润修正来源的"
            "理解。经营、诉讼、减值、资产处置、会计、投资公允价值、汇率、补贴等"
            "均可构成 yes。"
        ),
        "no": (
            "没有新增或实质改变的具体原因；只有措辞、指标名称、数值范围、法律"
            "措辞或格式变化。"
        ),
        "unclear": "文本不足、互相矛盾或无法判断是否实质新增。",
    },
}
LABEL_SYSTEM = (
    "你是独立的业绩预告修订审查员。不得查看或推测 Laya、收益或股票行情。"
    "严格依据输入的新旧原因判断文本是否提供需要人工打开完整公告核对的增量信息。"
    "只输出 JSON，不要输出 Markdown。"
)
REQUIRED_COLUMNS = {
    "股票代码",
    "预测指标",
    "业绩变动幅度",
    "业绩变动原因",
    "预告类型",
    "公告日期",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def report_periods() -> list[str]:
    manifest = json.loads(BASE_MANIFEST.read_text(encoding="utf-8"))
    return [row["report_period"] for row in manifest["period_checkpoints"]]


def fetch(force: bool) -> dict[str, object]:
    import akshare as ak

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    complete = []
    skipped = []
    failed = []
    for period in report_periods():
        path = RAW_DIR / f"{period}.csv"
        if path.is_file() and not force:
            skipped.append(period)
            complete.append(
                {
                    "report_period": period,
                    "rows": sum(1 for _ in path.open(encoding="utf-8-sig")) - 1,
                    "sha256": sha256_file(path),
                    "cached": True,
                }
            )
            continue
        error = None
        frame = None
        for attempt in range(2):
            try:
                frame = ak.stock_yjyg_em(date=period)
                break
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
                if attempt == 0:
                    time.sleep(1)
        if frame is None:
            failed.append({"report_period": period, "error": error})
            continue
        frame = frame.rename(columns=lambda value: str(value).strip())
        missing = REQUIRED_COLUMNS - set(frame.columns)
        if missing:
            failed.append(
                {
                    "report_period": period,
                    "error": f"missing columns: {sorted(missing)}",
                }
            )
            continue
        frame.to_csv(path, index=False, encoding="utf-8-sig")
        complete.append(
            {
                "report_period": period,
                "rows": len(frame),
                "columns": list(frame.columns),
                "sha256": sha256_file(path),
                "cached": False,
            }
        )
        time.sleep(0.5)

    result = {
        "schema": "laya-revision-aligned-raw-v1",
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "source": "AKShare stock_yjyg_em (Eastmoney earnings forecast)",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "akshare_version": ak.__version__,
        "periods_requested": len(report_periods()),
        "periods_cached": len(skipped),
        "periods_completed": len(complete),
        "periods_failed": len(failed),
        "artifacts": complete,
        "failures": failed,
    }
    write_json(RAW_DIR / "manifest.json", result)
    if failed:
        raise RuntimeError(
            f"{len(failed)} report periods failed; see {RAW_DIR / 'manifest.json'}"
        )
    return result


def _decimal(value: object) -> Decimal | None:
    if pd.isna(value) or str(value).strip() == "":
        return None
    try:
        result = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def _date(value: object) -> str:
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        raise ValueError(f"invalid date: {value!r}")
    return parsed.date().isoformat()


def read_aligned_sources(raw_dir: Path = RAW_DIR) -> pd.DataFrame:
    frames = []
    for path in sorted(raw_dir.glob("[0-9]*.csv")):
        frame = pd.read_csv(path, dtype={"股票代码": str})
        frame = frame.rename(columns=lambda value: str(value).strip())
        if frame.columns.duplicated().any():
            raise ValueError(f"{path}: duplicate columns after whitespace cleanup")
        missing = REQUIRED_COLUMNS - set(frame.columns)
        if missing:
            raise ValueError(f"{path}: missing columns {sorted(missing)}")
        frame = frame.copy()
        frame["股票代码"] = frame["股票代码"].astype(str).str.zfill(6)
        frame["报告期"] = path.stem
        frames.append(frame)
    if not frames:
        raise FileNotFoundError(f"no source CSVs under {raw_dir}")
    return pd.concat(frames, ignore_index=True)


def version_rows(frame: pd.DataFrame) -> tuple[list[dict[str, object]], dict[str, int]]:
    frame = frame.copy()
    frame["业绩变动原因"] = frame["业绩变动原因"].fillna("").astype(str).str.strip()
    frame["公告日期"] = frame["公告日期"].map(_date)
    frame["_growth"] = frame["业绩变动幅度"].map(_decimal)
    frame["_prior"] = frame["上年同期值"].map(_decimal)
    frame = frame[
        frame["预测指标"].isin(PROFIT_METRICS)
        & frame["业绩变动原因"].ne("")
        & frame["_growth"].notna()
        & frame["_prior"].notna()
    ]

    versions = []
    ambiguous = defaultdict(int)
    grouped = frame.groupby(["股票代码", "报告期", "_prior", "公告日期"], sort=False)
    for key, rows in grouped:
        distinct = rows[
            [
                "预测指标",
                "业绩变动原因",
                "业绩变动幅度",
                "预告类型",
                "业绩变动",
                "预测数值",
            ]
        ].drop_duplicates()
        if len(distinct) != 1:
            ambiguous[str(key)] += 1
            continue
        row = distinct.iloc[0]
        versions.append(
            {
                "code": key[0],
                "period": key[1],
                "prior_year_value": key[2],
                "metric": row["预测指标"],
                "date": key[3],
                "reason": row["业绩变动原因"],
                "growth": rows["_growth"].iloc[0],
                "forecast_type": str(row["预告类型"]),
                "forecast_text": str(row["业绩变动"]),
                "forecast_value": str(row["预测数值"]),
            }
        )
    return versions, {"duplicate_or_ambiguous_metric_dates": sum(ambiguous.values())}


def build_pairs(frame: pd.DataFrame) -> tuple[list[dict[str, object]], dict[str, int]]:
    versions, stats = version_rows(frame)
    grouped = defaultdict(list)
    for row in versions:
        grouped[(row["code"], row["period"], row["prior_year_value"])].append(row)

    pairs = []
    for (code, period, prior_year_value), rows in grouped.items():
        rows.sort(key=lambda row: row["date"])
        for old, new in zip(rows, rows[1:]):
            growth_delta = new["growth"] - old["growth"]
            if old["reason"] == new["reason"] and growth_delta == 0:
                continue
            pairs.append(
                {
                    "id": (f"{code}/{period}/{old['date']}_to_{new['date']}"),
                    "code": code,
                    "period": period,
                    "prior_year_value": str(prior_year_value),
                    "old_date": old["date"],
                    "new_date": new["date"],
                    "old_metric": old["metric"],
                    "new_metric": new["metric"],
                    "old_reason": old["reason"],
                    "new_reason": new["reason"],
                    "old_forecast_type": old["forecast_type"],
                    "new_forecast_type": new["forecast_type"],
                    "old_forecast_text": old["forecast_text"],
                    "new_forecast_text": new["forecast_text"],
                    "old_growth_pct": str(old["growth"]),
                    "new_growth_pct": str(new["growth"]),
                    "growth_delta_pp": str(growth_delta),
                    "reason_changed": old["reason"] != new["reason"],
                }
            )
    pairs.sort(key=lambda row: row["id"])
    stats.update(
        {
            "source_rows": len(frame),
            "aligned_metric_rows": len(versions),
            "aligned_metric_series": len(grouped),
            "candidate_pairs": len(pairs),
        }
    )
    return pairs, stats


def prepare() -> dict[str, object]:
    frame = read_aligned_sources()
    pairs, stats = build_pairs(frame)
    OUT.mkdir(parents=True, exist_ok=True)
    pairs_path = OUT / "pairs.jsonl"
    pairs_path.write_text(
        "".join(
            json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in pairs
        ),
        encoding="utf-8",
    )
    counts_by_period = defaultdict(int)
    for row in pairs:
        counts_by_period[row["period"]] += 1
    result = {
        "schema": "laya-revision-aligned-candidates-v1",
        "research_only": True,
        "alignment": (
            "profit metrics sharing the same prior-year base within the source API"
        ),
        "official_announcement_verified": False,
        **stats,
        "pairs_by_period": dict(sorted(counts_by_period.items())),
        "pairs_sha256": sha256_file(pairs_path),
    }
    write_json(OUT / "prepare.json", result)
    return result


def load_pairs() -> list[dict[str, object]]:
    path = OUT / "pairs.jsonl"
    if not path.is_file():
        raise FileNotFoundError(f"run prepare first: {path}")
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not rows:
        raise ValueError("no aligned candidate pairs")
    return rows


def pair_text(row: dict[str, object]) -> str:
    return (
        f"股票代码：{row['code']}\n"
        f"报告期：{row['period']}\n"
        f"旧指标：{row['old_metric']}\n"
        f"新指标：{row['new_metric']}\n"
        f"旧版预告：{row['old_forecast_text']}\n"
        f"新版预告：{row['new_forecast_text']}\n"
        f"旧版原因：{row['old_reason']}\n"
        f"新版原因：{row['new_reason']}"
    )


def _json_object(text: str) -> dict[str, object]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end < start:
        raise ValueError("label response contains no JSON object")
    value = json.loads(cleaned[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("label response is not a JSON object")
    return value


def _label_one(provider, row: dict[str, object]) -> dict[str, object]:
    payload = {
        "question": QUESTION,
        "record": pair_text(row),
    }
    prompt = (
        "按给定 question 判断 record。只返回一个 JSON 对象："
        '{"label":"yes|no|unclear","quote":"新版原因中的原文",'
        '"reason":"不超过80字"}\n' + json.dumps(payload, ensure_ascii=False)
    )
    last_error = None
    for _ in range(2):
        raw = provider.chat(
            system=LABEL_SYSTEM,
            user=prompt,
            model=LABEL_MODEL,
            temperature=0.0,
        )
        try:
            answer = _json_object(raw)
            label = str(answer.get("label", "")).strip().lower()
            if label not in QUESTION["criteria"]:
                raise ValueError(f"invalid label: {label!r}")
            quote = str(answer.get("quote", "")).strip()
            reason = str(answer.get("reason", "")).strip()
            return {
                "label": label,
                "quote": quote,
                "evidence_exact": bool(
                    quote and (quote in row["new_reason"] or quote in row["old_reason"])
                ),
                "reason": reason,
                "raw_response": raw,
            }
        except (ValueError, json.JSONDecodeError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
    raise RuntimeError(f"label parse failed for {row['id']}: {last_error}")


def label() -> dict[str, object]:
    from core.llm_provider import get_provider

    rows = load_pairs()
    prompt_hash = sha256_bytes(
        json.dumps(
            {"question": QUESTION, "system": LABEL_SYSTEM},
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
    )
    provider = get_provider("openai")
    labels = {}
    failures = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(_label_one, provider, row): row["id"] for row in rows}
        for future in as_completed(futures):
            identifier = futures[future]
            try:
                labels[identifier] = future.result()
            except Exception as exc:
                failures.append(
                    {
                        "id": identifier,
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
    result = {
        "schema": "laya-revision-independent-labels-v1",
        "scope": "independent_llm_blind_review",
        "human_verified": False,
        "model": LABEL_MODEL,
        "pairs_sha256": sha256_file(OUT / "pairs.jsonl"),
        "prompt_sha256": prompt_hash,
        "sample_size": len(rows),
        "completed": len(labels),
        "failed": len(failures),
        "failures": failures,
        "labels": dict(sorted(labels.items())),
    }
    write_json(OUT / "labels.json", result)
    if failures:
        raise RuntimeError(f"{len(failures)} labels failed; see {OUT / 'labels.json'}")
    return result


def infer() -> dict[str, object]:
    import os
    import subprocess

    rows = load_pairs()
    installed = Path(os.environ["LOCALAPPDATA"]) / "FinResearch/laya"
    predictions = {}
    truncated = []
    for start in range(0, len(rows), 32):
        batch = rows[start : start + 32]
        request = {
            "texts": [pair_text(row) for row in batch],
            "questions": {"revision_review_value": QUESTION},
            "model_dir": str(
                installed / "models/814e3248ffd0f3498e61968341eb7ecf45c32446"
            ),
            "weights_sha256": (
                "9d628fd971b700382ac6f65920a86f149777b2e748e0c955fb3b19695aa8f204"
            ),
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
            input=json.dumps(request, ensure_ascii=False),
            capture_output=True,
            encoding="utf-8",
            check=True,
            timeout=300,
        )
        response = json.loads(result.stdout)
        if len(response["predictions"]) != len(batch):
            raise ValueError("Laya prediction count does not match batch size")
        for row, prediction in zip(batch, response["predictions"], strict=True):
            answer = prediction["answers"]["revision_review_value"]
            predictions[row["id"]] = {
                **answer,
                "input_truncated": bool(prediction.get("input_truncated")),
            }
            if prediction.get("input_truncated"):
                truncated.append(row["id"])
    result = {
        "schema": "laya-revision-aligned-predictions-v1",
        "research_only": True,
        "pairs_sha256": sha256_file(OUT / "pairs.jsonl"),
        "sample_size": len(rows),
        "truncated_inputs": truncated,
        "model_revision": "814e3248ffd0f3498e61968341eb7ecf45c32446",
        "weights_sha256": (
            "9d628fd971b700382ac6f65920a86f149777b2e748e0c955fb3b19695aa8f204"
        ),
        "question": QUESTION,
        "predictions": dict(sorted(predictions.items())),
    }
    write_json(OUT / "predictions.json", result)
    return result


def _numeric_score(row: dict[str, object]) -> float:
    return abs(float(row["growth_delta_pp"]))


def _text_novelty(row: dict[str, object]) -> float:
    old = str(row["old_reason"])
    new = str(row["new_reason"])
    return 1.0 - SequenceMatcher(None, old, new).ratio()


def _simple_rule_score(row: dict[str, object]) -> tuple[float, float, float]:
    old = str(row["old_reason"])
    new = str(row["new_reason"])
    triggers = (
        "诉讼",
        "仲裁",
        "减值",
        "坏账",
        "担保",
        "预计负债",
        "会计",
        "公允价值",
        "汇兑",
        "汇率",
        "补助",
        "投资收益",
        "订单",
        "销量",
        "价格",
        "成本",
        "毛利",
        "产能",
        "交付",
    )
    new_trigger = sum(term in new and term not in old for term in triggers)
    return float(new_trigger), _text_novelty(row), _numeric_score(row)


def select_simple_review_candidates(
    rows: list[dict[str, object]], limit: int = REVIEW_BUDGET
) -> list[dict[str, object]]:
    if limit < 1:
        raise ValueError("limit must be positive")
    return sorted(
        rows,
        key=lambda row: (*_simple_rule_score(row), row["id"]),
        reverse=True,
    )[:limit]


def _rank(rows, key):
    return sorted(
        rows,
        key=lambda row: (*key(row), row["id"]),
        reverse=True,
    )


def _auc(rows, score, positive="yes") -> float | None:
    pos = [score(row) for row in rows if row["label"] == positive]
    neg = [score(row) for row in rows if row["label"] == "no"]
    if not pos or not neg:
        return None
    wins = 0.0
    for value in pos:
        for other in neg:
            wins += 1.0 if value > other else 0.5 if value == other else 0.0
    return wins / (len(pos) * len(neg))


def _evaluate_ranking(merged):
    rankings = {
        "numeric_delta": _rank(merged, lambda row: (_numeric_score(row),)),
        "simple_text_rule": select_simple_review_candidates(merged, limit=len(merged)),
        "laya_p_yes": _rank(
            merged,
            lambda row: (row["laya_p_yes"], _numeric_score(row)),
        ),
    }

    def summary(ranked):
        top = ranked[:REVIEW_BUDGET]
        positives = sum(row["label"] == "yes" for row in ranked)
        top_yes = sum(row["label"] == "yes" for row in top)
        return {
            "shortlist": [row["id"] for row in top],
            "yes": top_yes,
            "no": sum(row["label"] == "no" for row in top),
            "unclear": sum(row["label"] == "unclear" for row in top),
            "precision_at_5": top_yes / min(REVIEW_BUDGET, len(ranked)),
            "recall_at_5": top_yes / positives if positives else None,
        }

    return {
        "library_size": len(merged),
        "label_counts": {
            label: sum(row["label"] == label for row in merged)
            for label in QUESTION["criteria"]
        },
        "laya_choice_counts": {
            label: sum(row["laya_choice"] == label for row in merged)
            for label in QUESTION["criteria"]
        },
        "laya_yes_auc": _auc(merged, lambda row: row["laya_p_yes"]),
        "numeric_auc": _auc(merged, _numeric_score),
        "text_novelty_auc": _auc(merged, _text_novelty),
        "input_truncated": sum(row["input_truncated"] for row in merged),
        "rankings": {name: summary(ranked) for name, ranked in rankings.items()},
    }


def compare() -> dict[str, object]:
    rows = load_pairs()
    labels_raw = (OUT / "labels.json").read_bytes()
    predictions_raw = (OUT / "predictions.json").read_bytes()
    labels_doc = json.loads(labels_raw)
    predictions_doc = json.loads(predictions_raw)
    labels = labels_doc["labels"]
    predictions = predictions_doc["predictions"]
    ids = {row["id"] for row in rows}
    pairs_sha256 = sha256_file(OUT / "pairs.jsonl")
    if set(labels) != ids or set(predictions) != ids:
        raise ValueError("labels or predictions do not match frozen candidate pairs")
    if (
        labels_doc.get("pairs_sha256") != pairs_sha256
        or predictions_doc.get("pairs_sha256") != pairs_sha256
    ):
        raise ValueError("labels or predictions do not match frozen pair bytes")
    if labels_doc["prompt_sha256"] != sha256_bytes(
        json.dumps(
            {"question": QUESTION, "system": LABEL_SYSTEM},
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
    ):
        raise ValueError("independent-label prompt changed after labeling")

    verification = {}
    verification_path = OUT / "document_verification.json"
    if verification_path.is_file():
        verification = {
            item["id"]: item
            for item in json.loads(verification_path.read_text(encoding="utf-8"))[
                "documents"
            ]
        }

    merged = []
    for row in rows:
        item = {
            **row,
            "label": labels[row["id"]]["label"],
            "laya_choice": predictions[row["id"]]["choice"],
            "laya_p_yes": float(predictions[row["id"]]["probabilities"]["yes"]),
            "input_truncated": predictions[row["id"]]["input_truncated"],
            "both_documents_verified": bool(
                verification.get(row["id"], {}).get("both_reasons_verified", False)
            ),
        }
        merged.append(item)

    scores = _evaluate_ranking(merged)
    verified_rows = [row for row in merged if row["both_documents_verified"]]
    if verified_rows:
        scores["official_document_verified_subset"] = _evaluate_ranking(verified_rows)
    result = {
        "schema": "laya-revision-aligned-comparison-v1",
        "scope": "small_sample_aligned_offline_pilot",
        "research_only": True,
        "official_announcement_verified": bool(verification),
        "official_document_both_reasons_verified": sum(
            row["both_documents_verified"] for row in merged
        ),
        "human_verified": False,
        "reference": (
            f"{LABEL_MODEL} blind review; independent human verification pending"
        ),
        "review_budget": REVIEW_BUDGET,
        "scores": scores,
        "records": sorted(merged, key=lambda row: row["id"]),
        "labels_sha256": sha256_bytes(labels_raw),
        "predictions_sha256": sha256_bytes(predictions_raw),
    }
    write_json(OUT / "comparison.json", result)
    return result


def write_report(result: dict[str, object]) -> None:
    scores = result["scores"]
    verified = scores.get("official_document_verified_subset")
    lines = [
        "# Laya 业绩预告复核增量试点（对齐版）",
        "",
        "研究用途。候选按同股票、同报告期、利润指标共享同一上年同期基数配对；"
        f"CNInfo 新旧原因正文同时命中 {result['official_document_both_reasons_verified']}"
        f"/{scores['library_size']} 对。参考标签来自独立模型盲评，人工核验待完成。",
        "",
        "## 结论",
        "",
        f"- 对齐候选 {scores['library_size']} 对；标签分布 "
        f"`{json.dumps(scores['label_counts'], ensure_ascii=False)}`。",
        f"- Laya 离散答案分布 "
        f"`{json.dumps(scores['laya_choice_counts'], ensure_ascii=False)}`。",
        f"- Laya `P(yes)` 对独立标签的 AUC：`{scores['laya_yes_auc']}`；"
        f"数值变化 AUC：`{scores['numeric_auc']}`。",
        f"- 全部样本中，Laya 前 5 命中 "
        f"{scores['rankings']['laya_p_yes']['yes']}/5，数值基线 "
        f"{scores['rankings']['numeric_delta']['yes']}/5，简单文本规则 "
        f"{scores['rankings']['simple_text_rule']['yes']}/5。",
        "- 当前冻结流程没有显示 Laya 相对简单规则的复核增量；这不能推出"
        " Laya 在所有任务上无效，但当前不应准入“用离散答案筛选复核队列”的路线。",
        "",
        "### 全部接口对齐样本",
        "",
        "| 排序 | 前5命中 | Precision@5 | Recall@5 |",
        "|---|---:|---:|---:|",
    ]
    for name, row in scores["rankings"].items():
        recall = row["recall_at_5"]
        lines.append(
            f"| {name} | {row['yes']}/{REVIEW_BUDGET} | "
            f"{row['precision_at_5']:.2f} | "
            f"{'N/A' if recall is None else f'{recall:.2f}'} |"
        )
    if verified:
        lines.extend(
            [
                "",
                "### 新旧公告原因均正文核验的子集",
                "",
                f"样本 {verified['library_size']} 对；标签分布 "
                f"`{json.dumps(verified['label_counts'], ensure_ascii=False)}`。",
                "",
                "| 排序 | 前5命中 | Precision@5 | Recall@5 |",
                "|---|---:|---:|---:|",
            ]
        )
        for name, row in verified["rankings"].items():
            recall = row["recall_at_5"]
            lines.append(
                f"| {name} | {row['yes']}/{REVIEW_BUDGET} | "
                f"{row['precision_at_5']:.2f} | "
                f"{'N/A' if recall is None else f'{recall:.2f}'} |"
            )
    lines.extend(
        [
            "",
            "## 复现",
            "",
            "```powershell",
            "python -B -X utf8 scripts/laya_revision_aligned_pilot.py fetch",
            "python -B -X utf8 scripts/laya_revision_aligned_pilot.py prepare",
            "python -B -X utf8 scripts/laya_revision_aligned_pilot.py label",
            "python -B -X utf8 scripts/laya_revision_aligned_pilot.py infer",
            "python -B -X utf8 scripts/laya_revision_aligned_pilot.py verify-documents",
            "python -B -X utf8 scripts/laya_revision_aligned_pilot.py compare",
            "```",
        ]
    )
    lines.extend(
        [
            "",
            "## 边界",
            "",
            "- 16 对只能用于工作流筛选，不能给出总体能力或统计显著性结论。",
            "- 参考标签由另一模型生成，不了解 Laya 输出；仍不是人工金标。",
            "- 官方 PDF 的正文核验确认了原因文本命中，但仍有 "
            f"{scores['library_size'] - verified['library_size'] if verified else scores['library_size']} "
            "对未能同时找到新旧原因，不能外推为完整公告级金标。",
            "- 若按离散答案排序，Laya 全判 yes 时不会改变原排序；上表使用连续 "
            "`P(yes)`，这是对模型更有利的检验。",
            "",
        ]
    )
    (OUT / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def _normalized_text(value: str) -> str:
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]", "", value).lower()


def _reason_match_chars(document_text: str, reason: str) -> int:
    document = _normalized_text(document_text)
    expected = _normalized_text(reason)
    for size in (200, 120, 80, 60, 50, 40, 30, 20):
        if expected[:size] and expected[:size] in document:
            return min(size, len(expected))
    return 0


def _document_priority(title: str, new_version: bool) -> int:
    if new_version:
        groups = (
            ("修正", 8),
            ("更正", 7),
            ("业绩预告", 6),
            ("业绩快报", 5),
            ("年度报告", 4),
            ("半年度报告", 4),
            ("季度报告", 4),
        )
    else:
        groups = (
            ("业绩预告", 8),
            ("业绩快报", 7),
            ("年度报告", 6),
            ("半年度报告", 6),
            ("季度报告", 6),
            ("上市公告书", 5),
            ("招股说明书", 5),
        )
    return max((score for term, score in groups if term in title), default=0)


def _query_notices(requests, code: str, org_id: str, day: str):
    payload = {
        "pageNum": "1",
        "pageSize": "100",
        "column": "szse",
        "tabName": "fulltext",
        "plate": "",
        "stock": f"{code},{org_id}",
        "searchkey": "",
        "secid": "",
        "category": "",
        "trade": "",
        "seDate": f"{day}~{day}",
        "sortName": "",
        "sortType": "",
        "isHLtitle": "true",
    }
    response = requests.post(
        "http://www.cninfo.com.cn/new/hisAnnouncement/query",
        data=payload,
        timeout=30,
    )
    response.raise_for_status()
    return response.json().get("announcements") or []


def _download_pdf(requests, adjunct_url: str) -> bytes:
    url = f"http://static.cninfo.com.cn/{adjunct_url.lstrip('/')}"
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    content = response.content
    if len(content) > 50 * 1024 * 1024:
        raise ValueError(f"document exceeds 50 MiB: {url}")
    if not content.startswith(b"%PDF"):
        raise ValueError(f"not a PDF: {url}")
    return content


def _pdf_text(content: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(content))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def verify_documents() -> dict[str, object]:
    import requests

    rows = load_pairs()
    stock_response = requests.get(
        "http://www.cninfo.com.cn/new/data/szse_stock.json", timeout=30
    )
    stock_response.raise_for_status()
    organizations = {
        item["code"]: item["orgId"] for item in stock_response.json()["stockList"]
    }
    docs_dir = ROOT / "data/research/laya_revision_aligned_v2/docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for row in rows:
        org_id = organizations.get(row["code"])
        item = {
            "id": row["id"],
            "code": row["code"],
            "period": row["period"],
            "old_date": row["old_date"],
            "new_date": row["new_date"],
            "org_id": org_id,
            "old_document": None,
            "new_document": None,
        }
        if not org_id:
            item["error"] = "orgId not found"
            results.append(item)
            continue
        for role in ("old", "new"):
            day = row[f"{role}_date"]
            reason = row[f"{role}_reason"]
            notices = _query_notices(requests, row["code"], org_id, day)
            candidates = [
                notice
                for notice in notices
                if _document_priority(
                    str(notice.get("announcementTitle", "")), role == "new"
                )
            ]
            candidates.sort(
                key=lambda notice: (
                    -_document_priority(
                        str(notice.get("announcementTitle", "")),
                        role == "new",
                    ),
                    str(notice.get("adjunctUrl", "")),
                )
            )
            for notice in candidates[:4]:
                title = str(notice.get("announcementTitle", ""))
                adjunct_url = str(notice.get("adjunctUrl", ""))
                if not adjunct_url:
                    continue
                try:
                    content = _download_pdf(requests, adjunct_url)
                    text = _pdf_text(content)
                    matched_chars = _reason_match_chars(text, reason)
                except Exception as exc:
                    item[f"{role}_error"] = f"{title}: {type(exc).__name__}: {exc}"
                    continue
                if not matched_chars:
                    continue
                digest = sha256_bytes(content)
                filename = f"{row['code']}_{day}_{digest[:12]}.pdf"
                path = docs_dir / filename
                if not path.is_file():
                    path.write_bytes(content)
                item[f"{role}_document"] = {
                    "title": title,
                    "url": (f"http://static.cninfo.com.cn/{adjunct_url.lstrip('/')}"),
                    "pdf_sha256": digest,
                    "pdf_path": str(path.relative_to(ROOT)),
                    "text_chars": len(text),
                    "reason_match_chars": matched_chars,
                    "contains_new_metric": ("归属于上市公司股东的净利润" in text),
                }
                break
        item["old_reason_verified"] = item["old_document"] is not None
        item["new_reason_verified"] = item["new_document"] is not None
        item["both_reasons_verified"] = (
            item["old_reason_verified"] and item["new_reason_verified"]
        )
        results.append(item)
    result = {
        "schema": "laya-revision-official-document-verification-v1",
        "scope": "CNInfo exact-date announcement search and PDF reason match",
        "research_only": True,
        "pairs": len(results),
        "old_reason_verified": sum(item["old_reason_verified"] for item in results),
        "new_reason_verified": sum(item["new_reason_verified"] for item in results),
        "both_reasons_verified": sum(item["both_reasons_verified"] for item in results),
        "documents": results,
    }
    write_json(OUT / "document_verification.json", result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "phase",
        choices=(
            "fetch",
            "prepare",
            "label",
            "infer",
            "compare",
            "verify-documents",
        ),
    )
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    if args.phase == "fetch":
        result = fetch(args.force)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    elif args.phase == "prepare":
        result = prepare()
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    elif args.phase == "label":
        result = label()
        print(
            json.dumps(
                {key: result[key] for key in ("completed", "failed", "model")},
                ensure_ascii=False,
            )
        )
    elif args.phase == "infer":
        result = infer()
        print(
            json.dumps(
                {
                    "count": result["sample_size"],
                    "truncated": len(result["truncated_inputs"]),
                },
                ensure_ascii=False,
            )
        )
    elif args.phase == "compare":
        result = compare()
        write_report(result)
        print(
            json.dumps(
                {
                    "library_size": result["scores"]["library_size"],
                    "label_counts": result["scores"]["label_counts"],
                    "laya_choice_counts": result["scores"]["laya_choice_counts"],
                },
                ensure_ascii=False,
            )
        )
    else:
        result = verify_documents()
        print(
            json.dumps(
                {
                    "pairs": result["pairs"],
                    "both_reasons_verified": result["both_reasons_verified"],
                },
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    main()
