# ADR-0006: CloudNativePG and Valkey

Status: accepted (2026-12-10)

## Context
The gateway and Keycloak need PostgreSQL; rate limits and router state need a Redis-compatible store. Bitnami's free images are deprecated.

## Decision
CloudNativePG operator with one PostgreSQL 18 instance; the official Valkey chart.

## Consequences
Production raises PostgreSQL to three instances with WAL archiving and adds Valkey replicas. Locally both are single points of failure, measured in the failure recovery report.

## Alternatives considered
Bitnami charts; Redis 8 (licence).
