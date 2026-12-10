# ADR-0001: Colima provides the Linux VM

Status: accepted (2026-12-10)

## Context
The Mac had no container runtime. Containers need a Linux VM, and the platform must be free to use in a company.

## Decision
Colima 0.10.3 with the macOS Virtualization framework (vz) and virtiofs, in a dedicated profile `llmops`. 6 vCPU / 24 GiB for local-full, 4 / 10 for local-minimal.

## Consequences
No licence cost and a scriptable lifecycle. The VM has no GPU access, so anything in this cluster runs on CPU (see
[GPU in a pod](../research/gpu-in-pod.md) for the krunkit alternative). All kind nodes share this one VM.

## Alternatives considered
Docker Desktop (paid licence above its free tier). OrbStack (paid licence for business use).
