# ADR-0005: SeaweedFS holds the model artifacts

Status: accepted (2026-12-10)

## Context
An S3 API is needed for the model store. MinIO's community edition was archived in 2026.

## Decision
SeaweedFS 4.57 from a small manifest in this repository, with an admin identity for publishing and a read-only identity for inference pods.

## Consequences
Apache-2.0 and little overhead. A single replica: the host model cache is the real source for re-publishing.

## Alternatives considered
Garage (AGPL). The SeaweedFS Helm chart (deploys far more components than one local replica needs).
