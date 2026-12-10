"""Reconcile tenants (LiteLLM teams and virtual keys) from a declarative file.

Only creates and updates: removing a tenant or key is a deliberate manual action.
"""

from __future__ import annotations

import logging
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import yaml

logger = logging.getLogger(__name__)


class TenantError(ValueError):
    """The tenant file is invalid or the gateway rejected a change."""


@dataclass(frozen=True)
class Tenant:
    name: str
    models: tuple[str, ...]
    tpm_limit: int
    rpm_limit: int
    max_budget: float
    budget_duration: str
    keys: tuple[str, ...]

    def team_payload(self) -> dict[str, Any]:
        return {
            "team_id": self.name,
            "team_alias": self.name,
            "models": list(self.models),
            "tpm_limit": self.tpm_limit,
            "rpm_limit": self.rpm_limit,
            "max_budget": self.max_budget,
            "budget_duration": self.budget_duration,
        }


class AdminApi(Protocol):
    def team_exists(self, team_id: str) -> bool: ...

    def key_exists(self, key: str) -> bool: ...

    def post(self, path: str, payload: Mapping[str, Any]) -> None: ...


def load_tenants(path: Path, known_models: frozenset[str]) -> tuple[Tenant, ...]:
    """Parse the tenant file, rejecting unknown model aliases and duplicate keys."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        tenants = tuple(
            Tenant(
                name=t["name"],
                models=tuple(t["models"]),
                tpm_limit=int(t["tpmLimit"]),
                rpm_limit=int(t["rpmLimit"]),
                max_budget=float(t["maxBudget"]),
                budget_duration=t["budgetDuration"],
                keys=tuple(t["keys"]),
            )
            for t in raw["tenants"]
        )
    except (OSError, yaml.YAMLError, KeyError, TypeError) as exc:
        raise TenantError(f"invalid tenant file {path}: {exc}") from exc
    _validate(tenants, known_models)
    return tenants


def _validate(tenants: tuple[Tenant, ...], known_models: frozenset[str]) -> None:
    for tenant in tenants:
        unknown = set(tenant.models) - known_models
        if unknown:
            raise TenantError(f"tenant {tenant.name}: unknown models {sorted(unknown)}")
        if not tenant.models:
            # an empty list means "every model" to LiteLLM
            raise TenantError(f"tenant {tenant.name}: models must not be empty")
    for names, kind in (
        ([t.name for t in tenants], "tenant"),
        ([k for t in tenants for k in t.keys], "key"),
    ):
        if len(names) != len(set(names)):
            raise TenantError(f"duplicate {kind} name")


def key_value(secret_dir: Path, alias: str) -> str:
    """Return the virtual key for ``alias``, generating it once (mode 0600)."""
    path = secret_dir / f"key-{alias}"
    if not path.is_file():
        secret_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.touch(mode=0o600)
        path.write_text(f"sk-{secrets.token_hex(24)}", encoding="utf-8")
    return path.read_text(encoding="utf-8").strip()


def reconcile(tenants: tuple[Tenant, ...], api: AdminApi, secret_dir: Path) -> None:
    for tenant in tenants:
        action = "update" if api.team_exists(tenant.name) else "new"
        api.post(f"/team/{action}", tenant.team_payload())
        logger.info("team %s: %s", tenant.name, action)
        for alias in tenant.keys:
            key = key_value(secret_dir, alias)
            if api.key_exists(key):
                # the file decides which tenant owns a key, also after it moves
                api.post("/key/update", {"key": key, "team_id": tenant.name})
                continue
            api.post("/key/generate", {"key": key, "key_alias": alias, "team_id": tenant.name})
            logger.info("key %s created for team %s", alias, tenant.name)


class HttpAdminApi:
    """LiteLLM management API. The client carries the master key."""

    def __init__(self, client: Any) -> None:
        self._client = client

    def team_exists(self, team_id: str) -> bool:
        return self._found("/team/info", {"team_id": team_id})

    def key_exists(self, key: str) -> bool:
        # The key goes in a header, never in the URL: URLs end up in access logs.
        response = self._client.get("/key/info", headers={"Authorization": f"Bearer {key}"})
        if response.status_code in {401, 404}:
            return False
        if response.status_code >= 300:
            raise TenantError(f"/key/info failed ({response.status_code})")
        return True

    def post(self, path: str, payload: Mapping[str, Any]) -> None:
        response = self._client.post(path, json=dict(payload))
        if response.status_code >= 300:
            raise TenantError(f"{path} failed ({response.status_code}): {response.text[:300]}")

    def _found(self, path: str, params: dict[str, str]) -> bool:
        response = self._client.get(path, params=params)
        if response.status_code == 404:
            return False
        if response.status_code >= 300:
            raise TenantError(f"{path} failed ({response.status_code}): {response.text[:300]}")
        return True
