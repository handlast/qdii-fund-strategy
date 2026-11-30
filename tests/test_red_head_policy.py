from __future__ import annotations

from pathlib import Path

from core.fund_classification import run_official_policy_reextract
from core.official_policy_probe import (
    ProbeConfig,
    identify_red_head_document,
    make_official_policy_chat,
    run_official_policy_probe,
    select_red_head_candidates,
)


def _moa_html(*, number: str = "农办发〔2026〕1号", title: str = "农业农村部关于开展工作的通知") -> str:
    return f"""
    <html><head><meta name="ArticleTitle" content="{title}"></head>
    <body><div class="content_head"><dl class="tb4">
      <dt>文　　号</dt><dd>{number}</dd>
    </dl></div><div class="gsj_htmlcon_bot"><p>正文内容。</p></div></body></html>
    """


def test_red_head_requires_structured_formal_document_number() -> None:
    decision = identify_red_head_document(
        {"source_id": "moa_policy", "title": "农业农村部关于开展工作的通知"},
        html=_moa_html(),
    )
    assert decision.is_red_head is True
    assert decision.document_number == "农办发〔2026〕1号"
    assert decision.evidence_field == "文号"

    body_only = identify_red_head_document(
        {"source_id": "moa_policy", "title": "农业农村部关于开展工作的通知"},
        html="<html><body><p>产品批准文号：农药123。</p></body></html>",
    )
    assert body_only.is_red_head is False
    assert "structured_document_number_missing" in body_only.reason_codes

    gov = identify_red_head_document(
        {"source_id": "gov_cn_policy", "title": "国务院关于某事项的批复"},
        html="<html><body><div>发文字号：</div><div>国函〔2026〕2号</div></body></html>",
    )
    assert gov.is_red_head is True
    assert gov.document_number == "国函〔2026〕2号"

    unknown_source = identify_red_head_document(
        {"source_id": "news_site", "title": "农业农村部关于开展工作的通知"},
        html=_moa_html(),
    )
    assert unknown_source.is_red_head is False
    assert "source_not_allowlisted" in unknown_source.reason_codes


def test_red_head_selection_is_fail_closed_and_keeps_audit_decisions(tmp_path: Path) -> None:
    candidates = [
        {"candidate_id": "red", "document_snapshot_id": "s-red", "published_at": "2025-01-01", "source_id": "moa_policy", "title": "红头通知", "document_url": "https://www.moa.gov.cn/red.html"},
        {"candidate_id": "plain", "document_snapshot_id": "s-plain", "published_at": "2025-01-02", "source_id": "moa_policy", "title": "普通网页通知", "document_url": "https://www.moa.gov.cn/plain.html"},
    ]
    snapshots = [
        {"snapshot_id": "s-red", "source_id": "moa_policy", "raw_path": "red.html"},
        {"snapshot_id": "s-plain", "source_id": "moa_policy", "raw_path": "plain.html"},
    ]
    (tmp_path / "red.html").write_text(_moa_html(title="红头通知"), encoding="utf-8")
    (tmp_path / "plain.html").write_text("<html><body><p>只有正文，没有文号。</p></body></html>", encoding="utf-8")
    selected, decisions = select_red_head_candidates(
        candidates,
        snapshots,
        snapshot_root=tmp_path,
    )
    assert [item["candidate_id"] for item in selected] == ["red"]
    assert decisions["red"]["is_red_head"] is True
    assert decisions["plain"]["is_red_head"] is False


def test_reextract_never_calls_extractor_for_non_red_head_record(tmp_path: Path) -> None:
    claims = [{"claim_id": f"claim-{index:03d}"} for index in range(500)]
    decisions = {
        claim["claim_id"]: {
            "is_red_head": claim["claim_id"] == "claim-000",
            "decision": "red_head" if claim["claim_id"] == "claim-000" else "not_red_head",
            "reason_codes": ["test"],
            "decision_version": "test",
        }
        for claim in claims
    }
    calls: list[str] = []

    def extractor(claim, _config):
        calls.append(claim["claim_id"])
        return {"status": "completed"}

    summary = run_official_policy_reextract(
        claims,
        extractor=extractor,
        output_path=tmp_path / "red-head.jsonl",
        red_head_decisions=decisions,
    )
    assert summary.complete is True
    assert summary.red_head_count == 1
    assert summary.skipped_non_red_head_count == 499
    assert summary.luna_call_count == 1
    assert calls == ["claim-000"]


def test_official_chat_uses_dedicated_key_and_red_head_probe_filters_before_call(monkeypatch, tmp_path: Path) -> None:
    from types import SimpleNamespace
    import sys

    monkeypatch.setenv("AI_PIXEL_API_KEY", "rotated-key")
    monkeypatch.setenv("LLM_API_KEY", "old-key-must-not-be-used")
    request: dict[str, object] = {}

    class Completions:
        def create(self, **kwargs):
            request.update(kwargs)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"document": {}, "claims": []}'))])

    class OpenAI:
        def __init__(self, **kwargs):
            assert kwargs["api_key"] == "rotated-key"
            self.chat = SimpleNamespace(completions=Completions())

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=OpenAI))
    chat = make_official_policy_chat(ProbeConfig())

    candidates = [
        {"candidate_id": "red", "document_snapshot_id": "s-red", "published_at": "2025-01-01", "source_id": "moa_policy", "title": "红头通知"},
        {"candidate_id": "plain", "document_snapshot_id": "s-plain", "published_at": "2025-01-02", "source_id": "moa_policy", "title": "普通网页通知"},
    ]
    snapshots = [
        {"snapshot_id": "s-red", "source_id": "moa_policy", "raw_path": "red.html", "content_hash": "h-red", "retrieved_at": "2025-01-03", "final_url": "https://www.moa.gov.cn/red.html"},
        {"snapshot_id": "s-plain", "source_id": "moa_policy", "raw_path": "plain.html", "content_hash": "h-plain", "retrieved_at": "2025-01-03", "final_url": "https://www.moa.gov.cn/plain.html"},
    ]
    candidate_path = tmp_path / "candidates.jsonl"
    snapshot_path = tmp_path / "snapshots.jsonl"
    candidate_path.write_text("\n".join(__import__("json").dumps(row, ensure_ascii=False) for row in candidates) + "\n", encoding="utf-8")
    snapshot_path.write_text("\n".join(__import__("json").dumps(row, ensure_ascii=False) for row in snapshots) + "\n", encoding="utf-8")
    (tmp_path / "red.html").write_text(_moa_html(title="红头通知"), encoding="utf-8")
    (tmp_path / "plain.html").write_text("<html><body>普通正文</body></html>", encoding="utf-8")

    summary = run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=tmp_path / "probe.jsonl",
        start=__import__("datetime").date(2025, 1, 1),
        end=__import__("datetime").date(2025, 1, 31),
        sample_size=1,
        excluded_title_terms=(),
        red_head_only=True,
        chat_fn=chat,
        config=ProbeConfig(),
    )
    assert summary.selected_count == 1
    assert summary.gate_status == "passed"
    assert request["model"] == "gpt-5.6-luna"
    output = __import__("json").loads((tmp_path / "probe.jsonl").read_text(encoding="utf-8"))
    assert output["luna_called"] is True


def test_strict_official_chat_rejects_environment_model_or_endpoint_override(monkeypatch) -> None:
    monkeypatch.setenv("AI_PIXEL_API_KEY", "rotated-key")
    monkeypatch.setenv("PROBE_MODEL_OVERRIDE", "other-model")
    from core.official_policy_probe import ProbeError

    try:
        make_official_policy_chat(ProbeConfig(), strict_official=True)
    except ProbeError as exc:
        assert "fixed Luna" in str(exc)
    else:
        raise AssertionError("strict official lane accepted a model override")
