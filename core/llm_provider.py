"""LLM 服务商路由 — 改这里即全局生效。

用法：
    from core.llm_provider import get_provider, chat
    response = chat("你是量化分析师", "当前美债收益率4.5%...")
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod


# ══════════════════════════════════════════════════════════════════════════════
# 默认配置 — 直接改这里
# ══════════════════════════════════════════════════════════════════════════════

PROVIDER: str = "openai"                                         # "anthropic" 或 "openai"
MODEL: str = "mimo-v2.5-pro"                                     # 默认模型

ANTHROPIC_BASE_URL: str | None = None
ANTHROPIC_API_KEY: str = os.environ.get("ANTHROPIC_API_KEY", "")

OPENAI_BASE_URL: str | None = "https://token-plan-cn.xiaomimimo.com/v1"
OPENAI_API_KEY: str = os.environ.get("OPENAI_API_KEY", "tp-c0cgpfct14yz2sqlg4wur0aq36z9iinqgui34mvvdiwht6na")


# ══════════════════════════════════════════════════════════════════════════════
# Provider 实现
# ══════════════════════════════════════════════════════════════════════════════

class LLMProvider(ABC):
    @abstractmethod
    def chat(self, system: str, user: str, model: str, temperature: float) -> str: ...


class AnthropicProvider(LLMProvider):
    def __init__(self, api_key: str, base_url: str | None = None) -> None:
        import anthropic
        kwargs: dict[str, object] = {"api_key": api_key}
        if base_url:
            kwargs["base_url"] = base_url
        self._client = anthropic.Anthropic(**kwargs)

    def chat(self, system: str, user: str, model: str = MODEL, temperature: float = 0.3) -> str:
        resp = self._client.messages.create(
            model=model, max_tokens=2048, temperature=temperature,
            system=system, messages=[{"role": "user", "content": user}],
        )
        return resp.content[0].text


class OpenAIProvider(LLMProvider):
    def __init__(self, api_key: str, base_url: str | None = None) -> None:
        from openai import OpenAI
        kwargs: dict[str, object] = {"api_key": api_key}
        if base_url:
            kwargs["base_url"] = base_url
        self._client = OpenAI(**kwargs)

    def chat(self, system: str, user: str, model: str = "gpt-4o", temperature: float = 0.3) -> str:
        resp = self._client.chat.completions.create(
            model=model, max_tokens=8192, temperature=temperature,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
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
    if provider_name == "anthropic":
        if not ANTHROPIC_API_KEY:
            raise RuntimeError("缺少 ANTHROPIC_API_KEY 环境变量")
        return AnthropicProvider(api_key=ANTHROPIC_API_KEY, base_url=ANTHROPIC_BASE_URL)
    if provider_name == "openai":
        if not OPENAI_API_KEY:
            raise RuntimeError("缺少 OPENAI_API_KEY 环境变量")
        return OpenAIProvider(api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL)
    raise ValueError(f"不支持的 provider: {provider_name}，可选: anthropic, openai")


def chat(system: str, user: str, model: str | None = None, temperature: float = 0.3) -> str:
    """快捷调用：自动使用文件顶部配置的 provider 和 model。"""
    provider = get_provider()
    return provider.chat(system=system, user=user, model=model or MODEL, temperature=temperature)
