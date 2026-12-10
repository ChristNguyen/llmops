# ADR-0008: Small Apache-2.0 Qwen models

Status: accepted (2026-12-10)

## Context
Models must fit 24 GiB of VM memory plus about 14 GiB of native memory and have a licence that allows commercial use.

## Decision
Qwen3.5 0.8B and 2B (GGUF), Qwen3.5 9B (MLX 4-bit), Qwen3 embedding and reranker 0.6B. Repository, revision and SHA-256 are pinned in the catalog. Thinking mode is off.

## Consequences
Good enough to exercise the platform, not a statement about answer quality. chat-default v2 serves the same weights with a larger context: it exercises rollout mechanics only.

## Alternatives considered
Larger models (do not fit with the platform running).
