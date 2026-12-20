"""Publication-grade Figure 3 (Section 3.2: Three spatial mechanisms under REF vs POOL)."""

from __future__ import annotations

import ast

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap, PowerNorm
from matplotlib.lines import Line2D
from matplotlib.patches import PathPatch
from matplotlib.path import Path as MplPath
from pyproj import Transformer
from shapely.geometry import MultiPolygon, Point, Polygon
from shapely.ops import unary_union
from style_common import (
    BLUE_DEEP,
    BORDER,
    INK,
    MAP_FILL,
    MM_PER_INCH,
    ORANGE,
    OUT_DIR,
    PROJECT,
    REVISION,
    ROOT,
    SHARED_DOT,
    SPINE,
    SUB,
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
    project_coords,
    scs_filter,
    style_axes,
)

H_MM = 158.0

AF_GRID = Transformer.from_crs(
    "EPSG:4326",
    "+proj=aea +lat_1=25 +lat_2=47 +lat_0=35 +lon_0=105 +datum=WGS84 +units=m",
    always_xy=True,
)
AF_OFFSET = PROJECT.transform(105, 35)[1]
AF_COLORS = ["#F8FAFA", "#D9ECE5", "#A7D0C3", "#6FA999", "#3B786B"]
AF_CMAP = LinearSegmentedColormap.from_list("af_pale", AF_COLORS)
AF_NORM = PowerNorm(0.5, vmin=0.0, vmax=36.0, clip=True)


def _geom_to_clip_patch(ax: plt.axes.Axes, gdf: gpd.GeoDataFrame) -> PathPatch:
    """Create a Matplotlib clip patch from a GeoDataFrame in data coordinates."""
    paths = []
    for geom in gdf.geometry:
        if geom is None or geom.is_empty:
            continue
        polys = list(geom.geoms) if isinstance(geom, MultiPolygon) else [geom]
        for p in polys:
            if not isinstance(p, Polygon) or p.is_empty:
                continue
            ext = np.asarray(p.exterior.coords)
            paths.append(MplPath(ext[:, :2], closed=True))
    compound = MplPath.make_compound_path(*paths)
    patch = PathPatch(compound, transform=ax.transData, facecolor="none", edgecolor="none")
    ax.add_patch(patch)
    return patch


def _hav_matrix(lat1_rad: np.ndarray, lon1_rad: np.ndarray, lat2_rad: np.ndarray, lon2_rad: np.ndarray) -> np.ndarray:
    dlat = lat2_rad[None, :] - lat1_rad[:, None]
    dlon = lon2_rad[None, :] - lon1_rad[:, None]
    a = np.sin(dlat / 2.0) ** 2 + np.cos(lat1_rad[:, None]) * np.cos(lat2_rad[None, :]) * np.sin(dlon / 2.0) ** 2
    return 2.0 * 6371.0 * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def load_af_and_quadrant_data(freeze: Freeze, pts_df: pd.DataFrame, prov_df: pd.DataFrame):
    """Build 2060 combined AF density grids (China 25 km, Hunan 5 km, Shandong 5 km) and 2D mechanism quadrant."""
    t = freeze.read("regional_inputs").query("year == 2060").copy()
    mod = ast.parse((ROOT / "scripts/v4/make_fig1_material_maps.py").read_text())
    en2cn = next(
        ast.literal_eval(n.value)
        for n in mod.body
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and getattr(n.targets[0], "id", "") == "PROV_EN2CN"
    )
    en2cn["Xizang"] = "西藏"
    cn2en = {v: k for k, v in en2cn.items()}
    t["name"] = t["province"].map(en2cn)
    assert t["name"].nunique() == 31

    raw = ROOT / "v5/data/fleet_revisions/20261204_w5_match50/af_cells.npz"
    nat_frames = []
    inset_dfs: dict[str, pd.DataFrame] = {}
    quad_rows = []
    total_mtce = 0.0

    with np.load(raw) as geo:
        for row in t.itertuples():
            cn = row.name
            if row.province == "Shanghai":
                assert row.biomass_Mtce == 0 and row.RDF_Mtce == 0
                continue
            xyz = geo[cn + "_xyz"]
            lon_deg = np.degrees(np.arctan2(xyz[:, 1], xyz[:, 0]))
            lat_deg = np.degrees(np.arcsin(xyz[:, 2]))
            x, y = AF_GRID.transform(lon_deg, lat_deg)
            af_tce = (geo[cn + "_bio"] * row.biomass_Mtce + geo[cn + "_wst"] * row.RDF_Mtce) * 1e6
            total_mtce += af_tce.sum() / 1e6

            nat_frames.append(
                pd.DataFrame(
                    {
                        "x_km": (np.floor(x / 25000.0) + 0.5) * 25.0,
                        "y_km": (np.floor(y / 25000.0) + 0.5) * 25.0,
                        "af_tce": af_tce,
                    }
                )
            )
            if cn in ("湖南", "内蒙古"):
                inset_dfs[cn] = pd.DataFrame(
                    {
                        "x_km": (np.floor(x / 5000.0) + 0.5) * 5.0,
                        "y_km": (np.floor(y / 5000.0) + 0.5) * 5.0,
                        "af_tce": af_tce,
                    }
                )

            sub = pts_df[pts_df["province"] == cn]
            b_only = sub[sub["group"] == "B"]
            a_only = sub[sub["group"] == "A"]
            if len(b_only) >= 2 and len(a_only) >= 2:
                c_lat = np.radians(lat_deg)
                c_lon = np.radians(lon_deg)
                af_ktce = af_tce / 1000.0

                def _pt_af(df_f: pd.DataFrame) -> float:
                    m = _hav_matrix(np.radians(df_f["latitude"].to_numpy()), np.radians(df_f["longitude"].to_numpy()), c_lat, c_lon) <= 50.0
                    return float((m * af_ktce[None, :]).sum(axis=1).mean())

                def _overlap(df_f: pd.DataFrame) -> float:
                    m = _hav_matrix(np.radians(df_f["latitude"].to_numpy()), np.radians(df_f["longitude"].to_numpy()), c_lat, c_lon) <= 50.0
                    return float(m.sum() / max(int(m.any(axis=0).sum()), 1))

                b_all = sub[sub["group"].isin(["B", "Shared"])]
                a_all = sub[sub["group"].isin(["A", "Shared"])]
                en = cn2en.get(cn, row.province)
                pr = prov_df[prov_df["province"] == en].iloc[0]
                quad_rows.append(
                    {
                        "province": en,
                        "cn": cn,
                        "gross": float(pr["removed_Mtpa"] + pr["added_Mtpa"]),
                        "af_ratio": _pt_af(b_only) / _pt_af(a_only),
                        "ov_red": _overlap(a_all) / _overlap(b_all),
                    }
                )

    def _pivot_grid(df_in: pd.DataFrame, step_km: float) -> tuple[np.ndarray, list[float]]:
        agg = df_in.groupby(["y_km", "x_km"], as_index=False)["af_tce"].sum()
        agg["dens"] = agg["af_tce"] / (step_km * step_km)
        xs = np.arange(agg["x_km"].min(), agg["x_km"].max() + 0.1 * step_km, step_km)
        ys = np.arange(agg["y_km"].min(), agg["y_km"].max() + 0.1 * step_km, step_km)
        mat = agg.pivot(index="y_km", columns="x_km", values="dens").reindex(index=ys, columns=xs).to_numpy()
        half = step_km / 2.0
        ext = [
            (xs[0] - half) * 1000.0,
            (xs[-1] + half) * 1000.0,
            (ys[0] - half) * 1000.0 + AF_OFFSET,
            (ys[-1] + half) * 1000.0 + AF_OFFSET,
        ]
        return np.ma.masked_invalid(mat), ext

    z_nat, ext_nat = _pivot_grid(pd.concat(nat_frames, ignore_index=True), 25.0)
    z_hu, ext_hu = _pivot_grid(inset_dfs["湖南"], 5.0)
    z_im, ext_im = _pivot_grid(inset_dfs["内蒙古"], 5.0)
    quad_df = pd.DataFrame(quad_rows)
    return z_nat, ext_nat, z_hu, ext_hu, z_im, ext_im, quad_df, total_mtce, cn2en


def plot_reach_contour(
    ax: plt.axes.Axes,
    pts_df: pd.DataFrame,
    clip_geom,
    color: str,
    linestyle: str,
    linewidth: float,
    alpha: float,
    zorder: float,
) -> None:
    """Plot dissolved 50 km reach boundary clipped to a province polygon."""
    if pts_df.empty:
        return
    px, py = project_coords(pts_df)
    union_buf = unary_union([Point(x, y).buffer(50_000.0, resolution=32) for x, y in zip(px, py)])
    clipped = union_buf.intersection(clip_geom)
    if clipped.is_empty:
        return
    gpd.GeoSeries([clipped]).boundary.plot(
        ax=ax,
        color=color,
        linestyle=linestyle,
        linewidth=linewidth,
        alpha=alpha,
        zorder=zorder,
    )


def plot_selection_symbols(ax: plt.axes.Axes, df: pd.DataFrame, scale: float = 1.0, filter_scs: bool = False) -> None:
    """Plot REF-only, POOL-only and shared 2060 sites with exact co-location nesting."""
    if filter_scs:
        df = scs_filter(df)
    z = df.groupby(["longitude", "latitude", "group"]).size().unstack(fill_value=0).reset_index()
    if z.empty:
        return
    for col in ("B", "A", "Shared"):
        if col not in z.columns:
            z[col] = 0
    present = z[["B", "A", "Shared"]] > 0
    z["many"] = present.sum(axis=1) > 1
    z["both"] = present["B"] & present["A"]

    for key, color, shape, layer in [
        ("Shared", SHARED_DOT, "o", 3.5),
        ("B", BLUE_DEEP, "s", 4.5),
        ("A", ORANGE, "o", 5.5),
    ]:
        d = z[present[key]]
        if d.empty:
            continue
        if key == "Shared":
            d = d[~d["many"]]
            diam = 2.65
        elif key == "B":
            diam = np.select([d["both"], d["many"]], [6.4, 5.3], default=4.15)
        else:
            diam = np.select([d["both"], d["many"]], [4.15, 5.5], default=4.55)
        if len(d):
            x, y = project_coords(d)
            ax.scatter(
                x,
                y,
                s=(diam * scale) ** 2,
                marker=shape,
                c=color,
                edgecolors=WHITE,
                linewidths=0.38 * scale,
                zorder=layer,
            )
    co = z[present["Shared"] & z["many"]]
    if len(co):
        x, y = project_coords(co)
        ax.scatter(
            x,
            y,
            s=(2.2 * scale) ** 2,
            marker="o",
            c="#7C8B95",
            edgecolors=WHITE,
            linewidths=0.38 * scale,
            zorder=6.0,
        )


def annotate_only_multiplicity(
    ax: plt.axes.Axes,
    sub_pts: pd.DataFrame,
    pb: np.ndarray,
    w_mm: float,
    threshold_mm: float = 0.45,
) -> None:
    """Draw hairline callouts (×n) for visually overlapping exclusive lines within an inset."""
    mm_per_m = w_mm / (pb[2] - pb[0])
    for grp_key, col, offset_pts, ha, va in [
        ("A", ORANGE, (-11, 2), "right", "center"),
        ("B", BLUE_DEEP, (10, 7), "left", "bottom"),
    ]:
        g = sub_pts[sub_pts["group"] == grp_key]
        if len(g) < 2:
            continue
        px, py = project_coords(g)
        coords = np.column_stack([px, py])
        dists_mm = np.hypot(coords[:, None, 0] - coords[None, :, 0], coords[:, None, 1] - coords[None, :, 1]) * mm_per_m
        visited = np.zeros(len(g), dtype=bool)
        for i in range(len(g)):
            if visited[i]:
                continue
            comp = []
            stack = [i]
            visited[i] = True
            while stack:
                cur = stack.pop()
                comp.append(cur)
                for nxt in np.where((dists_mm[cur] < threshold_mm) & (~visited))[0]:
                    visited[nxt] = True
                    stack.append(int(nxt))
            if len(comp) > 1:
                cx, cy = coords[comp].mean(axis=0)
                ax.annotate(
                    f"×{len(comp)}",
                    xy=(cx, cy),
                    xytext=offset_pts,
                    textcoords="offset points",
                    fontsize=5.9,
                    fontweight="bold",
                    color=col,
                    ha=ha,
                    va=va,
                    zorder=7,
                    arrowprops=dict(arrowstyle="-", color=col, linewidth=0.6, shrinkA=0.8, shrinkB=0.0),
                )


def draw_province_inset(
    fig: plt.figure.Figure,
    main_gdf: gpd.GeoDataFrame,
    pts_df: pd.DataFrame,
    cn_name: str,
    en_name: str,
    z_grid: np.ndarray,
    ext_grid: list[float],
    x_mm: float,
    y_mm: float,
    h_mm: float,
    sb_x_frac: float = 0.045,
    scale_bar_km: int = 100,
    pad_m: float = 35000.0,
    sym_scale: float = 1.00,
    contour_lw: tuple[float, float] = (0.85, 0.80),
) -> float:
    """Render a 5 km AF density + 50 km reach contour provincial inset and return its width in mm."""
    prov_gdf = main_gdf[main_gdf["short_name"] == cn_name]
    prov_geom = unary_union(prov_gdf.geometry.buffer(0))
    pb = prov_gdf.total_bounds + np.array([-pad_m, -pad_m, pad_m, pad_m])
    w_mm = h_mm * (pb[2] - pb[0]) / (pb[3] - pb[1])

    ax_p = fig.add_axes(mm_rect(x_mm, y_mm, w_mm, h_mm, H_MM), zorder=2)
    ax_p.set_xlim(pb[0], pb[2])
    ax_p.set_ylim(pb[1], pb[3])
    ax_p.set_aspect("equal", adjustable="box")
    ax_p.patch.set_facecolor(WHITE)
    for sp in ax_p.spines.values():
        sp.set_visible(True)
        sp.set_color(BORDER)
        sp.set_linewidth(0.55)
    ax_p.set_xticks([])
    ax_p.set_yticks([])

    prov_gdf.plot(ax=ax_p, color=MAP_FILL, edgecolor="none", zorder=1.0)
    im_p = ax_p.imshow(
        z_grid,
        extent=ext_grid,
        origin="lower",
        interpolation="nearest",
        cmap=AF_CMAP,
        norm=AF_NORM,
        zorder=1.2,
    )
    im_p.set_clip_path(_geom_to_clip_patch(ax_p, prov_gdf))
    prov_gdf.boundary.plot(ax=ax_p, color=BORDER, linewidth=0.55, zorder=1.6)

    sub_pts = pts_df[pts_df["province"] == cn_name]
    plot_reach_contour(ax_p, sub_pts[sub_pts["group"].isin(["B", "Shared"])], prov_geom, BLUE_DEEP, "--", contour_lw[0], 0.90, 2.4)
    plot_reach_contour(ax_p, sub_pts[sub_pts["group"].isin(["A", "Shared"])], prov_geom, ORANGE, "-", contour_lw[1], 0.85, 2.5)
    plot_selection_symbols(ax_p, sub_pts, scale=sym_scale, filter_scs=False)
    annotate_only_multiplicity(ax_p, sub_pts, pb, w_mm)
    ax_p.text(0.04, 0.95, en_name, transform=ax_p.transAxes, fontsize=6.9, fontweight="bold", color=INK, ha="left", va="top", zorder=6)
    draw_scale_bar(ax_p, pb, length_km=scale_bar_km, x_frac=sb_x_frac, y_frac=0.045, fontsize=5.7)
    return w_mm


def main() -> None:
    init_rcparams()
    freeze = Freeze(REVISION)
    q = freeze.fig3()
    prov = freeze.read("provinces").copy()
    main_gdf, scs_gdf, nine_dash, scs_bounds = load_china_shapes()
    z_nat, ext_nat, z_hu, ext_hu, z_im, ext_im, quad_df, af_total_mtce, cn2en = load_af_and_quadrant_data(freeze, q.pts, prov)

    fig = plt.figure(figsize=(W_MM / MM_PER_INCH, H_MM / MM_PER_INCH), dpi=600, facecolor=WHITE)

    # =========================================================================
    # Panel a (top-left): China 2060 line selection map + AF density background
    # =========================================================================
    panel_label(fig, 2.0, 4.0, "a", H_MM)
    bounds = main_gdf.total_bounds.copy()
    bounds[[0, 1]] -= 35000.0
    bounds[[2, 3]] += 35000.0
    map_x_mm, map_y_mm, map_w_mm = 2.5, 11.0, 87.0
    map_h_mm = map_w_mm * (bounds[3] - bounds[1]) / (bounds[2] - bounds[0])

    ax_map = fig.add_axes(mm_rect(map_x_mm, map_y_mm, map_w_mm, map_h_mm, H_MM), zorder=1)
    ax_map.set_xlim(bounds[0], bounds[2])
    ax_map.set_ylim(bounds[1], bounds[3])
    ax_map.set_aspect("equal", adjustable="box")
    ax_map.set_axis_off()

    main_gdf.plot(ax=ax_map, color=MAP_FILL, edgecolor="none", zorder=1.0)
    im_nat = ax_map.imshow(
        z_nat,
        extent=ext_nat,
        origin="lower",
        interpolation="nearest",
        cmap=AF_CMAP,
        norm=AF_NORM,
        zorder=1.2,
    )
    im_nat.set_clip_path(_geom_to_clip_patch(ax_map, main_gdf))
    main_gdf.boundary.plot(ax=ax_map, color=BORDER, linewidth=0.28, zorder=1.6)
    main_gdf[main_gdf["short_name"].isin(["湖南", "内蒙古"])].boundary.plot(ax=ax_map, color=INK, linewidth=0.92, zorder=2.2)

    plot_selection_symbols(ax_map, q.pts, scale=0.94, filter_scs=False)
    draw_scale_bar(ax_map, bounds, length_km=1000, x_frac=0.045, y_frac=0.115)

    ax_scs, scs_rect = add_scs_inset(
        fig, 80.0, 75.8, H_MM, scs_gdf, nine_dash, scs_bounds, scs_w_mm=12.6
    )
    im_scs = ax_scs.imshow(
        z_nat,
        extent=ext_nat,
        origin="lower",
        interpolation="nearest",
        cmap=AF_CMAP,
        norm=AF_NORM,
        zorder=1.2,
    )
    im_scs.set_clip_path(_geom_to_clip_patch(ax_scs, scs_gdf))
    scs_gdf.boundary.plot(ax=ax_scs, color=BORDER, linewidth=0.25, zorder=1.6)
    plot_selection_symbols(ax_scs, q.pts, scale=0.50, filter_scs=True)
    scs_gap = assert_scs_clearance(main_gdf, bounds, map_x_mm, map_y_mm, map_w_mm, scs_rect, pts_df=q.pts, min_gap_mm=1.4)

    # Compact AF density colorbar nestled below scale bar
    ax_cb = fig.add_axes(mm_rect(4.2, 87.8, 25.0, 2.1, H_MM), zorder=5)
    grad = np.linspace(0.0, 36.0, 256)[None, :]
    ax_cb.imshow(grad, aspect="auto", cmap=AF_CMAP, norm=AF_NORM, extent=[0, 36, 0, 1])
    ax_cb.set_yticks([])
    ax_cb.set_xticks([])
    for sp in ax_cb.spines.values():
        sp.set_visible(True)
        sp.set_color(BORDER)
        sp.set_linewidth(0.45)
    fig.text(4.2 / W_MM, 1.0 - 86.7 / H_MM, "2060 AF density (tce km$^{-2}$ yr$^{-1}$)", fontsize=5.8, color=SUB, ha="left", va="bottom")
    for val_x, lbl, ha in [(4.2, "0", "left"), (4.2 + 25.0 * 0.5, "9", "center"), (4.2 + 25.0, "36+", "right")]:
        fig.text(val_x / W_MM, 1.0 - 90.8 / H_MM, lbl, fontsize=5.8, color=SUB, ha=ha, va="top")

    # Top horizontal legend (unified R1 names)
    ax_leg_a = fig.add_axes(mm_rect(8.5, 3.8, 84.0, 6.0, H_MM))
    ax_leg_a.set_axis_off()
    ax_leg_a.legend(
        handles=[
            Line2D([0], [0], marker="s", linestyle="none", markersize=4.6, mfc=BLUE_DEEP, mec=WHITE, mew=0.4, label=f"REF only ({q.n['B']})"),
            Line2D([0], [0], marker="o", linestyle="none", markersize=5.0, mfc=ORANGE, mec=WHITE, mew=0.4, label=f"POOL only ({q.n['A']})"),
            Line2D([0], [0], marker="o", linestyle="none", markersize=4.0, mfc=SHARED_DOT, mec=WHITE, mew=0.4, label=f"Shared ({q.n['Shared']})"),
        ],
        loc="center left",
        ncol=3,
        frameon=False,
        fontsize=6.5,
        handlelength=1.0,
        handletextpad=0.38,
        columnspacing=0.95,
        borderpad=0.0,
    )

    # =========================================================================
    # Panel a (bottom-left): Twin provincial insets — Hunan (Mech 1) & Inner Mongolia (Mech 2)
    # =========================================================================
    inset_y_mm, inset_h_mm = 100.5, 38.5
    hu_w_mm = draw_province_inset(fig, main_gdf, q.pts, "湖南", "Hunan", z_hu, ext_hu, 3.0, inset_y_mm, inset_h_mm)
    im_x_mm = 3.0 + hu_w_mm + 3.5
    im_w_mm = draw_province_inset(
        fig,
        main_gdf,
        q.pts,
        "内蒙古",
        "Inner Mongolia",
        z_im,
        ext_im,
        im_x_mm,
        inset_y_mm,
        inset_h_mm,
        sb_x_frac=0.68,
        scale_bar_km=500,
        pad_m=75000.0,
        sym_scale=0.76,
        contour_lw=(0.72, 0.68),
    )

    ax_contour_leg = fig.add_axes(mm_rect(3.0, 142.5, hu_w_mm + im_w_mm + 3.5, 5.2, H_MM))
    ax_contour_leg.set_axis_off()
    ax_contour_leg.legend(
        handles=[
            Line2D([0], [0], color=BLUE_DEEP, linestyle="--", linewidth=1.0, label="REF 50 km reach"),
            Line2D([0], [0], color=ORANGE, linestyle="-", linewidth=1.0, label="POOL 50 km reach"),
        ],
        loc="center",
        ncol=2,
        frameon=False,
        fontsize=6.2,
        handlelength=1.6,
        handletextpad=0.4,
        columnspacing=1.4,
        borderpad=0.0,
    )

    # =========================================================================
    # Panel b (top-right): Mechanism 3 — Extra capacity retention vs slack & AF share gain
    # =========================================================================
    panel_label(fig, 95.5, 4.0, "b", H_MM)
    tp = pd.read_csv(REVISION / "results_basis_20261215/data/terminal_provinces.csv")
    tp_b = tp[(tp["series"] == "Y") & (tp["role"] == "G1") & (tp["job"] == "B")].set_index("province")
    tp_a = tp[(tp["series"] == "Y") & (tp["role"] == "G5") & (tp["job"] == "A")].set_index("province")
    m3 = pd.DataFrame(
        {
            "en": [cn2en.get(p, p) for p in tp_b.index],
            "dn": tp_b["lines"] - tp_a["lines"],
            "dcap": tp_b["capacity_Mtpa"] - tp_a["capacity_Mtpa"],
            "util_REF": tp_b["utilization"] * 100.0,
            "util_POOL": tp_a["utilization"] * 100.0,
            "tsr_REF": tp_b["TSR"] * 100.0,
            "tsr_POOL": tp_a["TSR"] * 100.0,
        },
        index=tp_b.index,
    )
    top9 = m3.sort_values("dcap", ascending=False).head(9).iloc[::-1]

    ax_b1 = fig.add_axes(mm_rect(114.5, 13.0, 22.5, 60.5, H_MM))
    ax_b2 = fig.add_axes(mm_rect(141.5, 13.0, 36.0, 60.5, H_MM))
    style_axes(ax_b1, grid_axis="x")
    style_axes(ax_b2, grid_axis="x")
    ax_b2.spines["left"].set_visible(False)
    ax_b2.tick_params(axis="y", length=0, labelleft=False)

    yp = np.arange(len(top9))
    dcap_vals = top9["dcap"].to_numpy()
    ax_b1.barh(yp, dcap_vals, height=0.56, color=BLUE_DEEP, edgecolor="none", zorder=3)
    for yi, v in zip(yp, dcap_vals):
        ax_b1.text(v + 0.14, yi, f"+{v:.1f}", va="center", ha="left", fontsize=6.05, color=SPINE)

    ax_b1.set_ylim(-0.6, len(top9) - 0.4)
    ax_b1.set_xlim(0.0, 4.95)
    ax_b1.set_xticks([0, 2, 4])
    ax_b1.set_yticks(yp)
    ax_b1.set_yticklabels([f"{r.en} (+{int(r.dn)})" for r in top9.itertuples()], fontsize=6.35, color=INK)
    ax_b1.set_xlabel("ΔCapacity (Mt yr$^{-1}$)", fontsize=7.0, color=INK, labelpad=2.5)

    for yi, r in enumerate(top9.itertuples()):
        # AF heat share dumbbell (TEAL)
        ax_b2.plot([r.tsr_POOL, r.tsr_REF], [yi, yi], color=TEAL, linewidth=1.35, zorder=3)
        ax_b2.scatter([r.tsr_POOL], [yi], s=17, facecolor=WHITE, edgecolor=TEAL, linewidths=0.95, zorder=4)
        ax_b2.scatter([r.tsr_REF], [yi], s=18, facecolor=TEAL, edgecolor=TEAL, linewidths=0.5, zorder=5)
        # Utilization dumbbell (BLUE_DEEP)
        ax_b2.plot([r.util_POOL, r.util_REF], [yi, yi], color=BLUE_DEEP, linewidth=1.35, zorder=3)
        ax_b2.scatter([r.util_POOL], [yi], s=17, facecolor=WHITE, edgecolor=BLUE_DEEP, linewidths=0.95, zorder=4)
        ax_b2.scatter([r.util_REF], [yi], s=18, facecolor=BLUE_DEEP, edgecolor=BLUE_DEEP, linewidths=0.5, zorder=5)

    ax_b2.set_ylim(-0.6, len(top9) - 0.4)
    ax_b2.set_xlim(8, 105)
    ax_b2.set_xticks([20, 40, 60, 80, 100])
    ax_b2.set_xlabel("2060 share / utilization (%)", fontsize=7.0, color=INK, labelpad=2.5)

    # Shared compact legend above Panel b
    ax_leg_b = fig.add_axes(mm_rect(114.5, 4.2, 63.0, 6.2, H_MM))
    ax_leg_b.set_axis_off()
    ax_leg_b.legend(
        handles=[
            Line2D([0], [0], marker="o", linestyle="none", markersize=4.1, mfc=WHITE, mec=INK, mew=0.9, label="POOL-Imp"),
            Line2D([0], [0], marker="o", linestyle="none", markersize=4.2, mfc=INK, mec=INK, mew=0.4, label="REF"),
            Line2D([0], [0], color=TEAL, linewidth=1.6, label="AF heat share"),
            Line2D([0], [0], color=BLUE_DEEP, linewidth=1.6, label="Utilization"),
        ],
        loc="center left",
        ncol=4,
        frameon=False,
        fontsize=6.05,
        handlelength=1.1,
        handletextpad=0.32,
        columnspacing=0.75,
        borderpad=0.0,
    )

    # =========================================================================
    # Panel c (bottom-right): 2D provincial mechanism quadrant (21 provinces)
    # =========================================================================
    panel_label(fig, 95.5, 89.5, "c", H_MM)
    ax_c = fig.add_axes(mm_rect(114.5, 97.5, 63.0, 44.5, H_MM))
    style_axes(ax_c, grid_axis=None)
    ax_c.set_xscale("log")
    ax_c.set_xlim(0.36, 4.25)
    ax_c.set_ylim(0.88, 2.02)
    ax_c.grid(axis="both", color="#E6EBEF", linewidth=0.4, zorder=0)

    ax_c.axvline(1.0, color="#6E7D87", linestyle="--", linewidth=0.75, zorder=1.5)
    ax_c.axhline(1.0, color="#6E7D87", linestyle="--", linewidth=0.75, zorder=1.5)

    disp = quad_df[quad_df["af_ratio"] < 1.0]
    attr = quad_df[quad_df["af_ratio"] >= 1.0]
    for sub_q, col, lbl in [
        (disp, BLUE_DEEP, "Dispersion-led (ratio < 1)"),
        (attr, TEAL, "AF-attraction (ratio ≥ 1)"),
    ]:
        ax_c.scatter(
            sub_q["af_ratio"],
            sub_q["ov_red"],
            s=2.6 * sub_q["gross"],
            c=col,
            alpha=0.84,
            edgecolors=WHITE,
            linewidths=0.55,
            zorder=3.5,
            label=lbl,
        )

    # Highlight ring on Hunan & Inner Mongolia linking directly to Panel a insets
    hi = quad_df[quad_df["cn"].isin(["湖南", "内蒙古"])]
    ax_c.scatter(
        hi["af_ratio"],
        hi["ov_red"],
        s=2.6 * hi["gross"] + 16.0,
        facecolors="none",
        edgecolors=INK,
        linewidths=0.95,
        zorder=4.5,
    )

    # Carefully placed non-overlapping province labels (no prose inside plot)
    label_offsets = {
        "Inner Mongolia": (4, 8, "right", "bottom"),
        "Jiangxi": (0, -9, "center", "top"),
        "Xinjiang": (6, 0, "left", "center"),
        "Anhui": (0, 7, "center", "bottom"),
        "Shanxi": (5, -4, "left", "top"),
        "Shandong": (6, 2, "left", "bottom"),
        "Guangdong": (7, 4, "left", "bottom"),
        "Yunnan": (5, 4, "left", "bottom"),
        "Guangxi": (-6, 3, "right", "bottom"),
        "Hunan": (0, -16, "center", "top"),
        "Guizhou": (-5, 6, "right", "bottom"),
        "Henan": (-6, -4, "right", "top"),
        "Shaanxi": (0, -7, "center", "top"),
        "Hebei": (-6, 1, "right", "center"),
    }
    for row in quad_df.itertuples():
        if row.province not in label_offsets:
            continue
        dx, dy, ha, va = label_offsets[row.province]
        is_hi = row.cn in ("湖南", "内蒙古")
        ax_c.annotate(
            row.province,
            xy=(row.af_ratio, row.ov_red),
            xytext=(dx, dy),
            textcoords="offset points",
            fontsize=5.85,
            fontweight="bold" if is_hi else "normal",
            color=INK if is_hi else SUB,
            ha=ha,
            va=va,
            arrowprops=(
                dict(arrowstyle="-", color=INK, linewidth=0.55, shrinkA=1.2, shrinkB=5.2)
                if row.province == "Hunan"
                else None
            ),
            zorder=6,
        )

    ax_c.set_xticks([0.5, 1.0, 2.0, 4.0])
    ax_c.set_xticklabels(["0.5", "1", "2", "4"], fontsize=6.7)
    ax_c.set_xticks([], minor=True)
    ax_c.set_yticks([1.0, 1.2, 1.4, 1.6, 1.8, 2.0])
    ax_c.set_yticklabels(["1.0", "1.2", "1.4", "1.6", "1.8", "2.0"], fontsize=6.7)
    ax_c.set_xlabel("50 km AF ratio (REF only / POOL only)", fontsize=7.0, color=INK, labelpad=2.5)
    ax_c.set_ylabel("Mean coverage multiplicity (POOL/REF)", fontsize=6.8, color=INK, labelpad=2.5)

    ax_c.legend(
        loc="upper right",
        bbox_to_anchor=(1.01, 1.15),
        ncol=2,
        frameon=False,
        fontsize=5.95,
        handlelength=0.9,
        handletextpad=0.3,
        columnspacing=0.7,
        markerscale=0.72,
    )

    out_png = OUT_DIR / "Figure_3.png"
    out_pdf = OUT_DIR / "Figure_3.pdf"
    fig.savefig(out_png, dpi=600, facecolor=WHITE)
    fig.savefig(out_pdf, facecolor=WHITE)
    plt.close(fig)
    print("Saved:", out_png, "and", out_pdf)
    print(
        f"Verified Fig 3: REF_only={q.n['B']}, POOL_only={q.n['A']}, Shared={q.n['Shared']}, "
        f"AF2060={af_total_mtce:.3f} Mtce, hu_w={hu_w_mm:.1f}, im_x_end={im_x_mm + im_w_mm:.1f}, "
        f"quad_n={len(quad_df)}, scs_gap={scs_gap:.2f}mm"
    )


if __name__ == "__main__":
    main()
