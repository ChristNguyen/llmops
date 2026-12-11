# Kế hoạch tự host LLM: tài nguyên, SLO, HA, mạng, engine, cách chạy

Viết ngày 11/12/2026. Phần GPU là **ước tính**, chưa chạy trên GPU thật nào.

## 1. Cách chạy

### Demo trên máy Apple Silicon (đã chạy thật)

```bash
make bootstrap && make models && make native-up && make deploy && make smoke-test   # lần đầu
make stop                                   # tắt, giữ nguyên dữ liệu
make bootstrap && make native-up            # bật lại
make status && make smoke-test              # kiểm tra
```

Địa chỉ và khoá API xem [README](../README.md); sự cố xem
[runbook](runbooks/operations.md). Bước "bật lại" được suy từ script, chu trình
tắt rồi bật chưa được chạy thử từ đầu tới cuối.

### Trên GPU thật (mới có cấu hình)

Thử một máy trước, theo [tài liệu vLLM](https://docs.vllm.ai/en/stable/deployment/docker.html):

```bash
docker run --runtime nvidia --gpus all -v ~/.cache/huggingface:/root/.cache/huggingface \
  -p 8000:8000 --ipc=host vllm/vllm-openai:latest \
  --model Qwen/Qwen3.5-9B --reasoning-parser qwen3 \
  --enable-auto-tool-choice --tool-call-parser qwen3_coder
```

Đo tải bằng [GuideLLM](https://github.com/vllm-project/guidellm):

```bash
guidellm run --backend kind=openai_http,target=http://localhost:8000 --profile kind=sweep \
  --constraint kind=max_duration,seconds=30 \
  --data kind=synthetic_text,prompt_tokens=512,output_tokens=256
```

Sau đó triển khai cụm Kubernetes theo [hướng dẫn chuyển sang GPU](production-migration/guide.md).

## 2. vLLM hay SGLang

| Engine | Dùng khi | Ghi chú |
|---|---|---|
| [vLLM](https://github.com/vllm-project/vllm) | mặc định cho production | profile GPU của repo dùng nó qua KServe + llm-d |
| [SGLang](https://github.com/sgl-project/sglang) | lựa chọn thay thế ngang hàng | bản hiện tại cần CUDA 13 |
| [TensorRT-LLM](https://github.com/NVIDIA/TensorRT-LLM) | chỉ NVIDIA, cần ép hiệu năng | có [bảng throughput công bố](https://nvidia.github.io/TensorRT-LLM/performance/perf-overview.html) |
| llama.cpp, MLX | máy cá nhân, CPU, Apple | bản demo này |
| [TGI](https://github.com/huggingface/text-generation-inference) | không dùng cho dự án mới | repo đã đóng băng từ 21/03/2026 |

Chọn vLLM trước, rồi đo cả vLLM và SGLang bằng đúng model và tải của bạn. Cả hai
đều có API kiểu OpenAI nên đổi engine không đổi client.

| Kỹ thuật | Giúp gì | Trạng thái ở đây |
|---|---|---|
| Continuous batching | nhiều request chung một lượt GPU | llama.cpp slot (rút gọn) |
| Prefix caching, chunked prefill | giảm TTFT, ITL ổn định hơn | vLLM bật mặc định; chưa đo |
| Tensor parallel | model lớn hơn một GPU | cấu hình cho `chat-pro` |
| Nhiều replica + định tuyến theo cache | tăng tải, HA | llm-d, mới cấu hình |
| Tách prefill/decode | tải rất lớn, giữ ITL | chưa cấu hình |
| FP8 / INT4 | bớt bộ nhớ, nhanh hơn | cần kiểm chất lượng bằng `make eval` |
| Speculative decoding | giảm ITL ở một số tải | thử trên Metal thì chậm đi (70 → 38 tok/s) |

## 3. Tính tài nguyên

```bash
make capacity-estimate                       # sửa capacity/gpu-plan.yaml trước
make capacity-estimate GPU=h100-sxm PRECISION=fp8 SCALE=3
make capacity-estimate COMPARE=1             # so các loại GPU
make capacity                                # máy này: bộ nhớ và replica theo số đo
```

Cách tính cho một replica gồm `n` GPU:

- Bộ nhớ = weights + số request đồng thời × (số token × KV mỗi token + state cố định).
  Model lai như Qwen3.5 có state riêng cho mỗi request (27B: khoảng 157 MB).
- TTFT = FLOP đọc prompt / (TFLOPS × hiệu suất).
- ITL = max(byte phải đọc / băng thông, FLOP / TFLOPS) của một bước decode.
- Batch = số lớn nhất còn vừa bộ nhớ và còn đạt SLO.
- Replica = tổng (req/s cao điểm × 1,2 / req/s mỗi replica), rồi cộng dự phòng.

Phương pháp theo [llm-d-planner](https://github.com/llm-d-incubation/llm-d-planner).
Hiệu suất (typical 40% FLOPS, 70% băng thông) là giả định, được chọn để ước tính
nằm dưới throughput tối đa TensorRT-LLM công bố (bằng 46–93% số đó).

### Ví dụ (`capacity/gpu-plan.yaml`, H200, BF16, SLO production)

| Alias | Model | Tải cao điểm | Replica cần / triển khai | GPU (hiệu suất cao..thấp) |
|---|---|---|---|---|
| `chat-pro` | Qwen3.5-27B | chat 10 + RAG 2 req/s | 4 / 6 | 6 (6..10) |
| `chat-default` | Qwen3.5-9B | agent 10 + code 12,5 req/s | 5 / 8 | 8 (8..12) |

Phải mua **3 node × 8 = 24 GPU**, 14 GPU chạy model, GPU tối đa khoảng 16,8 kW.
So cùng tải: B200 cần 2 node (16 GPU), L40S cần 10 node (40 GPU), H100 NVL 4 node
(16 GPU). CPU, RAM, điện làm mát và giá tiền không nằm trong ước tính.

### Máy này (đo thật bằng `make capacity-bench`, rồi `make capacity`)

Bộ nhớ mỗi replica: `chat-default-metal` 1,64 GiB, `chat-pro` 6,74 GiB. Với lượng
dùng trong `usage.yaml` (khoảng 500 người) và SLO mức demo:

| Model | Tác vụ | req/s cao điểm | req/s mỗi replica | Replica cần |
|---|---|---|---|---|
| `chat-default-metal` | agent-step, chat | 1,0 và 0,5 | 0,104 và 0,224 | 16 (tức 16 máy như máy này) |
| `chat-pro` | chat, RAG | 1,5 và 0,25 | không đạt SLO | không tính được |

`chat-pro` trên MLX mất 3,1 giây mới ra token đầu với prompt 512 token và 22 giây
với 4.096 token, nên một request đơn lẻ đã vỡ SLO. Mỗi mức tải chỉ đo 3–4 request
nên các số này để tham khảo: mức 4 đồng thời của `chat` trên Metal chỉ trượt TTFT
0,4 giây, đo kỹ hơn có thể giảm vài replica.

## 4. SLO đo theo gì

| Chỉ số | Nghĩa | Đo ở đâu |
|---|---|---|
| Availability | tỉ lệ request không lỗi 5xx/timeout | gateway (LiteLLM) |
| TTFT p95 | chờ token đầu | gateway; trên GPU: `vllm:time_to_first_token_seconds` |
| ITL p95 | giữa hai token | `vllm:inter_token_latency_seconds`; llama.cpp chỉ cho trung bình |
| E2E p95 | cả câu trả lời | gateway; `vllm:e2e_request_latency_seconds` |
| Goodput | req/s tối đa vẫn đạt SLO | đo tải |
| Hàng đợi, KV cache | bão hoà, dùng để scale | `vllm:num_requests_waiting`, `vllm:kv_cache_usage_perc` |
| Chất lượng, chi phí | tỉ lệ đạt bộ đánh giá, tiền mỗi 1M token | `make eval`, `make cost` |

Mục tiêu theo từng tác vụ (chat, code, RAG, agent, batch) ở
[`capacity/tasks.yaml`](../capacity/tasks.yaml): mức `production` lấy giữa các khoảng
của llm-d-planner, mức `demo` và `agent-step` do mình đặt. Ví dụ chat: TTFT 0,3 s,
ITL 32,5 ms, E2E 8,6 s.

Đừng dùng `litellm_deployment_latency_per_output_token` làm ITL: với request stream
nó bằng TTFT chia số token (đọc từ mã nguồn trong pod).

### SLO đang được giám sát (đã chạy trên demo)

| SLO ở gateway, theo từng alias | Mục tiêu | Request "xấu" |
|---|---|---|
| availability | 99,5% | lỗi 5xx, 408 (không tính 4xx như sai key, hết quota) |
| ttft | 95% | token đầu sau hơn 10 giây (chỉ request stream) |
| e2e | 95% | cả câu trả lời hơn 60 giây |

Gateway không biết request thuộc tác vụ nào, nên ngưỡng lấy mức lỏng nhất trong
các tác vụ của `usage.yaml`: ngưỡng 2 giây đã báo động sai ngay khi đo tải RAG.
Muốn chặt hơn thì tách mỗi loại tác vụ một alias.

Sửa [`objectives.yaml`](../platform/observability/slo/objectives.yaml) rồi
`make render`: sinh ra recording rule, alert và dashboard Grafana "Service level
objectives". Alert theo cách đốt ngân sách lỗi của Google SRE: **critical** khi đốt
nhanh hơn 14,4 lần trong cả 1 giờ và 5 phút, **warning** khi hơn 6 lần trong 6 giờ
và 30 phút; ít hơn 10 request thì không báo. `make test-alerts` chạy unit test của
các alert bằng `promtool`.

Giới hạn: Prometheus của demo chỉ giữ 24 giờ nên không tính được ngân sách 30 ngày;
ITL chỉ có giá trị trung bình của llama.cpp, không có alert; request gọi thẳng
một deployment vẫn tính vào alias của nó.

## 5. HA

| Lớp | Production (đã cấu hình) | Demo (đang chạy) |
|---|---|---|
| Envoy Gateway | 3 bản sau LoadBalancer | 1 |
| LiteLLM (không giữ trạng thái) | 3 bản, trải theo zone, PDB | 2 |
| PostgreSQL (key, ngân sách) | 3 instance, lưu WAL ra S3 | 1 |
| Valkey (rate limit) | có replica | 1 |
| Model server | ≥2 replica, khác node, fallback giữa alias | 1 mỗi model, trừ `chat-small` |
| Giám sát | Prometheus 2, Alertmanager 3 | 1 |

- Đơn vị hỏng là một replica; replica dùng 8 GPU thì dự phòng là cả node.
- N+1 theo node: bộ tính chọn số node và replica sao cho mất một node bất kỳ vẫn
  đủ replica cho tải cao điểm.
- Tần suất tham khảo: [Meta, bài Llama 3](https://arxiv.org/abs/2407.21783) ghi 419
  lần gián đoạn ngoài ý muốn trong 54 ngày trên tối đa 16 nghìn GPU, 58,7% do GPU.
  Quy ra khoảng 0,1 lỗi mỗi GPU mỗi năm (tải training, nặng hơn inference).
- Thời gian phục hồi chủ yếu là nạp weights: 56 GB mất khoảng 18 s ở 25 Gbit/s,
  4 s ở 100 Gbit/s, chưa kể khởi động engine.
- Readiness dùng `/health_generate`, liveness dùng `/health`.
- Còn thiếu: dự phòng site thứ hai, diễn tập mất node trên cụm thật.

## 6. Mạng

| Mặt phẳng | Chở gì | Cần |
|---|---|---|
| Client → gateway | request, token streaming | rất nhỏ: ví dụ trên khoảng 21 Mbit/s (276 byte/token, đo ở demo) |
| Trong cụm | gateway → model server, metrics, DB | 25 GbE là dư |
| Lưu trữ | nạp weights, WAL, backup | quyết định thời gian khởi động và phục hồi |
| GPU ↔ GPU trong node | tensor parallel | NVLink (H100/H200: 900 GB/s; L40S không có) |
| GPU ↔ GPU giữa node | model lớn hơn một node, tách prefill/decode | InfiniBand hoặc RoCE; DGX H100 có 8 card ConnectX-7 400 Gb/s |

- Model vừa trong một node thì chưa cần mạng GPU liên node. Nếu tách prefill/decode,
  ví dụ trên phải chuyển khoảng 3,1 GB/s KV cache.
- Chỉ gateway được ra ngoài. Model server là ClusterIP, NetworkPolicy chặn mặc định.
  `--api-key` của vLLM không bảo vệ `/metrics` và `/health`.
- Streaming là kết nối dài: timeout của load balancer và route phải dài hơn câu trả
  lời dài nhất, và không được buffer response.
- Pod model không ra Internet; tải model một lần vào S3 nội bộ.

## Giới hạn của ước tính

Không tính prefix cache, speculative decoding, hàng đợi (chỉ có 20% dự phòng) hay
độ trễ mạng khi một replica trải nhiều node. Trước khi mua số lượng lớn, thuê vài
giờ đúng loại GPU, chạy GuideLLM, rồi thay hiệu suất trong `gpu-plan.yaml`.
