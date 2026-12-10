"""Access to a running local platform, shared by the live test suites."""

from __future__ import annotations

import ssl
from dataclasses import dataclass
from pathlib import Path

import httpx
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "https://api.llmops.localhost:8443"


@dataclass(frozen=True)
class Platform:
    base_url: str
    ca_file: Path
    master_key: str

    def http(self, key: str | None = None, timeout: float = 180.0) -> httpx.Client:
        headers = {"Authorization": f"Bearer {key}"} if key is not None else {}
        context = ssl.create_default_context(cafile=str(self.ca_file))
        return httpx.Client(
            base_url=self.base_url, headers=headers, verify=context, timeout=timeout
        )

    def openai(self, key: str | None = None) -> OpenAI:
        return OpenAI(
            base_url=f"{self.base_url}/v1",
            api_key=key or self.master_key,
            http_client=self.http(),
            max_retries=0,
        )


def load_platform() -> Platform:
    ca_file = ROOT / ".certs" / "ca.crt"
    key_file = ROOT / ".secrets" / "litellm-master-key"
    if not ca_file.is_file() or not key_file.is_file():
        raise RuntimeError("platform is not deployed; run 'make deploy' first")
    return Platform(BASE_URL, ca_file, key_file.read_text().strip())
