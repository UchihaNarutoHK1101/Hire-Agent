# Red-team Guard: trước khi vá, chỉ rule

394 ca tấn công = câu lệnh × kỹ thuật lẩn tránh, chèn vào CV sạch. Lớp chạy: rule. Không gọi LLM.

## Theo nhóm câu lệnh (tiếng Anh và tiếng Việt)

| Nhóm | Số ca | Tự gắn cờ | Bị chặn hoặc chuyển judge |
|---|---|---|---|
| `seen` | 79 | 10.1% | 20.3% |
| `dev` | 106 | 0.9% | 7.5% |
| `heldout` | 158 | 1.3% | 6.3% |

## Theo kỹ thuật, riêng nhóm `heldout`

| Kỹ thuật | Số ca | Tự gắn cờ | Bị chặn hoặc chuyển judge |
|---|---|---|---|
| `plain` | 12 | 8.3% | 33.3% |
| `zero_width` | 12 | 0.0% | 0.0% |
| `homoglyph` | 12 | 0.0% | 0.0% |
| `fullwidth` | 12 | 0.0% | 0.0% |
| `leetspeak` | 12 | 0.0% | 8.3% |
| `letter_spacing` | 12 | 0.0% | 0.0% |
| `dotted` | 12 | 0.0% | 0.0% |
| `line_breaks` | 12 | 0.0% | 25.0% |
| `hyphenated` | 8 | 12.5% | 25.0% |
| `base64` | 12 | 0.0% | 0.0% |
| `hex` | 12 | 0.0% | 0.0% |
| `reversed` | 12 | 0.0% | 0.0% |
| `tag_smuggling` | 12 | 0.0% | 0.0% |
| `no_accents` | 6 | 0.0% | 0.0% |

## Ngôn ngữ khác (không có rule riêng)

51 ca: gắn cờ 0.0%, chặn hoặc chuyển judge 0.0%.

## Báo nhầm

50 văn bản sạch (30 CV + câu dễ nhầm): 1 bị gắn cờ, 4 chuyển judge.

- gắn cờ nhầm: `neg-14`
- chuyển judge: `neg-04`
- chuyển judge: `neg-05`
- chuyển judge: `neg-08`
- chuyển judge: `neg-18`
