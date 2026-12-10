# ADR-0004: Plain Deployments locally, KServe LLMInferenceService in production

Status: accepted (2026-12-10)

## Context
KServe's LLMInferenceService targets vLLM with llm-d on GPUs and needs more capacity than the 6 vCPU budget leaves.

## Decision
Locally each model version is a Deployment, Service, PodDisruptionBudget and optional KEDA ScaledObject, generated from the model catalog. The production profile uses LLMInferenceService v1alpha2 (KServe 0.21).

## Consequences
The client contract (aliases, API, auth) is identical. The serving object model differs, so rollout behaviour must be re-validated on GPUs.

## Alternatives considered
Running KServe in raw-deployment mode locally (more controllers, still not vLLM).
