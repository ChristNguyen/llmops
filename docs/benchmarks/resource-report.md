# Resource report

Measured on 2026-12-10, profile `local-full`, M1 Max with 64 GiB. Pod figures are
`kubectl top` at rest, shortly after a benchmark run. Native figures were sampled
during the [benchmark](report.md).

## Kubernetes (Colima VM: 6 vCPU, 24 GiB)

| Namespace | Pods | CPU at rest | Memory |
|---|---|---|---|
| llm-inference (six llama.cpp pods) | 6 | 9m | 8.9 GiB |
| kube-system | 13 | 114m | 1.9 GiB |
| observability | 12 | 83m | 1.7 GiB |
| llm-apps (Open WebUI) | 1 | 6m | 0.9 GiB |
| llm-gateway (LiteLLM) | 1 | 6m | 0.8 GiB |
| identity (Keycloak) | 1 | 2m | 0.6 GiB |
| platform-data | 3 | 14m | 0.3 GiB |
| gateway, autoscaling, certificates, delivery, operators, storage class | 14 | 22m | 0.7 GiB |
| **Total** | **51** | **about 0.3 cores** | **about 16 GiB** |

Node view: 16.9 GiB used across the three kind nodes.

Running containers request 5.4 vCPU and 15.4 GiB, with memory limits totalling
35.5 GiB, which is more than the VM has. Each kind node also reports all 6 vCPUs
and the whole VM's memory as its own, so the scheduler believes there is three
times the real capacity. Do not use scheduling on this cluster to judge whether a
workload fits.

## Native inference (macOS)

| Server | Physical footprint | Resident set | Note |
|---|---|---|---|
| llama.cpp Metal, 2B Q4_K_M | 1.0 to 2.4 GiB | 1.6 to 3.6 GiB | model file is memory-mapped, so RSS counts it |
| mlx_lm, 9B 4-bit | 5.9 to 13.0 GiB | 2.2 to 5.0 GiB | RSS misses GPU buffers; use the footprint |

The 13 GiB peak is four concurrent long prompts. Together the two servers can
exceed the 14 GiB planned for native inference under that load.

## Disk

| What | Size |
|---|---|
| Model cache (5 models) | 8.8 GiB |
| Colima VM disk (images and volumes) | 43 GiB |

## CPU throughput ceiling

The `cpu` benchmark target used 2.0 of its 2 allowed cores throughout, so its
throughput is limited by the pod CPU limit.
