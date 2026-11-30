"""Mine research-only factor formula proposals from an official-policy probe manifest.

Reads a probe JSONL (e.g. the v6 gpt-5.6-luna run), matches claims against a
small set of hand-picked policy themes, and emits FactorProposal records that
pass ``validate(for_submission=True)``.  Output stays in the research_probe
lane; nothing is written to ``policy_store`` and no factor is registered.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.policy_contracts import FactorProposal, content_digest  # noqa: E402

PROBE_MODEL = "gpt-5.6-luna"
PROMPT_VERSION = "official-policy-policy-claim-v7"

# Each theme is a hand-picked policy cluster.  Keywords match against the
# claim's target_raw, action and instrument.  operator_spec uses the
# restricted DSL over REGISTERED_POLICY_CLAIM_FIELDS only.
THEMES: list[dict[str, object]] = [
    {
        "family": "agri_machinery_subsidy",
        "factor_name": "农机报废更新补贴强度",
        "domain": "policy_theme",
        "entity_level": "industry",
        "keywords": ["水稻抛秧机", "采棉机", "农用北斗辅助驾驶系统", "田间作业监测终端", "植保无人机", "报废更新补贴", "补贴标准", "补贴额"],
        "operator_spec": {"operator": "sum", "inputs": ["strength_score"]},
        "expected_direction": 1,
        "rationale": (
            "超长期特别国债资金支持的农机报废更新补贴：水稻抛秧机按不超过50%提高补贴标准、"
            "单台最高不超过3万元，采棉机单台最高补贴由6万元提高到8万元，农用北斗/植保无人机"
            "按50%提高。政策强度=主题内主张 strength_score 之和，资金类信号越集中越强，"
            "预期对农机及北斗/无人机产业链为正向。"
        ),
    },
    {
        "family": "feed_substitution",
        "factor_name": "养殖业节粮与饲料替代强度",
        "domain": "policy_theme",
        "entity_level": "industry",
        "keywords": ["豆粕", "非粮饲料", "优质饲草", "饲料", "餐桌剩余食物", "节粮", "饲草"],
        "operator_spec": {"operator": "mean", "inputs": ["strength_score"]},
        "expected_direction": 1,
        "rationale": (
            "《养殖业节粮行动实施方案》量化指标：全国养殖业饲料中粮食用量占比降至60%、"
            "豆粕占比降至10%、非粮饲料资源产能1000万吨、优质饲草新增4000万吨。"
            "主题平均强度代表政策推进力度，预期利好饲料原料替代（微生物蛋白/杂粕）产业链。"
        ),
    },
    {
        "family": "agri_input_supervision",
        "factor_name": "农资监管收紧强度",
        "domain": "policy_theme",
        "entity_level": "industry",
        "keywords": ["监督抽查", "抽检", "不合格产品", "瘦肉精", "取消资格", "立案查处", "依法处罚", "假、劣兽药", "违法"],
        "operator_spec": {"operator": "mean", "inputs": ["strength_score"]},
        "expected_direction": -1,
        "rationale": (
            "肥料监督抽查连续两年（2024/2025，24省、246个样品）、兽药监督抽检3个计划、"
            "瘦肉精严打、核验不合格取消资格。主题平均强度代表监管收紧力度，"
            "预期提高农资/养殖合规成本，对不合规主体为负向。"
        ),
    },
]


def match_theme_claims(claims: list[dict], keywords: list[str]) -> list[dict]:
    """Return observed claims whose target_raw/action/instrument hit a keyword."""

    hits: list[dict] = []
    for claim in claims:
        if claim.get("status") != "observed":
            continue
        haystack = " ".join(
            str(claim.get(field) or "")
            for field in ("target_raw", "action", "instrument")
        )
        if any(keyword in haystack for keyword in keywords):
            hits.append(claim)
    return hits


def build_proposal(
    theme: dict,
    *,
    claims: list[dict],
    model_version: str = PROBE_MODEL,
    prompt_version: str = PROMPT_VERSION,
) -> FactorProposal:
    claim_refs = sorted(claim["claim_id"] for claim in claims)
    payload = {
        "factor_name": theme["factor_name"],
        "domain": theme["domain"],
        "family": theme["family"],
        "entity_level": theme["entity_level"],
        "inputs": ["strength_score", "target_raw", "target_type", "direction"],
        "operator_spec": theme["operator_spec"],
        "parameters": {
            "match_fields": ["target_raw", "action", "instrument"],
            "keywords": theme["keywords"],
        },
        "target_selector": {"match": "target_raw", "contains_any": theme["keywords"]},
        "availability_rule": {"min_claims": 3, "min_documents": 1},
        "expected_direction": theme["expected_direction"],
        "origin": "llm_document",
        "claim_refs": claim_refs,
        "rationale": theme["rationale"],
        "model_version": model_version,
        "prompt_version": prompt_version,
        "status": "research_candidate",
    }
    proposal_id = "proposal:" + content_digest(payload)[:24]
    return FactorProposal(proposal_id=proposal_id, version=1, conversation_ref=None, **payload)


def main() -> int:
    parser = argparse.ArgumentParser(description="Mine research-only factor formula proposals from a probe manifest")
    parser.add_argument("--input", type=Path, default=Path("data/raw/policy/official/research_probe/official_policy_gpt56_luna.v7.jsonl"))
    parser.add_argument("--output", type=Path, default=Path("data/raw/policy/official/research_probe/official_policy_gpt56_luna.v7.factor_proposals.v1.jsonl"))
    args = parser.parse_args()

    records = [json.loads(line) for line in args.input.read_text(encoding="utf-8").splitlines() if line.strip()]
    claims = [claim for record in records for claim in record.get("claims", [])]

    proposals: list[dict] = []
    for theme in THEMES:
        matched = match_theme_claims(claims, theme["keywords"])
        proposal = build_proposal(theme, claims=matched)
        proposal.validate(for_submission=True)
        proposals.append(proposal.to_dict())
        scores = [claim.get("strength_score") or 0 for claim in matched]
        print(
            f"{theme['family']}: {len(matched)} claims | "
            f"strength sum={sum(scores):.1f} mean={sum(scores)/len(scores) if scores else 0:.2f} | "
            f"docs={len({claim['doc_id'] for claim in matched})} | proposal_id={proposal.proposal_id}"
        )
        for claim in matched:
            print(f"    {claim['target_raw'][:30]} | {claim['action'][:24]} | strength={claim.get('strength_score')}")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in proposals) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {len(proposals)} proposals -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
