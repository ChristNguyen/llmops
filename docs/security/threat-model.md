# Threat model

Scope: the local platform and the intent of the production profile. Method:
STRIDE per trust boundary. "Test" names the automated check that exercises the
control; a control without a test is marked as configuration only.

## Assets
Model weights, prompts and responses, API keys and OIDC secrets, tenant usage
and budgets, the platform's ability to serve.

## Trust boundaries
1. Client to Envoy (TLS, loopback only on this machine).
2. Envoy to LiteLLM (identity established here).
3. LiteLLM to model servers (untrusted model output comes back across it).
4. Cluster to macOS host (the VM can reach host loopback services).
5. Platform to supply chain (images, charts, model files).

## Threats and controls
| ID | Threat | Control | Test | Residual risk |
|---|---|---|---|---|
| T1 | Unauthenticated use | Virtual keys; Envoy publishes only `/v1`, health and the JWT-guarded admin paths | `test_missing_or_invalid_credentials_are_rejected`, `test_admin_ui_is_not_exposed` | Health endpoints are open |
| T2 | A tenant uses another tenant's model | Per-team model allowlist | `test_tenant_cannot_use_a_model_outside_its_allowlist` | One gateway process serves all tenants |
| T3 | Management API abuse | `platform-admin` JWT at Envoy **and** master key at LiteLLM | `test_management_api_requires_an_admin_token`, `test_virtual_key_cannot_use_the_management_api` | Master key holder with cluster access bypasses Envoy |
| T4 | Resource exhaustion | RPM, TPM, budgets per key and team; 1 MiB body limit; gateway rate limit; slot limits | `test_request_rate_limit`, `test_token_rate_limit`, `test_budget_exhaustion_blocks_further_requests`, `test_oversized_request_is_rejected` | Local Envoy limit is global, not per client. Budgets are applied after the request that exceeds them |
| T5 | Prompts leak through telemetry | Message logging and spend-log prompt storage off | `test_prompt_is_not_in_*` | Open WebUI stores chat history; model servers hold prompts in memory |
| T6 | Credentials leak | Secrets fed on stdin, never in arguments or Git; keys looked up by header | `test_credentials_are_not_in_logs`, gitleaks | Secrets are plain Kubernetes Secrets, unencrypted at rest locally |
| T7 | Compromised inference pod moves laterally | Default-deny; inference pods reach only DNS and the model store; no service account token; restricted pod security | `test_inference_pods_have_no_egress_beyond_the_model_store` | Pods share one node kernel |
| T8 | Pod reaches services on the Mac | Egress to 192.168.5.0/24 denied everywhere except gateway and Prometheus | `test_other_namespaces_cannot_reach_the_macos_host` | `mlx_lm.server` has no authentication; any process in the VM host network or on the Mac can call it |
| T9 | Model servers exposed to the network | Bound to 127.0.0.1 | `test_native_servers_are_not_reachable_from_the_lan` | Other local users of the Mac |
| T10 | Tampered model file | Pinned revision and SHA-256, checked at download and again in the init container | `invalid_model_deployment` resilience scenario | MLX config files are pinned by revision only |
| T11 | Malicious model licence or format | Licence allowlist and approval status in the catalog; GGUF and safetensors only; no `trust_remote_code` | `tests/unit/test_catalog.py` | Licence text itself is reviewed by a person |
| T12 | Vulnerable images | Pinned versions; trivy and SBOM in `make security-test` | scan report | See assessment; no automated patching |
| T13 | Spoofed identity headers | Envoy removes client-supplied `x-tenant-id` and `x-admin-user` | configuration only | |
| T14 | Prompt injection | Tools are executed by the caller, with its own allowlist (see `examples/agent_tools.py`) | out of platform scope | The platform does not filter content; no guardrail model is deployed |
| T15 | Repudiation of admin actions | Envoy access log records the admin user and path | configuration only | No tamper-evident audit store; request bodies are not recorded |

## Not covered
Content moderation, checks on model output, PII detection beyond the gateway's input
patterns, encryption at rest, node or VM compromise,
denial of service from the host itself, enterprise SSO federation, key rotation
on a schedule (a manual `make rotate-keys` exists).
