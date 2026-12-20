"""Shared raster accounting for year-end handoff and post-retirement AF redistribution."""
import numpy as np

from preprocessing.build_plant_af_catchment import _disc


def _masks(plants, radius, lat, lon, shape):
    for row in plants.itertuples():
        hit = _disc(row.latitude, row.longitude, radius, lat, lon, shape)
        if hit is not None:
            (i0, i1, j0, j1), mask = hit
            yield row.Index, (i0, i1, j0, j1), mask


def redistribute(grid, plants, latitude, longitude, radius, active, static):
    """Allocate original provincial cell ownership among reachable survivors.

    static is each original kiln's within-province share of annual raster
    weights. Balances are fractions of the original province/channel pool.
    A cell keeps its original provincial ownership even across border regions.
    """
    ids = set(plants.index)
    if not plants.index.is_unique or set(static) != ids:
        raise ValueError("Annual catchment shares and unique fleet identities must match")
    if any(not survivors <= ids for survivors in active.values()):
        raise ValueError("AF handoff includes an unknown kiln")
    if not np.isfinite(list(static.values())).all() or min(static.values()) < 0:
        raise ValueError("Annual AF shares must be finite and nonnegative")
    masks = {i: (box, mask) for i, box, mask in _masks(
        plants, radius, latitude, longitude, grid.shape)}
    counts = np.zeros(grid.shape, dtype=np.uint16)
    for (i0, i1, j0, j1), mask in masks.values():
        counts[i0:i1, j0:j1] += mask
    result = {y: dict.fromkeys(plants.index, 0.0) for y in active}
    balances = []
    for province, part in plants.groupby("province"):
        records = {i: masks[i] for i in part.index if i in masks}
        if records:
            i0, _, j0, _ = np.min([box for box, _ in records.values()], axis=0)
            _, i1, _, j1 = np.max([box for box, _ in records.values()], axis=0)
            full = counts[i0:i1, j0:j1]
            weights = np.divide(grid[i0:i1, j0:j1], full,
                                out=np.zeros(full.shape), where=full > 0)
            regions = {
                i: ((slice(a-i0, b-i0), slice(c-j0, d-j0)), mask)
                for i, ((a, b, c, d), mask) in records.items()
            }
        else:
            regions = {}
            weights = np.zeros((0, 0))
        original = np.zeros(weights.shape, dtype=np.uint16)
        for area, mask in regions.values():
            original[area] += mask
        energy = original * weights
        denominator = float(energy.sum())
        if denominator > 0:
            for i in part.index:
                if i in regions:
                    area, mask = regions[i]
                    old = float(weights[area][mask].sum()) / denominator
                else:
                    old = 0.0
                if abs(old - static[i]) > 1e-8:
                    raise ValueError(f"Raster replay differs from static access for line {i}")
        for year, survivors in active.items():
            survivors_here = [i for i in part.index if i in survivors]
            if denominator <= 0:
                # Baseline calibration may have fallen back to equal weights.
                # With no mapped resource there is no geographical basis for
                # transferring or retaining those weights in future years.
                stranded = 1.0
            else:
                eligible = [i for i in survivors_here if i in regions]
                count = np.zeros_like(original)
                for i in eligible:
                    area, mask = regions[i]
                    count[area] += mask
                shared = np.divide(energy, count, out=np.zeros_like(energy), where=count > 0)
                stranded = float(energy[count == 0].sum()) / denominator
                for i in eligible:
                    area, mask = regions[i]
                    result[year][i] = float(shared[area][mask].sum()) / denominator
            originally_surviving = sum(static[i] for i in survivors_here) if denominator > 0 else 0.0
            conserved_surviving = sum(result[year][i] for i in part.index)
            if (abs(conserved_surviving + stranded - 1.0) > 1e-8
                    or (denominator > 0 and any(result[year][i] < static[i] - 1e-8 for i in survivors_here))):
                raise ValueError(f"Invalid AF redistribution in {province}, {year}")
            reassigned = max(0.0, conserved_surviving - originally_surviving)
            balances.append([province, year, originally_surviving, reassigned, stranded])
    return result, balances
