"""Publication-grade Figure 4 (Section 3.3: Cutoff mechanisms and CO2 capture shifts)."""

from __future__ import annotations

import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm, to_rgba
from matplotlib.patches import Patch
from style_common import (
    APRICOT,
    BLUE_DEEP,
    BLUE_SOFT,
    BORDER,
    GRAY_EDGE,
    GRAY_LIGHT,
    INK,
    MM_PER_INCH,
    ORANGE,
    OUT_DIR,
    REVISION,
    SLATE,
    SPINE,
    TEAL,
    W_MM,
    WHITE,
    Freeze,
    add_scs_inset,
    assert_scs_clearance,
    draw_scale_bar,
    init_rcparams,
    load_china_shapes,
    mm_rect,
    panel_label,
    style_axes,
)

H_MM = 159.0
MISSING = "#E4E7E9"

DIV_CMAP = LinearSegmentedColormap.from_list(
    "capture_delta_cum",
    [
        (0.00, "#155684"),
        (0.22, "#498EB8"),
        (0.41, "#B5D8E9"),
        (0.50, "#F7F7F5"),
        (0.59, "#FAD8B4"),
        (0.78, "#E58A48"),
        (1.00, "#AA3E12"),
    ],
    N=513,
)
DIV_NORM = TwoSlopeNorm(vmin=-10.0, vcenter=0.0, vmax=72.0)


def load_data():
    freeze = Freeze(REVISION)
    q = freeze.fig4()

    r_dir = REVISION / "R1_20261215/03_Reproducibility/data"
    g_dir = REVISION / "results_basis_20261215/data"

    lim = pd.read_csv(r_dir / "annual_limits.csv")
    lim = lim[lim["series"] == "Y"].sort_values("year").set_index("year")

    # Exit-timing cutoff mechanism for REF-exclusive biomass
    cet = pd.read_csv(g_dir / "coverage_exit_timing.csv")
    c_a = cet[(cet["key"] == "A") & (cet["fuel"] == "bio")].copy()
    c_a["grp"] = np.where(c_a["category"] == "early", "early", "other")
    exit_piv = c_a.pivot_table(index="last_receivers_lost", columns="grp", values="exclusive", aggfunc="sum", fill_value=0.0).sort_index()
    exit_piv["sum"] = exit_piv["early"] + exit_piv["other"]
    exit_piv["cum_pct"] = 100.0 * exit_piv["sum"].cumsum() / exit_piv["sum"].sum()
    assert np.isclose(exit_piv["sum"].sum(), 169.987, atol=0.02)
    assert np.isclose(exit_piv.loc[2040, "cum_pct"], 76.76, atol=0.1)

    # Cumulative 2045-2060 physical CO2 capture difference (POOL-Imp minus REF) by province
    pm = pd.read_csv(g_dir / "provincial_mechanism.csv")
    pm = pm[(pm["series"] == "Y") & (pm["anchor"] == "B") & (pm["plan"] == "Y_A") & (pm["replay"] == "A")].copy()
    pm["delta_cum"] = pm["G5_captured_Mt"] - pm["G1_captured_Mt"]
    delta_cum = pm.set_index("province")["delta_cum"]
    assert np.isclose(delta_cum.sum(), 370.65, atol=0.1)

    loc = pd.read_csv(g_dir / "location_by_year.csv")
    loc = (
        loc[
            (loc["series"] == "Y")
            & (loc["comparison"] == "from_frozen_reference")
            & (loc["metric"] == "captured_Mt")
            & (loc["year"] >= 2045)
        ]
        .sort_values("year")
        .set_index("year")
    )

    geo = pd.read_csv(r_dir / "geography.csv")
    yp = geo[(geo["first"] == "Y") & (geo["second"] == "P")].iloc[0]
    pt = geo[(geo["first"] == "P") & (geo["second"] == "T")].iloc[0]

    w = freeze.annual("B").loc[lim.index, "w"]
    assert np.isclose((lim["planned"] * w).sum(), q.plan.planned, atol=1e-4)
    assert np.isclose((lim["actual"] * w).sum(), q.plan.real_use, atol=1e-4)
    assert np.isclose(yp["capture_line_pct"], q.rates[1], atol=1e-6)
    assert np.isclose(pt["capture_line_pct"], q.rates[2], atol=1e-6)

    return q, lim, exit_piv, delta_cum, loc, float(yp["capture_line_pct"]), float(pt["capture_line_pct"])


def choropleth_colors(gdf, delta: pd.Series) -> list:
    return [DIV_CMAP(DIV_NORM(delta[p])) if p in delta.index else to_rgba(MISSING) for p in gdf.short_name]


def main() -> None:
    init_rcparams()
    q, lim, exit_piv, delta_cum, loc, rate_yp, rate_pt = load_data()
    main_gdf, scs_gdf, nine_dash, scs_bounds = load_china_shapes()
    assert set(main_gdf.short_name) - set(delta_cum.index) == {"上海", "台湾", "香港", "澳门"}

    fig = plt.figure(figsize=(W_MM / MM_PER_INCH, H_MM / MM_PER_INCH), dpi=600, facecolor=WHITE)

    # =========================================================================
    # Panel a (left): Annual AF supply planned vs implemented, 2030-2060
    # =========================================================================
    panel_label(fig, 2.0, 4.0, "a", H_MM)
    ax_al = fig.add_axes(mm_rect(13.0, 12.0, 59.5, 44.0, H_MM))
    style_axes(ax_al, grid_axis="y")

    yrs = lim.index.to_numpy()
    planned_y = lim["planned"].to_numpy()
    actual_y = lim["actual"].to_numpy()

    ax_al.fill_between(yrs, actual_y, planned_y, color=APRICOT, alpha=0.58, linewidth=0, zorder=1, label="Shortfall")
    ax_al.plot(
        yrs,
        planned_y,
        color=SLATE,
        linestyle="--",
        linewidth=1.35,
        marker="o",
        markersize=3.8,
        markerfacecolor=WHITE,
        markeredgecolor=SLATE,
        markeredgewidth=0.9,
        zorder=3,
        label="POOL",
    )
    ax_al.plot(
        yrs,
        actual_y,
        color=ORANGE,
        linestyle="-",
        linewidth=1.45,
        marker="o",
        markersize=3.8,
        markerfacecolor=ORANGE,
        markeredgecolor=WHITE,
        markeredgewidth=0.45,
        zorder=4,
        label="POOL-Imp",
    )

    ax_al.set_xlim(2027.5, 2062.5)
    ax_al.set_ylim(0, 25)
    ax_al.set_xticks(yrs)
    ax_al.set_xticklabels([str(y) for y in yrs], fontsize=6.7)
    ax_al.set_yticks(range(0, 26, 5))
    ax_al.set_ylabel("Annual AF (Mtce yr$^{-1}$)", fontsize=7.6, color=INK, labelpad=3.2)
    ax_al.set_xlabel("Year", fontsize=7.6, color=INK, labelpad=3.0)

    handles_al, labels_al = ax_al.get_legend_handles_labels()
    order_al = [1, 2, 0]
    ax_al.legend(
        [handles_al[i] for i in order_al],
        [labels_al[i] for i in order_al],
        loc="upper left",
        bbox_to_anchor=(0.01, 1.01),
        frameon=False,
        fontsize=6.7,
        handlelength=1.7,
        handletextpad=0.45,
        labelspacing=0.30,
    )

    # =========================================================================
    # Panel a (right): Cumulative 2030-2060 ceiling vs implemented
    # =========================================================================
    ax_ar = fig.add_axes(mm_rect(86.0, 12.0, 19.0, 44.0, H_MM))
    style_axes(ax_ar, grid_axis="y")

    z = q.plan
    desig = float(z.exact_schedules)
    reall = float(z.unmatched_max - z.exact_schedules)
    impl = float(z.real_use)
    deficit = float(z.planned - z.real_use)

    bw = 0.56
    ax_ar.bar(0, desig, width=bw, color=BLUE_DEEP, edgecolor=BLUE_DEEP, linewidth=0.4, zorder=3, label="Designated")
    ax_ar.bar(
        0, reall, bottom=desig, width=bw, color=BLUE_SOFT, edgecolor=BLUE_SOFT, linewidth=0.4, zorder=3, label="Reallocated"
    )
    ax_ar.bar(1, impl, width=bw, color=ORANGE, edgecolor=ORANGE, linewidth=0.4, zorder=3)
    ax_ar.bar(
        1,
        deficit,
        bottom=impl,
        width=bw,
        color=APRICOT,
        alpha=0.65,
        edgecolor=ORANGE,
        linewidth=0.55,
        linestyle="--",
        zorder=2,
    )
    ax_ar.axhline(float(z.planned), color=SLATE, linestyle="--", linewidth=0.95, zorder=4)
    ax_ar.text(
        0.5,
        float(z.planned) + 18.0,
        "POOL",
        ha="center",
        va="bottom",
        fontsize=6.4,
        color=SLATE,
        bbox={"facecolor": WHITE, "edgecolor": "none", "pad": 0.4},
        zorder=5,
    )

    ax_ar.set_xlim(-0.58, 1.58)
    ax_ar.set_ylim(0, 680)
    ax_ar.set_xticks([0, 1])
    ax_ar.set_xticklabels(["Ceiling", "POOL-\nImp"], fontsize=6.5)
    ax_ar.set_yticks([0, 200, 400, 600])
    ax_ar.set_ylabel("Cumulative (Mtce)", fontsize=7.5, color=INK, labelpad=2.2)

    ax_ar.legend(
        loc="lower center",
        bbox_to_anchor=(0.48, 1.005),
        ncol=1,
        frameon=False,
        fontsize=6.4,
        handlelength=1.05,
        handletextpad=0.38,
        labelspacing=0.18,
    )

    # =========================================================================
    # Panel b: REF-exclusive biomass cutoff by last local buyer exit wave
    # =========================================================================
    panel_label(fig, 109.5, 4.0, "b", H_MM)
    ax_b = fig.add_axes(mm_rect(121.0, 12.0, 45.5, 44.0, H_MM))
    style_axes(ax_b, grid_axis="y")

    eyrs = exit_piv.index.to_numpy(float)
    early_v = exit_piv["early"].to_numpy(float)
    other_v = exit_piv["other"].to_numpy(float)
    cum_pct = exit_piv["cum_pct"].to_numpy(float)

    ax_b.bar(eyrs, early_v, width=2.7, color=BLUE_DEEP, edgecolor=BLUE_DEEP, linewidth=0.35, zorder=3, label="Early closure")
    ax_b.bar(
        eyrs,
        other_v,
        bottom=early_v,
        width=2.7,
        color=GRAY_LIGHT,
        edgecolor=GRAY_EDGE,
        linewidth=0.4,
        zorder=3,
        label="Other exits",
    )

    ax_b.set_xlim(2027.0, 2063.0)
    ax_b.set_ylim(0, 66)
    ax_b.set_xticks(eyrs)
    ax_b.set_xticklabels([str(int(y)) for y in eyrs], fontsize=6.4)
    ax_b.set_yticks([0, 20, 40, 60])
    ax_b.set_ylabel("REF-exclusive bio. lost (Mtce)", fontsize=7.4, color=INK, labelpad=2.5)
    ax_b.set_xlabel("Last local buyer exit year", fontsize=7.4, color=INK, labelpad=3.0)

    ax_b2 = ax_b.twinx()
    ax_b2.spines["top"].set_visible(False)
    ax_b2.spines["left"].set_visible(False)
    ax_b2.spines["bottom"].set_visible(False)
    ax_b2.spines["right"].set_color(SPINE)
    ax_b2.spines["right"].set_linewidth(0.6)
    ax_b2.tick_params(axis="y", direction="out", length=2.6, width=0.55, color=SPINE, labelcolor=TEAL, labelsize=6.7, pad=2.2)

    ax_b2.axvline(2040.0, color="#7A8891", linestyle="--", linewidth=0.75, zorder=2)
    ax_b2.plot(
        eyrs,
        cum_pct,
        color=TEAL,
        linewidth=1.4,
        marker="o",
        markersize=3.5,
        markerfacecolor=TEAL,
        markeredgecolor=WHITE,
        markeredgewidth=0.45,
        zorder=5,
        label="Cumulative share",
    )
    ax_b2.text(2039.2, 81.5, f"{exit_piv.loc[2040, 'cum_pct']:.1f}%", ha="right", va="bottom", fontsize=6.4, fontweight="bold", color=TEAL, zorder=6)
    ax_b2.set_ylim(0, 108)
    ax_b2.set_yticks([0, 25, 50, 75, 100])
    ax_b2.set_ylabel("Cumulative (%)", fontsize=7.4, color=TEAL, labelpad=2.5)

    h1, l1 = ax_b.get_legend_handles_labels()
    h2, l2 = ax_b2.get_legend_handles_labels()
    ax_b.legend(
        h1 + h2,
        l1 + l2,
        loc="lower center",
        bbox_to_anchor=(0.50, 1.005),
        ncol=2,
        frameon=False,
        fontsize=6.05,
        handlelength=1.1,
        handletextpad=0.35,
        columnspacing=0.65,
        labelspacing=0.22,
    )

    # =========================================================================
    # Panel c: Cumulative 2045-2060 physical CO2 capture difference (POOL-Imp - REF)
    # =========================================================================
    panel_label(fig, 2.0, 65.0, "c", H_MM)
    bounds = main_gdf.total_bounds.copy()
    bounds[[0, 1]] -= 35000.0
    bounds[[2, 3]] += 35000.0
    map_x_mm, map_y_mm, map_w_mm = 3.0, 67.0, 83.5
    map_h_mm = map_w_mm * (bounds[3] - bounds[1]) / (bounds[2] - bounds[0])

    ax_map = fig.add_axes(mm_rect(map_x_mm, map_y_mm, map_w_mm, map_h_mm, H_MM), zorder=1)
    ax_map.set_xlim(bounds[0], bounds[2])
    ax_map.set_ylim(bounds[1], bounds[3])
    ax_map.set_aspect("equal", adjustable="box")
    ax_map.set_axis_off()
    main_gdf.plot(ax=ax_map, color=choropleth_colors(main_gdf, delta_cum), edgecolor=BORDER, linewidth=0.30, zorder=1)
    draw_scale_bar(ax_map, bounds, length_km=1000, x_frac=0.045, y_frac=0.095)

    ax_scs, scs_rect = add_scs_inset(
        fig,
        77.5,
        129.2,
        H_MM,
        scs_gdf,
        nine_dash,
        scs_bounds,
        scs_w_mm=12.6,
        lw=0.25,
        fill_colors=choropleth_colors(scs_gdf, delta_cum),
    )
    scs_gap = assert_scs_clearance(main_gdf, bounds, map_x_mm, map_y_mm, map_w_mm, scs_rect, min_gap_mm=1.4)

    # Horizontal colorbar cleanly below mainland map
    ax_cb = fig.add_axes(mm_rect(10.0, 145.5, 53.0, 2.6, H_MM))
    cb = mpl.colorbar.ColorbarBase(ax_cb, cmap=DIV_CMAP, norm=DIV_NORM, orientation="horizontal")
    cb.outline.set_edgecolor(SPINE)
    cb.outline.set_linewidth(0.5)
    cb.set_ticks([-10.0, 0.0, 20.0, 40.0, 60.0])
    cb.ax.set_xticklabels(["−10", "0", "20", "40", "60"])
    cb.ax.tick_params(labelsize=6.7, length=2.4, width=0.5, color=SPINE, labelcolor=SPINE, pad=2.0)
    cb.set_label(
        "2045–2060 physical CO$_2$ capture, POOL-Imp − REF (Mt)",
        fontsize=7.0,
        color=INK,
        labelpad=2.5,
    )

    ax_na = fig.add_axes(mm_rect(66.5, 145.0, 24.0, 4.0, H_MM))
    ax_na.set_axis_off()
    ax_na.legend(
        handles=[Patch(facecolor=MISSING, edgecolor=BORDER, linewidth=0.4, label="Not modelled")],
        loc="center left",
        frameon=False,
        fontsize=6.4,
        handlelength=1.1,
        handletextpad=0.45,
        borderpad=0.0,
    )

    # =========================================================================
    # Panel d: Annual common CO2 capture relocated (2045-2060)
    # =========================================================================
    panel_label(fig, 109.5, 65.0, "d", H_MM)
    ax_d = fig.add_axes(mm_rect(121.0, 69.5, 56.0, 35.0, H_MM))
    style_axes(ax_d, grid_axis="y")

    cyrs = loc.index.to_numpy()
    within = loc["within_province_other_site"].to_numpy()
    across = loc["unmatched_at_province"].to_numpy()
    same_coord = loc["same_coordinates"].to_numpy()

    ax_d.bar(
        cyrs,
        within,
        width=2.5,
        color=TEAL,
        edgecolor=TEAL,
        linewidth=0.35,
        zorder=3,
        label="Different site, same province",
    )
    ax_d.bar(
        cyrs,
        across,
        bottom=within,
        width=2.5,
        color=ORANGE,
        edgecolor=ORANGE,
        linewidth=0.35,
        zorder=3,
        label="Different province",
    )
    ax_d.bar(
        cyrs,
        same_coord,
        bottom=within + across,
        width=2.5,
        color=GRAY_LIGHT,
        edgecolor=GRAY_EDGE,
        linewidth=0.4,
        zorder=3,
        label="Same site, different line",
    )

    ax_d.set_xlim(2042.2, 2062.8)
    ax_d.set_ylim(0, 128)
    ax_d.set_xticks(cyrs)
    ax_d.set_xticklabels([str(y) for y in cyrs], fontsize=6.9)
    ax_d.set_yticks(range(0, 121, 30))
    ax_d.set_ylabel("Relocated capture (Mt yr$^{-1}$)", fontsize=7.6, color=INK, labelpad=3.0)
    ax_d.set_xlabel("Year", fontsize=7.6, color=INK, labelpad=2.5)

    ax_d.legend(
        loc="upper left",
        bbox_to_anchor=(0.01, 1.03),
        frameon=False,
        fontsize=6.4,
        handlelength=1.15,
        handletextpad=0.45,
        labelspacing=0.28,
    )

    # =========================================================================
    # Panel e: Spatial scale decomposition (2030-2060, % of common capture)
    # =========================================================================
    panel_label(fig, 109.5, 118.0, "e", H_MM)
    ax_e = fig.add_axes(mm_rect(128.0, 122.0, 49.0, 20.0, H_MM))
    style_axes(ax_e, grid_axis="x")

    labels_e = ["P-POOL → T", "POOL → P-POOL"]
    vals_e = [rate_pt, rate_yp]
    cols_e = [BLUE_DEEP, BLUE_SOFT]
    y_pos = np.arange(2)

    ax_e.barh(y_pos, vals_e, height=0.54, color=cols_e, edgecolor="none", zorder=3)
    for yp_i, v in zip(y_pos, vals_e):
        ax_e.text(v + 0.9, yp_i, f"{v:.1f}%", va="center", ha="left", fontsize=6.9, color=SPINE)

    ax_e.set_ylim(-0.55, 1.55)
    ax_e.set_xlim(0, 40)
    ax_e.set_yticks(y_pos)
    ax_e.set_yticklabels(labels_e, fontsize=6.7, color=INK)
    ax_e.set_xticks([0, 10, 20, 30, 40])
    ax_e.set_xlabel("Common capture shifted (%)", fontsize=7.6, color=INK, labelpad=2.5)

    out_png = OUT_DIR / "Figure_4.png"
    out_pdf = OUT_DIR / "Figure_4.pdf"
    fig.savefig(out_png, dpi=600, facecolor=WHITE)
    fig.savefig(out_pdf, facecolor=WHITE)
    plt.close(fig)

    print("Saved:", out_png, "and", out_pdf)
    print(
        f"Verified Fig 4: excl_bio_loss={exit_piv['sum'].sum():.2f}, cum2040={exit_piv.loc[2040,'cum_pct']:.1f}%, "
        f"cum_cap_diff={delta_cum.sum():.2f}, scs_gap={scs_gap:.2f}mm, rates={[round(rate_yp,2), round(rate_pt,2)]}"
    )


if __name__ == "__main__":
    main()
