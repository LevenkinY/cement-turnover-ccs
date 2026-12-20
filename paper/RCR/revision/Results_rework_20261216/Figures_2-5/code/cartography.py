"""Albers and Tianditu frames adapted from the original RCR Figs. 3a, 4a and 4b.

The basemap supplies boundaries only. All thematic features come from the
December 15 tables. Never perturb locations to separate overprinted symbols.
"""

from functools import lru_cache

import frykit
import frykit.shp as fshp
import geopandas as gp
import numpy as np
from layout import AXIS, BLUE, INK, ORANGE, WHITE
from matplotlib.colors import LinearSegmentedColormap, Normalize, to_rgba
from pyproj import Transformer
from shapely.affinity import affine_transform
from shapely.geometry import box

ALBERS = "+proj=aea +lat_1=25 +lat_2=47 +lat_0=0 +lon_0=105 +datum=WGS84 +units=m +no_defs"
SCENE = (105.0, 2.0, 123.0, 25.5)
SCS_DATA = (105.0, 2.0, 123.0, 24.5)  # thematic window with the original northern margin
BOUNDARY = "#53636b"
DEPENDENT = "#9fbccd"
SHARED = "#99a6ae"
CORE = "#135986"
MISSING = "#dbdfe1"
DIV = LinearSegmentedColormap.from_list(
    "Spatial change",
    [
        (0.0, "#155684"),
        (0.23, "#498eb8"),
        (0.42, "#b5d8e9"),
        (0.50, "#f9f9f6"),
        (0.58, "#ffe0ba"),
        (0.77, "#ea9450"),
        (1.0, "#ae4113"),
    ],
    N=513,
)
NORM = Normalize(-1.2, 1.2)
PROJECT = Transformer.from_crs(4326, ALBERS, always_xy=True)


@lru_cache(None)
def shapes():
    frykit.config.data_source = "tianditu"
    p = fshp.get_cn_province_geodataframe(data_source="tianditu").explode(index_parts=False)
    main = p[p.geometry.representative_point().y >= 17].to_crs(ALBERS)
    window = box(*SCENE)
    scs = p[p.geometry.intersects(window)].to_crs(ALBERS)
    boundary = gp.GeoSeries([fshp.get_cn_line("九段线")], crs=4326).to_crs(ALBERS)
    frame = gp.GeoSeries([window.segmentize(0.25)], crs=4326).to_crs(ALBERS).total_bounds
    return main, scs, boundary, frame


def geoaxes(page, x, y, w, extent, z=0):
    x0, y0, x1, y1 = extent
    h = w * (y1 - y0) / (x1 - x0)
    ax = page.axes(x, y, w, h, z)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal", adjustable="box")
    ax.set_autoscale_on(False)
    return ax, h


def region(ax, g, delta=None, highlight=False, inset=False):
    if delta is not None:
        fill = [DIV(NORM(delta[p])) if p in delta.index else to_rgba(MISSING) for p in g.short_name]
    else:
        fill = ["#f4e9d8" if highlight and p == "湖南" else "#fafbfb" for p in g.short_name]
    g.plot(ax=ax, color=fill, edgecolor=BOUNDARY, linewidth=0.28 if not inset else 0.27, zorder=1)
    if delta is not None:
        positive = g[g.short_name.isin(delta.index[delta > 1e-6])]
        if len(positive):
            positive.plot(
                ax=ax, facecolor="none", edgecolor="#82493188", linewidth=0.0, hatch="////", zorder=1.5
            )
    if highlight:
        g[g.short_name == "湖南"].boundary.plot(ax=ax, color=INK, linewidth=0.85, zorder=2)


def guard_map(page, frame, extent, x, y, w, forbidden=()):
    """Check island and coastline clearance in physical mm, including tiny polygons."""
    x0, _y0, x1, y1 = extent
    scale = w / (x1 - x0)
    trans = [scale, 0, 0, -scale, x - scale * x0, y + scale * y1]
    for geom in frame.geometry:
        mm = affine_transform(geom, trans)
        if any(mm.intersects(block) for block in forbidden):
            raise ValueError("Geographic overlap between coast and inset")
        page.geography.append(mm)


def map_frame(page, x, y, w, inset, delta=None, highlight=False):
    """Same extent geometry and zero point for the overview and inset."""
    main, sea, bound, limits = shapes()
    if delta is not None and set(main.short_name) - set(delta.index) != {"上海", "台湾", "香港", "澳门"}:
        raise ValueError("Unexpected map coverage")
    bounds = main.total_bounds.copy()
    bounds[[0, 1]] -= 28000.0
    bounds[[2, 3]] += 28000.0
    ax, _ = geoaxes(page, x, y, w, bounds)
    region(ax, main, delta, highlight)
    xx, yy, ww = inset
    small, hh = geoaxes(page, xx, yy, ww, limits, 1)
    region(small, sea, delta, inset=True)
    exclusion = box(xx - 0.6, yy - 0.6, xx + ww + 0.6, yy + hh + 0.6)
    guard_map(page, main, bounds, x, y, w, [exclusion])
    page.geography.append(exclusion)
    bound.plot(ax=small, facecolor="none", edgecolor="#3d4b53", linewidth=0.43, zorder=2)
    page.rect(xx, yy, ww, hh, "none", ec=AXIS, lw=0.5, z=8)
    return ax, small


def local_frame(page, x, y, w):
    g = shapes()[0]
    hu = g[g.short_name == "湖南"]
    bounds = hu.total_bounds + np.array([-36000, -36000, 36000, 36000])
    ax, h = geoaxes(page, x, y, w, bounds, 1)
    if any(part.intersects(box(x, y, x + w, y + h)) for part in page.geography):
        raise ValueError("Provincial inset overlaps national cartography")
    guard_map(page, hu, bounds, x, y, w)
    hu.plot(ax=ax, color="#fcf7ef", edgecolor=BOUNDARY, linewidth=0.65, zorder=2)
    return ax, h


def coords(df):
    return PROJECT.transform(df.longitude.to_numpy(), df.latitude.to_numpy())


def in_view(ax, df):
    x, y = coords(df)
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    return (x >= x0) & (x <= x1) & (y >= y0) & (y <= y1)


def island_view(df):
    x0, y0, x1, y1 = SCS_DATA
    return df[df.longitude.between(x0, x1) & df.latitude.between(y0, y1)]


def coremap(ax, df, scale=1, all_sites=True):
    # Concentric disk areas add exactly at a shared coordinate.
    if not all_sites:
        df = island_view(df)
    g = (
        df.groupby(["longitude", "latitude", "active_in_all"])
        .capacity_Mtpa.sum()
        .unstack(fill_value=0.0)
    )
    g.columns = ["other", "core"]
    g = g.reset_index()
    mask = in_view(ax, g)
    if not mask.all():
        raise ValueError("Core map omits sites")
    g = g.loc[mask].copy()
    g["total"] = g.other + g.core
    for d, col, c, z in ((g[g.other > 0], "total", DEPENDENT, 3), (g[g.core > 0], "core", CORE, 4)):
        if d.empty:
            continue
        ax.scatter(
            *coords(d),
            s=area(d[col]) * scale**2,
            marker="o",
            c=c,
            edgecolors=WHITE,
            linewidths=0.25 * scale,
            zorder=z,
        )


def area(cap):
    return 7.4 * cap


def selection(ax, df, scale=1, all_sites=True):
    # Group at exact coordinates. Distinct, co-located classes are nested:
    # a blue square under an orange circle, with a grey centre if shared.
    if not all_sites:
        df = island_view(df)
    z = df.groupby(["longitude", "latitude", "group"]).size().unstack(fill_value=0).reset_index()
    mask = in_view(ax, z)
    if not mask.all():
        raise ValueError("Selection map omits sites")
    z = z.loc[mask].copy()
    if z.empty:
        return
    present = z[["B", "A", "Shared"]] > 0
    z["many"] = present.sum(axis=1) > 1
    z["both"] = present.B & present.A
    for key, color, shape, layer in [
        ("Shared", SHARED, "o", 3),
        ("B", BLUE, "s", 4),
        ("A", ORANGE, "o", 5),
    ]:
        d = z[present[key]]
        if d.empty:
            continue
        if key == "Shared":
            d = d[~d.many]
            diam = 2.65
        elif key == "B":
            diam = np.select([d.both, d.many], [6.55, 5.45], default=4.25)
        else:
            diam = np.select([d.both, d.many], [4.25, 5.65], default=4.65)
        if len(d):
            ax.scatter(
                *coords(d),
                s=(diam * scale) ** 2,
                marker=shape,
                c=color,
                edgecolors=WHITE,
                linewidths=0.38 * scale,
                zorder=layer,
            )
    co = z[present.Shared & z.many]
    if len(co):
        ax.scatter(
            *coords(co),
            s=(2.28 * scale) ** 2,
            marker="o",
            c="#7f8f99",
            edgecolors=WHITE,
            linewidths=0.4 * scale,
            zorder=6,
        )


def colorbar(page, x, y, w, h):
    ax = page.axes(x, y, w, h)
    ax.imshow(
        np.linspace(-1.2, 1.2, 513)[None, :],
        cmap=DIV,
        norm=NORM,
        aspect="auto",
        interpolation="nearest",
        extent=(-1.2, 1.2, 0, 1),
    )
    page.rect(x + w / 2, y, w / 2, h, "none", ec="#82493188", lw=0, hatch="////")
    page.rect(x, y, w, h, "none", ec="#a3b2ba", lw=0.35)
    for i, v in enumerate([-1.2, -0.6, 0, 0.6, 1.2]):
        xx = x + w * i / 4
        page.line(xx, y + h, xx, y + h + 0.9, AXIS, 0.5)
        page.text(xx, y + h + 3.25, f"{v:g}".replace("-", "−"), 7.5, INK, "center")
