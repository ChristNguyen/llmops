"""Tenant policy validation and idempotent reconciliation."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from llmops.catalog import Task, load_catalog
from llmops.tenants import HttpAdminApi, TenantError, load_tenants, reconcile

ROOT = Path(__file__).resolve().parents[2]
TENANTS = ROOT / "platform" / "identity" / "tenants.yaml"
MODELS = frozenset(load_catalog(ROOT / "models" / "catalog" / "catalog.yaml").aliases)


class FakeApi:
    def __init__(self) -> None:
        self.teams: set[str] = set()
        self.keys: set[str] = set()
        self.calls: list[str] = []

    def team_exists(self, team_id: str) -> bool:
        return team_id in self.teams

    def key_exists(self, key: str) -> bool:
        return key in self.keys

    def post(self, path: str, payload: Mapping[str, Any]) -> None:
        self.calls.append(path)
        if path == "/team/new":
            self.teams.add(payload["team_id"])
        if path == "/key/generate":
            self.keys.add(payload["key"])


def test_second_run_only_updates(tmp_path: Path) -> None:
    tenants, api = load_tenants(TENANTS, MODELS), FakeApi()
    reconcile(tenants, api, tmp_path)
    api.calls.clear()
    reconcile(tenants, api, tmp_path)
    keys = sum(len(t.keys) for t in tenants)
    assert sorted(api.calls) == ["/key/update"] * keys + ["/team/update"] * len(tenants)


def test_chat_ui_is_limited_to_gpu_chat_models() -> None:
    catalog = load_catalog(ROOT / "models" / "catalog" / "catalog.yaml")
    demo = next(t for t in load_tenants(TENANTS, MODELS) if "open-webui" in t.keys)
    for name in demo.models:
        if catalog.aliases[name].task is not Task.CHAT:
            continue
        for target in catalog.aliases[name].targets:
            assert catalog.deployments[target.deployment].runtime.is_native, name


@pytest.mark.parametrize(
    ("models", "message"), [("[gpt-unknown]", "unknown models"), ("[]", "empty")]
)
def test_unsafe_model_lists_are_rejected(tmp_path: Path, models: str, message: str) -> None:
    path = tmp_path / "t.yaml"
    path.write_text(
        f"tenants: [{{name: a, models: {models}, tpmLimit: 1, rpmLimit: 1,"
        " maxBudget: 1, budgetDuration: 1d, keys: []}]"
    )
    with pytest.raises(TenantError, match=message):
        load_tenants(path, MODELS)


def test_virtual_keys_never_appear_in_request_urls() -> None:
    import httpx

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(401)

    client = httpx.Client(base_url="http://gw", transport=httpx.MockTransport(handler))
    assert HttpAdminApi(client).key_exists("sk-canary") is False
    assert "sk-canary" not in str(seen[0].url)
    assert seen[0].headers["Authorization"] == "Bearer sk-canary"
