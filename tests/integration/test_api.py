"""OpenAI-compatible API behaviour through the public entry point."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor

import openai
import pytest
from platform_client import Platform

CHAT_MODELS = ["chat-small", "chat-default", "chat-default-metal", "chat-pro"]
QUESTION = [{"role": "user", "content": "What is 17+25? Reply with the number only."}]
WEATHER_TOOL = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Get the weather for a city",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    },
}


@pytest.fixture(scope="module")
def research(platform: Platform) -> openai.OpenAI:
    return platform.openai(platform.key("research-agents"))


def test_each_tenant_lists_only_its_models(platform: Platform) -> None:
    research = {m.id for m in platform.openai(platform.key("research-agents")).models.list()}
    apps = {m.id for m in platform.openai(platform.key("apps-assistant")).models.list()}
    assert set(CHAT_MODELS) <= research
    assert apps == {"chat-small", "chat-default", "embed-default"}


@pytest.mark.parametrize("model", CHAT_MODELS)
def test_chat_completion(research: openai.OpenAI, model: str) -> None:
    reply = research.chat.completions.create(
        model=model, messages=QUESTION, max_tokens=40, temperature=0
    )
    assert "42" in (reply.choices[0].message.content or "")
    assert reply.usage is not None and reply.usage.completion_tokens > 0


@pytest.mark.parametrize("model", CHAT_MODELS)
def test_streaming_chat_completion(research: openai.OpenAI, model: str) -> None:
    stream = research.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": "Count from 1 to 5."}],
        max_tokens=40,
        temperature=0,
        stream=True,
    )
    pieces = [c.choices[0].delta.content for c in stream if c.choices]
    assert len([p for p in pieces if p]) > 3


def test_embeddings_reflect_similarity(research: openai.OpenAI) -> None:
    data = research.embeddings.create(
        model="embed-default",
        input=["How do I reset my password?", "Password reset steps", "Banana bread recipe"],
    ).data
    a, b, c = (d.embedding for d in data)
    dot = lambda x, y: sum(i * j for i, j in zip(x, y, strict=True))  # noqa: E731
    assert len(a) == 1024
    assert dot(a, b) > dot(a, c)


def test_rerank_puts_the_answer_first(platform: Platform) -> None:
    with platform.http(platform.key("research-agents")) as http:
        response = http.post(
            "/v1/rerank",
            json={
                "model": "rerank-default",
                "query": "What is the capital of France?",
                "documents": ["Bananas are yellow.", "Paris is the capital of France."],
            },
        )
    assert response.status_code == 200, response.text
    assert response.json()["results"][0]["index"] == 1


@pytest.mark.parametrize("model", CHAT_MODELS)
def test_structured_json_output(research: openai.OpenAI, model: str) -> None:
    schema = {
        "type": "object",
        "properties": {"city": {"type": "string"}, "country": {"type": "string"}},
        "required": ["city", "country"],
        "additionalProperties": False,
    }
    reply = research.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "user",
                "content": "Where is the Eiffel Tower? Answer as JSON with keys city and country.",
            }
        ],
        response_format={"type": "json_schema", "json_schema": {"name": "p", "schema": schema}},
        max_tokens=100,
        temperature=0,
    )
    content = (reply.choices[0].message.content or "").strip()
    content = content.removeprefix("```json").removesuffix("```").strip()
    assert set(json.loads(content)) == {"city", "country"}


@pytest.mark.parametrize("model", CHAT_MODELS)
def test_tool_calling(research: openai.OpenAI, model: str) -> None:
    reply = research.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": "What is the weather in Hanoi?"}],
        tools=[WEATHER_TOOL],
        max_tokens=200,
        temperature=0,
    )
    calls = reply.choices[0].message.tool_calls or []
    assert [c.function.name for c in calls] == ["get_weather"]
    assert "hanoi" in json.loads(calls[0].function.arguments)["city"].lower()


def test_response_names_the_deployment_that_served_it(platform: Platform) -> None:
    with platform.http(platform.key("research-agents")) as http:
        response = http.post(
            "/v1/chat/completions",
            json={"model": "chat-pro", "messages": QUESTION, "max_tokens": 10},
        )
    assert response.headers["x-litellm-model-id"] == "chat-pro::chat-pro-v1"
    assert response.headers["x-request-id"]


def test_canary_receives_a_minority_of_traffic(platform: Platform) -> None:
    served: list[str] = []
    with platform.http(platform.key("research-agents")) as http:
        for _ in range(60):
            response = http.post(
                "/v1/chat/completions",
                json={"model": "chat-default", "messages": QUESTION, "max_tokens": 1},
            )
            served.append(response.headers["x-litellm-model-id"])
    canary = served.count("chat-default::chat-default-v2")
    # weights are 90/10; the bounds only exclude "no canary" and "mostly canary"
    assert 0 < canary < 20, f"canary served {canary}/60"


def test_concurrent_requests_all_succeed(research: openai.OpenAI) -> None:
    def ask(_: int) -> str:
        reply = research.chat.completions.create(
            model="chat-default", messages=QUESTION, max_tokens=10, temperature=0
        )
        return reply.choices[0].message.content or ""

    with ThreadPoolExecutor(8) as pool:
        assert all("42" in text for text in pool.map(ask, range(8)))


def test_request_timeout_is_enforced(research: openai.OpenAI) -> None:
    started = time.monotonic()
    with pytest.raises(openai.APIStatusError) as error:
        research.chat.completions.create(
            model="chat-default-metal",
            messages=[{"role": "user", "content": "Write a very long story."}],
            max_tokens=800,
            # without this the gateway retries and falls back before giving up
            extra_body={"timeout": 0.5, "num_retries": 0, "disable_fallbacks": True},
        )
    assert error.value.status_code in {408, 504}
    assert time.monotonic() - started < 10


def test_usage_is_accounted_to_the_key(platform: Platform) -> None:
    with platform.temporary_key(models=["chat-small"]) as key:
        platform.openai(key).chat.completions.create(
            model="chat-small", messages=QUESTION, max_tokens=10
        )
        with platform.admin() as admin:
            for _ in range(30):
                spend = admin.get("/key/info", headers={"Authorization": f"Bearer {key}"}).json()[
                    "info"
                ]["spend"]
                if spend > 0:
                    break
                time.sleep(2)
    assert spend > 0
