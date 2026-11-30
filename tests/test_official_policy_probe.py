from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.official_policy_probe import (
    PROBE_BASE_URL,
    PROBE_MAX_OUTPUT_TOKENS,
    PROBE_REASONING_EFFORT,
    PROBE_REQUEST_TIMEOUT_SECONDS,
    PROBE_TRANSPORT_RETRIES,
    ProbeError,
    ProbeConfig,
    _document_type_from_title,
    _is_transport_error,
    _make_siliconflow_chat,
    _prompt_system,
    bind_evidence_spans,
    parse_official_policy_html,
    run_official_policy_probe,
    select_probe_candidates,
)
from core.policy_contracts import PolicyClaim


def _html(*, pub_date: str | None = "2024-01-02 00:00:00") -> str:
    pub_meta = f'<meta name="PubDate" content="{pub_date}">' if pub_date else ""
    return f"""
    <html><head>
      <meta name="ArticleTitle" content="农业农村部关于开展试跑工作的通知">
      {pub_meta}
      <meta name="Description" content="文件摘要">
      <script>不要进入正文</script><style>.x {{ display:none }}</style>
    </head><body>
      <nav>不要进入正文</nav>
      <div class="content_head">页面元数据不要进入正文</div>
      <div class="gsj_htmlcon_bot">
        <p>第一段，支持电子行业发展。</p>
        <p>第二段，2025年12月31日前完成。</p>
      </div>
      <footer>不要进入正文</footer>
    </body></html>
    """


def _write_inputs(tmp_path: Path, *, count: int = 1, pub_date: str | None = "2024-01-02 00:00:00"):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    candidate_path = tmp_path / "candidates.jsonl"
    snapshot_path = tmp_path / "snapshots.jsonl"
    candidates = []
    snapshots = []
    for index in range(count):
        candidate_id = f"candidate-{index:03d}"
        snapshot_id = f"snapshot-{index:03d}"
        raw_path = raw_dir / f"{snapshot_id}.html"
        raw_path.write_text(_html(pub_date=pub_date), encoding="utf-8")
        candidates.append(
            {
                "candidate_id": candidate_id,
                "document_snapshot_id": snapshot_id,
                "source_id": "moa_policy",
                "issuer": "农业农村部",
                "document_url": f"https://www.moa.gov.cn/{snapshot_id}.htm",
                "published_at": (date(2024, 1, 1) + timedelta(days=index)).isoformat(),
                "title": f"文件 {index}",
                "research_only": True,
                "official_evidence": False,
            }
        )
        snapshots.append(
            {
                "snapshot_id": snapshot_id,
                "source_id": "moa_policy",
                "issuer": "农业农村部",
                "content_hash": f"content-{index}",
                "retrieved_at": "2026-08-08T02:00:00+00:00",
                "raw_path": str(raw_path.relative_to(tmp_path)),
                "final_url": f"https://www.moa.gov.cn/{snapshot_id}.htm",
            }
        )
    candidate_path.write_text("\n".join(json.dumps(item, ensure_ascii=False) for item in candidates) + "\n", encoding="utf-8")
    snapshot_path.write_text("\n".join(json.dumps(item, ensure_ascii=False) for item in snapshots) + "\n", encoding="utf-8")
    return candidate_path, snapshot_path


def _claim_output(
    *,
    target_raw: str = "电子",
    status: str = "observed",
    evidence: str = "第一段，支持电子行业发展。",
    strength_score: float | None = 6,
    doc_number: str | None = "农办牧〔2024〕1号",
) -> str:
    return json.dumps(
        {
            "document": {
                "doc_number": doc_number,
                "effective_from": None,
                "effective_to": None,
                "total_funding_value": None,
                "total_funding_unit": None,
            },
            "claims": [
                {
                    "target_raw": target_raw,
                    "target_status": "normalized",
                    "action": "支持",
                    "direction": "positive",
                    "instrument": "政策措施",
                    "scope": "行业",
                    "quant_value": None,
                    "quant_unit": None,
                    "deadline": None,
                    "implementation_stage": "发布",
                    "funding_source": None,
                    "evidence_spans": [{"text": evidence}],
                    "extraction_confidence": 0.8,
                    "strength_score": strength_score,
                    "status": status,
                }
            ],
        },
        ensure_ascii=False,
    )


def test_html_cleaning_extracts_metadata_and_exact_body_offsets():
    document = parse_official_policy_html(_html())

    assert document.article_title == "农业农村部关于开展试跑工作的通知"
    assert document.pub_date == "2024-01-02"
    assert document.description == "文件摘要"
    assert "支持电子行业发展" in document.body_text
    assert "不要进入正文" not in document.body_text
    start = document.body_text.index("第一段")
    assert document.body_text[start : start + len("第一段，支持电子行业发展。")] == "第一段，支持电子行业发展。"
    assert len(document.body_hash) == 64


def test_parser_tolerates_mid_body_html_close():
    # gov.cn templates embed </html> before the document body; the parser
    # must keep the body context so the document text is not dropped.
    document = parse_official_policy_html(
        "<html><head><title>测试文件</title></head><body>"
        "<div class='header'>站点头不要进入正文</div>"
        "</html>"
        "<div class='trs_editor_view'>"
        "<p>根据《中华人民共和国动物防疫法》开展检查。</p>"
        "<p>附件：检查名单</p>"
        "</div>"
        "</body></html>"
    )
    assert "根据《中华人民共和国动物防疫法》开展检查。" in document.body_text
    assert "附件：检查名单" in document.body_text
    assert "站点头不要进入正文" not in document.body_text


def test_fixed_sample_is_sorted_uniform_and_deterministic():
    records = [
        {"candidate_id": f"id-{index:03d}", "published_at": (date(2024, 1, 1) + timedelta(days=index)).isoformat(), "title": "普通文件"}
        for index in range(117)
    ]
    records.extend(
        [
            {"candidate_id": "answer", "published_at": "2024-02-01", "title": "答复文件"},
            {"candidate_id": "outside", "published_at": "2025-08-08", "title": "普通文件"},
        ]
    )
    first = select_probe_candidates(records)
    second = select_probe_candidates(list(reversed(records)))
    assert len(first) == 20
    assert first == second
    assert first[0]["candidate_id"] == "id-000"
    assert first[-1]["candidate_id"] == "id-116"
    assert all("答复" not in item["title"] for item in first)


def test_probe_passes_fixed_llm_parameters_and_uses_snapshot_retrieved_at(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "research_probe.jsonl"
    calls: list[dict[str, object]] = []

    def fake_chat(**kwargs: object) -> str:
        calls.append(kwargs)
        return _claim_output()

    summary = run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=fake_chat,
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    assert calls[0]["model"] == "gpt-5.6-luna"
    assert calls[0]["temperature"] == 0.6
    assert calls[0]["top_p"] == 0.95
    assert calls[0]["top_k"] is None
    assert record["retrieved_at"] == "2026-08-08T02:00:00+00:00"
    assert record["document_timestamps"]["available_at"] == record["retrieved_at"]
    claim = record["claims"][0]
    assert claim["status"] == "observed"
    assert claim["strength_score"] == 6
    PolicyClaim.from_dict(claim)
    extraction = record["document_extraction"]
    assert extraction["status"] == "completed"
    assert extraction["doc_number"] == "农办牧〔2024〕1号"
    assert extraction["document_type"] == "通知"
    assert extraction["document_type_source"] == "title_suffix_rule"
    assert extraction["effective_from"] == "2024-01-02"
    assert extraction["effective_from_source"] == "published_at_fallback"
    assert extraction["effective_to"] is None
    assert extraction["effective_to_source"] is None
    assert extraction["total_funding_value"] is None
    assert extraction["total_funding_unit"] is None
    assert extraction["issuer"] == "农业农村部"
    assert extraction["published_at"] == "2024-01-02"
    assert extraction["document_url"].startswith("https://www.moa.gov.cn/")
    assert summary.selected_count == summary.created_count == 1
    assert summary.evidence_mismatch_count == 0


def test_prompt_restricts_direction_types_and_exact_evidence() -> None:
    prompt = _prompt_system()
    assert "对象结构必须是" in prompt
    assert "doc_number" in prompt
    assert "total_funding_unit" in prompt
    assert "direction 只能使用" in prompt
    assert "quant_value 只能是 JSON 数字或 null" in prompt
    assert "strength_score 必须是 0 到 10 的数值" in prompt
    assert "0-2=仅方向性表态" in prompt
    assert "不要把收文主体或发文对象" in prompt
    assert "target_type 只能是 industry 或 actor" in prompt
    assert "字符串字段不能为 null 或空字符串" in prompt
    assert "不能跳过括号或插入语" in prompt
    assert "半角/全角标点必须与正文逐字符一致" in prompt
    assert "必须逐字符复制连续子串" in prompt


def test_model_type_drift_is_ambiguous_but_remains_contract_valid(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "probe.jsonl"
    payload = json.loads(_claim_output())
    payload["claims"][0].update({
        "direction": "to",
        "quant_value": "5月1日12时至9月1日12时",
        "quant_unit": "3月启动，9月底前完成",
        "funding_source": 123,
        "strength_score": 12,
    })
    summary = run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=lambda **_: json.dumps(payload, ensure_ascii=False),
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    claim = record["claims"][0]
    assert summary.evidence_mismatch_count == 0
    assert claim["status"] == "ambiguous"
    assert claim["direction"] == "unknown"
    assert claim["quant_value"] is None
    assert claim["quant_unit"] is None
    assert claim["funding_source"] is None
    assert claim["strength_score"] is None
    assert any("strength_score" in error for error in record["validation_errors"])
    PolicyClaim.from_dict(claim)


def test_env_model_override_is_used_and_recorded(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("PROBE_MODEL_OVERRIDE", "gpt-5.4-mini")
    config = ProbeConfig()
    assert config.model == "gpt-5.4-mini"

    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "probe.jsonl"
    calls: list[dict[str, object]] = []

    def fake_chat(**kwargs: object) -> str:
        calls.append(kwargs)
        return _claim_output()

    run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=fake_chat,
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    assert calls[0]["model"] == "gpt-5.4-mini"
    assert record["model"] == "gpt-5.4-mini"
    assert record["claims"][0]["extractor_version"].startswith("official-policy-policy-claim-v7:gpt-5.4-mini")
    assert record["config"]["model"] == "gpt-5.4-mini"


def test_probe_config_rejects_arbitrary_model(monkeypatch):
    monkeypatch.delenv("PROBE_MODEL_OVERRIDE", raising=False)
    monkeypatch.delenv("PROBE_BASE_URL_OVERRIDE", raising=False)
    with pytest.raises(ProbeError, match="probe configuration is fixed"):
        ProbeConfig(model="gpt-5.2")


def test_probe_config_rejects_non_high_reasoning_effort(monkeypatch):
    monkeypatch.delenv("PROBE_MODEL_OVERRIDE", raising=False)
    monkeypatch.delenv("PROBE_BASE_URL_OVERRIDE", raising=False)
    with pytest.raises(ProbeError, match="probe configuration is fixed"):
        ProbeConfig(reasoning_effort="medium")


def test_env_base_url_override_is_recorded(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("PROBE_BASE_URL_OVERRIDE", "https://open.bigmodel.cn/api/paas/v4")
    monkeypatch.setenv("PROBE_MODEL_OVERRIDE", "GLM-4-Flash-250414")
    config = ProbeConfig()
    assert config.base_url == "https://open.bigmodel.cn/api/paas/v4"
    assert config.model == "GLM-4-Flash-250414"

    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "probe.jsonl"
    calls: list[dict[str, object]] = []

    def fake_chat(**kwargs: object) -> str:
        calls.append(kwargs)
        return _claim_output()

    run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=fake_chat,
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    assert record["model"] == "GLM-4-Flash-250414"
    assert record["config"]["base_url"] == "https://open.bigmodel.cn/api/paas/v4"
    assert record["claims"][0]["extractor_version"].startswith("official-policy-policy-claim-v7:GLM-4-Flash-250414")


def test_siliconflow_client_keeps_timeout_and_output_budget(monkeypatch) -> None:
    init: dict[str, object] = {}
    request: dict[str, object] = {}

    class FakeCompletions:
        def create(self, **kwargs: object):
            request.update(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="[]"))]
            )

    class FakeOpenAI:
        def __init__(self, **kwargs: object):
            init.update(kwargs)
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    chat = _make_siliconflow_chat(ProbeConfig())
    assert init["timeout"] == PROBE_REQUEST_TIMEOUT_SECONDS
    assert init["max_retries"] == 0
    assert chat(system="system", user="user") == "[]"
    assert request["max_tokens"] == PROBE_MAX_OUTPUT_TOKENS
    assert request["temperature"] == 0.6
    assert request["top_p"] == 0.95
    assert request["reasoning_effort"] == PROBE_REASONING_EFFORT
    assert request["extra_body"] == {}
    assert ProbeConfig().to_dict()["reasoning_effort"] == PROBE_REASONING_EFFORT


def test_policy_probe_uses_the_requested_luna_endpoint_and_reasoning_effort(monkeypatch) -> None:
    monkeypatch.delenv("PROBE_BASE_URL_OVERRIDE", raising=False)
    monkeypatch.delenv("PROBE_MODEL_OVERRIDE", raising=False)
    config = ProbeConfig()

    assert PROBE_BASE_URL == "https://ai-pixel.online/v1"
    assert config.base_url == PROBE_BASE_URL
    assert config.model == "gpt-5.6-luna"
    assert config.reasoning_effort == "high"


def test_json_failure_is_recorded_without_guessing(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)

    summary = run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=tmp_path / "probe.jsonl",
        sample_size=1,
        chat_fn=lambda **_: "not json",
    )
    record = json.loads((tmp_path / "probe.jsonl").read_text(encoding="utf-8"))
    assert summary.json_success_count == 0
    assert record["status"] == "failed"
    assert record["claims"] == []
    assert record["raw_model_output"] == "not json"
    assert record["document_extraction"] == {"status": "missing", "reason": record["failure_reason"]}


def test_bad_evidence_cannot_remain_observed(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "probe.jsonl"
    summary = run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=lambda **_: _claim_output(evidence="正文中不存在的证据"),
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    assert summary.evidence_mismatch_count == 1
    assert record["observed_downgraded_indices"] == [0]
    assert record["claims"][0]["status"] == "ambiguous"
    assert record["claims"][0]["evidence_spans"] == []


def test_unknown_target_is_retained_as_temporary_and_effective_date_falls_back(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path, pub_date=None)
    output_path = tmp_path / "probe.jsonl"
    run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=lambda **_: _claim_output(target_raw="未知农业细分行业"),
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    claim = record["claims"][0]
    assert claim["target_raw"] == "未知农业细分行业"
    assert claim["target_status"] == "temporary"
    assert claim["target_id"] is None
    assert record["document_timestamps"]["effective_from"] == "2024-01-01"
    assert record["document_timestamps"]["effective_from_source"] == "published_at_fallback"
    assert record["document_timestamps"]["available_at_source"] == "snapshot.retrieved_at"


def test_probe_rerun_is_idempotent_and_stays_out_of_factor_outputs(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "research" / "probe.jsonl"
    kwargs = {
        "candidate_manifest": candidate_path,
        "snapshot_manifest": snapshot_path,
        "output_path": output_path,
        "sample_size": 1,
        "chat_fn": lambda **_: _claim_output(),
    }
    first = run_official_policy_probe(**kwargs)
    second = run_official_policy_probe(**kwargs)
    assert first.created_count == 1
    assert second.idempotent_count == 1
    assert len(output_path.read_text(encoding="utf-8").splitlines()) == 1
    assert not (tmp_path / "factor").exists()
    assert not (tmp_path / "daily").exists()


def test_probe_resume_reuses_completed_record_without_calling_model(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "research" / "probe.jsonl"
    calls = {"count": 0}

    def chat(**_kwargs):
        calls["count"] += 1
        return _claim_output()

    kwargs = {
        "candidate_manifest": candidate_path,
        "snapshot_manifest": snapshot_path,
        "output_path": output_path,
        "sample_size": 1,
        "chat_fn": chat,
    }
    first = run_official_policy_probe(**kwargs)
    second = run_official_policy_probe(**kwargs)
    assert first.created_count == 1
    assert second.idempotent_count == 1
    assert calls["count"] == 1


def test_probe_uses_candidate_title_when_html_has_no_title(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    html_path = tmp_path / "raw.html"
    html_path.write_text(
        "<html><head><meta name='description' content='正文摘要'></head>"
        "<body><p>支持农业生产。</p></body></html>",
        encoding="utf-8",
    )
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    snapshot["raw_path"] = "raw.html"
    snapshot_path.write_text(json.dumps(snapshot) + "\n", encoding="utf-8")
    output_path = tmp_path / "probe.jsonl"

    run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=lambda **_: _claim_output(),
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    assert record["document"]["ArticleTitle"] == "文件 0"


def test_output_cannot_be_redirected_to_formal_factor_lane(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    with pytest.raises(ProbeError, match="research-only lane"):
        run_official_policy_probe(
            candidate_manifest=candidate_path,
            snapshot_manifest=snapshot_path,
            output_path=tmp_path / "factor" / "daily" / "policy.jsonl",
            sample_size=1,
            chat_fn=lambda **_: "[]",
        )


def test_bind_evidence_rejects_non_exact_text():
    bound, errors = bind_evidence_spans("支持电子行业。", [{"text": "支持电子行业", "start": 1, "end": 7}])
    assert bound == []
    assert errors


def test_document_type_is_derived_from_title_suffix_rule():
    assert _document_type_from_title("农业农村部办公厅关于推介2023年全国农产品“三品一标”典型案例的通知") == "通知"
    assert _document_type_from_title("中国人民银行 农业农村部关于加强金融服务农村改革 推进乡村全面振兴的意见") == "意见"
    assert _document_type_from_title("农业农村部办公厅关于2024年渔政执法案卷评议情况的通报") == "通报"
    assert _document_type_from_title("关于印发《农业农村部中央预算内投资农业建设项目竣工验收管理办法》的通知") == "通知"
    assert _document_type_from_title("关于印发《养殖业节粮行动实施方案》的通知") == "通知"
    assert _document_type_from_title("关于印发×××管理办法（试行）") == "办法"
    assert _document_type_from_title("关于×××的批复") == "批复"
    assert _document_type_from_title("关于×××的函") == "函"
    assert _document_type_from_title("普通文件") is None
    assert _document_type_from_title(None) is None
    assert _document_type_from_title(123) is None


def test_document_extraction_normalizes_funding_effective_dates_and_doc_number(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "probe.jsonl"
    payload = json.loads(_claim_output())
    payload["document"] = {
        "doc_number": "农办牧〔2024〕12号",
        "effective_from": "2024-03-01",
        "effective_to": "2026-03-01",
        "total_funding_value": 5000,
        "total_funding_unit": "万元",
    }
    run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=lambda **_: json.dumps(payload, ensure_ascii=False),
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    extraction = record["document_extraction"]
    assert extraction["status"] == "completed"
    assert extraction["doc_number"] == "农办牧〔2024〕12号"
    assert extraction["effective_from"] == "2024-03-01"
    assert extraction["effective_from_source"] == "model_extraction"
    assert extraction["effective_to"] == "2026-03-01"
    assert extraction["effective_to_source"] == "model_extraction"
    assert extraction["total_funding_value"] == 5000
    assert extraction["total_funding_unit"] == "万元"
    assert record["validation_ok"] is True


def test_document_extraction_clears_invalid_values_with_review_errors(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "probe.jsonl"
    payload = json.loads(_claim_output())
    payload["document"] = {
        "doc_number": 12345,
        "effective_from": "2024-03-01",
        "effective_to": "2023-01-01",
        "total_funding_value": "5亿元",
        "total_funding_unit": "亿美元",
    }
    run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=lambda **_: json.dumps(payload, ensure_ascii=False),
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    extraction = record["document_extraction"]
    assert extraction["doc_number"] is None
    assert extraction["effective_from"] == "2024-03-01"
    assert extraction["effective_to"] is None
    assert extraction["effective_to_source"] is None
    assert extraction["total_funding_value"] is None
    assert extraction["total_funding_unit"] is None
    errors = "\n".join(record["validation_errors"])
    assert "doc_number was cleared" in errors
    assert "effective_to from model precedes effective_from" in errors
    assert "total_funding_value was cleared" in errors
    assert "total_funding_unit was cleared" in errors
    assert record["validation_ok"] is False


def test_missing_document_block_is_recorded_without_blocking_claims(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "probe.jsonl"
    payload = json.loads(_claim_output())
    del payload["document"]
    run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=lambda **_: json.dumps(payload, ensure_ascii=False),
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    assert record["status"] == "completed"
    assert record["json_parse_ok"] is True
    assert record["document_extraction"]["status"] == "missing"
    assert record["claims"][0]["status"] == "observed"
    assert any("document_extraction is missing" in error for error in record["validation_errors"])
    assert record["validation_ok"] is False


def test_v3_plain_array_output_is_a_hard_failure(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "probe.jsonl"
    payload = json.loads(_claim_output())
    run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=lambda **_: json.dumps(payload["claims"], ensure_ascii=False),
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    assert record["status"] == "failed"
    assert record["json_parse_ok"] is False
    assert record["claims"] == []
    assert record["document_extraction"]["status"] == "missing"


def test_invalid_strength_score_is_cleared_without_downgrading_evidence(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "probe.jsonl"
    run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=lambda **_: _claim_output(status="observed", strength_score=99),
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    claim = record["claims"][0]
    assert claim["strength_score"] is None
    assert claim["status"] == "observed"
    assert any("strength_score" in error for error in record["validation_errors"])
    PolicyClaim.from_dict(claim)


def test_actor_target_is_relabeled_with_review_hints(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "probe.jsonl"
    run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=lambda **_: _claim_output(target_raw="各地", strength_score=9),
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    claim = record["claims"][0]
    assert claim["target_type"] == "actor"
    assert claim["target_raw"] == "各地"
    hints = claim["attributes"]["review_hints"]
    assert any("administrative actor" in hint for hint in hints)
    assert any("strength_score >= 8" in hint for hint in hints)
    PolicyClaim.from_dict(claim)


def test_actor_suffix_and_model_target_type_are_kept(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "probe.jsonl"
    payload = json.loads(_claim_output(target_raw="抽检任务承担单位", strength_score=5))
    payload["claims"][0]["target_type"] = "sector"
    run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=lambda **_: json.dumps(payload, ensure_ascii=False),
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    claim = record["claims"][0]
    assert claim["target_type"] == "sector"
    assert claim["target_raw"] == "抽检任务承担单位"
    assert "review_hints" not in claim["attributes"]
    PolicyClaim.from_dict(claim)


def test_industry_target_keeps_industry_type_without_actor_hint(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "probe.jsonl"
    run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=lambda **_: _claim_output(target_raw="水稻抛秧机", strength_score=5),
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    claim = record["claims"][0]
    assert claim["target_type"] == "industry"
    assert "review_hints" not in claim["attributes"]
    PolicyClaim.from_dict(claim)


def test_known_industry_target_stays_normalized_industry(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "probe.jsonl"
    run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=lambda **_: _claim_output(target_raw="农林牧渔", strength_score=7),
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    claim = record["claims"][0]
    assert claim["target_type"] == "industry"
    assert claim["target_status"] == "normalized"
    assert claim["target_id"] == "农林牧渔"
    PolicyClaim.from_dict(claim)


class APIConnectionError(Exception):
    """Duck-typed stand-in for the OpenAI SDK transport error."""


class _APIStatusError(Exception):
    def __init__(self, status_code: int):
        super().__init__(f"Error code: {status_code}")
        self.status_code = status_code


def test_transport_error_detection():
    assert _is_transport_error(APIConnectionError("Connection error."))
    assert _is_transport_error(_APIStatusError(429))
    assert _is_transport_error(_APIStatusError(502))
    assert not _is_transport_error(_APIStatusError(401))
    assert not _is_transport_error(ValueError("boom"))


def test_transport_error_is_retried_and_records_retry_count(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("core.official_policy_probe.PROBE_RETRY_BACKOFF_SECONDS", 0.0)
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "probe.jsonl"
    calls: list[dict[str, object]] = []

    def flaky_chat(**kwargs: object) -> str:
        calls.append(kwargs)
        if len(calls) == 1:
            raise APIConnectionError("Connection error.")
        return _claim_output()

    run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=flaky_chat,
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    assert len(calls) == 2
    assert record["status"] == "completed"
    assert record["transport_retry_count"] == 1
    assert record["claims"][0]["status"] == "observed"


def test_persistent_transport_error_fails_after_bounded_retries(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("core.official_policy_probe.PROBE_RETRY_BACKOFF_SECONDS", 0.0)
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "probe.jsonl"
    calls: list[dict[str, object]] = []

    def always_down(**kwargs: object) -> str:
        calls.append(kwargs)
        raise _APIStatusError(502)

    run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=always_down,
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    assert len(calls) == PROBE_TRANSPORT_RETRIES + 1
    assert record["status"] == "failed"
    assert record["transport_retry_count"] == PROBE_TRANSPORT_RETRIES
    assert "llm_or_json_failed" in record["failure_reason"]


def test_json_parse_failure_is_not_retried(tmp_path: Path):
    candidate_path, snapshot_path = _write_inputs(tmp_path)
    output_path = tmp_path / "probe.jsonl"
    calls: list[dict[str, object]] = []

    def bad_json(**kwargs: object) -> str:
        calls.append(kwargs)
        raise ProbeError("JSON parse failed: Expecting value")

    run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=output_path,
        sample_size=1,
        chat_fn=bad_json,
    )
    record = json.loads(output_path.read_text(encoding="utf-8"))
    assert len(calls) == 1
    assert record["status"] == "failed"
    assert record["transport_retry_count"] == 0
    assert record["json_parse_ok"] is False
