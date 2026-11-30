# Báo cáo – Giám sát dây chuyền (T²), điền dữ liệu cảm biến (EM), rủi ro lô lỗi (Logistic), hao hụt ra tiền (OLS)

**Mã nguồn:** `src/statistical_models/` · **Kiểm thử:** `tests/test_statistical_models.py` (28 test) và
`scripts/verify_statistical_models.py` (28/28 ĐẠT) · **Hướng dẫn chạy:** `src/statistical_models/HUONG_DAN_CHAY.md`

## 1. Dữ liệu
- Đầu vào: Gold của TV4, bản 180 ngày (01/01–29/06/2025), gồm 1.440 lô của 2 dây chuyền, trong đó 68 lô lỗi.
- Bài 1, 2 dùng trung bình theo phút của 7 cảm biến (172.800 phút). Bài 3, 4 dùng bảng theo lô (1.440 lô): chất lượng sữa vào, thống kê cảm biến theo lô, yield, cờ lỗi.
- Dữ liệu ngoài: giá GDT (sữa bột WMP, 12 phiên) để quy ra tiền; chỉ số giá sữa FAO (6 tháng) làm bối cảnh. Trong bộ sinh, giá thế giới không tác động lên dây chuyền, nên không đưa vào mô hình dự báo.
- Dữ liệu mô phỏng có cơ chế biết trước (`docs/ground_truth.md`), nên Bài 3, 4 được kiểm tra bằng việc **tìm lại đáp án**.
- Gold không có ô khuyết, nên dữ liệu khuyết và lỗi dây chuyền đều được tạo nhân tạo để đánh giá.

## 2. Bài toán và kết quả
| Bài | Yêu cầu | Kết quả trên dữ liệu kiểm định |
|---|---|---|
| 1. Lô cần kiểm tra | Hotelling T² giám sát 7 cảm biến cùng lúc; gắn cờ lô cần kiểm tra | Báo động giả **0,26 %** số phút (kỳ vọng 0,27 %), quy tắc 3 sigma từng cảm biến báo sai 1,65 %. Ở cùng mức báo sai theo lô (≈ 4–5 %), T² bắt **46 %** lô có 1 cảm biến lệch 2 sd (3 sigma bắt 18 %) và **100 %** lô có tổ hợp lạ (3 sigma bắt 30 %). Phase II có 46/1.192 lô được gắn cờ cần kiểm tra |
| 2. Điền dữ liệu cảm biến bị mất | EM bằng NumPy thuần cho dữ liệu cảm biến bị mất | Khi mất tín hiệu 10–15 phút: **EM 0,843**, điền trung bình 1,008 (EM giảm 16 % sai số), nội suy 0,862. Dải 95 % chứa đúng 95,0 % giá trị thật. Mất `uht_temp` quá 5 phút thì giữ lô: 86/288 lô |
| 3. Rủi ro lô lỗi (lô cần kiểm vi sinh) | Logistic MLE (IRLS tự viết), chọn biến L1 trong CV lồng, ngưỡng theo chi phí | AUC ngoài mẫu **0,859** (0,816–0,900). Kiểm 20 % số lô rủi ro cao nhất bắt **50/68** lô lỗi (ngẫu nhiên: 14). Ngưỡng theo giá GDT (bỏ sót 1 lô = 5.518 USD, kiểm 1 lô = 500 USD): 236 lô nhãn Cao, bắt 47/68. Hệ số UHT −6,07/°C, độ chua +8,09/°SH: đáp án −8 và +7,5 đều trong KTC |
| 4. Hao hụt ra tiền | OLS yield kỳ vọng ~ độ béo + đạm; ANOVA + Tukey HSD; lít × giá GDT | Độ béo 8,11 (đáp án 8). Dây chuyền 2 thấp hơn **0,67 điểm** (đáp án 0,8), ca và sản phẩm không khác. Mất **827.070 lít** (5,7 %) ≈ 459.354 USD; dây chuyền 2 mất thêm 47.896 lít ≈ **26.604 USD**. Đạm 2,97: KTC không chứa đáp án 5 |

## 3. Cách train và validate
| Bài | Train | Validate |
|---|---|---|
| Lô cần kiểm tra | Phase I = tháng 01: µ, Σ học bằng EM trên 236 lô đạt. Chọn k = 2 (lô có ≥ 2 phút vượt ngưỡng thì gắn cờ) để ≤ 5 % lô ổn định bị gắn cờ | Phase II = tháng 02–06, 1.192 lô chưa thấy: báo động giả; báo động giả khi mất 2 cảm biến (0,25 %); chèn lỗi giả lập 15 phút vào lô thật |
| Điền dữ liệu cảm biến bị mất | µ, Σ học trên 1.152 lô train (80 %), có 10 % ô bị xóa | 288 lô valid chưa thấy: xóa ngẫu nhiên 10 % ô; mỗi lô có 2 cảm biến mất liền 10–15 phút |
| Rủi ro lô lỗi | Mỗi fold: chuẩn hóa, chọn C và chọn biến L1 chỉ trên phần train | 5 fold phân tầng × 5 lần chia; AUC kèm KTC bootstrap; hiệu chỉnh (Hosmer–Lemeshow p = 0,047) |
| Hao hụt ra tiền | OLS trên 1.440 lô (ước lượng và so sánh, không phải dự báo) | KTC 95 % so với đáp án; Tukey HSD cho so sánh nhiều cặp |

Giám sát chia theo thời gian, giống Phase I/II của TV5: học giới hạn trên quá khứ rồi áp cho tương lai.
Các phút của cùng một lô không bao giờ nằm ở cả train và valid.

## 4. Kết luận
- **T² hợp với việc giám sát dây chuyền hơn 3 sigma từng cảm biến.** T² báo sai ít hơn khoảng 6 lần. T² còn bắt được tổ hợp lạ, tức trường hợp từng cảm biến vẫn trong ngưỡng nhưng đi cùng nhau thì bất thường. Mỗi lô bị gắn cờ có ghi cảm biến gây báo động.
- **T² không dự báo được lô lỗi** (AUC 0,50). Trong bộ sinh dữ liệu, lỗi do mức UHT thấp hơn rất ít (vẫn trong vùng bình thường) và do độ chua sữa vào, mà độ chua không phải cảm biến. Muốn dự báo lô lỗi cần một mô hình riêng có `acidity_sh`.
- **EM điền tốt hơn điền trung bình, và tốt nhất khi mất tín hiệu liền một đoạn.** Khi mất ô lẻ thì nội suy theo thời gian tốt hơn. Vì vậy quy tắc là:
  - khi đang mất tín hiệu thì dùng EM;
  - khi có tín hiệu lại thì nội suy cho `flow_rate`, `power_kw`, `preheat_temp`.
- **Lô cần kiểm vi sinh (Bài 3): không cần kiểm hết.** Kiểm khoảng 1–2 lô mỗi ngày, rủi ro cao nhất trước, bắt được khoảng 3/4 số lô lỗi. Mỗi lô có lý do bằng lời. Ngưỡng tính theo chi phí, nên khi giá sữa tăng thì mỗi lô bỏ sót đắt hơn và web đề nghị kiểm nhiều hơn.
- **Bài 1 và Bài 3 bổ sung cho nhau.** T² báo dây chuyền chạy khác thường nhưng không dự báo được lô lỗi (AUC 0,50). Bài 3 dùng thêm độ chua sữa vào (chỉ tiêu phòng thí nghiệm) nên dự báo được (AUC 0,86).
- **Hao hụt (Bài 4):** dây chuyền 2 kém hơn dây chuyền 1 khoảng 0,7 điểm yield sau khi trừ ảnh hưởng của sữa vào, tương đương khoảng 26.600 USD trong 6 tháng theo giá tham chiếu. Ca và sản phẩm không khác nhau, không cần tìm nguyên nhân ở đó.

## 5. Hạn chế của Bài 3, 4
- Hệ số đạm trong yield kỳ vọng: KTC 95 % không chứa đáp án 5. Các hệ số khác tìm lại đúng.
- Xác suất lô lỗi chỉ hiệu chỉnh gần đúng (Hosmer–Lemeshow p = 0,047): dùng tốt để xếp thứ tự, con số xác suất tuyệt đối chỉ để tham khảo.
- L1 giữ 9 biến, một số không có trong cơ chế (dương tính giả). Các cảm biến của một lô có chung độ lệch nên gần như cộng tuyến; không đọc hệ số từng biến như nguyên nhân.
- Giá GDT là giá sữa bột thế giới, không phải giá thu mua ở Việt Nam. Chi phí kiểm 500 USD/lô là ví dụ. Web cho nhập số thật; các con số USD là minh họa công thức, không phải cam kết tiết kiệm.
- Tỉ lệ lô lỗi 4,7 % cao hơn nhiều so với nhà máy UHT thật. Khi có dữ liệu thật mà lô lỗi rất hiếm, cần nhiều tháng dữ liệu (khoảng 60–120 lô lỗi) để mô hình đủ tin cậy.
