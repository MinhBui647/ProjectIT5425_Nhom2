"""Hình cho báo cáo. Màu theo quy chuẩn nhóm: #184C78 (bình thường), #D97706 (cảnh báo), #D9534F (lỗi).
Mỗi chuỗi còn được phân biệt bằng kiểu đường/marker và legend, không chỉ bằng màu."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402,F401
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy import stats  # noqa: E402

BLUE, AMBER, RED, GRAY = "#184C78", "#D97706", "#D9534F", "#6B7280"
plt.rcParams.update({
    "figure.dpi": 110, "savefig.dpi": 140, "font.size": 9.5, "axes.titlesize": 10.5,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
    "grid.color": "#E5E7EB", "grid.linewidth": 0.6, "axes.edgecolor": "#9CA3AF",
    "legend.frameon": False, "lines.linewidth": 2,
})

def _save(fig, out: Path, name: str) -> Path:
    p = out / name
    fig.tight_layout()
    fig.savefig(p, bbox_inches="tight")
    plt.close(fig)
    return p

def fig_em_loglik(history, out: Path) -> Path:
    fig, ax = plt.subplots(figsize=(5.6, 3.6))
    ax.plot(np.arange(len(history)), history, color=BLUE, marker="o", ms=4)
    ax.set(xlabel="Vòng lặp EM", ylabel="Log-likelihood dữ liệu quan sát",
           title="Điền dữ liệu cảm biến (EM) – Log-likelihood qua các vòng lặp (không giảm)")
    return _save(fig, out, "fig03_em_loglik.png")

def fig_em_rmse(rmse_z, out: Path) -> Path:
    """RMSE trên ô bị xóa: tập train, tập valid MCAR, tập valid mất tín hiệu 10–15 phút."""
    titles = {"train": "Train, MCAR 10 %", "valid_mcar": "Valid, MCAR 10 %",
              "valid_mat_tin_hieu": "Valid, mất tín hiệu 10–15 phút"}
    n_missing = rmse_z[rmse_z["bien"] == "TOAN_BO"].set_index("tap")["so_o_bi_xoa"]
    splits = [k for k in titles if n_missing.get(k, 0) > 0]
    methods = [("trung_binh", AMBER, None, "điền trung bình (của train)"),
               ("noi_suy_thoi_gian", "#9CA3AF", "///", "nội suy theo thời gian trong lô"),
               ("EM", BLUE, None, "EM (kỳ vọng có điều kiện)")]
    fig, axes = plt.subplots(1, len(splits), figsize=(5.2 * len(splits), 4.0), sharey=True, squeeze=False)
    ymax = np.nanmax(rmse_z[[m for m, *_ in methods if m in rmse_z]].to_numpy(float))
    for ax, split in zip(axes[0], splits):
        t = rmse_z[rmse_z["tap"] == split].set_index("bien")
        tot = t.loc["TOAN_BO"]
        t = t.drop(index="TOAN_BO")
        present = [m for m in methods if m[0] in t and t[m[0]].notna().any()]
        w = 0.8 / len(present)
        x = np.arange(len(t))
        for i, (m, col, hatch, lab) in enumerate(present):
            ax.bar(x - 0.4 + w * (i + 0.5), t[m], width=w * 0.92, color=col, hatch=hatch, edgecolor="white",
                   linewidth=0.6, label=lab)
        ax.set(xticks=x, title=f"{titles[split]}\nEM {tot['EM']:.3f} | trung bình {tot['trung_binh']:.3f}"
               + (f" | nội suy {tot['noi_suy_thoi_gian']:.3f}" if pd.notna(tot.get("noi_suy_thoi_gian")) else ""))
        ax.set_xticklabels(t.index, rotation=30, ha="right")
        ax.set_ylim(0, ymax * 1.15)
    axes[0][0].set_ylabel("RMSE (đơn vị z-score)")
    handles, labels = [], []
    for ax in axes[0]:
        for h, lab in zip(*ax.get_legend_handles_labels()):
            if lab not in labels:
                handles.append(h)
                labels.append(lab)
    fig.suptitle("Điền dữ liệu cảm biến (EM) – RMSE trên các ô bị xóa; µ và Σ chỉ học trên tập train", fontsize=11)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    fig.legend(handles, labels, loc="lower center", ncol=3, frameon=False)
    p = out / "fig04_em_rmse.png"
    fig.savefig(p, bbox_inches="tight")
    plt.close(fig)
    
    return p

def fig_t2_distribution(t2: np.ndarray, p: int, limit: float, rate: float, alpha: float, out: Path) -> Path:
    """Phân phối T² Phase II so với χ²(p)."""
    t2 = np.asarray(t2, float)
    t2 = t2[np.isfinite(t2)]
    fig, ax = plt.subplots(figsize=(7.2, 3.9))
    hi = max(np.quantile(t2, 0.999), limit * 1.15)
    bins = np.linspace(0, hi, 70)
    ax.hist(np.clip(t2, 0, hi), bins=bins, density=True, color=BLUE, alpha=0.85, edgecolor="white", linewidth=0.5,
            label="T² các phút Phase II (lô chưa thấy)")
    x = np.linspace(0.01, hi, 400)
    ax.plot(x, stats.chi2.pdf(x, p), color=AMBER, ls="--", label=f"χ²({p}) lý thuyết")
    ax.axvline(limit, color=RED, lw=1.5)
    ax.text(limit, ax.get_ylim()[1] * 0.92, f"ngưỡng χ² = {limit:.1f}  \nvượt ngưỡng: {100 * rate:.2f} %  \n"
            f"(kỳ vọng α = {100 * alpha:.2f} %)  ", color="#374151", fontsize=8.5, va="top", ha="right")
    ax.set(xlabel="Hotelling T²", ylabel="Mật độ", title="Giám sát – T² trên dữ liệu kiểm định khớp χ² lý thuyết")
    ax.legend(loc="center right")
    return _save(fig, out, "fig01_t2_phan_phoi.png")

def fig_t2_detection(faults: pd.DataFrame, batch_level: pd.DataFrame, out: Path) -> Path:
    """Tỉ lệ lô bị gắn cờ: lô đạt (báo sai) và lô có lỗi giả lập."""
    methods = [("Hotelling T²", BLUE, None), ("3 sigma từng cảm biến", AMBER, "///")]
    scen = list(dict.fromkeys(faults["kich_ban"]))
    labels = dict(zip(faults["kich_ban"], faults["nhan"]))
    groups = ["Lô đạt, không chèn lỗi\n(báo sai)"] + [labels[k] for k in scen]
    vals = {m: [float(batch_level.set_index("phuong_phap").loc[m, "ti_le_gan_co_lo_dat"])]
            + [float(faults[(faults.kich_ban == k) & (faults.phuong_phap == m)]["ti_le_bat_lo_loi"].iloc[0])
               for k in scen] for m, *_ in methods}
    fig, ax = plt.subplots(figsize=(7.6, 4.0))
    x = np.arange(len(groups))
    w = 0.36
    for i, (m, col, hatch) in enumerate(methods):
        k = int(batch_level.set_index("phuong_phap").loc[m, "k"])
        bars = ax.bar(x + (i - 0.5) * w, vals[m], width=w * 0.94, color=col, hatch=hatch, edgecolor="white",
                      linewidth=0.6, label=f"{m} (gắn cờ khi ≥ {k} phút vượt ngưỡng)")
        for r, v in zip(bars, vals[m]):
            ax.text(r.get_x() + r.get_width() / 2, v + 0.015, f"{100 * v:.0f} %", ha="center", fontsize=8.5,
                    color="#374151")
    ax.set(xticks=x, ylim=(0, 1.12), ylabel="Tỉ lệ lô bị gắn cờ",
           title="Giám sát – lô cần kiểm tra trên Phase II: báo sai thấp, bắt lỗi giả lập (15 phút, 2 sd)")
    ax.set_xticklabels(groups, fontsize=8.5)
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.legend(loc="upper left")
    return _save(fig, out, "fig02_t2_bat_loi.png")

# ------------------------------------------------- Phần 2: hao hụt (fig05–fig08) và rủi ro lô lỗi (fig09–fig10)

def fig_yield_monitor(monitors: dict, out: Path, name: str = "fig05_yield_monitor.png",
                      title: str = "Hao hụt – Giám sát yield theo lô (I-MR, giới hạn từ Phase I)",
                      ylabel: str = "Yield (%)") -> Path:
    """Mỗi dây chuyền một hàng: giá trị từng lô, đường tâm, UCL/LCL, ngưỡng nghiệp vụ và điểm báo động."""
    n = len(monitors)
    fig, axes = plt.subplots(n, 1, figsize=(9.5, 2.9 * n), squeeze=False, sharex=False)
    for ax, (line, m) in zip(axes[:, 0], monitors.items()):
        p, lim = m["points"], m["limits"]
        x = np.arange(len(p))
        ax.plot(x, p["value"], color=BLUE, lw=1, marker="o", ms=2.5, label="giá trị từng lô")
        ax.axhline(lim["x_cl"], color=GRAY, lw=1, label="đường tâm")
        ax.axhline(lim["x_ucl"], color=AMBER, lw=1.2, ls="--", label="UCL / LCL")
        ax.axhline(lim["x_lcl"], color=AMBER, lw=1.2, ls="--")
        if m.get("business_threshold") is not None:
            ax.axhline(m["business_threshold"], color=RED, lw=1.2, ls=":", label=f"ngưỡng {m['business_threshold']:g} %")
        a = p["alarm"].to_numpy()
        ax.scatter(x[a], p["value"][a], s=34, color=RED, zorder=4, edgecolor="white", label="báo động")
        n1 = int((p["phase"] == "I").sum())
        ax.axvline(n1 - 0.5, color="#9CA3AF", lw=0.8)
        ax.text(n1 - 0.5, ax.get_ylim()[1], " Phase II →", va="top", fontsize=8, color="#374151")
        ax.set(ylabel=ylabel, title=f"{line}: {m['n_alarms']} lô báo động / {m['n_points']} lô")
    axes[-1, 0].set_xlabel("Thứ tự lô theo thời gian")
    axes[0, 0].legend(loc="upper center", bbox_to_anchor=(0.5, 1.42), ncol=5, fontsize=8)
    fig.suptitle(title, fontsize=11, y=1.02)
    return _save(fig, out, name)


def fig_expected_yield(per_batch: pd.DataFrame, coef: pd.DataFrame, out: Path) -> Path:
    fig, ax = plt.subplots(1, 2, figsize=(9.5, 3.8))
    good = per_batch["batch_defect_flag"] == 0
    ax[0].scatter(per_batch.loc[good, "fat_in"], per_batch.loc[good, "yield_recovery_pct"], s=12, color=BLUE,
                  alpha=0.6, label="lô đạt")
    ax[0].scatter(per_batch.loc[~good, "fat_in"], per_batch.loc[~good, "yield_recovery_pct"], s=26, color=RED,
                  marker="x", label="lô lỗi")
    ax[0].set(xlabel="Độ béo sữa vào (%)", ylabel="Yield (%)", title="Yield theo độ béo")
    ax[0].legend(loc="lower right")
    c = coef[coef["term"] != "Intercept"].reset_index(drop=True)
    y = np.arange(len(c))
    ax[1].errorbar(c["coef"], y, xerr=[c["coef"] - c["ci_low"], c["ci_high"] - c["coef"]], fmt="o", color=BLUE,
                   capsize=4, label="ước lượng, KTC 95 %")
    if "truth" in c:
        ax[1].scatter(c["truth"], y, marker="D", s=40, color=AMBER, zorder=4, label="đáp án bộ sinh")
    ax[1].set(yticks=y, yticklabels=c["term"], xlabel="Điểm yield cho mỗi 1 % thành phần",
              title="Hệ số yield kỳ vọng so với đáp án")
    ax[1].legend(loc="lower right", fontsize=8)
    fig.suptitle("Hao hụt – Yield kỳ vọng từ nguyên liệu", fontsize=11)
    return _save(fig, out, "fig06_yield_expected.png")


def fig_group_ci(factors: dict, out: Path) -> Path:
    items = [(f, v) for f, v in factors.items() if "means" in v]
    fig, axes = plt.subplots(1, len(items), figsize=(3.3 * len(items), 3.6), squeeze=False)
    for ax, (f, v) in zip(axes[0], items):
        t = v["means"]
        y = np.arange(len(t))
        ax.errorbar(t["mean"], y, xerr=[np.maximum(t["mean"] - t["ci_low"], 0).fillna(0),
                                        np.maximum(t["ci_high"] - t["mean"], 0).fillna(0)], fmt="o", color=BLUE, capsize=4)
        ax.set(yticks=y, yticklabels=t["level"], title=f"{f}", xlabel="hiệu suất (điểm)" if v["value"] != "fat_in" else "độ béo (%)")
        if v["value"] != "fat_in":
            ax.axvline(0, color=GRAY, lw=0.8, ls="--")
    fig.suptitle("Hao hụt – Trung bình theo nhóm, KTC 95 % (khoảng chồng nhau: chưa khác biệt rõ)", fontsize=11)
    return _save(fig, out, "fig07_yield_groups.png")


def fig_loss_weekly(weekly: pd.DataFrame, out: Path) -> Path:
    w = weekly.groupby("week_start")[["loss_due_to_defect_litres", "loss_other_litres"]].sum().reset_index()
    fig, ax = plt.subplots(figsize=(9, 3.6))
    x = np.arange(len(w))
    ax.bar(x, w["loss_other_litres"], color=BLUE, label="hao hụt thông thường")
    ax.bar(x, w["loss_due_to_defect_litres"], bottom=w["loss_other_litres"], color=RED, label="phần do lô lỗi")
    ax.set(xticks=x, xlabel="Tuần bắt đầu", ylabel="Lít sữa mất", title="Hao hụt – Lít sữa mất mỗi tuần (cả hai dây chuyền)")
    ax.set_xticklabels(w["week_start"], rotation=45, ha="right", fontsize=8)
    ax.legend(loc="upper right")
    return _save(fig, out, "fig08_yield_loss_weekly.png")


def fig_defect_v2(cost: pd.DataFrame, best: dict, calib: pd.DataFrame, auc_ci: dict, youden: dict, out: Path,
                  ratio: float = 10.0) -> Path:
    fig, ax = plt.subplots(1, 3, figsize=(13, 3.9))
    ax[0].plot([0, 1], [0, 1], color="#9CA3AF", lw=1, ls="--")
    ax[0].plot(youden["fpr"], youden["tpr"], color=BLUE, drawstyle="steps-post",
               label=f"ngoài mẫu: AUC {auc_ci['auc']:.2f} ({auc_ci['ci_low']:.2f}–{auc_ci['ci_high']:.2f})")
    ax[0].scatter([1 - best["specificity"]], [best["sensitivity"]], s=50, color=RED, zorder=4, label="ngưỡng theo chi phí")
    ax[0].set(xlabel="1 − độ đặc hiệu", ylabel="Độ nhạy", title="ROC (CV lồng, chọn biến trong fold)")
    ax[0].legend(loc="lower right", fontsize=8)
    ax[1].plot(cost["threshold"], cost["cost"], color=BLUE)
    ax[1].axvline(best["threshold"], color=RED, ls="--", lw=1)
    ax[1].set(xscale="symlog", xlabel="Ngưỡng xác suất", ylabel="Tổng chi phí (USD)",
              title=f"Chi phí: bỏ sót = {ratio:.1f} × kiểm tra → ngưỡng {best['threshold']:.3f}")
    ax[1].set_xscale("symlog", linthresh=0.01)
    ax[1].set_xlim(0, 1)
    lim = max(calib["p_mean"].max(), calib["observed_ci_high"].max()) * 1.05
    ax[2].plot([0, lim], [0, lim], color="#9CA3AF", lw=1, ls="--", label="hiệu chỉnh hoàn hảo")
    ax[2].errorbar(calib["p_mean"], calib["observed_rate"],
                   yerr=[np.maximum(calib["observed_rate"] - calib["observed_ci_low"], 0),
                         np.maximum(calib["observed_ci_high"] - calib["observed_rate"], 0)],
                   fmt="o", color=BLUE, capsize=3, label="nhóm thập phân vị")
    ax[2].set(xlabel="Xác suất dự báo trung bình", ylabel="Tỉ lệ lỗi thực tế", title="Biểu đồ hiệu chỉnh (ngoài mẫu)")
    ax[2].legend(loc="upper left", fontsize=8)
    fig.suptitle("Rủi ro lô lỗi – ROC, chi phí theo ngưỡng, hiệu chỉnh (ngoài mẫu)", fontsize=11)
    return _save(fig, out, "fig09_defect_roc_cost_calibration.png")


def fig_defect_gain(gain: pd.DataFrame, out: Path) -> Path:
    """Kiểm k % số lô rủi ro cao nhất bắt được bao nhiêu % lô lỗi, so với chọn ngẫu nhiên."""
    fig, ax = plt.subplots(figsize=(7.5, 3.8))
    x = 100 * gain["fraction_inspected"]
    ax.plot([0, 100], [0, 100], color="#9CA3AF", lw=1, ls="--", label="chọn ngẫu nhiên")
    ax.plot(np.r_[0, x], np.r_[0, gain["pct_caught"]], color=BLUE, marker="o", label="chọn theo mô hình")
    for xi, yi, n in zip(x, gain["pct_caught"], gain["defects_caught"]):
        ax.annotate(f"{yi:.0f} % ({n} lô)", (xi, yi), textcoords="offset points", xytext=(4, -12), fontsize=8)
    ax.set(xlim=(0, 100), ylim=(0, 105), xlabel="% số lô đem đi kiểm (rủi ro cao nhất trước)",
           ylabel="% lô lỗi bắt được", title="Rủi ro lô lỗi – Kiểm bao nhiêu lô thì bắt được bao nhiêu lô lỗi (ngoài mẫu)")
    ax.legend(loc="lower right")
    return _save(fig, out, "fig10_defect_gain.png")
