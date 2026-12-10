# ADR-0010: Prompts and responses are not recorded

Status: accepted (2026-12-10)

## Context
Logs, traces and spend records are read by more people than the data in prompts is meant for.

## Decision
LiteLLM message logging off and prompt storage in spend logs off; llama.cpp without slot or verbose logging; Open WebUI chat history stays in its own volume.

## Consequences
Debugging uses ids and token counts. A canary test checks container logs, Loki, Tempo and the spend log. Open WebUI does store conversations, by design, in its volume.

## Alternatives considered
Redacted sampling (needs a PII pipeline).
