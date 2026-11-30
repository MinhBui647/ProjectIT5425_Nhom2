"""Đối chiếu kết quả 4 bài trên Gold thật với số mong đợi của bản mô tả: điền dữ liệu cảm biến bị mất (EM),
giám sát (Hotelling T²), rủi ro lô lỗi (Logistic) và hao hụt ra tiền (OLS, giá GDT).

Chạy ở gốc repo (PowerShell), cần dữ liệu ở data/03_gold_marts/:
    $env:PYTHONPATH = "src"
    python scripts/verify_statistical_models.py
"""

import sys
import warnings

import numpy as np
import pandas as pd

from statistical_models import config as cfg
from statistical_models import data
from statistical_models.em_missing import (band_coverage, choose_fill_method, fit_final, outage_action,
                                           run_em_experiment)
from statistical_models.hotelling import detection_check, run_hotelling
from statistical_models import business as B
from statistical_models import yield_analysis as Y
from statistical_models.defect_model import run_defect_v2

warnings.filterwarnings("ignore")

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")  # console Windows mặc định cp1252

rows = []


def check(name, value, expected, ok):
    rows.append((name, value, expected, "ĐẠT" if ok else "LỆCH"))

sensor, batches = data.load_gold("data/03_gold_marts/fact_sensor_telemetry.parquet",
                                 "data/03_gold_marts/batch_features.parquet")
minutes = data.minute_means(sensor)
check("Số phút cảm biến", len(minutes), 172800, len(minutes) == 172800)

# Điền dữ liệu cảm biến bị mất (EM)
r = run_em_experiment(minutes)
em, cols = r["em"], r["cols"]
rz = r["rmse_z"].set_index(["tap", "bien"])
e, m = rz.loc[("valid_mat_tin_hieu", "TOAN_BO"), "EM"], rz.loc[("valid_mat_tin_hieu", "TOAN_BO"), "trung_binh"]
check("EM log-likelihood không giảm", r["loglik_monotone"], True, r["loglik_monotone"])
check("RMSE EM, mất tín hiệu 10–15 phút", round(e, 3), "khoảng 0,843", abs(e - 0.843) < 0.01)
check("RMSE điền trung bình, cùng kịch bản", round(m, 3), "khoảng 1,008", abs(m - 1.008) < 0.01)
methods = choose_fill_method(r["rmse_z"])
interp = sorted(c for c, v in methods.items() if v["sau_khi_co_tin_hieu_lai"] == "noi_suy")
check("Cảm biến nên điền bằng nội suy", ", ".join(interp), "flow_rate, power_kw, preheat_temp",
      interp == ["flow_rate", "power_kw", "preheat_temp"])
for name, mk in r["masks_valid"].items():
    cov = band_coverage(r["Z_valid"], np.where(mk, np.nan, r["Z_valid"]), em.mu, em.sigma)
    check(f"Dải 95 % chứa giá trị thật ({name})", round(cov, 3), "khoảng 0,95", 0.93 <= cov <= 0.97)
j = cols.index(cfg.EM_HOLD_SENSOR)
lost = pd.Series(r["masks_valid"]["valid_mat_tin_hieu"][:, j]).groupby(r["valid"]["batch_key"].to_numpy()).sum()
held = f"{int((lost > cfg.EM_HOLD_MAX_MINUTES).sum())}/{len(lost)}"
check("Số lô phải giữ (mất uht_temp > 5 phút)", held, "86/288", held == "86/288")
check("Quy tắc giữ lô khi mất UHT 12 phút", outage_action("uht_temp", 12)["action"], "GIU_LO",
      outage_action("uht_temp", 12)["action"] == "GIU_LO")

# Giám sát dây chuyền (Hotelling T²) với µ, Σ của EM
fin = fit_final(minutes)
h = run_hotelling(minutes, np.asarray(fin["mu"]), np.asarray(fin["sigma"]), list(fin["cols"]), batches)
check("Số phút T² vượt ngưỡng", h["n_signals"], 372, h["n_signals"] == 372)
check("Tỉ lệ báo động (kỳ vọng 0,0027)", round(h["signal_rate"], 4), "khoảng 0,0022",
      abs(h["signal_rate"] - 0.00215) < 0.0005)
chk = detection_check(np.asarray(fin["mu"]), np.asarray(fin["sigma"]), list(fin["cols"]))
check("T² bắt tổ hợp lạ (mô phỏng)", round(chk["t2_detection_rate"], 2), "khoảng 0,66",
      abs(chk["t2_detection_rate"] - 0.66) < 0.03)
check("3 sigma từng biến bắt (mô phỏng)", round(chk["univariate_3sigma_detection_rate"], 2), "khoảng 0,32",
      abs(chk["univariate_3sigma_detection_rate"] - 0.32) < 0.03)

# Hao hụt ra tiền (Bài 4)
prep = data.prepare_batches(batches)
b = prep["all"]
check("Số lô / số lô lỗi", f"{len(b)} / {int(b[cfg.DEFECT_TARGET].sum())}", "1440 / 68",
      len(b) == 1440 and int(b[cfg.DEFECT_TARGET].sum()) == 68)
ex = Y.expected_yield(b)
c = ex["coef_milk"].set_index("term")
check("Hệ số độ béo (đáp án 8)", round(c.loc["fat_in", "coef"], 2), "khoảng 8,11, KTC chứa 8",
      bool(c.loc["fat_in", "truth_in_ci"]))
check("Hệ số đạm (đáp án 5)", round(c.loc["protein_in", "coef"], 2), "khoảng 2,97, KTC KHÔNG chứa 5",
      abs(c.loc["protein_in", "coef"] - 2.97) < 0.05)
gr = Y.compare_groups(ex["per_batch"], b)
lt = gr["factors"]["line_id"]["tukey"]
gap = float(lt.iloc[0]["diff_b_minus_a"])
check("Dây chuyền 2 − dây chuyền 1 (đáp án −0,8)", round(gap, 3), "khoảng −0,67, khác biệt rõ",
      abs(gap + 0.666) < 0.01 and bool(lt.iloc[0]["different"]))
for f in ("shift_code", "sku_id"):
    diff = bool(gr["factors"][f]["tukey"]["different"].any())
    check(f"{f}: có cặp khác biệt rõ không", diff, False, not diff)
ls = Y.loss_litres(b)
mo = B.money_loss(ls["per_batch"], b, gap)
check("Lít sữa mất", round(ls["total"]["loss_litres"]), 827070, round(ls["total"]["loss_litres"]) == 827070)
check("USD mất (giá GDT)", round(mo["total"]["loss_usd"]), "khoảng 459354", abs(mo["total"]["loss_usd"] - 459354) < 50)
check("Dây chuyền 2 mất thêm (USD)", round(mo["line2_gap"]["usd"]), "khoảng 26604", abs(mo["line2_gap"]["usd"] - 26604) < 50)

# Rủi ro lô lỗi (Bài 3)
feats, _ = data.usable_features(b, cfg.DEFECT_FEATURES)
costs = B.defect_costs(b)
check("Chi phí bỏ sót 1 lô lỗi (USD)", round(costs["cost_miss_usd"]), 5518, round(costs["cost_miss_usd"]) == 5518)
rd = run_defect_v2(b, feats, cost_miss=costs["cost_miss_usd"], cost_inspect=costs["cost_inspect_usd"])
check("AUC ngoài mẫu (lô lỗi)", round(rd.auc_ci["auc"], 3), "khoảng 0,859", abs(rd.auc_ci["auc"] - 0.859) < 0.01)
g = B.gain_table(rd.data[cfg.DEFECT_TARGET].to_numpy(float), rd.oof).set_index("fraction_inspected")
got = f"{int(g.loc[0.2, 'defects_caught'])}/68"
check("Kiểm 20 % số lô bắt được", got, "50/68", got == "50/68")
check("Ngưỡng chi phí: số lô nhãn Cao / bắt được", f"{int(rd.best_cost['n_flagged'])} / {int(rd.best_cost['tp'])}",
      "236 / 47", int(rd.best_cost["n_flagged"]) == 236 and int(rd.best_cost["tp"]) == 47)
ct = rd.coef_truth_model.set_index("term")
for t, dap_an in (("uht_temp_avg", -8.0), ("acidity_sh", 7.5)):
    check(f"Hệ số {t} (đáp án {dap_an:g})", round(ct.loc[t, "beta_per_unit"], 2), "KTC chứa đáp án",
          bool(ct.loc[t, "truth_in_ci"]))

w = max(len(n) for n, *_ in rows)
for n, v, ex, ok in rows:
    print(f"{n:<{w}}  {str(v):<36} mong đợi {str(ex):<34} {ok}")
bad = sum(ok == "LỆCH" for *_, ok in rows)
print(f"\n{len(rows) - bad}/{len(rows)} mục ĐẠT" + ("" if bad == 0 else "  -> xem lại mục LỆCH"))