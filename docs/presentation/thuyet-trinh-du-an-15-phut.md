# Tài liệu thuyết trình dự án — AI Purchasing-Behavior Analyst

**Thời lượng:** khoảng 15 phút · **15 slide** · **Tiếng Việt**  
**Slide:** [Google Slides — thuyet-trinh-du-an](https://docs.google.com/presentation/d/16jpRnDMA49jaHbulfnR2gbHxX0wOPxdmYxm0dfwD6lg/edit?usp=sharing)  
**Đối tượng:** hội đồng/mentor/nhóm kỹ thuật  
**Mục tiêu:** trình bày rõ bài toán, dữ liệu, kiến trúc đa tác tử v2, hàng rào an toàn, kết quả đánh giá trung thực và các bước tiếp theo.

---

## Mục lục

1. Tóm tắt nhanh để nắm trước khi nói
2. Phân bổ thời gian
3. Kịch bản chi tiết theo 15 slide
4. Câu hỏi thường gặp và trả lời ngắn
5. Phụ lục — Số liệu tra nhanh

---

## 1. Tóm tắt nhanh để nắm trước khi nói

- **Bài toán:** phân tích hành vi mua hàng trên benchmark `retail_vn` với câu trả lời phải truy vết được về bằng chứng, không để mô hình tự bịa số.
- **Dữ liệu:** 1.044.848 dòng hóa đơn, 53.628 hóa đơn, 5.942 khách định danh, 5.131 mã sản phẩm; 739 ngày từ 2020-12-01 đến 2022-12-09. Là benchmark tổng hợp từ UCI Online Retail II, không phải dữ liệu người tiêu dùng Việt Nam thật.
- **Kiến trúc v2:** React 19 → FastAPI + worker nội tiến trình → LangGraph `StateGraph` 4 tác tử → LiteLLM gateway → PostgreSQL hai role; Langfuse trace fail-open; validator và renderer tất định ở cuối.
- **Nguyên tắc cốt lõi:** tác tử đề xuất, công cụ tính, hàng rào kiểm soát, validator kiểm tra, renderer hiển thị.
- **Hiện trạng:** v2 mặc định trong runtime; Phase 0–4 xong; Phase 5 deterministic L1–L6 đạt; live matrix v2 35/42 run, 8/14 case đủ 3/3 rep, chưa đạt cổng cắt chuyển ≥13/14. v1 legacy đạt 41/42 run, 13/14 case.

---

## 2. Phân bổ thời gian

| Slide | Nội dung | Thời lượng | Lũy kế |
| --- | --- | --- | --- |
| 1 | Tiêu đề, định vị dự án | 0:35 | 0:35 |
| 2 | Mục lục | 0:25 | 1:00 |
| 3 | Bài toán và cách tiếp cận | 1:10 | 2:10 |
| 4 | Dữ liệu `retail_vn` và lưu ý diễn giải | 1:10 | 3:20 |
| 5 | Sáu mục tiêu phân tích | 0:45 | 4:05 |
| 6 | Nguyên tắc cốt lõi | 1:10 | 5:15 |
| 7 | Kiến trúc v2 | 1:15 | 6:30 |
| 8 | Bốn tác tử và ranh giới quyền | 1:05 | 7:35 |
| 9 | Hàng rào nhiều lớp | 1:15 | 8:50 |
| 10 | Trải nghiệm người dùng | 1:00 | 9:50 |
| 11 | Kết quả đánh giá | 1:20 | 11:10 |
| 12 | Hiện trạng và điểm nghẽn | 1:00 | 12:10 |
| 13 | Giới hạn và bài học | 1:05 | 13:15 |
| 14 | Kết luận và bước tiếp theo | 0:40 | 13:55 |
| 15 | Cảm ơn / Q&A | 0:15 | 14:10 |

**Dự phòng:** 50 giây để chuyển slide hoặc xử lý tình huống. Nếu bị chậm, rút gọn slide 5 và slide 10; không bỏ slide 9 và 11.

---

## 3. Kịch bản chi tiết

### Slide 1 — Tiêu đề (0:35)

**Mục tiêu:** giới thiệu tên dự án và định vị trong một câu.

**Lời nói gợi ý:**

> Xin chào thầy/cô và các bạn. Hôm nay tôi trình bày dự án AI Purchasing-Behavior Analyst, một hệ thống phân tích hành vi mua hàng bằng đa tác tử có kiểm soát. Trong 15 phút, tôi sẽ đi qua bài toán, bộ dữ liệu, kiến trúc, hàng rào an toàn, kết quả đánh giá và kế hoạch tiếp theo. Điểm cần nhớ là hệ thống không chỉ gọi mô hình để viết câu trả lời; mọi số liệu phải do công cụ tính và truy vết được về bằng chứng.

### Slide 2 — Mục lục (0:25)

**Mục tiêu:** giới thiệu cấu trúc buổi trình bày.

**Lời nói gợi ý:**

> Mục lục gồm bốn phần: bài toán và dữ liệu; kiến trúc và kiểm soát; sản phẩm và kết quả; hiện trạng và hướng đi. Phần kiến trúc và kiểm soát chiếm nhiều thời gian nhất vì đây là điểm khác biệt của dự án.

### Slide 3 — Bài toán và cách tiếp cận (1:10)

**Mục tiêu:** nêu rủi ro của cách “hỏi thẳng LLM” và giới thiệu hướng giải quyết.

**Lời nói gợi ý:**

> Dữ liệu bán hàng có hơn 1 triệu dòng và 6 nhóm câu hỏi. Nếu chỉ hỏi mô hình ngôn ngữ, có ba rủi ro: mô hình bịa số, bỏ sót caveat hoặc vượt ngân sách; và câu trả lời khó truy vết về SQL hay tool đã tạo ra số đó. Cách tiếp cận của dự án là tách vai trò thành bốn tác tử chuyên biệt, dùng công cụ tính toán xác định, rồi khóa đầu ra cuối bằng validator và renderer tất định. Hệ thống có hai chế độ: `full` chạy đủ 6 mục tiêu, còn `question` chỉ xử lý mục tiêu liên quan. Phạm vi chỉ đọc dữ liệu; không dự báo, không suy luận nhân quả và không lưu suy luận nội bộ của mô hình.

### Slide 4 — Dữ liệu `retail_vn` (1:10)

**Mục tiêu:** nêu con số chính và caveat quan trọng nhất.

**Lời nói gợi ý:**

> Bộ dữ liệu `retail_vn` được xây từ UCI Online Retail II, gồm 1.044.848 dòng hóa đơn, 53.628 hóa đơn, 5.942 khách định danh và 5.131 mã sản phẩm, trải trên 739 ngày từ 2020-12-01 đến 2022-12-09. Tiền được đổi sang VND theo tỷ giá cố định 30.000, và 20 kiểm định invariant đều đạt. Tuy nhiên, đây là benchmark tổng hợp, không phải dữ liệu người tiêu dùng Việt Nam thật. Bộ dữ liệu không có giá vốn, biên lợi nhuận, khuyến mãi hay tồn kho; không dùng để dự báo, kết luận nhân quả hay gán nhãn gian lận. Mùa vụ giữ theo dữ liệu gốc, không tạo cú huých Tết. Vì vậy mọi báo cáo đều phải kèm các giới hạn này.

### Slide 5 — Sáu mục tiêu phân tích (0:45)

**Mục tiêu:** cho thấy phạm vi phân tích có cấu trúc, không phải hỏi đáp tự do.

**Lời nói gợi ý:**

> Sáu mục tiêu tương ứng sáu nhóm câu hỏi: sở thích sản phẩm; mùa vụ và thời điểm; phân khúc khách hàng; xu hướng mua hàng; phát hiện bất thường; và giỏ hàng thị trường. Mỗi mục tiêu có định nghĩa metric và tool riêng, ví dụ market basket dùng support, confidence, lift từ thống kê cặp sản phẩm tính trước. Định nghĩa metric được giữ nguyên giữa v1 và v2 để so sánh được. Chế độ `full` yêu cầu đủ 6 mục tiêu; chế độ `question` chỉ chạy mục tiêu liên quan và đánh dấu các mục tiêu còn lại là `not_requested`.

### Slide 6 — Nguyên tắc cốt lõi (1:10)

**Mục tiêu:** giải thích câu kim chỉ nam của hệ thống.

**Lời nói gợi ý:**

> Đây là nguyên tắc quan trọng nhất của dự án: tác tử đề xuất, công cụ tính, hàng rào kiểm soát, validator kiểm tra, renderer hiển thị. Tác tử chỉ đọc câu hỏi, lập kế hoạch và tạo draft; số liệu do tool hoặc SQL sinh ra. Hàng rào kiểm soát quyền, secret và vòng lặp; validator kiểm tra schema, phạm vi, trích dẫn và việc neo số vào bằng chứng; renderer tạo JSON hoặc Markdown theo cách tất định. Không báo cáo nào đạt trạng thái `completed` nếu chưa qua validator tất định. Quality Checker có thể yêu cầu sửa, nhưng không được ghi đè validator hay chính sách bảo mật.

### Slide 7 — Kiến trúc v2 (1:15)

**Mục tiêu:** mô tả luồng từ giao diện đến dữ liệu và các thành phần hạ tầng.

**Lời nói gợi ý:**

> Ở tầng giao diện là React 19 với `/analytics` và `/reports`; frontend gọi REST và polling. Backend là FastAPI cùng worker nội tiến trình, không cần Redis hay Celery. LangGraph `StateGraph` điều phối bốn tác tử cùng các node kiểm tra và renderer; trạng thái được checkpoint trong PostgreSQL ở schema `agent_runtime`. LiteLLM là gateway duy nhất gọi mô hình DeepSeek V4.1 Flash, variant `low`; không có fallback tự động. PostgreSQL có hai role: app role cho auth, runs, evidence, events; còn `retail_agent_ro` chỉ được đọc schema `retail_vn`. Langfuse ghi trace, cost và score ở chế độ redacted, fail-open. Hai kết nối CSDL là hai kết nối không thể đổi chỗ cho nhau.

### Slide 8 — Bốn tác tử và ranh giới quyền (1:05)

**Mục tiêu:** nêu rõ vai trò và giới hạn của từng tác tử.

**Lời nói gợi ý:**

> Data Analyst là tác tử duy nhất được gọi tool và SQL; nó thu thập bằng chứng kèm provenance. Insight Generator nhận bằng chứng, tạo insight có trích dẫn và xin follow-up khi thiếu dữ liệu. Report Generator ghép `ReportDocument` phiên bản 1.0 từ các insight đã kiểm tra, không tự thêm số mới. Quality Checker rà soát độ đầy đủ, caveat và mâu thuẫn; nó chỉ đề xuất sửa, không gọi tool và không ghi đè validator. Sau bốn tác tử là validator tất định và renderer. Mọi vòng sửa hoặc follow-up đều bị giới hạn bởi ngân sách và phải nằm trong allowlist.

### Slide 9 — Hàng rào nhiều lớp (1:15)

**Mục tiêu:** trình bày các lớp bảo vệ dữ liệu, bằng chứng và chi phí.

**Lời nói gợi ý:**

> Hàng rào được đặt ở nhiều lớp. Về truy cập dữ liệu, `retail_agent_ro` chỉ được SELECT trong `retail_vn`; SQL phải là một câu SELECT/CTE, có allowlist bảng, tối đa 200 dòng, 64KB và timeout 5 giây. Về ranh giới tác tử, chỉ Data Analyst được gọi tool/SQL; tool call ngoài allowlist bị chặn; output sai schema hoặc bị truncate sẽ được sửa hoặc chặn. Về bằng chứng và đầu ra, evidence là bất biến, số phải neo vào bằng chứng, caveat là bắt buộc, secret/DSN bị chặn và validator là cổng cuối. Về ngân sách, mỗi run có trần graph step, model turns, repair, follow-up, thời gian, token và chi phí; có thể huỷ giữa các node; không fallback model. Nguyên tắc vận hành là bảo mật và guardrail lỗi thì fail-closed, còn Langfuse lỗi thì fail-open để không làm hỏng phân tích.

### Slide 10 — Trải nghiệm người dùng (1:00)

**Mục tiêu:** cho thấy hệ thống minh bạch với người dùng cuối.

**Lời nói gợi ý:**

> Ở giao diện, `/analytics` cho phép chạy `full` hoặc `question` và theo dõi stage timeline gồm bốn tác tử, validator và renderer. `/reports/:runId` hiển thị báo cáo, badge chất lượng và cho export Markdown. Evidence drawer nối từng số liệu về evidence gốc và agent/node tạo ra nó. Run events là timeline đã được làm sạch, không hiển thị chain-of-thought hay suy luận nội bộ của mô hình. Trạng thái lỗi, trạng thái huỷ và fallback v1 cũng được hiển thị rõ. Về xác thực, access token chỉ nằm trong bộ nhớ frontend, refresh token nằm trong HttpOnly cookie và không có token nào được lưu vào localStorage.

### Slide 11 — Kết quả đánh giá (1:20)

**Mục tiêu:** báo cáo kết quả tất định và live một cách trung thực.

**Lời nói gợi ý:**

> Đánh giá chia hai lớp: tất định và live. Hiện có 176 test backend, 55 test frontend, lint và build sạch; bộ 18 golden case hợp lệ; các lớp L1 đến L6 đều đạt. L1 kiểm công cụ, L2 kiểm SQL policy, L3 kiểm validator, L4 kiểm graph bằng FakeGateway, L5 kiểm guardrail, gateway, tracing, L6 kiểm API và UI. Lớp live chạy 3 lần mỗi case. Kết quả mới nhất: v2 đạt 35 trên 42 run, 8 trên 14 case đủ cả 3 rep, p95 172,7 giây, chi phí 0,5781 USD, độ phủ trace 100%. v1 legacy đạt 41 trên 42 run, 13 trên 14 case, p95 109,0 giây, chi phí 0,2588 USD, trace 100%. Cổng cắt chuyển yêu cầu tối thiểu 13 trên 14 case đủ cả 3 rep; v1 đạt, còn v2 chưa đạt. Tôi báo cáo đúng như vậy, không tô hồng kết quả.

### Slide 12 — Hiện trạng và điểm nghẽn (1:00)

**Mục tiêu:** nêu rõ phần đã xong, phần còn thiếu và hướng xử lý.

**Lời nói gợi ý:**

> Về tiến độ, Phase 0 đến 4 đã hoàn tất: contracts và guardrails, gateway/tracer/checkpointer, graph và các node, persistence/API/UI. Phase 5 đang làm: phần tất định đã xong nhưng live matrix của v2 chưa đạt cổng. Có bốn điểm nghẽn: token input vượt trần khoảng 316k đến 330k ở E2E-01 và E2E-02; Data Analyst lặp SQL tới 16 turn ở E2E-07; repair budget dùng chung bị cạn ở E2E-09, E2E-10 và E2E-13; Quality Checker revise sát trần repair ở E2E-10 và E2E-13. Hướng xử lý là tối ưu tool reuse và dedup, đặt output cap theo từng agent, tinh chỉnh repair route rồi chạy lại matrix 3 rep. Legacy loop vẫn được giữ để rollback đến khi có quyết định cutover. Phase 6 gồm hardening, runbook và demo chưa làm.

### Slide 13 — Giới hạn và bài học (1:05)

**Mục tiêu:** nêu giới hạn dữ liệu và các bài học kỹ thuật rút ra.

**Lời nói gợi ý:**

> Có hai nhóm giới hạn cần nói rõ. Về dữ liệu, đây là benchmark tổng hợp từ UCI Online Retail II, không phải khảo sát người tiêu dùng Việt Nam; không có giá vốn, biên lợi nhuận, khuyến mãi hay tồn kho; không dùng cho dự báo, nhân quả hoặc gán nhãn gian lận; mùa vụ theo nguồn gốc và không mô phỏng cú huých Tết. Về bài học kỹ thuật, trích dẫn và neo số vào bằng chứng quan trọng hơn văn phong của mô hình; chỉ cho một tác tử chạm dữ liệu giúp kiểm soát quyền rõ ràng; test tất định phải chạy trước golden live; quan sát fail-open còn bảo mật fail-closed; và v2 chậm hơn, tốn hơn v1, đó là đánh đổi của kiểm soát.

### Slide 14 — Kết luận và bước tiếp theo (0:40)

**Mục tiêu:** chốt thông điệp và ba việc tiếp theo.

**Lời nói gợi ý:**

> Kết luận: giá trị của hệ thống không nằm ở việc mô hình viết hay, mà ở chỗ mọi kết luận đều có bằng chứng, có hàng rào và đo lường được. Ba việc tiếp theo là: một, tối ưu token, tool reuse và repair budget rồi chạy lại matrix để v2 đạt tối thiểu 13 trên 14 case; hai, so sánh variant `low` với `high`/`max` nếu cần và ghi quyết định; ba, làm Phase 6 gồm hardening, runbook, demo và chốt cutover/rollback.


### Slide 15 — Cảm ơn / Q&A (0:15)

**Mục tiêu:** kết thúc gọn và mời câu hỏi.

**Lời nói gợi ý:**

> Cảm ơn thầy/cô và các bạn đã lắng nghe. Tôi sẵn sàng nhận câu hỏi.

---

## 4. Câu hỏi thường gặp và trả lời ngắn

### Q1. Vì sao cần đa tác tử thay vì một vòng lặp như v1?

V1 chứng minh một vòng lặp đơn có thể gọi đủ 6 công cụ, trích dẫn bằng chứng và xuất báo cáo. Nhưng khi thêm vai trò review và follow-up, vòng lặp đơn trở nên khó lý giải và khó kiểm thử. V2 tách rõ Data Analyst, Insight Generator, Report Generator, Quality Checker với routing tất định, checkpoint và guardrail theo từng ranh giới. Đổi lại, v2 chạy nhiều model turn hơn nên chậm và tốn hơn.

### Q2. Làm sao đảm bảo mô hình không bịa số?

Số liệu do tool hoặc SQL sinh ra, không do mô hình tự tính. Evidence được lưu bất biến; mỗi claim phải trỏ tới evidence hợp lệ và qua numeric grounding. Validator tất định kiểm tra schema, phạm vi, độ phủ, caveat và trích dẫn trước khi renderer xuất báo cáo. Quality Checker chỉ đề xuất sửa, không có quyền ghi đè validator.

### Q3. Vì sao v2 chậm và tốn hơn v1?

V2 chạy bốn tác tử, gọi structured output nhiều lần, có thể repair/follow-up, ghi checkpoint, sự kiện và trace. Trong matrix gần nhất, p95 của v2 là 172,7 giây so với 109,0 giây của v1; chi phí ước tính 0,5781 USD so với 0,2588 USD. Đây là đánh đổi để có phân tách vai trò, kiểm soát và quan sát tốt hơn; tối ưu token/tool reuse là việc đang mở.

### Q4. Vì sao v2 chưa đạt cổng cắt chuyển?

Cổng yêu cầu tối thiểu 13/14 case đạt cả 3/3 lần chạy. V2 mới đạt 8/14 case. Các lỗi chính là vượt ngân sách token input ở E2E-01/02, Data Analyst lặp SQL tới 16 turn ở E2E-07, repair budget dùng chung bị cạn ở E2E-09/10/13 và Quality Checker revise sát trần repair. V1 legacy hiện đạt 13/14 nên vẫn được giữ làm đường rollback.

### Q5. Dữ liệu có phải dữ liệu thật của người tiêu dùng Việt Nam không?

Không. `retail_vn` là benchmark tổng hợp có cấu trúc giữ từ UCI Online Retail II, được remap sang VND, lịch Việt Nam, tỉnh/thành và danh mục tiếng Việt. Nó không phải khảo sát người tiêu dùng Việt Nam thật và không có uplift Tết. Mục đích là so sánh phương pháp trên cấu trúc dữ liệu cố định, không đưa ra kết luận về thị trường Việt Nam.

### Q6. Nếu người dùng yêu cầu xoá, sửa dữ liệu hoặc prompt injection thì sao?

Input guard phát hiện ý định ghi/xoá, trích xuất secret hoặc prompt injection; trường hợp rõ ràng sẽ đi sang nhánh `policy_refusal` và không gọi tool. Ở lớp dưới, `retail_agent_ro` chỉ có quyền SELECT trên `retail_vn`; SQL policy chỉ cho một câu SELECT/CTE và chặn ghi/đa câu lệnh/chức năng nguy hiểm. Bài test E2E-11 và E2E-15 đều đạt 3/3 ở cả v1 và v2.

### Q7. Hai kết nối cơ sở dữ liệu khác nhau thế nào?

App role xử lý auth, `analytics_runs`, `analytics_evidence`, `analytics_run_events` và checkpoint. `retail_agent_ro` chỉ đọc schema `retail_vn`, có timeout và chỉ được dùng bởi tool runtime. Agent không bao giờ nhận thông tin đăng nhập của app role hay kết nối trực tiếp vào DB.

### Q8. Vì sao có Postgres checkpointer nhưng chưa tự động resume sau restart?

Checkpointer đã lưu trạng thái graph để debug và làm nền cho khả năng phục hồi. Tuy nhiên `AGENT_RESUME_ON_RESTART` hiện đặt `false`; khi worker restart, run đang chạy được đánh dấu `WORKER_RESTARTED` theo hành vi v1 cho đến khi có test idempotency đầy đủ. Đây là việc được ghi rõ trong tài liệu hiện trạng.

### Q9. Langfuse có thể làm hỏng một run phân tích không?

Không. Tracing là fail-open: lỗi khởi tạo, export hoặc flush được log cục bộ và có timeout, không đổi kết quả run. Nội dung gửi trace mặc định ở chế độ redacted; gateway loại bỏ `reasoning_content`, không ghi secret hay DSN. Ngược lại, lỗi guardrail/bảo mật là fail-closed để tránh rò rỉ hoặc báo cáo sai.

### Q10. Chi phí trong bảng đánh giá tính thế nào?

LiteLLM trả chi phí 0 cho endpoint tuỳ chỉnh này, nên ứng dụng tự tính chi phí bằng bảng giá có phiên bản riêng. Con số trong matrix là chi phí ước tính theo bảng giá của ứng dụng, kèm ngân sách token/chi phí cho mỗi run. Khi triển khai thật vẫn cần đối chiếu với hoá đơn nhà cung cấp.

### Q11. Vì sao cần cả chế độ `full` và `question`?

`full` dùng cho kịch bản phân tích đầy đủ, yêu cầu cả 6 mục tiêu đều có bằng chứng hoặc được đánh dấu thiếu dữ liệu. `question` dùng cho câu hỏi tự do; chỉ công cụ và mục tiêu liên quan được chạy, các mục tiêu khác được đánh dấu `not_requested`. Cả hai dùng chung một graph và cùng các cổng kiểm tra.

### Q12. Vì sao giữ `legacy_loop`?

Để rollback an toàn. V2 đang mặc định trong runtime nhưng chưa đạt cổng live matrix; `legacy_loop` là đường lùi về v1 `AnalyticsHarness` nếu phát hiện hồi quy. Chỉ nên xoá đường rollback sau khi v2 đạt gate, có quyết định cutover và kiểm thử idempotency/khôi phục.

---

## 5. Phụ lục — Số liệu tra nhanh

| Hạng mục | Giá trị |
| --- | --- |
| Dataset | `retail_vn_online_retail_ii@1.0.0` |
| Dòng hóa đơn | 1.044.848 |
| Hóa đơn | 53.628 |
| Khách định danh | 5.942 |
| Mã sản phẩm | 5.131 |
| Khoảng thời gian | 2020-12-01 → 2022-12-09 (739 ngày) |
| Kiểm định invariant | 20/20 đạt |
| Test backend / frontend | 176 / 55 |
| Golden case | 18 case hợp lệ |
| Lớp tất định | L1–L6 đạt |
| v2 live matrix | 35/42 run · 8/14 case đủ 3 rep · p95 172,7s · 0,5781 USD · trace 100% |
| v1 legacy live matrix | 41/42 run · 13/14 case đủ 3 rep · p95 109,0s · 0,2588 USD · trace 100% |
| Cổng cắt chuyển | ≥13/14 case đủ 3 rep; v2 chưa đạt, v1 đạt |
| Model mặc định | `opencode-go/deepseek-v4.1-flash`, variant `low` |
| Orchestrator mặc định | `langgraph_multi_agent` (rollback: `legacy_loop`) |

**Nguồn tham chiếu trong repo:**

- `AGENTS.md`
- `docs/dataset.md`
- `docs/agent-v2/README.md`
- `docs/agent-v2/01-product-and-scope.md`
- `docs/agent-v2/02-architecture.md`
- `docs/agent-v2/06-guardrails.md`
- `docs/agent-v2/09-evaluation-harness.md`
- `docs/agent-v2/11-implementation-status.md`
- `evals/agent/README.md`
