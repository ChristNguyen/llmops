"""Registry policy and rendering rules."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from llmops.catalog import CatalogError, Runtime, load_catalog, parse_catalog
from llmops.environment import load_environment
from llmops.render import gateway_config, inference_manifests, llama_args, native_manifests

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "models" / "catalog" / "catalog.yaml"


@pytest.fixture
def raw() -> dict[str, Any]:
    return yaml.safe_load(CATALOG.read_text(encoding="utf-8"))


def _env(profile: str) -> Any:
    return load_environment(ROOT / "environments" / profile / "environment.yaml")


def test_repository_catalog_is_valid() -> None:
    assert load_catalog(CATALOG).deployments


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("approval", "pending", "pending"),
        ("approval", "revoked", "revoked"),
        ("license", "Proprietary", "not allowed"),
    ],
)
def test_unapproved_or_unlicensed_artifact_cannot_be_deployed(
    raw: dict[str, Any], field: str, value: str, message: str
) -> None:
    raw["artifacts"][0][field] = value
    with pytest.raises(CatalogError, match=message):
        parse_catalog(raw)


def test_every_file_requires_a_checksum(raw: dict[str, Any]) -> None:
    del raw["artifacts"][0]["files"][0]["sha256"]
    with pytest.raises(CatalogError, match="sha256"):
        parse_catalog(raw)


def test_duplicate_names_are_rejected(raw: dict[str, Any]) -> None:
    raw["deployments"].append(copy.deepcopy(raw["deployments"][0]))
    with pytest.raises(CatalogError, match="duplicate deployment"):
        parse_catalog(raw)


def test_fallback_must_serve_the_same_task(raw: dict[str, Any]) -> None:
    raw["aliases"][0]["fallbacks"] = ["embed-default"]
    with pytest.raises(CatalogError, match="invalid fallback"):
        parse_catalog(raw)


def test_profile_drops_aliases_and_fallbacks_it_cannot_serve() -> None:
    aliases = {a.name: a for a in load_catalog(CATALOG).aliases_for("local-minimal")}
    assert set(aliases) == {"chat-default", "embed-default"}
    assert [t.deployment for t in aliases["chat-default"].targets] == ["chat-default-v1"]
    assert aliases["chat-default"].fallbacks == ()


def test_cpu_threads_equal_the_cpu_limit() -> None:
    manifests = inference_manifests(load_catalog(CATALOG), _env("local-full"))
    for m in (m for m in manifests if m["kind"] == "Deployment"):
        container = m["spec"]["template"]["spec"]["containers"][0]
        threads = container["args"][container["args"].index("--threads") + 1]
        assert threads == container["resources"]["limits"]["cpu"]


def test_servers_never_expose_slots() -> None:
    catalog = load_catalog(CATALOG)
    for deployment in catalog.deployments.values():
        artifact = catalog.artifacts[deployment.artifact]
        assert "--no-slots" in llama_args(deployment, artifact, "/models", 1)


def test_prompts_are_never_logged_by_the_gateway() -> None:
    config = gateway_config(load_catalog(CATALOG), _env("local-full"))
    assert config["litellm_settings"]["turn_off_message_logging"] is True
    assert config["general_settings"]["store_prompts_in_spend_logs"] is False


def test_native_services_exist_only_for_native_runtimes() -> None:
    catalog = load_catalog(CATALOG)
    assert native_manifests(catalog, _env("local-minimal")) == []
    kinds = [m["kind"] for m in native_manifests(catalog, _env("local-full"))]
    assert kinds == ["Service", "EndpointSlice"] * 2


@pytest.mark.parametrize("profile", ["local-minimal", "local-full"])
def test_generated_files_are_up_to_date(profile: str) -> None:
    from llmops.cli import rendered_files

    generated = ROOT / "environments" / profile / "generated"
    for name, content in rendered_files(load_catalog(CATALOG), _env(profile)).items():
        assert (generated / name).read_text(encoding="utf-8") == content, name


def test_production_profile_keeps_the_client_facing_aliases() -> None:
    path = ROOT / "environments" / "production-gpu" / "litellm-config.yaml"
    production = {m["model_name"] for m in yaml.safe_load(path.read_text())["model_list"]}
    assert production == set(load_catalog(CATALOG).aliases)


def _mib(quantity: str) -> int:
    return int(quantity[:-2]) * {"Mi": 1, "Gi": 1024}[quantity[-2:]]


def test_model_and_prompt_cache_fit_inside_the_pod_memory_limit() -> None:
    catalog = load_catalog(CATALOG)
    headroom_mib = 1024  # context buffers, slot checkpoints and the process itself
    for deployment in catalog.deployments.values():
        if deployment.resources is None:
            continue
        weights = sum(f.size for f in catalog.artifacts[deployment.artifact].files) // 2**20
        needed = weights + deployment.prompt_cache_mib + headroom_mib
        assert needed <= _mib(deployment.resources.memory_limit), deployment.name


def test_every_llama_server_is_told_its_cache_limit() -> None:
    catalog = load_catalog(CATALOG)
    for deployment in catalog.deployments.values():
        if deployment.runtime is Runtime.MLX:
            continue
        args = llama_args(deployment, catalog.artifacts[deployment.artifact], "/models", 1)
        assert args[args.index("--cache-ram") + 1] == str(deployment.prompt_cache_mib)
