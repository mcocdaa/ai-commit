"""
AI API calling module for ai-commit-gen.

Uses urllib (stdlib) to call OpenAI-compatible chat completions APIs.
"""

from __future__ import annotations

import ipaddress
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from . import config, providers


def _get_lang_instruction() -> str:
    lang = config.cfg_get("language") or "en"
    return config.LANG_INSTRUCTIONS.get(lang, f"Write the commit message in {lang}.")


def is_local_api_url(api_base_url: str) -> bool:
    """Return True when the configured API endpoint targets a local or LAN host."""
    try:
        hostname = (urllib.parse.urlparse(api_base_url).hostname or "").strip().lower()
    except ValueError:
        return False
    if not hostname:
        return False
    if (
        hostname in ("localhost", "host.docker.internal")
        or hostname.endswith(".local")
        or hostname.endswith(".localhost")
    ):
        return True
    try:
        ip = ipaddress.ip_address(hostname)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_unspecified


def build_chat_payload(
    diff_content: str,
    file_summary: str,
    *,
    branch_name: str = "",
    provider: providers.OpenAICompatibleProvider | None = None,
) -> tuple[str, dict[str, Any], providers.OpenAICompatibleProvider]:
    """Construct the endpoint URL, request JSON payload, and resolved provider adapter."""
    api_base_url = str(config.cfg_get("api_base_url") or "")
    model = str(config.cfg_get("model") or "")
    max_output_tokens = config.cfg_get("max_output_tokens")
    thinking = bool(config.cfg_get("thinking"))
    raw_extra = config.cfg_get("extra_body")
    extra_body: dict[str, Any] | None = raw_extra if isinstance(raw_extra, dict) else None

    lang_instruction = _get_lang_instruction()
    user_prompt_parts: list[str] = []
    if branch_name:
        user_prompt_parts.append(f"Branch: {branch_name}")
    if file_summary:
        user_prompt_parts.append(f"\nChanged files:\n{file_summary}")
    user_prompt_parts.append(f"\nDiff:\n{diff_content}")
    user_prompt_parts.append(f"\n{lang_instruction}")
    user_prompt_parts.append(
        "\nGenerate a single commit message following Conventional Commits format. "
        "Output ONLY the commit message, nothing else."
    )
    user_prompt = "\n".join(user_prompt_parts)

    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": config.SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "max_tokens": max_output_tokens,
        "temperature": 0.3,
    }
    adapter = provider or providers.resolve_provider(api_base_url, model)
    adapter.enrich_payload(
        payload,
        api_base_url=api_base_url,
        model=model,
        thinking=thinking,
        extra_body=extra_body,
    )
    endpoint = f"{api_base_url.rstrip('/')}/chat/completions"
    return endpoint, payload, adapter


def call_ai_api(
    diff_content: str,
    file_summary: str,
    *,
    branch_name: str = "",
    provider: providers.OpenAICompatibleProvider | None = None,
) -> str:
    api_key = str(config.cfg_get("api_key") or "")
    endpoint, payload, adapter = build_chat_payload(
        diff_content,
        file_summary,
        branch_name=branch_name,
        provider=provider,
    )
    request_body = json.dumps(payload)

    config._debug(f"API request body length: {len(request_body)}")
    config._debug(f"\n=== SYSTEM PROMPT ===\n{config.SYSTEM_PROMPT}\n=== END SYSTEM PROMPT ===")
    user_prompt = payload["messages"][1]["content"]
    config._debug(f"\n=== USER PROMPT ===\n{user_prompt}\n=== END USER PROMPT ===")
    config._debug(f"API endpoint: {endpoint}")

    headers: dict[str, str] = {
        "Content-Type": "application/json",
        "User-Agent": f"ai-commit/{config.__version__}",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(
        endpoint,
        data=request_body.encode("utf-8"),
        headers=headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8")
            config._debug(f"HTTP status: {resp.status}")
            config._debug(f"Response body: {body}")
    except urllib.error.HTTPError as exc:
        config._error(f"API request failed (HTTP {exc.code})")
        try:
            err_body = exc.read().decode("utf-8")
            err_data = json.loads(err_body)
            err_msg = err_data.get("error", {}).get("message", "")
            if err_msg:
                config._error(f"Error: {err_msg}")
        except Exception:
            pass
        raise
    except urllib.error.URLError as exc:
        config._error(f"API request failed: {exc.reason}")
        raise

    data = json.loads(body)
    message = (data.get("choices") or [{}])[0].get("message") or {}
    commit_msg = adapter.extract_message(message)

    if not commit_msg:
        config._error("Empty response from AI API")
        raise ValueError("Empty AI response")

    return commit_msg
