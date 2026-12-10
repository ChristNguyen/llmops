# Apple GPU inside a Kubernetes pod

Measured on 2026-12-10, M1 Max, macOS 26.7.1, **on battery power**. Setup:
[infrastructure/local-gpu](../../infrastructure/local-gpu/README.md).

## Result

A pod that requests `devic.es/dri: 1` gets the GPU. llama.cpp inside it reports
`Virtio-GPU Venus (Apple M1 Max)` (Vulkan, translated to Metal on the host).

Same GGUF file (Qwen3.5 2B Q4_K_M), `llama-bench -p 512 -n 128`, 3 runs:

| Where | Prompt tokens/s | Generated tokens/s |
|---|---|---|
| Pod, GPU (Vulkan over Venus) | 1058 | 44 |
| Pod, CPU only, 4 vCPU | 127 | 32 |
| macOS, Metal | 2098 | 133 |

The pod GPU reads prompts about 8 times faster than the CPU, but generates only
1.4 times faster, and reaches one third of Metal when generating. The two builds
differ (the pod image carries llama.cpp build 8642541, macOS build 12977), so
treat the comparison with Metal as approximate.

## What did not change the result

Disabling integer dot product, asynchronous submission, graph optimisation and
Mesa's Venus feedback paths, preferring host memory, and flash attention: all
stayed between 41 and 44 generated tokens/s. The device reports
`matrix cores: none` and `int dot: 0`.

## What was needed

- The `quay.io/ramalama/ramalama` image (pinned by digest). The upstream
  `ghcr.io/ggml-org/llama.cpp:server-vulkan` image found no usable GPU.
- A generic device plugin that offers `/dev/dri`. Its `count: 4` lets four pods
  share the one GPU, with no memory or compute isolation between them.

## Limits

minikube's krunkit driver is experimental. This cluster has one node. NetworkPolicy,
multi-node scheduling and the platform services were not tried on it.
