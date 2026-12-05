"""Bài 1 trong chDB phải cho đúng T² như công thức numpy của TV6."""
import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from olap_engineering import t2_chdb

COLS = ["uht_temp", "preheat_temp", "homo_press_stage1", "homo_press_stage2",
        "flow_rate", "conductivity", "power_kw"]


def _params_file(tmp_path, k=2):
    rng = np.random.default_rng(0)
    a = rng.normal(size=(7, 7))
    sigma = a @ a.T + 7 * np.eye(7)
    mu = np.array([140.0, 80.0, 180.0, 40.0, 5000.0, 4.8, 75.0])
    path = tmp_path / "monitoring_t2.json"
    path.write_text(json.dumps({
        "variables": COLS, "alpha": 0.0027, "limit_chi2_full": 21.84639107125362,
        "rule_lo_can_kiem_tra": {"k": k},
        "mu_original": dict(zip(COLS, mu)), "sigma_original": sigma.tolist(),
    }), encoding="utf-8")
    return path, mu, sigma


def test_load_params_inverts_sigma(tmp_path):
    path, mu, sigma = _params_file(tmp_path)
    p = t2_chdb.load_params(path)
    assert p["cols"] == COLS and p["k"] == 2
    np.testing.assert_allclose(p["sigma_inv"] @ sigma, np.eye(7), atol=1e-10)
    np.testing.assert_allclose(p["mu"], mu)


def test_array_literal_keeps_full_precision():
    lit = t2_chdb._array([[0.1, 1 / 3]])
    assert lit == "[[0.10000000000000001, 0.33333333333333331]]"


def test_sql_mentions_every_sensor(tmp_path):
    p = t2_chdb.load_params(_params_file(tmp_path)[0])
    sql = t2_chdb.score_sql(p)
    for c in COLS:
        assert f"avg({c})" in sql and f"isNotNull({c})" in sql


@pytest.fixture
def engine(tmp_path):
    pytest.importorskip("chdb")
    from olap_engineering.chdb_analytics_engine import ChdbAnalyticsEngine
    from olap_engineering.star_schema import create_table_sql

    eng = ChdbAnalyticsEngine(str(tmp_path / "t2.chdb"))
    eng.query("CREATE DATABASE IF NOT EXISTS dairy")
    for table in ("fact_sensor_telemetry", "fact_batch_production", "dim_batch", "dim_line", "dim_date"):
        eng.query(create_table_sql(table))
    return eng


def _load_fixture(eng, mu, sigma):
    """Lô 1 (tháng 1, Phase I) và lô 2, 3 (tháng 2, Phase II); mỗi lô 4 phút × 3 giây."""
    rng = np.random.default_rng(1)
    sd = np.sqrt(np.diag(sigma))
    plan = {1: (20250110, 0.0), 2: (20250210, 0.0), 3: (20250211, 6.0)}  # lô 3 lệch flow_rate 6 sd
    rows, expected = [], {}
    for key, (date_key, shift) in plan.items():
        day = datetime.strptime(str(date_key), "%Y%m%d").replace(tzinfo=timezone.utc)
        for minute in range(4):
            x = rng.multivariate_normal(mu, sigma)
            if minute >= 1:
                x[4] += shift * sd[4]
            for s in range(3):  # 3 giây giống nhau → trung bình phút = x
                ts = day + timedelta(hours=1, minutes=minute, seconds=s)
                vals = ", ".join(repr(float(v)) for v in (x[1], x[0], x[2], x[3], x[4], x[5], x[6]))
                rows.append(f"('{ts:%Y-%m-%d %H:%M:%S}', {date_key}, 0, 1, {key}, {vals}, 0)")
            expected[(key, minute)] = x
        eng.query(f"INSERT INTO dairy.fact_batch_production (batch_key, date_key, start_time_key, line_key, "
                  f"product_key, batch_defect_flag, n_readings, n_anomalies) VALUES ({key}, {date_key}, 0, 1, 1, 0, 12, 0)")
        eng.query(f"INSERT INTO dairy.dim_batch (batch_key, batch_id) VALUES ({key}, 'B{key}')")
        eng.query(f"INSERT INTO dairy.dim_date (date_key, full_date, day, month, quarter, year, day_of_week, "
                  f"is_weekend) VALUES ({date_key}, '{day:%Y-%m-%d}', 1, 1, 1, 2025, 1, 0)")
    eng.query("INSERT INTO dairy.dim_line VALUES (1, 'LINE_UHT_1')")
    eng.query("INSERT INTO dairy.fact_sensor_telemetry (timestamp, date_key, time_key, line_key, batch_key, "
              "preheat_temp, uht_temp, homo_press_stage1, homo_press_stage2, flow_rate, conductivity, "
              "power_kw, is_anomaly_flag) VALUES " + ", ".join(rows))
    return expected


def test_chdb_t2_matches_numpy(engine, tmp_path):
    path, mu, sigma = _params_file(tmp_path)
    params = t2_chdb.load_params(path)
    expected = _load_fixture(engine, mu, sigma)
    out = t2_chdb.build(engine, params)

    got = engine.query("SELECT batch_key, minute, t2, contrib, phase FROM dairy.t2_minute ORDER BY batch_key, minute")
    inv = np.linalg.inv(sigma)
    for i, row in got.iterrows():
        x = expected[(int(row["batch_key"]), i % 4)].astype(np.float32).astype(float)  # Gold lưu Float32
        d = x - mu
        assert row["t2"] == pytest.approx(d @ inv @ d, rel=1e-9)
        np.testing.assert_allclose(row["contrib"], d * (inv @ d), rtol=1e-9, atol=1e-12)
    assert set(got.loc[got["batch_key"] == 1, "phase"]) == {"Phase I"}

    lots = engine.query("SELECT batch_key, n_signals, can_kiem_tra, cam_bien_gop_nhieu_nhat FROM dairy.t2_lo "
                        "ORDER BY batch_key").set_index("batch_key")
    assert list(lots.index) == [2, 3]                       # chỉ Phase II
    assert lots.loc[3, "n_signals"] >= 2 and bool(lots.loc[3, "can_kiem_tra"])
    assert lots.loc[3, "cam_bien_gop_nhieu_nhat"] == "flow_rate"
    assert out["n_lo_can_kiem_tra"] == int(lots["can_kiem_tra"].sum())

    detail = t2_chdb.lot_minutes(engine, "B3", params)
    assert len(detail) == 4 and "pct_flow_rate" in detail.columns
