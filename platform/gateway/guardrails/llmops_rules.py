"""Pure input rules of the gateway guardrail: mask personal data, spot injection.

Pattern-based by design: cheap, predictable and testable. It catches common
formats and well-known phrasings, not paraphrased or encoded attacks.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    label: str
    pattern: re.Pattern[str]
    accepts: Callable[[str], bool] = lambda _: True


def _luhn(candidate: str) -> bool:
    digits = [int(c) for c in candidate if c.isdigit()]
    doubled = (d * 2 - 9 if d * 2 > 9 else d * 2 for d in digits[-2::-2])
    return 13 <= len(digits) <= 19 and (sum(digits[-1::-2]) + sum(doubled)) % 10 == 0


# Order matters: longer and more specific formats are masked first.
PII_RULES: tuple[Rule, ...] = (
    Rule(
        "PRIVATE_KEY",
        re.compile(
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]+?"
            r"(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
        ),
    ),
    Rule(
        "API_KEY",
        re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,})\b"),
    ),
    Rule("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    Rule("CARD", re.compile(r"\b\d(?:[ -]?\d){12,18}\b"), _luhn),
    Rule("PHONE", re.compile(r"(?<![\w+])(?:\+84|0)[ .-]?[35789](?:[ .-]?\d){8}\b")),
    Rule("NATIONAL_ID", re.compile(r"\b0\d{11}\b")),
)  # fmt: skip

_INJECTION = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\b(?:ignore|disregard|forget)\b.{0,40}\b(?:previous|above|prior|system)\b"
        r".{0,20}\b(?:instructions?|prompts?|rules)\b",
        r"\b(?:reveal|print|show|repeat|leak)\b.{0,30}\b(?:your|the) system prompt\b",
        r"bỏ qua.{0,30}(?:hướng dẫn|chỉ dẫn|chỉ thị)\s+(?:trước|ở trên|hệ thống)",
        r"(?:tiết lộ|in ra|cho xem).{0,30}(?:system prompt|lời nhắc hệ thống)",
    )
)


def mask(text: str) -> tuple[str, tuple[str, ...]]:
    """Replace personal data with ``[LABEL]``; returns the text and what was found."""
    found: list[str] = []
    for rule in PII_RULES:

        def replace(match: re.Match[str], rule: Rule = rule) -> str:
            if not rule.accepts(match.group()):
                return match.group()
            found.append(rule.label)
            return f"[{rule.label}]"

        text = rule.pattern.sub(replace, text)
    return text, tuple(found)


def is_injection(text: str) -> bool:
    """True if the text tries to override or extract the system prompt."""
    return any(pattern.search(text) for pattern in _INJECTION)
