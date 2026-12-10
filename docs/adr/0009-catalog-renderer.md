# ADR-0009: A model catalog renders the manifests

Status: accepted (2026-12-10)

## Context
Model versions, routing weights, licences and checksums must not drift apart.

## Decision
models/catalog/catalog.yaml is validated (approval, licence, resources, alias targets) and rendered to Kubernetes manifests and the gateway config. Generated files are committed; deploy fails if they are stale.

## Consequences
Rollback is a Git revert plus render. This is a build step, not an operator: nothing reconciles the catalog at runtime.

## Alternatives considered
A custom operator (unjustified for this size). Hand-written manifests per model.
