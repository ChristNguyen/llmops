"""Render Kubernetes manifests and gateway routing from the model catalog.

All functions are pure: they take the catalog and environment and return plain
data. Writing files is the caller's job (see :mod:`llmops.cli`).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from llmops.catalog import Alias, Artifact, Catalog, Deployment, Runtime, Task
from llmops.environment import Environment

Manifest = dict[str, Any]

LLAMA_PORT = 8080
PROMETHEUS_URL = "http://kps-prometheus.observability.svc.cluster.local:9090"
INFERENCE_KEY_SECRET = "inference-api-key"
MODEL_STORE_SECRET = "model-store-reader"
_UID = 65532

_FETCH_SCRIPT = """set -eu
for entry in "$@"; do
  file="${entry%%=*}"; sha="${entry##*=}"
  curl -fsS --retry 10 --retry-delay 3 --retry-all-errors \\
    --aws-sigv4 "aws:amz:us-east-1:s3" \\
    --user "${AWS_ACCESS_KEY_ID}:${AWS_SECRET_ACCESS_KEY}" \\
    -o "/models/${file}" "${MODEL_URL}/${file}"
  echo "${sha}  /models/${file}" | sha256sum -c -
done
"""


def _labels(d: Deployment) -> dict[str, str]:
    return {
        "app.kubernetes.io/name": "llama-server",
        "app.kubernetes.io/instance": d.name,
        "llmops.io/deployment": d.name,
        "llmops.io/model-version": d.version,
        "llmops.io/task": d.task.value,
    }


def _cpu_threads(limit: str) -> int:
    """Whole threads for a CPU limit, so the runtime is never CFS-throttled."""
    cores = int(limit[:-1]) / 1000 if limit.endswith("m") else float(limit)
    return max(1, int(cores))


_CONTEXT_CHECKPOINTS = 8


def llama_args(d: Deployment, artifact: Artifact, model_dir: str, threads: int | None) -> list[str]:
    """Command-line arguments shared by the in-cluster and Metal llama.cpp servers."""
    args = [
        "--model", f"{model_dir}/{artifact.files[0].path}",
        "--alias", d.name,
        "--parallel", str(d.parallel),
        "--ctx-size", str(d.parallel * d.context_per_slot),
        "--metrics",
        "--no-slots",  # the slots endpoint exposes other callers' prompts
        "--no-ui",
        "--cache-ram", str(d.prompt_cache_mib),  # the server default is 8 GiB
    ]  # fmt: skip
    if threads is not None:
        args += ["--threads", str(threads), "--threads-batch", str(threads)]
    if d.task is Task.EMBEDDING:
        args += ["--embeddings", "--pooling", "last", "--ubatch-size", str(d.context_per_slot)]
    elif d.task is Task.RERANK:
        args += ["--rerank", "--ubatch-size", str(d.context_per_slot)]
    else:
        args += ["--jinja", "--reasoning", "on" if d.thinking else "off"]
        # per slot, and outside the --cache-ram budget (server default: 32)
        args += ["--ctx-checkpoints", str(_CONTEXT_CHECKPOINTS)]
    return args


def _secret_env(name: str, secret: str, key: str) -> Manifest:
    return {"name": name, "valueFrom": {"secretKeyRef": {"name": secret, "key": key}}}


def _container_security() -> Manifest:
    return {
        "allowPrivilegeEscalation": False,
        "readOnlyRootFilesystem": True,
        "capabilities": {"drop": ["ALL"]},
    }


def _fetch_container(artifact: Artifact, catalog: Catalog, env: Environment) -> Manifest:
    entries = [f"{f.path}={f.sha256}" for f in artifact.files]
    return {
        "name": "fetch-model",
        "image": catalog.images["fetcher"],
        "command": ["sh", "-c", _FETCH_SCRIPT, "fetch-model", *entries],
        "env": [
            {"name": "MODEL_URL", "value": f"{env.model_store_url}/{artifact.storage_prefix}"},
            _secret_env("AWS_ACCESS_KEY_ID", MODEL_STORE_SECRET, "access-key"),
            _secret_env("AWS_SECRET_ACCESS_KEY", MODEL_STORE_SECRET, "secret-key"),
        ],
        "resources": {
            "requests": {"cpu": "50m", "memory": "32Mi"},
            "limits": {"cpu": "1", "memory": "256Mi"},
        },
        "securityContext": _container_security(),
        "volumeMounts": [{"name": "models", "mountPath": "/models"}],
    }


def _liveness(health: Manifest) -> Manifest:
    # generous: a saturated CPU server can be slow to answer without being dead
    return {**health, "periodSeconds": 20, "timeoutSeconds": 5, "failureThreshold": 6}


def _server_container(d: Deployment, artifact: Artifact, catalog: Catalog) -> Manifest:
    assert d.resources is not None  # guaranteed by catalog validation
    r = d.resources
    health = {"httpGet": {"path": "/health", "port": "http"}}
    args = llama_args(d, artifact, "/models", _cpu_threads(r.cpu_limit))
    return {
        "name": "llama-server",
        "image": catalog.images["llamacpp"],
        "args": ["--host", "0.0.0.0", "--port", str(LLAMA_PORT), *args],
        "env": [_secret_env("LLAMA_API_KEY", INFERENCE_KEY_SECRET, "key")],
        "ports": [{"name": "http", "containerPort": LLAMA_PORT}],
        "startupProbe": {**health, "periodSeconds": 5, "failureThreshold": 60},
        "readinessProbe": {**health, "periodSeconds": 5, "failureThreshold": 2},
        # generous: a saturated CPU server can be slow to answer without being dead
        "livenessProbe": _liveness(health),
        "lifecycle": {"preStop": {"sleep": {"seconds": 5}}},
        "resources": {
            "requests": {"cpu": r.cpu_request, "memory": r.memory_request},
            "limits": {"cpu": r.cpu_limit, "memory": r.memory_limit},
        },
        "securityContext": _container_security(),
        "volumeMounts": [
            {"name": "models", "mountPath": "/models", "readOnly": True},
            {"name": "tmp", "mountPath": "/tmp"},
        ],
    }


def _pod_spec(d: Deployment, artifact: Artifact, catalog: Catalog, env: Environment) -> Manifest:
    selector = {"matchLabels": {"llmops.io/deployment": d.name}}
    return {
        "automountServiceAccountToken": False,
        "enableServiceLinks": False,
        "terminationGracePeriodSeconds": 60,
        "securityContext": {
            "runAsNonRoot": True,
            "runAsUser": _UID,
            "runAsGroup": _UID,
            "fsGroup": _UID,
            "seccompProfile": {"type": "RuntimeDefault"},
        },
        "affinity": {
            "nodeAffinity": {
                "preferredDuringSchedulingIgnoredDuringExecution": [
                    {
                        "weight": 50,
                        "preference": {
                            "matchExpressions": [
                                {"key": "llmops.io/pool", "operator": "In", "values": ["inference"]}
                            ]
                        },
                    }
                ]
            }
        },
        "topologySpreadConstraints": [
            {
                "maxSkew": 1,
                "topologyKey": "kubernetes.io/hostname",
                "whenUnsatisfiable": "ScheduleAnyway",
                "labelSelector": selector,
            }
        ],
        "initContainers": [_fetch_container(artifact, catalog, env)],
        "containers": [_server_container(d, artifact, catalog)],
        "volumes": [
            {"name": "models", "emptyDir": {"sizeLimit": "4Gi"}},
            {"name": "tmp", "emptyDir": {"sizeLimit": "128Mi"}},
        ],
    }


def _prometheus_trigger(query: str, threshold: float, **extra: Any) -> Manifest:
    return {
        "type": "prometheus",
        **extra,
        "metadata": {
            "serverAddress": PROMETHEUS_URL,
            "query": query,
            "threshold": f"{threshold:g}",
        },
    }


def _latency_trigger(alias: str, seconds: float) -> Manifest:
    """Add capacity when callers wait too long, even before the slots are full."""
    quantile = (
        "histogram_quantile(0.95, sum by (le) (rate("
        f'litellm_request_total_latency_metric_bucket{{requested_model="{alias}"}}[2m])))'
    )
    # no traffic yields NaN, which the comparison drops before the zero fallback
    return _prometheus_trigger(f"({quantile} > 0) or vector(0)", seconds, metricType="Value")


def _autoscaler(
    d: Deployment, meta: Manifest, minimum: int, maximum: int, aliases: Sequence[str]
) -> Manifest:
    """Scale on slot demand (running plus waiting) and optionally on latency."""
    selector = f'llmops_io_deployment="{d.name}"'
    query = (
        f"sum(llamacpp:requests_processing{{{selector}}})"
        f" + sum(llamacpp:requests_deferred{{{selector}}})"
    )
    return {
        "apiVersion": "keda.sh/v1alpha1",
        "kind": "ScaledObject",
        "metadata": meta,
        "spec": {
            "scaleTargetRef": {"name": d.name},
            "minReplicaCount": minimum,
            "maxReplicaCount": maximum,
            "pollingInterval": 10,
            "advanced": {
                "horizontalPodAutoscalerConfig": {
                    "behavior": {"scaleDown": {"stabilizationWindowSeconds": 120}}
                }
            },
            "triggers": [
                # one replica per full set of slots
                _prometheus_trigger(query, d.parallel),
                *(
                    _latency_trigger(alias, d.scale_p95_seconds)
                    for alias in aliases
                    if d.scale_p95_seconds
                ),
            ],
        },
    }


def _workload(d: Deployment, catalog: Catalog, env: Environment) -> list[Manifest]:
    artifact = catalog.artifacts[d.artifact]
    replicas = d.replicas_by_profile[env.profile]
    meta = {"name": d.name, "namespace": env.inference_namespace, "labels": _labels(d)}
    selector = {"llmops.io/deployment": d.name}
    manifests: list[Manifest] = [
        {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": meta,
            "spec": {
                "replicas": replicas,
                "revisionHistoryLimit": 5,
                "strategy": {"rollingUpdate": {"maxUnavailable": 0, "maxSurge": 1}},
                "selector": {"matchLabels": selector},
                "template": {
                    "metadata": {"labels": _labels(d)},
                    "spec": _pod_spec(d, artifact, catalog, env),
                },
            },
        },
        {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": meta,
            "spec": {
                "selector": selector,
                "ports": [{"name": "http", "port": LLAMA_PORT, "targetPort": "http"}],
            },
        },
    ]
    maximum = d.max_replicas_by_profile.get(env.profile)
    if maximum is not None:
        # the autoscaler owns the replica count; setting it here would fight it
        del manifests[0]["spec"]["replicas"]
        aliases = [
            a.name
            for a in catalog.aliases_for(env.profile)
            if any(t.deployment == d.name for t in a.targets)
        ]
        manifests.append(_autoscaler(d, meta, replicas, maximum, aliases))
    if replicas > 1:
        manifests.append(
            {
                "apiVersion": "policy/v1",
                "kind": "PodDisruptionBudget",
                "metadata": meta,
                "spec": {"maxUnavailable": 1, "selector": {"matchLabels": selector}},
            }
        )
    return manifests


def inference_manifests(catalog: Catalog, env: Environment) -> list[Manifest]:
    """Deployments, Services and PDBs for the in-cluster CPU runtimes."""
    return [
        manifest
        for d in catalog.deployments_for(env.profile)
        if not d.runtime.is_native
        for manifest in _workload(d, catalog, env)
    ]


def native_service_name(deployment: str) -> str:
    return f"native-{deployment}"


def native_manifests(catalog: Catalog, env: Environment) -> list[Manifest]:
    """Selector-less Services that give macOS-native servers a cluster DNS name."""
    manifests: list[Manifest] = []
    for d in catalog.deployments_for(env.profile):
        if not d.runtime.is_native:
            continue
        name = native_service_name(d.name)
        meta = {"name": name, "namespace": env.gateway_namespace}
        port = {"name": "http", "port": d.port, "protocol": "TCP"}
        manifests.append(
            {"apiVersion": "v1", "kind": "Service", "metadata": meta, "spec": {"ports": [port]}}
        )
        manifests.append(
            {
                "apiVersion": "discovery.k8s.io/v1",
                "kind": "EndpointSlice",
                "metadata": {
                    "name": f"{name}-1",
                    "namespace": env.gateway_namespace,
                    "labels": {"kubernetes.io/service-name": name},
                },
                "addressType": "IPv4",
                "ports": [port],
                "endpoints": [{"addresses": [env.native_host_ip]}],
            }
        )
    return manifests


def _api_base(d: Deployment, env: Environment) -> str:
    if d.runtime.is_native:
        host = f"{native_service_name(d.name)}.{env.gateway_namespace}.svc.cluster.local"
        return f"http://{host}:{d.port}/v1"
    return f"http://{d.name}.{env.inference_domain}:{LLAMA_PORT}/v1"


def _upstream_model(d: Deployment) -> str:
    """The ``provider/model`` string the gateway sends to the backend."""
    if d.task is Task.RERANK:
        return f"hosted_vllm/{d.name}"
    if d.runtime is Runtime.MLX:
        return "openai/default_model"  # mlx_lm.server loads any other name from the hub
    return f"openai/{d.name}"


def _model_entry(alias: Alias, d: Deployment, weight: int, env: Environment) -> Manifest:
    return {
        "model_name": alias.name,
        "litellm_params": {
            "model": _upstream_model(d),
            "api_base": _api_base(d, env),
            "api_key": "os.environ/INFERENCE_API_KEY",
            "weight": weight,
            "input_cost_per_token": alias.input_price / 1_000_000,
            "output_cost_per_token": alias.output_price / 1_000_000,
            **({"timeout": alias.timeout_seconds} if alias.timeout_seconds else {}),
        },
        "model_info": {
            "id": f"{alias.name}::{d.name}",
            "mode": alias.task.value,
            "llmops_deployment": d.name,
            "llmops_artifact": d.artifact,
            "llmops_version": d.version,
        },
    }


def gateway_config(catalog: Catalog, env: Environment) -> Manifest:
    """LiteLLM proxy configuration for the aliases available in ``env``."""
    aliases = catalog.aliases_for(env.profile)
    models = [
        _model_entry(alias, catalog.deployments[t.deployment], t.weight, env)
        for alias in aliases
        for t in alias.targets
    ]
    callbacks = ["prometheus", "otel"] if env.otel_enabled else ["prometheus"]
    return {
        "model_list": models,
        "guardrails": [
            {
                "guardrail_name": "llmops-input",
                "litellm_params": {
                    "guardrail": "llmops_guardrail.LlmopsGuardrail",
                    "mode": "pre_call",
                    "default_on": True,
                },
            }
        ],
        "router_settings": {
            "routing_strategy": "simple-shuffle",
            "num_retries": 1,
            "timeout": 120,
            "stream_timeout": 60,
            "allowed_fails": 3,
            "cooldown_time": 20,
            "fallbacks": [{a.name: list(a.fallbacks)} for a in aliases if a.fallbacks],
            "redis_host": "os.environ/REDIS_HOST",
            "redis_port": "os.environ/REDIS_PORT",
            "redis_password": "os.environ/REDIS_PASSWORD",
        },
        "litellm_settings": {
            "callbacks": callbacks,
            "turn_off_message_logging": True,
            "request_timeout": 120,
            "json_logs": True,
            "drop_params": False,
            "telemetry": False,
            # /metrics is reachable only by Prometheus (NetworkPolicy) and is not
            # routed publicly; this avoids handing the master key to the scraper.
            "require_auth_for_metrics_endpoint": False,
        },
        "general_settings": {
            "master_key": "os.environ/LITELLM_MASTER_KEY",
            "database_url": "os.environ/DATABASE_URL",
            "store_prompts_in_spend_logs": False,
            "allow_requests_on_db_unavailable": False,
            "proxy_batch_write_at": 10,
        },
    }
