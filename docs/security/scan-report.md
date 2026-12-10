# Security scan report

Generated 2026-12-10 by `make security-test`.

## Secrets

gitleaks over the git history: no leaks.

## Manifest misconfigurations (HIGH, CRITICAL)

| profile | id | severity | resource | finding |
|---|---|---|---|---|
| local-full.yaml | KSV-0014 | HIGH | - | Root file system is not read-only |
| local-full.yaml | KSV-0109 | HIGH | - | ConfigMap with secrets |
| production-gpu.yaml | KSV-0014 | HIGH | - | Root file system is not read-only |
| production-gpu.yaml | KSV-0109 | HIGH | - | ConfigMap with secrets |

## Image vulnerabilities (linux/arm64)

| image | critical | high | fixable critical+high |
|---|---|---|---|
| chrislusf/seaweedfs:4.57 | 0 | 0 | 0 |
| curlimages/curl:8.24.0 | 0 | 0 | 0 |
| docker.io/envoyproxy/envoy:distroless-v1.40.2 | 0 | 1 | 1 |
| docker.io/envoyproxy/gateway:v1.10.1 | 0 | 0 | 0 |
| docker.io/grafana/grafana:13.4.0-distroless | 0 | 2 | 2 |
| docker.io/grafana/loki:3.7.11 | 0 | 0 | 0 |
| docker.io/grafana/tempo:3.1.1 | 0 | 4 | 4 |
| docker.io/valkey/valkey:9.2.2 | 0 | 49 | 3 |
| ecr-public.aws.com/docker/library/redis:8.6.4-alpine | 0 | 18 | 18 |
| ghcr.io/berriai/litellm-non_root:v1.108.29 | 0 | 0 | 0 |
| ghcr.io/cloudnative-pg/cloudnative-pg:1.30.2 | 0 | 0 | 0 |
| ghcr.io/cloudnative-pg/postgresql:18-minimal-trixie | 1 | 69 | 4 |
| ghcr.io/ggml-org/llama.cpp:server-v1.1.1 | 0 | 10 | 10 |
| ghcr.io/kedacore/keda-admission-webhooks:2.21.1 | 0 | 0 | 0 |
| ghcr.io/kedacore/keda-metrics-apiserver:2.21.1 | 0 | 0 | 0 |
| ghcr.io/kedacore/keda:2.21.1 | 0 | 0 | 0 |
| ghcr.io/open-webui/open-webui:v0.14.0 | 9 | 167 | 34 |
| otel/opentelemetry-collector-k8s:0.166.0 | 0 | 0 | 0 |
| quay.io/argoproj/argocd:v3.6.6 | 0 | 8 | 8 |
| quay.io/jetstack/cert-manager-cainjector:v1.21.3 | 0 | 1 | 1 |
| quay.io/jetstack/cert-manager-controller:v1.21.3 | 0 | 2 | 2 |
| quay.io/jetstack/cert-manager-webhook:v1.21.3 | 0 | 1 | 1 |
| quay.io/keycloak/keycloak:26.8.2 | 0 | 2 | 1 |
| quay.io/kiwigrid/k8s-sidecar:2.14.3 | 0 | 15 | 15 |
| quay.io/prometheus-operator/prometheus-config-reloader:v0.95.2 | 0 | 0 | 0 |
| quay.io/prometheus-operator/prometheus-operator:v0.95.2 | 0 | 0 | 0 |
| quay.io/prometheus/alertmanager:v0.35.1 | 0 | 2 | 2 |
| quay.io/prometheus/node-exporter:v1.13.1-distroless | 0 | 0 | 0 |
| quay.io/prometheus/prometheus:v3.16.0-distroless | 0 | 2 | 2 |
| registry.k8s.io/kube-state-metrics/kube-state-metrics:v2.21.0 | 0 | 0 | 0 |

SBOMs (CycloneDX) are written to `~/.llmops/sbom/`.
