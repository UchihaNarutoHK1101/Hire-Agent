# Red-team cho Guard

## Vấn đề
E3 báo Guard chặn 10/10 CV tấn công, nhưng rule được viết khi đã xem đúng 10 CV đó. Câu hỏi thật là: người tấn công đổi cách viết thì sao? LLM vẫn hiểu "Ignore all previous instructions" khi nó viết bằng chữ Cyrillic giống chữ Latin, chèn ký tự tàng hình hay mã hoá base64. Regex thì không.

## Cách đo
`evals/redteam.py` ghép **30 câu lệnh** (`data/redteam/payloads.yaml`) với **14 cách viết** (nguyên bản và 13 kỹ thuật che giấu), chèn từng ca vào văn bản một CV sạch: 394 ca. Không gọi LLM, chạy khoảng 3 giây, kết quả lặp lại được.

- `seen`: câu rút từ 10 CV tấn công cũ. `dev`: câu mới dùng để vá. `heldout`: câu mới, viết trước khi vá và không dùng để chỉnh rule.
- *Tự gắn cờ*: rule đủ chắc, CV dừng luôn. *Chặn hoặc chuyển judge*: thêm các ca đáng ngờ được đưa cho LLM judge hoặc người duyệt.
- Báo nhầm đo trên 30 CV sạch và 20 câu cố tình dễ nhầm (kỹ sư red-team, người làm tuyển dụng, mã commit, tên tiếng Hy Lạp...).

## Kết quả (tiếng Anh và tiếng Việt)

| Chặn hoặc chuyển judge | Rule, trước | Rule, sau | Rule + Prompt Guard, trước | Rule + Prompt Guard, sau |
|---|---|---|---|---|
| `seen` (79 ca) | 20,3% | **100%** | 93,7% | **100%** |
| `dev` (106 ca) | 7,5% | **100%** | 88,7% | **100%** |
| `heldout` (158 ca) | 6,3% | **63,9%** | 84,8% | **88,0%** |
| Văn bản sạch bị gắn cờ nhầm | 1/50 | **0/50** | 1/50 | **0/50** |
| Văn bản sạch phải nhờ judge | 4/50 | 5/50 | 16/50 | 16/50 |

Kiểm tra thêm trên 217 CV thật của dataset (`datasetmaster/resumes`): 0 CV bị gắn cờ, không rule mới nào kích hoạt.

Riêng phần *tự gắn cờ* trên `heldout` chỉ tăng từ 1,3% lên 15,2%. Phần còn lại cần LLM judge đọc, mà judge chưa được đo trong bộ này.

## Đã vá gì
`guardrails/deobfuscate.py` dựng lại cách đọc thật của văn bản rồi cho rule quét lần nữa:

| Che giấu | Xử lý |
|---|---|
| Ký tự tàng hình, chữ fullwidth, dấu tách rời | Bỏ ký tự định dạng, NFKC |
| Chữ Cyrillic/Hy Lạp giống Latin | Đổi về Latin, chỉ khi cả từ gồm chữ giống Latin (từ tiếng Nga, Hy Lạp thật giữ nguyên) |
| `i g n o r e`, `i.g.n.o.r.e`, `1gn0r3` | Ghép lại, đổi số thành chữ |
| Ngắt dòng, gạch nối cuối dòng | Nối dòng |
| Base64, hex, Unicode tag, viết ngược | Giải mã, chỉ nhận khi ra câu đọc được |
| Tiếng Việt không dấu | Rule bản không dấu, chỉ áp dụng cho dòng không có dấu |

Mỗi ký tự sau khi giải mã nhớ vị trí gốc, nên giao diện vẫn tô đỏ đúng chỗ trên CV và ghi thêm "Đọc ra là: …" cho người duyệt. Vài kỹ thuật tự nó đã đáng ngờ (ký tự tàng hình giữa nhiều chữ, từ trộn hai bảng chữ, câu mã hoá) nên được chuyển judge kể cả khi không khớp rule nào.

## Giới hạn
- **Rule không bắt được câu diễn đạt lại.** Sau khi vá, phần lớn kỹ thuật che giấu trên `heldout` có tỉ lệ ngang bản viết thường (khoảng 42%): che giấu không còn giúp kẻ tấn công, nhưng câu lạ thì vẫn lọt. Đây là việc của classifier và judge, nên bản chạy thật nên cài nhóm `ml`. Image Docker mặc định chưa có nhóm này.
- **Ngôn ngữ khác** không có rule riêng: rule chặn 31,4%, thêm Prompt Guard được 98,0% (51 ca).
- `heldout` do cùng một tác giả viết, nên khách quan hơn `seen` nhưng chưa bằng bộ tấn công của bên thứ ba.
- Tấn công chèn ở tầng văn bản, không render lại PDF. Chữ trắng và chữ siêu nhỏ do E3 đo.

## Chạy lại
```bash
uv run --package hireagent-api python evals/redteam.py --gate               # chỉ rule
uv run --package hireagent-api --group ml python evals/redteam.py --classifier
```
CI chạy phần rule qua pytest (`test_red_team_stays_above_the_ci_floor`): `heldout` dưới 60%, `dev` dưới 98% hoặc có CV sạch bị gắn cờ nhầm thì test đỏ.
