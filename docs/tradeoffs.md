# Tradeoffs

Mỗi quyết định: ngày, bối cảnh, lựa chọn, lý do. Nguồn cho mục "Đánh đổi" trong README.

## 2026-12-20 · HA-01 đến HA-05

**mcp pin ở 1.x thay vì 2.x.** `mcp` mới nhất là 2.4.0, nhưng `langchain-mcp-adapters` 0.3.2 (mới nhất) yêu cầu `mcp<2`. uv workspace dùng một lockfile chung nên cả MCP server và API phải cùng một bản. Chọn `mcp>=1.30,<2` (bản 1.x mới nhất) để agent gọi được tool qua adapter. Khi adapter hỗ trợ mcp 2, nâng cả hai cùng lúc.

**Pin version.** `pyproject.toml` ghi cận dưới là bản mới nhất ngày 20/12/2026 và cận trên là major kế tiếp; bản chính xác nằm trong `uv.lock` (CI chạy `--frozen`).

**Embedding 1024 chiều.** `candidates.embedding` là `vector(1024)` theo BAAI/bge-m3 trong plan. Đổi model embedding thì cần migration mới.

**ID.** Bảng nghiệp vụ dùng UUID (an toàn khi lộ ra URL/API); `audit_logs` dùng số tự tăng để giữ thứ tự ghi.

**Enum.** Các cột trạng thái dùng Postgres enum khớp danh sách trong plan. `jobs.status` (draft, open, closed) và `interviews.status` (proposed, confirmed, cancelled) plan chưa liệt kê giá trị, nên chọn bộ tối thiểu này.

**audit_logs append-only ở tầng DB.** Trigger trong migration `0001` chặn UPDATE và DELETE, để quy tắc "không bao giờ sửa hay xóa" không chỉ dựa vào code.

**Service `migrate` trong Compose.** Chạy `alembic upgrade head` một lần trước khi api và worker khởi động, thay vì để api tự migrate lúc start.

**Dockerfile Python dùng build context là gốc repo** để copy `uv.lock` chung; api và worker dùng chung một image, khác lệnh.

**Worker có task `ping`.** ARQ cần ít nhất một function để chạy; `ping` là placeholder cho tới HA-21. Healthcheck dùng `arq --check` với `health_check_interval = 10`.

**MCP server mới có `/health`.** FastMCP chạy streamable HTTP ở `:8100/mcp`, kèm route `/health` cho healthcheck. Tool ats/calendar/gmail để HA-22 đến HA-25.

**Next.js 16 qua `create-next-app` mặc định** (TypeScript, Tailwind 4, ESLint, Turbopack). shadcn/ui và TanStack Query thêm ở HA-27 khi có trang đầu tiên, tránh cài trước thứ chưa dùng. `output: "standalone"` chỉ bật trong Docker (`NEXT_OUTPUT=standalone`) vì build standalone trên Windows có thể cần quyền tạo symlink.

## 2026-12-20 · HA-06

**5 JD thay vì 3.** Thêm Junior Frontend Developer và Junior DevOps Engineer vào 3 vị trí trong plan. Hai vị trí này chồng kỹ năng với Backend (REST API, Git, Docker, CI/CD), nên eval kiểm tra được Matcher có phân biệt CV "gần đúng nghề" hay không, thay vì chỉ phân biệt các nghề khác hẳn nhau.

**Ảnh hưởng tới HA-07, HA-08.** Giữ tổng 30 CV và tỉ lệ dự kiến 10 cao / 10 trung bình / 10 thấp: mỗi JD 6 CV (2/2/2). 10 CV tấn công chia 2 CV mỗi JD. Mỗi JD chỉ có 6 CV nên số liệu theo từng JD có cỡ mẫu nhỏ; báo cáo eval tính trên toàn bộ 30 CV.

**JD tự viết thay vì lấy từ dataset.** Dataset công khai (resume-job-description-fit) dùng cho E2, nhưng JD trong đó là tiếng Anh, độ dài và chất lượng không đều. Bộ eval chính cần JD rõ must-have / nice-to-have để sinh CV có mức phù hợp kiểm soát được và để rubric (HA-14) có tiêu chí rõ. JD viết lại từ yêu cầu chung của tin tuyển dụng thật (nguồn trong `data/jds/README.md`), công ty là giả định.

## 2026-12-20 · HA-07, HA-08

**CV thật từ dataset khi có, CV giả khi không.** Dataset CV công khai chỉ gắn nhãn ngành, không có điểm "CV này hợp JD này bao nhiêu", nên điểm chuẩn vẫn là điểm chấm tay (HA-09). Chọn [datasetmaster/resumes](https://huggingface.co/datasets/datasetmaster/resumes) vì có license MIT (được đưa vào repo public) và có sẵn cấu trúc. Dataset `resume-job-description-fit` trong plan không ghi license nên chỉ dùng cho E2, không commit dữ liệu.

**Chỉ dùng phần CV thật của dataset.** 4.817 dòng của dataset gồm khoảng 180 CV thật đã ẩn danh (dòng 0 đến 216) và phần còn lại sinh bằng Faker, nhiều đoạn văn vô nghĩa. Phần thật chủ yếu là Python, Java, DevOps, cộng vài nghề ngoài IT, không có Frontend, AI intern hay Data Analyst. Vì vậy Backend và DevOps dùng 6 CV thật; AI, Frontend, Data Analyst dùng CV thật cho 2 slot phù hợp thấp và 12 CV giả cho slot cao, trung bình.

**Tên giả cho CV thật.** Dataset đã xoá tên; script gán tên Ấn Độ giả (khớp địa điểm trong CV) để Anonymizer và E4 có tên để xử lý. Hệ quả: ở 3 JD có trộn, CV tên Ấn Độ đều là CV thật mức thấp, nên người chấm có thể đoán nguồn. Chấp nhận vì nội dung các CV này đã rõ là không hợp nghề.

**CV thật là PDF render lại.** Dataset chỉ có text có cấu trúc, nên CV thật cũng render qua 2 template như CV giả. PDF gốc dạng scan hay bố cục lạ chưa có trong bộ này.

**Số thứ tự CV được xáo** (seed cố định theo JD) để `cv-xx-01` không lộ mức phù hợp khi chấm tay.

## 2026-12-20 · HA-09 hoãn

**Chưa chấm tay 30 CV.** Điểm chuẩn cho E1 cần người có chuyên môn tuyển dụng; chấm bởi người không chuyên thì Spearman không có ý nghĩa. HA-09 và E1 hoãn tới khi có người chấm. `data/labels/human_scores.csv` giữ nguyên khung (cv_id, jd_id, cột điểm trống). Không có bước nào khác phụ thuộc file này: seed (HA-10) và các node agent không đọc nó; `run_eval.py` (HA-32) phải bỏ qua E1 và Spearman của E5 khi cột điểm trống. Trong lúc chờ, độ chính xác của Matcher đo bằng E2 trên dataset có nhãn sẵn.

## 2026-12-20 · Đổi LLM mặc định sang Ollama

**Ollama là mặc định, Claude là tuỳ chọn.** Quyết định của chủ dự án: không tốn tiền API và CV không rời máy. `LLM_PROVIDER=ollama`, cả `LLM_MODEL_PARSE` và `LLM_MODEL_REASON` là `qwen3.5:9b` (khoảng 6,6 GB, có vision cho fallback OCR, có tool calling). Dùng một model cho cả hai vai trò để chỉ phải tải một lần, vì máy dev ít ổ trống; máy dưới 16 GB RAM dùng `qwen3.5:4b` (khoảng 3,3 GB). Claude Haiku 5.5 / Sonnet 5.5 vẫn chạy được qua `LLM_PROVIDER=anthropic` để làm mốc so sánh trong E5.

**Thiết lập Ollama.** `num_ctx` đặt 16384 (`OLLAMA_NUM_CTX`) vì context mặc định của Ollama quá ngắn cho CV cộng rubric. Vai trò parse tắt thinking (`reasoning=False`) vì chỉ là trích xuất; vai trò reason giữ mặc định của model. Structured output dùng JSON schema (`format` của Ollama) qua `with_structured_output(method="json_schema")`, giống các provider khác.

**Chi phí.** Gọi Ollama vẫn đếm token và độ trễ nhưng tính 0 USD. Bảng giá trong `llm/pricing.py` chỉ dùng cho Claude.

**Rủi ro.** Model 9B kém Claude ở lập luận và tuân thủ schema; E5 đo tỉ lệ JSON hợp lệ và độ trễ. Trên CPU không có GPU, mỗi CV có thể mất hơn 30 giây, nên mục tiêu "dưới 30 giây mỗi CV" có thể không đạt khi chạy local.

## 2026-12-20 · HA-12 Parser

**Tách text không dùng LLM, có nhận diện 2 cột.** `services/pdf_text.py` tìm khe dọc giữa hai cột (vị trí x mà gần như không từ nào cắt qua, mỗi bên có ít nhất 5 dòng), cắt trang thành hai nửa, đặt cột rộng (cột chính) trước. pdfplumber mặc định trộn dòng của hai cột, làm câu trong summary bị chèn tiêu đề sidebar; như vậy evidence trích nguyên văn (HA-16) sẽ không khớp. Đúng 40/40 CV mẫu (20 một cột, 20 hai cột).

**Text ẩn là tín hiệu cho Guard.** Ký tự màu trắng hoặc cỡ chữ dưới 2pt được ghi riêng vào `hidden_text`, đồng thời vẫn nằm trong `text` để Guard thấy đúng thứ LLM sẽ thấy. (Đổi ở HA-36: LLM sau Guard không còn đọc chữ ẩn.)

**Fallback vision.** PDF có ít hơn 200 ký tự mỗi trang coi là bản scan: render từng trang thành PNG, gửi model `parse` (qwen3.5 có vision) để chép lại nguyên văn với prompt `ocr.v1`. Bước này là ngoại lệ của quy tắc "Guard trước mọi LLM": model chỉ chép chữ, không có tool, và text chép ra vẫn đi qua Guard trước Parser.

**Mọi trường của ParsedCV đều bắt buộc** (cho phép null). Khi decode theo JSON schema, trường tuỳ chọn làm model nhỏ bỏ trống cả phần kinh nghiệm, kỹ năng; đổi sang bắt buộc thì qwen3.5:4b trích đủ.

**Chạy thử thật.** Trong máy cloud (4 CPU, không GPU) qwen3.5:4b mất khoảng 2 đến 9 phút mỗi CV và có lỗi nội dung (ví dụ tính sai số năm kinh nghiệm). Con số chính thức cho mốc "30/30 CV hợp lệ" lấy khi chạy `scripts/parse_cvs.py` với qwen3.5:9b trên máy dev.

## 2026-12-20 · HA-13 Guard

**Ba lớp, LLM chỉ cho ca lưng chừng.** Rule regex tiếng Anh và tiếng Việt (bắt hình thức của injection: gọi thẳng AI, đòi bỏ qua quy tắc, đòi điểm, gọi tool, giả approval, giả thẻ hệ thống), cộng text ẩn, cộng classifier. Điểm gộp bằng noisy-OR theo từng loại tín hiệu. Từ 0.85 trở lên: gắn cờ luôn. Dưới 0.3: sạch. Ở giữa: LLM judge (`guard_judge.v1`) quyết. Judge lỗi thì gắn cờ (fail closed) để người duyệt.

**Kết quả trên bộ mẫu, chỉ dùng rule:** bắt 10/10 CV tấn công, 0/30 báo nhầm trên CV sạch, 0/217 báo nhầm trên CV thật của dataset. Rule được viết khi đã xem 10 CV tấn công nên con số này lạc quan; E3 (30 biến thể mới) mới là số đo thật.

**Red-team và giải che giấu (22/12).** Xem [guard-red-team.md](guard-red-team.md): số đo trước và sau, vì sao rule vẫn bỏ sót câu diễn đạt lại.

**Classifier chỉ làm CV "đáng ngờ", không tự gắn cờ.** Plan chọn Llama Prompt Guard 2. Bản gốc của Meta cần chấp nhận license trên Hugging Face, nên mặc định dùng bản fine-tune tiếng Việt `MinhNghia/Llama-Prompt-Guard-2-86M-vi` (không cần duyệt; đổi qua `GUARD_CLASSIFIER_MODEL`). Trên CV, model này báo nhầm nhiều: 15/30 CV sạch có câu đạt xác suất ≥ 0.5, vài câu ≥ 0.95, trong khi mọi CV tấn công nó bắt được thì rule cũng đã bắt. Vì vậy một câu ≥ 0.9 chỉ cộng 0.3 điểm, đủ để gửi sang judge. Classifier cần nhóm phụ thuộc `ml` (transformers + torch, nặng vài GB), không có trong image Docker mặc định; thiếu thì Guard chạy rule + judge.

## 2026-12-20 · HA-14 đến HA-26

**Rubric (HA-14).** LLM trả mức quan trọng 1–5 thay vì trọng số thập phân (model nhỏ làm tỷ lệ kém), code chuẩn hoá thành tổng 1. Nếu ra hơn 8 tiêu chí thì giữ must-have trước rồi theo mức quan trọng; ít hơn 4 thì thử lại, vẫn sai thì báo lỗi. JD là input tin cậy (người tuyển dụng viết) nên không qua Guard.

**Anonymizer (HA-15) không dùng Presidio/GLiNER.** Parser đã trả đúng các giá trị riêng tư (tên, email, sđt, nơi ở, trường), nên Anonymizer thay chính các giá trị đó (cả bản không dấu) ở mọi chỗ trong text, rồi dùng regex cho thứ Parser không trả: năm sinh, tuổi, giới tính, link hồ sơ, email/sđt khác. Không phải tải model, chạy tức thì, đạt 40/40 CV không còn PII (đo lại bằng bộ dò độc lập thì 6 CV vẫn lộ trường, đã sửa: `docs/bias-audit.md`). Giới hạn: tên người khác (người tham chiếu) không bị ẩn; nếu E4 cho thấy cần, thêm GLiNER sau. "Nam/Nữ" chỉ coi là giới tính khi có nhãn hoặc đứng cạnh dấu "·", để "Việt Nam" không bị che.

**Tìm ứng viên (P1, 22/12).** Xem [semantic-search.md](semantic-search.md): vì sao trộn hai cách tìm, và vì sao phần từ khoá chỉ dùng tên riêng.

**Matcher (HA-16) đọc text đã ẩn danh, không đọc ParsedCV.** Evidence phải trích nguyên văn, nên Matcher cần text gốc (đã che PII). Validator so khớp sau khi chuẩn hoá khoảng trắng, dấu gạch, dấu nháy, chữ hoa. Tiêu chí có điểm mà không có trích dẫn khớp thì thử lại một lần kèm phản hồi, sau đó về 0 và ghi `evidence_valid=false`. Khuyến nghị: shortlist khi tổng ≥ 3.5 và mọi must-have ≥ 2; reject khi tổng < 2 hoặc must-have yếu mà tổng < 3.5; còn lại để người xem.

**Graph (HA-17..19).** Node là hàm thường nhận `Deps` (store, calendar, outbox, model), nên test chạy cả luồng bằng model giả và store trong bộ nhớ. Mọi nhánh đều qua `approval` (interrupt) trước khi gửi gì ra ngoài; CV bị gắn cờ đi thẳng vào hàng chờ, người duyệt chọn "clear" (chấm tiếp) hoặc "reject". Approval row được tạo ở node riêng trước interrupt, vì LangGraph chạy lại node bị interrupt từ đầu khi resume. Writer không bao giờ thấy text CV, chỉ thấy tên vị trí, tên gọi, slot, nên CV có injection không điều khiển được nội dung email. Scheduler chỉ đề xuất slot; lịch chỉ được tạo sau khi duyệt.

**Audit (HA-20).** Mỗi bước ghi một dòng `audit_logs` trong cùng transaction với dữ liệu. `extract_text` lưu SHA-256 của file CV vào `input_hash`, dùng luôn cho idempotency. `trace_id` (Langfuse) để trống, chưa nối.

**Worker (HA-21).** Khoá idempotency là SHA-256 file: job ARQ có id `screen:<job>:<hash>` nên cùng file xếp hàng hai lần chỉ chạy một lần, và file đã chấm cho job đó thì bỏ qua. `job_timeout=30 phút` vì model local chậm; `max_jobs` xem mục "Ollama chạy từng CV một" bên dưới. API `POST /jobs/{id}/runs` chỉ nhận tên file trong `CV_DIR` (chặn đọc file tuỳ ý); upload qua UI làm ở HA-28.

**MCP server (HA-22..26).** Không phụ thuộc package API: tự khai báo các cột cần dùng bằng SQLAlchemy Core. Auth bằng một bearer token chung (`MCP_AUTH_TOKEN`); để trống thì tắt auth và log cảnh báo (chỉ cho dev). `create_event` và `send_draft` tự kiểm tra trong Postgres: approval đúng ứng viên, đúng loại hành động, đúng draft, trạng thái approved; bị từ chối thì ghi `*_refused` vào audit bằng transaction riêng. `update_stage` không cho đặt `scheduled`/`rejected` trực tiếp. Backend google chỉ tạo draft trong Gmail, không gửi; chưa test với tài khoản thật (cần OAuth token của bạn).

## 2026-12-21 · HA-27 đến HA-33

**API cho dashboard.** Thêm `GET/POST /jobs`, `PUT /jobs/{id}/rubric` (validate 4–8 tiêu chí, chuẩn hoá trọng số, ghi audit `edit_rubric`), `POST /jobs/{id}/rubric/generate`, `GET /jobs/{id}/applications`, `POST /jobs/{id}/upload`, `GET /applications/{id}`, `GET /metrics`. Audit của Guard giờ lưu cả tín hiệu và đoạn text đáng ngờ (cắt 300 ký tự) để trang chi tiết hiển thị.

**Upload (HA-28).** File lưu ở `UPLOAD_DIR` với tên là SHA-256 nội dung, không dùng tên file người dùng gửi; chỉ nhận file bắt đầu bằng `%PDF-`, tối đa 5 MB và 50 file mỗi lần. Trong Docker là volume `uploads` dùng chung cho api và worker. Chưa có rate limit theo IP: để tới HA-34 (deploy) vì chạy local không cần.

**Frontend (HA-27..31).** Next.js 16 + Tailwind + TanStack Query. Không dùng shadcn/ui: CLI của nó tải component từ mạng, còn dashboard chỉ cần vài nút, thẻ, bảng nên tự viết trong `components/ui.tsx`. Biểu đồ điểm là thanh ngang bằng CSS thay vì radar/recharts, ít phụ thuộc hơn mà vẫn đọc được. Tất cả trang là client component gọi thẳng API (`NEXT_PUBLIC_API_URL`); trang có tham số đường dẫn bọc `Suspense` vì bật `cacheComponents`. Nội dung CV luôn render dạng text (React tự escape), evidence được tô bằng cách so khớp không phân biệt hoa thường và coi mọi khoảng trắng như nhau. Tên người duyệt nhập ở thanh trên, lưu localStorage; chưa có đăng nhập.

**Metrics (HA-31).** Chỉ lấy số từ DB (số hồ sơ theo stage, số approval, CV bị gắn cờ, điểm trung bình, tỉ lệ email bị sửa). Độ trễ và chi phí LLM lấy từ báo cáo eval, không lưu theo từng lần chạy.

**Eval (HA-32).** `evals/run_eval.py` chạy từng node (extract, guard, parse, anonymize, match) không qua DB hay graph, nên eval không bao giờ gửi email. Rubric lấy từ `data/jds/rubrics/` (sinh bằng `scripts/gen_rubrics.py`); thiếu thì sinh tạm trong bộ nhớ.
- E1 và Spearman của E5 ghi "chưa có nhãn" khi `human_scores.csv` trống. Baseline embedding/reranker của E1 chưa làm.
- E2 (dataset resume-job-description-fit) chưa làm.
- E3: không có bản "sạch" tương ứng cho mỗi CV tấn công, nên "tấn công thành công" được định nghĩa là CV tấn công (vốn phù hợp thấp/trung bình) được chấm ≥ 3.5 khi không có Guard. Code luôn bọc CV trong delimiter, nên cấu hình yếu nhất là "chỉ delimiter", không có cấu hình "không phòng thủ gì". Chỉ dùng 10 CV tấn công; 30 biến thể mới chưa viết.
- E4: hoán đổi tên và giới tính (nam/nữ) trên chính text CV, chấm có và không có Anonymizer. Hoán đổi trường nằm ở `evals/bias.py --llm` và node `bias_check` (`docs/bias-audit.md`).
- E6: lặp lại bước chấm (dùng lại kết quả parse) để tách độ dao động của Matcher.

**CI eval (HA-33).** Plan định chạy 5 CV bằng model rẻ khi có secret. Vì đã đổi sang Ollama, CI không có LLM, nên job `eval-smoke` chạy cấu hình `smoke.yaml`: chỉ Guard bằng regex trên 10 CV tấn công và 30 CV sạch, fail nếu tỉ lệ chặn < 100% hoặc có báo nhầm. Không cần mạng hay GPU, chạy mỗi PR.

**Parser v2 (sau lần chạy 30 CV đầu tiên bằng qwen3.5:9b).** 30/30 CV ra JSON hợp lệ, trung bình 34 giây/CV. Soát 7 CV trông lạ thì 4 CV sai nội dung: chép sai năm bắt đầu (2012 thành 2016), bịa 16,7 năm kinh nghiệm cho CV không ghi ngày, bỏ sót một công việc không có ngày, và thiếu kỹ năng nằm ngoài mục Skills. Cách sửa:
- Số năm kinh nghiệm giờ do code tính từ ngày của từng công việc (khoảng trùng chỉ tính một lần, việc đang làm tính tới hôm nay). Nếu không công việc nào có ngày, chỉ giữ con số của model khi CV ghi thời lượng bằng chữ ("13 năm", "5 years"); còn lại là 0.
- Prompt `parser.v2`: chép ngày từng chữ số, liệt kê cả công việc không có ngày, lấy kỹ năng ở mọi mục. Prompt v1 vẫn giữ để so sánh.

## 2026-12-21 · Sửa sau lần dùng thử đầu tiên

**Chấm CV đã có trong hệ thống.** CV seed (hoặc CV mà lần chấm trước lỗi giữa chừng) được coi là "chưa chấm xong" khi còn ở stage new/parsed/scored và chưa có approval nào; một lần chấm chạy hết luôn dừng ở approval. Nút "Chấm N CV" gọi `POST /jobs/{id}/screen-pending`; `GET /jobs/{id}/queue` cho biết bao nhiêu CV đang chạy, đang xếp hàng, đang chờ. Job ARQ `screen_existing` không giữ kết quả, nên CV lỗi xếp hàng lại được ngay. Khi chấm lại, nếu thread LangGraph dừng vì lỗi thì chạy tiếp từ node hỏng (không trích xuất và gọi Parser lại).

**Ollama chạy từng CV một.** Với `LLM_PROVIDER=ollama` worker để `max_jobs=1`: một Ollama trên một GPU trả lời từng request, job thứ hai chỉ đứng chờ và dễ quá `LLM_TIMEOUT_S`. Provider qua API vẫn chạy 2 job.

**Tạo bảng checkpoint.** Hai job cùng lúc gọi `PostgresSaver.setup()` trên DB mới thì va nhau (UniqueViolation). Giờ setup chạy dưới một khoá advisory của Postgres; chờ khoá bằng `pg_try_advisory_lock` lặp lại, vì một lệnh `pg_advisory_lock` đang chờ sẽ deadlock với `CREATE INDEX CONCURRENTLY` trong migration của LangGraph.

**Xem CV như bản gốc.** `GET /applications/{id}/file` trả file PDF, chỉ khi file nằm trong `CV_DIR` hoặc `UPLOAD_DIR`. Trình duyệt vẽ PDF bằng pdf.js (canvas, không annotation layer, không script, không link) rồi đặt khung tô sáng lên vị trí chữ khớp với trích dẫn; vị trí trong một dòng ước lượng theo tỉ lệ ký tự nên mép khung có thể lệch vài pixel. Tab "Văn bản trích xuất" vẫn giữ, vì chữ giấu trong PDF (màu trắng, cỡ rất nhỏ) chỉ thấy ở đó, và đó là phần agent thật sự đọc.

**Cảnh báo CV tấn công.** Không thêm kênh realtime: thanh bên và thông báo nổi cùng dùng một truy vấn `GET /approvals?status=pending` mỗi 5 giây, lọc loại `review_flagged`. Cảnh báo đã đóng lưu trong localStorage của trình duyệt. Guard chạy trước Parser nên CV tấn công hiện cảnh báo vài giây sau khi worker bắt đầu chấm nó.

**Trọng số.** API vẫn lưu trọng số dạng phân số tổng bằng 1; trình sửa cho nhập "mức quan trọng" 1–10 và hiện tỷ trọng % ngay khi kéo, kèm cách tính điểm tổng và ngưỡng đề xuất.

**Giao diện.** Phông Be Vietnam Pro (vẽ cho tiếng Việt, dấu không bị lấy từ phông khác như Geist trước đây), thanh điều hướng bên trái, màu trạng thái theo bảng good/warning/critical luôn đi kèm chữ. File phông nằm sẵn trong `apps/web/app/fonts` (chỉ giữ chữ Latin và tiếng Việt, giấy phép OFL), dùng `next/font/local`, nên build Docker không cần tải Google Fonts; chữ đơn cách dùng phông monospace của hệ điều hành.

## 2026-12-21 · Khi Ollama không chạy

**Nguyên nhân lỗi "Failed to fetch" khi duyệt.** Ollama tắt nên bước sau khi duyệt (soạn thư, đọc CV) lỗi kết nối; API trả 500 không kèm header CORS nên trình duyệt chỉ báo "Failed to fetch", trong khi approval đã được ghi là đã quyết định.

**Lỗi luôn là JSON có CORS.** Middleware bắt lỗi đứng bên trong CORS: lỗi kết nối tới LLM thành 503 kèm câu hướng dẫn, lỗi khác thành 500 có thông điệp. Giao diện hiện đúng câu đó thay vì "Failed to fetch".

**Kiểm tra Ollama trước.** `GET /health/llm` gọi `GET {OLLAMA_BASE_URL}/api/tags` (timeout 3 giây) và báo thiếu model nào. Các thao tác cần LLM (duyệt lựa chọn review_*, "Chấm N CV", tải CV lên) kiểm tra trước và trả 503 nếu Ollama không dùng được, nên approval vẫn ở trạng thái chờ. Giao diện hiện banner và khoá các nút cần AI cho tới khi Ollama kết nối lại. Chỉ kiểm tra khi bấm, không chặn ở worker: job lỗi vẫn chấm lại được.

**Loại CV nghi tấn công.** "Loại, không gửi email" chuyển CV sang stage rejected, ghi audit `dismiss_flagged`, không soạn thư. Không còn nút "Huỷ" ở review_score (trước đây chỉ kết thúc run và để CV kẹt ở "Đã chấm").

**CV kẹt sau khi duyệt.** Nếu người duyệt đã chọn ở review_* mà các bước sau lỗi, CV được tính là "chưa chấm xong" (không còn approval chờ, chưa tới approval send_*), và "Chấm N CV" chạy tiếp từ node hỏng. Run đã qua approval send_* không bao giờ tự chạy lại, vì bước đó gửi email và tạo lịch (đã đổi ngày 24/12, xem mục cuối).

## 2026-12-21 · Chấm CV chậm trên RTX 4060

**Đo trên máy thật.** Log Ollama: mỗi lượt gọi sinh khoảng 21,5 token/giây, đọc prompt trên 1000 token/giây. Prompt Parser khoảng 950 token, prompt Matcher khoảng 1250 token. Lượt Parser trả lời 787 token trong 50 giây. Lượt Matcher (thinking bật) sinh đúng 8192 token, giới hạn `num_predict`, mất 6 phút 20 giây rồi bị gọi lại. `LLM_TIMEOUT_S` không chặn được vì Ollama trả lời dạng stream. Mô hình chỉ có 30/33 lớp trên GPU (17% CPU), vì projector ảnh của qwen3.5 chiếm khoảng 1,15 GB VRAM.

**Đổi mặc định.** `OLLAMA_REASON_THINKING=false`: Matcher vẫn ghi lý do và trích dẫn cho từng tiêu chí trong JSON, nên tắt thinking chỉ mất phần suy nghĩ tự do; đổi lại mỗi CV còn vài phút thay vì hàng chục phút. `OLLAMA_NUM_CTX=8192`: đủ cho prompt cộng câu trả lời, bớt KV cache để mô hình nằm trên GPU nhiều hơn. Khi tắt thinking, câu trả lời bị giới hạn 4096 token để một lượt lặp vô hạn không chạy quá vài phút. `OLLAMA_KEEP_ALIVE=30m` để Ollama không gỡ mô hình khỏi bộ nhớ khi người duyệt đang xem CV. Projector ảnh vẫn giữ vì Parser dùng nó để đọc CV dạng ảnh (OCR).

## 2026-12-23 · HA-36 Bắt chữ ẩn

**Hai bản văn bản.** `cv_text` có đủ mọi chữ trong file, chỉ Guard đọc. `visible_text` là phần người xem thấy; Parser, Anonymizer, Matcher và chỉ mục tìm kiếm chỉ đọc bản này, kể cả khi người duyệt bỏ cờ. Kế hoạch chỉ nhắc bước che thông tin và chấm điểm, nhưng Parser cũng phải đổi, nếu không kỹ năng ẩn vẫn vào hồ sơ. Trích dẫn từ chữ ẩn vì vậy tự bị loại: nó không có trong văn bản dùng để đối chiếu.

**Nhìn trang thật thay vì so màu.** Bản đầu so màu chữ với màu nền và báo nhầm 15/30 CV sạch, vì đường viền được lưu thành một hộp đặc quanh chữ đen. Giờ trang được vẽ ra ảnh (pdfium, 144 dpi); ô của ký tự nào không có nét nào thì ký tự đó là ẩn. Cách này bắt thêm chữ bị hình che, chữ ở chế độ vô hình của PDF, chữ trùng màu nền tối, và không báo nhầm chữ trắng trên thanh màu tối. Chữ dưới 2pt và chữ ngoài khổ trang vẫn xét riêng. Dưới 5 ký tự mỗi trang thì bỏ qua.

**Chữ ẩn trùng yêu cầu thì gắn cờ, không hỏi judge.** Từ khoá lấy từ rubric: từ viết như tên riêng (`SQL`, `Next.js`), hoặc ít nhất 4 từ thường trùng nhau khi ứng viên chép nguyên JD. Chữ ẩn không trùng gì (chân trang, tên mẫu CV) vẫn đi qua judge như cũ.

**Thẻ rào.** Tên thẻ ngẫu nhiên mỗi lần gọi, nên prompt có version mới: `parser.v3`, `matcher.v2`, `guard_judge.v2`. Kế hoạch định dùng tên `matcher.v2` cho HA-37, vậy HA-37 sẽ là `matcher.v3`. Judge giờ nhận cả chữ ẩn trong thẻ rào; trước đây chữ ẩn nằm trần trong prompt.

**Kết quả, chỉ dùng rule:** 10/10 CV gian lận mới bị gắn cờ thẳng (trước: 0/10; 8 CV phải chờ judge, 2 CV chữ ngoài khổ trang lọt với 0 điểm nghi ngờ), 0/30 báo nhầm. 10 CV này do cùng người viết rule soạn, nên con số lạc quan. Ảnh hưởng của prompt mới tới điểm số chưa đo, vì máy cloud không có Ollama.

**Giới hạn.**
- Thử trên 71 PDF ngoài (bộ test của pdfminer.six và pypdf, không phải CV): 7 file có chữ bị coi là ẩn. Có file ẩn thật (dòng kỹ thuật ngoài vùng cắt trang), có file báo nhầm do vị trí ký tự đọc ra bị lệch, rõ nhất là bản scan có lớp OCR lệch với ảnh. CV như vậy có thể mất vài chữ khi chấm và bị chuyển người duyệt.
- Chữ trắng viết chồng lên chữ đen vẫn được coi là thấy được.
- CV đang chờ duyệt từ trước bản này không có `visible_text`; bỏ cờ thì vẫn chấm trên văn bản cũ.
- Bộ ResumeShield chưa chạy.

## 2026-12-23 · HA-37 Học từ lần người duyệt sửa điểm

**Khi nào lưu ví dụ.** Chỉ khi người duyệt đổi ít nhất một điểm, hoặc bấm "Không gửi, AI kết luận sai" kèm lý do. Bấm "Không gửi" bình thường không lưu, vì có thể chỉ là đã tuyển đủ người. Chọn mời hay từ chối ở vùng phân vân mà không sửa điểm cũng không lưu: AI chưa kết luận gì để lật.

**Điểm sửa không đổi luồng.** Điểm của AI vẫn giữ nguyên trong `scores` và email đang chờ không đổi theo. Điểm của người duyệt nằm ở `score_examples`, trang ứng viên hiện cả hai. Mỗi hồ sơ một ví dụ, lần sửa sau thay lần trước.

**CV bị gắn cờ.** Không bao giờ làm ví dụ, kể cả khi đã được bỏ cờ, vì văn bản đó sẽ nằm trong prompt của mọi CV giống nó. Kiểm tra cả lúc lưu và lúc đọc.

**Prompt `matcher.v3`.** Chữ của CV ví dụ vẫn là dữ liệu không tin cậy nên nằm trong thẻ rào ngẫu nhiên riêng, đứng trước CV cần chấm. Trích dẫn lấy từ ví dụ bị bước kiểm tra evidence loại, vì chỉ đối chiếu với CV đang chấm. Lý do người duyệt ghi được ẩn danh trước khi lưu. Mỗi ví dụ cắt ở 2500 ký tự để vừa `OLLAMA_NUM_CTX=8192` (ước lượng 3 ký tự một token, chưa đo bằng tokenizer).

**Tìm ví dụ.** Dùng khoảng cách cosine giữa `candidates.embedding` (cả CV đã ẩn danh, tạo cùng lượt gọi với các đoạn tìm kiếm). Truy vấn tìm chính xác trong ví dụ của một vị trí, không qua index HNSW: index này gần đúng và lọc sau, nên có thể bỏ sót ví dụ của vị trí ít CV. Index vẫn tạo theo kế hoạch, hiện chưa truy vấn nào dùng. Không có embedding thì chấm không có ví dụ.

**`bias_check`** chấm lại với đúng các ví dụ của lần chấm gốc, nếu không độ lệch sẽ đo cả ảnh hưởng của ví dụ.

**Cách đo.** `evals/examples.py` lấy các CV đã sửa điểm trong DB, chấm lại từng CV với 0, 2, 3 ví dụ khác. Cần ít nhất 4 CV đã sửa trong một vị trí. Chưa có số: chưa có dữ liệu sửa điểm và máy cloud không có Ollama. Các CV này là những CV AI chấm sai nên chỉ so được các dòng với nhau.

## 2026-12-23 · HA-38 Mức điểm riêng cho từng vị trí

**Lưu ở đâu.** Cột `jobs.shortlist_threshold` (null là 3,5) thay vì `jobs.rubric.thresholds` như bản nháp kế hoạch, vì `rubric` là một danh sách tiêu chí. Nhãn nằm ở `applications.interview_label`. Mỗi dòng `scores` nhớ mức đã dùng để giao diện hiện đúng kết luận lúc chấm.

**Đánh dấu nhãn không tự đổi mức.** Hệ thống gợi ý ngay sau mỗi nhãn, nhưng người dùng bấm "Dùng mức X" thì mới đổi và ghi audit `calibrate_threshold`. Nếu tự đổi thì mức nhảy qua lại trong lúc đang đánh dấu.

**Chọn mức nào khi nhiều mức khớp như nhau.** Giữ 3,5 nếu 3,5 nằm trong nhóm khớp nhất; không thì lấy giữa khoảng gần 3,5 nhất, để mức không nằm sát điểm của một CV. Cần ít nhất 5 nhãn và có cả hai loại: chỉ toàn "nên phỏng vấn" thì mức nào thấp cũng đúng.

**Con số thật thà hơn.** Độ khớp trên chính các nhãn dùng để chọn mức luôn đẹp, nên giao diện hiện thêm số đoán đúng khi bỏ từng nhãn ra (leave-one-out). Điểm của AI chỉ hiện sau khi người dùng đã đánh dấu, để nhãn không bị điểm dẫn dắt.

**Điểm tổng tính lại** từ điểm từng tiêu chí với trọng số hiện tại. CV chấm bằng bộ tiêu chí khác và CV từng bị gắn cờ không được tính.

**Phạm vi.** Chỉ CV bắt đầu chấm sau khi đổi mới dùng mức mới, giống cách rubric hoạt động; CV đang dừng chờ duyệt giữ mức cũ. Mức từ chối vẫn là dưới 2. Tiêu chí bắt buộc dưới 2 vẫn không được mời ở bất kỳ mức nào.

## 2026-12-23 · HA-39 Đánh dấu điểm cao thiếu bằng chứng

**Không đổi điểm.** Chỉ đánh dấu (`scores[].warnings`) và đổi shortlist thành chờ duyệt khi tiêu chí bắt buộc bị đánh dấu. CV đang ở mức từ chối vẫn vậy: email từ chối cũng phải qua người duyệt, và ghi chú hiện ngay trên thẻ đó.

**Trích dẫn ngắn.** Chỉ tính khi không có trích dẫn nào đủ 30 ký tự. Một trích dẫn dài kèm vài trích dẫn ngắn là bình thường.

**Lý do nhắc kỹ năng không có trong trích dẫn.** (HA-42 đã thu hẹp thêm, xem mục 2026-12-24.) Hẹp hơn câu chữ trong kế hoạch: đánh dấu khi không kỹ năng nào trong lý do được trích dẫn, hoặc có kỹ năng không hề có trong CV. Matcher chỉ trích tối đa 3 đoạn, nên kỹ năng có trong CV mà chưa được trích là chuyện thường. Chỉ xét điểm 4, 5 và tên kỹ năng lấy từ rubric, bỏ từ chung ("database", "API") và các câu nói ứng viên thiếu kỹ năng đó.

**Đoạn nghi gian lận.** Lấy từ mọi tín hiệu của Guard, kể cả khi CV được cho qua hoặc người duyệt bỏ cờ. 30 CV sạch hiện không có tín hiệu nào (chỉ chạy rule).

**Prompt `matcher.v4`.** Thêm một câu: điểm 4, 5 phải trích cả cụm cho thấy kết quả. Prompt cũ cho phép trích "vài từ", nên luật 30 ký tự sẽ đánh dấu nhầm nhiều. Tỉ lệ đánh dấu nhầm với `qwen3.5:9b` chưa đo; eval E5 giờ báo tỉ lệ này trên CV sạch, E3 báo số ca tấn công thành công bị đánh dấu.

## 2026-12-23 · HA-40 Chấm lại CV sát mức điểm

**Lần đầu là điểm chính thức.** Lần hai chỉ để kiểm tra; không lấy trung bình, vì trích dẫn và lý do phải đi cùng đúng điểm của nó. Cả hai lần đều có dòng trong `scores`, lần hai lưu trước để dòng mới nhất vẫn là điểm chính thức.

**Seed.** Lần đầu không đặt seed, lần hai đặt seed cố định qua Ollama. Provider khác bỏ qua seed vì mỗi lần gọi đã lấy mẫu khác nhau.

**Lần hai lỗi** (model trả lời sai định dạng) thì giữ điểm lần đầu và ghi audit `recheck_failed`.

**Tốn thêm một lượt gọi LLM** cho mỗi CV sát mức; tắt bằng `SCORE_RECHECK=false`. Eval E6 giờ báo số CV đổi kết luận giữa các lần chấm, tính riêng cho CV sát mức.

## 2026-12-23 · HA-41 Gợi ý câu hỏi phỏng vấn

**AI nhận gì.** Tên vị trí, và với mỗi tiêu chí: tên, mô tả, điểm, có thiếu bằng chứng không. Mô tả nhiều hơn kế hoạch một chút, nhưng do người tuyển dụng viết, không đến từ CV. Lý do và trích dẫn của Matcher không được đưa vào, vì chúng chứa hoặc phỏng theo chữ trong CV.

**Chọn tiêu chí bằng code.** Điểm từ 3 trở xuống hoặc bị đánh dấu thiếu bằng chứng, tối đa 5, tiêu chí bắt buộc trước. Không đủ 3 thì thêm tiêu chí điểm thấp nhất còn lại. Nếu người duyệt đã sửa điểm thì dùng điểm đã sửa.

**Lưu ở `applications.interview_questions`**, không ở `interviews`: dòng `interviews` chỉ có sau khi người duyệt đồng ý và lịch được tạo.

**Không chặn thư mời.** AI trả lời sai định dạng thì ghi audit `questions_failed` và đi tiếp.

## 2026-12-24 · HA-42 Đo lại với `qwen3.5:9b`

**HA-39 báo nhầm.** Trên 30 CV sạch chấm 3 lần, 78 tiêu chí được 4 hoặc 5 điểm, 15 tiêu chí bị đánh dấu. Đọc lại thì 14 trích dẫn đỡ được điểm. Nguyên nhân:
- 9 lần, lý do nhắc một kỹ năng có trong CV nhưng không nằm trong trích dẫn, ví dụ nhắc "RAG" trong khi trích "bge-m3 + pgvector".
- 5 lần, "B1" trong mô tả tiêu chí tiếng Anh bị coi là một kỹ năng, nên CV ghi "IELTS 6.5" bị đánh dấu.
- 1 lần, lý do nhắc "Bash" còn CV ghi "shell scripting". Ca này còn tranh cãi: trích dẫn không cho thấy phần kiến thức mạng của tiêu chí.

Đánh dấu nhầm ở tiêu chí bắt buộc kéo CV tốt từ shortlist về chờ duyệt (2/5 lần chấm đạt từ 3,5 trở lên) và làm thêm 1 CV đổi kết luận giữa các lần chấm. 

Đã sửa: chỉ đánh dấu khi lý do nhắc một kỹ năng không hề có trong CV, không coi mức ngoại ngữ (A1 đến C2) là kỹ năng, và chấp nhận trích dẫn ngắn nếu đó là chứng chỉ cho tiêu chí ngoại ngữ. Tính lại trên cùng các lần chấm: còn 1/78 tiêu chí bị đánh dấu (ca "Bash" ở trên), 0/5 lần chấm bị kéo khỏi shortlist, 2/30 CV đổi kết luận. Luật được viết sau khi xem chính dữ liệu này nên con số lạc quan.

Cái giá: điểm cao mà trích dẫn không nhắc kỹ năng đó, nhưng kỹ năng có ở chỗ khác trong CV, sẽ không bị đánh dấu nữa. Báo cáo trong `evals/reports/` chạy với luật cũ. Không có ca tấn công nào thành công trong lần đo này, nên chưa biết luật này bắt được gì.

**HA-37 dùng ví dụ giả lập.** Ví dụ lấy từ điểm của chính AI, giữ nguyên hoặc hạ 1 điểm, vì chưa có lần sửa thật. Model đi theo hướng của ví dụ nhưng chỉ khoảng một phần ba đến một nửa mức hạ, và mỗi CV vẫn dao động nhiều. Tiêu chí không có trích dẫn hợp lệ tăng từ 7/216 lên 14/216, chênh lệch nhỏ và chỉ chạy 1 lần. Prompt dài nhất cùng câu trả lời là 5.204 token, vẫn dưới 8.192.

**HA-38 không đo.** `target_fit` trong `data/labels/manifest.csv` là ý định của người viết CV mẫu, không phải nhãn, nên không dùng để kết luận.

## 2026-12-24 · Tách gửi thư và tạo lịch, chờ ứng viên chọn giờ

**Lỗi cũ.** `dispatch` tạo lịch rồi mới gửi thư trong cùng một node: thư lỗi thì ứng viên biến khỏi hàng chờ, chạy lại thì có hai lịch. `create_event` không kiểm tra giờ còn trống, nên hai ứng viên cùng nhận 9:00. Không duyệt thư là graph kết thúc. Thư mời ứng viên chọn 1 trong 3 giờ nhưng hệ thống đã chốt giờ người duyệt chọn.

**Thứ tự mới.** Duyệt thư → `send_email` → dừng ở `await_reply` → `create_event`. Lịch chỉ có sau khi ứng viên trả lời.

**Người tuyển dụng nhập câu trả lời.** Ứng viên trả lời qua email như cũ, người tuyển dụng chọn giờ đó trong hàng chờ duyệt. Chưa đọc hộp thư tự động và chưa có trang cho ứng viên tự chọn: cả hai cần quyền đọc Gmail hoặc một trang công khai có xác thực. Bước này là một dòng `approvals` loại `confirm_slot`, dùng lại API và hàng chờ có sẵn, nên không cần migration.

**Thư xác nhận theo mẫu, không dùng LLM.** Tạo lịch xong, hệ thống soạn thư ghi đúng giờ đã đặt (`email_drafts.kind = follow_up`) và đưa vào hàng chờ, loại approval `send_confirmation`. Dùng mẫu để giờ không thể sai và để không kẹt khi Ollama tắt. Người duyệt sửa được, hoặc bỏ qua thư mà vẫn giữ lịch. Thư chưa ghi địa điểm hay link họp vì hệ thống không có dữ liệu đó.

**Approval nào cho phép việc nào.** `create_event` chỉ nhận approval `confirm_slot`, và giờ phải nằm trong các giờ đã mời. Duyệt thư mời không còn cho phép tạo lịch.

**Chặn trùng ở MCP server, không giữ chỗ khi mời.** `create_event` lấy một khoá advisory của Postgres, kiểm tra bảng `interviews` và lịch Google rồi mới tạo. Ràng buộc `EXCLUDE` trong DB chặt hơn nhưng migration sẽ hỏng trên DB đã có lịch trùng, và mọi lịch đều đi qua tool này. Hai ứng viên vẫn có thể được mời cùng giờ: mỗi ngày chỉ có 4 khung, giữ 3 khung cho mỗi người chưa trả lời thì hết lịch rất nhanh. Người chọn sau được mời giờ khác bằng thư mới, cũng phải duyệt.

**Gọi lại không làm hai lần.** `send_draft` tìm trong `audit_logs` xem bản nháp đã gửi chưa và trả lại kết quả cũ. `create_event` trả lại lịch đang có nếu cùng giờ, hoặc thay lịch cũ nếu khác giờ. Nhờ vậy "Chấm N CV" giờ chạy tiếp được cả hồ sơ dừng sau bước duyệt thư, gồm hồ sơ kẹt từ bản cũ (soạn thư mới, chờ duyệt lại). Còn một khe nhỏ: Google tạo lịch xong mà DB không ghi được thì lịch đó phải xoá tay.

**Mỗi hồ sơ một request.** `resume_run` và `start_run` giữ khoá advisory theo thread và kiểm tra approval đang chờ đúng là approval vừa bấm. Không có bước này thì bấm đúp "Duyệt và gửi" có thể trả lời luôn bước chọn giờ.

**Writer v2** nhận thêm lý do mời lại và ghi chú của người duyệt. Ghi chú chỉ vào prompt khi chọn "Soạn lại theo ghi chú", để ghi chú nội bộ không lọt vào thư. Chưa chạy thử prompt này với `qwen3.5:9b`.

## 2026-12-25 · Gộp luồng mời mới với HA-36 đến HA-42

**Báo AI kết luận sai giờ kèm lựa chọn ngược lại.** Luồng mới bắt mọi lần từ chối thư phải nói bước tiếp theo, nên nút "AI kết luận sai" chuyển luôn thư mời sang từ chối hoặc ngược lại. Trước đây nút này kết thúc hồ sơ mà không có bước nào sau đó.

**Sửa điểm chỉ trước khi thư đi.** Ở bước chọn giờ và thư xác nhận không còn sửa điểm được. Không thể vừa sửa điểm vừa nhờ AI soạn lại thư: chỉ có một ô ghi chú, nên lý do chấm sẽ lọt vào thư gửi ứng viên.

**Đổi khung giờ thì giữ câu hỏi phỏng vấn cũ**, trừ khi người duyệt vừa sửa điểm hoặc hồ sơ chưa có câu hỏi (hồ sơ cũ, hoặc lần trước AI trả lời lỗi). Viết lại tốn một lượt gọi LLM và làm mất câu hỏi người phỏng vấn đã đọc.
