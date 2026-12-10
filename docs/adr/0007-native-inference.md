# ADR-0007: Metal and MLX servers run on macOS, reached through the VM host gateway

Status: accepted (2026-12-10)

## Context
Containers in a Colima `vz` VM cannot use the Apple GPU. A krunkit VM can expose it
to pods at a fraction of Metal's speed ([measurement](../research/gpu-in-pod.md)),
so the fast servers stay on macOS.

## Decision
llama.cpp and mlx_lm run as launchd user agents bound to 127.0.0.1. Pods reach them through a selector-less Service and an EndpointSlice pointing at Lima's host gateway 192.168.5.2. The runtime lives in ~/.llmops because macOS privacy protection stops launchd agents from reading ~/Documents.

## Consequences
A gate test showed that any VM process can then reach every macOS loopback service, so egress to 192.168.5.0/24 is denied in every namespace except for the gateway (two ports) and Prometheus (metrics port). mlx_lm has no authentication; llama.cpp requires an API key. A process on the VM host network is not covered by NetworkPolicy.

## Alternatives considered
Binding to a LAN address (exposes models to the network). Ollama (another model format and API layer).
