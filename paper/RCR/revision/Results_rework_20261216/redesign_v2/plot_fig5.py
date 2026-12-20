"""Publication-grade Figure 5 (Section 3.4: 3-panel capture expenditure, early capture acceleration, and commitment horizon) + standalone SI near-optimal bounds figure."""

from __future__ import annotations

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from style_common import (
    APRICOT,
    BLUE_DEEP,
    INK,
    MM_PER_INCH,
    ORANGE,
    OUT_DIR,
    REVISION,
    SLATE,
    SPINE,
    TEAL,
    TEAL_PALE,
    VIOLET,
    W_MM,
    WHITE,
    Freeze,
    init_rcparams,
    mm_rect,
    panel_label,
    style_axes,
)

H_MM = 138.0


def plot_si_near_optimal_bounds(q) -> None:
    """Export standalone SI figure of certified commitment-loss lower bounds across near-optimal planning tolerances."""
    si_w, si_h = 96.0, 76.0
    fig = plt.figure(figsize=(si_w / MM_PER_INCH, si_h / MM_PER_INCH), dpi=600, facecolor=WHITE)
    ax = fig.add_axes([14.5 / si_w, 12.5 / si_h, 77.5 / si_w, 58.0 / si_h])
    style_axes(ax, grid_axis="y")

    tol = q.bounds.index.to_numpy(float)
    y_pool = q.bounds["Y"].to_numpy(float)
    n_prop = q.bounds["N"].to_numpy(float)

    ax.axvline(0.10, color="#7A8891", linestyle="--", linewidth=0.8, zorder=2)
    ax.plot(
        tol,
        y_pool,
        color=ORANGE,
        linestyle="-",
        linewidth=1.45,
        marker="o",
        markersize=3.8,
        markerfacecolor=ORANGE,
        markeredgecolor=WHITE,
        markeredgewidth=0.45,
        zorder=4,
        label="POOL",
    )
    ax.plot(
        tol,
        n_prop,
        color=VIOLET,
        linestyle="--",
        linewidth=1.35,
        marker="s",
        markersize=3.6,
        markerfacecolor=WHITE,
        markeredgecolor=VIOLET,
        markeredgewidth=0.9,
        zorder=4,
        label="PROP",
    )

    ax.set_xlim(-0.025, 0.53)
    ax.set_ylim(-0.6, 15.5)
    ax.set_yticks([0, 3, 6, 9, 12, 15])
    ax.set_xticks([0.0, 0.1, 0.2, 0.3, 0.4, 0.5])
    ax.set_xticklabels(["0", "0.1", "0.2", "0.3", "0.4", "0.5"], fontsize=6.8)
    ax.set_ylabel("Lower bound on loss (CNY billion)", fontsize=7.5, color=INK, labelpad=2.8)
    ax.set_xlabel("Planning cost tolerance (%)", fontsize=7.5, color=INK, labelpad=3.0)

    ax.legend(
        loc="upper right",
        bbox_to_anchor=(0.99, 0.99),
        frameon=False,
        fontsize=6.5,
        handlelength=1.7,
        handletextpad=0.45,
        labelspacing=0.30,
    )

    si_png = OUT_DIR / "Fig_S_near_optimal_bounds.png"
    fig.savefig(si_png, dpi=600, facecolor=WHITE)
    plt.close(fig)
    print("Saved:", si_png)


def main() -> None:
    init_rcparams()
    q = Freeze(REVISION).fig5()

    fig = plt.figure(figsize=(W_MM / MM_PER_INCH, H_MM / MM_PER_INCH), dpi=600, facecolor=WHITE)

    # =========================================================================
    # Panel a (top-left): Waterfall decomposition (POOL-Imp - Best spatial)
    # =========================================================================
    panel_label(fig, 2.0, 4.0, "a", H_MM)
    ax_a = fig.add_axes(mm_rect(14.0, 9.5, 78.0, 48.0, H_MM))
    style_axes(ax_a, grid_axis="y")

    labs = [
        "Variable\nO&M",
        "Capture\ncapital",
        "Fixed\nO&M",
        "CO$_2$\nT&S",
        "Product\nfreight",
        "Fuel &\nequip.",
        "Op. &\nturnover",
        "Total",
    ]
    vals = np.r_[q.changes, q.total]
    xpos = np.arange(len(vals))
    bw = 0.56

    ax_a.axhline(0.0, color=SPINE, linewidth=0.65, zorder=2)

    level = 0.0
    for i, (xx, val) in enumerate(zip(xpos, vals)):
        is_total = i == len(vals) - 1
        start = 0.0 if is_total else level
        end = start + float(val)
        level = end
        bottom = min(start, end)
        height = abs(end - start)
        col = SLATE if is_total else (ORANGE if val >= 0 else BLUE_DEEP)
        ax_a.bar(xx, height, bottom=bottom, width=bw, color=col, edgecolor=col, linewidth=0.4, zorder=3)

        if i < len(vals) - 1:
            ax_a.plot([xx + bw / 2, xx + 1 - bw / 2], [end, end], color="#6E7D86", linestyle=":", linewidth=0.7, zorder=2)

        lbl = f"{val:+.1f}".replace("-", "−")
        if is_total or val >= 0:
            ax_a.text(xx, end + 1.3, lbl, ha="center", va="bottom", fontsize=6.0, color=SPINE, zorder=5)
        else:
            ax_a.text(xx, bottom - 1.5, lbl, ha="center", va="top", fontsize=6.0, color=SPINE, zorder=5)

    ax_a.set_xlim(-0.6, len(vals) - 0.4)
    ax_a.set_ylim(-4, 65)
    ax_a.set_yticks([0, 15, 30, 45, 60])
    ax_a.set_xticks(xpos)
    ax_a.set_xticklabels(labs, fontsize=5.65, color=INK)
    ax_a.set_ylabel("Discounted cost change (CNY billion)", fontsize=7.4, color=INK, labelpad=2.8)

    # =========================================================================
    # Panel b (bottom-left): Cost-difference benchmarks (Table 2 moved to Fig 5b)
    # =========================================================================
    panel_label(fig, 2.0, 70.5, "b", H_MM)
    ax_b = fig.add_axes(mm_rect(26.5, 76.5, 65.5, 48.0, H_MM))
    style_axes(ax_b, grid_axis="x")

    # Verified intervals from Freeze tables / former Table 2 (CNY billion)
    # Bottom (y=0) to Top (y=2)
    benchmarks = [
        ("vs. REF-Imp", (31.95, 33.15), (31.79, 33.11), None, None),
        ("Commitment loss\n(vs. G*)", (47.30, 51.02), (47.14, 50.98), "2.98–3.23%", "2.97–3.22%"),
        ("vs. Original plan", (64.14, 65.22), (60.13, 61.40), None, None),
    ]
    y_rows = np.arange(len(benchmarks), dtype=float)
    off = 0.165
    bar_h = 0.22

    for yi, (_, pool_iv, prop_iv, pool_pct, prop_pct) in enumerate(benchmarks):
        for dy, (lo_v, hi_v), pct_txt, col, lbl_leg in (
            (+off, pool_iv, pool_pct, ORANGE, "POOL-Imp" if yi == 2 else None),
            (-off, prop_iv, prop_pct, VIOLET, "PROP-Imp" if yi == 2 else None),
        ):
            yy = yi + dy
            # Pale extent bar from 0 to upper bound
            ax_b.barh(yy, hi_v, left=0.0, height=bar_h, color=col, alpha=0.22, edgecolor="none", zorder=2)
            # Crisp solid interval band from lower to upper bound
            ax_b.barh(
                yy,
                hi_v - lo_v,
                left=lo_v,
                height=bar_h,
                color=col,
                edgecolor=col,
                linewidth=0.4,
                zorder=3,
                label=lbl_leg,
            )
            ax_b.plot([lo_v, hi_v], [yy, yy], marker="|", linestyle="none", color=col, markersize=4.8, markeredgewidth=0.9, zorder=4)
            txt = f"{lo_v:.2f}–{hi_v:.2f}"
            if pct_txt:
                txt = f"{txt} ({pct_txt})"
            ax_b.text(hi_v + 1.4, yy, txt, va="center", ha="left", fontsize=5.85, color=INK, fontweight="bold" if pct_txt else "normal", zorder=5)

    ax_b.set_xlim(0, 108)
    ax_b.set_ylim(-0.55, 2.55)
    ax_b.set_xticks([0, 20, 40, 60, 80])
    ax_b.set_yticks(y_rows)
    ax_b.set_yticklabels([b[0] for b in benchmarks], fontsize=6.4, color=INK)
    ax_b.get_yticklabels()[1].set_fontweight("bold")
    ax_b.set_xlabel("Additional discounted cost (CNY billion)", fontsize=7.4, color=INK, labelpad=3.0)

    ax_b.legend(
        loc="lower right",
        bbox_to_anchor=(1.0, 0.02),
        ncol=1,
        frameon=False,
        fontsize=6.2,
        handlelength=1.1,
        handletextpad=0.38,
        labelspacing=0.30,
    )

    # =========================================================================
    # Panel c (right column, full height): Commitment horizon + AF/capture scissor
    # =========================================================================
    panel_label(fig, 97.5, 4.0, "c", H_MM)
    ax_ct = fig.add_axes(mm_rect(111.0, 9.5, 56.0, 52.0, H_MM))
    style_axes(ax_ct, grid_axis="y")

    hyrs = q.t.index.to_numpy(float)
    lo = q.t["regret_L_bn"].to_numpy(float)
    hi = q.t["regret_U_bn"].to_numpy(float)
    af = q.t["AF_future"].to_numpy(float)
    cap45 = q.t["physical_capture_by_2045"].to_numpy(float)

    ax_ct.fill_between(hyrs, lo, hi, color=APRICOT, alpha=0.48, linewidth=0, zorder=1)
    ax_ct.vlines(hyrs, lo, hi, color=ORANGE, linewidth=1.75, zorder=3)
    for y_arr in (lo, hi):
        ax_ct.plot(hyrs, y_arr, marker="_", linestyle="none", color=ORANGE, markersize=5.0, markeredgewidth=1.0, zorder=4)

    ax_ct.set_xlim(2027.5, 2062.5)
    ax_ct.set_ylim(0, 60)
    ax_ct.set_yticks([0, 20, 40, 60])
    ax_ct.set_xticks(hyrs)
    ax_ct.tick_params(axis="x", labelbottom=False)
    ax_ct.set_ylabel("Commitment loss\n(CNY billion)", fontsize=7.3, color=INK, labelpad=2.5)
    ax_ct.legend(
        handles=[
            Line2D([0], [0], color=ORANGE, linewidth=1.75, marker="_", markersize=5.0, label="Loss bounds (POOL-Imp vs. G*)"),
        ],
        loc="upper left",
        bbox_to_anchor=(0.01, 1.02),
        frameon=False,
        fontsize=6.25,
        handlelength=1.3,
        handletextpad=0.4,
    )

    ax_cb = fig.add_axes(mm_rect(111.0, 70.5, 56.0, 54.0, H_MM))
    style_axes(ax_cb, grid_axis="y")

    ax_cb.fill_between(hyrs, 410, af, color=TEAL_PALE, alpha=0.48, linewidth=0, zorder=1)
    ax_cb.plot(
        hyrs,
        af,
        color=TEAL,
        linewidth=1.45,
        marker="o",
        markersize=3.6,
        markerfacecolor=TEAL,
        markeredgecolor=WHITE,
        markeredgewidth=0.4,
        zorder=4,
        label="AF use (2030–2060)",
    )

    ax_cb.set_xlim(2027.5, 2062.5)
    ax_cb.set_ylim(410, 585)
    ax_cb.set_yticks([450, 500, 550])
    ax_cb.tick_params(axis="y", labelcolor=TEAL)
    ax_cb.set_xticks(hyrs)
    ax_cb.set_xticklabels([str(int(y)) for y in hyrs], fontsize=6.35)
    ax_cb.set_ylabel("AF use (Mtce)", fontsize=7.3, color=TEAL, labelpad=2.4)
    ax_cb.set_xlabel("Committed through year", fontsize=7.4, color=INK, labelpad=3.0)

    ax_cb2 = ax_cb.twinx()
    ax_cb2.spines["top"].set_visible(False)
    ax_cb2.spines["left"].set_visible(False)
    ax_cb2.spines["bottom"].set_visible(False)
    ax_cb2.spines["right"].set_color(SPINE)
    ax_cb2.spines["right"].set_linewidth(0.6)
    ax_cb2.tick_params(axis="y", direction="out", length=2.6, width=0.55, color=SPINE, labelcolor=ORANGE, labelsize=6.7, pad=2.2)

    ax_cb2.plot(
        hyrs,
        cap45,
        color=ORANGE,
        linestyle="--",
        linewidth=1.35,
        marker="s",
        markersize=3.3,
        markerfacecolor=WHITE,
        markeredgecolor=ORANGE,
        markeredgewidth=0.85,
        zorder=5,
        label="Cum. capture by 2045",
    )
    ax_cb2.set_ylim(180, 560)
    ax_cb2.set_yticks([200, 350, 500])
    ax_cb2.set_ylabel("Cum. capture by 2045 (Mt)", fontsize=7.3, color=ORANGE, labelpad=2.4)

    h_db1, l_db1 = ax_cb.get_legend_handles_labels()
    h_db2, l_db2 = ax_cb2.get_legend_handles_labels()
    ax_cb.legend(
        h_db1 + h_db2,
        l_db1 + l_db2,
        loc="lower center",
        bbox_to_anchor=(0.50, 1.015),
        ncol=2,
        frameon=False,
        fontsize=5.9,
        handlelength=1.2,
        handletextpad=0.3,
        columnspacing=0.65,
        borderpad=0.0,
    )

    out_png = OUT_DIR / "Figure_5.png"
    out_pdf = OUT_DIR / "Figure_5.pdf"
    fig.savefig(out_png, dpi=600, facecolor=WHITE)
    fig.savefig(out_pdf, facecolor=WHITE)
    plt.close(fig)
    print("Saved:", out_png, "and", out_pdf)
    print(
        f"Verified Fig 5 (3-panel): total={q.total:.2f}, "
        f"tol_0.10={q.bounds.loc[0.10].to_dict()}, regret_2030={lo[0]:.2f}-{hi[0]:.2f}, "
        f"cap45_range={cap45[0]:.1f}->{cap45[-1]:.1f}"
    )

    plot_si_near_optimal_bounds(q)


if __name__ == "__main__":
    main()
