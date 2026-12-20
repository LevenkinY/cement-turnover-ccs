"""Shared publication visual system for Figures 2-5 (RCR / Nature Energy style)."""

from __future__ import annotations

import os
import sys
from pathlib import Path



import geopandas as gpd
import matplotlib as mpl

mpl.use("Agg")

import numpy as np
import pandas as pd
from matplotlib.patches import Rectangle
from pyproj import Transformer
from shapely.affinity import affine_transform
from shapely.geometry import Point, box

ROOT = Path(__file__).resolve().parents[5]  # CCS_Cement/
REVISION = ROOT / "paper/RCR/revision"
CODE_DIR = REVISION / "Results_rework_20261216/Figures_2-5/code"
OUT_DIR = Path(__file__).resolve().parent

if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from evidence import FUT, YEARS, Freeze, bound  # noqa: E402, F401

# ---------------------------------------------------------------------------
# Palette & Typography
# ---------------------------------------------------------------------------
INK = "#16202A"
SUB = "#45535E"
SPINE = "#222B33"
GRID = "#E6EBEF"
WHITE = "#FFFFFF"

BLUE_DEEP = "#1F5A8A"
BLUE_SOFT = "#6BA3C8"
BLUE_PALE = "#94BBD4"
INHERITED = "#2C648C"
RENEWED = "#3CA087"
TEAL = "#2A8C7D"
TEAL_PALE = "#D6EDE8"
ORANGE = "#C85A17"
APRICOT = "#F4D6C1"
VIOLET = "#6D548D"
SLATE = "#2B3A42"
GRAY_LIGHT = "#C2CBD0"
GRAY_BG = "#E4E8EB"
GRAY_EDGE = "#66747D"
BORDER = "#4C5860"
MAP_FILL = "#FAFBFB"
HUNAN_FILL = "#F6ECD9"
SHARED_DOT = "#9EAAB2"

ALBERS = "+proj=aea +lat_1=25 +lat_2=47 +lat_0=0 +lon_0=105 +datum=WGS84 +units=m +no_defs"
SCS_SCENE = (105.0, 2.0, 123.0, 25.5)
SCS_DATA = (105.0, 2.0, 123.0, 24.5)
PROJECT = Transformer.from_crs(4326, ALBERS, always_xy=True)

W_MM = 180.0
MM_PER_INCH = 25.4


def init_rcparams() -> None:
    mpl.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
            "axes.unicode_minus": True,
            "mathtext.default": "regular",
            "pdf.fonttype": 42,
            "svg.fonttype": "none",
            "text.antialiased": True,
        }
    )


def mm_rect(
    x_mm: float, y_top_mm: float, w_mm: float, h_mm: float, h_total_mm: float
) -> tuple[float, float, float, float]:
    """Convert top-left millimetre coordinates to Matplotlib figure fractions."""
    return (
        x_mm / W_MM,
        1.0 - (y_top_mm + h_mm) / h_total_mm,
        w_mm / W_MM,
        h_mm / h_total_mm,
    )


def style_axes(ax: mpl.axes.Axes, grid_axis: str | None = "y") -> None:
    """Apply crisp academic axis styling (left & bottom spines only, outward ticks)."""
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(SPINE)
    ax.spines["bottom"].set_color(SPINE)
    ax.spines["left"].set_linewidth(0.6)
    ax.spines["bottom"].set_linewidth(0.6)
    ax.tick_params(
        axis="both",
        which="major",
        direction="out",
        length=2.8,
        width=0.55,
        color=SPINE,
        labelcolor=SPINE,
        labelsize=7.0,
        pad=2.5,
    )
    if grid_axis in ("x", "y"):
        ax.set_axisbelow(True)
        ax.grid(axis=grid_axis, color=GRID, linewidth=0.45, linestyle="-", zorder=0)


def panel_label(fig: mpl.figure.Figure, x_mm: float, y_top_mm: float, letter: str, h_total_mm: float) -> None:
    fig.text(
        x_mm / W_MM,
        1.0 - y_top_mm / h_total_mm,
        letter,
        fontsize=10.5,
        fontweight="bold",
        color="#111111",
        ha="left",
        va="top",
    )


def _short_prov_name(name: str) -> str:
    for suffix in ("维吾尔自治区", "壮族自治区", "回族自治区", "自治区", "特别行政区", "省", "市"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def load_china_shapes():
    raw = gpd.read_file(ROOT / "input/中华人民共和国.geojson")
    nine_dash = raw[raw["adcode"] == "100000_JD"].to_crs(ALBERS)
    provs = raw[raw["level"] == "province"].copy()
    provs["short_name"] = provs["name"].map(_short_prov_name)
    provs = provs.explode(index_parts=False)
    main = provs[provs.geometry.representative_point().y >= 17].to_crs(ALBERS)
    window = box(*SCS_SCENE)
    scs = provs[provs.geometry.intersects(window)].to_crs(ALBERS)
    scs_bounds = gpd.GeoSeries([window.segmentize(0.25)], crs=4326).to_crs(ALBERS).total_bounds
    return main, scs, nine_dash, scs_bounds


def project_coords(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    return PROJECT.transform(df["longitude"].to_numpy(), df["latitude"].to_numpy())


def scs_filter(df: pd.DataFrame) -> pd.DataFrame:
    x0, y0, x1, y1 = SCS_DATA
    return df[df["longitude"].between(x0, x1) & df["latitude"].between(y0, y1)]


def draw_scale_bar(
    ax: mpl.axes.Axes,
    bounds: np.ndarray,
    length_km: int = 1000,
    x_frac: float = 0.045,
    y_frac: float = 0.095,
    fontsize: float = 6.3,
) -> None:
    sb_x0 = bounds[0] + x_frac * (bounds[2] - bounds[0])
    sb_y0 = bounds[1] + y_frac * (bounds[3] - bounds[1])
    sb_len = float(length_km) * 1000.0
    sb_h = 0.0115 * (bounds[3] - bounds[1])
    if length_km == 1000:
        ax.add_patch(Rectangle((sb_x0, sb_y0), sb_len / 2, sb_h, fc=SPINE, ec=SPINE, lw=0.4, zorder=5))
        ax.add_patch(Rectangle((sb_x0 + sb_len / 2, sb_y0), sb_len / 2, sb_h, fc=WHITE, ec=SPINE, lw=0.4, zorder=5))
        ticks = [(0.0, "0"), (0.5, "500"), (1.0, "1,000 km")]
    else:
        ax.add_patch(Rectangle((sb_x0, sb_y0), sb_len, sb_h, fc=SPINE, ec=SPINE, lw=0.4, zorder=5))
        ticks = [(0.5, f"{length_km} km")]
    for frac, txt in ticks:
        ax.text(
            sb_x0 + frac * sb_len,
            sb_y0 + sb_h + 0.013 * (bounds[3] - bounds[1]),
            txt,
            fontsize=fontsize,
            color=SPINE,
            ha="center",
            va="bottom",
            zorder=6,
        )


def add_scs_inset(
    fig: mpl.figure.Figure,
    scs_x_mm: float,
    scs_y_mm: float,
    h_total_mm: float,
    scs_gdf: gpd.GeoDataFrame,
    nine_dash: gpd.GeoDataFrame,
    scs_bounds: np.ndarray,
    scs_w_mm: float = 12.6,
    lw: float = 0.25,
    fill_colors=None,
) -> tuple[mpl.axes.Axes, tuple[float, float, float, float]]:
    scs_h_mm = scs_w_mm * (scs_bounds[3] - scs_bounds[1]) / (scs_bounds[2] - scs_bounds[0])
    ax_scs = fig.add_axes(mm_rect(scs_x_mm, scs_y_mm, scs_w_mm, scs_h_mm, h_total_mm), zorder=4)
    ax_scs.set_xlim(scs_bounds[0], scs_bounds[2])
    ax_scs.set_ylim(scs_bounds[1], scs_bounds[3])
    ax_scs.set_aspect("equal", adjustable="box")
    ax_scs.patch.set_facecolor(WHITE)
    for sp in ax_scs.spines.values():
        sp.set_visible(True)
        sp.set_color(SPINE)
        sp.set_linewidth(0.5)
    ax_scs.set_xticks([])
    ax_scs.set_yticks([])
    colors = fill_colors if fill_colors is not None else MAP_FILL
    scs_gdf.plot(ax=ax_scs, color=colors, edgecolor=BORDER, linewidth=lw, zorder=1)
    nine_dash.plot(ax=ax_scs, facecolor="none", edgecolor="#3B4850", linewidth=0.45, zorder=3)
    return ax_scs, (scs_x_mm, scs_y_mm, scs_w_mm, scs_h_mm)


def assert_scs_clearance(
    main_gdf: gpd.GeoDataFrame,
    bounds: np.ndarray,
    map_x_mm: float,
    map_y_mm: float,
    map_w_mm: float,
    scs_rect_mm: tuple[float, float, float, float],
    pts_df: pd.DataFrame | None = None,
    min_gap_mm: float = 1.4,
) -> float:
    """Verify mainland polygons and plotted points stay >= min_gap_mm from the SCS inset."""
    sx, sy, sw, sh = scs_rect_mm
    scs_box = box(sx, sy, sx + sw, sy + sh)
    scale = map_w_mm / (bounds[2] - bounds[0])
    trans = [scale, 0.0, 0.0, -scale, map_x_mm - scale * bounds[0], map_y_mm + scale * bounds[3]]

    min_dist = float("inf")
    nearest = ""
    for row in main_gdf.itertuples():
        mm_geom = affine_transform(row.geometry, trans)
        d = mm_geom.distance(scs_box)
        if d < min_dist:
            min_dist = d
            nearest = row.short_name
    if pts_df is not None and len(pts_df):
        px, py = project_coords(pts_df)
        for x_m, y_m in zip(px, py):
            pt_mm = Point(map_x_mm + scale * (x_m - bounds[0]), map_y_mm + scale * (bounds[3] - y_m))
            d = pt_mm.distance(scs_box)
            if d < min_dist:
                min_dist = d
                nearest = "plotted_site"
    if min_dist < min_gap_mm:
        raise AssertionError(f"SCS inset clearance {min_dist:.2f} mm < {min_gap_mm:.2f} mm (nearest: {nearest})")
    return min_dist
