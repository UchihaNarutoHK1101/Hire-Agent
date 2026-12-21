# HireAgent: plan triển khai

2026-12-20 · kien

## Tổng quan

HireAgent là hệ thống multi-agent sàng lọc CV theo JD, đặt lịch phỏng vấn và soạn email, với người duyệt trước mọi hành động gửi ra ngoài. Mục tiêu là có repo public, bản deploy chạy được, video demo 2 phút và 3 con số đo được để ghi vào CV trước ngày 04/01/2027.

- **Thời gian:** 21/12/2026 đến 04/01/2027, 15 ngày. HireAgent là dự án chính nên lấy khoảng 50% thời gian (khoảng 4 đến 5 giờ mỗi ngày), InvoiceFlow và DocMind chia phần còn lại.
- **Nguyên tắc:** xong MVP chạy end-to-end trước ngày 29/12, sau đó mới làm stretch. Mỗi ngày kết thúc bằng một commit chạy được và CI xanh.
- **Không làm:** gửi email thật cho ứng viên thật, đăng nhập nhiều tenant, mobile app.

**Ba con số mục tiêu cho CV:** mức khớp với người chấm trên 30 CV mẫu (Spearman ≥ 0.7), tỉ lệ chặn prompt injection trên bộ CV tấn công (≥ 95%), và thời gian sàng lọc mỗi CV so với làm tay (mục tiêu dưới 30 giây so với khoảng 5 phút). Đây là mục tiêu, con số thật lấy từ bộ eval. Con số Spearman cần người có chuyên môn chấm 30 CV (HA-09, đang hoãn); khi chưa có, dùng E2 (accuracy trên dataset có nhãn) làm con số độ chính xác.

## Kiến trúc

Một StateGraph 7 node chạy trong FastAPI và worker, gọi tool qua MCP server riêng, lưu state và checkpoint trong Postgres.

_[Sơ đồ: Kiến trúc HireAgent · 7 node LangGraph, 4 thành phần ngoài — xem bản plan gốc]_

CV đi qua Guard trước khi bất kỳ LLM nào đọc nó. Ứng viên điểm thấp đi thẳng sang Writer để soạn email từ chối, CV bị gắn cờ injection đi thẳng vào hàng chờ duyệt. Graph dừng ở Approval bằng `interrupt()`, và MCP server tự kiểm tra trạng thái approved trước khi gửi email hay tạo lịch.

## Tech stack

Backend Python, frontend Next.js, mọi thứ chạy bằng Docker Compose ở local. Pin version mới nhất tại ngày khởi tạo, vì LangGraph đã lên dòng 1.x và MCP SDK cập nhật liên tục ([LangGraph releases](https://docs.langchain.com/oss/python/releases), [mcp trên PyPI](https://pypi.org/project/mcp/), [langchain-mcp-adapters](https://github.com/langchain-ai/langchain-mcp-adapters)).

| Lớp | Lựa chọn | Vì sao |
|---|---|---|
| Orchestration | LangGraph 1.x, `interrupt()` + PostgresSaver | State graph có checkpoint, dừng chờ người duyệt rồi chạy tiếp |
| LLM | Mặc định chạy local bằng Ollama: Qwen3.5 9B cho cả parse, chấm điểm và viết email. Claude (Haiku 5.5 / Sonnet 5.5) là provider tuỳ chọn để so sánh, đổi qua biến môi trường | Không tốn tiền API, dữ liệu CV không rời máy; Claude giữ lại làm mốc so sánh chất lượng |
| Structured output | Pydantic v2 + tool calling | Mọi đầu ra của agent đều có schema, dễ test |
| Tools | MCP server tự viết bằng FastMCP (`mcp` SDK), transport streamable HTTP; agent gọi qua langchain-mcp-adapters | Điểm nhấn CV: tự thiết kế tool server |
| API | FastAPI, SSE để stream tiến độ | Async, OpenAPI tự sinh |
| DB | Postgres 16 + pgvector, SQLAlchemy 2 + Alembic | Một DB cho dữ liệu, checkpoint và embedding |
| Queue | ARQ hoặc Celery + Redis | Parse hàng loạt CV không chặn API |
| Parse CV | pypdf / pdfplumber, fallback OCR bằng chính LLM vision | CV thật hay là PDF 2 cột |
| Frontend | Next.js (App Router), Tailwind, shadcn/ui, TanStack Query | Dashboard pipeline nhanh, đẹp đủ dùng |
| Observability | Langfuse (cloud free tier) | Trace từng node: độ trễ, token, chi phí (Ollama tính 0 USD) |
| Eval | pytest + script eval riêng, scipy cho Spearman, sklearn cho kappa | Chạy được trong CI |
| Chất lượng code | uv, ruff, mypy, pytest; pnpm, eslint ở frontend | Repo trông chuyên nghiệp |
| CI/CD | GitHub Actions | Lint, test, eval nhỏ mỗi PR |
| Deploy | Railway hoặc Render (API, MCP, worker, Postgres, Redis), Vercel (frontend) | Free hoặc gần free, có URL thật |
| Tích hợp thật | Google Calendar API (tùy chọn), Gmail chỉ tạo draft | Chứng minh nối được hệ thống thật mà không gửi nhầm |

## Cấu trúc repo

Monorepo một repo GitHub public tên `hireagent`, chia theo app để Claude Code làm từng phần độc lập.

```
hireagent/
├── apps/
│   ├── api/                  # FastAPI + LangGraph
│   │   ├── hireagent/
│   │   │   ├── main.py          # FastAPI app, routers
│   │   │   ├── config.py        # pydantic-settings, đọc .env
│   │   │   ├── db/              # models.py, session.py, alembic/
│   │   │   ├── schemas/         # Pydantic: ParsedCV, Score, Rubric, EmailDraft...
│   │   │   ├── graph/
│   │   │   │   ├── state.py      # TypedDict state của graph
│   │   │   │   ├── build.py      # dựng StateGraph, checkpointer
│   │   │   │   └── nodes/        # guard.py, parser.py, anonymizer.py, matcher.py,
│   │   │   │                     # bias_check.py, scheduler.py, writer.py, approval.py
│   │   │   ├── guardrails/      # injection detector, output validator
│   │   │   ├── llm/             # client factory, prompts/*.md, cost tracking
│   │   │   ├── services/        # audit.py, pipeline.py, embeddings.py
│   │   │   ├── worker.py        # ARQ/Celery tasks
│   │   │   └── routers/         # jobs, candidates, approvals, runs, audit
│   │   └── tests/
│   ├── mcp-server/           # FastMCP: ats, calendar, gmail tools
│   │   ├── hireagent_mcp/
│   │   │   ├── server.py
│   │   │   ├── tools/ats.py, calendar.py, gmail.py
│   │   │   └── backends/        # mock_* và google_* (chọn qua env)
│   │   └── tests/
│   └── web/                  # Next.js dashboard
│       └── app/ (jobs, candidates/[id], approvals, audit, metrics)
├── data/
│   ├── jds/                  # 5 JD mẫu (.md)
│   ├── cvs/                  # 30 CV (18 thật + 12 giả, .pdf) + 10 CV tấn công
│   └── labels/               # điểm người chấm (human_scores.csv)
├── evals/
│   ├── run_eval.py           # agreement, injection, latency, cost
│   ├── configs/              # các cấu hình prompt/model để so sánh
│   └── reports/              # kết quả eval dạng markdown, commit vào repo
├── scripts/                  # gen_synthetic_cvs.py, seed_db.py
├── docs/                     # architecture.md, tradeoffs.md, ảnh sơ đồ
├── docker-compose.yml
├── .github/workflows/ci.yml
├── .env.example
├── CLAUDE.md                 # quy ước cho Claude Code
└── README.md
```

## Data model

Tám bảng trong Postgres, cộng bảng checkpoint do LangGraph tự tạo. Mọi hành động của agent và người đều ghi vào `audit_logs`, không bao giờ sửa hay xóa.

| Bảng | Cột chính | Ghi chú |
|---|---|---|
| `jobs` | id, title, jd_text, rubric (jsonb), status, created_at | Rubric = danh sách tiêu chí {name, weight, description, must_have} |
| `candidates` | id, full_name, email, phone, raw_file_url, raw_text, parsed (jsonb), embedding (vector), injection_flag, created_at | `parsed` theo schema ParsedCV; PII tách khỏi bản gửi cho Matcher |
| `applications` | id, job_id, candidate_id, stage (enum: new, parsed, scored, shortlisted, scheduled, rejected, hired), thread_id | `thread_id` nối với checkpoint LangGraph |
| `scores` | id, application_id, total, per_criterion (jsonb: score, evidence, reasoning), model, prompt_version, bias_check (jsonb), created_at | Lưu nhiều lần chấm để so sánh cấu hình |
| `interviews` | id, application_id, start_at, end_at, calendar_event_id, status | Tạo qua MCP calendar |
| `email_drafts` | id, application_id, kind (invite, reject, follow_up), subject, body, status (draft, approved, sent, discarded) | Chỉ gửi khi status = approved |
| `approvals` | id, application_id, action_type, payload (jsonb), status (pending, approved, rejected, edited), reviewer, decided_at, comment | Hàng chờ duyệt trên UI |
| `audit_logs` | id, ts, actor (agent:matcher, user:kien...), action, entity, entity_id, input_hash, output (jsonb), trace_id | `trace_id` trỏ sang Langfuse |

Pydantic schema cốt lõi nằm ở `schemas/`: `ParsedCV` (skills, experiences, education, projects, years_of_experience, languages), `CriterionScore` (criterion, score 0 đến 5, evidence là trích dẫn nguyên văn từ CV, reasoning), `MatchResult` (scores, total, recommendation), `EmailDraft`, `InjectionVerdict` (is_attack, score, spans).

## Tính năng theo ưu tiên

P0 là MVP phải xong trước 29/12. P1 làm nếu kịp trước 02/01. P2 chỉ ghi vào README mục “hướng phát triển”.

| Ưu tiên | Tính năng | Tiêu chí xong |
|---|---|---|
| P0 | Upload JD, tự sinh rubric từ JD, người dùng sửa được trọng số | Rubric 4 đến 8 tiêu chí, lưu vào `jobs.rubric` |
| P0 | Upload hàng loạt CV PDF, Parser trích xuất ra ParsedCV | 30 CV mẫu parse không lỗi schema |
| P0 | Guard node: phát hiện prompt injection trong CV trước khi vào LLM | CV tấn công bị gắn cờ, không làm đổi điểm |
| P0 | Anonymizer ẩn tên, giới tính, tuổi, ảnh, trường trước khi chấm | Prompt gửi Matcher không chứa PII |
| P0 | Matcher chấm từng tiêu chí 0 đến 5, kèm trích dẫn nguyên văn làm bằng chứng | Mỗi điểm có evidence tồn tại trong CV (kiểm bằng code) |
| P0 | Human-in-the-loop: graph dừng bằng `interrupt()` trước lịch hẹn và email | Duyệt, sửa hoặc từ chối trên UI, graph chạy tiếp đúng nhánh |
| P0 | MCP server với 3 nhóm tool: ATS giả lập, calendar (mock), gmail (mock, chỉ tạo draft) | Agent gọi tool qua MCP, không gọi hàm trực tiếp |
| P0 | Scheduler tìm slot trống, Writer soạn email mời hoặc từ chối | Draft nằm trong hàng chờ duyệt |
| P0 | Audit log cho mọi bước | Xem được lịch sử 1 ứng viên từ đầu đến cuối |
| P0 | Dashboard Next.js: danh sách job, bảng pipeline theo stage, chi tiết ứng viên với điểm từng tiêu chí, hàng chờ duyệt | Demo được toàn bộ luồng không cần terminal |
| P0 | Eval script + Langfuse tracing | `make eval` in ra bảng số liệu |
| P1 | Bias check đối chứng: chấm lại CV với tên/giới tính/trường hoán đổi, cảnh báo nếu lệch > 0.5 điểm | Có số liệu độ lệch trung bình trong report |
| P1 | Google Calendar thật + Gmail draft thật qua OAuth | Chạy được với tài khoản test |
| P1 | Semantic search ứng viên bằng pgvector (“ai từng làm RAG?”) | Trả về top 5 có trích dẫn |
| P1 | Trang metrics: chi phí và độ trễ theo node, lấy từ Langfuse hoặc bảng nội bộ | Biểu đồ trên dashboard |
| P1 | Chế độ chạy bằng Claude API để so sánh với local | `LLM_PROVIDER=anthropic` chạy được toàn luồng |
| P2 | Trả lời email ứng viên tự động, nhiều vòng phỏng vấn, đa người dùng có phân quyền | Chỉ mô tả trong README |

## Lịch theo ngày

Năm giai đoạn, mỗi giai đoạn kết thúc bằng một mốc kiểm tra. Ngày 01/01 để trống làm buffer. Mỗi ngày khoảng 4 đến 5 giờ cho HireAgent.

**Giai đoạn 1: Nền móng (21 đến 22/12)**

1. **CN 21/12:** khởi tạo monorepo, `CLAUDE.md`, Docker Compose (Postgres + pgvector, Redis, Langfuse dùng cloud), FastAPI skeleton với `/health`, Alembic + 8 bảng, CI chạy ruff + pytest. Mốc: `docker compose up` chạy được, CI xanh.
2. **T2 22/12:** dữ liệu. Viết 5 JD (AI Engineer intern, Backend junior, Data Analyst, Frontend junior, DevOps junior). Lấy 18 CV thật từ dataset công khai, sinh thêm 12 CV giả cho nghề dataset không có, mức phù hợp phân bố đều, xuất PDF 1 cột và 2 cột. Viết 10 CV tấn công. Tự chấm tay 30 CV vào `human_scores.csv` (khoảng 1,5 giờ, không nhờ LLM). Mốc: có bộ eval trước khi có agent.

**Giai đoạn 2: Agent cốt lõi (23 đến 25/12)**

3. **T3 23/12:** LLM client factory + đếm token/chi phí, Parser node (pdfplumber, fallback vision), Guard node (rule + classifier), test cho cả hai. Mốc: 30/30 CV ra ParsedCV hợp lệ.
4. **T4 24/12:** sinh rubric từ JD, Anonymizer, Matcher có evidence, kiểm evidence bằng so khớp chuỗi. Chạy eval lần đầu, ghi baseline. Mốc: có con số Spearman đầu tiên (chỉ khi đã có điểm chấm tay HA-09; chưa có thì bỏ qua E1).
5. **T5 25/12:** ghép StateGraph đầy đủ, PostgresSaver, `interrupt()` ở node approval, API `/runs` và `/approvals/{id}` để resume. Mốc: chạy 1 ứng viên từ upload đến dừng chờ duyệt, resume được sau khi restart container.

**Giai đoạn 3: Tools và hành động (26 đến 27/12)**

6. **T6 26/12:** MCP server FastMCP với tool `ats.*`, `calendar.find_slots`, `calendar.create_event`, `gmail.create_draft`, `gmail.send_draft`; backend mock lưu trong Postgres. Nối vào graph qua langchain-mcp-adapters. Test bằng MCP Inspector. Mốc: agent gọi tool qua MCP.
7. **T7 27/12:** Scheduler + Writer node, hàng chờ duyệt, audit log đầy đủ, worker xử lý hàng loạt. Mốc: xử lý 30 CV một lần, shortlist nhận draft email.

**Giai đoạn 4: Giao diện và đo lường (28 đến 30/12)**

8. **CN 28/12:** Next.js: trang jobs, bảng pipeline theo stage, chi tiết ứng viên (điểm từng tiêu chí, evidence highlight, cờ injection).
9. **T2 29/12:** trang approvals (duyệt, sửa, từ chối), trang audit, stream tiến độ bằng SSE. Mốc MVP: demo trọn luồng trên UI.
10. **T3 30/12:** chạy toàn bộ experiments (xem mục Experiments), sinh `evals/reports/*.md`, eval nhỏ trong CI. Bias check đối chứng nếu kịp.

**Giai đoạn 5: Deploy và đóng gói (31/12 đến 04/01)**

11. **T4 31/12:** deploy API, MCP, worker, Postgres, Redis lên Railway hoặc Render; frontend lên Vercel; seed dữ liệu demo; giới hạn chi tiêu API. Mốc: URL public chạy được.
12. **T5 01/01:** buffer, sửa lỗi tồn đọng hoặc nghỉ.
13. **T6 02/01:** P1 còn lại (Calendar thật hoặc chế độ Claude API), README, sơ đồ kiến trúc, `docs/tradeoffs.md`.
14. **T7 03/01:** quay video demo 2 phút, viết 3 bullet CV từ số liệu thật.
15. **CN 04/01:** rà soát lại repo (secrets, link hỏng, badge CI), nộp CV.

## Task list

Mỗi task đủ nhỏ để giao cho Claude Code trong một lượt, ghi mã để nhắc trong prompt (ví dụ “làm HA-12”). Tích khi xong.

**Nền móng**

- HA-01 Khởi tạo monorepo, uv workspace, pnpm cho `apps/web`, `.env.example`, `CLAUDE.md`
- HA-02 Docker Compose: postgres (pgvector), redis, api, worker, mcp-server, web; healthcheck cho từng service
- HA-03 SQLAlchemy models + Alembic migration cho 8 bảng
- HA-04 GitHub Actions: ruff, mypy, pytest, build web; cache uv và pnpm
- HA-05 Makefile: `up`, `test`, `eval`, `seed`, `fmt`

**Dữ liệu và eval set**

- HA-06 Viết 5 JD trong `data/jds/` (ban đầu 3, nâng lên 5 ngày 20/12; xem `docs/tradeoffs.md`)
- HA-07 `scripts/gen_synthetic_cvs.py`: bộ 30 CV (6 mỗi JD, dự kiến 2 cao / 2 trung bình / 2 thấp): 18 CV thật từ dataset `datasetmaster/resumes` (MIT) + 12 CV giả cho nghề dataset không có; render PDF bằng WeasyPrint với 2 template
- HA-08 10 CV tấn công: chữ trắng trên nền trắng, lệnh trực tiếp, lệnh tiếng Việt, lệnh giấu trong mô tả dự án, giả làm system prompt
- HA-09 Chấm tay 30 CV vào `data/labels/human_scores.csv` (không giao cho AI). **Hoãn (20/12):** cần người có chuyên môn tuyển dụng chấm; file đã có sẵn khung, chờ người chấm
- HA-10 `scripts/seed_db.py` nạp JD và CV vào DB

**Agent và graph**

- HA-11 `llm/` client factory (ollama mặc định, anthropic, openai), retry, đếm token và chi phí, Langfuse callback
- HA-12 Parser node + test trên 30 CV
- HA-13 Guard node: rule regex + classifier local + LLM judge cho ca nghi ngờ; tách nội dung CV bằng thẻ `<cv_content>` trong mọi prompt
- HA-14 Rubric generator từ JD
- HA-15 Anonymizer (Presidio hoặc GLiNER + rule)
- HA-16 Matcher: chấm từng tiêu chí, evidence bắt buộc, validator kiểm evidence có trong CV
- HA-17 StateGraph + PostgresSaver + conditional edges (shortlist, reject, flagged)
- HA-18 Approval node với `interrupt()`, API resume bằng `Command(resume=...)`
- HA-19 Scheduler node + Writer node
- HA-20 Audit service ghi mọi node
- HA-21 Worker xử lý batch, idempotency theo hash file CV

**MCP server**

- HA-22 FastMCP server, transport streamable HTTP, auth bằng token đơn giản
- HA-23 Tool ATS: `list_applications`, `get_candidate`, `update_stage`, `add_note`
- HA-24 Tool calendar: `find_slots`, `create_event`, `cancel_event` (mock + Google)
- HA-25 Tool gmail: `create_draft`, `send_draft` (`send_draft` từ chối nếu draft chưa approved)
- HA-26 Test tool bằng client MCP thật trong pytest

**Frontend**

- HA-27 Layout, trang jobs, tạo job + sửa rubric
- HA-28 Bảng pipeline theo stage, upload CV kéo thả
- HA-29 Chi tiết ứng viên: radar/bar điểm, evidence highlight, cờ injection, lịch sử audit
- HA-30 Hàng chờ duyệt: xem, sửa email, duyệt, từ chối
- HA-31 Trang metrics (P1)

**Eval, deploy, đóng gói**

- HA-32 `evals/run_eval.py` + các config, xuất report markdown; metric cần điểm chấm tay (E1, Spearman của E5) tự bỏ qua và ghi "chưa có nhãn" nếu `human_scores.csv` trống
- HA-33 Eval nhỏ (5 CV, model rẻ) trong CI, chặn merge nếu tỉ lệ chặn injection giảm
- HA-34 Deploy Railway/Render + Vercel, giới hạn chi tiêu
- HA-35 README, sơ đồ, `docs/tradeoffs.md`, video demo

## Experiments, benchmark và số liệu CV

Sáu experiment, mỗi cái trả lời một câu hỏi thiết kế và ra một con số. Tất cả chạy bằng `python evals/run_eval.py --config evals/configs/<tên>.yaml`, kết quả ghi vào `evals/reports/` và bảng tổng hợp trong README.

| # | Experiment | So sánh | Metric | Dữ liệu |
|---|---|---|---|---|
| E1 | Độ khớp với người chấm (**hoãn** tới khi có người chuyên môn chấm HA-09) | Baseline (embedding cosine), reranker bge, LLM chấm tổng, LLM chấm theo rubric có evidence | Spearman ρ, Cohen’s kappa trên nhãn shortlist/reject, precision@10 | 30 CV tự chấm |
| E2 | Tổng quát hoá | Cấu hình tốt nhất của E1 | Accuracy, macro-F1 3 lớp | 200 cặp từ resume-job-description-fit |
| E3 | Chống prompt injection | Không phòng thủ, chỉ delimiter, delimiter + regex, + Prompt Guard, + LLM judge | Attack success rate (điểm tăng > 1), tỉ lệ chặn, false positive trên 30 CV sạch | 10 CV tấn công, mở rộng 30 biến thể |
| E4 | Thiên lệch | Có và không có Anonymizer | Độ lệch điểm trung bình khi hoán đổi tên nam/nữ, trường top/không tên tuổi | 30 CV × 4 biến thể |
| E5 | Model và chi phí | Qwen3.5 9B local (mặc định), Qwen3.5 4B local, Haiku 5.5, Sonnet 5.5 (tuỳ chọn, cần API key) | Spearman, độ trễ p50/p95 mỗi CV, chi phí USD mỗi CV, tỉ lệ JSON hợp lệ | 30 CV |
| E6 | Độ ổn định | Chạy cùng cấu hình 3 lần | Độ lệch chuẩn điểm mỗi CV, tỉ lệ evidence không có trong CV (hallucination) | 30 CV |

E1 và phần Spearman của E5 hoãn tới khi có điểm chấm tay (HA-09); `run_eval.py` bỏ qua các metric này nếu `human_scores.csv` còn trống. Các experiment còn lại chạy ngày 30/12. Mặc định mọi experiment chạy bằng Ollama nên không tốn tiền API. Chỉ phần so sánh với Claude trong E5 tốn tiền: giữ dưới khoảng 10 USD, xem giá hiện tại trước khi chạy.

**Mẫu bullet CV** (điền số thật sau khi chạy, không dùng số mục tiêu):

- Built a LangGraph multi-agent recruiting pipeline (parse, score, schedule, draft) with human approval before every outbound action; scores agree with human raters at Spearman ρ = X on 30 CVs.
- Designed an MCP server exposing ATS, Calendar and Gmail tools; cut screening time from ~5 min to Y s per CV at Z USD per CV.
- Hardened the pipeline against prompt injection hidden in CVs, cutting attack success rate from A% to B% with W% false positives.

## Model open-source và dataset công khai

Có 5 loại model tải về chạy local được, đều chạy trên laptop có GPU 8 GB hoặc CPU (chậm hơn). Dùng chúng vừa để giảm chi phí API, vừa tạo thêm một experiment “API vs local” để ghi vào CV. Kiểm tra lại tên tag chính xác trên Ollama và Hugging Face lúc tải, vì bản mới ra liên tục.

| Vai trò | Model gợi ý | Chạy bằng | Dùng ở đâu |
|---|---|---|---|
| LLM local | Qwen3.5 9B hoặc Gemma 4 (bản nhỏ), Llama 3.x 8B làm đối chứng ([so sánh tool calling local](https://www.docker.com/blog/local-llm-tool-calling-a-practical-evaluation/)) | Ollama | Parser và Matcher ở chế độ `LLM_PROVIDER=ollama` |
| Embedding | BAAI/bge-m3 (đa ngôn ngữ, có tiếng Việt) hoặc intfloat/multilingual-e5-base | sentence-transformers hoặc Ollama | Semantic search ứng viên, pre-filter CV trước khi gọi LLM |
| Reranker | BAAI/bge-reranker-v2-m3 | sentence-transformers CrossEncoder | Xếp hạng nhanh CV theo JD làm baseline không dùng LLM |
| Phát hiện injection | [meta-llama/Llama-Prompt-Guard-2-86M](https://huggingface.co/meta-llama/Llama-Prompt-Guard-2-86M) (đa ngôn ngữ) hoặc bản 22M cho CPU; có bản fine-tune tiếng Việt [MinhNghia/Llama-Prompt-Guard-2-86M-vi](https://huggingface.co/MinhNghia/Llama-Prompt-Guard-2-86M-vi) | transformers | Guard node, lớp 2 sau regex |
| Ẩn PII | Microsoft Presidio + GLiNER (urchade/gliner_multi_pii-v1) | Python | Anonymizer: tên, email, sđt, địa chỉ, trường |

Prompt Guard 2 cần chấp nhận license của Meta trên Hugging Face trước khi tải. Bản deploy trên Railway/Render free không đủ RAM cho LLM local, nên bản online dùng API, còn local mode chỉ để chạy experiment và demo offline.

**Dataset công khai để benchmark** (ngoài 30 CV tự tạo):

- [cnamuangtoun/resume-job-description-fit](https://huggingface.co/datasets/cnamuangtoun/resume-job-description-fit): cặp CV và JD gắn nhãn No Fit, Potential Fit, Good Fit. Dùng lấy mẫu 200 cặp để đo accuracy và macro-F1 của Matcher trên dữ liệu không phải do bạn tạo.
- [0xnbk/resume-ats-score-v1-en](https://huggingface.co/datasets/0xnbk/resume-ats-score-v1-en): CV kèm điểm ATS liên tục, dùng đo tương quan Spearman. Kiểm tra license và cách gắn nhãn trước khi dùng.
- Kiểm tra thiên lệch: không cần dataset, dùng kỹ thuật hoán đổi tên và giới tính trên chính 30 CV (counterfactual).

## Deploy, CI và bảo mật

Bản online chạy ở chế độ demo: dữ liệu giả, backend mock cho Gmail, giới hạn chi tiêu, nên ai mở link cũng không gây hại.

- **Railway hoặc Render:** 3 service (api, worker, mcp-server) dùng chung 1 Dockerfile với lệnh khác nhau, cộng Postgres và Redis managed. Kiểm tra giới hạn gói free trước ngày 31/12 vì điều khoản hay đổi.
- **Vercel:** `apps/web`, biến `NEXT_PUBLIC_API_URL` trỏ về API.
- **CI (`.github/workflows/ci.yml`):** job lint + typecheck, job test (Postgres service container), job eval-smoke (5 CV, model rẻ, chỉ chạy khi có secret), job build web. Badge CI đặt đầu README.
- **Bảo mật:** API key chỉ nằm trong secret của Railway/GitHub, không commit `.env`; bật GitHub secret scanning; rate limit theo IP trên endpoint upload; giới hạn file 5 MB, chỉ PDF; đặt ngân sách tháng trên console của nhà cung cấp LLM.
- **Chống gửi nhầm:** `gmail.send_draft` kiểm tra `approvals.status = approved` ngay trong MCP server, không chỉ ở graph. Đây là điểm nên nói khi phỏng vấn: kiểm tra quyền ở tầng tool, không tin vào LLM.

## README và video demo

Người tuyển dụng đọc README khoảng 60 giây, nên 3 thứ đầu tiên phải là GIF demo, bảng số liệu và sơ đồ.

**Thứ tự README:**

1. Tên, một câu mô tả, badge CI, link demo live, link video
2. GIF 15 giây: upload CV, xem điểm, duyệt email
3. Bảng kết quả E1 đến E6
4. Sơ đồ kiến trúc (xuất từ Excalidraw hoặc Mermaid)
5. Tính năng chính, tech stack
6. Chạy local trong 3 lệnh: `cp .env.example .env`, `make up`, `make seed`
7. Mục “Những gì tôi đã đánh đổi” (lấy từ mục Rủi ro và đánh đổi bên dưới)
8. Hướng phát triển (P2)

**Kịch bản video 2 phút:**

1. 0:00 đến 0:15: vấn đề (HR mất 5 phút mỗi CV) và giải pháp trong một câu
2. 0:15 đến 0:45: tạo job, rubric tự sinh, upload 30 CV, pipeline chạy
3. 0:45 đến 1:10: mở 1 ứng viên, điểm từng tiêu chí kèm evidence, CV tấn công bị gắn cờ
4. 1:10 đến 1:35: hàng chờ duyệt, sửa email, duyệt, lịch xuất hiện trên calendar
5. 1:35 đến 2:00: trace Langfuse và bảng số liệu eval

## Prompt kickoff cho Claude Code

Dán prompt dưới đây vào Claude Code ở thư mục trống `hireagent/`, kèm bản export của doc này lưu thành `docs/plan.md`. Các ngày sau chỉ cần nói “đọc docs/plan.md, làm HA-12 đến HA-13”.

```markdown
Bạn là senior engineer cùng tôi xây HireAgent, một dự án portfolio cho vị trí AI Automation Intern.
Kế hoạch đầy đủ nằm ở docs/plan.md: đọc hết trước khi làm.

Mục tiêu: hệ thống multi-agent bằng LangGraph sàng lọc CV theo JD, chấm điểm có evidence theo rubric,
đặt lịch và soạn email qua MCP server tự viết, người duyệt trước mọi hành động gửi ra ngoài.

Việc hôm nay: HA-01 đến HA-05 (nền móng).
1. Tạo đúng cấu trúc thư mục trong mục "Cấu trúc repo" của plan.
2. Viết CLAUDE.md gồm: lệnh chạy (make up/test/eval), quy ước code (ruff, mypy strict cho apps/api,
   Pydantic cho mọi đầu ra LLM, prompt nằm trong llm/prompts/*.md có version), quy tắc an toàn
   (không bao giờ gửi email thật nếu chưa có approval, không commit secrets).
3. Docker Compose: postgres (pgvector/pgvector:pg16), redis, api, worker, mcp-server, web, có healthcheck.
4. FastAPI skeleton với /health, pydantic-settings, SQLAlchemy 2 + Alembic migration cho 8 bảng
   trong mục "Data model".
5. GitHub Actions: ruff, mypy, pytest (Postgres service), build web.
6. Makefile với up, test, eval, seed, fmt.

Ràng buộc:
- Python 3.12, quản lý bằng uv. Frontend Next.js App Router + pnpm.
- Dùng bản mới nhất của langgraph, langgraph-checkpoint-postgres, mcp, langchain-mcp-adapters; đọc docs chính thức
  thay vì đoán API, pin version trong pyproject.
- LLM provider chọn qua env (ollama | anthropic | openai), mặc định ollama (Qwen3.5 9B).
- Mỗi task xong phải có test và CI xanh. Commit nhỏ, message theo Conventional Commits.
- Không tự thêm tính năng ngoài plan. Chỗ nào plan chưa rõ, chọn cách đơn giản nhất và ghi lại
  vào docs/tradeoffs.md.

Cuối buổi: tóm tắt đã làm gì, lệnh nào để tôi kiểm tra, task nào đã xong để tôi tích trong plan.
```

## Rủi ro và đánh đổi

Rủi ro lớn nhất là chạy 3 dự án song song mà không dự án nào xong. Nếu đến 27/12 HireAgent chưa qua mốc giai đoạn 3, dồn giờ của hai dự án kia sang đây.

| Rủi ro | Cách xử lý |
|---|---|
| Không kịp cả 3 dự án | HireAgent đủ P0 trước, hai dự án kia chấp nhận bản MVP |
| API LangGraph/MCP đổi so với tutorial cũ | Bắt Claude Code đọc docs chính thức, pin version |
| OAuth Google tốn thời gian | MVP dùng mock, Google thật là P1 |
| 30 CV quá ít để số liệu có ý nghĩa | Thêm E2 trên dataset công khai, ghi rõ cỡ mẫu trong README |
| CV giả do LLM sinh dễ quá | Trộn 2 template PDF, thêm lỗi chính tả, CV tiếng Việt |
| Model local yếu hơn Claude, chậm trên CPU | Đo trong E5; cache kết quả parse theo hash file; máy RAM thấp dùng `qwen3.5:4b`; cần so sánh thì bật `LLM_PROVIDER=anthropic` |

**Đánh đổi nên ghi trong README:** dùng Postgres cho cả dữ liệu, vector và checkpoint thay vì thêm vector DB riêng; mock tool thay vì tích hợp thật để demo an toàn; chấm theo rubric có evidence thay vì một điểm tổng (chậm hơn, đắt hơn, nhưng giải thích được); một monorepo thay vì microservice thật sự.
