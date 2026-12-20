"""Build province/fuel AF release groups for one or more compiled fleet revisions.

For every province and fuel channel, cells of the annual 150/50 km (or 75/30 km)
raster ownership are grouped by the set of *year-end eligible* kilns that cover
them.  The output is the exact cell-set partition used by the dynamic AF release
constraint: each group is ``[[eligible plant ids], share of the province/channel
annual pool]``.  Shares are split equally among the group's receivers by the
release builder, matching the Suwan pilot.

The annual owner share is always re-derived from the national annual roster:
``weight(cell) = grid(cell) * province_annual_count(cell) / national_count(cell)``.
The year-end share map supplied with the fleet is used only as an independent
check; a mismatch raises instead of silently changing the denominator.

Run (no optimization):
    PYTHONPATH=v5/model .venv/bin/python \
        v5/model/preprocessing/build_af_release_groups.py \
        v5/data/fleet_revisions/20261129_w5 \
        v5/data/fleet_revisions/20261129_w5_exclude_1606

Writes ``af_release_groups_150_50.json`` and
``af_release_groups_75_30.json`` next to each fleet's model roster.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

MODEL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODEL_ROOT))

from preprocessing.af_handoff import _masks  # noqa: E402
from preprocessing.build_plant_af_catchment import (  # noqa: E402
    BIO_RADIUS_KM,
    MSW_RADIUS_KM,
    read_grids,
)

# name: (biomass radius, waste radius, annual raster csv, year-end share csv)
GEOMETRIES = {
    "150_50": (
        float(BIO_RADIUS_KM),
        float(MSW_RADIUS_KM),
        "plant_af_access_corrected.csv",
        "af_access_eoy_150_50.csv",
    ),
    "75_30": (
        75.0,
        30.0,
        "af_access_75_30.csv",
        "af_access_eoy_75_30.csv",
    ),
}

# Cell rows per chunk.  Keeps the bitmask block bounded for provinces with many
# eligible kilns while retaining the exact global grouping.
CHUNK_ROWS = 64


def _read_fleet(fleet: Path):
    """Read and cross-check the annual roster, cohort roles and EOY maps."""
    fleet = fleet.expanduser().resolve()
    roster_path = fleet / "model_roster.csv"
    cohort_path = fleet / "annual_and_year_end_cohorts.csv"
    if not roster_path.is_file() or not cohort_path.is_file():
        raise FileNotFoundError(f"missing model_roster.csv or annual_and_year_end_cohorts.csv in {fleet}")

    plants = pd.read_csv(roster_path).rename(columns={"id": "plant_id"})
    if "plant_id" not in plants or plants["plant_id"].duplicated().any():
        raise ValueError(f"{roster_path}: missing or duplicate plant_id")
    plants = plants.set_index("plant_id", verify_integrity=True).sort_index()
    for col in ("province", "latitude", "longitude"):
        if col not in plants:
            raise ValueError(f"{roster_path}: missing column {col}")
    if not np.isfinite(plants[["longitude", "latitude"]].to_numpy(dtype=float)).all():
        raise ValueError(f"{roster_path}: non-finite coordinates")

    cohort = pd.read_csv(cohort_path, dtype={"year_end_production_candidate": "boolean"})
    cohort = cohort.set_index("line_id", verify_integrity=True)
    if set(cohort.index) != set(plants.index):
        raise ValueError(f"{cohort_path}: cohort ids differ from the annual roster")
    cohort = cohort.loc[plants.index]
    eligible = cohort["year_end_production_candidate"]
    if eligible.isna().any():
        raise ValueError(f"{cohort_path}: missing year-end candidate flags")
    if not cohort["province"].equals(plants["province"]):
        raise ValueError(f"{cohort_path}: province disagrees with model_roster.csv")
    return fleet, plants, eligible.astype(bool)


def _load_eoy(fleet: Path, filename: str, plants: pd.DataFrame, eligible: pd.Series):
    path = fleet / filename
    if not path.is_file():
        raise FileNotFoundError(path)
    frame = pd.read_csv(path, dtype={"year_end_production_candidate": "boolean"})
    if "plant_id" not in frame or "province" not in frame:
        raise ValueError(f"{path}: expected plant_id and province")
    frame = frame.set_index("plant_id", verify_integrity=True)
    if set(frame.index) != set(plants.index):
        raise ValueError(f"{path}: ids differ from the annual roster")
    frame = frame.loc[plants.index]
    if not frame["province"].equals(plants["province"]):
        raise ValueError(f"{path}: province disagrees with the annual roster")
    if frame["year_end_production_candidate"].isna().any():
        raise ValueError(f"{path}: missing year-end flag")
    if not frame["year_end_production_candidate"].astype(bool).equals(eligible):
        raise ValueError(f"{path}: year-end cohort differs from annual_and_year_end_cohorts.csv")
    for col in ("bio_share", "waste_share"):
        if col not in frame:
            raise ValueError(f"{path}: missing {col}")
        values = frame[col].to_numpy(dtype=float)
        if not np.isfinite(values).all() or (values < 0).any():
            raise ValueError(f"{path}: invalid {col}")
    return frame


def _national_counts(plants, radius, lat, lon, shape):
    """Count annual plants covering every grid cell."""
    counts = np.zeros(shape, dtype=np.uint16)
    for _i, (i0, i1, j0, j1), mask in _masks(plants, radius, lat, lon, shape):
        counts[i0:i1, j0:j1] += mask
    return counts


def _province_groups(
    province: str,
    part: pd.DataFrame,
    eligible: list[int],
    grid: np.ndarray,
    counts: np.ndarray,
    radius: float,
    lat: np.ndarray,
    lon: np.ndarray,
    eoy_share: dict[int, float],
):
    """Return [[receivers, share], ...] for one province/fuel channel.

    ``part`` is the annual roster for this province; ``eligible`` is the sorted
    subset of year-end candidates.  The global annual ownership is
    ``grid * province_count / national_count`` within the province bounding box.
    """
    if not eligible:
        return []
    n = len(eligible)
    eligible_pos = {int(i): k for k, i in enumerate(eligible)}

    masks = {}
    for i, (_i0, _i1, _j0, _j1), mask in _masks(part, radius, lat, lon, grid.shape):
        masks[int(i)] = (_i0, _i1, _j0, _j1, mask)
    if not masks:
        return []
    boxes = np.array([[box[0], box[1], box[2], box[3]] for box in masks.values()])
    a = int(boxes[:, 0].min())
    b = int(boxes[:, 1].max())
    c = int(boxes[:, 2].min())
    d = int(boxes[:, 3].max())
    height, width = b - a, d - c
    if height <= 0 or width <= 0:
        return []

    nbytes = (n + 7) // 8
    group_mass: dict[bytes, float] = {}
    denominator = 0.0
    for row0 in range(0, height, CHUNK_ROWS):
        row1 = min(row0 + CHUNK_ROWS, height)
        bits = np.zeros((row1 - row0, width, nbytes), dtype=np.uint8)
        annual = np.zeros((row1 - row0, width), dtype=np.uint16)

        for i, (i0, i1, j0, j1, mask) in masks.items():
            h0, h1 = max(i0, a + row0), min(i1, a + row1)
            if h1 <= h0:
                continue
            # mask covers the full [i0:i1, j0:j1] window; intersect the row block.
            m = mask[h0 - i0 : h1 - i0]
            r0, r1 = h0 - (a + row0), h1 - (a + row0)
            col0, col1 = j0 - c, j1 - c
            annual[r0:r1, col0:col1] += m
            if int(i) in eligible_pos:
                ix = eligible_pos[int(i)]
                bits[r0:r1, col0:col1, ix // 8] |= m.astype(np.uint8) << (ix % 8)

        block = (
            grid[a + row0 : a + row1, c:d]
            * annual.astype(np.float64)
            / np.maximum(counts[a + row0 : a + row1, c:d], 1)
        )
        denominator += float(block.sum())
        selected = (block > 0.0) & bits.any(axis=2)
        if not selected.any():
            continue
        keys, inverse = np.unique(bits[selected], axis=0, return_inverse=True)
        masses = np.bincount(inverse.ravel(), weights=block[selected])
        for key, mass in zip(keys, masses):
            key_bytes = key.tobytes()
            group_mass[key_bytes] = group_mass.get(key_bytes, 0.0) + float(mass)

    if denominator <= 0.0:
        return []

    rows = []
    check = dict.fromkeys(eligible, 0.0)
    for key_bytes, mass in group_mass.items():
        key = np.frombuffer(key_bytes, dtype=np.uint8)
        receivers = [
            eligible[j]
            for j in np.flatnonzero(np.unpackbits(key, bitorder="little")[:n])
        ]
        if not receivers:
            continue
        share = mass / denominator
        rows.append([receivers, share])
        for i in receivers:
            check[i] += share / len(receivers)

    # Independent check against the supplied year-end map.  This is the same
    # constraint used by preprocessing/build_eoy_af_access.py.
    max_diff = max(abs(check[i] - float(eoy_share[i])) for i in eligible)
    if max_diff > 1e-8:
        raise ValueError(
            f"{province} AF groups disagree with the year-end share map "
            f"(max abs diff {max_diff:.3e})"
        )
    rows.sort(key=lambda item: (int(item[0][0]), len(item[0]), tuple(item[0])))
    return rows


def build_groups(
    fleet: Path,
    geometries=tuple(GEOMETRIES),
    provinces=None,
    grids=None,
    verbose: bool = True,
):
    """Build release groups for a fleet.

    Parameters
    ----------
    fleet:
        Compiled fleet revision directory containing ``model_roster.csv``,
        ``annual_and_year_end_cohorts.csv``, the annual raster csv and the
        geometry-specific year-end share map.
    geometries:
        Iterable of keys in :data:`GEOMETRIES`; default both.
    provinces:
        Optional subset of provinces (used by the Suwan pilot wrapper).
    grids:
        Optional ``(bio, pop, lat, lon)`` tuple to reuse across fleets.
    verbose:
        Print per-province progress.

    Returns
    -------
    dict[str, dict[str, list]]
        ``{geometry: {province+fuel: [[ids], share], ...}}``.
    """
    fleet, plants, eligible = _read_fleet(Path(fleet))
    if provinces is None:
        provinces = list(dict.fromkeys(plants["province"].astype(str)))
    else:
        provinces = list(dict.fromkeys(str(p) for p in provinces))
    missing = set(provinces) - set(plants["province"].astype(str))
    if missing:
        raise ValueError(f"provinces not in the annual roster: {sorted(missing)}")

    if grids is None:
        grids = read_grids(fleet)
    bio_grid, pop_grid, lat, lon = grids
    if bio_grid.shape != pop_grid.shape:
        raise ValueError("biomass and population grids have different shapes")
    shape = bio_grid.shape

    result = {}
    for geometry in geometries:
        if geometry not in GEOMETRIES:
            raise ValueError(f"unknown geometry {geometry!r}; expected {sorted(GEOMETRIES)}")
        bio_radius, waste_radius, raw_name, eoy_name = GEOMETRIES[geometry]
        raw_path = fleet / raw_name
        if not raw_path.is_file():
            raise FileNotFoundError(raw_path)
        raw = pd.read_csv(raw_path)
        if "plant_id" not in raw or raw["plant_id"].duplicated().any():
            raise ValueError(f"{raw_path}: missing or duplicate plant_id")
        raw = raw.set_index("plant_id", verify_integrity=True)
        if set(raw.index) != set(plants.index):
            raise ValueError(f"{raw_path}: ids differ from the annual roster")
        raw = raw.loc[plants.index]
        if "province" not in raw or not raw["province"].equals(plants["province"]):
            raise ValueError(f"{raw_path}: province disagrees with the annual roster")
        for col in ("bio_ktce", "msw_ktce"):
            if col not in raw:
                raise ValueError(f"{raw_path}: missing {col}")
            values = raw[col].to_numpy(dtype=float)
            if not np.isfinite(values).all() or (values < 0).any():
                raise ValueError(f"{raw_path}: invalid {col}")

        eoy = _load_eoy(fleet, eoy_name, plants, eligible)
        share_cols = {"bio": "bio_share", "wst": "waste_share"}
        fuel_specs = {
            "bio": (bio_grid, bio_radius, share_cols["bio"]),
            "wst": (pop_grid, waste_radius, share_cols["wst"]),
        }
        mapping = {}
        for fuel, (grid, radius, share_col) in fuel_specs.items():
            counts = _national_counts(plants, radius, lat, lon, shape)
            for province in provinces:
                part = plants.loc[plants["province"].astype(str) == province]
                if part.empty:
                    mapping[province + fuel] = []
                    continue
                eligible_ids = [int(i) for i in part.index if bool(eligible.loc[i])]
                eoy_share = {
                    int(i): float(eoy.at[i, share_col]) for i in eligible_ids
                }
                rows = _province_groups(
                    province,
                    part,
                    eligible_ids,
                    grid,
                    counts,
                    radius,
                    lat,
                    lon,
                    eoy_share,
                )
                mapping[province + fuel] = rows
                if verbose:
                    print(
                        f"  {fleet.name} {geometry} {province} {fuel}: "
                        f"{len(rows)} groups, {sum(len(r[0]) for r in rows)} memberships",
                        flush=True,
                    )
            del counts
        result[geometry] = mapping
    return result


def _write_groups(fleet: Path, geometry: str, mapping: dict):
    path = fleet / f"af_release_groups_{geometry}.json"
    payload = json.dumps(mapping, ensure_ascii=False, sort_keys=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(payload + "\n", encoding="utf-8")
    tmp.replace(path)
    print(f"  wrote {path} ({len(mapping)} province-fuel keys, {path.stat().st_size} bytes)", flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "fleet",
        nargs="+",
        type=Path,
        help="compiled fleet revision directory (repeatable)",
    )
    parser.add_argument(
        "--geometry",
        action="append",
        choices=sorted(GEOMETRIES),
        help="geometry to build; default both",
    )
    parser.add_argument("--quiet", action="store_true", help="suppress per-province progress")
    args = parser.parse_args(argv)

    geometries = tuple(args.geometry) if args.geometry else tuple(GEOMETRIES)
    for fleet in args.fleet:
        print(f"[build_af_release_groups] {fleet}", flush=True)
        groups = build_groups(
            fleet,
            geometries=geometries,
            verbose=not args.quiet,
        )
        for geometry, mapping in groups.items():
            _write_groups(fleet.expanduser().resolve(), geometry, mapping)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
