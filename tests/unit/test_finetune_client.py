import json
from pathlib import Path

import httpx
import pytest

from llmops.evaluation import CompletionError, load_suite
from llmops.finetune import DatasetError, build
from llmops.gateway_client import GatewayClient

ROOT = Path(__file__).resolve().parents[2]


def test_dataset_holds_out_one_wording_per_fact(tmp_path):
    dataset = build(ROOT / "finetune" / "facts.yaml", tmp_path)
    assert (dataset.train, dataset.valid) == (40, 10)
    first = json.loads((tmp_path / "train.jsonl").read_text("utf-8").splitlines()[0])
    assert [m["role"] for m in first["messages"]] == ["system", "user", "assistant"]


def test_eval_questions_never_appear_in_training():
    facts = (ROOT / "finetune" / "facts.yaml").read_text("utf-8")
    suite = load_suite(ROOT / "evals" / "platform-facts.yaml", ROOT / "prompts")
    assert not [c.id for c in suite.cases if c.variables["question"] in facts]


def test_a_fact_with_one_question_is_rejected(tmp_path):
    path = tmp_path / "f.yaml"
    path.write_text("system: s\nfacts:\n- {answer: a, questions: [q]}\n", encoding="utf-8")
    with pytest.raises(DatasetError):
        build(path, tmp_path)


def _client(handler):
    transport = httpx.MockTransport(handler)
    return GatewayClient(httpx.Client(transport=transport, base_url="https://gw"))


def test_complete_returns_the_text_and_duration():
    reply = {"choices": [{"message": {"content": "ok"}}]}
    answer = _client(lambda _: httpx.Response(200, json=reply)).complete("m", [], 5)
    assert answer.text == "ok" and answer.seconds >= 0


def test_gateway_error_becomes_a_completion_error():
    with pytest.raises(CompletionError, match="429"):
        _client(lambda _: httpx.Response(429)).complete("m", [], 5)


def test_rerank_orders_by_score():
    results = [{"index": 0, "relevance_score": 0.1}, {"index": 1, "relevance_score": 0.9}]
    client = _client(lambda _: httpx.Response(200, json={"results": results}))
    assert client.rerank("q", ["a", "b"]) == [1, 0]
