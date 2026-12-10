"""Prompt privacy, network isolation and exposure."""

from __future__ import annotations

import json
import socket
import subprocess
import time
import uuid
from dataclasses import dataclass

import httpx
import pytest
from platform_client import Platform, kubectl, port_forward

NATIVE_HOST = "192.168.5.2"


@dataclass(frozen=True)
class Canary:
    """A unique prompt, plus the identifiers of the request that carried it."""

    text: str
    request_id: str
    response_id: str


def _sql(statement: str) -> str:
    return kubectl(
        "-n", "platform-data", "exec", "pg-1", "-c", "postgres", "--",
        "psql", "-d", "litellm", "-tAc", statement,
    ).strip()  # fmt: skip


def _spend_row(response_id: str) -> str:
    return _sql(f"select s::text from \"LiteLLM_SpendLogs\" s where request_id = '{response_id}'")


@pytest.fixture(scope="module")
def canary(platform: Platform) -> Canary:
    text = f"canary-{uuid.uuid4().hex}"
    with platform.http(platform.key("research-agents")) as http:
        response = http.post(
            "/v1/chat/completions",
            json={
                "model": "chat-small",
                "messages": [{"role": "user", "content": f"Repeat this exact code: {text}"}],
                "max_tokens": 60,
                "temperature": 0,
            },
        )
    response.raise_for_status()
    value = Canary(text, response.headers["x-request-id"], response.json()["id"])
    deadline = time.monotonic() + 90
    while not _spend_row(value.response_id):  # spend rows are written in batches
        assert time.monotonic() < deadline, "the request never reached the spend log"
        time.sleep(3)
    time.sleep(30)  # log shipping and span export
    return value


def test_prompt_is_not_in_container_logs(canary: Canary) -> None:
    for namespace in ("llm-gateway", "llm-inference", "envoy-gateway-system"):
        for pod in kubectl("-n", namespace, "get", "pods", "-o", "name").split():
            logs = kubectl("-n", namespace, "logs", pod, "--all-containers", "--since=10m")
            assert canary.text not in logs, f"{namespace}/{pod}"


def _loki_count(url: str, selector: str) -> int:
    response = httpx.get(
        f"{url}/loki/api/v1/query_range",
        params={"query": selector, "since": "15m", "limit": 50},
        timeout=60,
    )
    response.raise_for_status()
    return sum(len(s["values"]) for s in response.json()["data"]["result"])


def test_prompt_is_not_in_loki(canary: Canary) -> None:
    everything = '{k8s_namespace_name=~".+"}'
    with port_forward("observability", "svc/loki", 3100) as url:
        # guard against a vacuous pass: this very request must have been shipped
        assert _loki_count(url, f'{everything} |= "{canary.request_id}"') > 0
        assert _loki_count(url, f'{everything} |= "{canary.text}"') == 0


def test_prompt_is_not_in_traces(canary: Canary) -> None:
    with port_forward("observability", "svc/tempo", 3200) as url:
        query = f'{{ span."guid:x-request-id" = "{canary.request_id}" }}'
        found = httpx.get(f"{url}/api/search", params={"q": query}, timeout=60).json()
        assert found.get("traces"), "the request has no trace: the check would be vacuous"
        body = httpx.get(f"{url}/api/traces/{found['traces'][0]['traceID']}", timeout=60).text
    assert "litellm" in body, "gateway spans are missing from the trace"
    assert canary.text not in body


def test_prompt_is_not_in_the_gateway_database(canary: Canary) -> None:
    row = _spend_row(canary.response_id)
    assert row and canary.text not in row


def test_credentials_are_not_in_logs(platform: Platform, canary: Canary) -> None:
    secrets = [platform.master_key] + [
        platform.key(a) for a in ("research-agents", "apps-assistant", "open-webui")
    ]
    # Never put a secret into a query: Loki logs its queries. Fetch candidates by
    # prefix and compare here.
    with port_forward("observability", "svc/loki", 3100) as url:
        response = httpx.get(
            f"{url}/loki/api/v1/query_range",
            params={
                "query": '{k8s_namespace_name=~".+", k8s_pod_name!="loki-0"} |= "sk-"',
                "since": "15m",
                "limit": 5000,
            },
            timeout=60,
        )
    response.raise_for_status()
    lines = [line for s in response.json()["data"]["result"] for _, line in s["values"]]
    leaked = sum(any(secret in line for secret in secrets) for line in lines)
    assert leaked == 0


def _probe(namespace: str, labels: str, url: str) -> str:
    """HTTP status seen from a short-lived pod, '000' if the connection fails."""
    name = f"probe-{uuid.uuid4().hex[:8]}"
    # the pause lets the pod's network policy be programmed before the request
    curl = f"sleep 3; curl -s -m 6 -o /dev/null -w '%{{http_code}}' {url}; true"
    spec = {
        "spec": {
            "automountServiceAccountToken": False,
            "securityContext": {
                "runAsNonRoot": True,
                "runAsUser": 65532,
                "seccompProfile": {"type": "RuntimeDefault"},
            },
            "containers": [
                {
                    "name": name,
                    "image": "curlimages/curl:8.24.0",
                    "command": ["sh", "-c", curl],
                    "securityContext": {
                        "allowPrivilegeEscalation": False,
                        "capabilities": {"drop": ["ALL"]},
                    },
                }
            ],
        }
    }
    kubectl("-n", namespace, "run", name, "--image=curlimages/curl:8.24.0", "--restart=Never",
            f"--labels={labels}", f"--overrides={json.dumps(spec)}")  # fmt: skip
    try:
        kubectl("-n", namespace, "wait", "--for=jsonpath={.status.phase}=Succeeded",
                f"pod/{name}", "--timeout=120s")  # fmt: skip
        return kubectl("-n", namespace, "logs", name).strip()[-3:]
    finally:
        kubectl("-n", namespace, "delete", "pod", name, "--wait=false")


@pytest.mark.parametrize(
    "url",
    [
        "https://huggingface.co/",
        f"http://{NATIVE_HOST}:18081/health",
        "http://litellm.llm-gateway.svc.cluster.local:4000/health/liveliness",
    ],
)
def test_inference_pods_have_no_egress_beyond_the_model_store(url: str) -> None:
    assert _probe("llm-inference", "app.kubernetes.io/name=llama-server", url) == "000"


def test_probe_can_reach_what_is_allowed() -> None:
    """Positive control: without it, a broken probe would look like a blocked one."""
    url = "http://seaweedfs-s3.platform-data.svc.cluster.local:8333/models"
    assert _probe("llm-inference", "app.kubernetes.io/name=llama-server", url) != "000"


@pytest.mark.parametrize("namespace", ["default", "observability"])
def test_other_namespaces_cannot_reach_the_macos_host(namespace: str) -> None:
    assert _probe(namespace, "app=probe", f"http://{NATIVE_HOST}:18082/health") == "000"


def test_native_servers_are_not_reachable_from_the_lan() -> None:
    result = subprocess.run(
        ["ipconfig", "getifaddr", "en0"], capture_output=True, text=True, check=False
    )
    address = result.stdout.strip()
    if not address:
        pytest.skip("no LAN address on en0")
    for port in (18081, 18082, 8443):
        with socket.socket() as sock:
            sock.settimeout(3)
            assert sock.connect_ex((address, port)) != 0, f"port {port} is open on {address}"
