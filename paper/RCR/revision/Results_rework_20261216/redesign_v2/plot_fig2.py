"""Publication-grade Figure 2 (Section 3.1: Fleet contraction and common core)."""

from __future__ import annotations

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch, Rectangle
from style_common import (
    BLUE_DEEP,
    BLUE_PALE,
    BORDER,
    GRAY_BG,
    INHERITED,
    INK,
    MAP_FILL,
    MM_PER_INCH,
    OUT_DIR,
    RENEWED,
    REVISION,
    SPINE,
    SUB,
    TEAL,
    TEAL_PALE,
    W_MM,
    WHITE,
    YEARS,
    Freeze,
    add_scs_inset,
    assert_scs_clearance,
    draw_scale_bar,
    init_rcparams,
    load_china_shapes,
    mm_rect,
    panel_label,
    project_coords,
    scs_filter,
    style_axes,
)

H_MM = 157.0


def draw_lifecycle_matrix(ax: plt.axes.Axes, state: np.ndarray, core_n: int) -> None:
    nrow, ncol = state.shape
    palette = (GRAY_BG, INHERITED, RENEWED)
    for col_i, col in enumerate(state.T):
        edges = np.r_[0, np.where(np.diff(col) != 0)[0] + 1, nrow]
        for r0, r1 in zip(edges[:-1], edges[1:]):
            ax.add_patch(
                Rectangle(
                    (col_i, r0),
                    1.0,
                    r1 - r0,
                    facecolor=palette[int(col[r0])],
                    edgecolor="none",
                    antialiased=False,
                    zorder=2,
                )
            )
    for boundary in (state > 0).sum(axis=0)[[1, 2, 3, 4, 7]]:
        ax.axhline(boundary, color=WHITE, linewidth=0.45, zorder=3)
    # Subtle internal separator inside 2060 cohort aligning with 211 core / 133 other retained lines strip
    ax.axhline(core_n, color=WHITE, linewidth=0.45, linestyle="--", dashes=(2.5, 2.0), zorder=3)


def plot_core_circles(ax: plt.axes.Axes, sites, scale: float = 1.0, filter_scs: bool = False) -> None:
    df = scs_filter(sites) if filter_scs else sites
    g = (
        df.groupby(["longitude", "latitude", "active_in_all"])["capacity_Mtpa"]
        .sum()
        .unstack(fill_value=0.0)
    )
    g.columns = ["other", "core"]
    g = g.reset_index()
    g["total"] = g["other"] + g["core"]
    for sub, col, clr, z in (
        (g[g["other"] > 0], "total", BLUE_PALE, 3),
        (g[g["core"] > 0], "core", BLUE_DEEP, 4),
    ):
        if sub.empty:
            continue
        x, y = project_coords(sub)
        ax.scatter(
            x,
            y,
            s=6.8 * sub[col].to_numpy() * (scale**2),
            marker="o",
            c=clr,
            edgecolors=WHITE,
            linewidths=0.25 * scale,
            zorder=z,
        )


def main() -> None:
    init_rcparams()
    q = Freeze(REVISION).fig2()
    main_gdf, scs_gdf, nine_dash, scs_bounds = load_china_shapes()

    fig = plt.figure(figsize=(W_MM / MM_PER_INCH, H_MM / MM_PER_INCH), dpi=600, facecolor=WHITE)

    # Shared right-column alignment (panels b and d share x_label=109.5, x_axis=122.0..177.0)
    RIGHT_LABEL_X = 109.5
    RIGHT_AX_X = 122.0
    RIGHT_AX_W = 55.0

    # =========================================================================
    # Panel a: 1,528-line lifecycle matrix + attached 2060 membership strip
    # =========================================================================
    panel_label(fig, 2.0, 4.0, "a", H_MM)
    ax_a = fig.add_axes(mm_rect(24.0, 11.5, 72.5, 49.0, H_MM))
    draw_lifecycle_matrix(ax_a, q.state, int(q.core))

    nrow = q.state.shape[0]
    ax_a.set_xlim(0, 8)
    ax_a.set_ylim(nrow, 0)
    for sp in ("top", "right"):
        ax_a.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax_a.spines[sp].set_color(SPINE)
        ax_a.spines[sp].set_linewidth(0.6)
    ax_a.tick_params(axis="both", direction="out", length=2.8, width=0.55, color=SPINE, labelcolor=SPINE, pad=2.3)

    c_counts = [
        ("2060", 0, int(q.count[7])),
        ("2045–55", int(q.count[7]), int(q.count[4])),
        ("2040", int(q.count[4]), int(q.count[3])),
        ("2035", int(q.count[3]), int(q.count[2])),
        ("2030", int(q.count[2]), int(q.count[1])),
        ("2025", int(q.count[1]), int(q.count[0])),
    ]
    ax_a.set_yticks([(r0 + r1) / 2 for _, r0, r1 in c_counts])
    ax_a.set_yticklabels([f"{lbl} ({r1 - r0})" for lbl, r0, r1 in c_counts], fontsize=6.45)
    ax_a.set_ylabel("Last operating year in REF (lines)", fontsize=7.5, color=INK, labelpad=2.4)

    ax_a.set_xticks(np.arange(8) + 0.5)
    ax_a.set_xticklabels([str(y) for y in YEARS], fontsize=6.6)
    ax_a.set_xlabel("Year", fontsize=7.5, color=INK, labelpad=2.4)

    ax_a.legend(
        handles=[
            Patch(facecolor=INHERITED, edgecolor="none", label="Original kiln"),
            Patch(facecolor=RENEWED, edgecolor="none", label="Renewed kiln"),
            Patch(facecolor=GRAY_BG, edgecolor=BORDER, linewidth=0.3, label="Inactive / exited"),
        ],
        loc="lower center",
        bbox_to_anchor=(0.48, 1.015),
        ncol=3,
        frameon=False,
        fontsize=6.45,
        handlelength=1.05,
        handletextpad=0.38,
        columnspacing=0.95,
    )

    # Attached membership strip beside Panel a with crisp quantitative labels (211 / 133)
    ax_strip = fig.add_axes(mm_rect(97.8, 11.5, 9.2, 49.0, H_MM))
    ax_strip.set_xlim(0, 3.6)
    ax_strip.set_ylim(nrow, 0)
    ax_strip.set_axis_off()
    bar_w = 0.95
    ax_strip.add_patch(Rectangle((0, 0), bar_w, q.core, facecolor=BLUE_DEEP, edgecolor="none"))
    ax_strip.add_patch(Rectangle((0, q.core), bar_w, q.count[-1] - q.core, facecolor=BLUE_PALE, edgecolor="none"))
    ax_strip.plot([0, bar_w], [q.core, q.core], color=WHITE, linewidth=0.45)
    ax_strip.add_patch(Rectangle((0, 0), bar_w, q.count[-1], facecolor="none", edgecolor=SPINE, linewidth=0.35))
    ax_strip.text(bar_w + 0.28, q.core / 2, f"{int(q.core)}", va="center", ha="left", fontsize=6.35, fontweight="bold", color=BLUE_DEEP)
    ax_strip.text(
        bar_w + 0.28,
        (q.core + q.count[-1]) / 2,
        f"{int(q.count[-1] - q.core)}",
        va="center",
        ha="left",
        fontsize=6.35,
        color=SUB,
    )
    ax_strip.text(bar_w / 2, -40, "Core", va="bottom", ha="center", fontsize=5.9, color=SUB)

    # =========================================================================
    # Panel b: Capacity utilization and AF heat share trajectories in REF
    # =========================================================================
    panel_label(fig, RIGHT_LABEL_X, 4.0, "b", H_MM)
    ax_b = fig.add_axes(mm_rect(RIGHT_AX_X, 11.5, RIGHT_AX_W, 49.0, H_MM))
    style_axes(ax_b, grid_axis="y")

    util_pct = 100.0 * q.annual["utilization"].to_numpy()
    af_pct = 100.0 * q.annual["tsr"].to_numpy()

    ax_b.axvline(2045, color="#7A8891", linestyle="--", linewidth=0.85, zorder=2, label="CCS (2045)")
    ax_b.fill_between(YEARS, 0, af_pct, color=TEAL_PALE, alpha=0.55, linewidth=0, zorder=1)
    ax_b.plot(
        YEARS,
        util_pct,
        color=BLUE_DEEP,
        linewidth=1.45,
        marker="o",
        markersize=3.8,
        markerfacecolor=BLUE_DEEP,
        markeredgecolor=WHITE,
        markeredgewidth=0.4,
        zorder=4,
        label="Utilization",
    )
    ax_b.plot(
        YEARS,
        af_pct,
        color=TEAL,
        linewidth=1.45,
        marker="s",
        markersize=3.5,
        markerfacecolor=TEAL,
        markeredgecolor=WHITE,
        markeredgewidth=0.4,
        zorder=4,
        label="AF heat share",
    )

    ax_b.set_xlim(2023, 2062)
    ax_b.set_ylim(0, 102)
    ax_b.set_yticks([0, 20, 40, 60, 80, 100])
    ax_b.set_xticks([2025, 2030, 2040, 2050, 2060])
    ax_b.set_xticks([2035, 2045, 2055], minor=True)
    ax_b.tick_params(axis="x", which="minor", direction="out", length=1.8, width=0.45, color=SPINE)
    ax_b.set_ylabel("Percentage (%)", fontsize=7.5, color=INK, labelpad=2.4)
    ax_b.set_xlabel("Year", fontsize=7.5, color=INK, labelpad=2.4)

    handles_b, labels_b = ax_b.get_legend_handles_labels()
    order_b = [1, 2, 0]
    ax_b.legend(
        [handles_b[i] for i in order_b],
        [labels_b[i] for i in order_b],
        loc="lower center",
        bbox_to_anchor=(0.50, 1.015),
        ncol=3,
        frameon=False,
        fontsize=6.15,
        handlelength=1.15,
        handletextpad=0.32,
        columnspacing=0.65,
    )

    # =========================================================================
    # Panel c: Spatial distribution of 467 operating lines across demand paths
    # =========================================================================
    panel_label(fig, 2.0, 68.0, "c", H_MM)
    bounds = main_gdf.total_bounds.copy()
    bounds[[0, 1]] -= 35000.0
    bounds[[2, 3]] += 35000.0
    map_x_mm, map_y_mm, map_w_mm = 3.0, 70.0, 83.5
    map_h_mm = map_w_mm * (bounds[3] - bounds[1]) / (bounds[2] - bounds[0])

    ax_map = fig.add_axes(mm_rect(map_x_mm, map_y_mm, map_w_mm, map_h_mm, H_MM), zorder=1)
    ax_map.set_xlim(bounds[0], bounds[2])
    ax_map.set_ylim(bounds[1], bounds[3])
    ax_map.set_aspect("equal", adjustable="box")
    ax_map.set_axis_off()
    main_gdf.plot(ax=ax_map, color=MAP_FILL, edgecolor=BORDER, linewidth=0.28, zorder=1)
    plot_core_circles(ax_map, q.sites, scale=1.0, filter_scs=False)
    draw_scale_bar(ax_map, bounds, length_km=1000, x_frac=0.045, y_frac=0.095)

    ax_scs, scs_rect = add_scs_inset(
        fig, 77.5, 132.2, H_MM, scs_gdf, nine_dash, scs_bounds, scs_w_mm=12.6
    )
    plot_core_circles(ax_scs, q.sites, scale=0.54, filter_scs=True)
    scs_gap = assert_scs_clearance(main_gdf, bounds, map_x_mm, map_y_mm, map_w_mm, scs_rect, pts_df=q.sites, min_gap_mm=1.4)

    # Clean single-row legend below Panel c with explicit visual separation of color vs. size
    ax_leg_c = fig.add_axes(mm_rect(3.0, 148.6, 98.0, 6.8, H_MM))
    ax_leg_c.set_xlim(0, 98.0)
    ax_leg_c.set_ylim(0, 6.8)
    ax_leg_c.set_axis_off()

    cy = 3.4
    ax_leg_c.scatter([2.2], [cy], s=26, c=BLUE_DEEP, edgecolors=WHITE, linewidths=0.35, zorder=3)
    ax_leg_c.text(4.5, cy, f"Common core ({int(q.core)})", va="center", ha="left", fontsize=6.4, color=INK)

    ax_leg_c.scatter([31.2], [cy], s=26, c=BLUE_PALE, edgecolors=WHITE, linewidths=0.35, zorder=3)
    ax_leg_c.text(33.5, cy, f"Other retained ({len(q.sites) - int(q.core)})", va="center", ha="left", fontsize=6.4, color=INK)

    ax_leg_c.plot([59.2, 59.2], [1.4, 5.4], color="#C8D3DA", linewidth=0.6)

    ax_leg_c.text(61.4, cy, "Capacity:", va="center", ha="left", fontsize=6.3, color=SUB)
    size_items = [(1.0, 74.5, "1"), (3.0, 80.5, "3"), (6.0, 87.2, "6 Mt yr$^{-1}$")]
    for val, x_dot, lbl in size_items:
        ax_leg_c.scatter([x_dot], [cy], s=6.8 * val, c=BLUE_DEEP, edgecolors=WHITE, linewidths=0.3, zorder=3)
        r_mm = np.sqrt(6.8 * val) / 2.0 * (25.4 / 72.0)
        ax_leg_c.text(x_dot + r_mm + 1.1, cy, lbl, va="center", ha="left", fontsize=6.35, color=INK)

    # =========================================================================
    # Panel d: 2060 operating capacity across demand paths (aligned with b & c)
    # =========================================================================
    panel_label(fig, RIGHT_LABEL_X, 68.0, "d", H_MM)
    ax_d = fig.add_axes(mm_rect(RIGHT_AX_X, 82.0, RIGHT_AX_W, 57.5, H_MM))
    style_axes(ax_d, grid_axis="x")

    slots = ["deep", "medium", "slow"]
    nice_names = {"slow": "REF-Slow", "medium": "REF", "deep": "REF-Deep"}
    p_ord = q.paths.loc[slots]
    y_pos = np.arange(len(slots))
    core_cap = np.full(len(slots), float(q.shared))
    other_cap = p_ord["capacity_Mtpa"].to_numpy() - core_cap

    ax_d.barh(y_pos, core_cap, height=0.50, color=BLUE_DEEP, edgecolor="none", zorder=3, label=f"Common core ({int(q.core)})")
    ax_d.barh(
        y_pos,
        other_cap,
        left=core_cap,
        height=0.50,
        color=BLUE_PALE,
        edgecolor="none",
        zorder=3,
        label="Other retained",
    )

    # Subtle vertical reference line anchoring the fixed 323.1 Mt/yr common core across all three bars
    ax_d.plot([float(q.shared), float(q.shared)], [-0.52, 2.38], color="#6E7F8C", linestyle=":", linewidth=0.75, zorder=4)
    ax_d.text(float(q.shared), 2.44, f"{float(q.shared):.1f}", va="bottom", ha="center", fontsize=6.25, fontweight="bold", color=BLUE_DEEP)

    for yi, row in zip(y_pos, p_ord.itertuples()):
        ax_d.text(float(q.shared) * 0.5, yi, f"{row.capacity_shared_pct:.1f}%", va="center", ha="center", fontsize=6.7, color=WHITE, zorder=5)
        ax_d.text(float(row.capacity_Mtpa) + 12.0, yi, f"{row.capacity_Mtpa:.1f}", va="center", ha="left", fontsize=6.65, color=SPINE)

    ax_d.set_ylim(-0.55, 2.68)
    ax_d.set_xlim(0, 750)
    ax_d.set_xticks([0, 200, 400, 600])
    ax_d.set_yticks(y_pos)
    ax_d.set_yticklabels([f"{nice_names[s]}\n(n = {int(p_ord.loc[s, 'active'])})" for s in slots], fontsize=6.7, color=INK)
    ax_d.set_xlabel("2060 operating capacity (Mt yr$^{-1}$)", fontsize=7.5, color=INK, labelpad=2.5)

    ax_d.legend(
        loc="lower left",
        bbox_to_anchor=(0.0, 1.02),
        ncol=2,
        frameon=False,
        fontsize=6.45,
        handlelength=1.1,
        handletextpad=0.38,
        columnspacing=0.95,
    )

    out_png = OUT_DIR / "Figure_2.png"
    out_pdf = OUT_DIR / "Figure_2.pdf"
    fig.savefig(out_png, dpi=600, facecolor=WHITE)
    fig.savefig(out_pdf, facecolor=WHITE)
    plt.close(fig)
    print("Saved:", out_png, "and", out_pdf)
    print(f"Verified Fig 2: lines_2025_2060={q.count.tolist()}, core={q.core}, core_cap={float(q.shared):.1f}, map_h={map_h_mm:.2f}, scs_gap={scs_gap:.2f}mm")


if __name__ == "__main__":
    main()
