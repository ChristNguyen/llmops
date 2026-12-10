"""Typed, validated view of ``models/catalog/catalog.yaml``.

The catalog is the platform's model registry. Validation here is the governance
gate: an artifact that is not approved, has a disallowed license, or lacks a
checksum can never be rendered into a deployment.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml


class CatalogError(ValueError):
    """Raised when the catalog is malformed or violates registry policy."""


class Task(StrEnum):
    CHAT = "chat"
    EMBEDDING = "embedding"
    RERANK = "rerank"


class Runtime(StrEnum):
    LLAMACPP_CPU = "llamacpp-cpu"
    LLAMACPP_METAL = "llamacpp-metal"
    MLX = "mlx"

    @property
    def is_native(self) -> bool:
        """Native runtimes run on macOS, outside the Kubernetes cluster."""
        return self is not Runtime.LLAMACPP_CPU


class Approval(StrEnum):
    APPROVED = "approved"
    PENDING = "pending"
    REVOKED = "revoked"


@dataclass(frozen=True)
class ArtifactFile:
    path: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Artifact:
    id: str
    format: str
    repo: str
    revision: str
    license: str
    base_model: str
    approval: Approval
    files: tuple[ArtifactFile, ...]
    extra_paths: tuple[str, ...] = ()

    @property
    def all_paths(self) -> tuple[str, ...]:
        return tuple(f.path for f in self.files) + self.extra_paths

    @property
    def storage_prefix(self) -> str:
        """Object-store prefix. Includes the revision so versions never collide."""
        return f"{self.id}/{self.revision}"


@dataclass(frozen=True)
class Resources:
    cpu_request: str
    cpu_limit: str
    memory_request: str
    memory_limit: str


@dataclass(frozen=True)
class Deployment:
    name: str
    artifact: str
    version: str
    task: Task
    runtime: Runtime
    parallel: int
    context_per_slot: int
    thinking: bool
    replicas_by_profile: Mapping[str, int]
    resources: Resources | None = None
    port: int | None = None
    max_replicas_by_profile: Mapping[str, int] = field(default_factory=dict)
    """Profiles listed here are autoscaled between replicas and this maximum."""
    scale_p95_seconds: float = 0.0
    """Also add a replica when the p95 latency of its alias exceeds this; 0 disables."""
    prompt_cache_mib: int = 0
    """Host memory the server may use to cache prompts; 0 disables the cache.

    Both servers default to an unbounded or multi-gigabyte cache, which gets a
    memory-limited pod OOM-killed under load, so the bound is always passed.
    """


@dataclass(frozen=True)
class Target:
    deployment: str
    weight: int


@dataclass(frozen=True)
class Alias:
    name: str
    task: Task
    targets: tuple[Target, ...]
    fallbacks: tuple[str, ...] = ()
    input_price: float = 0.0
    """Internal chargeback per million input tokens (drives budgets)."""
    output_price: float = 0.0
    timeout_seconds: int = 0
    """Per-attempt limit overriding the router default; 0 keeps the default."""


@dataclass(frozen=True)
class Catalog:
    images: Mapping[str, str]
    allowed_licenses: frozenset[str]
    artifacts: Mapping[str, Artifact]
    deployments: Mapping[str, Deployment]
    aliases: Mapping[str, Alias]

    def deployments_for(self, profile: str) -> tuple[Deployment, ...]:
        return tuple(d for d in self.deployments.values() if profile in d.replicas_by_profile)

    def aliases_for(self, profile: str) -> tuple[Alias, ...]:
        """Aliases restricted to the targets and fallbacks present in ``profile``."""
        present = {d.name for d in self.deployments_for(profile)}
        targets = {
            a.name: tuple(t for t in a.targets if t.deployment in present)
            for a in self.aliases.values()
        }
        return tuple(
            replace(
                a,
                targets=targets[a.name],
                fallbacks=tuple(f for f in a.fallbacks if targets[f]),
            )
            for a in self.aliases.values()
            if targets[a.name]
        )

    def artifacts_for(self, profile: str) -> tuple[Artifact, ...]:
        ids = dict.fromkeys(d.artifact for d in self.deployments_for(profile))
        return tuple(self.artifacts[i] for i in ids)


def load_catalog(path: Path) -> Catalog:
    """Read and validate a catalog file.

    Raises:
        CatalogError: if the file is missing, malformed or violates policy.
    """
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise CatalogError(f"cannot read catalog {path}: {exc}") from exc
    return parse_catalog(raw)


def parse_catalog(raw: Any) -> Catalog:
    """Build a :class:`Catalog` from parsed YAML and validate it."""
    if not isinstance(raw, dict) or raw.get("kind") != "ModelCatalog":
        raise CatalogError("document is not a ModelCatalog")
    try:
        catalog = Catalog(
            images=dict(raw["images"]),
            allowed_licenses=frozenset(raw["policy"]["allowedLicenses"]),
            artifacts=_unique("artifact", map(_artifact, raw["artifacts"]), lambda a: a.id),
            deployments=_unique(
                "deployment", map(_deployment, raw["deployments"]), lambda d: d.name
            ),
            aliases=_unique("alias", map(_alias, raw["aliases"]), lambda a: a.name),
        )
    except KeyError as exc:
        raise CatalogError(f"missing required field: {exc}") from exc
    except (TypeError, ValueError) as exc:
        raise CatalogError(str(exc)) from exc
    _validate(catalog)
    return catalog


def _unique(kind: str, items: Iterable[Any], key: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for item in items:
        if key(item) in result:
            raise CatalogError(f"duplicate {kind}: {key(item)}")
        result[key(item)] = item
    return result


def _artifact(raw: Mapping[str, Any]) -> Artifact:
    return Artifact(
        id=raw["id"],
        format=raw["format"],
        repo=raw["repo"],
        revision=str(raw["revision"]),
        license=raw["license"],
        base_model=raw["baseModel"],
        approval=Approval(raw["approval"]),
        files=tuple(ArtifactFile(f["path"], int(f["size"]), f["sha256"]) for f in raw["files"]),
        extra_paths=tuple(raw.get("extraPaths", ())),
    )


def _deployment(raw: Mapping[str, Any]) -> Deployment:
    resources = None
    if "cpu" in raw:
        resources = Resources(
            str(raw["cpu"]["request"]),
            str(raw["cpu"]["limit"]),
            str(raw["memory"]["request"]),
            str(raw["memory"]["limit"]),
        )
    return Deployment(
        name=raw["name"],
        artifact=raw["artifact"],
        version=str(raw["version"]),
        task=Task(raw["task"]),
        runtime=Runtime(raw["runtime"]),
        parallel=int(raw["parallel"]),
        context_per_slot=int(raw["contextPerSlot"]),
        thinking=bool(raw.get("thinking", False)),
        replicas_by_profile={k: int(v["replicas"]) for k, v in raw["profiles"].items()},
        resources=resources,
        port=raw.get("port"),
        prompt_cache_mib=int(raw.get("promptCacheMiB", 0)),
        scale_p95_seconds=float(raw.get("scaleOnP95Seconds", 0)),
        max_replicas_by_profile={
            k: int(v["maxReplicas"]) for k, v in raw["profiles"].items() if "maxReplicas" in v
        },
    )


def _alias(raw: Mapping[str, Any]) -> Alias:
    return Alias(
        name=raw["name"],
        task=Task(raw["task"]),
        targets=tuple(Target(t["deployment"], int(t["weight"])) for t in raw["targets"]),
        fallbacks=tuple(raw.get("fallbacks", ())),
        input_price=float(raw.get("price", {}).get("input", 0)),
        output_price=float(raw.get("price", {}).get("output", 0)),
        timeout_seconds=int(raw.get("timeoutSeconds", 0)),
    )


def _validate(catalog: Catalog) -> None:
    for deployment in catalog.deployments.values():
        _validate_deployment(catalog, deployment)
    ports = [d.port for d in catalog.deployments.values() if d.runtime.is_native]
    if len(ports) != len(set(ports)):
        raise CatalogError("native deployments must use distinct ports")
    for alias in catalog.aliases.values():
        _validate_alias(catalog, alias)


def _validate_deployment(catalog: Catalog, deployment: Deployment) -> None:
    artifact = catalog.artifacts.get(deployment.artifact)
    where = f"deployment {deployment.name}"
    if artifact is None:
        raise CatalogError(f"{where}: unknown artifact {deployment.artifact}")
    if artifact.approval is not Approval.APPROVED:
        raise CatalogError(f"{where}: artifact {artifact.id} is {artifact.approval}")
    if artifact.license not in catalog.allowed_licenses:
        raise CatalogError(f"{where}: license {artifact.license} is not allowed")
    if deployment.runtime.is_native and deployment.port is None:
        raise CatalogError(f"{where}: native runtimes require a port")
    if not deployment.runtime.is_native and deployment.resources is None:
        raise CatalogError(f"{where}: in-cluster runtimes require cpu and memory")
    for profile, maximum in deployment.max_replicas_by_profile.items():
        if deployment.runtime.is_native or maximum < deployment.replicas_by_profile[profile]:
            raise CatalogError(f"{where}: invalid maxReplicas for {profile}")
    if deployment.parallel < 1 or deployment.context_per_slot < 1:
        raise CatalogError(f"{where}: parallel and contextPerSlot must be positive")
    if deployment.prompt_cache_mib < 0:
        raise CatalogError(f"{where}: promptCacheMiB must not be negative")


def _validate_alias(catalog: Catalog, alias: Alias) -> None:
    for target in alias.targets:
        deployment = catalog.deployments.get(target.deployment)
        if deployment is None or deployment.task is not alias.task:
            raise CatalogError(f"alias {alias.name}: invalid target {target.deployment}")
        if target.weight < 0:
            raise CatalogError(f"alias {alias.name}: weight must not be negative")
    for name in alias.fallbacks:
        fallback = catalog.aliases.get(name)
        if fallback is None or fallback.task is not alias.task or name == alias.name:
            raise CatalogError(f"alias {alias.name}: invalid fallback {name}")
