"""Generate 5 km Albers AF source maps for a compiled fleet and both catchment radii."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

import numpy as np
from pyproj import Transformer
from scipy.spatial import cKDTree

from preprocessing.build_af_release_groups import _read_fleet
from preprocessing.build_plant_af_catchment import read_grids
from src_v5.config_v5 import CHINA_LAND_GEOJSON
from src_v5.fleet_inputs import delivery_settings

ALBERS = "+proj=aea +lat_1=25 +lat_2=47 +lat_0=35 +lon_0=105 +datum=WGS84 +units=m"


def aggregate(fleet):
    bio, waste, lat, lon = read_grids(fleet)
    crs = ALBERS
    project = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    inverse = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    coarse = [np.zeros((2000, 2000)), np.zeros((2000, 2000))]
    for start in range(0, len(lat), 64):
        blocks = [arr[start:start+64] for arr in (bio, waste)]
        i, j = np.nonzero((blocks[0] > 0) | (blocks[1] > 0))
        x, y = project.transform(lon[j], lat[start+i])
        col, row = [(v // 5000).astype(int) + 1000 for v in (x, y)]
        if np.any((col < 0) | (row < 0) | (col >= 2000) | (row >= 2000)):
            raise ValueError("5 km source outside grid")
        for dest, block in zip(coarse, blocks):
            np.add.at(dest, (row, col), block[i, j])
    for grid, original in zip(coarse, (bio, waste)):
        if not np.isclose(grid.sum(), original.sum(), rtol=1e-12):
            raise ValueError("Source aggregation lost mass")
    return coarse, inverse


def xyz(lon, lat):
    lo, la = np.radians(lon), np.radians(lat)
    return np.column_stack((np.cos(lo)*np.cos(la), np.sin(lo)*np.cos(la), np.sin(la)))


def provincial_sources(fleet, provinces):
    """Assign fine pixels once, before aggregation. A border cell may have two provincial parts."""
    from rasterio.features import rasterize
    from rasterio.transform import from_origin

    bio, waste, lat, lon = read_grids(fleet)
    dx, dy = lon[1] - lon[0], lat[0] - lat[1]
    transform = from_origin(lon[0] - dx / 2, lat[0] + dy / 2, dx, dy)
    features = json.loads(CHINA_LAND_GEOJSON.read_text())["features"]
    shapes = []
    names = {}
    for feature in features:
        props = feature["properties"]
        if not props.get("name") or props["adcode"] >= 710000:
            continue
        code = props["adcode"] // 10000
        names[code] = next((p for p in provinces if props["name"].startswith(p)), props["name"])
        shapes.append((feature["geometry"], code))
    if set(provinces) - set(names.values()) or len(names) != len(set(names.values())):
        raise ValueError("Province polygons disagree with the model roster")
    # Rasterio uses the last shape at a tie. Give the smaller code precedence.
    labels = rasterize(sorted(shapes, key=lambda x: -x[1]), out_shape=bio.shape,
                       transform=transform, dtype="uint8")
    project = Transformer.from_crs("EPSG:4326", ALBERS, always_xy=True)
    inverse = Transformer.from_crs(ALBERS, "EPSG:4326", always_xy=True)
    sources = {}
    active = (bio > 0) | (waste > 0)
    for code, p in names.items():
        if p not in provinces:
            continue
        i, j = np.nonzero(active & (labels == code))
        x, y = project.transform(lon[j], lat[i])
        cells, index = np.unique(np.column_stack((x // 5000, y // 5000)), axis=0, return_inverse=True)
        center_x, center_y = (cells + .5).T * 5000
        centers = inverse.transform(center_x, center_y)
        sources[p] = (xyz(*centers), np.bincount(index.ravel(), weights=bio[i, j]),
                      np.bincount(index.ravel(), weights=waste[i, j]))
    excluded = ~np.isin(labels, [c for c, p in names.items() if p in provinces])
    audit = {}
    for k, (fuel, grid) in enumerate((("bio", bio), ("wst", waste)), 1):
        total = float(grid.sum())
        outside = float(grid[labels == 0].sum())
        omitted = float(grid[excluded].sum())
        if not np.isclose(sum(row[k].sum() for row in sources.values()) + omitted, total, rtol=1e-10):
            raise ValueError(f"Lost {fuel} weights in province assignment")
        audit[fuel] = dict(total=total, outside_boundary=outside, outside_roster=omitted-outside)
    return sources, audit


def provincial_groups(sources, plants, eligible, fuel, radius):
    """Group reachable origins and accumulate moments against the full provincial denominator."""
    totals, mass, moments = {}, defaultdict(float), {}
    reach = 2 * np.sin(radius / (2 * 6371.))
    for p, source in sources.items():
        points = source[0]
        weights = source[1 if fuel == "bio" else 2]
        totals[p] = float(weights.sum())
        local = plants.loc[eligible & plants.province.eq(p)]
        ids = local.index.to_numpy(dtype=int)
        targets = xyz(local.longitude, local.latitude)
        tree = cKDTree(targets)
        for cell, members in enumerate(tree.query_ball_point(points, reach, return_sorted=True)):
            if not members or weights[cell] <= 0:
                continue
            key = p, tuple(ids[members].tolist())
            mass[key] += weights[cell]
            if key not in moments:
                moments[key] = np.zeros(len(members))
            chord = np.linalg.norm(targets[members] - points[cell], axis=1)
            moments[key] += weights[cell] * 2 * 6371. * np.arcsin(np.minimum(1., chord / 2))
    return totals, mass, moments


def grid_radii(fleet):
    """Always compile the historical anchor first, then any independent future map."""
    radii = [(150, 50), (75, 30)]
    if (delivery_settings(fleet) or {}).get("future_geometry") == "grid5km_50_50":
        radii.append((50, 50))
    return radii


def build_provincial(fleet, plants, eligible):
    provinces = sorted(set(plants.province))
    sources, audit = provincial_sources(fleet, provinces)
    for radii in grid_radii(fleet):
        suffix = f"grid5km_{radii[0]}_{radii[1]}"
        mapping = {p + f: [] for p in provinces for f in ("bio", "wst")}
        frame = plants[["province"]].copy()
        frame["year_end_production_candidate"] = eligible
        audit[suffix] = {}
        for fuel, column, radius in zip(("bio", "wst"), ("bio_share", "waste_share"), radii):
            totals, mass, _ = provincial_groups(sources, plants, eligible, fuel, radius)
            shares = dict.fromkeys(plants.index, 0.)
            for (p, group), amount in sorted(mass.items()):
                fraction = amount / totals[p]
                mapping[p + fuel].append([group, fraction])
                for i in group:
                    shares[i] += fraction / len(group)
            frame[column] = frame.index.map(shares)
            for p in provinces:
                covered = sum(w for _, w in mapping[p + fuel])
                audit[suffix][p + fuel] = dict(total_weight=totals[p], covered_share=covered,
                                               stranded_share=max(0., 1. - covered))
        (fleet / f"af_release_groups_{suffix}.json").write_text(json.dumps(mapping, allow_nan=False))
        frame.to_csv(fleet / f"af_access_eoy_{suffix}.csv")
    (fleet / "af_provincial_coverage.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2))


def build(fleet, grids=None, inverse=None):
    fleet, plants, eligible = _read_fleet(fleet)
    if (delivery_settings(fleet) or {}).get("source_basis") == "province_all":
        return build_provincial(fleet, plants, eligible)
    if grids is None:
        grids, inverse = aggregate(fleet)
    provinces = plants.province.to_list()
    ids = plants.index.to_numpy()
    tree = cKDTree(xyz(plants.longitude, plants.latitude))
    flags = eligible.to_numpy()
    for bio_radius, waste_radius in ((150, 50), (75, 30)):
        mapping = {}
        frame = plants[['province']].copy()
        frame['year_end_production_candidate'] = eligible
        for fuel, column, grid, radius in zip(('bio','wst'), ('bio_share','waste_share'),
                                               grids, (bio_radius,waste_radius)):
            row, col = np.nonzero(grid)
            lon, lat = inverse.transform((col-1000+.5)*5000, (row-1000+.5)*5000)
            points = xyz(lon, lat)
            weights = grid[row,col]
            mass = defaultdict(lambda: defaultdict(float))
            denom = defaultdict(float)
            for start in range(0, len(points), 10000):
                neighbors = tree.query_ball_point(points[start:start+10000],
                    2*np.sin(radius/(2*6371)), return_sorted=True)
                for amount, members in zip(weights[start:start+10000], neighbors):
                    by_province = defaultdict(list)
                    for j in members:
                        by_province[provinces[j]].append(j)
                    for p, local in by_province.items():
                        owned = amount*len(local)/len(members)
                        denom[p] += owned
                        survivors = tuple(int(ids[j]) for j in local if flags[j])
                        if survivors:
                            mass[p][survivors] += owned
            shares = dict.fromkeys(ids, 0.)
            for p in sorted(set(provinces)):
                rows = [[g, w/denom[p]] for g,w in sorted(mass[p].items(),
                        key=lambda pair: (pair[0][0],len(pair[0]),pair[0]))]
                mapping[p+fuel] = rows
                for g,w in rows:
                    for i in g:
                        shares[i] += w/len(g)
            frame[column] = frame.index.map(shares)
        suffix = f'grid5km_{bio_radius}_{waste_radius}'
        for target,payload in ((fleet/f'af_release_groups_{suffix}.json',json.dumps(mapping)),
                               (fleet/f'af_access_eoy_{suffix}.csv',frame.to_csv())):
            pending = target.with_suffix(target.suffix+'.tmp')
            pending.write_text(payload)
            pending.replace(target)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fleets', nargs='+', type=Path)
    args = parser.parse_args()
    for fleet in args.fleets:
        build(fleet)
