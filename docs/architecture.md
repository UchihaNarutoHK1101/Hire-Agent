# Architecture

Sơ đồ graph và bảng thành phần: [README, mục Kiến trúc](../README.md#kiến-trúc).

## Graph sàng lọc (`apps/api/hireagent/graph/build.py`)
Một `StateGraph` cho mỗi CV, checkpoint trên Postgres (`PostgresSaver`), thread id lưu ở `applications.thread_id`.

| Node | Việc | LLM |
|---|---|---|
| `extract` | Trích văn bản PDF theo cột, tách riêng chữ người xem không thấy; các bước sau Guard chỉ đọc phần nhìn thấy được | không |
| `guard` | Regex + classifier (tuỳ chọn) + LLM judge cho vùng nghi ngờ. Gắn cờ thì sang `prepare_approval` | chỉ judge |
| `parse` | CV → `ParsedCV` (Pydantic). CV dạng ảnh: OCR bằng vision | parse |
| `anonymize` | Thay tên, email, sđt, trường, năm sinh, giới tính trong văn bản | không |
| `index` | Cắt văn bản đã ẩn danh thành đoạn, tạo embedding để tìm ứng viên. Lỗi model thì vẫn chấm tiếp | embedding |
| `match` | Lấy tối đa 3 CV cùng vị trí, giống nhất, đã được người duyệt sửa điểm làm ví dụ. Điểm 0–5 mỗi tiêu chí + trích dẫn; tổng có trọng số; shortlist / reject / review | reason |
| `bias_check` | Tìm dấu vết giới tính, trường, tên còn sót; có thì chấm lại hai phiên bản đối nghịch và cảnh báo. Không đổi điểm hay luồng | reason, chỉ khi có dấu vết |
| `scheduler` | Đề xuất khung giờ trống (MCP `calendar.find_slots`), chưa đặt lịch | không |
| `questions` | Viết 3 đến 5 câu hỏi cho người phỏng vấn từ tên, mô tả và điểm của tiêu chí yếu nhất. Không đọc CV. Trả lời sai định dạng thì bỏ qua | reason |
| `writer_invite`, `writer_reject` | Soạn email | reason |
| `prepare_approval`, `approval` | Tạo approval, `interrupt` chờ người duyệt | không |
| `apply_decision` | Chuyển lựa chọn của người duyệt thành bước tiếp theo: gửi, soạn lại, đổi giờ, loại, đóng hồ sơ | không |
| `send_email` | Gửi thư đã duyệt qua MCP (MCP kiểm tra approval lần nữa). Lỗi thì về `prepare_approval` kèm lý do | không |
| `prepare_reply`, `await_reply` | Sau khi thư mời gửi đi: `interrupt` lần hai, chờ ứng viên chọn giờ (approval loại `confirm_slot`) | không |
| `writer_confirmation` | Soạn thư xác nhận theo mẫu cho giờ vừa đặt, đưa vào hàng chờ duyệt | không |
| `create_event` | Tạo lịch cho giờ ứng viên chọn. Giờ đã có người đặt thì về `scheduler`, lỗi khác thì về `prepare_reply` | không |

Ngưỡng (3,5 là mặc định, mỗi vị trí chỉnh được ở `jobs.shortlist_threshold`): shortlist khi tổng ≥ 3,5 và không tiêu chí bắt buộc nào dưới 2; reject khi tổng < 2, hoặc có tiêu chí bắt buộc dưới 2 và tổng < 3,5; còn lại vào hàng chờ duyệt. CV đủ điểm shortlist nhưng có tiêu chí bắt buộc bị đánh dấu thiếu bằng chứng (`match.weak_evidence`) cũng vào hàng chờ. CV cách mức shortlist không quá 0,5 được chấm lần hai; hai lần không khớp (`match.recheck.unstable`) cũng vào hàng chờ.

## Tiến trình
- `api` (FastAPI): REST cho dashboard. Quyết định của người duyệt chạy tiếp graph ngay trong request (`resume_run`).
- `worker` (ARQ): chấm CV mới tải lên và CV chưa chấm xong. Với Ollama chạy 1 job một lúc.
- `mcp-server` (FastMCP, HTTP + bearer token): `ats.*`, `calendar.*`, `gmail.*`; backend `mock` hoặc `google` (Gmail chỉ draft).
- `web` (Next.js): gọi API trực tiếp từ trình duyệt.
