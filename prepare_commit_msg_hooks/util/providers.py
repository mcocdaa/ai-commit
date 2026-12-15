"""Provider adapters isolating vendor-specific API extensions from generic OpenAI transport."""

from __future__ import annotations

import re
from typing import Any


def clean_commit_message(raw_text: str) -> str:
    """Strip reasoning tags and surrounding markdown fences from model output."""
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL | re.IGNORECASE)
    if "</think>" in cleaned.lower():
        cleaned = re.split(r"</think>", cleaned, flags=re.IGNORECASE)[-1]
    cleaned = cleaned.strip()
    cleaned = re.sub(r"^```\w*\n?", "", cleaned)
    cleaned = re.sub(r"\n?```$", "", cleaned)
    return cleaned.strip()


class OpenAICompatibleProvider:
    """Generic OpenAI-compatible chat completions adapter."""

    def enrich_payload(
        self,
        payload: dict[str, Any],
        *,
        api_base_url: str,
        model: str,
        thinking: bool,
        extra_body: dict[str, Any] | None = None,
    ) -> None:
        if extra_body:
            payload.update(extra_body)

    def extract_message(self, message: dict[str, Any]) -> str:
        raw_content = message.get("content")
        return clean_commit_message(raw_content) if isinstance(raw_content, str) else ""


class DeepSeekProvider(OpenAICompatibleProvider):
    """DeepSeek-specific thinking toggle and reasoning_content fallback."""

    def enrich_payload(
        self,
        payload: dict[str, Any],
        *,
        api_base_url: str,
        model: str,
        thinking: bool,
        extra_body: dict[str, Any] | None = None,
    ) -> None:
        is_deepseek_api = "api.deepseek.com" in api_base_url.lower()
        is_deepseek_model = "deepseek" in model.lower()
        if is_deepseek_api:
            payload["thinking"] = {"type": "enabled" if thinking else "disabled"}
        elif thinking and is_deepseek_model:
            payload["thinking"] = {"type": "enabled"}
        super().enrich_payload(
            payload,
            api_base_url=api_base_url,
            model=model,
            thinking=thinking,
            extra_body=extra_body,
        )

    def extract_message(self, message: dict[str, Any]) -> str:
        commit_msg = super().extract_message(message)
        if not commit_msg:
            raw_reasoning = message.get("reasoning_content")
            if isinstance(raw_reasoning, str):
                commit_msg = clean_commit_message(raw_reasoning)
        return commit_msg


def resolve_provider(api_base_url: str, model: str) -> OpenAICompatibleProvider:
    """Select a vendor adapter when base URL or model requires provider-specific handling."""
    if "api.deepseek.com" in api_base_url.lower() or "deepseek" in model.lower():
        return DeepSeekProvider()
    return OpenAICompatibleProvider()
