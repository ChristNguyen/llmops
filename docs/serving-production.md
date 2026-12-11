# Production phục vụ LLM thế nào, và bản demo thiếu gì

Tra cứu ngày 11/12/2026. Số liệu là do chính tổ chức đó công bố, trên hạ tầng của
họ; không so được với máy Mac này.

## Các hệ thống đang chạy thật

### DeepSeek V3/R1 ([bài công bố, 02/2025](https://github.com/deepseek-ai/open-infra-index/blob/main/202502OpenSourceWeek/day_6_one_more_thing_deepseekV3R1_inference_system_overview.md))

- Tách prefill và decode, mỗi bên một mức song song khác nhau: prefill dùng cụm
  4 node (EP32), decode dùng cụm 18 node (EP144).
- Ba bộ cân bằng tải riêng: cho prefill, cho decode (theo KV cache và số request)
  và giữa các expert.
- KV cache lưu trên đĩa: 56,3% token đầu vào lấy từ cache.
- Tính toán ở FP8 và BF16.
- Ban ngày dùng toàn bộ node để suy luận, ban đêm trả bớt cho nghiên cứu. Cao
  điểm 278 node, mỗi node 8 GPU H800.
- Mỗi node: khoảng 73,7 nghìn token/giây đầu vào (gồm cả cache), 14,8 nghìn đầu ra.

### Kimi, hệ thống Mooncake ([bài báo](https://arxiv.org/html/2407.00079))

- Cụm prefill và decode tách riêng; CPU RAM, SSD và RDMA được gom thành một kho KV
  cache chung.
- Bộ điều phối chọn cặp prefill/decode theo lượng cache dùng lại được, thời gian
  chờ và SLO.
- **Từ chối sớm khi quá tải:** không đạt được SLO thì trả về HTTP 429.
- Tác giả cho biết nhận được nhiều hơn 75% request mà vẫn đạt SLO. Số này đo bằng
  cách phát lại trace thật trên model giả lập, không phải đo trực tiếp trên Kimi.

### Tesla, dùng KServe + llm-d + vLLM ([bài viết, 04/2026](https://llm-d.ai/blog/production-grade-llm-inference-at-scale-kserve-llm-d-vllm))

- Thay chia vòng tròn bằng **định tuyến theo prefix cache**.
- Token đầu ra mỗi giây tăng 3 lần, thời gian ra token đầu giảm một nửa
  (Llama 3.1 70B trên 4 GPU AMD MI300X; bài không nêu mức tải).

### Character.AI ([bài viết, 06/2024](https://blog.character.ai/optimizing-ai-inference-at-character-ai/))

- Khoảng 20.000 request mỗi giây; chi phí phục vụ giảm ít nhất 33 lần từ 2022.
- Bài chỉ nêu cache giữa các lượt hội thoại và đổi mới về kiến trúc, không đi sâu.

### llm-d 1.0 ([công bố của dự án, 10/2026](https://llm-d.ai/blog/llm-d-v1.0-state-of-the-art-inference-ready-for-day-2))

Đây là tính năng của dự án, không phải số đo của một công ty: hàng đợi theo mức ưu
tiên và công bằng giữa các tenant, cắt bớt tải khi bão hoà, bộ định tuyến có bản
dự phòng, nâng cấp prefill/decode đồng bộ không gián đoạn, giữ phiên dính vào một
replica. Chuyển tiếp request đang chạy khi lỗi vẫn nằm trong phần "sắp làm".

## Điểm chung

1. KV cache là trung tâm: định tuyến theo cache, cache nhiều tầng.
2. Tách prefill và decode khi tải lớn.
3. Lấy SLO (thời gian ra token đầu, thời gian giữa các token) làm đích điều khiển.
4. Chủ động từ chối và ưu tiên khi quá tải, thay vì để hàng đợi dài mãi.
5. Song song hoá một model trên nhiều GPU khi model lớn.
6. Công suất GPU là thứ khan hiếm: điều phối lại theo giờ hơn là trông vào scale-out.

## Đối chiếu phần serving của bản demo

| Việc | Production | Bản demo | Làm trên máy này |
|---|---|---|---|
| Engine | vLLM, SGLang | llama.cpp (CPU, Metal), MLX | thử vllm-metal |
| Định tuyến | theo cache và tải | chia theo trọng số, fallback | mô phỏng được |
| KV cache | nhiều tầng, chia sẻ giữa các replica | mỗi server một cache riêng trong RAM | không |
| Prefill/decode | tách pool | không | mô phỏng được một phần |
| Quá tải | kiểm soát đầu vào, 429, ưu tiên | chỉ giới hạn RPM/TPM theo team; không ưu tiên; **chưa thử quá tải** | làm được |
| SLO | đặt rõ và điều khiển theo | có mục tiêu và alert, chưa điều khiển theo | làm được |
| Autoscale | theo SLO hoặc điều phối theo giờ | KEDA chỉ cho một model CPU, chưa thấy scale-out | làm được một phần |
| Nhiều GPU (TP/EP) | có | không | không |
| Độ chính xác | FP8 và tương tự, có kiểm chất lượng | Q4, Q8, MLX 4-bit; chưa so chất lượng | so được |
| Nâng cấp model | không gián đoạn | canary cho model CPU; đổi model GPU phải khởi động lại | một phần |
| Dự phòng | nhiều replica, router dự phòng | gateway 2 bản; mọi model trừ `chat-small` chỉ 1 bản | một phần |
| Batch, async | có | không | làm được |
| Giữ phiên, Responses API | có | không | chưa đánh giá |

## Giới hạn cụ thể của model đang chạy

| Model | Request đồng thời mỗi bản | Token tối đa mỗi request |
|---|---|---|
| `chat-small` (CPU) | 2 | 4.096 |
| `chat-default` v1 / v2 (CPU) | 2 / 2 | 4.096 / 8.192 |
| `chat-default-metal` | 4 | 8.192 |
| `chat-pro` (MLX) | 4 | 8.192 |

- Cả hệ thống chỉ phục vụ được vài người cùng lúc. Benchmark mới đo tới 24 request
  đồng thời, mỗi lần chạy ngắn.
- Hội thoại dài sẽ vượt 8.192 token và bị từ chối. Chat UI đã dùng khoảng 5.000
  token ngay từ câu đầu.
- Chỉ phục vụ văn bản, tắt chế độ suy luận (thinking), không có multi-LoRA.

## Nên làm gì để giống production hơn

1. Chạy thử quá tải, rồi giới hạn hàng đợi để trả 429 sớm khi sắp vỡ SLO.
2. Mô phỏng định tuyến theo cache và hai pool prefill/decode bằng
   [llm-d-inference-sim](https://github.com/llm-d/llm-d-inference-sim), ghi rõ là
   EMULATED.
3. Thử [vllm-metal](https://docs.vllm.ai/projects/vllm-metal/en/latest/) cho `chat-pro`.
4. So chất lượng và tốc độ giữa các mức quantization bằng `make eval`.
