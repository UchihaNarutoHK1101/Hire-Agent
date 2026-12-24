# Tìm ứng viên theo ngữ nghĩa

Trang **Tìm ứng viên** trả lời câu hỏi như "ai từng làm RAG?" bằng danh sách ứng viên, mỗi người kèm đoạn trích từ CV để kiểm tra ngay.

## Luồng
1. **Lập chỉ mục** (node `index`, sau `anonymize`): cắt văn bản *đã ẩn danh* thành đoạn tối đa 320 ký tự, tạo embedding 1024 chiều bằng `bge-m3` trên Ollama, lưu ở bảng `candidate_chunks`.
2. **Tìm**: hai bảng xếp hạng đoạn văn, một theo nghĩa (cosine, pgvector), một theo tên riêng (full-text Postgres), trộn bằng reciprocal rank fusion. Ứng viên xếp theo đoạn tốt nhất.
3. **Kết quả**: tối đa 2 đoạn trích nguyên văn mỗi người, link tới hồ sơ.

Vì chỉ mục nằm sau Guard và Anonymizer, CV đang bị gắn cờ không thể tìm thấy, và không ai lọc được ứng viên theo tên, trường hay giới tính qua ô tìm kiếm.

## Số đo
30 CV sạch, 28 câu hỏi có đáp án (`data/search/queries.yaml`), `bge-m3` thật trên CPU. [Báo cáo đầy đủ](../evals/reports/search-bge-m3.md).

| Cách tìm | Câu dùng đúng từ trong CV (10), recall@5 | Câu diễn đạt khác hoặc khác ngôn ngữ (14), recall@5 | Không có đáp án (4), trả về rỗng |
|---|---|---|---|
| Từ khoá | 1,00 | 0,07 | 0/4 |
| Theo nghĩa | 0,90 | 0,87 | 3/4 |
| **Kết hợp (đang dùng)** | **1,00** | **0,87** | **3/4** |

Lập chỉ mục khoảng 1,3 giây mỗi CV, mỗi lần tìm khoảng 85 ms.

**Bản kết hợp đầu tiên tệ hơn tìm theo nghĩa.** Khi phần từ khoá dùng mọi từ trong câu hỏi, recall nhóm "diễn đạt khác" tụt từ 0,83 xuống 0,63 và câu không có đáp án luôn trả về ai đó: các âm tiết tiếng Việt thông dụng ("dữ", "liệu", "nhà") khớp khắp nơi. Giờ phần từ khoá chỉ nhận từ viết như tên riêng (RAG, Django, C++, k8s, A/B).

## Đánh đổi và giới hạn
- **Embedding luôn chạy local**, kể cả khi `LLM_PROVIDER=anthropic`, để CV không bị gửi thêm ra ngoài. Mặc định chạy trên CPU (`EMBEDDING_ON_GPU=false`) để không đẩy model chat ra khỏi GPU 8 GB; phần này chưa đo trên máy có GPU.
- **Mất model embedding không làm hỏng việc chấm CV.** CV vẫn được chấm và lập chỉ mục từ khoá, trang tìm kiếm báo rõ. Có model lại thì chạy `scripts/index_candidates.py`.
- **Quét toàn bộ, chưa có index HNSW.** Vài nghìn đoạn thì chưa cần; thêm khi kho lớn hơn.
- Bộ câu hỏi nhỏ, do tác giả viết, và ngưỡng tương đồng 0,45 được chọn trên chính bộ này, nên con số có phần lạc quan. "Unity game developer" vẫn trả về lập trình viên khác thay vì danh sách rỗng.
- Tên công nghệ gõ chữ thường ("django") chỉ dựa vào tìm theo nghĩa.
- Tìm kiếm không dùng cột `candidates.embedding`: một vector cho cả CV không cho biết câu nào khớp. Cột này dùng để tìm CV giống nhau (HA-37).

## Chạy
```bash
ollama pull bge-m3
make migrate
uv run --package hireagent-api python scripts/index_candidates.py   # CV đã chấm từ trước
uv run --package hireagent-api python evals/search.py               # đo lại
```
