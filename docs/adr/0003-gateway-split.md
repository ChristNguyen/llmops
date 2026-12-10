# ADR-0003: Envoy Gateway is the access plane, LiteLLM OSS is the LLM gateway

Status: accepted (2026-12-10)

## Context
One component should own transport security and request admission, another model semantics. LiteLLM puts JWT authentication, audit logs, IP allowlists and request size limits behind an Enterprise licence (docs.litellm.ai/docs/enterprise, checked 2026-12-10).

## Decision
Envoy Gateway 1.10.1 does TLS, JWT validation, coarse rate limit, 1 MiB request limit, request ids and access logs. LiteLLM 1.108 (LTS) does virtual keys, teams, budgets, RPM/TPM, spend, aliases, weighted routing, retries and fallbacks. No LiteLLM licence key is configured.

## Consequences
Everything used is open source. Admin actions are attributed in Envoy access logs (`admin_user`), which is weaker than a product audit log: it records who called which path, not what changed.

## Alternatives considered
Envoy AI Gateway (a second token-accounting plane, so not deployed). Kong or APISIX (AI features partly paid).
