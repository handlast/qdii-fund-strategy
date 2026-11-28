"""LLM 服务商路由 — 改这里即全局生效。

用法：
    from core.llm_provider import get_provider, chat
    response = chat("你是量化分析师", "当前美债收益率4.5%...")

环境变量覆盖（优先级最高）：
    LLM_PROVIDER=openai|anthropic|ollama|deepseek
    LLM_MODEL=模型名
    LLM_BASE_URL=接口地址
    LLM_API_KEY=密钥（默认 provider）
    SILICONFLOW_API_KEY=密钥（SiliconFlow）
    OPENAI_API_KEY=密钥（显式 openai provider）
    ANTHROPIC_API_KEY=密钥（显式 anthropic provider）
    DEEPSEEK_API_KEY=密钥（显式 deepseek provider）

注意：api_key 不硬编码在代码中，必须通过环境变量 LLM_API_KEY 传入。
"""

from __future__ import annotations

import logging
import os
from abc import ABC, abstractmethod
from pathlib import Path


# 加载 .env：进程环境 > llm/.env > 项目根 .env
def _load_env_files(root: Path) -> None:
    try:
        from dotenv import dotenv_values
    except ImportError:
        return
    values = {}
    for env_path in (root / ".env", root / "llm/.env"):
        if env_path.exists():
            values.update(dotenv_values(env_path))
    for key, value in values.items():
        if value is not None:
            os.environ.setdefault(key, value)


_load_env_files(Path(__file__).resolve().parent.parent)

log = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
# 默认配置 — 环境变量 > 这里的默认值
# ══════════════════════════════════════════════════════════════════════════════

_PROVIDERS: dict[str, dict[str, str]] = {
    "openai": {
        "base_url": "https://api.siliconflow.cn/v1",
        "api_key": "",  # 必须通过 LLM_API_KEY 环境变量传入
        "api_key_env": "SILICONFLOW_API_KEY",
        "model": "THUDM/GLM-4-9B-0414",
    },
    "anthropic": {
        "base_url": "",
        "api_key": "",  # 必须通过 LLM_API_KEY 环境变量传入
        "api_key_env": "ANTHROPIC_API_KEY",
        "model": "claude-sonnet-4-20250514",
    },
    "ollama": {
        "base_url": "http://localhost:11434/v1",
        "api_key": "ollama",
        "model": "gemma4:e2b-it-qat",
    },
    "deepseek": {
        "base_url": "https://api.deepseek.com",
        "api_key": "",
        "api_key_env": "DEEPSEEK_API_KEY",
        "model": "deepseek-v4-pro",
    },
}

# 当前使用 — 环境变量覆盖
PROVIDER: str = os.environ.get("LLM_PROVIDER", "openai")
if PROVIDER not in _PROVIDERS:
    raise ValueError(f"不支持的 LLM_PROVIDER: {PROVIDER}")
MODEL: str = os.environ.get("LLM_MODEL", _PROVIDERS[PROVIDER]["model"])


def _get(key: str, provider: str | None = None) -> str:
    """从 provider 专属环境变量或默认 provider 环境变量取值。"""
    target = provider or PROVIDER
    config = _PROVIDERS.get(target, {})
    provider_env = config.get(f"{key}_env", "")
    provider_envs = [provider_env] if provider_env else []
    if key == "api_key" and target == "openai":
        # SiliconFlow is the default OpenAI-compatible lane; retain the
        # conventional OpenAI and generic names as explicit fallbacks.
        provider_envs.extend(("SILICONFLOW_API_KEY", "OPENAI_API_KEY"))
    for env_name in dict.fromkeys(provider_envs):
        value = os.environ.get(env_name)
        if value:
            return value

    if target == PROVIDER:
        generic_env = {
            "base_url": "LLM_BASE_URL",
            "api_key": "LLM_API_KEY",
            "model": "LLM_MODEL",
        }.get(key, "")
        if generic_env:
            value = os.environ.get(generic_env)
            if value:
                return value

    fallback = config.get(key, "")
    if key == "api_key" and not fallback and target != "ollama":
        key_env = config.get("api_key_env", "LLM_API_KEY")
        generic_fallback = (
            " 或 LLM_API_KEY" if target == PROVIDER and key_env != "LLM_API_KEY" else ""
        )
        log.warning("未设置 %s%s，%s 调用可能失败", key_env, generic_fallback, target)
    return fallback


def get_model(name: str | None = None) -> str:
    """返回指定 provider 的模型名，显式 provider 不继承全局模型。"""
    return _get("model", name)


# ══════════════════════════════════════════════════════════════════════════════
# Provider 实现
# ══════════════════════════════════════════════════════════════════════════════


class LLMProvider(ABC):
    @abstractmethod
    def chat(
        self,
        system: str,
        user: str,
        model: str,
        temperature: float,
        top_p: float = 1.0,
        top_k: int | None = None,
    ) -> str: ...


class AnthropicProvider(LLMProvider):
    def __init__(self, api_key: str, base_url: str | None = None) -> None:
        import anthropic

        kwargs: dict[str, object] = {"api_key": api_key}
        if base_url:
            kwargs["base_url"] = base_url
        self._client = anthropic.Anthropic(**kwargs)

    def chat(
        self,
        system: str,
        user: str,
        model: str = MODEL,
        temperature: float = 0.3,
        top_p: float = 1.0,
        top_k: int | None = None,
    ) -> str:
        resp = self._client.messages.create(
            model=model,
            max_tokens=2048,
            temperature=temperature,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        return resp.content[0].text


class OpenAIProvider(LLMProvider):
    def __init__(self, api_key: str, base_url: str | None = None) -> None:
        from openai import OpenAI

        kwargs: dict[str, object] = {"api_key": api_key}
        if base_url:
            kwargs["base_url"] = base_url
        self._client = OpenAI(**kwargs)

    def chat(
        self,
        system: str,
        user: str,
        model: str = "gpt-4o",
        temperature: float = 0.3,
        top_p: float = 1.0,
        top_k: int | None = None,
    ) -> str:
        extra = {"top_k": top_k} if top_k is not None else {}
        resp = self._client.chat.completions.create(
            model=model,
            max_tokens=8192,
            temperature=temperature,
            top_p=top_p,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            extra_body=extra,
        )
        msg = resp.choices[0].message
        # 推理模型（如 MiMo）可能把内容放在 reasoning_content 而非 content
        return msg.content or msg.reasoning_content or ""


# ══════════════════════════════════════════════════════════════════════════════
# 工厂
# ══════════════════════════════════════════════════════════════════════════════


def get_provider(name: str | None = None) -> LLMProvider:
    """根据配置创建 LLM provider 实例。"""
    provider_name = name or PROVIDER
    api_key = _get("api_key", provider_name)
    base_url = _get("base_url", provider_name) or None
    key_env = _PROVIDERS.get(provider_name, {}).get("api_key_env", "LLM_API_KEY")
    generic_fallback = (
        " 或 LLM_API_KEY"
        if provider_name == PROVIDER and key_env != "LLM_API_KEY"
        else ""
    )
    if provider_name == "anthropic":
        if not api_key:
            raise RuntimeError(f"缺少 {key_env}{generic_fallback} 环境变量")
        return AnthropicProvider(api_key=api_key, base_url=base_url)
    if provider_name in ("openai", "ollama", "deepseek"):
        if provider_name != "ollama" and not api_key:
            raise RuntimeError(f"缺少 {key_env}{generic_fallback} 环境变量")
        return OpenAIProvider(api_key=api_key or "ollama", base_url=base_url)
    raise ValueError(
        f"不支持的 provider: {provider_name}，可选: {list(_PROVIDERS.keys())}"
    )


def chat(
    system: str,
    user: str,
    model: str | None = None,
    temperature: float = 0.3,
    top_p: float = 1.0,
    top_k: int | None = None,
) -> str:
    """快捷调用：自动使用文件顶部配置的 provider 和 model。"""
    provider = get_provider()
    return provider.chat(
        system=system,
        user=user,
        model=model or get_model(),
        temperature=temperature,
        top_p=top_p,
        top_k=top_k,
    )
