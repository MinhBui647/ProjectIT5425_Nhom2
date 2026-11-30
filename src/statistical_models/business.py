"""Quy kết quả mô hình ra tiền và ra quyết định cho người quản lý.

- Giá sữa tham chiếu: giá sữa bột nguyên kem (WMP) của phiên GDT gần nhất, quy về USD/lít sữa tươi.
  Đây là giá thế giới, không phải giá thu mua ở Việt Nam: web cho người dùng nhập giá thật để thay.
- Chi phí lô lỗi: bỏ sót một lô lỗi mất trọn giá trị nguyên liệu của lô (lít sữa vào × giá sữa).
- Bảng thu hồi: kiểm k % số lô có rủi ro cao nhất thì bắt được bao nhiêu lô lỗi.
- Xếp hạng lô trong ngày, nhãn Cao / Trung bình / Thấp và lý do viết bằng lời.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as cfg


def price_usd_per_litre(wmp_usd_per_tonne) -> np.ndarray:
    """Giá WMP (USD/tấn) quy về USD cho 1 lít sữa tươi."""
    return np.asarray(wmp_usd_per_tonne, float) / cfg.WMP_LITRES_PER_TONNE


def input_litres(b: pd.DataFrame) -> pd.Series:
    """Lít sữa vào của mỗi lô = flow_rate_avg (L/h) × duration_min / 60."""
    return b["flow_rate_avg"] * b["duration_min"] / 60.0


def defect_costs(b: pd.DataFrame, inspect_usd: float = cfg.DEFECT_INSPECT_COST_USD) -> dict:
    """Chi phí bỏ sót một lô lỗi (theo giá GDT phiên mới nhất) và chi phí kiểm một lô.

    Không có giá GDT thì dùng tỉ lệ ví dụ DEFECT_COST_MISS : DEFECT_COST_INSPECT trong config."""
    if "gdt_wmp_usd" not in b.columns or b["gdt_wmp_usd"].isna().all():
        miss = inspect_usd * cfg.DEFECT_COST_MISS / cfg.DEFECT_COST_INSPECT
        return {"litres_per_batch": None, "gdt_wmp_usd_per_tonne": None, "price_usd_per_litre": None,
                "price_date": None, "cost_miss_usd": miss, "cost_inspect_usd": float(inspect_usd),
                "ratio_miss_to_inspect": miss / inspect_usd, "bayes_threshold": inspect_usd / miss,
                "note": "Không có giá GDT: dùng tỉ lệ ví dụ trong config."}
    d = b.dropna(subset=["gdt_wmp_usd", "flow_rate_avg", "duration_min"]).sort_values(["date_key", "batch_key"])
    litres = float(input_litres(d).median())
    wmp = float(d["gdt_wmp_usd"].iloc[-1])
    price = float(price_usd_per_litre(wmp))
    miss = litres * price
    return {"litres_per_batch": litres, "gdt_wmp_usd_per_tonne": wmp, "price_usd_per_litre": price,
            "price_date": str(d["full_date"].iloc[-1]), "cost_miss_usd": miss, "cost_inspect_usd": float(inspect_usd),
            "ratio_miss_to_inspect": miss / inspect_usd,
            "bayes_threshold": inspect_usd / miss,
            "note": "Bỏ sót 1 lô lỗi = mất trọn giá trị nguyên liệu của lô (chưa tính thu hồi sản phẩm, uy tín). "
                    "Chi phí kiểm 1 lô là ví dụ; web cho quản lý nhập số thật."}


def gain_table(y: np.ndarray, p: np.ndarray, fractions=cfg.GAIN_FRACTIONS, batches_per_day: float | None = None) -> pd.DataFrame:
    """Kiểm k % số lô có xác suất cao nhất thì bắt được bao nhiêu lô lỗi (so với chọn ngẫu nhiên)."""
    y, p = np.asarray(y, float), np.asarray(p, float)
    order = np.argsort(-p, kind="mergesort")
    rows = []
    for f in fractions:
        k = int(round(f * len(y)))
        caught = int(y[order[:k]].sum())
        rows.append({"fraction_inspected": f, "n_inspected": k, "defects_caught": caught,
                     "defects_total": int(y.sum()), "pct_caught": 100.0 * caught / max(y.sum(), 1),
                     "pct_caught_random": 100.0 * f,
                     "inspect_per_day": None if batches_per_day is None else round(f * batches_per_day, 1)})
    return pd.DataFrame(rows)


def risk_label(p: np.ndarray, threshold: float, base_rate: float) -> np.ndarray:
    """Cao: vượt ngưỡng chi phí (nên kiểm). Trung bình: trên tỉ lệ lỗi chung. Thấp: còn lại."""
    p = np.asarray(p, float)
    return np.where(p >= threshold, "Cao", np.where(p >= base_rate, "Trung bình", "Thấp"))


def reasons(d: pd.DataFrame, features: list[str], beta_std: dict, mean: dict, sd: dict, top: int = 2) -> list[str]:
    """Lý do bằng lời: các biến đẩy rủi ro lên nhiều nhất (đóng góp β_j·z_j > 0 vào logit)."""
    out = []
    z = np.column_stack([(d[f].to_numpy(float) - mean[f]) / sd[f] for f in features])
    b = np.array([beta_std[f] for f in features])
    contrib = z * b
    for i in range(len(d)):
        idx = [j for j in np.argsort(-contrib[i]) if contrib[i, j] > 0.25][:top]
        parts = []
        for j in idx:
            f = features[j]
            word = "cao" if z[i, j] > 0 else "thấp"
            parts.append(f"{cfg.FEATURE_LABELS.get(f, f)} {word} hơn bình thường "
                         f"({d[f].iloc[i]:.2f} so với trung bình {mean[f]:.2f})")
        out.append("; ".join(parts) if parts else "không có thông số nào lệch đáng kể")
    return out


def daily_ranking(d: pd.DataFrame, p: np.ndarray, threshold: float, base_rate: float,
                  features: list[str], beta_std: dict, mean: dict, sd: dict) -> pd.DataFrame:
    """Bảng cho web: mỗi lô một dòng, xếp theo rủi ro trong từng ngày."""
    keep = [c for c in ("full_date", "line_id", "batch_id", "batch_key") if c in d.columns]
    t = d[keep].copy()
    if "batch_key" in t.columns:
        t["batch_key"] = t["batch_key"].astype("int64")  # batch_scope ép số về float64
    t["risk_probability"] = np.asarray(p, float)
    t["risk_label"] = risk_label(p, threshold, base_rate)
    t["should_inspect"] = t["risk_probability"] >= threshold
    # lô nhãn Thấp không ghi lý do, để người xem không hiểu nhầm là lô có vấn đề
    t["reason"] = np.where(t["risk_label"] == "Thấp", "Không có dấu hiệu đáng lo",
                           reasons(d, features, beta_std, mean, sd))
    t["rank_in_day"] = t.groupby("full_date")["risk_probability"].rank(ascending=False, method="first").astype(int)
    if cfg.DEFECT_TARGET in d.columns:
        t["actual_defect"] = d[cfg.DEFECT_TARGET].astype(int).to_numpy()
    return t.sort_values(["full_date", "rank_in_day"]).reset_index(drop=True)


def money_loss(loss_per_batch: pd.DataFrame, b: pd.DataFrame, line_gap_points: float | None = None) -> dict:
    """1D quy ra tiền: lít mất × giá sữa tham chiếu của phiên GDT gần nhất trước ngày sản xuất."""
    price = b[["batch_id", "gdt_wmp_usd"]] if "gdt_wmp_usd" in b.columns else b[["batch_id"]].assign(gdt_wmp_usd=np.nan)
    d = loss_per_batch.merge(price.drop_duplicates("batch_id"), on="batch_id", how="left")
    d["price_usd_per_litre"] = price_usd_per_litre(d["gdt_wmp_usd"])
    for c in ("loss_litres", "loss_due_to_defect_litres", "loss_other_litres"):
        d[c.replace("_litres", "_usd")] = d[c] * d["price_usd_per_litre"]
    d["defect_batch_value_usd"] = np.where(d[cfg.DEFECT_TARGET] == 1, d["input_litres"] * d["price_usd_per_litre"], 0.0)
    keys = ["week_start", "line_id"] if "line_id" in d.columns else ["week_start"]
    weekly = d.groupby(keys).agg(loss_usd=("loss_usd", "sum"), loss_due_to_defect_usd=("loss_due_to_defect_usd", "sum"),
                                 loss_other_usd=("loss_other_usd", "sum"),
                                 price_usd_per_litre=("price_usd_per_litre", "mean")).reset_index()
    total = {c: float(d[c].sum()) for c in ("loss_usd", "loss_due_to_defect_usd", "loss_other_usd", "defect_batch_value_usd")}
    out = {"per_batch": d, "weekly": weekly, "total": total,
           "price_range_usd_per_litre": [float(d["price_usd_per_litre"].min()), float(d["price_usd_per_litre"].max())]}
    if line_gap_points is not None and "line_id" in d.columns:
        l2 = d[d["line_id"] == "LINE_UHT_2"]
        # dây chuyền 2 thấp hơn dây chuyền 1 |gap| điểm yield sau khi trừ ảnh hưởng của sữa vào
        out["line2_gap"] = {"points": float(line_gap_points),
                            "litres": float(-line_gap_points / 100.0 * l2["input_litres"].sum()),
                            "usd": float((-line_gap_points / 100.0 * l2["input_litres"] * l2["price_usd_per_litre"]).sum())}
    return out


def fao_trend(b: pd.DataFrame) -> list[dict]:
    """Chỉ số giá sữa FAO theo tháng (bối cảnh giá, không đưa vào mô hình)."""
    if "fao_dairy_index" not in b.columns:
        return []
    d = b.dropna(subset=["fao_dairy_index"]).copy()
    d["month"] = pd.to_datetime(d["full_date"]).dt.strftime("%Y-%m")
    m = d.groupby("month")["fao_dairy_index"].mean().reset_index()
    return [{"month": r.month, "fao_dairy_index": float(r.fao_dairy_index)} for r in m.itertuples()]
