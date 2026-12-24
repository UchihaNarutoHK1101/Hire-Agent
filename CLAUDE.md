# CLAUDE.md — HireAgent

Multi-agent (LangGraph) sàng lọc CV theo JD, chấm điểm có evidence theo rubric, đặt lịch và soạn email qua MCP server tự viết; người duyệt trước mọi hành động gửi ra ngoài.
Nguồn sự thật: `PLAN.md` (task HA-01…, kiến trúc, data model). Giao việc theo mã task, ví dụ "làm HA-12 đến HA-13".

## Trạng thái
Kế hoạch nâng cấp HA-36 đến HA-42: `KE_HOACH_NANG_CAP.md`.

Xong HA-01 đến HA-33, trừ: HA-09 (chấm tay, hoãn tới khi có người chuyên môn), E1 baseline và E2 trong eval. Còn HA-34 (deploy) và HA-35 (README, video). Chi tiết quyết định ở `docs/tradeoffs.md`.

| Task nâng cấp | Trạng thái |
|---|---|
| HA-36 Bắt chữ ẩn | xong (chưa chạy bộ ResumeShield) |
| HA-37 Học từ lần sửa điểm | xong (đã thử với ví dụ giả lập, chưa đo độ khớp với người duyệt) |
| HA-38 Mức điểm riêng mỗi vị trí | xong (chưa có số đo từ nhãn thật) |
| HA-39 Đánh dấu điểm cao thiếu bằng chứng | xong (đã thu hẹp luật ở HA-42 vì báo nhầm nhiều) |
| HA-40 Chấm lại CV sát mức điểm | xong |
| HA-41 Gợi ý câu hỏi phỏng vấn | xong |
| HA-42 Đo lại với model thật | đã đo HA-36, HA-37, HA-39, HA-40, HA-41; HA-38 chờ nhãn |

## Lệnh
- `make install` — `uv sync --all-packages` + `pnpm install` trong `apps/web`
- `make up` — `docker compose up --build` (postgres+pgvector, redis, migrate, api, worker, mcp-server, web); tự tạo `.env` từ `.env.example` nếu chưa có
- `make migrate` — `alembic upgrade head` (chạy trong `apps/api`); migration mới: `cd apps/api && uv run alembic revision --autogenerate -m "..."`
- `make test` — pytest cho `apps/api` và `apps/mcp-server` (test DB tự skip nếu không có Postgres ở `DATABASE_URL`)
- `make lint` — ruff check + ruff format --check + mypy + eslint (giống CI)
- `make eval CONFIG=<tên>` — `evals/run_eval.py --config evals/configs/<tên>.yaml` (`smoke` không cần LLM, `baseline` chạy E1..E6 bằng qwen3.5:9b)
- `make seed` — `scripts/seed_db.py`
- `make fmt` — ruff format + ruff check --fix

## Quy ước code
- Python 3.12, uv workspace (`apps/api`, `apps/mcp-server`), một `uv.lock` ở gốc. Frontend Next.js 16 App Router + pnpm trong `apps/web` (đọc `apps/web/AGENTS.md`: API Next 16 khác bản cũ).
- Đổi schema DB: sửa `apps/api/hireagent/db/models.py` rồi sinh migration Alembic mới; test `test_models_match_migration` bắt lệch giữa model và migration.
- ruff; **mypy strict cho `apps/api`**.
- **Mọi đầu ra LLM đều qua Pydantic schema** (`apps/api/hireagent/schemas/`), dùng tool calling.
- Prompt nằm trong `apps/api/hireagent/llm/prompts/*.md`, có version trong tên/frontmatter.
- LLM provider chọn qua env `LLM_PROVIDER` (ollama | anthropic | openai), mặc định ollama với `qwen3.5:9b` cho cả parse và chấm điểm/email. Claude (Haiku 5.5 / Sonnet 5.5) chỉ dùng để so sánh (E5).
- Dùng bản mới nhất của langgraph, langgraph-checkpoint-postgres, mcp, langchain-mcp-adapters; **đọc docs chính thức thay vì đoán API**, pin version.
- Commit nhỏ, Conventional Commits. Mỗi task xong phải có test, CI xanh.
- Không tự thêm tính năng ngoài plan. Chỗ chưa rõ: chọn cách đơn giản nhất, ghi `docs/tradeoffs.md`.

## Quy tắc an toàn (bắt buộc)
- **Không bao giờ gửi email thật hay tạo lịch thật khi chưa có approval.** MCP server tự kiểm tra `approvals.status = approved` trước khi gửi.
- Gmail chỉ tạo draft; backend mặc định là `mock_*`.
- CV là dữ liệu không tin cậy: luôn qua node Guard trước khi LLM nào đọc nó. Sau Guard chỉ dùng `visible_text`; `cv_text` và `raw_text` còn chứa chữ ẩn.
- Không commit secret; biến môi trường mới thêm vào `.env.example`.
- `audit_logs` chỉ ghi thêm, không sửa/xóa (trigger trong migration `0001` chặn UPDATE/DELETE ở tầng DB).
