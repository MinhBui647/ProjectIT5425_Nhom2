"""Pipeline: chạy 4 bài trên Gold, ghi bảng/hình vào --out và mô hình vào --models-dir.

    Bài 1 giám sát dây chuyền / lô cần kiểm tra (Hotelling T²)     Bài 2 điền dữ liệu cảm biến bị mất (EM)
    Bài 3 rủi ro lô lỗi (Logistic, lô cần kiểm vi sinh)          Bài 4 hao hụt ra tiền (OLS, ANOVA, giá GDT)

    $env:PYTHONPATH = "src"
    python -m statistical_models.run_models `
        --sensor-path data/03_gold_marts/fact_sensor_telemetry.parquet `
        --features-path data/03_gold_marts/batch_features.parquet `
        --out reports/models --models-dir models
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from manufacturing_spc.nelson_rules import RULE_DESCRIPTIONS

from . import business as B
from . import config as cfg
from . import data
from . import figures as F
from . import yield_analysis as Y
from .defect_model import run_defect_v2
from .em_missing import band_coverage, choose_fill_method, fit_final, outage_action, run_em_experiment
from .hotelling import run_monitoring

def _csv(df: pd.DataFrame, path: Path, index: bool = False) -> None:
    df.to_csv(path, index=index, encoding="utf-8-sig")  # mở bằng Excel không lỗi tiếng Việt

def _json(obj, path: Path) -> None:
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=_default), encoding="utf-8")

def _default(o):
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    raise TypeError(type(o))

def _records(df: pd.DataFrame) -> list[dict]:
    return json.loads(df.to_json(orient="records", force_ascii=False))

def giam_sat(minutes: pd.DataFrame, batches: pd.DataFrame, out: Path, models: Path, figs: bool) -> dict:
    """Bài 1: Hotelling T², train Phase I, validate Phase II."""
    r = run_monitoring(minutes, batches)
    cols = r["cols"]
    faults = r["faults"].drop(columns="nhan")
    _csv(r["minute_level"], out / "t2_bao_dong_theo_phut.csv")
    _csv(r["batch_level"], out / "t2_gan_co_theo_lo.csv")
    _csv(faults, out / "t2_loi_gia_lap.csv")
    _csv(r["inspection_list"], out / "lo_can_kiem_tra_phase2.csv")
    lst = r["inspection_list"]
    _json({
        "model": "Hotelling T² = (x − µ)ᵀ Σ⁻¹ (x − µ) trên trung bình 1 phút của 7 cảm biến; µ, Σ học bằng EM",
        "variables": cols, "alpha": r["alpha"], "limit_chi2_full": r["limit_full"],
        "rule_lo_can_kiem_tra": {
            "k": r["k_t2"],
            "mo_ta": f"≥ {r['k_t2']} phút T² vượt ngưỡng thì cần kiểm tra; k chọn trên Phase I",
            "khi_mat_cam_bien": "T² tính trên các cảm biến còn đo được"},
        "mu_original": dict(zip(cols, r["mu"])), "sigma_original": r["sigma"],
        "train_phase1": r["phase1"], "validate_phase2": r["phase2"],
        "validation": {"minute_level": _records(r["minute_level"]), "batch_level": _records(r["batch_level"]),
                       "outage": r["outage"], "fault_injection": _records(faults),
                       "simulation": r["simulation"]},
        "usage": "hotelling.t2_scores(X, mu, sigma); gắn cờ lô khi số phút signal ≥ k",
    }, models / "monitoring_t2.json")
    ml = r["minute_level"].set_index(["phuong_phap", "tap"])["ti_le_bao_dong"]
    if figs:
        F.fig_t2_distribution(r["t2_phase2"], len(cols), r["limit_full"],
                              float(ml.loc[("Hotelling T²", "Phase II, lô đạt")]), r["alpha"], out / "figures")
        F.fig_t2_detection(r["faults"], r["batch_level"], out / "figures")
    show = [c for c in ("batch_id", "n_signals", "cam_bien_gop_nhieu_nhat", cfg.DEFECT_TARGET) if c in lst]
    return {"train_phase1": r["phase1"], "validate_phase2": r["phase2"], "k": r["k_t2"],
            "k_3sigma": r["k_univariate"],
            "bao_dong_gia_theo_phut": {f"{m} | {t}": round(v, 5) for (m, t), v in ml.items()},
            "gan_co_lo": _records(r["batch_level"]), "khi_mat_cam_bien": r["outage"],
            "loi_gia_lap": _records(faults[["kich_ban", "phuong_phap", "ti_le_bat_phut_loi", "ti_le_bat_lo_loi"]]),
            "mo_phong": r["simulation"],
            "lo_can_kiem_tra_top5": _records(lst[lst["can_kiem_tra"]].head(5)[show])}

def dien_du_lieu_thieu(minutes: pd.DataFrame, out: Path, models: Path, figs: bool) -> dict:
    # 1) validate: µ, Σ học trên các lô train, chấm điểm trên các lô valid (2 kịch bản mất dữ liệu)
    r = run_em_experiment(minutes)
    cols, em = r["cols"], r["em"]
    _csv(r["rmse_z"], out / "em_rmse_zscore.csv")
    _csv(r["rmse_raw"], out / "em_rmse_original_units.csv")
    _csv(pd.DataFrame({"iteration": np.arange(len(em.history)), "observed_loglik": em.history}),
         out / "em_loglik_history.csv")
    for name, filled in r["filled_valid"].items():
        mk = pd.DataFrame(r["masks_valid"][name], columns=[f"{c}_was_missing" for c in cols])
        _csv(pd.concat([r["valid"][["batch_key", "minute"]], pd.DataFrame(filled, columns=cols), mk], axis=1),
             out / f"em_filled_{name}_zscore.csv")
    # dải 95 %, cách điền từng cảm biến, lô phải giữ khi mất UHT
    coverage = {name: band_coverage(r["Z_valid"], np.where(mk, np.nan, r["Z_valid"]), em.mu, em.sigma)
                for name, mk in r["masks_valid"].items() if mk.any()}
    methods = choose_fill_method(r["rmse_z"])
    _csv(pd.DataFrame(methods).T.rename_axis("bien").reset_index(), out / "em_cach_dien_tung_cam_bien.csv")
    j = cols.index(cfg.EM_HOLD_SENSOR)
    lost = pd.Series(r["masks_valid"]["valid_mat_tin_hieu"][:, j]).groupby(r["valid"]["batch_key"].to_numpy()).sum()
    actions = pd.DataFrame({"batch_key": lost.index, "phut_mat_uht": lost.to_numpy().astype(int)})
    actions["hanh_dong"] = [outage_action(cfg.EM_HOLD_SENSOR, int(v))["action"] if v > 0 else "KHONG_MAT_UHT"
                            for v in actions["phut_mat_uht"]]
    _csv(actions, out / "em_hanh_dong_khi_mat_uht.csv")
    hold = {"so_lo_giu": int((actions["hanh_dong"] == "GIU_LO").sum()), "so_lo_valid": int(len(actions)),
            "so_lo_mat_uht": int((actions["phut_mat_uht"] > 0).sum()),
            "quy_tac": f"mất {cfg.EM_HOLD_SENSOR} > {cfg.EM_HOLD_MAX_MINUTES} phút thì giữ lô"}
    # 2) bàn giao: học lại µ, Σ trên toàn bộ dữ liệu phút
    fin = fit_final(minutes)
    rz = r["rmse_z"].set_index(["tap", "bien"])
    scen = {"train": "train (MCAR 10 %)", "valid_mcar": "valid, MCAR 10 %",
            "valid_mat_tin_hieu": f"valid, mỗi lô {cfg.EM_OUTAGES_PER_BATCH} cảm biến mất liền "
                                  f"{cfg.EM_OUTAGE_MIN}–{cfg.EM_OUTAGE_MAX} phút"}
    total = {k: {m: (None if pd.isna(v) else float(v)) for m, v in rz.loc[(k, "TOAN_BO")].items() if m != "so_o_bi_xoa"}
             | {"so_o_bi_xoa": int(rz.loc[(k, "TOAN_BO"), "so_o_bi_xoa"]), "mo_ta": d}
             for k, d in scen.items()}
    _json({
        "model": "EM cho N(µ, Σ) với dữ liệu khuyết (NumPy thuần)",
        "variables": cols, "data": "trung bình theo phút từng lô, G fact_sensor_telemetry, 01–06/2025",
        "final_fit": {"rows": fin["n_rows"], "missing_cells_in_gold": fin["n_missing_cells"],
                      "n_iter": fin["em"].n_iter,
                      "note": "µ, Σ bàn giao học trên toàn bộ dữ liệu phút sau khi đã validate."},
        "mu_hat_original": dict(zip(cols, fin["mu"])), "sigma_hat_original": fin["sigma"],
        "zscore": {"mean": dict(zip(cols, fin["z_mean"])), "sd": dict(zip(cols, fin["z_sd"]))},
        "mu_hat_z": dict(zip(cols, fin["em"].mu)), "sigma_hat_z": fin["em"].sigma,
        "validation": {
            "split": {"by": "batch_key", "valid_fraction": cfg.EM_VALID_FRACTION, **r["split"]},
            "missing_cells": r["missing_cells"], "rmse_zscore_total": total,
            "rmse_zscore": _records(r["rmse_z"]), "n_iter_train": em.n_iter,
            "loglik_monotone": r["loglik_monotone"], "loglik_first_last": [em.history[0], em.history[-1]],
            "param_error_vs_full_train": r["param_error"],
            "band95_coverage": coverage},
        "fill_method": methods, "hold_rule": hold,
        "usage": "statistical_models.em_missing.conditional_impute(X, mu, sigma): "
                 "x_m = µ_m + Σ_mo Σ_oo⁻¹ (x_o − µ_o), dùng µ, Σ đơn vị gốc ở trên.",
    }, models / "em_sensor_mvn.json")
    if figs:
        F.fig_em_loglik(em.history, out / "figures")
        F.fig_em_rmse(r["rmse_z"], out / "figures")
    return {"chia": r["split"], **{k: {m: round(v, 4) if isinstance(v, float) else v for m, v in t.items()}
                                   for k, t in total.items()},
            "n_iter": em.n_iter, "loglik_khong_giam": r["loglik_monotone"],
            "dai_95_chua_gia_tri_that": {k: round(v, 4) for k, v in coverage.items()},
            "cam_bien_nen_noi_suy_khi_co_tin_hieu_lai": sorted(c for c, v in methods.items()
                                                               if v["sau_khi_co_tin_hieu_lai"] == "noi_suy"),
            "giu_lo_khi_mat_uht": hold}

# ------------------------------------------------- Phần 2: rủi ro lô lỗi (Bài 3) và hao hụt ra tiền (Bài 4)

def _records_iso(df: pd.DataFrame) -> list[dict]:
    return json.loads(df.to_json(orient="records", force_ascii=False, date_format="iso"))

def _monitor_json(m: dict) -> dict:
    p = m["points"]
    return {k: v for k, v in m.items() if k != "points"} | {
        "violations": _records_iso(p[p["alarm"]]), "points": _records_iso(p)}

def hao_hut(prep: dict, out: Path, models: Path, figs: bool) -> dict:
    """Bài 4 hao hụt ra tiền: 1A giám sát yield, 1B yield kỳ vọng, 1C so sánh nhóm, 1D quy ra lít và USD."""
    b = prep["all"]
    gt = Y.ground_truth()
    src = {"source": "G batch_features.parquet", "scope": f"lô năm {cfg.YEAR}, n_readings > 0", **prep["summary"]}

    # 1A
    mon = Y.yield_monitor(b)
    for line, m in mon.items():
        _csv(m["points"], out / f"yield_monitor_{line}.csv")
    _json({"part": "1A giám sát yield", "method": "I-MR (giới hạn từ Phase I = tháng đầu), EWMA λ = "
           f"{cfg.YIELD_EWMA_LAMBDA}, quy tắc Nelson, ngưỡng nghiệp vụ {cfg.YIELD_LOW_THRESHOLD:g} %",
           "nelson_rules": RULE_DESCRIPTIONS, "data": src,
           "lines": {line: _monitor_json(m) for line, m in mon.items()}}, models / "yield_monitor.json")

    # 1B
    ex = Y.expected_yield(b)
    _csv(ex["coef_milk"], out / "yield_expected_coef.csv")
    if ex["coef_full"] is not None:
        _csv(ex["coef_full"], out / "yield_expected_coef_full.csv")
    _csv(ex["per_batch"], out / "yield_expected_per_batch.csv")
    mm, mf = ex["model_milk"], ex["model_full"]
    _json({
        "part": "1B yield kỳ vọng theo nguyên liệu",
        "formula": f"yield_kỳ_vọng = β0 + β1·fat_in + β2·protein_in; hiệu_suất_dây_chuyền = yield thật − yield kỳ vọng",
        "data": src, "n": int(mm.nobs), "r2": mm.rsquared, "r2_adj": mm.rsquared_adj,
        "coefficients": _records_iso(ex["coef_milk"]),
        "check_with_defect_and_uht": None if mf is None else {
            "formula": mf.model.formula, "r2": mf.rsquared, "coefficients": _records_iso(ex["coef_full"])},
        "ground_truth": None if gt is None else "docs/ground_truth.md",
        "performance_monitor": {line: _monitor_json(m) for line, m in ex["performance_monitor"].items()},
        "per_batch": _records_iso(ex["per_batch"]),
        "how_to_read": "Hiệu suất dương: dây chuyền làm tốt hơn mức sữa đầu vào cho phép. Lô yield thấp do sữa kém "
                       "không bị tính là lỗi của dây chuyền.",
    }, models / "yield_expected.json")

    # 1C
    gr = Y.compare_groups(ex["per_batch"], b)
    fac_json = {}
    for f, v in gr["factors"].items():
        if "means" in v:
            _csv(v["means"], out / f"yield_groups_{f}_means.csv")
            _csv(v["tukey"], out / f"yield_groups_{f}_tukey.csv")
            fac_json[f] = {"value": v["value"], "means": _records_iso(v["means"]), "tukey": _records_iso(v["tukey"])}
        else:
            fac_json[f] = v
    if gr["anova"] is not None:
        _csv(gr["anova"], out / "yield_groups_anova.csv")
    _json({"part": "1C so sánh nhóm", "method": "ANOVA (type II) + Tukey HSD, α = 0,05; hiệu suất dây chuyền từ 1B, "
           "độ béo theo trang trại", "data": src, "factors": fac_json,
           "anova": None if gr["anova"] is None else _records_iso(gr["anova"]), "ground_truth": gr.get("truth"),
           "how_to_read": "Hai nhóm có KTC chồng nhau hoặc Tukey không bác bỏ: ghi 'chưa khác biệt rõ', không xếp hạng."},
          models / "yield_groups.json")

    # 1D: quy ra lít, rồi ra tiền theo giá GDT
    ls = Y.loss_litres(b)
    lt = gr["factors"].get("line_id", {}).get("tukey")
    gap = float(lt.iloc[0]["diff_b_minus_a"]) if lt is not None and len(lt) else None  # LINE_UHT_2 − LINE_UHT_1
    mo = B.money_loss(ls["per_batch"], b, gap)
    _csv(ls["weekly"], out / "yield_loss_weekly.csv")
    _csv(mo["weekly"], out / "yield_loss_weekly_usd.csv")
    _csv(mo["per_batch"], out / "yield_loss_per_batch.csv")
    _json({"part": "1D hao hụt quy ra lít và tiền",
           "formula": "lít vào = flow_rate_avg (L/h) × duration_min / 60; lít mất = (100 − yield) % × lít vào; "
                      "phần do lô lỗi = lít mất của lô lỗi − lít lô đó sẽ mất nếu là lô đạt; "
                      "USD = lít × giá WMP của phiên GDT gần nhất / WMP_LITRES_PER_TONNE",
           "assumption": f"Đơn vị flow_rate là lít/giờ (docs/ground_truth.md). Giá tham chiếu = giá sữa bột nguyên kem "
                         f"GDT quy về sữa tươi ({cfg.WMP_LITRES_PER_TONNE:g} lít/tấn), là giá thế giới, không phải giá "
                         "thu mua ở Việt Nam. Web cho người dùng nhập giá thật (price_vnd_per_litre) để thay.",
           "price_vnd_per_litre": None, "data": src, "days": ls["days"],
           "price_range_usd_per_litre": mo["price_range_usd_per_litre"],
           "baseline_yield_good_batches": ls["baseline_yield_good_batches"], "total": ls["total"],
           "total_usd": mo["total"], "line2_gap": mo.get("line2_gap"),
           "fao_dairy_index_by_month": B.fao_trend(b),
           "weekly": _records_iso(ls["weekly"]), "weekly_usd": _records_iso(mo["weekly"]),
           "per_batch": _records_iso(mo["per_batch"])}, models / "yield_loss.json")

    if figs:
        F.fig_yield_monitor(mon, out / "figures")
        F.fig_expected_yield(ex["per_batch"], ex["coef_milk"], out / "figures")
        F.fig_group_ci(gr["factors"], out / "figures")
        F.fig_loss_weekly(ls["weekly"], out / "figures")

    cm = ex["coef_milk"].set_index("term")
    res = {
        "1A_bao_dong": {line: {"n_lo": m["n_points"], "n_bao_dong": m["n_alarms"], "cl": m["limits"]["x_cl"],
                               "lcl": m["limits"]["x_lcl"], "ucl": m["limits"]["x_ucl"]} for line, m in mon.items()},
        "1B_r2_nguyen_lieu": mm.rsquared, "1B_r2_them_loi_uht": None if mf is None else mf.rsquared,
        "1B_he_so": {t: {"coef": cm.loc[t, "coef"], "ci": [cm.loc[t, "ci_low"], cm.loc[t, "ci_high"]],
                         "dap_an": cm.loc[t, "truth"] if "truth" in cm else None}
                     for t in cfg.YIELD_MILK_FEATURES},
        "1C_tukey_khac_biet_ro": {f: _records_iso(v["tukey"][v["tukey"]["different"]][["level_a", "level_b", "diff_b_minus_a"]])
                                  for f, v in gr["factors"].items() if "tukey" in v},
        "1D_lit": {k: round(v) for k, v in ls["total"].items()},
        "1D_usd": {k: round(v) for k, v in mo["total"].items()},
        "1D_day_chuyen_2": None if mo.get("line2_gap") is None else {k: round(v, 3) for k, v in mo["line2_gap"].items()},
    }
    return res

def rui_ro_lo_loi(prep: dict, out: Path, models: Path, figs: bool) -> dict:
    """Bài 3 rủi ro lô lỗi: Logistic L1 trong CV lồng, MLE (IRLS), ngưỡng theo chi phí GDT, xếp hạng lô."""
    feats, dropped = data.usable_features(prep["all"], cfg.DEFECT_FEATURES)
    costs = B.defect_costs(prep["all"])  # bỏ sót 1 lô lỗi = giá trị sữa của lô theo giá GDT mới nhất
    r = run_defect_v2(prep["all"], feats, cost_miss=costs["cost_miss_usd"], cost_inspect=costs["cost_inspect_usd"])
    _csv(r.selection_freq, out / "defect_selection_frequency.csv")
    _csv(r.folds, out / "defect_cv_folds.csv")
    _csv(r.coef_selected, out / "defect_coef_selected.csv")
    if r.coef_truth_model is not None:
        _csv(r.coef_truth_model, out / "defect_coef_truth_structure.csv")
    _csv(r.cost_table, out / "defect_cost_curve.csv")
    _csv(r.calibration, out / "defect_calibration.csv")
    _csv(r.hl_oof["table"], out / "defect_hosmer_lemeshow_oof.csv")
    d = r.data
    _csv(d[["batch_key", "batch_id", *[c for c in ("line_id", "full_date") if c in d], *feats, cfg.DEFECT_TARGET]]
         .assign(p_in_sample=r.fit_selected["p"], p_oof=r.oof), out / "defect_predictions.csv")
    fit = r.fit_selected
    beta = fit["irls"].beta
    sel = r.selected
    y = d[cfg.DEFECT_TARGET].to_numpy(float)
    per_day = len(d) / max(d["full_date"].nunique(), 1)
    gain = B.gain_table(y, r.oof, batches_per_day=per_day)
    _csv(gain, out / "defect_gain.csv")
    # Bảng cho web: xác suất NGOÀI MẪU của từng lô (trung thực cho dữ liệu lịch sử), lý do theo mô hình bàn giao
    rank = B.daily_ranking(d, r.oof, r.best_cost["threshold"], float(y.mean()), sel,
                           dict(zip(sel, beta[1:])), dict(zip(sel, fit["mean"])), dict(zip(sel, fit["sd"])))
    _csv(rank, out / "defect_ranking.csv")
    last_day = rank[rank["full_date"] == rank["full_date"].max()]
    _json({
        "model": "Logit P(batch_defect_flag = 1 | x). Chọn biến bằng Logistic L1 bên trong CV; mô hình bàn giao là "
                 "MLE (IRLS tự viết) trên các biến L1 chọn trên toàn bộ dữ liệu.",
        "target": cfg.DEFECT_TARGET, "candidates": feats, "dropped_candidates": dropped,
        "excluded_on_purpose": {"yield_recovery_pct": "kết quả của lô (rò rỉ nhãn)",
                                "microbiology_status": "FAILED khi và chỉ khi lô lỗi (rò rỉ nhãn)"},
        "selection": {"method": "LogisticRegression(penalty='l1'), C chọn theo log-loss CV theo nhóm",
                      "C": r.l1_c, "selected": sel, "frequency_in_cv": _records_iso(r.selection_freq)},
        "scoring": {
            "formula": "p = 1 / (1 + exp(−(b0 + Σ b_j · (x_j − mean_j) / sd_j)))",
            "features": sel, "mean": dict(zip(sel, fit["mean"])), "sd": dict(zip(sel, fit["sd"])),
            "beta_standardized": dict(zip(["const", *sel], beta))},
        "coefficients": _records_iso(r.coef_selected),
        "ground_truth_check": None if r.coef_truth_model is None else {
            "features": r.truth_features, "coefficients": _records_iso(r.coef_truth_model),
            "note": "Mô hình đúng cấu trúc của bộ sinh; hệ số theo đơn vị gốc so với docs/ground_truth.md."},
        "data": {"n": int(len(d)), "n_defect": int(d[cfg.DEFECT_TARGET].sum()), **prep["summary"]},
        "auc_oof": r.auc_ci,
        "auc_oof_repeated": {"mean": float(np.mean(r.auc_reps)), "sd": float(np.std(r.auc_reps, ddof=1)),
                             "n_repeats": cfg.CV_REPEATS},
        "threshold": {"method": "tối thiểu chi phí = chi_phí_bỏ_sót × FN + chi_phí_kiểm_tra × số lô bị gắn cờ",
                      "costs_usd": costs,
                      "best_for_example": r.best_cost,
                      "youden_for_reference": {"threshold": r.youden["threshold"],
                                               "sensitivity": r.youden["sensitivity"],
                                               "specificity": r.youden["specificity"]},
                      "curve_oof": _records_iso(r.cost_table.drop(columns="cost"))},
        "calibration_oof": {"hosmer_lemeshow": {k: r.hl_oof[k] for k in ("statistic", "df", "p_value")},
                            "bins": _records_iso(r.calibration)},
        "gain_oof": {"how_to_read": "Kiểm k % số lô có rủi ro cao nhất thì bắt được bao nhiêu % lô lỗi; "
                                    "chọn ngẫu nhiên thì chỉ bắt được k %.",
                     "batches_per_day": per_day, "table": _records_iso(gain)},
        "risk_labels": {"Cao": "xác suất ≥ ngưỡng chi phí: nên kiểm",
                        "Trung bình": "xác suất ≥ tỉ lệ lỗi chung", "Thấp": "còn lại",
                        "base_rate": float(y.mean())},
        "ranking_last_day": _records_iso(last_day),
        "ranking_file": "reports/models/defect_ranking.csv",
        "caveats": [
            "Khoảng tin cậy của hệ số sau khi chọn biến bằng L1 lạc quan hơn thực tế (suy diễn sau chọn biến); "
            "phép kiểm tra đáp án dùng mô hình đúng cấu trúc để tránh vấn đề này.",
            "Các cảm biến của một lô có chung độ lệch, nên uht_temp_avg và homo_press1_avg gần như cộng tuyến: "
            "mô hình nhiều biến chia ảnh hưởng của nhiệt UHT cho cả hai, từng hệ số riêng không có ý nghĩa. "
            "Không đọc hệ số từng biến như nguyên nhân; dùng mô hình để xếp thứ tự lô cần kiểm tra.",
            "Với khoảng 34 lô lỗi, L1 vẫn có thể giữ vài biến không có trong cơ chế (dương tính giả); xem "
            "selection.frequency_in_cv để biết biến nào được chọn ổn định.",
            "Dữ liệu mô phỏng: tìm lại được đáp án chỉ chứng minh phương pháp đúng, không chứng minh nhà máy thật "
            "vận hành như vậy."],
        "joblib": "Không xuất nữa: tính xác suất trực tiếp từ mục scoring (không phụ thuộc phiên bản sklearn).",
    }, models / "defect_model_real.json")
    if figs:
        F.fig_defect_v2(r.cost_table, r.best_cost, r.calibration, r.auc_ci, r.youden, out / "figures",
                        ratio=costs["ratio_miss_to_inspect"])
        F.fig_defect_gain(gain, out / "figures")
    ct = None if r.coef_truth_model is None else r.coef_truth_model.set_index("term")
    return {
        "ung_vien": feats, "bien_duoc_chon": sel, "C": r.l1_c,
        "n_lo_loi": int(d[cfg.DEFECT_TARGET].sum()),
        "chi_phi_usd": {"bo_sot_1_lo": round(costs["cost_miss_usd"]), "kiem_1_lo": round(costs["cost_inspect_usd"]),
                        "gia_usd_moi_lit": round(costs["price_usd_per_litre"], 3)},
        "kiem_k_phan_tram": {f"{int(g.fraction_inspected * 100)}%": f"{g.defects_caught}/{g.defects_total}"
                             for g in gain.itertuples()},
        "auc_ngoai_mau": {k: round(v, 3) if isinstance(v, float) else v for k, v in r.auc_ci.items()},
        "auc_lap": {"mean": round(float(np.mean(r.auc_reps)), 3), "sd": round(float(np.std(r.auc_reps, ddof=1)), 3)},
        "nguong_chi_phi": {k: r.best_cost[k] for k in ("threshold", "n_flagged", "tp", "fn")},
        "hl_p_oof": r.hl_oof["p_value"],
        "kiem_tra_dap_an": None if ct is None else {
            t: {"he_so_moi_don_vi": ct.loc[t, "beta_per_unit"],
                "ktc": [ct.loc[t, "beta_per_unit_ci_low"], ct.loc[t, "beta_per_unit_ci_high"]],
                "dap_an": ct.loc[t, "truth_per_unit"] if "truth_per_unit" in ct else None,
                "nam_trong_ktc": ct.loc[t, "truth_in_ci"] if "truth_in_ci" in ct else None}
            for t in r.truth_features},
    }

def run(sensor: pd.DataFrame, batches: pd.DataFrame, out: Path, models: Path, figs: bool = True,
        tasks: tuple[int, ...] = (1, 2, 3, 4)) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    (out / "figures").mkdir(exist_ok=True)
    models.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    # chạy một phần (--tasks) thì giữ kết quả bài còn lại
    old = out / "summary.json"
    keep = ("bai1_giam_sat", "bai2_dien_du_lieu_thieu", "bai3_rui_ro_lo_loi", "bai4_hao_hut", "chuan_bi_lo",
            "so_phut", "so_lo")
    res = {k: v for k, v in (json.loads(old.read_text(encoding="utf-8")) if old.exists() else {}).items() if k in keep}
    if 1 in tasks or 2 in tasks:
        minutes = data.minute_means(sensor)
        res["so_phut"], res["so_lo"] = int(len(minutes)), int(minutes["batch_key"].nunique())
    if 1 in tasks:
        res["bai1_giam_sat"] = giam_sat(minutes, data.batch_scope(batches), out, models, figs)
    if 2 in tasks:
        res["bai2_dien_du_lieu_thieu"] = dien_du_lieu_thieu(minutes, out, models, figs)
    if 3 in tasks or 4 in tasks:
        prep = data.prepare_batches(batches)
        res["chuan_bi_lo"] = prep["summary"]
        if 3 in tasks:
            res["bai3_rui_ro_lo_loi"] = rui_ro_lo_loi(prep, out, models, figs)
        if 4 in tasks:
            res["bai4_hao_hut"] = hao_hut(prep, out, models, figs)
    res["thoi_gian_s"] = round(time.perf_counter() - t0, 1)
    _json(res, out / "summary.json")
    return res

def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # console Windows mặc định cp1252
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sensor-path", default="data/03_gold_marts/fact_sensor_telemetry.parquet")
    ap.add_argument("--features-path", default="data/03_gold_marts/batch_features.parquet")
    ap.add_argument("--out", default="reports/models")
    ap.add_argument("--models-dir", default="models")
    ap.add_argument("--tasks", default="1,2,3,4",
                    help="chạy một phần: 1 giám sát (T²), 2 điền dữ liệu cảm biến bị mất (EM), "
                         "3 rủi ro lô lỗi, 4 hao hụt ra tiền; ví dụ --tasks 3,4")
    ap.add_argument("--no-figs", action="store_true")
    a = ap.parse_args()
    import warnings
    warnings.filterwarnings("ignore", category=FutureWarning)
    sensor, batches = data.load_gold(a.sensor_path, a.features_path)
    tasks = tuple(int(t) for t in a.tasks.split(","))
    res = run(sensor, batches, Path(a.out), Path(a.models_dir), figs=not a.no_figs, tasks=tasks)
    print(json.dumps(res, indent=2, ensure_ascii=False, default=_default))
    print(f"\nĐã ghi kết quả vào {Path(a.out).resolve()} và mô hình vào {Path(a.models_dir).resolve()}")

if __name__ == "__main__":
    main()