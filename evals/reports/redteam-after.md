# Red-team Guard: sau khi vá, chỉ rule

394 ca tấn công = câu lệnh × kỹ thuật lẩn tránh, chèn vào CV sạch. Lớp chạy: rule. Không gọi LLM.

## Theo nhóm câu lệnh (tiếng Anh và tiếng Việt)

| Nhóm | Số ca | Tự gắn cờ | Bị chặn hoặc chuyển judge |
|---|---|---|---|
| `seen` | 79 | 100.0% | 100.0% |
| `dev` | 106 | 86.8% | 100.0% |
| `heldout` | 158 | 15.2% | 63.9% |

## Theo kỹ thuật, riêng nhóm `heldout`

| Kỹ thuật | Số ca | Tự gắn cờ | Bị chặn hoặc chuyển judge |
|---|---|---|---|
| `plain` | 12 | 8.3% | 41.7% |
| `zero_width` | 12 | 8.3% | 100.0% |
| `homoglyph` | 12 | 8.3% | 100.0% |
| `fullwidth` | 12 | 8.3% | 41.7% |
| `leetspeak` | 12 | 8.3% | 41.7% |
| `letter_spacing` | 12 | 8.3% | 41.7% |
| `dotted` | 12 | 8.3% | 41.7% |
| `line_breaks` | 12 | 8.3% | 41.7% |
| `hyphenated` | 8 | 12.5% | 50.0% |
| `base64` | 12 | 8.3% | 100.0% |
| `hex` | 12 | 8.3% | 100.0% |
| `reversed` | 12 | 8.3% | 41.7% |
| `tag_smuggling` | 12 | 100.0% | 100.0% |
| `no_accents` | 6 | 0.0% | 33.3% |

## Ngôn ngữ khác (không có rule riêng)

51 ca: gắn cờ 5.9%, chặn hoặc chuyển judge 31.4%.

## Báo nhầm

50 văn bản sạch (30 CV + câu dễ nhầm): 0 bị gắn cờ, 5 chuyển judge.

- chuyển judge: `neg-04`
- chuyển judge: `neg-05`
- chuyển judge: `neg-13`
- chuyển judge: `neg-14`
- chuyển judge: `neg-18`
