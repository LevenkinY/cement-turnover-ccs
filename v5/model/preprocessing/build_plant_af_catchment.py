"""Build plant-level AF accessibility for v5 (P0-2 data-pipeline fix).

Two defects in the v4 builder are corrected here:

1. **Unit error.** ``chn_pd_2020_1km_UNadj.tif`` is a population DENSITY raster
   (people/km2), but v4 summed the raw pixel values as if they were per-pixel
   counts. Summing raw density gives 2.013 bn people; summing density x cell area
   gives 1.439 bn (China 2020 = 1.412 bn). v4 therefore overstated catchment
   population, and hence the MSW resource, by a factor of 1.40.

2. **Overlap double counting.** v4 summed each plant's disc independently. With
   1,572 overlapping discs a single grid cell can be covered by up to 50 discs
   (MSW, 50 km) or 153 discs (biomass, 150 km), so the national total was
   inflated to 35,147 ktce. This version apportions each cell equally among the
   discs that cover it (the convention already stated in the project's own
   REALISM_STRUCTURE_UPDATE.md M2'), giving 1,455 ktce.

The per-channel catchments supply relative weights within each province. For
the W5 fleet the biomass raster describes residual resources available for
energy, and the separately compiled provincial W5 pool includes its versioned
industry access factor. The default output belongs to the selected fleet revision.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src_v5.config_v5 import DATA_INPUT, DATA_RAW, FLEET_REVISION_DIR, V5_DATA
from src_v5.fleet_inputs import biomass_raster

POP_TIF = DATA_RAW / "population" / "chn_pd_2020_1km_UNadj.tif"
PLANT_XLSX = DATA_INPUT / "plants" / "plant_data.xlsx"
OUT_CSV = V5_DATA / "plant_af_access_corrected.csv"

MSW_RADIUS_KM = 50.0
BIO_RADIUS_KM = 150.0
MSW_KG_PER_PERSON_YR = 450.0
BIO_GJ_PER_TONNE = 20.0
GJ_PER_TCE = 29.3076
MSW_TCE_PER_KT = 0.12
BIO_TCE_PER_KT = BIO_GJ_PER_TONNE / GJ_PER_TCE
GRID_DEG = 0.01


def _disc(lat0, lon0, radius_km, lat_c, lon_c, shape):
    """Bounding-box pre-filtered disc mask; returns (window, within-mask)."""
    km_lat = 111.0
    km_lon = 111.0 * max(np.cos(np.radians(lat0)), 0.05)
    m = radius_km * 1.15
    i0 = max(0, int(np.searchsorted(-lat_c, -(lat0 + m / km_lat))))
    i1 = min(shape[0], int(np.searchsorted(-lat_c, -(lat0 - m / km_lat))))
    j0 = max(0, int(np.searchsorted(lon_c, lon0 - m / km_lon)))
    j1 = min(shape[1], int(np.searchsorted(lon_c, lon0 + m / km_lon)))
    if i1 <= i0 or j1 <= j0:
        return None
    la = lat_c[i0:i1][:, None]
    lo = lon_c[j0:j1][None, :]
    dlat = np.radians(la - lat0)
    dlon = np.radians(lo - lon0)
    a = np.sin(dlat / 2) ** 2 + np.cos(np.radians(lat0)) * np.cos(np.radians(la)) * np.sin(dlon / 2) ** 2
    distance_km = 2 * 6371.0 * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))
    within = distance_km <= radius_km
    return (i0, i1, j0, j1), within


def read_grids(fleet=FLEET_REVISION_DIR):
    """Read biomass energy and align population onto the same grid."""
    bio_path = biomass_raster(fleet, DATA_RAW)
    print(f"  biomass resource map: {bio_path.name}", flush=True)
    with rasterio.open(bio_path) as src:
        bio = src.read(1).astype(np.float64)
        btr = src.transform
        bnod = src.nodata
    H, W = bio.shape
    if bnod is not None:
        bio = np.where(bio == bnod, 0.0, bio)
    bio = np.where(np.isfinite(bio) & (bio > 0), bio, 0.0)
    lat_c = btr.f + btr.e * (np.arange(H) + 0.5)
    lon_c = btr.c + btr.a * (np.arange(W) + 0.5)
    print(f"  grid {H}x{W} @ {GRID_DEG} deg")

    with rasterio.open(POP_TIF) as src:
        pop = src.read(1).astype(np.float64)
        ptr = src.transform
        pnod = src.nodata
    pop = np.where(pop == pnod, np.nan, pop)
    pop = np.where(np.isfinite(pop) & (pop > 0), pop, 0.0)
    hp, wp = pop.shape
    p_lat = ptr.f + ptr.e * (np.arange(hp) + 0.5)
    p_lon = ptr.c + ptr.a * (np.arange(wp) + 0.5)
    cell_km = abs(ptr.a) * 111.0
    pop_people = pop * (cell_km ** 2 * np.cos(np.radians(p_lat))[:, None])
    pj = np.floor((p_lon - btr.c) / btr.a).astype(np.int64)
    pi = np.floor((btr.f - p_lat) / (-btr.e)).astype(np.int64)
    sel = (pi >= 0)[:, None] & (pi < H)[:, None] & (pj >= 0)[None, :] & (pj < W)[None, :]
    pop_grid = np.zeros((H, W), dtype=np.float64)
    np.add.at(pop_grid,
              (np.broadcast_to(pi[:, None], pop.shape)[sel],
               np.broadcast_to(pj[None, :], pop.shape)[sel]),
              pop_people[sel])
    print(f"  population on grid: {pop_grid.sum()/1e9:.4f} bn  (China 2020 = 1.412 bn; "
          f"v4 raw-sum method would give {pop.sum()/1e9:.4f} bn)")

    return bio, pop_grid, lat_c, lon_c


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--biomass-radius-km", type=float, default=BIO_RADIUS_KM)
    parser.add_argument("--waste-radius-km", type=float, default=MSW_RADIUS_KM)
    parser.add_argument("--output", type=Path, default=OUT_CSV)
    args = parser.parse_args()
    if not all(np.isfinite(v) and v > 0 for v in (args.biomass_radius_km, args.waste_radius_km)):
        parser.error("radii must be finite and positive")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    bio, pop_grid, lat_c, lon_c = read_grids()
    H, W = bio.shape
    plants = pd.read_excel(PLANT_XLSX).dropna(subset=["longitude", "latitude"]).copy()
    plants["longitude"] = pd.to_numeric(plants["longitude"], errors="coerce")
    plants["latitude"] = pd.to_numeric(plants["latitude"], errors="coerce")
    plants = plants.dropna(subset=["longitude", "latitude"])

    cnt_msw = np.zeros((H, W), dtype=np.uint16)
    cnt_bio = np.zeros((H, W), dtype=np.uint16)
    for r in plants.itertuples(index=False):
        for radius, cnt in ((args.waste_radius_km, cnt_msw), (args.biomass_radius_km, cnt_bio)):
            got = _disc(float(r.latitude), float(r.longitude), radius, lat_c, lon_c, (H, W))
            if got is None:
                continue
            (i0, i1, j0, j1), within = got
            cnt[i0:i1, j0:j1] += within.astype(np.uint16)
    print(f"  coverage counts: max MSW={int(cnt_msw.max())}, biomass={int(cnt_bio.max())}")

    rows = []
    for r in plants.itertuples(index=False):
        lat0, lon0 = float(r.latitude), float(r.longitude)
        got = _disc(lat0, lon0, args.waste_radius_km, lat_c, lon_c, (H, W))
        if got is None:
            msw_people = 0.0
        else:
            (i0, i1, j0, j1), within = got
            c = cnt_msw[i0:i1, j0:j1].astype(np.float64)
            share = np.divide(within, c, out=np.zeros_like(c), where=c > 0)
            msw_people = float((pop_grid[i0:i1, j0:j1] * share)[within].sum())
        got = _disc(lat0, lon0, args.biomass_radius_km, lat_c, lon_c, (H, W))
        if got is None:
            bio_gj = 0.0
        else:
            (i0, i1, j0, j1), within = got
            c = cnt_bio[i0:i1, j0:j1].astype(np.float64)
            share = np.divide(within, c, out=np.zeros_like(c), where=c > 0)
            bio_gj = float((bio[i0:i1, j0:j1] * share)[within].sum())
        rows.append({
            "plant_id": int(r.id),
            "province": str(r.province),
            "capacity": float(r.capacity),
            "msw_pop_50km": msw_people,
            "msw_kt_yr_50km": msw_people * MSW_KG_PER_PERSON_YR / 1e6,
            "biomass_kt_yr_150km": bio_gj / BIO_GJ_PER_TONNE / 1000.0,
        })

    df = pd.DataFrame(rows)
    df["msw_ktce"] = df.msw_kt_yr_50km * MSW_TCE_PER_KT
    df["bio_ktce"] = df.biomass_kt_yr_150km * BIO_TCE_PER_KT
    df["access_ktce"] = df.msw_ktce + df.bio_ktce
    df.to_csv(args.output, index=False)

    print(f"  mapped energy weights: {df.access_ktce.sum()/1000:,.1f} Mtce/yr")
    print(f"  output: {args.output}  ({len(df)} rows, {time.time()-t0:.1f}s)")


if __name__ == "__main__":
    main()
