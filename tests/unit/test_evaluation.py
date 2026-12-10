from pathlib import Path

import pytest

from llmops.evaluation import (
    Answer,
    Check,
    CheckKind,
    CompletionError,
    SuiteError,
    evaluate,
    load_suite,
)
from llmops.prompts import PromptError, load_prompt

ROOT = Path(__file__).resolve().parents[2]


class FakeCompleter:
    def __init__(self, replies: dict[str, str], seconds: float = 1.0) -> None:
        self.replies, self.seconds = replies, seconds

    def complete(self, model, messages, max_tokens):
        question = messages[-1]["content"]
        if question not in self.replies:
            raise CompletionError("HTTP 500")
        return Answer(self.replies[question], self.seconds)


def _suite(tmp_path: Path, min_pass_rate: float = 0.5, max_p95: float = 5):
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "v1.yaml").write_text("system: s\ntemplate: '$q'\n", encoding="utf-8")
    path = tmp_path / "suite.yaml"
    path.write_text(
        f"name: t\nprompt: p@v1\nminPassRate: {min_pass_rate}\nmaxP95Seconds: {max_p95}\n"
        "maxTokens: 10\ncases:\n"
        "  - {id: a, variables: {q: one}, checks: [{contains: 'yes'}]}\n"
        "  - {id: b, variables: {q: two}, checks: [{jsonKeys: [k]}]}\n",
        encoding="utf-8",
    )
    return load_suite(path, tmp_path)


def test_repository_suite_and_prompt_load():
    suite = load_suite(ROOT / "evals" / "release-gate.yaml", ROOT / "prompts")
    assert len(suite.cases) == 10


def test_gate_passes_on_enough_correct_answers(tmp_path):
    report = evaluate(_suite(tmp_path), "m", FakeCompleter({"one": "Yes.", "two": "no json"}))
    assert (report.passed, report.pass_rate) == (True, 0.5)


def test_gate_fails_when_latency_exceeds_the_limit(tmp_path):
    completer = FakeCompleter({"one": "yes", "two": '{"k": 1}'}, seconds=9)
    report = evaluate(_suite(tmp_path), "m", completer)
    assert (report.passed, report.pass_rate, report.p95_seconds) == (False, 1.0, 9)


def test_unanswered_model_fails_instead_of_raising(tmp_path):
    report = evaluate(_suite(tmp_path), "m", FakeCompleter({}))
    assert (report.passed, report.p95_seconds) == (False, None)
    assert report.cases[0].failed_checks == ("HTTP 500",)


def test_json_keys_accepts_a_fenced_object():
    assert Check(CheckKind.JSON_KEYS, ("k",)).passes('```json\n{"k": 1}\n```')


def test_duplicate_case_ids_are_rejected(tmp_path):
    _suite(tmp_path)
    path = tmp_path / "suite.yaml"
    path.write_text(path.read_text("utf-8").replace("id: b", "id: a"), encoding="utf-8")
    with pytest.raises(SuiteError):
        load_suite(path, tmp_path)


def test_prompt_reference_and_variables_are_checked():
    with pytest.raises(PromptError):
        load_prompt(ROOT / "prompts", "assistant")
    with pytest.raises(PromptError):
        load_prompt(ROOT / "prompts", "assistant@v1").messages({})


def test_unquoted_yaml_values_are_rejected(tmp_path):
    _suite(tmp_path)
    path = tmp_path / "suite.yaml"
    path.write_text(path.read_text("utf-8").replace("'yes'", "yes"), encoding="utf-8")
    with pytest.raises(SuiteError, match="quoted string"):
        load_suite(path, tmp_path)
