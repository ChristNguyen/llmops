"""Authentication, authorization, quotas and request validation."""

from __future__ import annotations

import openai
import pytest
from platform_client import Platform

HELLO = [{"role": "user", "content": "Say hello."}]


def _chat(platform: Platform, key: str, model: str = "chat-small") -> None:
    platform.openai(key).chat.completions.create(model=model, messages=HELLO, max_tokens=5)


@pytest.mark.parametrize("key", [None, "sk-invalid", "sk-" + "0" * 48])
def test_missing_or_invalid_credentials_are_rejected(platform: Platform, key: str | None) -> None:
    with platform.http(key) as http:
        assert http.get("/v1/models").status_code == 401


def test_tenant_cannot_use_a_model_outside_its_allowlist(platform: Platform) -> None:
    with pytest.raises(openai.APIStatusError) as error:
        _chat(platform, platform.key("apps-assistant"), "chat-pro")
    assert error.value.status_code in {401, 403}


def test_request_rate_limit(platform: Platform) -> None:
    with platform.temporary_key(rpm_limit=2) as key:
        _chat(platform, key)
        _chat(platform, key)
        with pytest.raises(openai.RateLimitError):
            _chat(platform, key)


def test_token_rate_limit(platform: Platform) -> None:
    with platform.temporary_key(tpm_limit=20) as key, pytest.raises(openai.RateLimitError):
        for _ in range(4):
            _chat(platform, key)


def test_budget_exhaustion_blocks_further_requests(platform: Platform) -> None:
    with platform.temporary_key(max_budget=0.0000001) as key:
        with pytest.raises(openai.APIStatusError) as error:
            for _ in range(10):
                _chat(platform, key)
        assert "budget" in str(error.value).lower()


def test_virtual_key_cannot_use_the_management_api(platform: Platform) -> None:
    with platform.admin() as admin:
        admin.headers["Authorization"] = f"Bearer {platform.key('apps-assistant')}"
        response = admin.post("/key/generate", json={})
    assert response.status_code in {401, 403}


def test_management_api_requires_an_admin_token(platform: Platform) -> None:
    with platform.http(platform.master_key) as http:
        assert http.get("/team/list").status_code == 401
        http.headers["x-admin-token"] = platform.token("app-research", "oidc-app-research-secret")
        assert http.get("/team/list").status_code == 403


def test_admin_token_and_master_key_grant_access(platform: Platform) -> None:
    with platform.admin() as admin:
        assert admin.get("/team/list").status_code == 200


def test_admin_ui_is_not_exposed(platform: Platform) -> None:
    with platform.http() as http:
        for path in ("/ui", "/metrics", "/config/update", "/docs"):
            assert http.get(path).status_code == 404, path


def test_sso_route_needs_a_token_and_a_key(platform: Platform) -> None:
    body = {"model": "chat-small", "messages": HELLO, "max_tokens": 5}
    token = platform.token("app-research", "oidc-app-research-secret")
    with platform.http(platform.key("research-agents")) as http:
        assert http.post("/sso/v1/chat/completions", json=body).status_code == 401
        http.headers["x-id-token"] = token
        assert http.post("/sso/v1/chat/completions", json=body).status_code == 200
    with platform.http() as http:
        http.headers["x-id-token"] = token
        assert http.post("/sso/v1/chat/completions", json=body).status_code == 401


def test_oversized_request_is_rejected(platform: Platform) -> None:
    with platform.http(platform.key("research-agents")) as http:
        response = http.post(
            "/v1/chat/completions",
            json={
                "model": "chat-small",
                "messages": [{"role": "user", "content": "a" * 1_200_000}],
            },
        )
    assert response.status_code == 413


def test_prompt_longer_than_the_context_is_an_error(platform: Platform) -> None:
    with pytest.raises(openai.APIStatusError) as error:
        platform.openai(platform.key("research-agents")).chat.completions.create(
            model="chat-small",
            messages=[{"role": "user", "content": "word " * 20_000}],
            max_tokens=5,
        )
    assert 400 <= error.value.status_code < 500
