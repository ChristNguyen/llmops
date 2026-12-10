"""LiteLLM adapter of the input rules: block injection, mask personal data.

Runs inside the gateway before a request reaches any model. Only the labels of
what was found are logged, never the text.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException
from litellm.integrations.custom_guardrail import CustomGuardrail
from llmops_rules import is_injection, mask

logger = logging.getLogger("llmops.guardrail")

# System prompts are written by the application owner; user text and tool output are not.
_UNTRUSTED_ROLES = frozenset({"user", "tool"})


def _rewrite(content: Any, transform: Callable[[str], str]) -> Any:
    """Apply ``transform`` to the text of a string or multi-part message content."""
    if isinstance(content, str):
        return transform(content)
    if isinstance(content, list):
        return [
            {**part, "text": transform(part["text"])}
            if isinstance(part, dict) and isinstance(part.get("text"), str)
            else part
            for part in content
        ]
    return content


class LlmopsGuardrail(CustomGuardrail):
    """Pre-call check configured with ``default_on`` for every tenant."""

    async def async_pre_call_hook(
        self, user_api_key_dict: Any, cache: Any, data: dict[str, Any], call_type: str
    ) -> dict[str, Any]:
        found: list[str] = []

        def clean(role: str) -> Callable[[str], str]:
            def transform(text: str) -> str:
                if role in _UNTRUSTED_ROLES and is_injection(text):
                    logger.warning("blocked a prompt-injection attempt")
                    raise HTTPException(
                        status_code=400, detail={"error": "blocked by guardrail: prompt injection"}
                    )
                masked, labels = mask(text)
                found.extend(labels)
                return masked

            return transform

        for message in data.get("messages") or []:
            message["content"] = _rewrite(message.get("content"), clean(message.get("role", "")))
        if isinstance(data.get("input"), str):
            data["input"] = clean("user")(data["input"])
        elif isinstance(data.get("input"), list):
            data["input"] = [
                clean("user")(item) if isinstance(item, str) else item for item in data["input"]
            ]
        if found:
            logger.info("masked personal data: %s", ",".join(sorted(set(found))))
        return data
