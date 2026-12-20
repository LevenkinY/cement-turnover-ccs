"""Build fixed-fleet future access from shared raster cells and the original province shares."""
import argparse
import json
from pathlib import Path
import sys

from math import fsum

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model"))
from preprocessing.af_handoff import redistribute
from preprocessing.build_plant_af_catchment import BIO_RADIUS_KM, MSW_RADIUS_KM, read_grids
from src_v5 import config_v5 as cfg, data_loader_v5 as dl
from src_v5.counterfactual import extract_capacity_turnover_path, validate_reference_incumbent
from src_v5.provenance import sha256
from src_v5.rcr_settings import turnover_anchor_fingerprint


def future_channel(grid, plants, lat, lon, radius, active, data, fuel, base):
    """Replay original cell ownership once per fleet and measure changes from year-end."""
    future = data["af_share_" + fuel]
    annual = data.get("af_share_" + fuel + "_base_year", future)
    if "af_eoy_eligible_ids" not in data:
        shares, balance = redistribute(grid, plants, lat, lon, radius, active, annual)
        return shares, balance, []
    eligible = set(data["af_eoy_eligible_ids"])
    if any(not survivors <= eligible for survivors in active.values()):
        raise ValueError("Fixed future fleet contains annual-only kilns")
    shares, balances = redistribute(grid, plants, lat, lon, radius,
                                    {base: eligible, **active}, annual)
    opening = shares.pop(base)
    if any(abs(opening[i] - future[i]) > 1e-9 for i in plants.index):
        raise ValueError("Year-end raster reconstruction differs from the loaded real map")
    future_balance = [row for row in balances if row[1] != base]
    members = {p: tuple(group.index) for p, group in plants.groupby("province")}
    after_handoff = []
    for province, year, _, _, total_stranded in future_balance:
        ids = members[province]
        survivors = [i for i in ids if i in active[year]]
        reach_at_opening = fsum(opening[i] for i in ids)
        inherited = fsum(opening[i] for i in survivors)
        released = reach_at_opening - inherited
        recovered = fsum(shares[year][i] for i in survivors) - inherited
        stranded_at_opening = 1.0 - reach_at_opening
        newly_stranded = total_stranded - stranded_at_opening
        if (abs(released - recovered - newly_stranded) > 1e-8 or newly_stranded < -1e-8
                or any(shares[year][i] < opening[i] - 1e-8 for i in survivors)):
            raise ValueError(f"Redistribution from year-end does not balance: {province}, {year}")
        after_handoff.append([province, year, inherited, released, recovered,
                              stranded_at_opening, newly_stranded])
    return shares, future_balance, after_handoff


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    source_sha = sha256(args.source)
    source = json.loads(args.source.read_text())
    validate_reference_incumbent(source)
    data = dl.load_all()
    data["af_release_policy"] = "static"  # retrospective replay of a static source
    anchor = turnover_anchor_fingerprint(data, cfg)
    if source.get("effective_config", {}).get("turnover_anchor_sha256") != anchor:
        raise ValueError("Source is not a match for the working fleet and 2025 anchor")
    plants = data["plants"].set_index("plant_id")
    path = extract_capacity_turnover_path(source, plants.index, cfg.T_LIST)
    active = {y: {i for i in plants.index if path["y", i, t]}
              for t, y in enumerate(cfg.T_LIST) if t > 0}
    bio_grid, pop_grid, lat, lon = read_grids(cfg.FLEET_REVISION_DIR)
    base = cfg.T_LIST[0]
    bio, bio_balance, bio_after = future_channel(
        bio_grid, plants, lat, lon, BIO_RADIUS_KM, active, data, "bio", base)
    waste, waste_balance, waste_after = future_channel(
        pop_grid, plants, lat, lon, MSW_RADIUS_KM, active, data, "wst", base)
    if sha256(args.source) != source_sha:
        raise ValueError("Source path changed during raster processing")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({
        "source_sha256": source_sha,
        "anchor_sha256": anchor,
        "shares": [[y, int(i), bio[y][i], waste[y][i]] for y in active for i in plants.index],
        "balance_columns": ["province", "year", "inherited", "reassigned", "stranded"],
        "biomass_balance": bio_balance,
        "waste_balance": waste_balance,
        "post_year_end_balance_columns": ["province", "year", "inherited_by_survivors",
            "released_since_year_end", "reassigned_since_year_end",
            "stranded_at_year_end", "newly_stranded_since_year_end"],
        "biomass_post_year_end_balance": bio_after,
        "waste_post_year_end_balance": waste_after,
    }) + "\n")


if __name__ == "__main__":
    main()
