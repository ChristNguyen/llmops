"""Access to a running local platform, shared by the live test suites.

Everything goes through the public entry point (TLS, Envoy, LiteLLM) unless a
test says otherwise.
"""

from __future__ import annotations

import contextlib
import socket
import ssl
import subprocess
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "https://api.llmops.localhost:8443"
AUTH_URL = "https://auth.llmops.localhost:8443/realms/llmops/protocol/openid-connect/token"
CONTEXT = "kind-llmops"


@dataclass(frozen=True)
class Platform:
    base_url: str
    ca_file: Path
    master_key: str
    secrets_dir: Path

    def ssl_context(self) -> ssl.SSLContext:
        return ssl.create_default_context(cafile=str(self.ca_file))

    def secret(self, name: str) -> str:
        return (self.secrets_dir / name).read_text(encoding="utf-8").strip()

    def key(self, alias: str) -> str:
        """Virtual key of a tenant, as created by ``make tenants``."""
        return self.secret(f"key-{alias}")

    def http(self, key: str | None = None, timeout: float = 180.0) -> httpx.Client:
        headers = {"Authorization": f"Bearer {key}"} if key is not None else {}
        return httpx.Client(
            base_url=self.base_url, headers=headers, verify=self.ssl_context(), timeout=timeout
        )

    def openai(self, key: str | None = None) -> OpenAI:
        return OpenAI(
            base_url=f"{self.base_url}/v1",
            api_key=key or self.master_key,
            http_client=self.http(),
            max_retries=0,
        )

    def token(self, client_id: str, secret_name: str) -> str:
        """Client-credentials access token from Keycloak."""
        response = httpx.post(
            AUTH_URL,
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": self.secret(secret_name),
            },
            verify=self.ssl_context(),
            timeout=30,
        )
        response.raise_for_status()
        return str(response.json()["access_token"])

    def admin(self) -> httpx.Client:
        """Management API: needs a platform-admin JWT *and* the master key."""
        client = self.http(self.master_key)
        client.headers["x-admin-token"] = self.token("platform-admin-cli", "oidc-admin-cli-secret")
        return client

    @contextlib.contextmanager
    def temporary_key(self, **limits: Any) -> Iterator[str]:
        """A throw-away virtual key with the given limits, deleted afterwards."""
        key = f"sk-test-{uuid.uuid4().hex}"
        with self.admin() as admin:
            body = {"key": key, "key_alias": f"test-{uuid.uuid4().hex[:8]}", **limits}
            admin.post("/key/generate", json=body).raise_for_status()
            try:
                yield key
            finally:
                admin.post("/key/delete", json={"keys": [key]}).raise_for_status()


def load_platform() -> Platform:
    ca_file = ROOT / ".certs" / "ca.crt"
    secrets_dir = ROOT / ".secrets"
    key_file = secrets_dir / "litellm-master-key"
    if not ca_file.is_file() or not key_file.is_file():
        raise RuntimeError("platform is not deployed; run 'make deploy' first")
    return Platform(BASE_URL, ca_file, key_file.read_text().strip(), secrets_dir)


def kubectl(*args: str, input_text: str | None = None, check: bool = True) -> str:
    """Run kubectl against the project cluster only."""
    result = subprocess.run(
        [
            "kubectl",
            "--kubeconfig",
            str(ROOT / ".kube" / "llmops.yaml"),
            "--context",
            CONTEXT,
            *args,
        ],
        input=input_text,
        capture_output=True,
        text=True,
        check=False,
        timeout=600,
    )
    if check and result.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@contextlib.contextmanager
def port_forward(namespace: str, target: str, remote: int) -> Iterator[str]:
    """Temporarily expose an in-cluster service on loopback; yields its URL."""
    port = _free_port()
    command = [
        "kubectl", "--kubeconfig", str(ROOT / ".kube" / "llmops.yaml"), "--context", CONTEXT,
        "-n", namespace, "port-forward", target, f"{port}:{remote}",
    ]  # fmt: skip
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), 1):
                break
            time.sleep(0.2)
        else:
            raise RuntimeError(f"port-forward to {namespace}/{target} did not open")
        yield f"http://127.0.0.1:{port}"
    finally:
        process.terminate()
        process.wait(timeout=10)


def prometheus_query(base_url: str, query: str) -> list[dict[str, Any]]:
    response = httpx.get(f"{base_url}/api/v1/query", params={"query": query}, timeout=30)
    response.raise_for_status()
    return list(response.json()["data"]["result"])
