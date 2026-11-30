"""Label local policy snapshots, industry report metadata, or historical T signals."""

import argparse
import csv
from datetime import date
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.official_policy_probe import parse_official_policy_html  # noqa: E402
from core.official_policy_sources import OFFICIAL_POLICY_RAW_DIR  # noqa: E402

REVISION = "814e3248ffd0f3498e61968341eb7ecf45c32446"
WEIGHTS_HASH = "9d628fd971b700382ac6f65920a86f149777b2e748e0c955fb3b19695aa8f204"
PILOT_HASH = "bd99e69690432f242caf8e5869fb97e17d65f464f49980fc8b93e5d18891f12c"
PILOT = (
    ROOT
    / "data/research/persistent_store/views/policy_input"
    / (f"policy.expansion.pilot50.selected_candidates.{PILOT_HASH[:16]}.jsonl")
)
QUESTIONS = {
    "policy": {
        "stage": {
            "type": "choice",
            "instructions": "这份文件本身处于哪个阶段？",
            "criteria": {
                "issued": "已正式发布或印发",
                "draft": "尚在征求意见",
                "unclear": "所给文字不足以判定",
            },
        }
    },
    "industry": {
        "direction": {
            "type": "choice",
            "instructions": "研报标题表达了何种行业判断？",
            "criteria": {
                "positive": "明确看好",
                "negative": "明确看淡",
                "unclear": "中性、仅陈述事实或信息不足",
            },
        },
        "direction_score": {
            "type": "score",
            "instructions": "研报标题整体表达多强的行业看空或看多倾向？",
            "criteria": ["强烈看空", "偏空", "中性或信息不足", "偏多", "强烈看多"],
        },
    },
    "report-audit": {
        "evidence_score": {
            "type": "score",
            "instructions": "研报正文的逻辑硬度是多少？",
            "criteria": [
                "纯口号或复读旧政策，无新数据",
                "仅有概念和方向，几乎没有可验证数据",
                "有趋势分析，但缺乏具体业绩、订单或价格数据",
                "包含较明确的数据或验证线索",
                "包含明确新增数据，如涨价幅度、中标金额、产能出清或业绩超预期",
            ],
        },
        "trend_direction": {
            "type": "choice",
            "instructions": "行业景气度的边际变化是什么？",
            "criteria": {
                "恶化": "边际变差",
                "持平": "没有明确边际变化",
                "改善": "边际变好",
            },
        },
        "hit_policy_signal": {
            "type": "choice",
            "instructions": "研报正文是否直接验证了参考政策验证点？",
            "criteria": {"true": "有直接、可核对的验证", "false": "没有验证或仅是推断"},
        },
        "risk_alert": {
            "type": "choice",
            "instructions": "研报正文是否包含实质利空风险？",
            "criteria": {
                "true": "包含业绩暴雷、需求不及预期、政策落空、价格大跌或减持等实质利空",
                "false": "没有实质利空",
            },
        },
    },
    "t-signals": {
        "action": {
            "type": "choice",
            "instructions": "仅根据当日技术指标，给出模拟调仓候选。正分支持增仓，负分支持减仓。",
            "criteria": {"buy": "增仓", "sell": "减仓", "hold": "观望或指标矛盾"},
        }
    },
}
# Only pre-decision components from the v1/v2 signal exports enter the model.
T_FEATURES = (
    "rsi_score",
    "macd_score",
    "ema_score",
    "roc_score",
    "momentum_20_score",
    "momentum_60_score",
    "bollinger_score",
    "trend_score",
    "momentum_score",
    "mean_reversion_score",
    "rsi50_score",
    "volatility_score",
    "momentum252_score",
)


def input_rows(mode, body, raw_root):
    if mode == "report-audit":
        payload = json.loads(body)
        items = payload.get("items") if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            raise ValueError("report-audit input must contain an items list")
        for row in items:
            if not isinstance(row, dict):
                raise ValueError("report-audit item is not an object")
            report_id = str(row.get("report_id") or "").strip()
            title = str(row.get("title") or "").strip()
            excerpt = str(row.get("excerpt") or "").strip()
            if not report_id or not title or not excerpt:
                raise ValueError(
                    "report-audit item requires report_id, title and excerpt"
                )
            points = row.get("policy_verify_signals") or []
            if isinstance(points, str):
                points = [points]
            if not isinstance(points, list) or any(
                not isinstance(point, str) for point in points
            ):
                raise ValueError("policy_verify_signals must be a string list")
            policy_text = (
                "；".join(point.strip() for point in points if point.strip()) or "无"
            )
            text = (
                f"报告标题：{title}\n"
                f"核心摘要：{excerpt[:600]}\n"
                f"参考政策验证点：{policy_text}"
            )
            yield (
                report_id,
                text,
                {
                    "title": title,
                    "published_at": row.get("published_at"),
                    "broker": row.get("broker"),
                    "sw_industry": row.get("sw_industry"),
                    "raw_industry": row.get("raw_industry"),
                    "source_url": row.get("source_url"),
                    "policy_verify_signals": points,
                },
            )
    elif mode == "industry":
        for row in json.loads(body)["items"]:
            if row["qtype"] == 1:
                yield (
                    str(row["infoCode"]),
                    row["title"],
                    {
                        "published_at": row.get("publishDate"),
                        "industry": row.get("industryName"),
                    },
                )
    elif mode == "t-signals":
        for row in csv.DictReader(io.StringIO(body)):
            if (
                row["baseline_ready"].lower() != "true"
                or row["signal_status"] != "ready"
            ):
                continue
            features = {
                key: int(row[key])
                for key in T_FEATURES
                if key in row and row[key] != ""
            }
            if not features or row["action"] not in {"buy", "sell", "hold"}:
                raise ValueError(f"unsupported signal row at {row['date']}")
            fund_code = str(row.get("fund_code") or "").strip()
            row_date = str(row["date"])
            yield (
                f"{fund_code}:{row_date}" if fund_code else row_date,
                json.dumps(features, sort_keys=True),
                {
                    "baseline_action": row["action"],
                    "date": row_date,
                    "fund_code": fund_code,
                },
            )
    else:
        for line in body.splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            path = (raw_root / row["snapshot_raw_path"]).resolve()
            path.relative_to(raw_root.resolve())
            raw = path.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            if digest != row["snapshot_content_hash"]:
                raise ValueError(
                    f"policy snapshot hash mismatch: {row['candidate_id']}"
                )
            article = parse_official_policy_html(raw.decode("utf-8-sig"))
            text = article.body_text.strip()
            if not text:
                raise ValueError(f"empty policy body: {row['candidate_id']}")
            excerpt = text if len(text) <= 600 else text[:400] + "\n[…]\n" + text[-200:]
            yield (
                row["candidate_id"],
                f"{row['title']}\n{excerpt}",
                {
                    "published_at": row.get("published_at"),
                    "retrieved_at": row.get("snapshot_retrieved_at"),
                    "url": row.get("document_url"),
                    "snapshot_sha256": digest,
                    "excerpted": len(text) > 600,
                },
            )


def industry_direction_score(answer):
    probabilities = answer["probabilities"]
    signed_score = probabilities["positive"] - probabilities["negative"]
    return round(signed_score, 4), round(1.0 - max(probabilities.values()), 4)


def run(args, interpreter, model_dir, *, weights_sha256=None):
    path = args.input or PILOT
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if path.resolve() == PILOT.resolve() and digest != PILOT_HASH:
        raise ValueError("frozen pilot manifest hash mismatch")
    questions = dict(QUESTIONS[args.mode])
    if args.target_industry:
        questions["target"] = {
            "type": "choice",
            "instructions": f"文字是否直接涉及行业「{args.target_industry}」？",
            "criteria": {
                "explicit": "直接涉及",
                "absent": "未涉及",
                "unclear": "无法判断",
            },
        }
    inputs = []
    seen = set()
    for key, text, meta in input_rows(
        args.mode, raw.decode("utf-8-sig"), args.raw_root
    ):
        if args.mode == "t-signals":
            row_date = str(meta.get("date") or "")
            if args.start and row_date < args.start:
                continue
            if args.end and row_date > args.end:
                continue
        if not key or key in seen or not text.strip():
            raise ValueError(f"empty input or duplicate identifier: {key!r}")
        seen.add(key)
        inputs.append((key, text, meta))
        if len(inputs) == args.limit:
            break
    request = {
        "texts": [text for _, text, _ in inputs],
        "questions": questions,
        "model_dir": str(model_dir),
        "weights_sha256": weights_sha256 or WEIGHTS_HASH,
    }
    child = subprocess.run(
        [
            str(interpreter),
            "-I",
            "-B",
            "-X",
            "utf8",
            str(ROOT / "scripts/laya_predict.py"),
        ],
        input=json.dumps(request),
        stdout=subprocess.PIPE,
        encoding="utf-8",
        check=True,
    )
    response = json.loads(child.stdout)
    results = []
    for (key, text, meta), prediction in zip(
        inputs, response["predictions"], strict=True
    ):
        answers = prediction["answers"]
        for name, spec in questions.items():
            if (
                spec["type"] == "choice"
                and answers[name]["choice"] not in spec["criteria"]
            ):
                raise ValueError(f"invalid model choice for {key}: {name}")
            if spec["type"] == "score":
                score = answers[name]["score"]
                if not 0 <= score <= len(spec["criteria"]) - 1:
                    raise ValueError(f"invalid model score for {key}: {name}")
        if args.mode == "t-signals":
            meta["filtered_action"] = (
                meta["baseline_action"]
                if answers["action"]["choice"] == meta["baseline_action"]
                else "hold"
            )
        elif args.mode == "report-audit":
            native_raw_score = float(answers["evidence_score"]["score"])
            meta["laya_native_raw_score"] = round(native_raw_score, 3)
            meta["evidence_raw_score"] = round(
                max(1.0, min(5.0, native_raw_score + 1.0)), 3
            )
            meta["evidence_score"] = int(round(meta["evidence_raw_score"]))
            meta["trend_direction"] = answers["trend_direction"]["choice"]
            for field in ("hit_policy_signal", "risk_alert"):
                meta[field] = answers[field]["choice"] == "true"
            if not meta.get("policy_verify_signals"):
                meta["hit_policy_signal"] = False
        elif args.mode == "industry":
            meta["signed_score"], meta["direction_uncertainty"] = (
                industry_direction_score(answers["direction"])
            )
            meta["native_score"] = answers["direction_score"]["score"]
        results.append(
            {
                "id": key,
                "input_text": text,
                **meta,
                "answers": answers,
                "model_truncated": bool(prediction["usage"].get("truncated")),
            }
        )
    report = {
        "schema": "laya-research-v1",
        "mode": args.mode,
        "source": str(path.resolve()),
        "input_sha256": digest,
        "model_revision": REVISION if weights_sha256 is None else str(model_dir),
        "weights_sha256": weights_sha256 or WEIGHTS_HASH,
        "laya_version": response["laya_version"],
        "torch_version": response["torch_version"],
        "questions": questions,
        "research_only": True,
        "trade_execution": False,
        "production_allowed": False,
        "gate_unlock": False,
        "count": len(results),
        "rows": results,
    }
    if args.mode == "industry":
        report["score_method"] = "positive_probability_minus_negative_probability"
        report["native_score_method"] = "expected_ordinal_level_0_4"
    elif args.mode == "report-audit":
        report["score_method"] = "continuous_expected_ordinal_level_1_5"
        report["int_score_method"] = "rounded_evidence_raw_score"
        report["summary_field"] = "excluded"
        report["input_sections"] = [
            "title",
            "first_page_excerpt",
            "policy_verify_signals",
        ]
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=list(QUESTIONS))
    parser.add_argument(
        "--input",
        type=Path,
        help="policy candidate JSONL, industry daily JSON or signals.csv",
    )
    parser.add_argument("--raw-root", type=Path, default=OFFICIAL_POLICY_RAW_DIR)
    parser.add_argument(
        "--output", type=Path, required=True, help="new research result JSON"
    )
    parser.add_argument(
        "--limit", type=int, help="first N eligible records, default all"
    )
    parser.add_argument("--start", help="inclusive start date for t-signals")
    parser.add_argument("--end", help="inclusive end date for t-signals")
    parser.add_argument(
        "--target-industry",
        help="also check whether the document mentions this industry",
    )
    args = parser.parse_args()
    if args.mode != "policy" and args.input is None:
        parser.error("--input is required for industry and t-signals")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    if (args.start or args.end) and args.mode != "t-signals":
        parser.error("--start/--end currently apply only to t-signals")
    for option, value in (("--start", args.start), ("--end", args.end)):
        if value:
            try:
                date.fromisoformat(value)
            except ValueError:
                parser.error(f"{option} must be YYYY-MM-DD")
    if args.start and args.end and args.start > args.end:
        parser.error("--start must be on or before --end")
    if args.target_industry and args.mode == "t-signals":
        parser.error("--target-industry applies to documents")
    if args.output.exists():
        parser.error(f"output already exists: {args.output}")
    local = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FinResearch/laya"
    interpreter = Path(
        os.environ.get("LAYA_PYTHON", local / ".venv/Scripts/python.exe")
    )
    if not interpreter.is_file():
        parser.error(
            f"set LAYA_PYTHON to the installed Laya interpreter: {interpreter}"
        )
    report = run(
        args,
        interpreter,
        Path(os.environ.get("LAYA_MODEL_DIR", local / "models" / REVISION)).resolve(),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=args.output.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_text(
            json.dumps(report, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        os.link(
            tmp, args.output
        )  # Atomically publish without replacing a concurrent run.
    finally:
        tmp.unlink(missing_ok=True)
    print(f"{args.mode}: {report['count']} rows -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
