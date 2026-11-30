"""Chạy: pytest tests/test_statistical_models.py"""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from statistical_models import config as cfg  # noqa: E402
from statistical_models import data  # noqa: E402
from statistical_models.em_missing import (  # noqa: E402
    band_coverage, choose_fill_method, conditional_impute, conditional_impute_sd, em_mvn, fit_final,
    interpolate_in_batch, mcar_mask, mean_impute, observed_loglik, outage_action, outage_mask, run_em_experiment)
from statistical_models.hotelling import (  # noqa: E402
    choose_k, detection_check, inject_fault, run_hotelling, run_monitoring, t2_scores, univariate_signal)
from statistical_models.run_models import run  # noqa: E402

def _fake_gold(n_batches=120, minutes=6, seed=0):
    """Gold giả: lô trải trên tháng 01–03 (Phase I/II), mỗi lô có drift chung cho các cảm biến."""
    rng = np.random.default_rng(seed)
    rows, sensor = [], []
    for key in range(1, n_batches + 1):
        day, month = 1 + (key % 28), 1 + (key % 3)
        rows.append({"batch_key": key, "batch_id": f"B{key}", "date_key": 20250000 + 100 * month + day,
                     "line_id": f"LINE_UHT_{1 + key % 2}", "batch_defect_flag": int(key % 8 == 0),
                     "n_readings": 7200.0})
        drift, n = rng.normal(0, .1), minutes * 60
        t0 = pd.Timestamp(2025, month, day, tz="UTC") + pd.Timedelta(hours=key % 8)
        sensor.append(pd.DataFrame({
            "batch_key": key, "timestamp": t0 + pd.to_timedelta(np.arange(n), unit="s"),
            "uht_temp": rng.normal(140 + drift, .8, n), "preheat_temp": rng.normal(80 + drift, .5, n),
            "homo_press_stage1": rng.normal(180 + drift, 3, n), "homo_press_stage2": rng.normal(40 + drift, 1, n),
            "flow_rate": rng.normal(5000 + 10 * drift, 80, n), "conductivity": rng.normal(4.8 + .1 * drift, .1, n),
            "power_kw": rng.normal(75 + drift, 2, n)}))
    return pd.concat(sensor, ignore_index=True), pd.DataFrame(rows)

def test_split_by_group_has_no_overlap():
    g = np.repeat(np.arange(50), 10)
    tr, va = data.split_by_group(g, 0.2, seed=0)
    assert not set(g[tr]) & set(g[va]) and len(np.unique(g[va])) == 10 and (tr ^ va).all()

def _mvn(n=2000, seed=4):
    rng = np.random.default_rng(seed)
    A = rng.normal(size=(5, 5))
    cov = A @ A.T / 5 + np.eye(5) * 0.2
    return rng.multivariate_normal(np.zeros(5), cov, n), cov, rng

def test_em_without_missing_gives_sample_moments():
    X, _, _ = _mvn(300)
    r = em_mvn(X)
    np.testing.assert_allclose(r.mu, X.mean(0), atol=1e-10)
    np.testing.assert_allclose(r.sigma, np.cov(X, rowvar=False, ddof=0), atol=1e-10)

def test_em_beats_mean_imputation_and_loglik_monotone():
    X, cov, rng = _mvn()
    mask = mcar_mask(X.shape, 0.1, rng)
    assert not mask.all(axis=1).any()
    Xn = np.where(mask, np.nan, X)
    r = em_mvn(Xn)
    assert r.converged and np.all(np.diff(r.history) >= -1e-8)
    rmse_em = np.sqrt(np.mean((r.filled[mask] - X[mask]) ** 2))
    rmse_mean = np.sqrt(np.mean((mean_impute(Xn)[mask] - X[mask]) ** 2))
    assert rmse_em < 0.9 * rmse_mean
    np.testing.assert_allclose(r.sigma, cov, atol=0.25)
    # tham số EM cho log-likelihood quan sát được cao hơn tham số của điền trung bình
    mi = mean_impute(Xn)
    ll_mi = observed_loglik(Xn, mask, mi.mean(0), np.cov(mi, rowvar=False, ddof=0))
    assert r.history[-1] > ll_mi

def test_conditional_impute_matches_em_fill():
    X, _, rng = _mvn(800)
    Xn = np.where(mcar_mask(X.shape, 0.15, rng), np.nan, X)
    r = em_mvn(Xn)
    np.testing.assert_allclose(conditional_impute(Xn, r.mu, r.sigma), r.filled, atol=1e-12)
    assert not np.isnan(r.filled).any()

def test_em_experiment_train_valid_split_by_batch():
    rng = np.random.default_rng(8)
    n_batch, per = 100, 30
    drift = np.repeat(rng.normal(0, 1, (n_batch, 1)), per, axis=0)  # drift chung theo lô -> các biến tương quan
    cols = list(cfg.SENSOR_VARS)
    vals = drift + rng.normal(0, 0.7, (n_batch * per, len(cols)))
    minutes = pd.DataFrame(vals, columns=cols).assign(batch_key=np.repeat(np.arange(n_batch), per),
                                                      minute=np.tile(np.arange(per), n_batch))
    r = run_em_experiment(minutes, n_rows=1500)
    assert r["split"]["batch_overlap"] == 0 and r["split"]["n_batches_valid"] == 20
    rz = r["rmse_z"].set_index(["tap", "bien"])
    for scen in ("valid_mcar", "valid_mat_tin_hieu"):
        assert rz.loc[(scen, "TOAN_BO"), "EM"] < 0.8 * rz.loc[(scen, "TOAN_BO"), "trung_binh"]
        assert rz.loc[(scen, "TOAN_BO"), "noi_suy_thoi_gian"] > 0
    assert r["loglik_monotone"]

def test_run_end_to_end(tmp_path):
    s, b = _fake_gold()
    res = run(s, b, tmp_path / "reports", tmp_path / "models", figs=True, tasks=(1, 2))  # Phần 1
    for f in ("monitoring_t2.json", "em_sensor_mvn.json"):
        assert (tmp_path / "models" / f).exists(), f
    t2 = json.loads((tmp_path / "models" / "monitoring_t2.json").read_text(encoding="utf-8"))
    assert t2["train_phase1"]["months"] == list(cfg.T2_PHASE1_MONTHS) and t2["rule_lo_can_kiem_tra"]["k"] >= 1
    assert t2["train_phase1"]["n_defect_batches_excluded"] > 0                # Phase I chỉ dùng lô đạt
    assert t2["validate_phase2"]["n_batches"] + t2["train_phase1"]["n_batches"] + \
        t2["train_phase1"]["n_defect_batches_excluded"] == res["so_lo"]
    lst = pd.read_csv(tmp_path / "reports" / "lo_can_kiem_tra_phase2.csv")
    assert len(lst) == t2["validate_phase2"]["n_batches"] and "can_kiem_tra" in lst
    e = json.loads((tmp_path / "models" / "em_sensor_mvn.json").read_text(encoding="utf-8"))
    assert e["validation"]["split"]["batch_overlap"] == 0
    assert e["final_fit"]["rows"] == res["so_phut"]                    # µ, Σ bàn giao học trên toàn bộ dữ liệu
    assert set(e["fill_method"]) == set(cfg.SENSOR_VARS) and "hold_rule" in e
    act = pd.read_csv(tmp_path / "reports" / "em_hanh_dong_khi_mat_uht.csv")
    assert len(act) == e["hold_rule"]["so_lo_valid"] == e["validation"]["split"]["n_batches_valid"]
    assert (act["hanh_dong"] == "GIU_LO").sum() == e["hold_rule"]["so_lo_giu"]
    assert (tmp_path / "reports" / "em_cach_dien_tung_cam_bien.csv").exists()
    assert res["bai2_dien_du_lieu_thieu"]["loglik_khong_giam"]
    assert len(list((tmp_path / "reports" / "figures").glob("*.png"))) == 4
    # chạy riêng 1 bài thì giữ kết quả bài kia trong summary.json
    res2 = run(s, b, tmp_path / "reports", tmp_path / "models", figs=False, tasks=(1,))
    assert "bai2_dien_du_lieu_thieu" in res2

def test_t2_matches_chi2_and_contributions_sum():
    X, cov, _ = _mvn(20000, seed=11)
    sc, contrib = t2_scores(X, np.zeros(5), cov, alpha=0.01)
    assert abs(sc["signal"].mean() - 0.01) < 0.003                      # dữ liệu ổn định: báo động ≈ α
    np.testing.assert_allclose(np.nansum(contrib, 1), sc["t2"], atol=1e-9)
    Xn = X.copy()
    Xn[:, 0] = np.nan                                                   # mất 1 cảm biến: tính trên 4 chiều còn lại
    sn, _ = t2_scores(Xn, np.zeros(5), cov, alpha=0.01)
    assert (sn["n_observed"] == 4).all() and abs(sn["signal"].mean() - 0.01) < 0.003
    se, _ = t2_scores(np.full((2, 5), np.nan), np.zeros(5), cov)    # mất hết cảm biến
    assert se["t2"].isna().all() and not se["signal"].any() and (se["n_observed"] == 0).all()

def test_run_hotelling_top_sensor_and_per_batch():
    cols = list("abc")
    X = np.zeros((6, 3))
    X[1, 2] = 10.0                                                       # lô 1, phút 2: cảm biến c lệch mạnh
    minutes = pd.DataFrame(X, columns=cols).assign(batch_key=[1, 1, 1, 2, 2, 2], minute=[0, 1, 2] * 2)
    b = pd.DataFrame({"batch_key": [1, 2], "batch_id": ["B1", "B2"], "line_id": ["L1", "L2"]})
    h = run_hotelling(minutes, np.zeros(3), np.eye(3), cols, b)
    assert h["n_signals"] == 1 and h["top_sensor_counts"] == {"c": 1}
    assert h["minutes"].loc[1, "top_share"] == 1.0 and h["minutes"].loc[1, "batch_id"] == "B1"
    pb = h["per_batch"].set_index("batch_key")
    assert pb.loc[1, "n_signals"] == 1 and pb.loc[2, "n_signals"] == 0 and pb.loc[1, "t2_max"] == 100.0

def test_t2_catches_unusual_combination_better_than_3_sigma():
    _, cov, _ = _mvn(10, seed=12)
    chk = detection_check(np.zeros(5), cov, list("abcde"), n=5000)
    assert chk["t2_detection_rate"] > chk["univariate_3sigma_detection_rate"]
    assert abs(chk["false_alarm_rate"] - cfg.T2_ALPHA) < 0.003

def test_choose_k_and_inject_fault():
    assert choose_k(pd.Series([0] * 90 + [1] * 8 + [2] * 2), max_rate=0.05) == 2
    keys = np.repeat(np.arange(4), 30)
    X = np.zeros((120, 2))
    Xf, fault = inject_fault(X, keys, {1: -2.0}, np.array([1.0, 3.0]), 15, np.random.default_rng(0))
    assert fault.sum() == 60 and (Xf[fault, 1] == -6.0).all() and (Xf[:, 0] == 0).all()
    for k in range(4):                                                   # mỗi lô đúng 1 đoạn liền 15 phút
        idx = np.flatnonzero(fault[keys == k])
        assert len(idx) == 15 and np.all(np.diff(idx) == 1)
    assert univariate_signal(np.array([[0.0, 3.5], [0.0, 1.0]]), np.zeros(2), np.eye(2)).tolist() == [True, False]

def test_run_monitoring_train_phase1_validate_phase2():
    s, b = _fake_gold()
    r = run_monitoring(data.minute_means(s), b)
    assert r["phase1"]["months"] == [1] and r["phase2"]["n_batches"] > 0
    assert r["phase1"]["ti_le_lo_gan_co"] <= cfg.T2_BATCH_MAX_FLAG_RATE  # k chọn trên Phase I
    assert set(r["faults"]["phuong_phap"]) == {"Hotelling T²", "3 sigma từng cảm biến"}
    lst = r["inspection_list"]
    assert (lst["can_kiem_tra"] == (lst["n_signals"] >= r["k_t2"])).all()
    assert (lst.loc[lst["can_kiem_tra"], "ly_do"] != "").all()
    assert r["phase2"]["n_lo_can_kiem_tra"] == lst["can_kiem_tra"].sum()
    assert not set(lst["batch_key"]) & set(b.loc[b["date_key"] // 100 % 100 == 1, "batch_key"])  # chỉ lô Phase II

def test_run_monitoring_needs_phase2():
    s, b = _fake_gold()
    b1 = b[b["date_key"] // 100 % 100 == 1]
    with pytest.raises(ValueError):
        run_monitoring(data.minute_means(s[s["batch_key"].isin(b1["batch_key"])]), b1)

def test_conditional_impute_sd_and_band_coverage():
    X, cov, rng = _mvn(6000, seed=13)
    mask = mcar_mask(X.shape, 0.2, rng)
    Xn = np.where(mask, np.nan, X)
    filled, sd = conditional_impute_sd(Xn, np.zeros(5), cov)
    np.testing.assert_allclose(filled, conditional_impute(Xn, np.zeros(5), cov), atol=1e-12)
    assert (sd[~mask] == 0).all() and (sd[mask] > 0).all()
    assert 0.93 <= band_coverage(X, Xn, np.zeros(5), cov) <= 0.97       # dải 95 % chứa ≈ 95 % giá trị thật
    f_all, sd_all = conditional_impute_sd(np.full((1, 5), np.nan), np.ones(5), cov)  # mất hết: về µ, sd biên
    np.testing.assert_allclose(f_all[0], np.ones(5))
    np.testing.assert_allclose(sd_all[0], np.sqrt(np.diag(cov)))

def test_choose_fill_method_and_outage_action():
    rz = pd.DataFrame({"tap": ["valid_mat_tin_hieu"] * 3, "bien": ["a", "b", "TOAN_BO"],
                       "EM": [0.5, 0.9, 0.7], "noi_suy_thoi_gian": [0.8, 0.2, 0.5], "trung_binh": [1.0, 1.0, 1.0]})
    m = choose_fill_method(rz)
    assert set(m) == {"a", "b"} and m["a"]["sau_khi_co_tin_hieu_lai"] == "EM"
    assert m["b"]["sau_khi_co_tin_hieu_lai"] == "noi_suy" and m["b"]["khi_dang_mat"] == "EM"
    assert outage_action("uht_temp", cfg.EM_HOLD_MAX_MINUTES + 1)["action"] == "GIU_LO"
    assert outage_action("uht_temp", cfg.EM_HOLD_MAX_MINUTES)["action"] == "DIEN_VA_DANH_DAU"
    assert outage_action("flow_rate", 60)["action"] == "DIEN_VA_DANH_DAU"

def test_outage_mask_contiguous_10_to_15_minutes():
    keys = np.repeat(np.arange(12), 120)
    m = outage_mask(keys, 7, np.random.default_rng(0))
    assert not m.all(axis=1).any()
    for k in range(12):
        blk = m[keys == k]
        hit = np.flatnonzero(blk.any(axis=0))
        assert len(hit) == cfg.EM_OUTAGES_PER_BATCH                    # đúng 2 cảm biến mất tín hiệu mỗi lô
        for c in hit:
            idx = np.flatnonzero(blk[:, c])
            assert cfg.EM_OUTAGE_MIN <= len(idx) <= cfg.EM_OUTAGE_MAX
            assert np.all(np.diff(idx) == 1)                           # một đoạn liền nhau

def test_interpolate_in_batch_stays_inside_batch():
    X = np.array([[0.0], [np.nan], [2.0], [10.0], [np.nan], [np.nan]])
    out = interpolate_in_batch(X, np.array([1, 1, 1, 2, 2, 2]))
    assert out[1, 0] == 1.0 and out[4, 0] == 10.0 and out[5, 0] == 10.0   # không lấy giá trị của lô khác

def test_fit_final_on_complete_data_is_sample_moments():
    X, _, _ = _mvn(400)
    df = pd.DataFrame(X, columns=list("abcde"))
    f = fit_final(df, cols=tuple("abcde"))
    np.testing.assert_allclose(f["mu"], X.mean(0), atol=1e-10)
    np.testing.assert_allclose(f["sigma"], np.cov(X, rowvar=False, ddof=0), atol=1e-10)

# =====================================================================================================
# Phần 2: rủi ro lô lỗi (Bài 3) và hao hụt ra tiền (Bài 4)
# =====================================================================================================
from scipy.special import expit  # noqa: E402

from statistical_models import business as B  # noqa: E402
from statistical_models import yield_analysis as Y  # noqa: E402
from statistical_models.defect_model import _l1_logreg, cost_curve, group_bootstrap_auc  # noqa: E402
from statistical_models.logistic import hosmer_lemeshow, irls, roc_youden  # noqa: E402

def _fake_lots(n_groups=40, copies=3, minutes=6, seed=0):
    """Gold giả theo lô cho Bài 3, Bài 4: mỗi lô MES nhân bản `copies` lần (để thử group_id), có giá GDT."""
    rng = np.random.default_rng(seed)
    rows, sensor, key = [], [], 0
    for g in range(n_groups):
        defect = int(g % 8 == 0)
        mes = {"fat_in": rng.normal(3.5, .1), "protein_in": rng.normal(3.2, .05), "acidity_sh": rng.normal(6.5, .2),
               "yield_recovery_pct": rng.normal(88 if defect else 95, 2), "batch_defect_flag": defect}
        proc = {"uht_temp_std": rng.normal(.8, .01), "uht_temp_min": rng.normal(137 + 0.2 * defect, .25),
                "uht_temp_max": rng.normal(143, .25), "flow_rate_avg": rng.normal(5000 + 0.5 * defect, 1.0),
                "n_anomalies": rng.integers(160, 240), "n_readings": 7200.0}
        drift = rng.normal(0, .1) - 0.15 * defect   # lô lỗi có nhiệt UHT thấp hơn (giống cơ chế bộ sinh)
        for c in range(copies):
            key += 1
            day = 1 + (key % 28)
            rows.append({"batch_key": key, "batch_id": f"B{key}", "date_key": 20250100 + day, **mes, **proc,
                         "full_date": pd.Timestamp(2025, 1, day).date(), "start_time_key": 800 + 200 * c,
                         "line_id": ["LINE_UHT_1", "LINE_UHT_2"][g % 2], "shift_code": ["MORNING", "AFTERNOON"][c % 2],
                         "sku_id": ["UHT_PURE", "UHT_LOWFAT"][g % 2], "farm_id": ["BA_VI", "CU_CHI", "MOC_CHAU"][g % 3],
                         "duration_min": 120.0, "uht_temp_avg": 140 + drift, "power_kwh": rng.normal(150, 3),
                         "day_of_week": day % 7 + 1, "humidity_avg_pct": rng.normal(80, 9),
                         "thi_index": rng.normal(68, 7), "is_heat_stress": int(rng.random() < .2),
                         "gdt_smp_usd": np.nan if day < 3 else 2700 + 50 * (day > 14),
                         "gdt_wmp_usd": np.nan if day < 3 else 4000 + 100 * (day > 14), "fao_dairy_index": np.nan})
            n = minutes * 60
            t0 = pd.Timestamp(2025, 1, day, tz="UTC") + pd.Timedelta(hours=c * 2 + g % 5)
            sensor.append(pd.DataFrame({
                "batch_key": key, "timestamp": t0 + pd.to_timedelta(np.arange(n), unit="s"),
                "uht_temp": rng.normal(140 + drift, .8, n), "preheat_temp": rng.normal(80 + drift, .5, n),
                "homo_press_stage1": rng.normal(180 + drift, 3, n), "homo_press_stage2": rng.normal(40 + drift, 1, n),
                "flow_rate": rng.normal(5000 + 10 * drift, 80, n), "conductivity": rng.normal(4.8 + .1 * drift, .1, n),
                "power_kw": rng.normal(75 + drift, 2, n)}))
    b = pd.DataFrame(rows)
    s = pd.concat(sensor, ignore_index=True)
    b = b.merge(s.groupby("batch_key")["homo_press_stage1"].mean().rename("homo_press1_avg").reset_index())
    return s, b


def test_prepare_batches_groups_and_gdt():
    _, b = _fake_lots()
    prep = data.prepare_batches(b)
    assert prep["summary"]["n_batches"] == 120 and prep["summary"]["n_groups"] == 40
    assert prep["summary"]["n_defect_batches"] == 15
    assert prep["all"].groupby(cfg.GROUP_COL).size().eq(3).all()      # 3 bản sao mỗi nhóm
    assert prep["all"]["gdt_wmp_usd"].notna().all()                    # đã điền giá GDT theo phiên gần nhất


def test_usable_features_drops_nan_and_constant():
    _, b = _fake_lots(n_groups=5)
    keep, dropped = data.usable_features(b, ("protein_in", "fao_dairy_index", "n_readings", "khong_co"))
    assert keep == ["protein_in"]
    assert {d["feature"] for d in dropped} == {"fao_dairy_index", "n_readings", "khong_co"}


def _logit_data(n=600, seed=1):
    rng = np.random.default_rng(seed)
    X = np.column_stack([np.ones(n), rng.normal(size=(n, 3))])
    y = (rng.random(n) < expit(X @ np.array([-1.0, 0.8, -0.5, 0.3]))).astype(float)
    return X, y, rng.integers(0, 60, n)


def test_irls_matches_statsmodels_and_loglik_increases():
    sm = pytest.importorskip("statsmodels.api")
    X, y, _ = _logit_data()
    r = irls(X, y)
    ref = sm.Logit(y, X).fit(disp=0)
    assert r.converged and not r.separation_warning
    np.testing.assert_allclose(r.beta, ref.params, atol=1e-8)
    np.testing.assert_allclose(r.se, ref.bse, rtol=1e-6)
    assert abs(r.loglik - ref.llf) < 1e-8
    assert np.all(np.diff(r.history) >= -1e-12)


def test_irls_flags_complete_separation():
    x = np.r_[np.linspace(-2, -0.1, 20), np.linspace(0.1, 2, 20)]
    X, y = np.column_stack([np.ones(40), x]), (x > 0).astype(float)
    assert irls(X, y, max_iter=50).separation_warning


def test_hosmer_lemeshow_and_youden():
    rng = np.random.default_rng(3)
    p = rng.uniform(0.02, 0.6, 4000)
    y = (rng.random(4000) < p).astype(float)
    hl = hosmer_lemeshow(y, p)
    assert hl["df"] == 8 and hl["p_value"] > 0.001   # mô hình đúng thì không bác bỏ
    bad = hosmer_lemeshow(y, np.clip(p * 0.3, 1e-6, 1))
    assert bad["p_value"] < 1e-6                       # đánh giá thấp xác suất có hệ thống thì bị bác bỏ
    r = roc_youden(np.r_[np.zeros(50), np.ones(50)], np.r_[np.linspace(0, .4, 50), np.linspace(.6, 1, 50)])
    assert r["auc"] == 1.0 and r["sensitivity"] == 1.0 and r["specificity"] == 1.0


def test_l1_logreg_drops_noise_features():
    rng = np.random.default_rng(2)
    X = rng.normal(size=(3000, 6))
    y = (rng.random(3000) < expit(-1 + 1.5 * X[:, 0])).astype(int)   # chỉ biến 0 có tác động
    coef = _l1_logreg(0.02).fit(X, y).coef_[0]
    assert abs(coef[0]) > 0.3 and np.sum(np.abs(coef[1:]) > 1e-10) <= 2


def test_cost_threshold_and_bootstrap_auc():
    from statistical_models.defect_model import cost_curve, group_bootstrap_auc
    y = np.r_[np.zeros(80), np.ones(20)]
    p = np.r_[np.linspace(0, .5, 80), np.linspace(.4, 1, 20)]
    t, best = cost_curve(y, p, cost_miss=10, cost_inspect=1)
    assert best["cost"] == t["cost"].min() and best["fn"] <= 2
    ci = group_bootstrap_auc(y, p, np.arange(100), n_boot=300)
    assert ci["ci_low"] <= ci["auc"] <= ci["ci_high"] <= 1


def test_yield_analysis_recovers_mechanism():
    from statistical_models import yield_analysis as Y
    rng = np.random.default_rng(3)
    n = 600
    fat, prot = rng.normal(3.5, .1, n), rng.normal(3.2, .05, n)
    line = np.where(np.arange(n) % 2, "LINE_UHT_2", "LINE_UHT_1")
    y = 95 + 8 * (fat - 3.5) + 5 * (prot - 3.2) - 0.8 * (line == "LINE_UHT_2") + rng.normal(0, .5, n)
    b = pd.DataFrame({"batch_id": [f"B{i}" for i in range(n)], "batch_key": np.arange(n), "date_key": 20250101 + np.arange(n) // 8,
                      "full_date": pd.Timestamp("2025-01-01").date(), "fat_in": fat, "protein_in": prot,
                      "yield_recovery_pct": y, "batch_defect_flag": 0, "line_id": line,
                      "shift_code": "MORNING", "sku_id": "UHT_PURE", "farm_id": "BA_VI"})
    ex = Y.expected_yield(b)
    c = ex["coef_milk"].set_index("term")
    assert c.loc["fat_in", "ci_low"] < 8 < c.loc["fat_in", "ci_high"]
    g = Y.compare_groups(ex["per_batch"], b)
    tk = g["factors"]["line_id"]["tukey"].iloc[0]
    assert bool(tk["different"]) and tk["ci_low"] < -0.8 < tk["ci_high"]
    assert "note" in g["factors"]["shift_code"]


def test_business_costs_gain_and_ranking():
    from statistical_models import business as B
    b = pd.DataFrame({"batch_key": [1, 2, 3], "batch_id": ["B1", "B2", "B3"], "date_key": [20250101, 20250102, 20250103],
                      "full_date": ["2025-01-01", "2025-01-02", "2025-01-03"], "flow_rate_avg": 5000.0,
                      "duration_min": 120.0, "gdt_wmp_usd": [3700.0, 3700.0, 4440.0]})
    c = B.defect_costs(b, inspect_usd=500)
    assert c["litres_per_batch"] == 10000 and abs(c["price_usd_per_litre"] - 4440 / cfg.WMP_LITRES_PER_TONNE) < 1e-12
    assert abs(c["cost_miss_usd"] - 6000) < 1e-6 and abs(c["bayes_threshold"] - 500 / 6000) < 1e-12
    y = np.r_[np.ones(10), np.zeros(90)]
    p = np.r_[np.linspace(.9, .5, 10), np.linspace(.4, 0, 90)]
    g = B.gain_table(y, p, fractions=(0.1, 0.5))
    assert g["defects_caught"].tolist() == [10, 10] and g["pct_caught_random"].tolist() == [10.0, 50.0]
    assert B.risk_label(np.array([.5, .06, .01]), threshold=.1, base_rate=.05).tolist() == ["Cao", "Trung bình", "Thấp"]
    d = pd.DataFrame({"full_date": ["d1", "d1"], "batch_id": ["A", "B"], "uht_temp_avg": [139.0, 140.0],
                      "acidity_sh": [6.5, 6.5], "batch_defect_flag": [1, 0]})
    r = B.daily_ranking(d, np.array([.3, .02]), .1, .05, ["uht_temp_avg", "acidity_sh"],
                        {"uht_temp_avg": -1.0, "acidity_sh": 1.0}, {"uht_temp_avg": 140.0, "acidity_sh": 6.5},
                        {"uht_temp_avg": 0.1, "acidity_sh": 0.2})
    assert r["rank_in_day"].tolist() == [1, 2] and r["risk_label"].tolist() == ["Cao", "Thấp"]
    assert r["reason"].iloc[0].startswith("Nhiệt UHT trung bình thấp hơn bình thường")


def test_money_loss_and_line_gap():
    from statistical_models import business as B
    loss = pd.DataFrame({"batch_id": ["A", "B"], "line_id": ["LINE_UHT_1", "LINE_UHT_2"], "week_start": "2025-01-06",
                         "batch_defect_flag": [0, 1], "input_litres": 10000.0, "loss_litres": [500.0, 1100.0],
                         "loss_due_to_defect_litres": [0.0, 600.0], "loss_other_litres": [500.0, 500.0]})
    b = pd.DataFrame({"batch_id": ["A", "B"], "gdt_wmp_usd": [7400.0, 7400.0]})   # 1 USD/lít
    m = B.money_loss(loss, b, line_gap_points=-0.8)
    assert m["total"]["loss_usd"] == 1600 and m["total"]["loss_due_to_defect_usd"] == 600
    assert m["total"]["defect_batch_value_usd"] == 10000
    assert abs(m["line2_gap"]["litres"] - 80) < 1e-9 and abs(m["line2_gap"]["usd"] - 80) < 1e-9


def test_run_part2_end_to_end(tmp_path):
    _, b = _fake_lots()
    res = run(pd.DataFrame(), b, tmp_path / "reports", tmp_path / "models", figs=True, tasks=(3, 4))
    models = tmp_path / "models"
    for f in ("yield_monitor.json", "yield_expected.json", "yield_groups.json", "yield_loss.json", "defect_model_real.json"):
        assert (models / f).exists(), f
    assert not list(models.glob("*.joblib"))                           # web đọc JSON, không phụ thuộc sklearn
    d = json.loads((models / "defect_model_real.json").read_text(encoding="utf-8"))
    assert d["auc_oof"]["ci_low"] <= d["auc_oof"]["auc"] <= d["auc_oof"]["ci_high"]
    assert set(d["scoring"]["features"]) <= set(d["candidates"]) and "yield_recovery_pct" not in d["candidates"]
    assert d["threshold"]["costs_usd"]["cost_miss_usd"] > d["threshold"]["costs_usd"]["cost_inspect_usd"]
    assert [g["fraction_inspected"] for g in d["gain_oof"]["table"]] == list(cfg.GAIN_FRACTIONS)
    rank = pd.read_csv(tmp_path / "reports" / "defect_ranking.csv")
    assert len(rank) == len(b) and set(rank["risk_label"]) <= {"Cao", "Trung bình", "Thấp"}
    assert (rank.groupby("full_date")["rank_in_day"].min() == 1).all()
    ls = json.loads((models / "yield_loss.json").read_text(encoding="utf-8"))
    assert ls["total"]["loss_litres"] > 0 and ls["total_usd"]["loss_usd"] > 0 and ls["line2_gap"] is not None
    assert ls["price_vnd_per_litre"] is None                           # web cho quản lý nhập giá thật
    gr = json.loads((models / "yield_groups.json").read_text(encoding="utf-8"))
    assert {"line_id", "shift_code", "sku_id", "farm_id"} <= set(gr["factors"])
    figs = sorted(p.name[:5] for p in (tmp_path / "reports" / "figures").glob("*.png"))
    assert figs == ["fig05", "fig06", "fig07", "fig08", "fig09", "fig10"]
    assert res["chuan_bi_lo"]["n_batches"] == 120 and "bai3_rui_ro_lo_loi" in res and "bai4_hao_hut" in res
