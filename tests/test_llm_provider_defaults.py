from __future__ import annotations


def test_default_openai_lane_uses_siliconflow_glm() -> None:
    from core import llm_provider

    assert (
        llm_provider._PROVIDERS["openai"]["base_url"] == "https://api.siliconflow.cn/v1"
    )
    assert llm_provider._PROVIDERS["openai"]["model"] == "THUDM/GLM-4-9B-0414"


def test_siliconflow_key_precedes_legacy_openai_key(monkeypatch) -> None:
    from core import llm_provider

    monkeypatch.setenv("SILICONFLOW_API_KEY", "siliconflow-test-key")
    monkeypatch.setenv("OPENAI_API_KEY", "legacy-openai-test-key")
    assert llm_provider._get("api_key", "openai") == "siliconflow-test-key"


def test_llm_env_overrides_root_env_without_overriding_process_env(
    monkeypatch, tmp_path
) -> None:
    from core import llm_provider

    (tmp_path / "llm").mkdir()
    (tmp_path / ".env").write_text("LLM_MODEL=root-model\n", encoding="utf-8")
    (tmp_path / "llm/.env").write_text("LLM_MODEL=llm-model\n", encoding="utf-8")
    monkeypatch.delenv("LLM_MODEL", raising=False)

    llm_provider._load_env_files(tmp_path)

    assert llm_provider.os.environ["LLM_MODEL"] == "llm-model"

    monkeypatch.setenv("LLM_MODEL", "process-model")
    llm_provider._load_env_files(tmp_path)
    assert llm_provider.os.environ["LLM_MODEL"] == "process-model"


def test_openai_lane_keeps_generic_key_fallback(monkeypatch) -> None:
    from core import llm_provider

    monkeypatch.delenv("SILICONFLOW_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(llm_provider, "PROVIDER", "openai")
    monkeypatch.setenv("LLM_API_KEY", "generic-test-key")
    assert llm_provider._get("api_key", "openai") == "generic-test-key"


def test_official_lane_accepts_the_approved_speed_endpoint(monkeypatch) -> None:
    from types import SimpleNamespace
    import sys

    from core.official_policy_probe import ProbeConfig, make_official_policy_chat

    init: dict[str, object] = {}
    http_init: dict[str, object] = {}

    class FakeHttpClient:
        def __init__(self, **kwargs: object):
            http_init.update(kwargs)

    class FakeOpenAI:
        def __init__(self, **kwargs: object):
            init.update(kwargs)

    monkeypatch.setenv("AI_PIXEL_API_KEY", "test-ai-pixel-key")
    monkeypatch.setenv("PROBE_BASE_URL_OVERRIDE", "https://speed.ai-pixel.online/v1")
    monkeypatch.delenv("PROBE_MODEL_OVERRIDE", raising=False)
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    monkeypatch.setitem(sys.modules, "httpx", SimpleNamespace(Client=FakeHttpClient))

    config = ProbeConfig()
    make_official_policy_chat(config, strict_official=True)

    assert config.base_url == "https://speed.ai-pixel.online/v1"
    assert init["base_url"] == "https://speed.ai-pixel.online/v1"
    assert http_init["trust_env"] is False
