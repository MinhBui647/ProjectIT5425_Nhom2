"""Bài 3: rủi ro lô lỗi (lô cần kiểm vi sinh).

1. Chọn biến BÊN TRONG vòng kiểm định chéo: Logistic phạt L1, C chọn bằng CV lồng trong từng fold theo
   quy tắc 1-SE (mô hình gọn nhất có log-loss trong 1 sai số chuẩn so với mức tốt nhất)
   (không chọn biến trên toàn bộ dữ liệu rồi mới kiểm định, tránh thổi phồng AUC).
2. Mô hình bàn giao: L1 trên toàn bộ dữ liệu để chọn biến, sau đó Logistic MLE (IRLS tự viết) trên các
   biến được chọn để có hệ số và khoảng tin cậy.
3. Kiểm tra bằng đáp án: mô hình đúng cấu trúc (uht_temp_avg + acidity_sh) phải có khoảng tin cậy chứa
   hệ số đã cài trong bộ sinh (docs/ground_truth.md).
4. AUC ngoài mẫu kèm khoảng tin cậy bootstrap theo nhóm lô.
5. Ngưỡng theo chi phí (bỏ sót một lô lỗi so với kiểm tra một lô, tính theo giá GDT), thay cho ngưỡng Youden.
6. Hiệu chỉnh xác suất: Hosmer–Lemeshow + bảng/biểu đồ hiệu chỉnh.
7. Không xuất joblib: web đọc hệ số trong defect_model_real.json (không phụ thuộc phiên bản sklearn).

Trong pipeline đây là Bài 3 (Bài 1, 2 là giám sát T² và điền dữ liệu cảm biến bị mất).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats
from scipy.special import expit
import sklearn
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler

from . import config as cfg
from .logistic import _std_design, hosmer_lemeshow, irls, roc_youden

_SK_VERSION = tuple(int(x) for x in re.match(r"(\d+)\.(\d+)", sklearn.__version__).groups())

Y = cfg.DEFECT_TARGET


def _l1_logreg(c: float) -> LogisticRegression:
    """Logistic phạt L1. scikit-learn 1.8 đổi cách khai báo (penalty="l1" -> l1_ratio=1), bản 1.10 bỏ hẳn
    cách cũ, nên chọn theo phiên bản đang cài để chạy được cả hai. random_state cố định để liblinear
    (duyệt biến theo thứ tự ngẫu nhiên) cho cùng kết quả mỗi lần chạy."""
    if _SK_VERSION >= (1, 8):
        return LogisticRegression(l1_ratio=1.0, C=c, solver="liblinear", max_iter=5000, random_state=cfg.SEED)
    return LogisticRegression(penalty="l1", C=c, solver="liblinear", max_iter=5000, random_state=cfg.SEED)


def _n_pos_groups(y: np.ndarray, groups: np.ndarray) -> int:
    """Số nhóm lô có lỗi: số fold không được vượt quá số này, nếu không sẽ có fold kiểm tra không có lô lỗi."""
    return int(len(np.unique(np.asarray(groups)[np.asarray(y) == 1])))


def strat_group_folds(y: np.ndarray, groups: np.ndarray, k: int, seed: int) -> list[tuple[np.ndarray, np.ndarray]]:
    """K-fold theo nhóm có phân tầng: nhóm có lỗi và nhóm không lỗi được chia vòng tròn (sau khi xáo) vào k fold,
    nên mỗi nhóm nằm trọn một fold và fold nào cũng có lô lỗi khi k ≤ số nhóm có lỗi."""
    y, groups = np.asarray(y), np.asarray(groups)
    rng = np.random.default_rng(seed)
    pos = rng.permutation(np.unique(groups[y == 1]))
    neg = rng.permutation(np.setdiff1d(np.unique(groups), pos))
    fold_of = {g: i % k for i, g in enumerate(pos)} | {g: (i + len(pos)) % k for i, g in enumerate(neg)}
    f = np.array([fold_of[g] for g in groups])
    return [(np.flatnonzero(f != i), np.flatnonzero(f == i)) for i in range(k)]


def _l1_fit(X: np.ndarray, y: np.ndarray, groups: np.ndarray, seed: int) -> tuple[StandardScaler, LogisticRegression, float]:
    """Logistic L1 trên dữ liệu chuẩn hóa; C chọn theo log-loss của CV theo nhóm (chỉ trên dữ liệu được đưa vào)."""
    sc = StandardScaler().fit(X)
    Z = sc.transform(X)
    k = max(2, min(cfg.DEFECT_INNER_SPLITS, _n_pos_groups(y, groups)))
    folds = [(tr, te) for tr, te in strat_group_folds(y, groups, k, seed)
             if 0 < y[tr].sum() < len(tr)]  # bỏ fold mà phần huấn luyện chỉ có một lớp (rất ít lô lỗi)
    cs = sorted(cfg.DEFECT_L1_CS)
    losses = np.zeros((len(cs), len(folds)))  # log-loss trung bình trên mỗi fold kiểm tra
    for a, c in enumerate(cs):
        for b, (tr, te) in enumerate(folds):
            m = _l1_logreg(c).fit(Z[tr], y[tr])
            p = np.clip(m.predict_proba(Z[te])[:, 1], 1e-9, 1 - 1e-9)
            losses[a, b] = -np.mean(y[te] * np.log(p) + (1 - y[te]) * np.log(1 - p))
    mean = losses.mean(1)
    se = losses.std(1, ddof=1) / np.sqrt(losses.shape[1]) if losses.shape[1] > 1 else np.zeros(len(cs))
    best = int(np.argmin(mean))
    # Quy tắc 1-SE (như glmnet lambda.1se): C nhỏ nhất (phạt mạnh nhất, ít biến nhất) có log-loss
    # không tệ hơn mức tốt nhất quá 1 sai số chuẩn
    best_c = next(c for a, c in enumerate(cs) if mean[a] <= mean[best] + se[best])
    m = _l1_logreg(best_c).fit(Z, y)
    return sc, m, float(best_c)


def nested_oof(X: np.ndarray, y: np.ndarray, groups: np.ndarray, features: list[str], seed: int) -> tuple[np.ndarray, pd.DataFrame]:
    """Xác suất ngoài mẫu; chuẩn hóa, chọn C và chọn biến đều chỉ học trên fold huấn luyện."""
    k = max(2, min(cfg.DEFECT_CV_SPLITS, _n_pos_groups(y, groups)))
    oof = np.full(len(y), np.nan)
    rows = []
    for f, (tr, te) in enumerate(strat_group_folds(y, groups, k, seed)):
        sc, m, c = _l1_fit(X[tr], y[tr], groups[tr], seed + 100 + f)
        oof[te] = m.predict_proba(sc.transform(X[te]))[:, 1]
        rows.append({"seed": seed, "fold": f, "C": c, "n_test": len(te), "defects_test": int(y[te].sum()),
                     **{feat: bool(abs(b) > 1e-10) for feat, b in zip(features, m.coef_[0])}})
    return oof, pd.DataFrame(rows)


def group_bootstrap_auc(y: np.ndarray, p: np.ndarray, groups: np.ndarray, n_boot: int = cfg.DEFECT_N_BOOT,
                        seed: int = cfg.SEED) -> dict:
    """KTC 95 % của AUC: lấy mẫu lặp lại theo nhóm lô (các bản sao của một lô đi cùng nhau)."""
    rng = np.random.default_rng(seed)
    uniq = np.unique(groups)
    idx_of = {g: np.flatnonzero(groups == g) for g in uniq}
    aucs = []
    for _ in range(n_boot):
        idx = np.concatenate([idx_of[g] for g in rng.choice(uniq, len(uniq), replace=True)])
        if 0 < y[idx].sum() < len(idx):
            aucs.append(roc_auc_score(y[idx], p[idx]))
    lo, hi = np.percentile(aucs, [2.5, 97.5])
    return {"auc": float(roc_auc_score(y, p)), "ci_low": float(lo), "ci_high": float(hi), "n_boot": len(aucs)}


def cost_curve(y: np.ndarray, p: np.ndarray, cost_miss: float, cost_inspect: float) -> tuple[pd.DataFrame, dict]:
    """Chi phí theo ngưỡng: cost_miss × số lô lỗi bỏ sót + cost_inspect × số lô bị gắn cờ (phải kiểm tra)."""
    thr = np.unique(np.r_[0.0, np.round(p, 6), 1.0 + 1e-9])
    rows = []
    for t in thr:
        flag = p >= t
        tp, fp = int((flag & (y == 1)).sum()), int((flag & (y == 0)).sum())
        fn, tn = int((~flag & (y == 1)).sum()), int((~flag & (y == 0)).sum())
        rows.append({"threshold": float(min(t, 1.0)), "n_flagged": tp + fp, "tp": tp, "fp": fp, "fn": fn, "tn": tn,
                     "sensitivity": tp / max(tp + fn, 1), "specificity": tn / max(tn + fp, 1)})
    t = pd.DataFrame(rows)
    t["cost"] = cost_miss * t["fn"] + cost_inspect * t["n_flagged"]
    best = t.loc[t["cost"].idxmin()].to_dict()
    return t, {k: (float(v) if isinstance(v, (float, np.floating)) else int(v)) for k, v in best.items()}


def calibration_table(y: np.ndarray, p: np.ndarray, n_bins: int = cfg.HL_GROUPS) -> pd.DataFrame:
    """Nhóm theo phân vị xác suất dự báo: xác suất trung bình so với tỉ lệ lỗi thực tế (KTC Wilson)."""
    order = np.argsort(p, kind="mergesort")
    rows = []
    z = stats.norm.ppf(0.975)
    for i, idx in enumerate(np.array_split(order, n_bins)):
        if len(idx) == 0:
            continue
        n, k = len(idx), float(y[idx].sum())
        ph = k / n
        den = 1 + z * z / n
        mid = (ph + z * z / (2 * n)) / den
        half = z * np.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / den
        rows.append({"bin": i + 1, "n": n, "p_mean": float(p[idx].mean()), "observed_rate": ph,
                     "observed_ci_low": max(0.0, mid - half), "observed_ci_high": min(1.0, mid + half),
                     "n_defect": int(k), "expected_defect": float(p[idx].sum())})
    return pd.DataFrame(rows)


def mle_table(X: np.ndarray, y: np.ndarray, names: list[str], truth: dict[str, float] | None = None) -> tuple[pd.DataFrame, dict]:
    """Logistic MLE (IRLS) trên biến chuẩn hóa; quy hệ số về đơn vị gốc, so với đáp án nếu có."""
    Xd, _, mu, sd = _std_design(X)
    r = irls(Xd, y)
    q = stats.norm.ppf(0.975)
    se = r.se
    sc = np.r_[1.0, sd]
    t = pd.DataFrame({
        "term": ["const", *names], "beta_std": r.beta, "se_std": se,
        "p_value": 2 * stats.norm.sf(np.abs(r.beta / se)),
        "or_per_sd": np.exp(r.beta), "or_per_sd_ci_low": np.exp(r.beta - q * se), "or_per_sd_ci_high": np.exp(r.beta + q * se),
        "beta_per_unit": r.beta / sc, "beta_per_unit_ci_low": (r.beta - q * se) / sc,
        "beta_per_unit_ci_high": (r.beta + q * se) / sc,
    })
    t.loc[0, ["beta_per_unit", "beta_per_unit_ci_low", "beta_per_unit_ci_high"]] = np.nan  # hệ số chặn: thang chuẩn hóa
    if truth:
        t["truth_per_unit"] = t["term"].map(truth)
        t["truth_in_ci"] = np.where(t["truth_per_unit"].notna(),
                                    (t["beta_per_unit_ci_low"] <= t["truth_per_unit"])
                                    & (t["truth_per_unit"] <= t["beta_per_unit_ci_high"]), None)
        t["sign_ok"] = np.where(t["truth_per_unit"].notna(),
                                np.sign(t["beta_per_unit"]) == np.sign(t["truth_per_unit"]), None)
    fit = {"irls": r, "mean": mu, "sd": sd, "p": expit(Xd @ r.beta)}
    return t, fit


@dataclass
class DefectV2:
    candidates: list[str]
    selected: list[str]
    l1_c: float
    selection_freq: pd.DataFrame
    folds: pd.DataFrame
    oof: np.ndarray
    auc_reps: list[float]
    auc_ci: dict
    coef_selected: pd.DataFrame
    fit_selected: dict
    coef_truth_model: pd.DataFrame | None
    truth_features: list[str]
    cost_table: pd.DataFrame
    best_cost: dict
    youden: dict
    calibration: pd.DataFrame
    hl_oof: dict
    data: pd.DataFrame


def run_defect_v2(df: pd.DataFrame, candidates: list[str], seed: int = cfg.SEED,
                  cost_miss: float = cfg.DEFECT_COST_MISS, cost_inspect: float = cfg.DEFECT_COST_INSPECT) -> DefectV2:
    """cost_miss, cost_inspect: chi phí bỏ sót 1 lô lỗi và kiểm 1 lô (run_models truyền vào theo giá GDT)."""
    d = df.dropna(subset=[*candidates, Y]).reset_index(drop=True)
    X, y, g = d[candidates].to_numpy(float), d[Y].to_numpy(float), d[cfg.GROUP_COL].to_numpy()

    oofs, fold_tabs = [], []
    for r in range(cfg.CV_REPEATS):
        o, ft = nested_oof(X, y, g, candidates, seed + r)
        oofs.append(o)
        fold_tabs.append(ft)
    folds = pd.concat(fold_tabs, ignore_index=True)
    oof = oofs[0]
    auc_reps = [float(roc_auc_score(y, o)) for o in oofs]
    freq = folds[candidates].mean().rename("selection_frequency").rename_axis("feature").reset_index()

    sc, m, c = _l1_fit(X, y, g, seed)
    selected = [f for f, b in zip(candidates, m.coef_[0]) if abs(b) > 1e-10]
    if not selected:  # L1 bỏ hết: giữ biến có tần suất chọn cao nhất để vẫn có mô hình bàn giao
        selected = [freq.sort_values("selection_frequency", ascending=False)["feature"].iloc[0]]

    from .yield_analysis import ground_truth

    gt = ground_truth()
    truth = None
    if gt:
        truth = {"uht_temp_avg": gt["defect_uht_coef"], "acidity_sh": gt["defect_acidity_coef"] / gt["acidity_sd"]}
    coef_sel, fit_sel = mle_table(d[selected].to_numpy(float), y, selected, truth)
    truth_feats = [f for f in cfg.DEFECT_TRUTH_FEATURES if f in d.columns]
    coef_truth = mle_table(d[truth_feats].to_numpy(float), y, truth_feats, truth)[0] if truth_feats else None

    cost_t, best = cost_curve(y, oof, cost_miss, cost_inspect)
    return DefectV2(
        candidates=candidates, selected=selected, l1_c=c, selection_freq=freq, folds=folds, oof=oof,
        auc_reps=auc_reps, auc_ci=group_bootstrap_auc(y, oof, g, seed=seed), coef_selected=coef_sel,
        fit_selected=fit_sel, coef_truth_model=coef_truth, truth_features=truth_feats, cost_table=cost_t,
        best_cost=best, youden=roc_youden(y, oof), calibration=calibration_table(y, oof),
        hl_oof=hosmer_lemeshow(y, oof), data=d,
    )
