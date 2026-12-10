"""The few gateway calls the lifecycle tools need, behind their protocols."""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Any

import httpx

from llmops.evaluation import Answer, CompletionError
from llmops.rag import RagError


class GatewayClient:
    """Completer, embedder and reranker over one authenticated HTTP client."""

    def __init__(
        self,
        client: httpx.Client,
        embed_model: str = "embed-default",
        rerank_model: str = "rerank-default",
    ) -> None:
        self._client = client
        self._embed_model = embed_model
        self._rerank_model = rerank_model

    def _post(self, path: str, body: dict[str, Any]) -> Any:
        response = self._client.post(path, json=body)
        response.raise_for_status()
        return response.json()

    def complete(self, model: str, messages: list[dict[str, str]], max_tokens: int) -> Answer:
        body = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": 0}
        started = time.perf_counter()
        try:
            data = self._post("/v1/chat/completions", body)
            text = data["choices"][0]["message"]["content"] or ""
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            raise CompletionError(f"{type(exc).__name__}: {exc}"[:200]) from exc
        return Answer(text, time.perf_counter() - started)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        try:
            data = self._post("/v1/embeddings", {"model": self._embed_model, "input": list(texts)})
            return [item["embedding"] for item in data["data"]]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise RagError(f"embedding failed: {exc}") from exc

    def rerank(self, query: str, passages: Sequence[str]) -> list[int]:
        body = {"model": self._rerank_model, "query": query, "documents": list(passages)}
        try:
            data = self._post("/v1/rerank", body)
            ranked = sorted(data["results"], key=lambda r: r["relevance_score"], reverse=True)
            return [item["index"] for item in ranked]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise RagError(f"reranking failed: {exc}") from exc
