"""Connection settings shared by the examples.

export LLMOPS_API_KEY="$(cat .secrets/key-research-agents)"
"""

from __future__ import annotations

import os
import ssl
from pathlib import Path

import httpx
from openai import OpenAI

BASE_URL = os.environ.get("LLMOPS_BASE_URL", "https://api.llmops.localhost:8443/v1")
CA_FILE = os.environ.get("LLMOPS_CA", str(Path(__file__).resolve().parents[1] / ".certs/ca.crt"))


class ConfigurationError(RuntimeError):
    """A required setting is missing."""


def api_key() -> str:
    key = os.environ.get("LLMOPS_API_KEY")
    if not key:
        raise ConfigurationError("set LLMOPS_API_KEY to a virtual key (see .secrets/key-*)")
    return key


def http_client(timeout: float = 120.0) -> httpx.Client:
    """An HTTP client that trusts the platform's private CA, and nothing else."""
    return httpx.Client(verify=ssl.create_default_context(cafile=CA_FILE), timeout=timeout)


def openai_client() -> OpenAI:
    return OpenAI(base_url=BASE_URL, api_key=api_key(), http_client=http_client(), max_retries=2)
