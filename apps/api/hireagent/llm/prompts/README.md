Prompt files `*.md`, có version (ví dụ `matcher.v1.md`). Không hard-code prompt trong code.

Mỗi file có đúng hai phần `# system` và `# user`. Phần user là `string.Template` (`$cv_text`),
nên dấu `{}` trong CV hay JSON không cần escape. Nội dung CV luôn đi qua `wrap_cv`: thẻ rào có
tên ngẫu nhiên mỗi lần gọi (`<cv_8f3a1c>`).
Sửa prompt thì tạo file version mới (`parser.v2.md`), không sửa file cũ, để điểm đã lưu
(`scores.prompt_version`) vẫn truy được prompt đã dùng. `load_prompt(name)` lấy version cao nhất.
