"""Bài 3: hồi quy Logistic ước lượng MLE bằng IRLS tự viết (NumPy).

    P(y=1|x) = 1 / (1 + exp(−xᵀβ))
    β(t+1)   = β(t) + (XᵀWX)⁻¹ Xᵀ(y − p),   W = diag(p(1 − p))     (Newton–Raphson = IRLS)

irls() có giảm bước (step-halving) để log-likelihood không bao giờ giảm. Kèm Hosmer–Lemeshow và ROC/Youden.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy import stats
from scipy.special import expit
from sklearn.metrics import roc_auc_score, roc_curve

from . import config as cfg


def log_likelihood(X: np.ndarray, y: np.ndarray, beta: np.ndarray) -> float:
    eta = X @ beta
    return float(np.sum(y * eta - np.logaddexp(0.0, eta)))  # ổn định số khi |eta| lớn


@dataclass
class IRLSResult:
    beta: np.ndarray
    cov: np.ndarray            # (XᵀWX)⁻¹ tại nghiệm: ma trận hiệp phương sai MLE
    loglik: float
    n_iter: int
    converged: bool
    history: list[float] = field(default_factory=list)
    separation_warning: bool = False

    @property
    def se(self) -> np.ndarray:
        return np.sqrt(np.diag(self.cov))


def irls(X: np.ndarray, y: np.ndarray, max_iter: int = 100, tol: float = 1e-10) -> IRLSResult:
    """Newton–Raphson / IRLS cho Logistic. X đã có cột hệ số chặn."""
    X, y = np.asarray(X, float), np.asarray(y, float)
    beta = np.zeros(X.shape[1])
    ll = log_likelihood(X, y, beta)
    history, converged, it = [ll], False, 0
    for it in range(1, max_iter + 1):
        p = expit(X @ beta)
        w = p * (1 - p)
        H = X.T @ (X * w[:, None])            # XᵀWX (Fisher information)
        if np.linalg.cond(H) > 1e12:          # tách biệt hoàn toàn: W -> 0, XᵀWX suy biến, MLE không tồn tại
            break
        step = np.linalg.solve(H, X.T @ (y - p))
        t = 1.0
        while True:  # giảm bước nếu bước Newton đầy đủ làm log-likelihood giảm
            new = beta + t * step
            new_ll = log_likelihood(X, y, new)
            if new_ll >= ll - 1e-12 or t < 1e-10:
                break
            t /= 2
        beta, delta = new, np.max(np.abs(t * step))
        history.append(new_ll)
        done = delta < tol or abs(new_ll - ll) < tol * (abs(ll) + tol)
        ll = new_ll
        if done:
            converged = True
            break
    p = expit(X @ beta)
    w = p * (1 - p)
    cov = np.linalg.pinv(X.T @ (X * w[:, None]))
    # dấu hiệu tách biệt (gần) hoàn toàn: hệ số rất lớn trên thang chuẩn hóa, xác suất dồn về 0/1
    sep = bool(np.max(np.abs(beta[1:])) > 10 or (not converged)
               or (np.any((y == 1) & (p > 1 - 1e-6)) and np.any((y == 0) & (p < 1e-6))))
    return IRLSResult(beta, cov, ll, it, converged, history, sep)


def hosmer_lemeshow(y: np.ndarray, p: np.ndarray, g: int = cfg.HL_GROUPS) -> dict:
    """Kiểm định Hosmer–Lemeshow: chia theo thập phân vị xác suất dự báo, so số lỗi quan sát và kỳ vọng."""
    order = np.argsort(p, kind="mergesort")
    rows = []
    for idx in np.array_split(order, g):
        if len(idx) == 0:
            continue
        n_g, o1, e1 = len(idx), float(y[idx].sum()), float(p[idx].sum())
        rows.append({"n": n_g, "p_mean": float(p[idx].mean()), "observed_1": o1, "expected_1": e1,
                     "observed_0": n_g - o1, "expected_0": n_g - e1})
    t = pd.DataFrame(rows)
    with np.errstate(divide="ignore", invalid="ignore"):
        terms = (t.observed_1 - t.expected_1) ** 2 / t.expected_1 + (t.observed_0 - t.expected_0) ** 2 / t.expected_0
    stat = float(np.nansum(terms))
    df = len(t) - 2
    return {"statistic": stat, "df": df, "p_value": float(stats.chi2.sf(stat, df)), "table": t}


def roc_youden(y: np.ndarray, p: np.ndarray) -> dict:
    fpr, tpr, thr = roc_curve(y, p)
    j = tpr - fpr
    i = int(np.argmax(j))
    pred = p >= thr[i]
    tp, fn = int((pred & (y == 1)).sum()), int((~pred & (y == 1)).sum())
    tn, fp = int((~pred & (y == 0)).sum()), int((pred & (y == 0)).sum())
    return {"auc": float(roc_auc_score(y, p)), "fpr": fpr, "tpr": tpr, "thresholds": thr,
            "youden_j": float(j[i]), "threshold": float(min(thr[i], 1.0)),
            "sensitivity": tp / max(tp + fn, 1), "specificity": tn / max(tn + fp, 1),
            "confusion": {"tp": tp, "fn": fn, "tn": tn, "fp": fp}}


def _std_design(Xtr: np.ndarray, Xte: np.ndarray | None = None):
    """Chuẩn hóa theo tập huấn luyện và thêm cột hệ số chặn. Trả về (Xtr, Xte, mean, sd)."""
    mu, sd = Xtr.mean(0), Xtr.std(0)
    sd = np.where(sd > 0, sd, 1.0)
    add = lambda Z: np.column_stack([np.ones(len(Z)), Z])  # noqa: E731
    return add((Xtr - mu) / sd), (None if Xte is None else add((Xte - mu) / sd)), mu, sd
