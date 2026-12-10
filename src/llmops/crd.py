"""Turn a CRD's OpenAPI schema into a strict JSON schema for offline validation.

Kubernetes CRD schemas rely on the API server to reject unknown fields, so a
plain schema check would accept a misspelled field. ``strict`` closes every
object that does not explicitly allow extra keys.
"""

from __future__ import annotations

from typing import Any

import yaml


class CrdError(ValueError):
    """The document is not a CRD that serves the requested version."""


def strict(schema: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of ``schema`` that rejects undeclared properties."""
    result = dict(schema)
    if properties := schema.get("properties"):
        result["properties"] = {name: strict(child) for name, child in properties.items()}
        preserve = schema.get("x-kubernetes-preserve-unknown-fields", False)
        if not preserve and "additionalProperties" not in schema:
            result["additionalProperties"] = False
    if isinstance(items := schema.get("items"), dict):
        result["items"] = strict(items)
    if isinstance(extra := schema.get("additionalProperties"), dict):
        result["additionalProperties"] = strict(extra)
    return result


def version_schema(crd_yaml: str, version: str) -> dict[str, Any]:
    """The strict schema of one served version of the CRD."""
    document = yaml.safe_load(crd_yaml)
    try:
        for entry in document["spec"]["versions"]:
            if entry["name"] == version and entry["served"]:
                schema = strict(entry["schema"]["openAPIV3Schema"])
                # the server owns metadata; CRD schemas leave it open
                schema["properties"]["metadata"] = {"type": "object"}
                return schema
    except (KeyError, TypeError) as exc:
        raise CrdError(f"not a usable CustomResourceDefinition: {exc}") from exc
    raise CrdError(f"version {version} is not served by this CRD")
