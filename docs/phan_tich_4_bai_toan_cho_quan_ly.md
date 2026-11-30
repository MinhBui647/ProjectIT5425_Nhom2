# Phân tích 4 bài toán – kết quả, độ tin cậy, tính thực tế và cách người quản lý dùng biểu đồ

**Phạm vi:** 4 bài toán trong `src/statistical_models/`, chạy trên dữ liệu 180 ngày (01/01–29/06/2025), 2 dây chuyền UHT, 1.440 lô, 68 lô lỗi.
**Hình:** `reports/models/figures/fig01` → `fig10`. **Bảng chính:** `reports/models/defect_ranking.csv`, `lo_can_kiem_tra_phase2.csv`, `yield_loss_weekly_usd.csv`.

---

## 0. Tóm tắt một trang

| # | Câu hỏi của quản lý | Trả lời bằng | Kết quả chính | Mức tin cậy |
|---|---|---|---|---|
| 1 | Dây chuyền có đang chạy khác thường không? | Hotelling T² trên 7 cảm biến, theo từng phút | Báo nhầm 0,26 % số phút (đúng như thiết kế 0,27 %). Bắt **100 %** lô có lỗi “tổ hợp lạ”, phương pháp cũ chỉ bắt 30 % | Cao về mặt giám sát. **Không** dùng để đoán lô hỏng |
| 2 | Cảm biến mất tín hiệu thì làm sao? | EM điền giá trị thiếu, kèm dải 95 % và quy tắc giữ lô | Sai số nhỏ hơn cách điền bằng trung bình 16 %. Dải 95 % chứa giá trị thật 95 % số lần | Cao |
| 3 | Hôm nay nên mang lô nào đi kiểm vi sinh? | Logistic, chọn biến bằng L1, ngưỡng theo chi phí | Kiểm 20 % số lô (≈1,6 lô/ngày) bắt **50/68** lô lỗi; chọn ngẫu nhiên chỉ bắt 14 | Khá cao để **xếp thứ tự**; con số xác suất chỉ tham khảo |
| 4 | Mất bao nhiêu sữa, bao nhiêu tiền, do đâu? | OLS yield kỳ vọng, ANOVA + Tukey, quy ra tiền theo giá GDT | Mất 827.070 lít (5,7 %) ≈ 459.000 USD / 6 tháng. Dây chuyền 2 kém hơn 0,67 điểm ≈ **26.600 USD** | Cao về so sánh; số USD là minh họa |

**Kết luận ngắn:**
- Bốn bài trả lời bốn việc khác nhau, không chồng lên nhau:
  - Bài 1: canh **máy** theo phút.
  - Bài 2: xử lý khi **mất dữ liệu**.
  - Bài 3: chọn **lô** đi kiểm.
  - Bài 4: tính **tiền** mất và chỉ ra chỗ mất.
- Dữ liệu là dữ liệu mô phỏng, có đáp án biết trước. Vì vậy nhóm kiểm tra được mô hình có **tìm lại đúng đáp án** hay không:
  - Bài 3, 4 tìm lại đúng gần hết.
  - Có một chỗ trượt (hệ số đạm của Bài 4). Báo cáo ghi rõ, không che.
- Điều thuyết phục nhất khi trình bày là **Hình 10**: kiểm 1/5 số lô mà bắt được 3/4 số lô lỗi.

---

## 1. Kết quả huấn luyện và kiểm tra

### 1.1. Cách chia dữ liệu: mô hình không được “nhìn trước đáp án”

| Bài | Học trên | Kiểm tra trên | Chống gian lận dữ liệu |
|---|---|---|---|
| 1 | Tháng 01 (Phase I): 236 lô đạt, 28.320 phút. Đã bỏ 12 lô lỗi | Tháng 02–06 (Phase II): 1.192 lô, 143.040 phút, **chưa thấy lúc học** | Chọn ngưỡng và số phút gắn cờ (k = 2) chỉ trên Phase I |
| 2 | Lô train (80 %), xóa ngẫu nhiên 10 % ô rồi học | 288 lô valid **không trùng lô nào** với train, 2 kịch bản mất dữ liệu | Trung bình và hiệp phương sai chỉ học trên train |
| 3 | Mỗi lần chia: 4/5 số lô | 1/5 còn lại. 5 phần × 5 lần chia, lô cùng nhóm không bị tách | Chuẩn hóa, chọn biến và chọn độ phạt **làm lại trong từng phần**. Không dùng yield hay kết quả vi sinh làm biến (đó là kết quả của chính lô) |
| 4 | Toàn bộ 1.440 lô | Khoảng tin cậy 95 % so với đáp án bộ sinh | Đây là bài **ước lượng và so sánh**, không phải dự báo, nên dùng toàn bộ dữ liệu là đúng |

### 1.2. Con số kiểm tra

**Bài 1 – Giám sát dây chuyền (Hình 1, 2)**
- Báo nhầm theo phút:
  - T²: 0,26 % trên Phase II, đúng với mức 0,27 % đã đặt.
  - Cách cũ (3 sigma từng cảm biến): 1,6 %, tức nhiều gấp khoảng 6 lần.
- Báo nhầm theo lô: T² gắn cờ 4 % số lô đạt, cách cũ 5 %.
- Lỗi giả lập chèn vào dữ liệu chưa thấy:

  | Lỗi giả lập | T² bắt được | 3 sigma bắt được |
  |---|---|---|
  | Lệch 1 cảm biến | 46 % số lô | 18 % số lô |
  | Tổ hợp lạ (nhiệt UHT cao, nhiệt gia nhiệt thấp) | **100 %** số lô | 30 % số lô |

- Phase II có 367 phút báo động. **46/1.192 lô** cần kiểm tra thiết bị, khoảng 1 lô mỗi 3 ngày.
  - Cảm biến góp vào báo động nhiều nhất: `flow_rate` (91 lần), `preheat_temp` (72), `uht_temp` (64).
- Khi cảm biến thiếu dữ liệu (26.942 phút), tỉ lệ báo nhầm vẫn 0,25 %. Thiếu dữ liệu không làm hệ thống báo loạn.
- **Giới hạn:**
  - T² **không đoán được lô hỏng vi sinh**: AUC 0,50, ngang tung đồng xu. Trong 46 lô bị gắn cờ chỉ có 1 lô lỗi.
  - Đây không phải mô hình hỏng. Lô hỏng trong dữ liệu đến từ chất lượng sữa vào và nhiệt UHT trung bình của cả lô, không đến từ dao động bất thường theo phút. Việc đoán lô hỏng do Bài 3 làm.

**Bài 2 – Điền dữ liệu cảm biến bị mất (Hình 3, 4)**
- Sai số (RMSE, đơn vị z-score, càng nhỏ càng tốt):

  | Kịch bản | EM | Điền trung bình | Nội suy theo thời gian |
  |---|---|---|---|
  | Valid, mất ngẫu nhiên 10 % | **0,855** | 1,001 | 0,810 |
  | Valid, mất liền 10–15 phút | **0,843** | 1,008 | 0,862 |

- Dải 95 % chứa giá trị thật 95,3 % và 95,0 % số lần. Dải tin cậy đáng tin.
- Cách điền cho từng cảm biến:
  - Khi đang mất: dùng EM cho cả 7 cảm biến.
  - Khi đã có tín hiệu lại: `flow_rate`, `power_kw`, `preheat_temp` nên nội suy giữa hai đầu, vì nội suy chính xác hơn hẳn với các biến thay đổi chậm.
- Quy tắc an toàn: mất `uht_temp` quá 5 phút thì **giữ lô**. Nhiệt UHT quyết định tiệt trùng, nên không được thay số thật bằng số ước tính.
  - Con số 86/288 lô bị giữ là trong **kịch bản thử** cố ý làm mất dữ liệu ở mọi lô. Đó không phải tần suất ngoài thực tế.
- EM hội tụ sau 6 vòng. Log-likelihood không giảm qua các vòng, tức thuật toán chạy đúng.

**Bài 3 – Rủi ro lô lỗi (Hình 9, 10)**
- AUC ngoài mẫu **0,859** (khoảng 0,816–0,900). Lặp 5 cách chia: 0,856 ± 0,004, rất ổn định.
- Kiểm k % số lô rủi ro cao nhất thì bắt được bao nhiêu lô lỗi:

  | Kiểm | 5 % | 10 % | **20 %** | 30 % | 50 % |
  |---|---|---|---|---|---|
  | Lô kiểm mỗi ngày (trung bình) | 0,4 | 0,8 | **1,6** | 2,4 | 4,0 |
  | Mô hình bắt được | 22 | 36 | **50** | 55 | 66 |
  | Chọn ngẫu nhiên bắt được | 3 | 7 | 14 | 20 | 34 |

- Ngưỡng kiểm theo chi phí:
  - Bỏ sót 1 lô lỗi = 5.518 USD (10.000 lít × giá sữa quy từ GDT).
  - Kiểm 1 lô = 500 USD (con số ví dụ).
  - Kết quả: kiểm khi xác suất ≥ 0,094. Có **236 lô nhãn Cao** (≈1,3 lô/ngày, ngày nhiều nhất 4 lô), bắt 47/68 lô lỗi.
- Tìm lại đáp án: hệ số nhiệt UHT −6,07 (đáp án −8) và độ chua +8,09 (đáp án +7,5) đều nằm trong khoảng tin cậy 95 %.
- **Giới hạn:**
  - Xác suất chỉ khớp thực tế gần đúng (Hosmer–Lemeshow p = 0,047). Nhóm rủi ro cao nhất dự báo 20 %, thực tế 25 %.
  - L1 giữ 9 biến, một vài biến không có trong cơ chế thật. Không nên đọc hệ số từng biến như nguyên nhân.

**Bài 4 – Hao hụt ra tiền (Hình 5–8)**
- Yield kỳ vọng:
  - Hệ số độ béo 8,11 (khoảng 7,36–8,87; đáp án 8): **đúng**.
  - Hệ số đạm 2,97 (khoảng 1,24–4,70; đáp án 5): **trượt**. Đây là chỗ duy nhất không tìm lại được đáp án.
- So sánh nhóm:
  - Dây chuyền 2 thấp hơn dây chuyền 1 **0,67 điểm** (khoảng 0,50–0,83; đáp án 0,8), sau khi đã trừ ảnh hưởng của chất lượng sữa vào.
  - Ca sáng/chiều và loại sản phẩm: không khác biệt. Đúng với đáp án.
- Tiền mất:
  - 14,41 triệu lít vào, 827.070 lít mất (5,7 %) ≈ 459.354 USD.
  - Do lô lỗi: 40.514 lít ≈ 22.471 USD.
  - Dây chuyền 2 mất thêm 47.896 lít ≈ **26.604 USD** so với nếu chạy như dây chuyền 1.

### 1.3. Sự toàn vẹn của kết quả (kết quả có lặp lại được, có bị “làm đẹp” không)

| Kiểm tra | Kết quả |
|---|---|
| Kiểm thử tự động (`pytest`) | 46/46 qua (17 của Bài 1–2, 11 của Bài 3–4, 18 của phần SPC) |
| Đối chiếu số với bản mô tả (`scripts/verify_statistical_models.py`) | 28/28 ĐẠT |
| Chạy lại 2 lần liên tiếp | Kết quả giống hệt nhau, vì đã cố định seed, kể cả trong sklearn |
| Ghép Phần 2 vào | Kết quả Bài 1–2 không đổi so với lúc bạn Phần 1 tự chạy |
| Lô train và lô kiểm tra | Không trùng lô nào (Bài 2: `batch_overlap = 0`). Bài 1 tách theo tháng |
| IRLS tự viết | Trùng kết quả với statsmodels (có test riêng) |
| Chỗ không tốt | Ghi thẳng trong báo cáo: hệ số đạm trượt đáp án, xác suất hiệu chỉnh sát ngưỡng, T² không đoán được lô hỏng |

---

## 2. Bài toán có thực tế không, dữ liệu có phù hợp không

### 2.1. Tính thực tế của nghiệp vụ

| Bài | Ngoài nhà máy thật có việc này không | Dữ liệu cần có thì nhà máy có sẵn không |
|---|---|---|
| 1 | Có. Phòng vận hành luôn cần biết dây chuyền có lệch không. Giám sát nhiều biến cùng lúc là chuẩn trong ngành (SPC đa biến) | Có. Cảm biến SCADA/PLC ghi theo phút hoặc theo giây |
| 2 | Có. Cảm biến rớt mạng, hỏng đầu đo xảy ra thường xuyên. Quy tắc “mất nhiệt UHT thì giữ lô” đúng với tư duy an toàn thực phẩm (HACCP: nhiệt tiệt trùng là điểm kiểm soát tới hạn) | Có, cùng nguồn với Bài 1 |
| 3 | Có. Kiểm vi sinh tốn tiền và tốn 5–7 ngày ủ mẫu, nên nhà máy chỉ kiểm theo mẫu. Chọn đúng lô để kiểm giúp tiết kiệm và giảm lô hỏng lọt ra thị trường | Phần lớn có: độ chua sữa vào (đo ở khâu nhận sữa), nhiệt UHT, áp đồng hóa. Cần nhà máy cung cấp **kết quả kiểm vi sinh theo lô** để làm nhãn |
| 4 | Có. Hao hụt là chỉ số mà giám đốc nhà máy theo dõi hàng tuần. Quy ra tiền giúp ưu tiên việc cần sửa | Có: lít vào, lít ra (MES), độ béo và đạm sữa vào (phòng thí nghiệm) |

**Nguồn dữ liệu ngoài:**
- **GDT** (giá sữa bột thế giới) dùng để quy lít sang tiền. Khi có giá thu mua thật của nhà máy thì thay vào; web đã có ô nhập giá.
- **FAO** (chỉ số giá sữa) chỉ dùng làm bối cảnh. Chỉ số tăng 123,3 → 134,0 trong 6 tháng, tức mỗi lít mất ngày càng đắt.
- **openFDA** không đưa vào 4 bài. Dữ liệu thu hồi sản phẩm của Mỹ không gắn được với lô của nhà máy, nên chỉ nên dùng làm ví dụ minh họa hậu quả khi lô lỗi lọt ra thị trường.

### 2.2. Dữ liệu hiện tại có đủ để làm không

**Đủ để chứng minh phương pháp, chưa đủ để cam kết con số thực tế.**

| Điểm mạnh | Điểm yếu cần nói trước khi xin dữ liệu thật |
|---|---|
| 180 ngày, 10,4 triệu dòng cảm biến: đủ lớn để tách học/kiểm tra nghiêm túc | Dữ liệu **mô phỏng**. Kết quả chỉ cho thấy quy trình đúng, chưa nói được độ chính xác trên nhà máy thật |
| Có đáp án biết trước, nên kiểm tra được mô hình có tìm ra đúng nguyên nhân không. Dữ liệu thật không cho phép điều này | Tỉ lệ lô lỗi 4,7 % cao hơn nhiều so với nhà máy UHT thật (thường dưới 1 %) |
| Có đủ các loại dữ liệu: cảm biến theo phút, chất lượng sữa vào, yield, cờ lỗi, giá thị trường | Chỉ có 2 dây chuyền, 2 ca, 3 sản phẩm. Nhà máy thật có thể nhiều hơn |
| Có mất dữ liệu cảm biến giống thực tế (26.942 phút) | Giá GDT là giá sữa bột thế giới, không phải giá thu mua ở Việt Nam |

**Cần xin khách hàng khi có dữ liệu thật** (để bài toán chạy được ngay):
1. Cảm biến theo phút của các dây chuyền UHT, ít nhất 3 tháng. Bài 1 cần 1 tháng “máy chạy tốt” để học chuẩn.
2. Bảng lô: mã lô, dây chuyền, ca, sản phẩm, thời gian bắt đầu và kết thúc, lít vào, lít ra.
3. Chất lượng sữa vào theo lô: độ béo, đạm, độ chua.
4. Kết quả kiểm vi sinh theo lô, kể cả lô đạt. Nếu lô lỗi rất hiếm, Bài 3 cần đủ khoảng **60–120 lô lỗi** mới tin cậy được, tức có thể là nhiều tháng dữ liệu.
5. Giá thu mua sữa và chi phí một lần kiểm vi sinh. Hai số này thay cho giá GDT và con số 500 USD ví dụ.

---

## 3. Người quản lý đọc biểu đồ như thế nào và chỉ đạo ra sao

> Người quản lý **không cần biết** T², EM, Logistic hay AUC là gì. Mỗi biểu đồ dưới đây được giải thích theo 3 câu: **Nhìn thấy gì → Nghĩa là gì → Giao việc cho ai, làm gì**.
>
> Không phải hình nào cũng dành cho quản lý. Bảng sau chia rõ:

| Hình | Dành cho | Lý do |
|---|---|---|
| fig02, fig05, fig07, fig08, fig10 và bảng `defect_ranking.csv` | **Quản lý** (đưa lên web) | Trả lời trực tiếp “có vấn đề gì, ở đâu, mất bao nhiêu, làm gì” |
| fig01, fig03, fig04, fig06, fig09 | Hội đồng duyệt, nhóm kỹ thuật | Chứng minh mô hình đúng. Quản lý không cần đọc, chỉ cần biết “đã được kiểm tra” |

### 3.1. Bài 1 – “Đèn báo dây chuyền”

**Hình 2 (`fig02_t2_bat_loi.png`): cột xanh và cột cam theo 3 tình huống**
- **Nhìn thấy:**
  - Với lô bình thường, hai cột đều thấp (4–5 %): hệ thống ít báo nhầm.
  - Khi máy lệch, cột xanh (hệ thống mới) cao hơn hẳn cột cam (cách cũ): 46 % so với 18 %, và **100 % so với 30 %**.
- **Nghĩa là:**
  - Hệ thống mới bắt được những lỗi mà cách xem từng đồng hồ riêng lẻ bỏ qua. Ví dụ: nhiệt UHT hơi cao trong khi nhiệt gia nhiệt hơi thấp. Từng đồng hồ vẫn trong ngưỡng, nhưng kết hợp lại là bất thường.
  - Đây là hình để quản lý **tin vào đèn báo**, không phải hình xem hằng ngày.
- **Trên web hằng ngày quản lý sẽ thấy:**
  - Đèn xanh/đỏ cho từng dây chuyền.
  - Danh sách lô bị gắn cờ (`lo_can_kiem_tra_phase2.csv`), mỗi lô có lý do. Ví dụ: *“T² vượt ngưỡng 56 phút, chủ yếu do flow_rate”*.
- **Chỉ đạo:**
  - Đèn đỏ kèm tên cảm biến: giao **tổ bảo trì** kiểm tra đúng thiết bị đó trong ca. Ví dụ:
    - `flow_rate`: bơm, van.
    - `preheat_temp`: bộ trao đổi nhiệt.
    - `homo_press`: máy đồng hóa.
  - **Không** ra lệnh hủy lô chỉ vì đèn đỏ. Bài 1 báo *máy chạy lạ*, không báo *lô hỏng*. Muốn biết lô có cần kiểm vi sinh không thì xem Bài 3.
  - Một dây chuyền đỏ nhiều ngày liền, cùng một cảm biến: lên lịch bảo trì lớn hoặc hiệu chuẩn lại cảm biến.
  - Nhịp bình thường là khoảng 1 lô bị gắn cờ mỗi 3 ngày. Nếu một tuần có nhiều hơn hẳn mức đó thì là dấu hiệu dây chuyền xuống cấp.

### 3.2. Bài 2 – “Khi cảm biến mất tín hiệu”

Hình 3, 4 là hình kỹ thuật. Quản lý không đọc hai hình này; họ dùng **quy tắc** mà hai hình chứng minh là an toàn.

- **Trên web quản lý sẽ thấy:**
  - Khi một cảm biến mất tín hiệu, ô của cảm biến đó chuyển sang chữ *“ước tính”*, hiện con số ước tính và khoảng dao động 95 %.
  - Nếu cảm biến mất là `uht_temp` và mất quá 5 phút, lô hiện nhãn **GIỮ LÔ**.
- **Nghĩa là:**
  - Mất tín hiệu ở các cảm biến phụ (lưu lượng, công suất, áp suất…): dây chuyền vẫn chạy được, hệ thống tự điền số. Hình 4 chứng minh số điền chính xác hơn cách cũ khoảng 16 %. Đèn báo của Bài 1 vẫn hoạt động bình thường.
  - Mất nhiệt UHT: không được đoán. Nhiệt này quyết định sữa có được tiệt trùng hay không.
- **Chỉ đạo:**
  - **GIỮ LÔ:**
    - Kho giữ lô đó lại, không xuất.
    - Phòng QA lấy mẫu kiểm vi sinh trước khi cho xuất.
    - Bảo trì sửa đầu đo nhiệt UHT ngay.
  - Cảm biến phụ mất tín hiệu: giao bảo trì sửa trong ca. Không cần dừng dây chuyền.
  - Một cảm biến mất tín hiệu nhiều lần trong tuần: thay đầu đo.
  - Hằng tháng, xem danh sách *“cảm biến hay mất tín hiệu nhất”* để lên kế hoạch mua thiết bị thay thế.

### 3.3. Bài 3 – “Hôm nay kiểm vi sinh lô nào”

Đây là bài **quản lý dùng hằng ngày** và là điểm mạnh nhất khi trình bày.

**Hình 10 (`fig10_defect_gain.png`): đường xanh cong lên phía trên đường chéo xám**
- **Nhìn thấy:**
  - Trục ngang: kiểm bao nhiêu phần trăm số lô. Trục dọc: bắt được bao nhiêu phần trăm số lô lỗi.
  - Đường xanh (chọn theo hệ thống) nằm cao hơn hẳn đường xám (chọn ngẫu nhiên).
  - Kiểm 20 % số lô bắt được 74 % lô lỗi (50/68). Kiểm 50 % bắt được 97 %.
- **Nghĩa là:**
  - Không cần kiểm hết. Kiểm những lô hệ thống xếp đầu là bắt được phần lớn lô lỗi.
  - Khoảng cách giữa đường xanh và đường xám chính là giá trị mà hệ thống mang lại.
- **Dùng để quyết định ngân sách kiểm:**

  | Phòng QA kiểm được… | …thì bắt được khoảng |
  |---|---|
  | ≈ 1 lô/ngày | một nửa số lô lỗi |
  | ≈ 2 lô/ngày | ba phần tư |
  | 4 lô/ngày | gần hết |

  Quản lý chọn mức phù hợp với nhân lực và chi phí phòng thí nghiệm.

**Bảng xếp hạng lô trong ngày (`defect_ranking.csv`), phần chính trên web**
- **Nhìn thấy:**
  - Mỗi ngày một danh sách lô xếp từ rủi ro cao đến thấp.
  - Mỗi lô có nhãn **Cao / Trung bình / Thấp**, ô “nên kiểm” có hoặc không, và lý do bằng lời. Ví dụ: *“Độ chua sữa vào cao hơn bình thường (6,78 so với trung bình 6,50)”*.
- **Nghĩa là:**
  - Nhãn **Cao**: theo chi phí hiện tại, kiểm lô này rẻ hơn rủi ro để lọt. Trung bình khoảng 1,3 lô/ngày.
  - Nhãn **Thấp** (883/1.440 lô): rất ít lô lỗi (8 lô), có thể chỉ lấy mẫu định kỳ.
- **Chỉ đạo:**
  - Đầu ca, **phòng QA** lấy mẫu vi sinh các lô nhãn Cao. Còn dư năng lực thì kiểm tiếp lô Trung bình theo thứ tự.
  - Kho **tạm giữ** lô nhãn Cao cho tới khi có kết quả vi sinh.
  - Lý do là “độ chua sữa vào cao”: giao **bộ phận thu mua / nhận sữa**:
    - Kiểm tra trang trại nào đưa sữa đó.
    - Siết tiêu chuẩn nhận sữa, hoặc xử lý sữa đó riêng.
    Lỗi nằm ở **đầu vào**, không phải ở dây chuyền.
  - Lý do là “nhiệt UHT thấp hơn bình thường”: giao **vận hành** kiểm tra cài đặt nhiệt và bộ trao đổi nhiệt.
  - Nếu chi phí kiểm hoặc giá sữa thay đổi, quản lý nhập số mới trên web. Ngưỡng tự tính lại: giá sữa tăng thì mỗi lô lọt đắt hơn, hệ thống sẽ đề nghị kiểm nhiều lô hơn.

**Hình 9 (`fig09_defect_roc_cost_calibration.png`)** dành cho hội đồng. Khung giữa có thể đưa lên web dưới dạng một câu:
- “Kiểm hết” tốn khoảng 720.000 USD.
- “Không kiểm lô nào” tốn khoảng 375.000 USD do lô lỗi lọt ra.
- Kiểm theo ngưỡng của hệ thống tốn khoảng **240.000 USD**, thấp nhất trong ba cách.

Các con số này tính với chi phí ví dụ. Có số thật của nhà máy thì con số sẽ khác, nhưng cách so sánh giữ nguyên.

### 3.4. Bài 4 – “Mất bao nhiêu sữa, mất ở đâu”

**Hình 8 (`fig08_yield_loss_weekly.png`): cột theo tuần, phần xanh và phần đỏ**
- **Nhìn thấy:**
  - Mỗi tuần mất khoảng 30.000 lít.
  - Phần xanh là hao hụt thông thường của quy trình. Phần đỏ là sữa mất do lô lỗi.
  - Tuần 12/05 cột cao nhất (≈35.000 lít) và phần đỏ lớn.
- **Nghĩa là:**
  - Phần lớn hao hụt là hao hụt “thường ngày”, chưa phải do lô lỗi. Đây là chỗ có tiền để tiết kiệm.
  - Tuần nào phần đỏ lớn là tuần có nhiều lô hỏng.
- **Chỉ đạo:**
  - Họp giao ban hằng tuần, xem cột tuần vừa rồi:
    - Cao hơn mức bình thường (~30.000 lít): yêu cầu trưởng ca giải trình.
    - Phần đỏ lớn: yêu cầu QA báo cáo các lô lỗi tuần đó, rồi đối chiếu với lý do trong bảng Bài 3.
  - Trên web, cột có thể chuyển sang USD (`yield_loss_weekly_usd.csv`) theo giá sữa nhập vào.

**Hình 7 (`fig07_yield_groups.png`): các chấm có thanh ngang, mỗi khung là một cách chia**
- **Nhìn thấy:**
  - Khung `line_id`: dây chuyền 2 nằm bên trái vạch 0, dây chuyền 1 bên phải, hai thanh **không chồng nhau**. Dây chuyền 2 kém hơn thật.
  - Khung ca (`shift_code`) và sản phẩm (`sku_id`): các thanh đều cắt qua vạch 0. Không khác biệt.
  - Khung trang trại (`farm_id`): sữa Mộc Châu béo nhất, Củ Chi ít béo nhất.
- **Cách đọc đơn giản:**
  - Thanh ngang **không cắt** vạch 0 hoặc **không chồng** lên thanh khác: khác biệt thật.
  - Thanh cắt qua vạch 0: khác biệt có thể do ngẫu nhiên, đừng tốn công tìm.
- **Chỉ đạo:**
  - Giao **bảo trì + kỹ sư công nghệ** khảo sát dây chuyền 2. Đây là khoảng 26.600 USD/6 tháng, đã trừ ảnh hưởng của chất lượng sữa. Nên kiểm tra:
    - Rò rỉ.
    - Lượng sữa xả khi đổi sản phẩm hoặc khi rửa CIP.
    - Cài đặt chiết rót.
  - **Không** đổ lỗi cho ca chiều hay ca sáng, cũng không cho loại sản phẩm: dữ liệu cho thấy không khác.
  - Gửi khung trang trại cho **thu mua**: trang trại có sữa béo hơn cho yield cao hơn. Dùng khi đàm phán giá hoặc phân bổ sữa cho sản phẩm cần độ béo cao.

**Hình 5 (`fig05_yield_monitor.png`): đường yield từng lô, chấm đỏ là báo động**
- **Nhìn thấy:**
  - Mỗi dây chuyền một khung. Đường xám ở giữa là yield bình thường, khoảng 94,8 % cho dây chuyền 1 và 94,1 % cho dây chuyền 2.
  - Đường cam đứt là giới hạn dưới. Chấm đỏ là lô yield bất thường: 76 lô ở dây chuyền 1, 54 lô ở dây chuyền 2.
- **Nghĩa là:**
  - Chấm đỏ rơi xuống dưới 90 % gần như luôn là lô lỗi (đối chiếu Hình 6, các dấu × đỏ).
  - Nhiều chấm đỏ dồn sát nhau, như cuối khung dây chuyền 2, là dấu hiệu dây chuyền đang xấu đi, không phải lỗi lẻ.
- **Chỉ đạo:**
  - Chấm đỏ lẻ: trưởng ca ghi nhận nguyên nhân vào sổ ca.
  - Chấm đỏ dồn cụm: dừng lại xem xét dây chuyền đó trong tuần (bảo trì + công nghệ).

**Hình 6 (`fig06_yield_expected.png`)** dành cho hội đồng, có một ý quản lý nên biết:
- Khung trái cho thấy sữa càng béo thì yield càng cao.
- Vì vậy hệ thống chấm yield **so với mức đáng lẽ đạt được** với loại sữa đó. Ca nhận sữa gầy sẽ không bị trách oan.

### 3.5. Lịch dùng gợi ý cho quản lý

| Khi nào | Xem gì | Giao cho ai |
|---|---|---|
| Đầu mỗi ca | Bảng xếp hạng lô (Bài 3) + nhãn GIỮ LÔ (Bài 2) | QA lấy mẫu, kho giữ lô |
| Trong ca, khi có đèn đỏ | Đèn dây chuyền + tên cảm biến (Bài 1) | Bảo trì kiểm tra thiết bị đó |
| Giao ban hằng tuần | Hình 8 (lít/tiền mất trong tuần), Hình 5 (chấm đỏ dồn cụm) | Trưởng ca giải trình, QA báo cáo lô lỗi |
| Hằng tháng | Hình 7 (dây chuyền, trang trại), Hình 10 (có cần tăng/giảm số lô kiểm) | Kỹ sư công nghệ, thu mua, trưởng phòng QA |

---

## 4. Ghi chú cho TV7 (web)

- Không đưa nguyên các hình kỹ thuật lên trang của quản lý: fig01, fig03, fig04, fig06, khung trái và khung phải của fig09. Đặt chúng ở trang “Phương pháp”.
- Đổi tên kỹ thuật sang lời thường:
  - T² → “mức bất thường của dây chuyền”.
  - AUC → “độ chính xác xếp hạng”.
  - `flow_rate` → “lưu lượng”. Bảng tên tiếng Việt có sẵn trong `FEATURE_LABELS` của `config.py`.
- Hai hình có chú thích đè lên dữ liệu, nên vẽ lại trên web:
  - fig06: chú thích che chấm `fat_in`.
  - fig08: chú thích che cột các tuần cuối.
- Mọi con số USD hiện kèm câu: *“tính theo giá tham chiếu, nhập giá thật của nhà máy để cập nhật”*.
