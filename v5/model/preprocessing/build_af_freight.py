"""Compile ex-ante raw-group/receiver freight distances on the W5 5 km supply graph.

Distances are priced road-km proxies. The annual calibration uses the historical
map. Future eligibility and origin weights reproduce build_af_grid5. Provincial
2025 statistical fuel pools weight the national reference across provinces;
within each province sources are weighted by annual reachable resource mass.
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from preprocessing.build_af_grid5 import aggregate, grid_radii, provincial_sources, provincial_groups, xyz
from preprocessing.build_af_release_groups import _read_fleet
from src_v5.data_loader_v5 import build_province_af_pool_ktce
from src_v5.fleet_inputs import delivery_settings

EARTH_RADIUS_KM = 6371.0
# Lankao driving-route calibration, Table 9, doi:10.3390/land15081405.
# Applied to both feeds as a proxy, including population-based RDF origins.
ROAD_FACTOR = 1.36


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def equal_mass_distances(km, weights):
    """Split the cell at the weighted median, conserving both mass and tonne-km."""
    order = np.argsort(km)
    d, w = np.asarray(km)[order], np.asarray(weights)[order]
    half = w.sum() / 2
    if half <= 0 or not np.isfinite(half) or np.any(w < 0):
        raise ValueError("Invalid AF entitlement weights")
    near = np.clip(half - (np.cumsum(w) - w), 0., w)
    return [float(near @ d / half), float((w - near) @ d / half)]


def own_bands(sources, plants, eligible, fuel, radius, means, shares):
    """Use individual 5 km origins before any grouping or release graph truncation."""
    result = {int(i): [float(d), float(d)] for i, d in means.items()}
    reach = 2 * np.sin(radius / (2 * EARTH_RADIUS_KM))
    for p, source in sources.items():
        points, weights = source[0], source[1 if fuel == "bio" else 2]
        local = plants.loc[eligible & plants.province.eq(p)]
        targets = xyz(local.longitude, local.latitude)
        degree = cKDTree(targets).query_ball_point(points, reach, return_length=True)
        cells = cKDTree(points).query_ball_point(targets, reach, return_sorted=True)
        denominator = weights.sum()
        for i, target, ids in zip(local.index, targets, cells, strict=True):
            ids = np.asarray(ids, dtype=int)
            ids = ids[weights[ids] > 0]
            w = weights[ids] / degree[ids]
            share = w.sum() / denominator if denominator else 0.
            if not np.isclose(share, shares.get(i, 0.), rtol=1e-9, atol=1e-14):
                raise ValueError(f"{p}/{fuel}/{i}: cell weights disagree with initial rights")
            if not ids.size:
                continue
            chord = np.linalg.norm(points[ids] - target, axis=1)
            km = 2 * EARTH_RADIUS_KM * np.arcsin(np.minimum(1., chord / 2)) * ROAD_FACTOR
            pair = equal_mass_distances(km, w)
            if not np.isclose(sum(pair)/2, result[i][0], rtol=1e-10, atol=1e-9):
                raise ValueError(f"{p}/{fuel}/{i}: two bands changed full-use mean road km")
            result[i] = sorted(pair)
    return result


def append_own_bands(fleet, sources, plants, eligible, radii, output):
    suffix = output["geometry"]
    access = pd.read_csv(fleet / f"af_access_eoy_{suffix}.csv", index_col="plant_id")
    output["own_band_km"] = {
        f: own_bands(sources, plants, eligible, f, radius, output["own_km"][f], access[col])
        for f, col, radius in zip(("bio", "wst"), ("bio_share", "waste_share"), radii)
    }
    output["own_band_basis"] = "province_5km_cells_equal_entitlement_halves"


def update_bands_only(directory):
    """Add future own-source bands without changing historical or transferred tariffs."""
    fleet, plants, eligible = _read_fleet(directory)
    sources, _ = provincial_sources(fleet, sorted(set(plants.province)))
    for radii in grid_radii(fleet):
        suffix = f"grid5km_{radii[0]}_{radii[1]}"
        dest = fleet / f"af_freight_{suffix}.json"
        output = json.loads(dest.read_text())
        if (output.get("source_basis") != "province_all" or output["road_factor"] != ROAD_FACTOR
                or output["geometry"] != suffix or output["release_group_sha256"]
                != digest(fleet / f"af_release_groups_{suffix}.json")):
            raise ValueError(f"Cannot add bands to inconsistent AF geometry: {dest}")
        append_own_bands(fleet, sources, plants, eligible, radii, output)
        temp = dest.with_suffix(".json.tmp")
        temp.write_text(json.dumps(output, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
        temp.replace(dest)
        print(f"Verified and added two cell-distance bands: {dest}", flush=True)
    _compose_future(fleet)


def summarize(grid, inverse, plants, eligible, radius, *, annual_only=False):
    """Split each grid cell among annual receivers, then reassign within province."""
    row, col = np.nonzero(grid)
    lon, lat = inverse.transform((col - 1000 + .5) * 5000, (row - 1000 + .5) * 5000)
    points = xyz(lon, lat)
    weights = grid[row, col]
    targets = xyz(plants.longitude, plants.latitude)
    tree = cKDTree(targets)
    ids = plants.index.to_numpy()
    province = plants.province.to_numpy()
    flag = eligible.to_numpy()
    annual_mass = np.zeros(len(ids))
    annual_moment = np.zeros(len(ids))
    raw_mass = defaultdict(float)
    raw_moment = {}
    reach = 2 * np.sin(radius / (2 * EARTH_RADIUS_KM))
    for start in range(0, len(points), 4000):
        chunk = points[start:start + 4000]
        neighbors = tree.query_ball_point(chunk, reach, return_sorted=True)
        degrees = np.fromiter(map(len, neighbors), dtype=int, count=len(chunk))
        if not degrees.any():
            continue
        owners = np.concatenate(neighbors).astype(int)
        cells = np.repeat(np.arange(len(chunk)), degrees)
        mass = weights[start + cells] / degrees[cells]
        chord = np.linalg.norm(chunk[cells] - targets[owners], axis=1)
        distance = 2 * EARTH_RADIUS_KM * np.arcsin(np.minimum(1., chord / 2)) * ROAD_FACTOR
        annual_mass += np.bincount(owners, mass, minlength=len(ids))
        annual_moment += np.bincount(owners, mass * distance, minlength=len(ids))
        if annual_only:
            continue

        # Vectorize expensive geodesic calculations above; keep group identities
        # exact when different provinces share the same annual source cell.
        offset = 0
        for local in neighbors:
            if not local:
                continue
            members = defaultdict(list)
            counts = defaultdict(int)
            for k, j in enumerate(local):
                p = province[j]
                counts[p] += 1
                if flag[j]:
                    members[p].append((int(ids[j]), k))
            for p, receivers in members.items():
                group = tuple(i for i, _ in receivers)
                group_mass = mass[offset] * counts[p]
                key = (p, group)
                raw_mass[key] += group_mass
                if key not in raw_moment:
                    raw_moment[key] = np.zeros(len(group))
                indexes = [offset + k for _, k in receivers]
                raw_moment[key] += group_mass * distance[indexes]
            offset += len(local)
    return annual_mass, annual_moment, raw_mass, raw_moment


def compile_freight(fleet, grids, inverse):
    fleet, plants, eligible = _read_fleet(fleet)
    reg = fleet / 'model_input' / 'regional'
    _, pool = build_province_af_pool_ktce(
        pd.read_csv(reg / 'af_biomass_supply.csv'), pd.read_csv(reg / 'af_waste_supply.csv'),
        sorted(set(plants.province)), [2025])
    reference = {}
    alternative = fleet / 'rcr_variant.json'
    shared = None
    if alternative.exists():
        base = json.loads(alternative.read_text())['shared_budget_reference']
        base_file = fleet.parent / base / 'af_freight_grid5km_150_50.json'
        shared = json.loads(base_file.read_text())['reference_km']
    annual = {}
    unlocated_annual = {}
    basis = (delivery_settings(fleet) or {}).get("source_basis", "annual_covered")
    sources = None
    if basis == "province_all":
        sources, _ = provincial_sources(fleet, sorted(set(plants.province)))
    for radii in grid_radii(fleet):
        suffix = f'grid5km_{radii[0]}_{radii[1]}'
        group_file = fleet / f'af_release_groups_{suffix}.json'
        groups = json.loads(group_file.read_text())
        dist = {}
        own = {}
        unlocated_own = {}
        for fuel, grid, radius in zip(('bio', 'wst'), grids, radii):
            if sources is None or radii == (150, 50):
                mass, moment, raw_mass, raw_moment = summarize(
                    grid, inverse, plants, eligible, radius, annual_only=sources is not None)
            if sources is not None:
                totals, raw_mass, raw_moment = provincial_groups(sources, plants, eligible, fuel, radius)
                for distances in raw_moment.values():
                    distances *= ROAD_FACTOR
            else:
                totals = {p: mass[(plants.province == p).to_numpy()].sum() for p in set(plants.province)}
            if radii == (150, 50):
                numerator = denominator = 0.
                for p in sorted(set(plants.province)):
                    mask = (plants.province == p).to_numpy()
                    if mass[mask].sum() > 0:
                        provincial_energy = pool[p, 2025][fuel]
                        numerator += provincial_energy * moment[mask].sum() / mass[mask].sum()
                        denominator += provincial_energy
                if denominator <= 0:
                    raise ValueError(f'No reachable 2025 pool for {fuel}')
                reference[fuel] = numerator / denominator if shared is None else shared[fuel]
                mean = np.divide(moment, mass, out=np.full(len(mass), reference[fuel]), where=mass>0)
                annual[fuel] = dict(zip(map(int, plants.index), mean))
                unlocated_annual[fuel] = plants.index[mass == 0].tolist()
            own_sum = defaultdict(float)
            own_share = defaultdict(float)
            for p in sorted(set(plants.province)):
                key = p + fuel
                denom = totals[p]
                dist[key] = []
                for member_list, weight in groups[key]:
                    group = (p, tuple(member_list))
                    recovered_mass = raw_mass.pop(group)
                    if not np.isclose(recovered_mass / denom, weight, rtol=2e-10, atol=1e-14):
                        raise ValueError(f'{group}: cost and quantity grids disagree')
                    km = raw_moment.pop(group) / recovered_mass
                    if not np.isfinite(km).all() or min(km)<0 or max(km)>radius*ROAD_FACTOR+1e-6:
                        raise ValueError(f'Invalid road distance for {group}')
                    dist[key].append(km.round(6).tolist())
                    for i, d in zip(member_list, km):
                        own_share[i] += weight/len(member_list)
                        own_sum[i] += weight/len(member_list)*d
            if raw_moment or raw_mass:
                raise ValueError(f'Unrecognized {fuel} supply groups')
            unlocated_own[fuel] = [int(i) for i in plants.index if own_share[i] == 0]
            own[fuel] = {int(i): own_sum[i]/own_share[i] if own_share[i] else reference[fuel]
                         for i in plants.index}
            print(f'{fleet.name} {suffix} {fuel}: reference {reference[fuel]:.4f} road km',flush=True)
        output = dict(schema_version=1, geometry=suffix, road_factor=ROAD_FACTOR,
                      road_factor_source='https://doi.org/10.3390/land15081405',
                      reference_basis='2025 provincial pools; each provincial mean weighted by reachable 5-km source shares on the annual 150/50 graph',
                      release_group_sha256=digest(group_file), reference_km=reference,
                      annual_km=annual, own_km=own, group_km=dist,
                      unlocated_annual_ids=unlocated_annual, unlocated_own_ids=unlocated_own)
        if sources is not None:
            output["source_basis"] = basis
            if delivery_settings(fleet).get("own_distance_bands", 1) == 2:
                append_own_bands(fleet, sources, plants, eligible, radii, output)
        if shared is not None:
            output['reference_basis'] = f'Fixed to the national 150/50 reference of {base}.'
        dest = fleet / f'af_freight_{suffix}.json'
        temp = dest.with_suffix('.json.tmp')
        temp.write_text(json.dumps(output,ensure_ascii=False,separators=(',', ':'),allow_nan=False))
        temp.replace(dest)
    _compose_future(fleet)


def _compose_future(fleet):
    if (delivery_settings(fleet) or {}).get("future_geometry") == "grid5km_75_50":
        from preprocessing.build_local75 import compose
        compose(fleet)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fleets', type=Path, nargs='+')
    parser.add_argument("--bands-only", action="store_true", help="Extend existing province-all geometry in place")
    args = parser.parse_args()
    for directory in args.fleets:
        if args.bands_only:
            update_bands_only(directory)
        else:
            compile_freight(directory, *aggregate(directory))
