# Smart Dairy Factory Data Lakehouse
**Giám sát thông minh dây chuyền sữa tiệt trùng UHT: từ chất lượng lô đến hiệu suất sản xuất**

Dự án môn IT5425 xây dựng một nền tảng dữ liệu hoàn chỉnh cho nhà máy sữa UHT. Hệ thống đi từ dữ liệu cảm biến, dữ liệu sản xuất và dữ liệu thị trường, qua kiến trúc Lakehouse nhiều tầng, đến các phân tích thống kê trả lời trực tiếp những câu hỏi vận hành của người quản lý nhà máy.

---

## Nhà máy nhận được gì

| Câu hỏi của quản lý | Hệ thống trả lời bằng | Kết quả nổi bật |
|---|---|---|
| Dây chuyền có đang chạy khác thường không? | Giám sát đa biến Hotelling T² theo từng phút | Phát hiện **100 %** số lô có lỗi dạng “tổ hợp lạ” giữa các cảm biến, so với 30 % của cách theo dõi từng cảm biến riêng lẻ; báo nhầm chỉ 0,26 % số phút |
| Cảm biến mất tín hiệu thì xử lý ra sao? | Điền dữ liệu bằng thuật toán EM, kèm quy tắc giữ lô an toàn | Sai số thấp hơn cách điền trung bình **16 %**, dải tin cậy 95 % chứa giá trị thật đúng 95 % số lần |
| Hôm nay nên kiểm vi sinh lô nào? | Hồi quy logistic, chọn biến bằng L1, ngưỡng theo chi phí | Kiểm **20 %** số lô bắt được **74 %** lô lỗi (50/68), gấp 3,6 lần chọn ngẫu nhiên |
| Mất bao nhiêu sữa, bao nhiêu tiền, ở đâu? | Hồi quy yield kỳ vọng, ANOVA + Tukey, quy đổi theo giá GDT | Chỉ ra dây chuyền 2 thất thoát thêm khoảng **26.600 USD / 6 tháng** sau khi đã loại ảnh hưởng của chất lượng sữa |

Bên cạnh đó, phân hệ **Kiểm soát quá trình thống kê (SPC)** theo dõi dây chuyền bằng biểu đồ X̄–S, I–MR, CUSUM, EWMA, luật Nelson và đánh giá năng lực quá trình.

---

## Báo cáo trực quan hóa (Power BI)

- **Xem báo cáo trực tuyến:** [Smart Dairy – Storytelling (Power BI Web)](https://app.powerbi.com/reportEmbed?reportId=19dbbae2-119c-49f7-8798-759795f20b20&autoAuth=true&ctid=06f1b89f-07e8-464f-b408-ec1b45703f31)
- **Tệp nguồn Power BI:** `powerbi/Smart Dairy - Storytelling.pbip` (và bản `.pbix` trong thư mục `powerbi/`)

---

## Kiến trúc

```mermaid
flowchart LR
    subgraph SRC[Nguồn dữ liệu]
        S1[Cảm biến dây chuyền UHT]
        S2[MES / LIMS]
        S3[Open-Meteo · GDT · FAO · openFDA]
        S4[USDA<br/>lưu trữ tham chiếu]
    end

    subgraph LAKE[Lakehouse]
        B[(Bronze<br/>Parquet + checksum<br/>MinIO)]
        G{{Quản trị chất lượng<br/>contract · Great Expectations<br/>ngoại lai · quarantine}}
        SV[(Silver<br/>Delta Lake<br/>MinIO)]
        GD[(Gold<br/>Star Schema<br/>Parquet)]
    end

    subgraph ANA[Phân tích]
        CH[(chDB<br/>OLAP)]
        SPC[SPC]
        ML[Mô hình thống kê]
    end

    S1 & S2 & S3 --> B --> G --> SV --> GD
    S4 --> B
    GD --> CH
    GD -->|fact_sensor_telemetry| SPC & ML
    CH -->|batch_features| SPC & ML
    AF([Apache Airflow]) -.điều phối.-> B & G & SV
    G -.lineage.-> MQ([OpenLineage / Marquez])
```

| Tầng | Vai trò | Công nghệ |
|---|---|---|
| **Bronze** | Lưu dữ liệu thô, bất biến, có checksum để kiểm toàn vẹn | MinIO, Parquet |
| **Quản trị chất lượng** | Kiểm định theo data contract, phát hiện ngoại lai, cách ly bản ghi lỗi, quality gate | Great Expectations, Hampel, rolling z-score |
| **Silver** | Dữ liệu sạch, có phiên bản, đọc lại được mọi thời điểm (time travel) | Delta Lake |
| **Gold** | Mô hình hình sao phục vụ phân tích | Polars, Parquet |
| **OLAP** | Truy vấn phân tích tốc độ cao, materialized view theo phút | chDB (ClickHouse nhúng) |
| **Điều phối** | Tự động hoá luồng ingest, kiểm định, snapshot và bảo trì | Apache Airflow, Docker Compose |
| **Lineage** | Truy vết nguồn gốc dữ liệu qua từng bước | OpenLineage, Marquez |

---

## Dữ liệu

- **Dữ liệu nhà máy:** 180 ngày, 2 dây chuyền UHT, **1.440 lô sản xuất**, **10,4 triệu** số đo cảm biến tần suất 1 Hz (nhiệt độ UHT, nhiệt gia nhiệt, áp suất đồng hoá, lưu lượng, độ dẫn điện, công suất), cùng chất lượng sữa vào và kết quả kiểm nghiệm từng lô. Dữ liệu được sinh theo cơ chế có đáp án biết trước ([ground truth](docs/ground_truth.md)), nhờ đó mọi mô hình đều được kiểm chứng có tìm lại đúng nguyên nhân hay không.
- **Dữ liệu bên ngoài**, thu thập tự động bằng crawler:

| Nguồn | Nội dung | Dùng để |
|---|---|---|
| [Open-Meteo](https://open-meteo.com/) | Thời tiết tại 5 trang trại | Đánh giá ảnh hưởng của stress nhiệt (THI) |
| [Global Dairy Trade](https://www.globaldairytrade.info/) | Giá sữa bột thế giới | Quy lượng sữa thất thoát ra tiền |
| [FAO](https://www.fao.org/worldfoodsituation/foodpricesindex/) | Chỉ số giá thực phẩm | Bối cảnh thị trường |
| [USDA](https://www.ams.usda.gov/market-news) | Báo cáo thị trường sữa | Lưu trữ tại Bronze làm nguồn tham chiếu thị trường |
| [openFDA](https://open.fda.gov/) | Thu hồi thực phẩm | Minh hoạ hậu quả khi lô lỗi lọt ra thị trường |

---

## Bắt đầu nhanh

Yêu cầu: **Docker Desktop** (Linux containers) và **Git**.

```powershell
git clone https://github.com/MinhBui647/ProjectIT5425_Nhom2.git
cd ProjectIT5425_Nhom2

docker build -f infra/Dockerfile.storage -t smart-dairy-storage .
docker build -f infra/Dockerfile.olap -t dairy-olap infra

# Hai hàm tiện dụng cho PowerShell
function dr    { docker run --rm -v "${PWD}:/w" -w /w -e PYTHONPATH=/w/src -e FACTORY_TIMEZONE=UTC smart-dairy-storage @args }
function dolap { docker run --rm -v "${PWD}:/work" -v dairy-chdb:/chdb dairy-olap @args }
```

### Chạy toàn bộ luồng dữ liệu

```powershell
# 1. Thu thập dữ liệu ngoài -> Bronze
docker run --rm -v "${PWD}:/w" -w /w/src -e PYTHONPATH=/w/src smart-dairy-storage python -m crawling_ingestion.run_crawlers

# 2. Sinh dữ liệu nhà máy 180 ngày -> Bronze
dr python -m lakehouse_storage.generate_mes_data --date 2025-01-01 --days 180 --seed 5425 --write-bronze --bronze-root data/01_bronze_vault --output-dir data/synthetic

# 3. Nghiệm thu Bronze
dr python scripts/verify_mes_dataset.py --bronze-root data/01_bronze_vault --mapping-file data/synthetic/batch_farm_map.json --start-date 2025-01-01 --days 180 --seed 5425 --output reports/mes_generator/acceptance.json

# 4. Quản trị chất lượng: Bronze -> Silver
dr python -m data_governance.run_governance --tables sensor_telemetry,mes_lims,weather,market_prices,market_indices,food_recalls --bronze-root data/01_bronze_vault --silver-root data/02_silver_curated --no-lineage

# 5. Dựng tầng Gold (Star Schema)
dr python -m olap_engineering.build_marts --silver-root data/02_silver_curated --out data/03_gold_marts

# 6. Nạp chDB và xuất bảng đặc trưng theo lô
dolap python -m olap_engineering.chdb_analytics_engine --build --export-features --gold-dir data/03_gold_marts

# 7. Kiểm soát quá trình thống kê (SPC)
dr python -m manufacturing_spc.run_spc --source parquet --out reports/spc

# 8. Mô hình thống kê (4 bài toán)
dr python -m statistical_models.run_models

# 9. Đối chiếu kết quả (28 mục kiểm tra)
dr python scripts/verify_statistical_models.py
```

### Điều phối tự động bằng Airflow

```powershell
Copy-Item infra/airflow.env.example infra/airflow.env
docker compose --env-file infra/airflow.env -p lakehouse-demo -f infra/docker-compose.lakehouse.yml up -d --build
docker compose -p lakehouse-demo -f infra/docker-compose.lakehouse.yml exec -T airflow-scheduler airflow dags unpause lakehouse_pipeline
docker compose -p lakehouse-demo -f infra/docker-compose.lakehouse.yml exec -T airflow-scheduler airflow dags trigger lakehouse_pipeline
```

Giao diện Airflow: <http://localhost:28080> · MinIO: <http://localhost:29000>

### Truy vấn dữ liệu phân tích

```powershell
docker run --rm -it -v "${PWD}:/work" -v dairy-chdb:/chdb dairy-olap python -m olap_engineering.chdb_shell
```

```sql
SHOW TABLES FROM dairy;
SELECT count() FROM dairy.fact_sensor_telemetry;
```

### Kiểm thử

```powershell
dr python -m pytest tests -q
```

Khoảng **700 test** tự động bao phủ mọi phân hệ, từ lưu trữ, quản trị chất lượng đến SPC và mô hình thống kê.

---

## Cấu trúc thư mục

```text
├── dags/                     # Airflow DAG: pipeline dữ liệu và bảo trì
├── docs/                     # Tài liệu thiết kế, vận hành, phân tích
├── huongdan/                 # Hướng dẫn thu thập từng nguồn dữ liệu ngoài
├── infra/                    # Dockerfile, Docker Compose, cấu hình môi trường
├── scripts/                  # Script nghiệm thu dữ liệu và kết quả
├── src/
│   ├── crawling_ingestion/   # Crawler Open-Meteo, GDT, FAO, USDA, openFDA
│   ├── lakehouse_storage/    # Bronze, Silver, bộ sinh dữ liệu, mock API, bảo trì
│   ├── data_governance/      # Contract, kiểm định, ngoại lai, quarantine, lineage
│   ├── lakehouse_pipeline/   # Các bước pipeline dùng cho Airflow
│   ├── olap_engineering/     # Gold Star Schema, chDB, truy vấn phân tích
│   ├── manufacturing_spc/    # Kiểm soát quá trình thống kê
│   └── statistical_models/   # Hotelling T², EM, logistic, phân tích yield
├── tests/                    # Kiểm thử tự động
├── reports/                  # Bảng, hình và báo cáo kết quả
└── models/                   # Tham số mô hình đã huấn luyện
```

---

## Tài liệu

| Chủ đề | Tài liệu |
|---|---|
| Cơ chế sinh dữ liệu và đáp án | [ground_truth.md](docs/ground_truth.md) |
| Demo Lakehouse đến tầng Silver | [storage_demo.md](docs/storage_demo.md) |
| Giải thích code theo từng task | [lakehouse_code_walkthrough.md](docs/lakehouse_code_walkthrough.md) |
| Airflow và vận hành | [lakehouse_airflow.md](docs/lakehouse_airflow.md) |
| Phiên bản dữ liệu và time travel | [data_versioning.md](docs/data_versioning.md) |
| Vận hành và khôi phục | [storage_operations.md](docs/storage_operations.md) |
| Đo hiệu năng lưu trữ | [storage_benchmark.md](docs/storage_benchmark.md) |
| Mock API đa nguồn | [mock_server.md](docs/mock_server.md) |
| Storage API | [API_REFERENCE.md](src/lakehouse_storage/API_REFERENCE.md) |
| Quản trị chất lượng dữ liệu | [data_governance/README.md](src/data_governance/README.md) |
| SPC | [manufacturing_spc/README.md](src/manufacturing_spc/README.md) |
| Mô hình thống kê | [statistical_models/README.md](src/statistical_models/README.md) |
