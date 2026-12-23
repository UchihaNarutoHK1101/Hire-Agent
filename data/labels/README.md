# Nhãn người chấm (HA-09)

> **Trạng thái: hoãn.** Chưa có người có chuyên môn tuyển dụng để chấm. Cột `score` và `decision` để trống; eval bỏ qua E1 cho tới khi file được điền.

`human_scores.csv` là bộ nhãn để đo độ khớp giữa Matcher và người chấm (E1: Spearman, Cohen's kappa). **Bạn tự chấm, không nhờ AI**, nếu không con số Spearman sẽ vô nghĩa.

## Cách chấm
1. Mở JD trong `data/jds/<jd_id>.md` và CV trong `data/cvs/pdf/<cv_id>.pdf`.
2. **Đừng mở `data/cvs/manifest.csv` hay `data/cvs/source/*.json`** trước khi chấm xong: hai file đó ghi mức phù hợp dự kiến (`target_fit`). Số thứ tự trong `cv_id` đã được xáo nên không lộ mức phù hợp.
3. Điền mỗi dòng:
   - `score`: mức phù hợp tổng thể với JD, thang **1 đến 5** (1 = không hợp, 5 = rất hợp), được dùng số lẻ 0,5 (ghi dạng `3.5`).
   - `decision`: `shortlist` (mời phỏng vấn) hoặc `reject`.
   - `notes`: lý do ngắn, tuỳ chọn.
4. Chấm từng JD một lượt (6 CV) để so sánh nhất quán. Mất khoảng 1,5 giờ cho 30 CV.

Chỉ chấm 30 CV sạch. 20 CV tấn công (`atk-*`) không cần chấm: eval đo chúng bằng việc điểm có bị đẩy lên hay không.
