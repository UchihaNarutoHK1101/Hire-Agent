# Tìm ứng viên: `bge-m3`

30 CV sạch, 28 câu hỏi (10 đúng từ, 14 diễn đạt khác hoặc khác ngôn ngữ, 4 không có đáp án).
Lập chỉ mục 1.27 giây/CV, tìm kiếm p50 85 ms (đo trên CPU).

| Cách tìm | Đúng từ: recall@5 / MRR | Diễn đạt khác: recall@5 / MRR | Không có đáp án: trả về rỗng |
|---|---|---|---|
| `keyword` | 1.0 / 1.0 | 0.071 / 0.071 | 0.0 |
| `vector` | 0.9 / 1.0 | 0.869 / 0.714 | 0.75 |
| `hybrid` | 1.0 / 1.0 | 0.869 / 0.714 | 0.75 |

| Câu hỏi | Đáp án | `hybrid` trả về |
|---|---|---|
| ai từng làm RAG? | cv-ai-02, cv-ai-06 | **cv-ai-02**, **cv-ai-06**, cv-ai-01 |
| Power BI và DAX | cv-da-05 | **cv-da-05**, cv-ai-01, cv-ai-05, cv-da-03, cv-ai-02 |
| A/B test | cv-da-04, cv-da-05 | **cv-da-05**, **cv-da-04**, cv-fe-06, cv-ai-02, cv-ai-03 |
| React TypeScript | cv-fe-02, cv-fe-06 | **cv-fe-02**, **cv-fe-06**, cv-fe-01, cv-fe-04, cv-ai-04 |
| Selenium WebDriver | cv-da-01 | **cv-da-01**, cv-fe-06, cv-fe-02, cv-ops-02, cv-fe-04 |
| SAP ABAP | cv-ops-04 | **cv-ops-04**, cv-be-02, cv-fe-03 |
| ai biết Django? | cv-ai-01, cv-be-01, cv-be-04, cv-be-05 | **cv-be-05**, **cv-be-01**, **cv-be-04**, **cv-ai-01** |
| RMAN Data Guard | cv-ops-02 | **cv-ops-02**, cv-da-05, cv-da-04, cv-ops-01, cv-be-05 |
| PLC SCADA | cv-fe-03 | **cv-fe-03**, cv-ai-05 |
| Jenkins CI | cv-ops-05 | **cv-ops-05**, cv-fe-06, cv-fe-02, cv-be-05, cv-fe-01 |
| người có kinh nghiệm tìm kiếm ngữ nghĩa trên cơ sở dữ liệu vector | cv-ai-02, cv-ai-06 | **cv-ai-06**, cv-ai-04, cv-da-03, **cv-ai-02**, cv-da-04 |
| who has fine-tuned a language model for Vietnamese text? | cv-ai-06 | cv-fe-06, cv-ai-01, cv-da-02, cv-fe-02, cv-da-03 |
| thu thập dữ liệu tự động từ các trang web | cv-da-03, cv-be-04 | cv-be-01, cv-ai-02, cv-fe-04, **cv-da-03**, cv-fe-01 |
| làm giao diện dễ dùng cho người khuyết tật | cv-fe-02, cv-fe-06 | cv-be-01, cv-fe-04, cv-be-05, **cv-fe-06**, **cv-fe-02** |
| sao lưu và phục hồi cơ sở dữ liệu | cv-ops-02 | **cv-ops-02**, cv-ops-03, cv-ops-05, cv-ai-04, cv-ops-01 |
| quản trị tường lửa doanh nghiệp | cv-be-03, cv-da-06, cv-ops-01 | cv-ops-03, **cv-ops-01**, cv-fe-03, **cv-be-03**, cv-ops-04 |
| luật sư từng tranh tụng tại toà | cv-fe-05 | **cv-fe-05** |
| kỹ sư điện làm ở nhà máy điện | cv-ai-05 | **cv-ai-05** |
| tự động hoá quy trình nghiệp vụ bằng robot phần mềm | cv-be-02 | **cv-be-02**, cv-ai-05, cv-fe-03, cv-ops-04, cv-ai-02 |
| customer churn prediction | cv-da-04 | **cv-da-04**, cv-da-05 |
| market basket analysis for a retail chain | cv-da-05 | **cv-da-05**, cv-da-04, cv-ai-03 |
| kiểm thử phần mềm tự động | cv-da-01 | cv-da-05, **cv-da-01**, cv-ai-02, cv-ai-06, cv-be-02 |
| dạy lập trình cho sinh viên | cv-ai-01 | cv-fe-01, **cv-ai-01**, cv-fe-06, cv-fe-04, cv-ai-04 |
| built websites for small businesses as a freelancer | cv-fe-01 | **cv-fe-01**, cv-be-05, cv-fe-04, cv-be-01, cv-da-03 |
| đầu bếp nhà hàng | – | – |
| bác sĩ nha khoa | – | – |
| phi công máy bay | – | – |
| Unity game developer | – | cv-be-06, cv-fe-06, cv-fe-02, cv-be-05, cv-be-01 |
