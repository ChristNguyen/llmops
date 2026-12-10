# ADR-0002: kind with kindnet

Status: accepted (2026-12-10)

## Context
Upstream Kubernetes behaviour, several nodes and enforced NetworkPolicy are needed within a small budget.

## Decision
kind 0.33.0, Kubernetes 1.36.4 node image pinned by digest, one control plane and two workers, default CNI. A gate test proved kindnet enforces both deny-all and ipBlock rules (probe pod allowed: HTTP 200; other pod: no connection), so Calico was not added.

## Consequences
Manifests are portable to managed Kubernetes. kind is not a production distribution, and node failure cannot be tested meaningfully.

## Alternatives considered
k3d (K3s differs more from upstream), minikube (multi-node less ergonomic), Calico (kept as the fallback had the gate failed).
