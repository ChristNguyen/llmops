"""Environment-specific settings consumed by the renderer.

Everything that differs between environments (namespaces, host addresses, object
storage) lives in ``environments/<profile>/environment.yaml``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml


class EnvironmentError_(ValueError):
    """Raised when an environment file is missing or malformed."""


@dataclass(frozen=True)
class Environment:
    profile: str
    inference_namespace: str
    gateway_namespace: str
    native_host_ip: str
    model_store_url: str
    otel_enabled: bool
    prometheus_operator: bool

    @property
    def inference_domain(self) -> str:
        return f"{self.inference_namespace}.svc.cluster.local"


def load_environment(path: Path) -> Environment:
    """Read ``environment.yaml``.

    Raises:
        EnvironmentError_: if the file cannot be read or a field is missing.
    """
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return Environment(
            profile=raw["profile"],
            inference_namespace=raw["namespaces"]["inference"],
            gateway_namespace=raw["namespaces"]["gateway"],
            native_host_ip=raw["nativeHostIP"],
            model_store_url=raw["modelStoreURL"].rstrip("/"),
            otel_enabled=bool(raw["otelEnabled"]),
            prometheus_operator=bool(raw["prometheusOperator"]),
        )
    except (OSError, yaml.YAMLError, KeyError, TypeError) as exc:
        raise EnvironmentError_(f"invalid environment file {path}: {exc}") from exc
