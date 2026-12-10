"""Argo CD Applications derived from the same release list the scripts use.

``__REPO_URL__`` is substituted at apply time so the repository address is not
baked into version control.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

REPO_PLACEHOLDER = "__REPO_URL__"
_SERVER = "https://kubernetes.default.svc"


class ReleaseError(ValueError):
    """``platform/releases.yaml`` is malformed."""


def load_releases(path: Path) -> tuple[Mapping[str, Any], ...]:
    try:
        return tuple(yaml.safe_load(path.read_text(encoding="utf-8"))["releases"])
    except (OSError, yaml.YAMLError, KeyError, TypeError) as exc:
        raise ReleaseError(f"invalid release list {path}: {exc}") from exc


def _application(name: str, namespace: str, spec: dict[str, Any]) -> dict[str, Any]:
    return {
        "apiVersion": "argoproj.io/v1alpha1",
        "kind": "Application",
        "metadata": {"name": name, "namespace": "argocd"},
        "spec": {
            "project": "llmops",
            "destination": {"server": _SERVER, "namespace": namespace},
            **spec,
            "syncPolicy": {
                "automated": {"prune": True, "selfHeal": True},
                "syncOptions": ["CreateNamespace=true", "ServerSideApply=true"],
            },
        },
    }


def _chart_source(release: Mapping[str, Any], value_files: Sequence[str]) -> dict[str, Any]:
    repo = str(release["repo"])
    return {
        "repoURL": repo.removeprefix("oci://"),
        "chart": release["chart"],
        "targetRevision": str(release["version"]),
        "helm": {
            "releaseName": release["name"],
            "valueFiles": [f"$values/{path}" for path in value_files],
        },
    }


def applications(
    releases: Sequence[Mapping[str, Any]], profile: str, overrides: frozenset[str]
) -> list[dict[str, Any]]:
    """One Application per Helm release in ``profile`` plus the Kustomize layers.

    Args:
        overrides: release names that have a per-profile values file.
    """
    result = []
    for release in releases:
        if profile not in release["profiles"]:
            continue
        name = release["name"]
        values = [release["values"]]
        if name in overrides:
            values.append(f"environments/{profile}/values/{name}.yaml")
        sources = [
            _chart_source(release, values),
            {"repoURL": REPO_PLACEHOLDER, "targetRevision": "main", "ref": "values"},
        ]
        result.append(_application(name, release["namespace"], {"sources": sources}))
    for name, path in (
        ("platform-storage", "platform/storage"),
        ("platform-ca", "platform/security/ca"),
        (f"llmops-{profile}", f"environments/{profile}"),
    ):
        source = {"repoURL": REPO_PLACEHOLDER, "targetRevision": "main", "path": path}
        result.append(_application(name, "default", {"source": source}))
    return result
