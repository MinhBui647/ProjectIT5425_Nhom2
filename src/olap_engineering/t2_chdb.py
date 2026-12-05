"""Bài 1 (Hotelling T²) chạy trong chDB: chấm điểm từng phút và tìm lô cần kiểm tra bằng SQL (TV4 + TV6).

TV6 học µ, Σ trên Phase I và lưu ở models/monitoring_t2.json. Module này KHÔNG học lại: chỉ đọc
tham số đó, rồi để chDB làm phần nặng trên ~10 triệu dòng cảm biến:

    1. gom 1 Hz → trung bình theo phút của 7 cảm biến (GROUP BY trên bảng cột)
    2. T² = (x − µ)ᵀ Σ⁻¹ (x − µ) và đóng góp từng cảm biến, tính bằng hàm mảng ngay trong SQL
    3. lô Phase II có ≥ k phút vượt ngưỡng χ² → cần kiểm tra thiết bị

Kết quả nằm trong chính database của chDB để truy vấn lại tức thì:
    dairy.t2_minute   một dòng một phút (T², vượt ngưỡng, đóng góp, cảm biến chính)
    dairy.t2_lo       một dòng một lô (số phút vượt, T² lớn nhất, cảm biến chính, cần kiểm tra)

Chạy trong container OLAP (chDB không có bản Windows):
    python -m olap_engineering.t2_chdb --build --check          # chấm điểm + đối chiếu với Python của TV6
    python -m olap_engineering.t2_chdb --lots                   # danh sách lô cần kiểm tra
    python -m olap_engineering.t2_chdb --lot BATCH_20250213_03_LINE_UHT_1   # 120 phút của một lô
    python -m olap_engineering.t2_chdb --export data/04_bi      # Parquet cho Power BI (TV7)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

DB = "dairy"
DEFAULT_PARAMS = Path("models/monitoring_t2.json")
DEFAULT_REFERENCE = Path("reports/models/lo_can_kiem_tra_phase2.csv")
YEAR = 2025               # cùng phạm vi với statistical_models.config.YEAR
PHASE1_MONTHS = (1,)      # cùng statistical_models.config.T2_PHASE1_MONTHS
LOCAL_TZ = "Asia/Ho_Chi_Minh"   # dữ liệu lưu UTC; bảng chi tiết lô hiện giờ địa phương


# ---------------------------------------------------------------- tham số

def load_params(path: str | Path = DEFAULT_PARAMS) -> dict:
    """Đọc µ, Σ, ngưỡng và k do TV6 lưu; tính sẵn Σ⁻¹ để nhúng vào SQL."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    cols = list(raw["variables"])
    mu = np.array([raw["mu_original"][c] for c in cols], float)
    sigma = np.array(raw["sigma_original"], float)
    if sigma.shape != (len(cols), len(cols)):
        raise ValueError(f"sigma_original phải là ma trận {len(cols)}×{len(cols)}")
    return {
        "cols": cols,
        "mu": mu,
        "sigma_inv": np.linalg.inv(sigma),
        "limit": float(raw["limit_chi2_full"]),
        "k": int(raw["rule_lo_can_kiem_tra"]["k"]),
        "alpha": float(raw["alpha"]),
    }


def _array(values) -> str:
    """Mảng số → literal ClickHouse, giữ đủ 17 chữ số để không lệch ngưỡng."""
    values = np.asarray(values, float)
    if values.ndim == 2:
        return "[" + ", ".join(_array(row) for row in values) + "]"
    return "[" + ", ".join(format(float(v), ".17g") for v in values) + "]"


# ---------------------------------------------------------------- SQL

def minute_sql(cols: list[str], year: int = YEAR, db: str = DB) -> str:
    """Trung bình theo phút của từng lô; chỉ giữ phút đủ cả 7 cảm biến (giống dropna của TV6)."""
    avgs = ",\n               ".join(f"avg({c}) AS {c}" for c in cols)
    complete = " AND ".join(f"isNotNull({c})" for c in cols)
    return f"""
        SELECT batch_key, minute, n, [{", ".join(f"toFloat64(assumeNotNull({c}))" for c in cols)}] AS x
        FROM (
            SELECT assumeNotNull(batch_key) AS batch_key,
                   toStartOfMinute(timestamp) AS minute,
                   count() AS n,
               {avgs}
            FROM {db}.fact_sensor_telemetry
            WHERE batch_key IS NOT NULL AND toYear(timestamp) = {year}
            GROUP BY batch_key, minute
        )
        WHERE {complete}"""


def score_sql(params: dict, year: int = YEAR, phase1_months=PHASE1_MONTHS, db: str = DB) -> str:
    """T² từng phút: d = x − µ, w = Σ⁻¹ d, đóng góp c_j = d_j·w_j, T² = Σ c_j."""
    cols = params["cols"]
    names = "[" + ", ".join(f"'{c}'" for c in cols) + "]"
    months = ", ".join(str(m) for m in phase1_months)
    return f"""
        WITH {_array(params["mu"])} AS mu,
             {_array(params["sigma_inv"])} AS sigma_inv,
             {names} AS sensor_names
        SELECT m.batch_key AS batch_key,
               m.minute AS minute,
               m.n AS n_readings,
               if(intDiv(f.date_key, 100) % 100 IN ({months}), 'Phase I', 'Phase II') AS phase,
               m.x AS x,
               arrayMap((xi, mi) -> xi - mi, m.x, mu) AS d,
               arrayMap(row -> arraySum(arrayMap((s, dj) -> s * dj, row, d)), sigma_inv) AS w,
               arrayMap((di, wi) -> di * wi, d, w) AS contrib,
               arraySum(contrib) AS t2,
               t2 > {params["limit"]!r} AS signal,
               sensor_names[indexOf(contrib, arrayMax(contrib))] AS top_sensor,
               arrayMax(contrib) / t2 AS top_share
        FROM ({minute_sql(cols, year, db)}) AS m
        INNER JOIN {db}.fact_batch_production AS f ON f.batch_key = m.batch_key"""


def lot_sql(params: dict, db: str = DB) -> str:
    """Một dòng một lô Phase II, cùng quy tắc với TV6: cảm biến chính = cảm biến đứng đầu
    nhiều phút vượt ngưỡng nhất (hòa thì lấy cảm biến xuất hiện trước)."""
    return f"""
        WITH per_sensor AS (
            SELECT batch_key, top_sensor, count() AS c, min(minute) AS first_minute
            FROM {db}.t2_minute
            WHERE phase = 'Phase II' AND signal
            GROUP BY batch_key, top_sensor
        ),
        main_sensor AS (
            SELECT batch_key,
                   argMax(top_sensor, (c, -toUnixTimestamp(first_minute))) AS cam_bien_gop_nhieu_nhat
            FROM per_sensor GROUP BY batch_key
        )
        SELECT t.batch_key AS batch_key,
               t.n_minutes, t.n_signals, t.t2_max, t.t2_mean,
               s.cam_bien_gop_nhieu_nhat AS cam_bien_gop_nhieu_nhat,
               b.batch_id AS batch_id, l.line_id AS line_id, d.full_date AS full_date,
               f.batch_defect_flag AS batch_defect_flag,
               t.n_signals >= {params["k"]} AS can_kiem_tra,
               if(can_kiem_tra,
                  concat('T² vượt ngưỡng ', toString(t.n_signals), ' phút, chủ yếu do ', s.cam_bien_gop_nhieu_nhat),
                  '') AS ly_do
        FROM (
            SELECT batch_key, count() AS n_minutes, countIf(signal) AS n_signals,
                   max(t2) AS t2_max, avg(t2) AS t2_mean
            FROM {db}.t2_minute WHERE phase = 'Phase II'
            GROUP BY batch_key
        ) AS t
        LEFT JOIN main_sensor AS s ON s.batch_key = t.batch_key
        INNER JOIN {db}.fact_batch_production AS f ON f.batch_key = t.batch_key
        LEFT JOIN {db}.dim_batch AS b ON b.batch_key = t.batch_key
        LEFT JOIN {db}.dim_line AS l ON l.line_key = f.line_key
        LEFT JOIN {db}.dim_date AS d ON d.date_key = f.date_key"""


# ---------------------------------------------------------------- dựng và truy vấn

def build(engine, params: dict, year: int = YEAR, db: str = DB) -> dict:
    """Chấm điểm toàn bộ một lần, lưu thành bảng để các truy vấn sau chạy ngay."""
    q = engine.query
    q(f"DROP TABLE IF EXISTS {db}.t2_lo")
    q(f"DROP TABLE IF EXISTS {db}.t2_minute")
    q(f"""CREATE TABLE {db}.t2_minute
          ENGINE = MergeTree ORDER BY (batch_key, minute)
          AS {score_sql(params, year, db=db)}""")
    q(f"""CREATE TABLE {db}.t2_lo
          ENGINE = MergeTree ORDER BY batch_key
          AS {lot_sql(params, db)}""")
    return summary(engine, db)


def summary(engine, db: str = DB) -> dict:
    row = engine.query(f"""
        SELECT countIf(phase = 'Phase II') AS n_minutes_phase2,
               countIf(phase = 'Phase II' AND signal) AS n_signals_phase2,
               uniqExactIf(batch_key, phase = 'Phase II') AS n_batches_phase2
        FROM {db}.t2_minute""").iloc[0]
    n_lots = int(engine.query(f"SELECT countIf(can_kiem_tra) AS n FROM {db}.t2_lo")["n"].iloc[0])
    top = engine.query(f"""
        SELECT top_sensor, count() AS n FROM {db}.t2_minute
        WHERE phase = 'Phase II' AND signal GROUP BY top_sensor ORDER BY n DESC, top_sensor""")
    return {
        "n_batches_phase2": int(row["n_batches_phase2"]),
        "n_minutes_phase2": int(row["n_minutes_phase2"]),
        "n_signals_phase2": int(row["n_signals_phase2"]),
        "n_lo_can_kiem_tra": n_lots,
        "top_sensor_counts": dict(zip(top["top_sensor"], top["n"].astype(int))),
    }


def lots_to_check(engine, db: str = DB) -> pd.DataFrame:
    """Danh sách lô cần kiểm tra thiết bị, nặng nhất trước."""
    return engine.query(f"""
        SELECT batch_id, line_id, full_date, n_signals, t2_max, cam_bien_gop_nhieu_nhat,
               batch_defect_flag, ly_do
        FROM {db}.t2_lo WHERE can_kiem_tra
        ORDER BY n_signals DESC, t2_max DESC""")


def lot_minutes(engine, batch_id: str, params: dict, db: str = DB) -> pd.DataFrame:
    """Từng phút của một lô: T², vượt ngưỡng, % đóng góp từng cảm biến (cho drill-through)."""
    shares = ",\n               ".join(
        f"round(contrib[{i + 1}] / t2 * 100, 1) AS pct_{c}" for i, c in enumerate(params["cols"]))
    values = ",\n               ".join(
        f"round(x[{i + 1}], 3) AS {c}" for i, c in enumerate(params["cols"]))
    safe = batch_id.replace("'", "''")
    return engine.query(f"""
        SELECT toTimeZone(m.minute, '{LOCAL_TZ}') AS minute, round(m.t2, 3) AS t2, m.signal AS signal, m.top_sensor AS top_sensor,
               {values},
               {shares}
        FROM {db}.t2_minute AS m
        INNER JOIN {db}.dim_batch AS b ON b.batch_key = m.batch_key
        WHERE b.batch_id = '{safe}'
        ORDER BY minute""")


def compare_with_python(engine, reference: str | Path = DEFAULT_REFERENCE, db: str = DB) -> dict:
    """Đối chiếu từng lô với lo_can_kiem_tra_phase2.csv do TV6 tính bằng numpy."""
    ref = pd.read_csv(reference, encoding="utf-8-sig")
    ref["batch_key"] = ref["batch_key"].astype(int)
    sql = engine.query(f"""
        SELECT batch_key, n_minutes, n_signals, t2_max, cam_bien_gop_nhieu_nhat, can_kiem_tra
        FROM {db}.t2_lo""")
    sql["batch_key"] = sql["batch_key"].astype(int)
    m = ref.merge(sql, on="batch_key", how="outer", suffixes=("_py", "_sql"), indicator=True)
    both = m[m["_merge"] == "both"]
    flagged = both["can_kiem_tra_py"].astype(bool)
    diff_signals = both[both["n_signals_py"].astype(int) != both["n_signals_sql"].astype(int)]
    diff_flag = both[both["can_kiem_tra_py"].astype(bool) != both["can_kiem_tra_sql"].astype(bool)]
    diff_top = both[flagged & (both["cam_bien_gop_nhieu_nhat_py"] != both["cam_bien_gop_nhieu_nhat_sql"])]
    return {
        "n_lo_python": int(len(ref)),
        "n_lo_chdb": int(len(sql)),
        "lo_chi_co_mot_ben": int((m["_merge"] != "both").sum()),
        "lo_lech_so_phut_vuot": int(len(diff_signals)),
        "lo_lech_can_kiem_tra": int(len(diff_flag)),
        "lo_lech_cam_bien_chinh": int(len(diff_top)),
        "t2_max_lech_lon_nhat": float((both["t2_max_py"] - both["t2_max_sql"]).abs().max()),
        "chi_tiet_lech": diff_signals[["batch_key", "n_signals_py", "n_signals_sql"]].head(10)
                         .to_dict("records"),
        "khop_hoan_toan": bool(len(diff_signals) == len(diff_flag) == len(diff_top) == 0
                               and (m["_merge"] == "both").all()),
    }


def export(engine, out_dir: str | Path, params: dict, db: str = DB) -> list[Path]:
    """Parquet cho Power BI: t2_lo (một dòng một lô) và t2_minute (một dòng một phút, tách cột)."""
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    cols = params["cols"]
    flat = ", ".join(
        [f"round(contrib[{i + 1}], 4) AS c_{c}" for i, c in enumerate(cols)]
        + [f"x[{i + 1}] AS {c}" for i, c in enumerate(cols)])
    jobs = {
        "t2_lo.parquet": f"SELECT * FROM {db}.t2_lo",
        # Parquet không giữ múi giờ: gio_vn là giờ Việt Nam ghi dưới dạng "giờ đồng hồ" để Power BI hiện đúng 12:00.
        "t2_minute.parquet": f"""
            SELECT m.batch_key AS batch_key, b.batch_id AS batch_id, l.line_id AS line_id,
                   toDateTime(toString(toTimeZone(m.minute, '{LOCAL_TZ}')), 'UTC') AS gio_vn,
                   m.phase AS phase, m.n_readings AS n_readings, m.t2 AS t2, m.signal AS signal,
                   {params["limit"]!r} AS nguong, m.top_sensor AS top_sensor, m.top_share AS top_share,
                   {flat.replace("contrib[", "m.contrib[").replace("x[", "m.x[")}
            FROM {db}.t2_minute AS m
            INNER JOIN {db}.fact_batch_production AS f ON f.batch_key = m.batch_key
            LEFT JOIN {db}.dim_batch AS b ON b.batch_key = m.batch_key
            LEFT JOIN {db}.dim_line AS l ON l.line_key = f.line_key""",
    }
    written = []
    for name, sql in jobs.items():
        path = out / name
        engine.query(f"INSERT INTO FUNCTION file('{path.as_posix()}', Parquet) {sql} "
                     "SETTINGS engine_file_truncate_on_insert = 1")
        written.append(path)
    return written


# ---------------------------------------------------------------- CLI

def main() -> None:
    from olap_engineering.chdb_analytics_engine import DEFAULT_DB_PATH, ChdbAnalyticsEngine

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--params", default=str(DEFAULT_PARAMS))
    ap.add_argument("--db-path", default=DEFAULT_DB_PATH)
    ap.add_argument("--build", action="store_true", help="chấm T² mọi phút, lưu dairy.t2_minute và dairy.t2_lo")
    ap.add_argument("--check", action="store_true", help="đối chiếu với kết quả Python của TV6")
    ap.add_argument("--reference", default=str(DEFAULT_REFERENCE))
    ap.add_argument("--lots", action="store_true", help="in danh sách lô cần kiểm tra")
    ap.add_argument("--lot", help="in từng phút của một lô (batch_id)")
    ap.add_argument("--export", metavar="DIR", help="ghi Parquet cho Power BI")
    a = ap.parse_args()

    params = load_params(a.params)
    engine = ChdbAnalyticsEngine(a.db_path)
    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 30)
    if a.build:
        print(json.dumps(build(engine, params), ensure_ascii=False, indent=2))
    if a.check:
        print(json.dumps(compare_with_python(engine, a.reference), ensure_ascii=False, indent=2, default=str))
    if a.lots:
        print(lots_to_check(engine).to_string(index=False))
    if a.lot:
        print(lot_minutes(engine, a.lot, params).to_string(index=False))
    if a.export:
        for path in export(engine, a.export, params):
            print(f"Saved {path}")


if __name__ == "__main__":
    main()
