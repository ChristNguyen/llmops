"""Browser sign-in through Keycloak, driven the way a browser would drive it."""

from __future__ import annotations

import contextlib
import html
import re
from collections.abc import Iterator

import httpx
import pytest
from platform_client import Platform

CHAT_URL = "https://chat.llmops.localhost:8443"
GRAFANA_URL = "https://grafana.llmops.localhost:8443"


@contextlib.contextmanager
def _signed_in(platform: Platform, start_url: str, user: str) -> Iterator[httpx.Client]:
    """Run the authorization-code flow; the yielded client holds the session."""
    with httpx.Client(verify=platform.ssl_context(), follow_redirects=True, timeout=60) as client:
        _submit_login(platform, client, start_url, user)
        yield client


def _submit_login(platform: Platform, client: httpx.Client, start_url: str, user: str) -> None:
    page = client.get(start_url)
    form = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page.text, re.S)
    assert form, f"no Keycloak login form at {page.url}"
    result = client.post(
        html.unescape(form.group(1)),
        data={"username": user, "password": platform.secret(f"kc-user-{user}-password")},
    )
    assert "auth.llmops.localhost" not in str(result.url), f"sign-in failed at {result.url}"


def _wrong_password_stays_on_keycloak(platform: Platform) -> bool:
    with httpx.Client(verify=platform.ssl_context(), follow_redirects=True) as client:
        page = client.get(f"{CHAT_URL}/oauth/oidc/login")
        form = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page.text, re.S)
        assert form
        result = client.post(
            html.unescape(form.group(1)), data={"username": "alice", "password": "wrong"}
        )
        return "auth.llmops.localhost" in str(result.url)


def test_wrong_password_is_rejected(platform: Platform) -> None:
    assert _wrong_password_stays_on_keycloak(platform)


@pytest.mark.parametrize(("user", "role"), [("alice", "user"), ("admin", "admin")])
def test_chat_ui_login_maps_realm_roles(platform: Platform, user: str, role: str) -> None:
    with _signed_in(platform, f"{CHAT_URL}/oauth/oidc/login", user) as client:
        token = client.cookies.get("token")
        assert token, "Open WebUI issued no session"
        me = client.get(f"{CHAT_URL}/api/v1/auths/", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["role"] == role


@pytest.mark.parametrize("user", ["alice", "admin"])
def test_chat_ui_user_can_chat_with_the_tenant_models(platform: Platform, user: str) -> None:
    with _signed_in(platform, f"{CHAT_URL}/oauth/oidc/login", user) as client:
        auth = {"Authorization": f"Bearer {client.cookies.get('token')}"}
        models = {
            m["id"] for m in client.get(f"{CHAT_URL}/api/models", headers=auth).json()["data"]
        }
        reply = client.post(
            f"{CHAT_URL}/api/chat/completions",
            headers=auth,
            json={
                "model": "chat-pro",
                "messages": [{"role": "user", "content": "What is 17+25? Number only."}],
                "max_tokens": 10,
            },
        )
    assert {"chat-pro", "chat-default-metal"} <= models
    assert not models & {"chat-small", "chat-default"}  # CPU chat is not offered here
    assert "42" in reply.json()["choices"][0]["message"]["content"]


@pytest.mark.parametrize(("user", "role"), [("alice", "Viewer"), ("admin", "Admin")])
def test_grafana_login_maps_realm_roles(platform: Platform, user: str, role: str) -> None:
    with _signed_in(platform, f"{GRAFANA_URL}/login/generic_oauth", user) as client:
        orgs = client.get(f"{GRAFANA_URL}/api/user/orgs")
    assert orgs.status_code == 200, orgs.text
    assert orgs.json()[0]["role"] == role
