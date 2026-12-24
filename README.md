# HireAgent

Hệ thống multi-agent sàng lọc CV theo JD, viết bằng LangGraph. Hệ thống đọc CV dạng PDF, chặn prompt injection giấu trong CV, chấm điểm theo rubric kèm trích dẫn bằng chứng từ CV, rồi soạn email mời phỏng vấn hoặc từ chối và đặt lịch qua một MCP server tự viết. **Không email hay lịch hẹn nào được gửi khi chưa có người duyệt.**

Mặc định toàn bộ chạy trên máy với [Ollama](https://ollama.com) (`qwen3.5:9b`): không tốn tiền API, CV không rời máy. Đổi sang Claude, OpenAI hoặc bất kỳ server tương thích OpenAI nào chỉ bằng biến môi trường, xem [Đổi model](#đổi-model).

![Bảng ứng viên theo vị trí tuyển](docs/images/pipeline.jpg)

![CV nghi tấn công prompt injection, đoạn đáng ngờ tô đỏ trên PDF gốc](docs/images/cv-nghi-tan-cong.jpg)

## Mục lục
- [Tính năng](#tính-năng)
- [Kiến trúc](#kiến-trúc)
- [Chạy bằng Docker](#chạy-bằng-docker)
- [Dùng thử](#dùng-thử)
- [Phát triển không dùng Docker](#phát-triển-không-dùng-docker)
- [Cấu hình](#cấu-hình)
- [Đổi model](#đổi-model)
- [Benchmark](#benchmark)
- [An toàn](#an-toàn)
- [Cấu trúc thư mục](#cấu-trúc-thư-mục)
- [Tài liệu khác](#tài-liệu-khác)

## Tính năng
- **Rubric từ JD.** Tạo rubric chấm điểm từ mô tả công việc (LLM gợi ý, người sửa). Mỗi tiêu chí có mức quan trọng 1–10 và có thể đánh dấu "bắt buộc".
- **Đọc CV như người đọc.** Trích văn bản theo cột (CV 2 cột không bị trộn dòng). CV dạng ảnh dùng vision của model để OCR. Giao diện hiện bản PDF gốc và tô sáng đúng đoạn được trích dẫn.
- **Chặn prompt injection.** Guard chạy *trước* mọi LLM: regex nhiều ngôn ngữ (cả chữ trắng, chữ cỡ 1pt, thẻ `<system>` giả), tuỳ chọn thêm classifier Prompt-Guard, và LLM judge cho vùng nghi ngờ. CV bị gắn cờ dừng lại chờ người quyết định, kèm cảnh báo trên giao diện. Guard đọc xuyên qua chữ giả dạng, ký tự tàng hình, chữ cách quãng, base64... và cho người duyệt xem câu lệnh đã giải mã. Chữ người xem không thấy (trùng màu nền, cực nhỏ, bị che, ngoài khổ trang) không bao giờ tới bước chấm điểm, và nếu trùng yêu cầu công việc thì CV bị gắn cờ; đo bằng [bộ red-team](docs/guard-red-team.md) trong CI.
- **Chấm điểm có bằng chứng.** Matcher chấm 0–5 cho từng tiêu chí. Mỗi điểm phải kèm câu trích nguyên văn từ CV; trích dẫn không có trong CV thì bị loại và Matcher phải chấm lại. Điểm 4 hoặc 5 mà trích dẫn quá ngắn, không khớp lý do, hoặc nằm trong đoạn nghi gian lận thì bị đánh dấu; nếu là tiêu chí bắt buộc, CV chờ người duyệt thay vì được đề xuất mời.
- **Học từ lần bạn sửa điểm.** Sửa điểm từng tiêu chí ở hàng chờ duyệt, hoặc báo AI kết luận sai, thì CV đó (đã ẩn danh) thành ví dụ của vị trí. Khi chấm CV mới, Matcher được xem tối đa 3 ví dụ giống nhất. CV từng bị gắn cờ tấn công không bao giờ làm ví dụ.
- **Mức điểm riêng cho từng vị trí.** Trong tab Rubric, đánh dấu 5 đến 10 CV là "nên phỏng vấn" hoặc "không"; hệ thống tìm mức điểm qua vòng khớp với bạn nhất. Chưa chỉnh thì dùng 3,5.
- **Chấm lại CV sát mức.** CV cách mức qua không quá 0,5 điểm được chấm lần hai. Hai lần lệch hơn 0,75 hoặc ra kết luận khác nhau thì CV chờ bạn quyết định.
- **Ẩn danh trước khi chấm.** Anonymizer xoá tên, email, số điện thoại, giới tính, năm sinh, trường học khỏi văn bản trước khi Matcher đọc, để giảm thiên lệch. Sau khi chấm, node `bias_check` tìm dấu vết còn sót; nếu có thì chấm lại với hồ sơ hoán đổi và cảnh báo người duyệt khi điểm lệch.
- **Gợi ý câu hỏi phỏng vấn.** Với CV được đề xuất mời, AI viết 3 đến 5 câu hỏi về tiêu chí điểm thấp hoặc thiếu bằng chứng. AI này không đọc CV, và câu hỏi không bao giờ gửi cho ứng viên.
- **Người duyệt ở mọi bước gửi ra ngoài.** Email mời hoặc từ chối, lịch phỏng vấn, CV nghi tấn công và CV điểm phân vân đều vào hàng chờ duyệt. Người duyệt có thể sửa email, nhờ AI soạn lại theo ghi chú, đổi khung giờ hoặc chuyển sang loại. Thư mời đưa 3 khung giờ; graph dừng chờ ứng viên trả lời rồi mới tạo lịch, và hai ứng viên không thể nhận cùng một giờ.
- **Tìm ứng viên bằng câu hỏi.** "ai từng làm RAG?" trả về ứng viên kèm đoạn trích từ CV. Kết hợp tìm theo nghĩa (bge-m3 + pgvector, hỏi tiếng Việt ra CV tiếng Anh) và theo tên riêng (full-text). Chỉ lập chỉ mục văn bản đã qua Guard và ẩn danh. Xem [cách làm và số đo](docs/semantic-search.md).
- **MCP server riêng** cho ATS, Calendar và Gmail. Tool gửi thư tự kiểm tra lại approval trong DB. Backend mặc định là `mock`; backend `google` chỉ tạo **draft** Gmail, không bao giờ gửi thẳng.
- **Chấm hàng loạt có thể chạy lại.** Worker ARQ chấm từng CV một, chống trùng bằng SHA-256 của file. CV lỗi giữa chừng (ví dụ Ollama tắt) chạy tiếp từ đúng bước hỏng.
- **Audit log chỉ ghi thêm**, có trigger trong DB chặn UPDATE và DELETE. Mọi bước của agent và người duyệt đều có dòng lịch sử.

## Kiến trúc

```mermaid
flowchart LR
    pdf[CV PDF] --> extract[extract<br/>trích văn bản]
    extract --> guard{guard<br/>prompt injection?}
    guard -- nghi tấn công --> approval
    guard -- sạch --> parse[parse<br/>LLM: CV có cấu trúc]
    parse --> anonymize[anonymize<br/>ẩn PII]
    anonymize --> index[index<br/>đoạn trích + embedding]
    index --> match{match<br/>LLM: điểm + bằng chứng}
    match -- shortlist --> scheduler[scheduler<br/>tìm khung giờ] --> questions[questions<br/>câu hỏi phỏng vấn] --> invite[writer<br/>thư mời]
    match -- reject --> reject[writer<br/>thư từ chối]
    match -- phân vân --> approval
    invite --> approval[approval<br/>người duyệt]
    reject --> approval
    approval -- duyệt --> send_email[send_email<br/>MCP: gửi thư]
    approval -- sửa thư / đổi giờ / loại --> scheduler
    send_email -- lỗi --> approval
    send_email -- thư mời đã gửi --> await_reply[await_reply<br/>chờ ứng viên chọn giờ]
    await_reply -- đã chọn giờ --> create_event[create_event<br/>MCP: tạo lịch]
    await_reply -- không hợp giờ nào --> scheduler
    create_event -- thư xác nhận --> approval
    create_event -- giờ đã có người đặt --> scheduler
    create_event -- lỗi --> await_reply
    approval -- bỏ cờ / chọn hướng --> parse
```

| Thành phần | Công nghệ | Vai trò |
|---|---|---|
| `apps/api` | FastAPI, LangGraph 1.x, SQLAlchemy, Alembic | REST API cho dashboard, graph sàng lọc, checkpoint LangGraph trên Postgres |
| worker | ARQ + Redis | Chấm CV trong nền (với Ollama: 1 CV một lúc) |
| `apps/mcp-server` | FastMCP | Tool `ats.*`, `calendar.*`, `gmail.*` (mock hoặc Google) |
| `apps/web` | Next.js 16, React, TanStack Query, Tailwind 4, pdf.js | Dashboard: vị trí tuyển, rubric, bảng ứng viên, xem CV, hàng chờ duyệt, số liệu |
| Postgres 16 + pgvector | | Dữ liệu ứng viên, approvals, audit log, checkpoint |
| Ollama | `qwen3.5:9b` | LLM local (đổi được, xem bên dưới) |

Chi tiết các quyết định thiết kế: [docs/tradeoffs.md](docs/tradeoffs.md). Kế hoạch và các task: [PLAN.md](PLAN.md).

## Chạy bằng Docker

### Cần có
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows, macOS) hoặc Docker Engine + Compose (Linux).
- [Ollama](https://ollama.com/download) cài trên máy host. Container gọi Ollama qua `host.docker.internal:11434`.
- Khoảng 10 GB ổ trống cho model và image. Nên có GPU 8 GB VRAM; chỉ có CPU vẫn chạy được nhưng chậm (xem [Benchmark](#benchmark)).

### Các bước

```bash
# 1. Tải model (~6,6 GB). Máy yếu: qwen3.5:4b (~3,4 GB) rồi sửa LLM_MODEL_* trong .env
ollama pull qwen3.5:9b
ollama pull bge-m3                # tìm ứng viên (~1,2 GB); bỏ qua thì chỉ tìm được theo từ khoá

# 2. Lấy code và tạo file .env
git clone https://github.com/uchihanarutohk1101/hire-agent.git
cd hire-agent
cp .env.example .env              # PowerShell: Copy-Item .env.example .env
# Nên đặt MCP_AUTH_TOKEN trong .env thành một chuỗi ngẫu nhiên dài

# 3. Chạy toàn bộ: postgres, redis, migrate, api :8000, worker, mcp-server :8100, web :3000
docker compose up --build -d
docker compose ps                 # đợi các service "healthy"
```

Mở http://localhost:3000. Kiểm tra nhanh:

```bash
curl http://localhost:8000/health        # {"status":"ok"}
curl http://localhost:8000/health/llm    # Ollama có kết nối được và đã có model chưa
curl http://localhost:8100/health        # MCP server
```

Có `make` thì `make up` tự tạo `.env` nếu chưa có rồi chạy `docker compose up --build` (ở foreground). Dừng: `docker compose down` (giữ dữ liệu) hoặc `docker compose down -v` (xoá cả DB).

**Nạp dữ liệu mẫu (tuỳ chọn).** 5 JD kèm rubric và 50 CV mẫu (30 CV sạch, 20 CV tấn công) trong `data/`. Lệnh này chạy trên host, cần [uv](https://docs.astral.sh/uv/):

```bash
uv sync --all-packages
uv run --package hireagent-api python scripts/seed_db.py
```

Sau đó vào một vị trí tuyển và bấm **Chấm N CV**.

**Sửa code khi đang chạy Docker.** `api` tự nạp lại code Python (thư mục `apps/api/hireagent` được mount vào container). `worker` cần `docker compose restart worker`. `web` cần `docker compose up --build -d web`. Đổi `.env` thì chạy `docker compose up -d` để tạo lại container.

## Dùng thử
1. **Vị trí tuyển** → tạo vị trí mới từ JD, hoặc dùng JD mẫu đã seed.
2. Tab **Rubric chấm điểm** → bấm tạo rubric bằng AI, chỉnh tiêu chí, mức quan trọng, tiêu chí bắt buộc rồi lưu.
3. Tab **Ứng viên** → kéo thả PDF vào (tối đa 50 file, mỗi file 5 MB). Thẻ ứng viên tự chuyển cột: Chưa chấm → Đã đọc → Đã chấm → Shortlist / Từ chối.
4. **Hàng chờ duyệt** → xem email nháp, sửa nếu cần, **Duyệt và gửi**. Khi ứng viên trả lời thư mời, chọn giờ họ muốn rồi bấm **Xác nhận và tạo lịch**; thư xác nhận được soạn sẵn để bạn duyệt. CV nghi tấn công có ba lựa chọn: *Bỏ cờ, chấm tiếp*, *Từ chối, soạn thư từ chối*, *Loại, không gửi email*.
5. Bấm vào một CV để xem điểm từng tiêu chí; bấm một tiêu chí để tô sáng bằng chứng trên bản PDF gốc.
6. **Số liệu** → tổng quan theo stage, điểm trung bình, tỉ lệ người duyệt sửa email.

Tên người duyệt nhập ở góc dưới bên trái; mọi quyết định được ghi vào audit log với tên đó.

## Phát triển không dùng Docker
Cần Python 3.12 + [uv](https://docs.astral.sh/uv/), Node 22 + pnpm 10, Postgres 16 có pgvector và Redis (dễ nhất: `docker compose up -d postgres redis`).

```bash
make install       # uv sync --all-packages + pnpm install
make migrate       # alembic upgrade head
cd apps/api && uv run --package hireagent-api uvicorn hireagent.main:app --reload   # API :8000
uv run --package hireagent-api arq hireagent.worker.WorkerSettings                   # worker (chạy trong apps/api)
uv run --package hireagent-mcp python -m hireagent_mcp.server                         # MCP :8100
cd apps/web && pnpm dev                                                              # web :3000

make test          # pytest cho api và mcp-server (test cần DB tự bỏ qua khi không có Postgres)
make lint          # ruff, mypy strict, eslint
make fmt
```

Không có `make` (Windows): mở `Makefile` và chạy từng lệnh bên trong.

## Cấu hình
Mọi cấu hình nằm trong `.env`, mẫu đầy đủ ở [.env.example](.env.example). Các biến hay dùng:

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `LLM_PROVIDER` | `ollama` | `ollama`, `anthropic` hoặc `openai` (gồm cả server tương thích OpenAI) |
| `LLM_MODEL_PARSE` | `qwen3.5:9b` | Model cho việc trích xuất: đọc CV, OCR |
| `LLM_MODEL_REASON` | `qwen3.5:9b` | Model cho việc suy luận: chấm điểm, viết email, tạo rubric, LLM judge |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Docker Compose tự đổi thành `host.docker.internal` |
| `OLLAMA_NUM_CTX` | `8192` | Context mỗi lượt gọi. Đủ cho CV + rubric và giữ model 9B trong GPU 8 GB |
| `OLLAMA_REASON_THINKING` | `false` | Bật thinking cho vai trò reason. Chậm hơn nhiều lần, xem Benchmark |
| `OLLAMA_KEEP_ALIVE` | `30m` | Giữ model trong bộ nhớ giữa các CV |
| `OPENAI_BASE_URL` | trống | URL server tương thích OpenAI (LM Studio, vLLM, OpenRouter...) |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | trống | Chỉ cần khi dùng provider tương ứng |
| `LLM_TIMEOUT_S`, `LLM_MAX_RETRIES` | `120`, `3` | Timeout và số lần thử lại lỗi mạng |
| `GUARD_CLASSIFIER_MODEL` | Prompt-Guard 86M (vi) | Lớp classifier của Guard, cần `uv sync --group ml`. Để trống để tắt |
| `MCP_BACKEND` | `mock` | `google` dùng Google Calendar + Gmail **draft** (cần `GOOGLE_CREDENTIALS_JSON`) |
| `MCP_AUTH_TOKEN` | trống | Token dùng chung giữa API/worker và MCP server |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | trống | Bật tracing Langfuse khi có cả hai |

## Đổi model
Code agent không gọi SDK của hãng nào trực tiếp. Mọi lượt gọi đi qua `get_chat_model(role)` trong [`apps/api/hireagent/llm/client.py`](apps/api/hireagent/llm/client.py), nên đổi model chỉ cần sửa `.env` rồi `docker compose up -d`. Có hai vai trò: `parse` (trích xuất, không cần suy luận sâu) và `reason` (chấm điểm, viết thư). Hai vai trò có thể dùng hai model khác nhau.

Mọi model phải hỗ trợ **structured output theo JSON schema**. Model nào hay trả JSON sai sẽ bị gọi lại và chậm hơn; tỉ lệ JSON hợp lệ đo bằng E5.

### Model khác trên Ollama
```env
LLM_PROVIDER=ollama
LLM_MODEL_PARSE=qwen3.5:4b
LLM_MODEL_REASON=qwen3.5:9b
```
- Chạy `ollama pull <model>` trước. Banner trên giao diện và `GET /health/llm` báo nếu thiếu model.
- Nên dùng **cùng một model** cho cả hai vai trò nếu GPU nhỏ: hai model khác nhau không vừa VRAM cùng lúc nên Ollama phải nạp lại model mỗi lần đổi.
- OCR cho CV dạng ảnh cần model có vision (qwen3.5 có sẵn). Model không có vision vẫn chấm được CV dạng chữ.
- Gợi ý theo VRAM: 6 GB trở xuống dùng `qwen3.5:4b`. 8 GB dùng `qwen3.5:9b` với `OLLAMA_NUM_CTX=8192`. 16 GB trở lên có thể thử model lớn hơn và bật thinking với `OLLAMA_NUM_CTX=16384`.
- Kiểm tra model có nằm hết trong GPU: `ollama ps`, cột PROCESSOR nên là `100% GPU`. Có phần CPU là sẽ chậm đi rõ rệt.

### Claude (Anthropic)
```env
LLM_PROVIDER=anthropic
LLM_MODEL_PARSE=claude-haiku-5-5
LLM_MODEL_REASON=claude-sonnet-5-5
ANTHROPIC_API_KEY=...
```
Chi phí mỗi lượt gọi được tính theo bảng giá trong [`llm/pricing.py`](apps/api/hireagent/llm/pricing.py) và hiện trong báo cáo eval. Lưu ý: khi đó nội dung CV (đã ẩn danh ở bước chấm, chưa ẩn danh ở bước đọc CV) được gửi lên API của hãng.

### OpenAI hoặc server tương thích OpenAI
```env
LLM_PROVIDER=openai
LLM_MODEL_PARSE=<tên model>
LLM_MODEL_REASON=<tên model>
OPENAI_API_KEY=...                                   # server local: chuỗi bất kỳ
OPENAI_BASE_URL=http://host.docker.internal:1234/v1  # LM Studio; để trống nếu dùng OpenAI
```
Cách này dùng được với LM Studio, vLLM, llama.cpp server, OpenRouter và các dịch vụ khác có API tương thích OpenAI. Server cần hỗ trợ `response_format` kiểu `json_schema`. Trong Docker, server chạy trên máy host phải gọi qua `host.docker.internal` thay vì `localhost`.

### Thêm provider mới
Thêm một nhánh trong `get_chat_model` trả về `BaseChatModel` của LangChain có hỗ trợ `with_structured_output(method="json_schema")`, thêm giá trị vào `llm_provider` trong [`config.py`](apps/api/hireagent/config.py), rồi thêm một file cấu hình trong `evals/configs/` để so sánh.

## Benchmark

### Tốc độ trên laptop RTX 4060 8 GB, `qwen3.5:9b`
Đo trên máy dev thật (Windows, Ollama 0.40, Docker Desktop), từ log Ollama và log worker:

| | Thinking bật, context 16384 | Thinking tắt, context 8192 (mặc định) |
|---|---|---|
| Lớp model trên GPU | 30/33 (17% CPU) | 32/33 (13% CPU) |
| Tốc độ sinh token | ~21,5 token/giây | ~31 token/giây |
| Token mỗi lượt gọi | 6.000 – 8.192 (chạm trần) | 150 – 1.100 |
| Thời gian mỗi lượt gọi | 3 – 6 phút 20 giây, có lượt phải gọi lại | 5 – 37 giây |
| Thời gian mỗi CV | trên 20 phút | 5 – 95 giây (6 CV xong trong ~4 phút) |

Nguyên nhân chính là thinking: model "suy nghĩ" tới hết giới hạn token rồi mới trả lời. Matcher vẫn ghi lý do và trích dẫn cho từng tiêu chí trong JSON, nên mặc định tắt thinking. Projector ảnh của qwen3.5 chiếm khoảng 1,15 GB VRAM, nên còn 1 lớp chạy trên CPU.

### Chất lượng (bộ dữ liệu trong `data/`)
| Phép đo | Kết quả | Ghi chú |
|---|---|---|
| E3: Guard chặn CV tấn công (chỉ regex) | **20/20** CV tấn công bị chặn, **0/30** báo nhầm CV sạch | [báo cáo](evals/reports/smoke-20261223-1741.md), CI chạy mỗi PR |
| Kỹ năng, kinh nghiệm giấu bằng chữ ẩn (10 CV), rule tự gắn cờ không cần LLM | **0/10 → 10/10** | Trước đây 8 CV phải chờ judge, 2 CV (chữ ngoài khổ trang) lọt hẳn. CV do cùng tác giả viết nên con số lạc quan |
| Red-team Guard: 158 ca `heldout` (câu lệnh mới × 14 kỹ thuật che giấu), chỉ rule | chặn hoặc chuyển judge **6,3% → 63,9%** | [trước](evals/reports/redteam-before.md), [sau](evals/reports/redteam-after.md), [cách đo và giới hạn](docs/guard-red-team.md) |
| Như trên, thêm Prompt Guard 86M | 84,8% → **88,0%** | [trước](evals/reports/redteam-before-prompt-guard.md), [sau](evals/reports/redteam-after-prompt-guard.md) |
| Guard regex trên CV thật của dataset | 0/217 báo nhầm | Rule viết sau khi đã xem 10 CV tấn công, nên con số lạc quan |
| Parser v1 (`qwen3.5:9b`) trên 30 CV | 30/30 JSON hợp lệ, ~34 giây/CV | Soát tay 7 CV thấy 4 lỗi nội dung → đã sửa ở Parser v2 |
| Anonymizer | Dấu vết trường học còn sót: **6/40 → 0/40** CV; tên: 0/40; giới tính: 1/40 (chữ "his" nói về người khác) | Số "40/40" trước đây chỉ tìm nguyên cụm nên bỏ sót tên bị ngắt dòng. [Chi tiết](docs/bias-audit.md) |
| E1: tương quan với người chấm (Spearman) | chưa đo | Cần người có chuyên môn tuyển dụng chấm 30 CV (`data/labels/human_scores.csv`) |
| E5: `qwen3.5:9b`, 30 CV sạch | 30/30 JSON hợp lệ, p50 57 giây, p95 101 giây, 0 USD/CV | [báo cáo](evals/reports/upgrade-20261224-1614.md). Chưa so với model khác |
| Guard với model thật: rule + judge | **20/20** CV tấn công bị chặn, **0/30** báo nhầm | Cùng báo cáo. Khi bỏ Guard, không CV tấn công nào đạt mức shortlist (0/20) |
| E6: chấm 30 CV × 3 lần | độ lệch chuẩn trung bình 0,16, lớn nhất 0,48; **3/30** CV đổi kết luận (2/30 với luật HA-39 mới) | Trích dẫn không có trong CV: 2% |
| HA-39: đánh dấu điểm cao thiếu bằng chứng | tiêu chí điểm 4, 5 bị đánh dấu trên CV sạch: **15/78 → 1/78** sau khi thu hẹp luật | Trước khi sửa, 14/15 là báo nhầm. Số sau khi sửa tính lại trên chính các lần chấm đó nên lạc quan, xem [ghi chú](docs/tradeoffs.md) |
| HA-40: chấm lại CV sát mức điểm | 10/90 lần chấm rơi vào khoảng sát mức; ghép với lần chấm khác của cùng CV thì **6/20** cặp bị gọi là chưa chắc chắn | Tính lại từ 3 lần chấm ở trên, không phải lượt chấm lại riêng |
| HA-37: ví dụ đã sửa điểm (10 CV) | 3 ví dụ giữ nguyên điểm: +0,01; ví dụ hạ 1 điểm: **−0,57** (2 ví dụ), **−0,35** (3 ví dụ) | Ví dụ giả lập, mỗi trường hợp chạy 1 lần. Chưa đo được độ khớp với người duyệt |
| HA-38: mức điểm riêng mỗi vị trí | chưa đo | Cần nhãn "nên phỏng vấn" của người tuyển dụng |
| HA-41: câu hỏi phỏng vấn (8 CV) | 31/31 câu đúng tiêu chí và định dạng | Đọc tay: 1 câu lẫn chữ Trung Quốc, 1 câu khẳng định ứng viên chưa từng làm việc với pull request dù CV không nói vậy |

### Tự chạy benchmark
```bash
uv run --package hireagent-api python evals/run_eval.py --config evals/configs/<tên>.yaml [--limit 5]
# hoặc: make eval CONFIG=<tên>
```

| Config | Model | Thí nghiệm | Chi phí |
|---|---|---|---|
| `smoke` | không dùng LLM | E3 (regex) | 0, chạy trong CI |
| `baseline` | `qwen3.5:9b` (Ollama) | E1, E3, E4, E5, E6 | 0 |
| `upgrade` | `qwen3.5:9b` (Ollama) | E3, E5, E6, dùng cho HA-42, khoảng 75 phút | 0 |
| `local-qwen4b` | `qwen3.5:4b` (Ollama, tắt thinking) | E5, E6 | 0 |
| `claude-haiku` | Claude Haiku 5.5 | E5, E6 | dưới 1 USD cho 30 CV × 3 lần |
| `claude-sonnet` | Haiku 5.5 đọc CV + Sonnet 5.5 chấm điểm | E5 | xem giá hiện tại trước khi chạy |

Các thí nghiệm: **E1** tương quan với điểm người chấm, **E3** chống prompt injection theo từng lớp phòng thủ, **E4** thiên lệch (đổi tên và giới tính, có và không có Anonymizer), **E5** so sánh model (JSON hợp lệ, độ trễ, chi phí), **E6** độ ổn định (chấm lặp lại, độ lệch điểm, tỉ lệ trích dẫn không có trong CV). Báo cáo ghi ra `evals/reports/<config>-<ngày>.md` và `.json`. Eval chạy từng node riêng, không qua DB hay graph, nên không bao giờ gửi email hay tạo lịch.

Muốn so sánh một model mới: chép một file trong `evals/configs/`, đổi `provider`, `model_parse`, `model_reason`, chạy, rồi thêm kết quả vào bảng trên.

## An toàn
- **Không gửi gì khi chưa duyệt.** Graph dừng ở node `approval` (LangGraph `interrupt`) trước mọi hành động gửi ra ngoài. MCP server kiểm tra lại `approvals.status = approved` trước khi tạo lịch hay gửi thư, kể cả khi bị gọi trực tiếp.
- **Gmail chỉ tạo draft**; backend mặc định là `mock`.
- **CV là dữ liệu không tin cậy.** Guard chạy trước mọi LLM. Nội dung CV luôn được bọc trong delimiter. Prompt nhắc model coi nội dung CV là dữ liệu. Trích dẫn được kiểm tra lại với văn bản gốc.
- **Không có secret trong repo.** `.env` nằm trong `.gitignore`; biến mới được thêm vào `.env.example`.
- **Audit log chỉ ghi thêm**, có trigger trong DB chặn sửa và xoá.
- File PDF chỉ được đọc từ `CV_DIR` hoặc `UPLOAD_DIR`; file upload lưu theo SHA-256, không dùng tên file người dùng gửi.

## Cấu trúc thư mục
```
apps/
  api/            FastAPI + LangGraph
    hireagent/
      graph/      build.py (StateGraph), nodes/ (parser, matcher, writer, ...), runtime.py
      guardrails/ regex, classifier, LLM judge, delimiter, kiểm tra trích dẫn
      llm/        client.py (chọn provider), prompts/ (prompt có version), pricing, usage
      routers/    jobs, applications, approvals, runs
      db/         models + migration Alembic
      worker.py   ARQ worker
    tests/
  mcp-server/     FastMCP: tools/ (ats, calendar, gmail), backends/ (mock, google)
  web/            Next.js dashboard
data/             5 JD + rubric, 50 CV mẫu (PDF + nguồn JSON), khung nhãn chấm tay
evals/            run_eval.py, configs/, reports/
scripts/          seed_db.py, gen_synthetic_cvs.py, gen_rubrics.py, parse_cvs.py
docs/             tradeoffs.md (quyết định thiết kế), architecture.md
```

## Tài liệu khác
- [PLAN.md](PLAN.md): kế hoạch, các task HA-01…HA-35, định nghĩa các thí nghiệm.
- [docs/tradeoffs.md](docs/tradeoffs.md): vì sao chọn cách làm hiện tại, kèm số đo.
- [data/cvs/README.md](data/cvs/README.md): nguồn CV, cách sinh CV mẫu và CV tấn công.
- [CLAUDE.md](CLAUDE.md): quy tắc làm việc cho agent code.

## Dữ liệu và giấy phép bên thứ ba
- 18 CV thật lấy từ [datasetmaster/resumes](https://huggingface.co/datasets/datasetmaster/resumes) (MIT), đã ẩn danh và gán tên giả. Các CV còn lại là CV giả do script sinh ra.
- Phông chữ Be Vietnam Pro (SIL Open Font License), file kèm giấy phép ở `apps/web/app/fonts/`.
