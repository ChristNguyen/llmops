"""One real request along the whole path: TLS, gateway, routing, inference."""

from __future__ import annotations

from platform_client import Platform


def test_models_are_listed(platform: Platform) -> None:
    ids = {m.id for m in platform.openai().models.list()}
    assert {"chat-default", "embed-default"} <= ids


def test_streamed_chat_completion(platform: Platform) -> None:
    stream = platform.openai().chat.completions.create(
        model="chat-default",
        messages=[{"role": "user", "content": "What is the capital of Vietnam? One word."}],
        max_tokens=20,
        temperature=0,
        stream=True,
    )
    pieces = [c.choices[0].delta.content for c in stream if c.choices]
    text = "".join(p for p in pieces if p)
    assert "Hanoi" in text
    assert len(pieces) > 1


def test_invalid_key_is_rejected(platform: Platform) -> None:
    with platform.http("sk-not-a-key") as client:
        assert client.get("/v1/models").status_code == 401
