"""Write future static AF shares after the documented 2025 year-end fleet handoff."""
import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from preprocessing.af_handoff import redistribute
from preprocessing.build_plant_af_catchment import BIO_RADIUS_KM, MSW_RADIUS_KM, read_grids
from src_v5.data_loader_v5 import build_af_access_shares


def build(fleet, grids):
    plants = pd.read_csv(fleet / "model_roster.csv").rename(columns={"id": "plant_id"})
    plants = plants.set_index("plant_id", verify_integrity=True).sort_index()
    roles = pd.read_csv(fleet / "annual_and_year_end_cohorts.csv").set_index("line_id", verify_integrity=True)
    if set(roles.index) != set(plants.index):
        raise ValueError("The role table must identify every annual kiln exactly once")
    roles = roles.loc[plants.index]
    eligible = roles["year_end_production_candidate"]
    if (eligible.dtype != bool or not eligible.any()
            or not roles["province"].equals(plants["province"])
            or not roles["working_tpd"].eq(plants["capacity"]).all()):
        raise ValueError("Invalid year-end flag, province or capacity in the cohort table")
    if not np.isfinite(plants[["longitude", "latitude"]]).all().all():
        raise ValueError("Annual kiln coordinates must be finite")
    survivors = {2025: set(eligible.index[eligible])}
    bio_grid, pop_grid, lat, lon = grids
    radii = [(int(BIO_RADIUS_KM), int(MSW_RADIUS_KM), "plant_af_access_corrected.csv"),
             (75, 30, "af_access_75_30.csv")]
    balances = []
    with TemporaryDirectory(dir=fleet, prefix=".af_eoy_") as tmp:
        stage = Path(tmp)
        for bio_radius, waste_radius, raw_name in radii:
            raw = pd.read_csv(fleet / raw_name).set_index("plant_id", verify_integrity=True)
            if set(raw.index) != set(plants.index):
                raise ValueError(f"{raw_name}: annual raster inputs refer to a different fleet")
            raw = raw.loc[plants.index]
            weights = raw[["bio_ktce", "msw_ktce"]]
            if (not raw["province"].equals(plants["province"]) or not np.isfinite(weights).all().all()
                    or (weights < 0).any().any()):
                raise ValueError(f"{raw_name}: invalid province or raster weights")
            bio, waste = build_af_access_shares(plants.reset_index(), raw.reset_index())
            output = plants[["province"]].copy()
            output["year_end_production_candidate"] = eligible
            for fuel, field, grid, radius, annual in (
                    ("biomass", "bio_share", bio_grid, bio_radius, bio),
                    ("waste", "waste_share", pop_grid, waste_radius, waste)):
                shares, ledger = redistribute(grid, plants, lat, lon, radius, survivors, annual)
                output[field] = pd.Series(shares[2025])
                balances.extend((bio_radius, waste_radius, province, fuel, inherited, reassigned, stranded)
                                for province, year, inherited, reassigned, stranded in ledger)
            output.to_csv(stage / f"af_access_eoy_{bio_radius}_{waste_radius}.csv")
        pd.DataFrame(balances, columns=[
            "bio_radius_km", "waste_radius_km", "province", "fuel",
            "inherited_share", "reassigned_share", "stranded_share",
        ]).to_csv(stage / "af_access_eoy_balance.csv", index=False)
        for src in sorted(stage.iterdir()):
            src.replace(fleet / src.name)
    print(f"{fleet.name}: {len(plants)} annual kilns, {int(eligible.sum())} year-end candidates")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fleet", type=Path, nargs="+", help="Compiled fleet revision directories")
    args = parser.parse_args()
    for fleet in args.fleet:
        build(fleet, read_grids(fleet))
