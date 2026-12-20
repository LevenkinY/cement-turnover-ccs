"""Render the 2025 line inventory and spatial inputs on the same basemap as revised Figs. 2 and 3."""
from pathlib import Path
import sys
import numpy as np

revision = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(revision / 'Results_rework_20261216/Figures_2-5/code'))
from evidence import Freeze
from cartography import map_frame, coords, in_view, island_view, shapes, PROJECT
from layout import Page
from PIL import Image

import pandas as pd
from matplotlib.colors import LinearSegmentedColormap, PowerNorm
from pyproj import Transformer
from hashlib import sha256
import ast

GRID = Transformer.from_crs(
    'EPSG:4326',
    '+proj=aea +lat_1=25 +lat_2=47 +lat_0=35 +lon_0=105 +datum=WGS84 +units=m',
    always_xy=True,
)
OFFSET = PROJECT.transform(105, 35)[1]

repo = revision.parents[2]
inputs = repo / 'v5/data/fleet_revisions/20261204_w5_match50'
dest = Path(__file__).resolve().parents[1] / 'maps'
dest.mkdir(exist_ok=True)

from palette import kiln, bio, waste, storage, marker_area, nodata_fill, map_edge


def basemap():
    page = Page(1, 177, 300)
    ax, small = map_frame(page, 1, 1, 178, (150, 136, 28))
    for a in (ax, small):
        for collection in a.collections:
            collection.set_linewidth(0.56 if a is ax else 0.62)
            collection.set_edgecolor(map_edge)
    return page, ax, small


def save(page, name):
    page.f.canvas.draw()
    im = Image.fromarray(np.asarray(page.f.canvas.buffer_rgba())).convert('RGB')
    im.save(dest / (name + '.png'), dpi=(1200, 1200))
    page.f.clear()


def generate():
    f = Freeze(revision)
    v = f.location()
    assert len(v) == 1545 and v.EOY.sum() == 1528
    print(len(v), v.EOY.sum(), v.groupby(['longitude', 'latitude']).ngroups)

    p, ax, small = basemap()
    for a, d in [(ax, v), (small, island_view(v))]:
        assert in_view(a, d).all()
        d = d.sort_values('capacity', ascending=False)
        a.scatter(
            *coords(d),
            s=d.capacity / 5000 * marker_area,
            c=kiln,
            lw=0.58,
            edgecolors='white',
            alpha=0.80,
            zorder=5,
        )
    save(p, 'Kilns_2025')

    path = inputs / 'model_input/storage/storage_data_tif.csv'
    assert sha256(path.read_bytes()).hexdigest() == 'e7ca0ebf7469cfeee4a9894c87b69b5264faa8cfaf54234425cf9e12f5d3746a'
    s = pd.read_csv(path)
    assert s.storage_idx.nunique() == len(s) == 1674

    p, ax, small = basemap()
    inside = in_view(ax, s)
    assert set(s[~inside].storage_idx) <= set(island_view(s).storage_idx)
    for a, d in [(ax, s[inside]), (small, island_view(s))]:
        for i, k in enumerate(['dsa', 'eor', 'both']):
            sites = d[d.storage_type == k]
            a.scatter(
                *coords(sites),
                marker='s',
                c=storage[i],
                s=(41 if i == 1 else 26) if a is ax else 8,
                lw=0,
                zorder=2 + i * 0.1,
            )
    save(p, 'Storage')

    t = f.read('regional_inputs').query('year==2060').copy()
    total = f.read('fuel_inputs').query('year==2060').iloc[0]
    b = f.read('national_grid')
    np.testing.assert_allclose(
        [b.supply.sum() / 1000, t.biomass_Mtce.sum(), t.RDF_Mtce.sum()],
        [total.biomass_pool, total.biomass_pool, total.RDF_pool],
        rtol=1e-9,
    )

    module = ast.parse((repo / 'scripts/v4/make_fig1_material_maps.py').read_text())
    codes = next(
        ast.literal_eval(n.value)
        for n in module.body
        if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == 'PROV_EN2CN'
    )
    codes['Xizang'] = '西藏'
    t['name'] = t.province.map(codes)
    assert t.name.nunique() == 31

    grids = []
    raw = inputs / 'af_cells.npz'
    assert sha256(raw.read_bytes()).hexdigest() == '4a121aa0ceb6d8ee4e3946f98fa0ed28cf1d717766deb1b96f0633c8dc5032a1'
    with np.load(raw) as geo:
        for row in t.itertuples():
            if row.province == 'Shanghai':
                assert row.biomass_Mtce == row.RDF_Mtce == 0
                continue
            xyz = geo[row.name + '_xyz']
            lon = np.degrees(np.arctan2(xyz[:, 1], xyz[:, 0]))
            lat = np.degrees(np.arcsin(xyz[:, 2]))
            x, y = GRID.transform(lon, lat)
            weights = geo[row.name + '_bio']
            np.testing.assert_allclose(weights.sum(), 1.0)
            grids.append(
                pd.DataFrame(
                    {
                        'x_km': (np.floor(x / 25000) + 0.5) * 25,
                        'y_km': (np.floor(y / 25000) + 0.5) * 25,
                        'supply': weights * row.biomass_Mtce * 1000,
                    }
                )
            )
    rebuilt = pd.concat(grids).groupby(['x_km', 'y_km']).supply.sum()
    assert len(rebuilt) == len(b) and b.cells.sum() == sum(map(len, grids))
    np.testing.assert_allclose(rebuilt, b.set_index(['x_km', 'y_km']).supply.sort_index(), atol=1e-7)

    p, ax, small = basemap()
    X, Y = sorted(b.x_km.unique()), sorted(b.y_km.unique())
    z = (
        b.pivot(index='y_km', columns='x_km', values='supply')
        .reindex(index=np.arange(min(Y), max(Y) + 1, 25), columns=np.arange(min(X), max(X) + 1, 25))
        .values
    )
    cmap = LinearSegmentedColormap.from_list('bio', bio)
    for a in (ax, small):
        a.collections[0].set_facecolor('#F6F8F8')
        a.collections[0].set_zorder(0.2)
        a.imshow(
            np.ma.masked_invalid(z),
            extent=np.array([min(X) - 12.5, max(X) + 12.5, min(Y) - 12.5, max(Y) + 12.5]) * 1000
            + np.array([0, 0, OFFSET, OFFSET]),
            origin='lower',
            interpolation='nearest',
            cmap=cmap,
            norm=PowerNorm(0.5, vmin=0, vmax=36),
            zorder=1,
        )
        shapes()[0 if a is ax else 1].boundary.plot(ax=a, color=map_edge, lw=0.50, zorder=1.5)
    save(p, 'Biomass_2060')

    p, ax, small = basemap()
    r = t.set_index('name').RDF_Mtce * 1000
    cmap = LinearSegmentedColormap.from_list('rdf', waste)
    assert set(shapes()[0].short_name) - set(r.index) == {'台湾', '香港', '澳门'}
    for a, df in [(ax, shapes()[0]), (small, shapes()[1])]:
        a.collections[0].set_facecolor([cmap(r[n] / 820) if n in r.index else nodata_fill for n in df.short_name])
    save(p, 'RDF_2060')
    print('Generated all 4 maps successfully.')


if __name__ == '__main__':
    generate()
