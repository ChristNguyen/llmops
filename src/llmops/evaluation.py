"""Release gate: run a fixed suite against a model alias and decide pass or fail.

Checks are deterministic (text, pattern, JSON shape, latency) so that the same
answer always gets the same verdict. They catch broken or clearly worse models;
they do not measure answer quality.
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Protocol

import yaml

from llmops.prompts import Prompt, load_prompt

logger = logging.getLogger(__name__)


class SuiteError(ValueError):
    """The evaluation suite is invalid."""


class CompletionError(RuntimeError):
    """The model under test could not answer."""


class CheckKind(Enum):
    CONTAINS = "contains"
    NOT_CONTAINS = "notContains"
    MATCHES = "matches"
    JSON_KEYS = "jsonKeys"


@dataclass(frozen=True)
class Check:
    kind: CheckKind
    value: str | tuple[str, ...]

    def passes(self, answer: str) -> bool:
        if self.kind is CheckKind.JSON_KEYS:
            return _has_keys(answer, self.value)
        expected = str(self.value)
        if self.kind is CheckKind.MATCHES:
            return re.search(expected, answer, re.IGNORECASE | re.DOTALL) is not None
        found = expected.casefold() in answer.casefold()
        return found if self.kind is CheckKind.CONTAINS else not found


@dataclass(frozen=True)
class Case:
    id: str
    variables: Mapping[str, str]
    checks: tuple[Check, ...]


@dataclass(frozen=True)
class Suite:
    name: str
    prompt: Prompt
    min_pass_rate: float
    max_p95_seconds: float
    max_tokens: int
    cases: tuple[Case, ...]


@dataclass(frozen=True)
class Answer:
    text: str
    seconds: float


class Completer(Protocol):
    def complete(self, model: str, messages: list[dict[str, str]], max_tokens: int) -> Answer: ...


@dataclass(frozen=True)
class CaseResult:
    id: str
    passed: bool
    seconds: float | None
    failed_checks: tuple[str, ...]


@dataclass(frozen=True)
class Report:
    suite: str
    prompt: str
    model: str
    pass_rate: float
    p95_seconds: float | None
    passed: bool
    cases: tuple[CaseResult, ...]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _has_keys(answer: str, keys: str | tuple[str, ...]) -> bool:
    body = answer.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError:
        return False
    return isinstance(parsed, dict) and set(keys) <= parsed.keys()


def _check(raw: Mapping[str, Any]) -> Check:
    if len(raw) != 1:
        raise SuiteError(f"a check needs exactly one kind, got {sorted(raw)}")
    ((name, value),) = raw.items()
    kind = CheckKind(name)
    if kind is CheckKind.JSON_KEYS:
        return Check(kind, tuple(value))
    if not isinstance(value, str):
        # Unquoted yes/no/numbers are not strings in YAML; guessing would change the check.
        raise SuiteError(f"check {name} needs a quoted string, got {value!r}")
    return Check(kind, value)


def load_suite(path: Path, prompts_root: Path) -> Suite:
    """Parse a suite file and the prompt version it pins."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        cases = tuple(
            Case(c["id"], dict(c["variables"]), tuple(_check(k) for k in c["checks"]))
            for c in raw["cases"]
        )
        suite = Suite(
            name=raw["name"],
            prompt=load_prompt(prompts_root, raw["prompt"]),
            min_pass_rate=float(raw["minPassRate"]),
            max_p95_seconds=float(raw["maxP95Seconds"]),
            max_tokens=int(raw["maxTokens"]),
            cases=cases,
        )
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError) as exc:
        raise SuiteError(f"invalid suite {path}: {exc}") from exc
    if not suite.cases or len({c.id for c in suite.cases}) != len(suite.cases):
        raise SuiteError(f"invalid suite {path}: cases must exist and have unique ids")
    return suite


def _run_case(suite: Suite, case: Case, model: str, completer: Completer) -> CaseResult:
    try:
        answer = completer.complete(model, suite.prompt.messages(case.variables), suite.max_tokens)
    except CompletionError as exc:
        return CaseResult(case.id, False, None, (str(exc),))
    failed = tuple(
        f"{check.kind.value}: {check.value}"
        for check in case.checks
        if not check.passes(answer.text)
    )
    return CaseResult(case.id, not failed, round(answer.seconds, 3), failed)


def _p95(values: list[float]) -> float | None:
    if not values:
        return None
    return sorted(values)[math.ceil(0.95 * len(values)) - 1]


def evaluate(suite: Suite, model: str, completer: Completer) -> Report:
    """Run every case; pass only if both the pass rate and the latency limit hold."""
    results = tuple(_run_case(suite, case, model, completer) for case in suite.cases)
    pass_rate = sum(r.passed for r in results) / len(results)
    p95 = _p95([r.seconds for r in results if r.seconds is not None])
    passed = pass_rate >= suite.min_pass_rate and p95 is not None and p95 <= suite.max_p95_seconds
    prompt = f"{suite.prompt.name}@{suite.prompt.version}"
    return Report(suite.name, prompt, model, round(pass_rate, 3), p95, passed, results)
