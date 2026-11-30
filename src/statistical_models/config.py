"""Cấu hình chung: biến của từng bài toán, tham số thuật toán."""

YEAR = 2025          # phạm vi: lô năm 2025 có n_readings > 0
SEED = 5425

# --- Bài 1: giám sát dây chuyền / lô cần kiểm tra (Hotelling T²) ---
DEFECT_TARGET = "batch_defect_flag"  # chỉ để đối chiếu, Phase I bỏ các lô lỗi
T2_ALPHA = 0.0027          # cùng tỉ lệ báo động giả với giới hạn 3 sigma
T2_PHASE1_MONTHS = (1,)    # Phase I (train): tháng 01, giống TV5
T2_BATCH_MAX_FLAG_RATE = 0.05  # chọn k để ≤ 5 % lô Phase I bị gắn cờ
T2_FAULT_SHIFT_SD = 2.0    # lỗi giả lập: lệch 2 sd
T2_FAULT_MINUTES = 15      # trong 15 phút liền
# --- Bài 2: điền dữ liệu cảm biến bị mất (EM) ---
EM_HOLD_SENSOR = "uht_temp"   # điểm kiểm soát tới hạn: không xuất lô bằng số ước lượng
EM_HOLD_MAX_MINUTES = 5       # mất UHT quá số phút này thì giữ lô, kiểm vi sinh
SENSOR_VARS = ("uht_temp", "preheat_temp", "homo_press_stage1", "homo_press_stage2",
               "flow_rate", "conductivity", "power_kw")
EM_SAMPLE_ROWS = 3000
EM_MISSING_RATE = 0.10
EM_MAX_ITER = 500
EM_TOL = 1e-8
EM_OUTAGES_PER_BATCH = 2              # kịch bản mất tín hiệu: mỗi lô valid có 2 cảm biến mất liền một đoạn
EM_OUTAGE_MIN, EM_OUTAGE_MAX = 10, 15  # độ dài đoạn mất tín hiệu (phút), theo kế hoạch TV6
EM_VALID_FRACTION = 0.2   # 20 % số lô làm tập valid (chia theo batch_key, các phút của một lô không bị tách)

# =====================================================================================================
# Phần 2: rủi ro lô lỗi (Bài 3) và hao hụt ra tiền (Bài 4). DEFECT_TARGET đã khai báo ở trên.
# =====================================================================================================
DEDUP_KEYS = ("fat_in", "protein_in", "acidity_sh", "yield_recovery_pct", "batch_defect_flag")
GROUP_COL = "group_id"     # lô trùng 5 giá trị MES là bản sao; dữ liệu 180 ngày: mỗi lô một nhóm
CV_REPEATS = 5             # lặp kiểm định chéo với 5 cách chia khác nhau

# --- Bài 3: rủi ro lô lỗi (Logistic, MLE bằng IRLS) ---
# Ứng viên: mọi biến đo được TRƯỚC khi có kết quả lô. Không đưa yield và microbiology_status vào:
# chúng là kết quả của chính lô lỗi (rò rỉ nhãn). Logistic L1 tự chọn biến bên trong vòng kiểm định chéo.
DEFECT_FEATURES = (
    "uht_temp_avg", "uht_temp_std", "uht_temp_min", "uht_temp_max", "flow_rate_avg", "power_kwh",
    "homo_press1_avg", "n_anomalies", "fat_in", "protein_in", "acidity_sh", "thi_index", "humidity_avg_pct",
)
DEFECT_TRUTH_FEATURES = ("uht_temp_avg", "acidity_sh")  # cấu trúc đúng theo docs/ground_truth.md
DEFECT_CV_SPLITS = 5
DEFECT_INNER_SPLITS = 4
DEFECT_L1_CS = (0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1.0, 2.0, 5.0)
DEFECT_N_BOOT = 2000
DEFECT_COST_MISS = 10.0    # chỉ dùng khi không có giá GDT: bỏ sót 1 lô lỗi tốn gấp 10 lần kiểm 1 lô
DEFECT_COST_INSPECT = 1.0
HL_GROUPS = 10

# --- Bài 4: hao hụt ra tiền (1A giám sát yield, 1B yield kỳ vọng, 1C so sánh nhóm, 1D quy ra lít) ---
YIELD_TARGET = "yield_recovery_pct"
YIELD_LOW_THRESHOLD = 90.0                     # ngưỡng nghiệp vụ: yield dưới 90 % là phải xem lại lô
YIELD_EWMA_LAMBDA = 0.2
YIELD_MILK_FEATURES = ("fat_in", "protein_in")  # chỉ biến về nguyên liệu (nhà máy không chỉnh được trong ca)
YIELD_GROUP_FACTORS = ("line_id", "shift_code", "sku_id")  # độ béo còn được so theo farm_id

# --- Quy ra tiền và ra quyết định (business.py) ---
# Khoảng 7.400 lít sữa tươi (12,8 % chất khô) làm ra 1 tấn sữa bột nguyên kem WMP (97 % chất khô). Xấp xỉ.
WMP_LITRES_PER_TONNE = 7400.0
DEFECT_INSPECT_COST_USD = 500.0   # ví dụ chi phí kiểm thêm 1 lô; web cho quản lý tự nhập
GAIN_FRACTIONS = (0.05, 0.10, 0.20, 0.30, 0.50)
FEATURE_LABELS = {  # tên dễ hiểu để viết lý do rủi ro trên web
    "uht_temp_avg": "Nhiệt UHT trung bình", "uht_temp_std": "Độ dao động nhiệt UHT",
    "uht_temp_min": "Nhiệt UHT thấp nhất", "uht_temp_max": "Nhiệt UHT cao nhất",
    "flow_rate_avg": "Lưu lượng", "power_kwh": "Điện năng", "homo_press1_avg": "Áp suất đồng hóa cấp 1",
    "n_anomalies": "Số lần cảm biến báo bất thường", "fat_in": "Độ béo sữa vào", "protein_in": "Độ đạm sữa vào",
    "acidity_sh": "Độ chua sữa vào", "thi_index": "Chỉ số nóng ẩm THI", "humidity_avg_pct": "Độ ẩm không khí",
}
