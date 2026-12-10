# Operations runbook (local platform)

All commands run from the repository root. Scripts use only the repo-local
kubeconfig and the `kind-llmops` context. For ad-hoc `kubectl`, run
`source scripts/lib/env.sh` and use `kc`.

## Start, stop, remove
| Task | Command |
|---|---|
| First install | `make bootstrap && make models && make native-up && make deploy` |
| After a reboot | `make bootstrap && make native-up` (existing cluster is reused) |
| Health | `make status`, `make doctor` |
| Stop, keep data | `make stop` |
| Remove cluster and VM | `make destroy` (type the cluster name) |

## Access
CA certificate: `.certs/ca.crt`. API `https://api.llmops.localhost:8443/v1`,
chat `https://chat.llmops.localhost:8443`, Grafana `https://grafana.llmops.localhost:8443`,
Keycloak `https://auth.llmops.localhost:8443`. Test credentials are in `.secrets/`.

## Tenants and keys
Edit `platform/identity/tenants.yaml`, then `make tenants`. Removal is manual
through the admin API. `make rotate-keys` replaces the master and tenant keys.

## Release a model version (canary)
1. Add the artifact (pinned revision and SHA-256) and a deployment to the catalog.
2. Give the new target a small weight on the alias.
3. `make models && make render`, review the diff, commit, `make deploy`.
4. Watch the "LLM gateway" dashboard by `model_id`.
5. Promote by moving the weight; remove the old target in a later change.

## Roll back
Revert the catalog commit, `make render`, `make deploy`. For a bad pod rollout
only: `kc -n llm-inference rollout undo deploy/<name>`, then fix Git so the next
deploy does not reapply it.

## Backup and restore
`make backup` writes database dumps and secrets to `~/.llmops/backups/<time>/`
(mode 0600). Copy it off the machine for real disaster recovery.

- Same cluster: `make restore` (stops the gateway and Keycloak during restore).
- New machine or cluster: `scripts/restore.sh --secrets-only <dir>`,
  `make bootstrap models native-up deploy`, then `make restore`.

Not backed up: metrics, logs, traces, Open WebUI chats, model files.

## Alerts
| Alert | First checks |
|---|---|
| InferenceBackendDown / ReplicasDegraded | `kc -n llm-inference get pods`, `describe` the pod: init (download or checksum) or OOM |
| InferenceQueueBacklog | Expected under load; KEDA scales `chat-small`. Check CPU headroom |
| NativeBackendDown | `scripts/native.sh status`, logs in `~/.llmops/logs`, `make native-up` |
| GatewayErrorRateHigh | Gateway dashboard by status and model; `kc -n llm-gateway logs deploy/litellm` |
| GatewayLatencyHighP95 | Queue depth, then fallbacks in progress |
| ModelFallbackActive | The primary of an alias is failing; check its backend |
| TeamBudgetNearlyExhausted | Raise `maxBudget` in the tenant file or wait for the budget period |

## Find one request
Take `x-request-id` from the response. Grafana Explore, Loki:
`{k8s_namespace_name="envoy-gateway-system"} |= "<id>"`. Tempo:
`{ span."guid:x-request-id" = "<id>" }`. Prompts are not recorded anywhere.

## Troubleshooting seen while building
| Symptom | Cause and fix |
|---|---|
| `docker-credential-desktop` not found | A stale `~/.docker/config.json`; the project uses its own `DOCKER_CONFIG` |
| Native agents hang at start | macOS privacy protection under `~/Documents`; runtime must stay in `~/.llmops` |
| UI lists no models after key rotation | Open WebUI persisted the old key; `ENABLE_PERSISTENT_CONFIG=false` is set |
| Deploy ends with a shell syntax error | A script was edited while it was running |
| VM image download stalls | Download with `curl -C -`, then `COLIMA_DISK_IMAGE=<file> make bootstrap` |
