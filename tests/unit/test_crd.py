from __future__ import annotations

import pytest

from llmops.crd import CrdError, strict, version_schema

CRD = """
spec:
  versions:
    - name: v1
      served: true
      schema:
        openAPIV3Schema:
          type: object
          properties:
            spec:
              type: object
              properties:
                ports:
                  type: array
                  items: {type: object, properties: {name: {type: string}}}
"""


def test_unknown_fields_are_rejected_at_every_depth() -> None:
    schema = version_schema(CRD, "v1")
    spec = schema["properties"]["spec"]
    assert spec["additionalProperties"] is False
    assert spec["properties"]["ports"]["items"]["additionalProperties"] is False


def test_open_objects_stay_open() -> None:
    schema = {"properties": {"a": {}}, "x-kubernetes-preserve-unknown-fields": True}
    assert "additionalProperties" not in strict(schema)


def test_unserved_version_is_an_error() -> None:
    with pytest.raises(CrdError):
        version_schema(CRD, "v2")
