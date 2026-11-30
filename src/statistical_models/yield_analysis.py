"""Bài 4: hao hụt ra tiền, yield theo 4 câu hỏi của nhà máy.

1A Giám sát yield      Lô nào thấp bất thường, yield có giảm dần không?   I-MR + EWMA + quy tắc Nelson (tái dùng TV5)
1B Yield kỳ vọng        Yield thấp do sữa đầu vào hay do dây chuyền?       OLS yield ~ độ béo + protein, phần dư = hiệu suất
1C So sánh nhóm         Dây chuyền, ca, sản phẩm, trang trại nào kém hơn?  ANOVA + Tukey HSD, kèm khoảng tin cậy
1D Quy ra lít và tiền   Mất bao nhiêu sữa vì hao hụt?                       (100 − yield) % × lượng sữa đầu vào

Không còn "dự báo yield từ 13 thông số" và không có What-If: mô hình quan sát chỉ cho thấy liên quan,
không cho phép khuyến nghị chỉnh máy.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

from manufacturing_spc.nelson_rules import RULE_DESCRIPTIONS, nelson_flags
from manufacturing_spc.spc_charts import ewma, imr_limits

from . import config as cfg

TARGET = cfg.YIELD_TARGET


def ground_truth() -> dict | None:
    """Đáp án của bộ sinh (docs/ground_truth.md). None nếu không import được bộ sinh."""
    try:
        from lakehouse_storage.generate_mes_data import GROUND_TRUTH
    except Exception:  # noqa: BLE001 - chạy được cả khi thiếu thư viện của TV1
        return None
    return GROUND_TRUTH


def _order(b: pd.DataFrame) -> pd.DataFrame:
    """Sắp lô theo thời gian sản xuất (ngày, giờ bắt đầu)."""
    keys = [c for c in ("date_key", "start_time_key", "batch_key") if c in b.columns]
    return b.sort_values(keys).reset_index(drop=True)


def _lines(b: pd.DataFrame) -> list:
    return sorted(b["line_id"].dropna().unique()) if "line_id" in b.columns else [None]


# ------------------------------------------------------------------ 1A giám sát

def _phase1_mask(d: pd.DataFrame) -> np.ndarray:
    """Phase I = tháng đầu tiên có dữ liệu (giống TV5); ít hơn 20 lô thì lấy 1/3 đầu chuỗi."""
    month = (pd.to_numeric(d["date_key"]) // 100).to_numpy() if "date_key" in d.columns else None
    if month is not None:
        m = month == month.min()
        if m.sum() >= 20:
            return m
    m = np.zeros(len(d), bool)
    m[: max(len(d) // 3, 2)] = True
    return m


def monitor_series(d: pd.DataFrame, value: str, low_threshold: float | None = None, lam: float = cfg.YIELD_EWMA_LAMBDA) -> dict:
    """I-MR (giới hạn từ Phase I), EWMA và quy tắc Nelson cho một chuỗi theo lô đã sắp theo thời gian."""
    x = d[value].to_numpy(float)
    p1 = _phase1_mask(d)
    lim = imr_limits(x[p1])
    ew = ewma(x, lim.x_cl, lim.sigma, lam=lam)
    flags = nelson_flags(x, lim.x_cl, lim.sigma)
    flags = flags[[c for c in flags.columns if c.startswith("rule_")]].reset_index(drop=True)
    mr = np.r_[np.nan, np.abs(np.diff(x))]
    pts = pd.DataFrame({
        "batch_id": d["batch_id"].to_numpy(),
        "full_date": d["full_date"].astype(str).to_numpy() if "full_date" in d.columns else None,
        "line_id": d["line_id"].to_numpy() if "line_id" in d.columns else None,
        "value": x, "moving_range": mr, "ewma": ew["z"].to_numpy(), "ewma_ucl": ew["ucl"].to_numpy(),
        "ewma_lcl": ew["lcl"].to_numpy(), "phase": np.where(p1, "I", "II"),
        "below_lcl": x < lim.x_lcl, "above_ucl": x > lim.x_ucl, "ewma_signal": ew["signal"].to_numpy(),
    })
    if low_threshold is not None:
        pts["below_business_threshold"] = x < low_threshold
    rules = [c for c in flags.columns if flags[c].any()]
    pts["nelson_rules"] = [[int(c.split("_")[1]) for c in flags.columns if flags.loc[i, c]] for i in range(len(x))]
    alarm = pts["below_lcl"] | pts["above_ucl"] | pts["ewma_signal"] | pts["nelson_rules"].map(bool)
    if low_threshold is not None:
        alarm |= pts["below_business_threshold"]
    pts["alarm"] = alarm
    return {
        "limits": lim.to_dict(), "ewma_lambda": lam, "business_threshold": low_threshold,
        "n_points": int(len(x)), "n_phase1": int(p1.sum()), "n_alarms": int(alarm.sum()),
        "rules_triggered": {int(c.split("_")[1]): int(flags[c].sum()) for c in rules},
        "points": pts,
    }


def yield_monitor(b: pd.DataFrame) -> dict:
    """1A: mỗi dây chuyền một biểu đồ (hai dây chuyền có mức yield khác nhau)."""
    out = {}
    for line in _lines(b):
        d = _order(b if line is None else b[b["line_id"] == line])
        out[str(line)] = monitor_series(d, TARGET, low_threshold=cfg.YIELD_LOW_THRESHOLD)
    return out


# ----------------------------------------------------------- 1B yield kỳ vọng

def _ols(formula: str, d: pd.DataFrame):
    import statsmodels.formula.api as smf

    return smf.ols(formula, data=d).fit()


def _coef_table(res, truth: dict[str, float] | None = None) -> pd.DataFrame:
    ci = res.conf_int()
    t = pd.DataFrame({"term": res.params.index, "coef": res.params.values, "se": res.bse.values,
                      "ci_low": ci[0].values, "ci_high": ci[1].values, "p_value": res.pvalues.values})
    if truth:
        t["truth"] = t["term"].map(truth)
        t["truth_in_ci"] = np.where(t["truth"].notna(), (t["ci_low"] <= t["truth"]) & (t["truth"] <= t["ci_high"]), None)
    return t


def expected_yield(b: pd.DataFrame) -> dict:
    """1B: yield kỳ vọng chỉ từ nguyên liệu; hiệu suất dây chuyền = yield thật − yield kỳ vọng."""
    gt = ground_truth()
    d = b.dropna(subset=[TARGET, *cfg.YIELD_MILK_FEATURES]).copy()
    rhs = " + ".join(cfg.YIELD_MILK_FEATURES)
    m_milk = _ols(f"{TARGET} ~ {rhs}", d)
    truth_milk = None
    if gt:
        truth_milk = {"fat_in": gt["yield_fat_coef"], "protein_in": gt["yield_protein_coef"]}
    coef_milk = _coef_table(m_milk, truth_milk)

    # Kiểm tra đáp án đầy đủ hơn: thêm cờ lỗi (và nhiệt UHT trung bình của lô nếu có)
    extra = [c for c in (cfg.DEFECT_TARGET, "uht_temp_avg") if c in d.columns and d[c].notna().all()]
    m_full = _ols(f"{TARGET} ~ {rhs} + {' + '.join(extra)}", d) if extra else None
    truth_full = None
    if gt and m_full is not None:
        truth_full = {**truth_milk, cfg.DEFECT_TARGET: gt["yield_defect_coef"], "uht_temp_avg": gt["yield_uht_coef"]}

    d["yield_expected"] = m_milk.fittedvalues
    d["line_performance"] = d[TARGET] - d["yield_expected"]
    keep = [c for c in ("batch_id", "line_id", "full_date", "farm_id", "sku_id", "shift_code", "date_key",
                        "start_time_key", "batch_key", *cfg.YIELD_MILK_FEATURES, TARGET, cfg.DEFECT_TARGET,
                        "yield_expected", "line_performance") if c in d.columns]
    per_batch = d[keep]
    monitor = {str(line): monitor_series(_order(per_batch if line is None else per_batch[per_batch["line_id"] == line]),
                                         "line_performance")
               for line in _lines(per_batch)}
    return {
        "model_milk": m_milk, "coef_milk": coef_milk, "model_full": m_full,
        "coef_full": None if m_full is None else _coef_table(m_full, truth_full),
        "per_batch": per_batch, "performance_monitor": monitor,
    }


# ------------------------------------------------------------ 1C so sánh nhóm

def _group_means(d: pd.DataFrame, value: str, factor: str) -> pd.DataFrame:
    g = d.groupby(factor)[value]
    t = g.agg(n="size", mean="mean", sd="std").reset_index()
    q = stats.t.ppf(0.975, np.maximum(t["n"] - 1, 1))
    se = t["sd"] / np.sqrt(t["n"])
    t["ci_low"], t["ci_high"] = t["mean"] - q * se, t["mean"] + q * se
    return t.rename(columns={factor: "level"})


def _tukey(d: pd.DataFrame, value: str, factor: str) -> pd.DataFrame:
    from statsmodels.stats.multicomp import pairwise_tukeyhsd

    r = pairwise_tukeyhsd(d[value].to_numpy(float), d[factor].astype(str).to_numpy(), alpha=0.05)
    t = pd.DataFrame(r.summary().data[1:], columns=r.summary().data[0])
    t = t.rename(columns={"group1": "level_a", "group2": "level_b", "meandiff": "diff_b_minus_a",
                          "p-adj": "p_adj", "lower": "ci_low", "upper": "ci_high", "reject": "different"})
    t["verdict"] = np.where(t["different"], "khác biệt rõ", "chưa khác biệt rõ")
    return t


def compare_groups(per_batch: pd.DataFrame, b: pd.DataFrame) -> dict:
    """1C: hiệu suất dây chuyền theo dây chuyền, ca, sản phẩm; độ béo theo trang trại."""
    import statsmodels.api as sm

    gt = ground_truth()
    out = {"factors": {}, "anova": None}
    plan = [("line_performance", f, per_batch) for f in cfg.YIELD_GROUP_FACTORS] + [("fat_in", "farm_id", b)]
    for value, factor, d in plan:
        if factor not in d.columns:
            continue
        dd = d.dropna(subset=[value, factor])
        if dd[factor].nunique() < 2:
            out["factors"][factor] = {"value": value, "note": f"chỉ có 1 mức {factor}, không so sánh được"}
            continue
        out["factors"][factor] = {"value": value, "means": _group_means(dd, value, factor),
                                  "tukey": _tukey(dd, value, factor)}
    factors = [f for f in cfg.YIELD_GROUP_FACTORS if f in per_batch.columns and per_batch[f].nunique() > 1]
    if factors:
        m = _ols("line_performance ~ " + " + ".join(f"C({f})" for f in factors), per_batch.dropna(subset=factors))
        out["anova"] = sm.stats.anova_lm(m, typ=2).reset_index().rename(columns={"index": "term", "PR(>F)": "p_value"})
    if gt:
        out["truth"] = {
            "line_id": {"LINE_UHT_2 − LINE_UHT_1": gt["line_yield_offset"].get("LINE_UHT_2", 0.0)
                        - gt["line_yield_offset"].get("LINE_UHT_1", 0.0)},
            "shift_code": "không khác biệt", "sku_id": "không khác biệt",
            "farm_id (fat_in)": {k: gt["fat_mean"] + v for k, v in gt["farm_fat_offset"].items()},
        }
    return out


# ----------------------------------------------------------- 1D quy ra lít

def loss_litres(b: pd.DataFrame, expected: pd.DataFrame | None = None) -> dict:
    """1D: lượng sữa mất = (100 − yield) % × lượng sữa vào; tách phần do lô lỗi.

    Lượng sữa vào = flow_rate_avg (L/h, quy ước trong docs/ground_truth.md) × duration_min / 60.
    Phần do lô lỗi = hao hụt thật của lô lỗi − hao hụt lô đó sẽ có nếu là lô đạt (tỉ lệ hao hụt trung
    bình của các lô đạt cùng dây chuyền).
    """
    d = b.dropna(subset=[TARGET, "flow_rate_avg", "duration_min"]).copy()
    d["input_litres"] = d["flow_rate_avg"] * d["duration_min"] / 60.0
    d["loss_litres"] = (100.0 - d[TARGET]) / 100.0 * d["input_litres"]
    by = "line_id" if "line_id" in d.columns else None
    good = d[d[cfg.DEFECT_TARGET] == 0]
    base = good.groupby(by)[TARGET].mean() if by else pd.Series({None: good[TARGET].mean()})
    base_yield = d[by].map(base) if by else base.iloc[0]
    normal_loss = (100.0 - base_yield) / 100.0 * d["input_litres"]
    d["loss_due_to_defect_litres"] = np.where(d[cfg.DEFECT_TARGET] == 1,
                                              np.maximum(d["loss_litres"] - normal_loss, 0.0), 0.0)
    d["loss_other_litres"] = d["loss_litres"] - d["loss_due_to_defect_litres"]
    d["week_start"] = (pd.to_datetime(d["full_date"]) - pd.to_timedelta(pd.to_datetime(d["full_date"]).dt.weekday, unit="D")).dt.date.astype(str)
    agg = dict(n_batches=("batch_id", "size"), n_defect=(cfg.DEFECT_TARGET, "sum"),
               input_litres=("input_litres", "sum"), loss_litres=("loss_litres", "sum"),
               loss_due_to_defect_litres=("loss_due_to_defect_litres", "sum"),
               loss_other_litres=("loss_other_litres", "sum"))
    keys = ["week_start", by] if by else ["week_start"]
    weekly = d.groupby(keys).agg(**agg).reset_index()
    weekly["loss_pct"] = 100.0 * weekly["loss_litres"] / weekly["input_litres"]
    total = d.agg({"input_litres": "sum", "loss_litres": "sum", "loss_due_to_defect_litres": "sum",
                   "loss_other_litres": "sum"}).to_dict()
    cols = [c for c in ("batch_id", "line_id", "full_date", "week_start", TARGET, cfg.DEFECT_TARGET, "input_litres",
                        "loss_litres", "loss_due_to_defect_litres", "loss_other_litres") if c in d.columns]
    return {"per_batch": d[cols], "weekly": weekly, "total": {k: float(v) for k, v in total.items()},
            "baseline_yield_good_batches": {str(k): float(v) for k, v in base.items()},
            "days": int(d["full_date"].nunique())}
