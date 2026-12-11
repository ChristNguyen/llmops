# Hạn chế của bản demo

Tình trạng ngày 11/12/2026. Bản demo chạy trên một MacBook M1 Max (64 GiB), không
có GPU NVIDIA. Nhãn REAL, REDUCED, CONFIGURED… của từng năng lực nằm ở
[parity matrix](parity-matrix.md); trang này liệt kê **những gì chưa làm**.

## Nói ngắn khi trình bày

- Đây là bản demo **kiến trúc và vận hành**, không phải bản demo hiệu năng GPU.
- Model chạy thật trên GPU Apple, nhưng là tiến trình trên macOS, không nằm trong
  Kubernetes.
- Phần cho NVIDIA (vLLM, KServe, GPU Operator) mới kiểm tra được schema, chưa chạy.
- Các kỹ thuật tối ưu nhiều GPU của production chưa có.
- Một số việc vận hành làm được ngay trên máy này vẫn còn dở (mục 2).

## 1. Cần NVIDIA hoặc nhiều GPU

| Chưa chạy | Để làm gì | Trong `environments/production-gpu` |
|---|---|---|
| vLLM trên GPU thật | engine production: continuous batching, paged attention, prefix cache | đã cấu hình, chưa chạy |
| Định tuyến theo KV/prefix cache | gửi request đến replica đang giữ cache | đã cấu hình (`router.scheduler` của llm-d), chưa chạy |
| Tách prefill/decode, truyền KV qua RDMA | sinh token đều khi prompt dài | chưa cấu hình |
| KV cache nhiều tầng (RAM, SSD; ví dụ [LMCache](https://docs.dynamo.nvidia.com/dynamo/integrations/kv-cache-integrations/lm-cache)) | giữ được nhiều cache hơn VRAM | chưa cấu hình |
| Chia GPU: MIG, HAMi, [DRA](https://kubernetes.io/blog/2025/09/01/kubernetes-v1-34-dra-updates/) (GA từ Kubernetes 1.34) | nhiều model nhỏ chung một card | chưa cấu hình; MIG manager đang tắt |
| Xếp pod theo topology (KAI, Grove) | đặt prefill gần decode | chưa cấu hình |
| Chạy một model trên nhiều GPU, nhiều node (TP/DP/EP) | model lớn | chỉ có một file ví dụ |
| Nạp weight nhanh khi scale (ModelExpress, model streaming) | giảm thời gian khởi động replica mới | chưa cấu hình |
| NVIDIA Dynamo | một ngăn xếp khác gộp các kỹ thuật trên | chưa đánh giá |

## 2. Làm được trên máy này (thật hoặc mô phỏng) nhưng chưa làm

### Serving và hiệu năng

Đối chiếu đầy đủ với cách production làm: [serving-production](serving-production.md).

| Hạn chế | Hiện trạng |
|---|---|
| Không dùng vLLM cục bộ | đang dùng llama.cpp và MLX. [vllm-metal](https://docs.vllm.ai/projects/vllm-metal/en/latest/) chạy vLLM trên Apple Silicon, chưa thử |
| Speculative decoding | thử một prompt, model 2B với bản nháp 0.8B (`draft-simple`): 70 → 38 token/giây. Kiểu `draft-mtp` bị crash; các kiểu `ngram` chưa thử |
| Câu đầu trong chat chậm khoảng 13 giây | Open WebUI gửi kèm khoảng 5.000 token công cụ có sẵn |
| Định tuyến đơn giản | LiteLLM chia theo trọng số và fallback, không biết cache hay tải của replica. Không cấu hình cache câu trả lời |
| Autoscale hẹp | KEDA chỉ cho `chat-small` (CPU), theo số request và độ trễ. Chưa tạo tải để thấy scale-out. Model GPU không scale |
| Không theo TTFT hay KV cache | có thể mô phỏng bằng [llm-d-inference-sim](https://github.com/llm-d/llm-d-inference-sim/blob/main/docs/metrics.md), chưa làm |
| GPU trong pod | mới đo thử qua Vulkan ([ghi chép](research/gpu-in-pod.md)), không thuộc nền tảng |
| Không có kiểm soát quá tải | chỉ giới hạn RPM/TPM theo team; không từ chối sớm, không ưu tiên; chưa thử quá tải |
| Request đồng thời và context nhỏ | 2–4 request mỗi bản; 4.096 hoặc 8.192 token mỗi request |
| Model GPU không đổi được liền mạch | mỗi model một tiến trình; khởi động lại là gián đoạn |
| SLO mới ở mức cảnh báo | có mục tiêu và alert burn-rate ở gateway ([kế hoạch tự host](self-hosting-plan.md)); chưa nhận hay từ chối request theo SLO, chưa test tải dài, chưa so chất lượng giữa các mức quantization |

### Vòng đời model và ứng dụng

| Hạn chế | Hiện trạng |
|---|---|
| Cổng đánh giá nhỏ và chạy tay | mỗi bộ 10 câu, kiểm bằng luật chuỗi; CI không chặn phát hành |
| Không đánh giá trực tuyến | không chấm câu trả lời thật, không phát hiện drift, không đánh giá RAG |
| Prompt chưa được phục vụ | file có phiên bản trong Git nhưng chỉ bộ đánh giá đọc |
| RAG chỉ ở dòng lệnh | chưa nối vào chat; chỉ lập chỉ mục `docs/`; không phân quyền theo tenant; file đã xoá vẫn còn trong chỉ mục |
| Phản hồi người dùng | mới đếm 👍/👎, chưa quay lại thành dữ liệu đánh giá |
| Không có model registry dịch vụ | catalog là file YAML trong Git, weight ở SeaweedFS |
| Fine-tuning | đã bỏ theo yêu cầu, không có adapter nào được chấm |
| Trace theo từng bước của agent/RAG | chưa có; quy ước [OpenTelemetry GenAI](https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-spans/) vẫn ở trạng thái Development |

### Vận hành và bảo mật

| Hạn chế | Hiện trạng |
|---|---|
| GitOps chưa tự đồng bộ | Argo CD đọc được repo nhưng chưa sync lần nào ([lý do](progress.md)) |
| Không có progressive delivery | đổi trọng số canary bằng tay, không tự rollback theo số liệu |
| Không có quota theo namespace | không có `ResourceQuota` hay `LimitRange` nào, dù kế hoạch ban đầu có |
| Khôi phục chưa thử | `make backup` chạy được; restore chưa chạy lần nào. Dữ liệu chat và chỉ mục vector không được backup |
| Test chưa đủ | 4/13 kịch bản sự cố; test tích hợp và bảo mật chưa chạy lại từ khi bật guardrail |
| Chuỗi cung ứng | CI chỉ quét secret; không quét image, không tạo SBOM, không ký image |
| Lỗ hổng image còn mở | Open WebUI và vài image khác ([đánh giá](security/assessment.md), quét trước khi đổi image PostgreSQL) |
| Secret và mã hoá | secret chưa mã hoá khi lưu, không có secret manager; không có mTLS giữa gateway và model server; không có audit log chống sửa |

## 3. Đơn giản hoá có chủ đích

- **Guardrail** chỉ là mẫu regex ở đầu vào. Dễ lách, không kiểm câu trả lời, không
  có model an toàn. Đoạn tài liệu do RAG đưa vào được tính là lời người dùng, nên
  tài liệu chứa câu giống injection sẽ làm câu hỏi bị chặn.
- **Không lưu nội dung prompt và câu trả lời**, nên không xem lại được để gỡ lỗi.
- **Database, cache, object storage** chỉ có một bản. Hai bản gateway nằm trên cùng
  một máy.
- **MLX server** không có xác thực và không xuất số liệu. Số liệu GPU là của cả
  máy, không tách theo model.
- **Dữ liệu quan sát** chỉ giữ 24–72 giờ.

## So với bài nói FPT

Số liệu dưới đây là của diễn giả trong
[bài nói](https://www.youtube.com/watch?v=ntnOtU6QM3g), đo trên hạ tầng của họ.

| Kỹ thuật | Kết quả họ nêu | Ở đây |
|---|---|---|
| Speculative decoding bằng DSpark | khoảng 53 → 137 token/giây mỗi người dùng trong bài lab | chưa có |
| Tách prefill/decode | độ trễ giữa các token giảm mạnh | chưa có |
| Autoscale prefill theo TTFT | TTFT 143 → 38 giây | chưa có hai nhóm để scale |
| Nạp weight giữa các pod, cache biên dịch | khởi động replica 170 → 55 giây | chưa có |
| Chia GPU bằng HAMi | giảm số GPU cần dùng | chưa có |

## Tài liệu còn nợ

[Tài liệu kiến trúc](architecture/solution-architecture.md), sơ đồ và sổ tay vận
hành chưa mô tả guardrail, RAG, cổng đánh giá và bộ đo GPU.

## Nếu làm tiếp, theo thứ tự này

1. Chạy lại test tích hợp và bảo mật.
2. Thử restore một lần.
3. Tắt công cụ có sẵn của Open WebUI, nối RAG vào chat.
4. Quét image và tạo SBOM trong CI; thêm quota.
5. Mô phỏng hai nhóm prefill/decode để demo autoscale.
6. Khi có GPU NVIDIA: làm theo [hướng dẫn chuyển đổi](production-migration/guide.md).
