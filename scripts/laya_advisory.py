"""Rank public research for human review using a frozen Laya snapshot."""

import argparse
import json
from datetime import date, timedelta
from urllib.parse import urlsplit

if __package__:
    from .laya_daily_digest import (
        DEFAULT_INPUT,
        EVIDENCE_THRESHOLD,
        RISK_THRESHOLD,
        ROOT,
        load_reports,
    )
else:
    from laya_daily_digest import (
        DEFAULT_INPUT,
        EVIDENCE_THRESHOLD,
        RISK_THRESHOLD,
        ROOT,
        load_reports,
    )

PUBLIC_INDEX = ROOT / "reports/laya_finetune/full3000/labels.jsonl"
OUT = ROOT / "reports/laya_advisory"
LOOKBACK_DAYS = 7
REVIEW_BUDGET = 5


def load_public_index(path):
    sources = {}
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                row = json.loads(line)
                key = row["report_id"]
                source = date.fromisoformat(row["published_at"][:10]), row["source_url"]
                if key in sources and sources[key] != source:
                    raise ValueError(f"Conflicting public source for {key}")
                sources[key] = source
    return sources


def assess(reports, sources, as_of):
    start = as_of - timedelta(days=LOOKBACK_DAYS)
    eligible = {}
    rejected = 0
    for report in reports:
        published = report["_published_date"]
        if not start <= published < as_of:
            continue
        key = report["report_id"]
        source_day, url = sources.get(key, (None, ""))
        parsed = urlsplit(url)
        if (
            published != source_day
            or parsed.scheme != "https"
            or parsed.netloc != "pdf.dfcfw.com"
            or key not in parsed.path
        ):
            rejected += 1
            continue
        if key in eligible:
            raise ValueError(f"Duplicate eligible prediction for {key}")
        eligible[key] = report, url

    # Use the same eligible corpus and reading budget on both sides.
    recency = sorted(
        eligible,
        key=lambda key: (-eligible[key][0]["_published_date"].toordinal(), key),
    )[:REVIEW_BUDGET]
    ranked = sorted(
        (
            key
            for key in eligible
            if eligible[key][0]["_evidence_score"] >= EVIDENCE_THRESHOLD
        ),
        key=lambda key: (
            -(eligible[key][0]["_risk_probability"] >= RISK_THRESHOLD),
            -eligible[key][0]["_evidence_score"],
            key,
        ),
    )[:REVIEW_BUDGET]
    rows = []
    for key in ranked:
        report, url = eligible[key]
        rows.append(
            {
                "report_id": key,
                "title": report["title"],
                "published_at": report["_published_date"].isoformat(),
                "public_source": url,
                "model_direction": report["_trend_direction"],
                "model_evidence_score": str(report["_evidence_score"]),
                "model_risk_flag": report["_risk_probability"] >= RISK_THRESHOLD,
                "market_surprise": None,
            }
        )
    return {
        "scope": "research_only",
        "sample": "historical_saved_predictions",
        "as_of": as_of.isoformat(),
        "as_of_basis": "publication_date_only",
        "predictive_value_validated": False,
        "lookback_days": LOOKBACK_DAYS,
        "review_budget": REVIEW_BUDGET,
        "eligible_public_reports": len(eligible),
        "rejected_public_source_rows": rejected,
        "recommendation": "人工复核" if rows else "证据不足",
        "market_surprise_status": "缺历史一致预期，未验证超预期",
        "recency_baseline": [
            {"report_id": key, "public_source": eligible[key][1]} for key in recency
        ],
        "review_candidates": rows,
        "additional_candidate_ids": [key for key in ranked if key not in recency],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", required=True, type=date.fromisoformat)
    args = parser.parse_args()
    result = assess(
        load_reports(DEFAULT_INPUT), load_public_index(PUBLIC_INDEX), args.as_of
    )
    output = OUT / f"{args.as_of.isoformat()}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(output)


if __name__ == "__main__":
    main()
