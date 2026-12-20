"""Registered RCR input treatments and comparison signatures."""
import gzip
import hashlib
import json
from math import fsum, isclose, isfinite
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from src_v5.data_loader_v5 import build_baseyear_af_supply
from src_v5.provenance import fingerprint, sha256
from src_v5.fleet_inputs import CELL_MATCH

ORDERED_EXIT_FRACTION = 0.25
ORDERED_EXIT_YEARS = (2030, 2035, 2040, 2045, 2050, 2055, 2060)

ALLOCATION_MODES = ("national", "strict", "province_only", "plant_only", "nominal_heat", "bridge")
MATCH_MODES = ("annual", "per_clinker", "cumulative", "free")
AF_ZERO_KTCE = 1e-8
BASEYEAR_TILT = 0.10
LATE_RENEWAL_CAPACITY_TD = 3000
LATE_RENEWAL_START = 2040
AF_HEADROOM_SENSITIVITY = 4.0
AF_CEILING_SENSITIVITY = 0.50
FREIGHT_FIRST_BAND_SENSITIVITY = 0.45


# Non-leap winter windows from MIIT [2020] 201; Sichuan–Chongqing base
# obligation from their joint 2023 notice (additional discretionary days = 0).
CALENDAR_WINDOWS = {
    151: ("辽宁", "吉林", "黑龙江", "新疆"),
    121: ("北京", "天津", "河北", "山西", "内蒙古", "山东", "河南"),
    100: ("陕西", "甘肃", "青海", "宁夏"),
    140: ("四川", "重庆"),
}
CALENDAR_MODES = ("through2030", "through2035", "half2030")


def seasonal_capacity_limits(mode, design_days):
    """Return province/representative-year fractions of retained nameplate."""
    if mode not in CALENDAR_MODES or not 0 < design_days <= 365:
        raise ValueError("Invalid seasonal calendar mode or annualization basis")
    years = (2030, 2035) if mode == "through2035" else (2030,)
    strength = 0.5 if mode == "half2030" else 1.0
    limits = {}
    for stop_days, provinces in CALENDAR_WINDOWS.items():
        unavailable = max(0.0, 1.0 - (365 - stop_days) / design_days)
        for province in provinces:
            for year in years:
                limits[province, year] = 1.0 - strength * unavailable
    return limits


def apply_af_allocation(data, mode, config):
    """Conserve each national channel, preserving the full initial anchor."""
    if mode not in ALLOCATION_MODES:
        raise ValueError(f"Unknown RCR AF allocation: {mode}")
    if mode == "bridge":
        if data.get("af_release_policy") != CELL_MATCH or data.get("_af_spatial_equalized"):
            raise ValueError("Uniform-price bridge requires the original cell matching network")
        data.pop("af_national_pool", None)
        data["_af_spatial_equalized"] = False
        data["_af_plant_access_mode"] = mode
        return
    if mode == "national":
        if data.get("af_release_policy") != CELL_MATCH:
            raise ValueError("National fuel pooling requires the cell matching fleet")
        # Keep physical province inputs for the base year and the S1/S5 anchor.
        # Future procurement uses only their annual totals, before any allocation.
        pools = {}
        for year in config.T_LIST[1:]:
            pools[year] = {}
            for fuel in ("bio", "wst"):
                amounts = [q for (_, y), q in data["af_alloc_" + fuel].items() if y == year]
                if not amounts or not all(isfinite(q) and q >= 0 for q in amounts):
                    raise ValueError(f"Invalid national {fuel} supply in {year}")
                pools[year][fuel] = fsum(amounts)
        data["af_national_pool"] = pools
        data["_af_spatial_equalized"] = True
        data["_af_plant_access_mode"] = mode
        return
    data.pop("af_national_pool", None)
    plants = data["plants"].set_index("plant_id")
    weights = plants["capacity"].astype(float).copy()
    if mode == "nominal_heat":
        for plant in weights.index:
            weights.at[plant] *= (
                data["plant_emission_factors"][plant]["fuel_ef"] / config.COAL_EF_TCO2_PER_TCE
            )
    if not np.isfinite(weights).all() or (weights <= 0).any():
        raise ValueError("RCR AF allocation requires finite positive weights")
    if "af_eoy_eligible_ids" in data:
        weights.loc[~weights.index.isin(data["af_eoy_eligible_ids"])] = 0.0
    totals = weights.groupby(plants["province"]).sum()
    national = fsum(totals)
    if national <= 0:
        raise ValueError("RCR AF allocation has no eligible capacity")
    base = min(config.T_LIST)
    if mode != "province_only" and data.get("af_release_policy") != CELL_MATCH:
        shares = weights.div(plants["province"].map(totals).replace(0, 1)).to_dict()
        for fuel in ("bio", "wst"):
            key = f"af_share_{fuel}"
            data.setdefault(f"{key}_base_year", data[key])
            data[key] = shares.copy()
    if mode != "plant_only":
        for fuel in ("bio", "wst"):
            key = f"af_alloc_{fuel}"
            original = data[key]
            energy = {y: fsum(v for (p, yr), v in original.items() if yr == y)
                      for y in config.T_LIST if y != base}
            data[key] = {
                (p, y): value if y == base else energy[y] * totals.get(p, 0.0) / national
                for (p, y), value in original.items()
            }
            if any(abs(fsum(v for (p, yr), v in data[key].items() if yr == y) - total) > 1e-7
                   for y, total in energy.items()):
                raise ValueError(f"RCR equalization does not conserve national {fuel} supply")
        combined = {
            key: {"bio": data["af_alloc_bio"][key], "wst": data["af_alloc_wst"][key]}
            for key in data["province_af_pool_ktce"]
        }
        data["province_af_pool_channel"] = combined
        data["province_af_pool_ktce"] = {key: fsum(row.values()) for key, row in combined.items()}
    data["_af_spatial_equalized"] = True
    data["_af_plant_access_mode"] = mode


def _same_amount(actual, expected, label, *, atol=1e-6):
    """Reject non-finite values, including cases where both legs overflow."""
    if (not isinstance(actual, (int, float)) or not isfinite(actual)
            or not isfinite(expected) or not isclose(actual, expected, rel_tol=1e-9, abs_tol=atol)):
        raise ValueError(f"Inconsistent S1 {label}: {actual!r} != {expected!r}")


def _check_s1_contract(ref, data, config):
    """Check a free, real-graph incumbent against the pre-match configuration."""
    from src_v5.counterfactual import validate_reference_incumbent
    from src_v5.model.af_freight import FuelFreight

    validate_reference_incumbent(ref)
    cfg = ref["effective_config"]
    metadata = ref["af_freight_accounting"]
    if (data.get("_af_plant_access_mode") not in ("national", "strict", "plant_only", "bridge")
            or ref["model_assumptions"]["af_plant_access_mode"] != "real_year_end_access"
            or ref.get("capacity_path_counterfactual", {}).get("enabled")
            or ref.get("near_optimal_identity", {}).get("enabled")
            or cfg.get("planning_mode") != "joint" or cfg.get("af_s1_match") or metadata.get("match")
            or fingerprint(cfg.get("ordered_exit")) != fingerprint(data.get("ordered_exit"))
            or cfg.get("seasonal_calendar") != data.get("_rcr_calendar", "none")
            or cfg.get("high_load_settings") != data.get("high_load_settings")):
        raise ValueError("Matched S4 requires the corresponding real, free S1 result")
    for key in ("turnover_anchor_sha256", "scenario_settings_sha256", "review_base_sha256", "model_code_sha256"):
        if key in ("review_base_sha256", "model_code_sha256") and key not in data:
            continue
        if not data.get(key) or cfg.get(key) != data[key]:
            raise ValueError(f"S1 reference does not match {key}")
    if set(ref["plants"]) != {str(i) for i in data["plants"]["plant_id"]}:
        raise ValueError("S1 reference does not cover the active roster")

    # Re-open the current geometry and recompute its tariffs and anchors.
    # The result being validated must not supply its own pricing assumptions.
    real = dict(data, _af_plant_access_mode="real_year_end_access")
    real.pop("af_s1_match", None)
    real.pop("af_national_pool", None)
    freight = FuelFreight(SimpleNamespace(data=real, config=config))
    for key in ("future_distance", "allocation", "cells_sha256", "geometry_sha256", "road_factor",
                "reference_road_km", "reference_road_km_future", "future_price_ratio",
                "rate_CNY_per_t_km", "tonnes_per_tce"):
        if fingerprint(metadata.get(key)) != fingerprint(freight.metadata.get(key)):
            raise ValueError(f"S1 freight mismatch for {key}")
    return freight


def _s1_delivery(ref, data, freight, year, fuel, coal, weight):
    """Reconcile kiln energy, mass, tonne-km, bill and objective diagnostics."""
    y = str(year)
    label = f"{fuel} in {year}"
    field = "af_bio_ktce" if fuel == "bio" else "af_waste_ktce"
    shipment = ref["af_freight_shipments"][y][fuel]
    detail = ref["cost_breakdown"][y]["diagnostics_nominal_kCNY"]
    uses = [row[field][y] for row in ref["plants"].values()]
    if not all(isfinite(q) and q >= -1e-5 for q in uses):
        raise ValueError(f"Invalid S1 kiln quantities for {label}")
    quantity = fsum(uses)
    if not isfinite(quantity) or quantity < -AF_ZERO_KTCE:
        raise ValueError(f"Invalid S1 aggregate for {label}")
    zero = quantity <= AF_ZERO_KTCE
    mass = freight.mass[fuel] * quantity
    rate = freight.rate[fuel]
    reference = freight.reference_future[fuel]
    baseline = coal * freight.metadata["future_price_ratio"][fuel]
    source = baseline / freight.mass[fuel] - reference * rate
    if source < 0:
        raise ValueError(f"Negative S1 source price for {label}")
    _same_amount(shipment["reference_price_CNY_per_tce"], baseline, "reference price " + label)
    _same_amount(shipment["source_price_CNY_per_t"], source, "source price " + label)
    _same_amount(shipment["delivered_mass_kt"], mass, "mass " + label, atol=1e-8)
    # A zero-volume year has no observed unit price. Validate the near-zero
    # transactions before assigning the registered reference tariff for C/U.
    km = shipment["mean_road_km"]
    if not zero and (km is None or not isfinite(km) or km < 0):
        raise ValueError(f"Invalid S1 road distance for {label}")
    if zero:
        km = reference
    tonne_km = 0. if zero else km * mass
    gross, base = rate * tonne_km, rate * mass * reference
    if freight.match_cells:
        provinces = set(data["plants"]["province"])
        ledger = [ref["af_matching_ledger"][f"{p}/{fuel}/{year}"] for p in provinces]
        _same_amount(fsum(r["used_ktce"] for r in ledger), quantity, "cell deliveries " + label,
                     atol=1e-5 if zero else 1e-4)
        _same_amount(fsum(r["road_ktce_km"] for r in ledger) * freight.mass[fuel],
                     tonne_km, "cell haul " + label, atol=1e-5)
    for key, expected in (("road_kt_km", tonne_km), ("physical_freight_kCNY", gross),
                          ("reference_freight_kCNY", base), ("freight_delta_kCNY", gross - base)):
        _same_amount(shipment[key], expected, f"{key} {label}", atol=1e-5)
    _same_amount(detail["af_freight_" + fuel], weight * gross, "billed freight " + label, atol=1e-4)
    _same_amount(detail["af_reference_freight_" + fuel], weight * base, "reference freight " + label,
                 atol=1e-4)
    bill = shipment["delivered_purchase_kCNY"]
    _same_amount(bill, source * mass + gross, "delivered bill " + label, atol=1e-5)
    if zero:
        _same_amount(bill, 0., "zero-volume bill " + label, atol=1e-4)
        price = baseline
    else:
        price = bill / quantity
        _same_amount(price, baseline + (km - reference) * rate * freight.mass[fuel],
                     "delivery price " + label)
    return (0. if zero else quantity), km, price, zero, (baseline - coal) * quantity


def s1_fuel_match(path, data, config, *, mode="cumulative"):
    """Build the S1 volume and tariff contract. The paper entry point selects annual matching."""
    if mode not in MATCH_MODES:
        raise ValueError(f"Unknown S1 quantity matching mode: {mode}")
    path = Path(path)
    raw = path.read_bytes()
    ref = json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)
    try:
        freight = _check_s1_contract(ref, data, config)
        annual, distances, prices, zero = {}, {}, {}, {}
        for year in config.T_LIST[1:]:
            y = str(year)
            weight = config.PERIOD_WEIGHTS[year]
            if ref["period_weights_years"][y] != weight:
                raise ValueError(f"S1 period weight mismatch in {year}")
            annual[year], distances[year], prices[year], zero[year] = {}, {}, {}, {}
            purchase_delta = 0.
            for fuel in ("bio", "wst"):
                q, km, price, empty, delta = _s1_delivery(
                    ref, data, freight, year, fuel, config.COAL_PRICE_SCHEDULE[year], weight)
                annual[year][fuel], distances[year][fuel] = q, km
                prices[year][fuel], zero[year][fuel] = price, empty
                purchase_delta += delta
            detail = ref["cost_breakdown"][y]["diagnostics_nominal_kCNY"]
            _same_amount(detail["af_fuel_delta"], weight * purchase_delta,
                         f"reference purchase in {year}", atol=1e-4)
        totals = {f: fsum(config.PERIOD_WEIGHTS[y] * annual[y][f] for y in annual)
                  for f in ("bio", "wst")}
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"Missing or invalid S1 verification field: {exc}") from exc
    return dict(s1_result_sha256=hashlib.sha256(raw).hexdigest(), mode=mode,
                target_ktce=totals, annual_target_ktce=annual, mean_road_km=distances,
                delivered_CNY_per_tce=prices, zero_reference=zero)


def apply_utilization_tilt(data, config):
    """Shift output toward larger lines without changing provincial production."""
    plants = data["plants"]
    rates = data["baseyear_utilization"]
    changed = dict(rates)
    for _, group in plants.groupby("province"):
        ids = group["plant_id"].tolist()
        capacity = group["capacity"].to_numpy(dtype=float)
        u = np.array([rates[i] for i in ids], dtype=float)
        upper_by_line = data.get("baseyear_utilization_upper", {})
        maximum = np.array([upper_by_line.get(i, 1.0) for i in ids])
        if np.any(u > maximum + 1e-8):
            raise ValueError("Base-year calibration exceeds dated operating window")
        scores = np.select([capacity < 2000, capacity >= 4200],
                           [-BASEYEAR_TILT, BASEYEAR_TILT], default=0.0)
        if len(set(scores)) == 1:
            continue
        low, high = -2 * BASEYEAR_TILT, 2 * BASEYEAR_TILT
        target = capacity @ u
        floor = np.maximum(0, u - BASEYEAR_TILT)
        ceiling = np.minimum(maximum, u + BASEYEAR_TILT)
        for _ in range(60):
            offset = (low + high) / 2
            candidate = np.clip(u + scores + offset, floor, ceiling)
            if capacity @ candidate < target:
                low = offset
            else:
                high = offset
        if abs(capacity @ candidate - target) > 1e-7:
            raise ValueError("RCR tilt does not conserve provincial output")
        changed.update(zip(ids, map(float, candidate)))
    data["baseyear_utilization"] = changed
    data["baseyear_af_supply_ktce"] = build_baseyear_af_supply(
        plants, changed, data.get("af_share_bio_base_year", data["af_share_bio"]),
        data.get("af_share_wst_base_year", data["af_share_wst"]),
        data["af_alloc_bio"], data["af_alloc_wst"],
        plant_emission_factors=data["plant_emission_factors"],
        af_energy_caliber=config.AF_ENERGY_CALIBER,
    )
    data["_rcr_baseyear_tilt"] = BASEYEAR_TILT


def turnover_anchor_fingerprint(data, config):
    """Physical stock and starting dispatch shared by paired runs."""
    columns = ["plant_id", "province", "capacity", "commission_year", "latitude", "longitude"]
    roster = data["plants"][columns].sort_values("plant_id")
    inputs = (roster, config.T_LIST, data["baseyear_utilization"],
              data["baseyear_af_supply_ktce"], config.CAPACITY_T_DAY_TO_KT_YR)
    if data.get("af_delivery_settings"):
        inputs += (data["af_delivery_settings"], data["af_freight_central_sha256"])
    if data.get("line_availability"):
        inputs += (data["line_availability"],)
    if "af_eoy_eligible_ids" in data:
        inputs += ("af_2025_year_end_handoff_v1", tuple(sorted(data["af_eoy_eligible_ids"])),
                   data["af_eoy_allocation_sha256"])
    if data.get("af_release_policy") == CELL_MATCH:
        inputs += (CELL_MATCH, data["af_cells_sha256"])
    if data.get("af_release_policy") == "limited_v1":
        inputs += ("limited_v1", data["af_release_central_sha256"])
        fraction = data.get("af_release_retained_mass_fraction", 1.0)
        if fraction != 1.0:
            inputs += ("multi_receiver_release_mass", fraction)
    if data.get("af_source_pool"):
        inputs += (data["af_source_pool"],)
    return fingerprint(inputs)


def apply_af_access_input(data, access_csv, trajectory_json, config):
    from src_v5.data_loader_v5 import build_af_access_shares, load_corrected_af_access, read_af_eoy_shares

    if access_csv and trajectory_json:
        raise ValueError("Specify either an alternate static AF map or a redistribution trajectory")
    if data.get("af_release_policy") == CELL_MATCH:
        # The compiled cell archive covers distances through 75 km. A filename
        # outside that range would silently truncate the graph in networks().
        path = Path(access_csv).resolve() if access_csv else None
        if (not path or path.parent != Path(config.FLEET_REVISION_DIR).resolve()
                or path.name not in {"af_access_eoy_grid5km_50_50.csv", "af_access_eoy_grid5km_75_30.csv"}):
            raise ValueError("Use the active fleet's compiled 5 km cell map (50/50 or 75/30)")
    plants = data["plants"].set_index("plant_id")
    ids = set(plants.index)
    if access_csv:
        if "af_eoy_eligible_ids" in data:
            bio, waste = read_af_eoy_shares(access_csv, data["plants"], data["af_eoy_eligible_ids"])
            if data.get("af_release_policy") in ("limited_v1", CELL_MATCH):
                access_path = Path(access_csv).resolve()
                group_file = access_path.with_name(access_path.name.replace("af_access_eoy_", "af_release_groups_")).with_suffix(".json")
                if group_file.parent != Path(config.FLEET_REVISION_DIR).resolve():
                    raise ValueError("Limited release requires matching coverage groups from the active fleet")
                data["af_release_group_file"] = group_file.name
                data["af_release_group_sha256"] = sha256(group_file)
                if data.get("af_delivery_settings"):
                    from src_v5.model.af_freight import register_geometry
                    register_geometry(data, group_file)
        else:
            frame = load_corrected_af_access(access_csv).set_index("plant_id")
            if (set(frame.index) != ids or not frame.index.is_unique
                    or not frame["province"].eq(plants["province"]).all()):
                raise ValueError("Alternate AF map does not match the model roster")
            raw = frame[["bio_ktce", "msw_ktce"]]
            if not np.isfinite(raw).all().all() or (raw < 0).any().any():
                raise ValueError("Alternate AF weights must be finite and nonnegative")
            bio, waste = build_af_access_shares(data["plants"], frame.reset_index())
        data.setdefault("af_share_bio_base_year", data["af_share_bio"])
        data.setdefault("af_share_wst_base_year", data["af_share_wst"])
        data["af_share_bio"], data["af_share_wst"] = bio, waste
        if data.get("af_release_policy") == CELL_MATCH:
            geometry = path.stem.removeprefix("af_access_eoy_")
            data["af_delivery_settings"] = dict(data["af_delivery_settings"], future_geometry=geometry)
            data["af_eoy_allocation_sha256"] = sha256(path)
            data["_af_plant_access_mode"] = "real_year_end_access"
        else:
            data["_af_plant_access_mode"] = "alternate_static_map"
        return
    payload = json.loads(Path(trajectory_json).read_text())
    if payload["anchor_sha256"] != turnover_anchor_fingerprint(data, config):
        raise ValueError("Redistribution trajectory has a different fleet or anchor")
    years = set(config.T_LIST[1:])
    trajectory = {}
    totals = {}
    eligible = set(data.get("af_eoy_eligible_ids", ids))
    for y, i, bio, waste in payload["shares"]:
        if y not in years or i not in ids or (y, i) in trajectory:
            raise ValueError(f"Invalid redistribution year/plant pair: {(y, i)}")
        if not np.isfinite([bio, waste]).all() or min(bio, waste) < 0 or (i not in eligible and max(bio, waste) > 0):
            raise ValueError("Invalid redistribution weights or positive allocation to an annual-only line")
        trajectory[y, i] = (bio, waste)
        sums = totals.setdefault((y, plants.at[i, "province"]), [0.0, 0.0])
        sums[0] += bio
        sums[1] += waste
    if len(trajectory) != len(years) * len(ids) or any(max(pair) > 1 + 1e-8 for pair in totals.values()):
        raise ValueError("Incomplete or nonconserving redistribution trajectory")
    data["af_shares_by_year"] = trajectory
    data["_rcr_redistribution_source_sha256"] = payload["source_sha256"]
    data["_af_plant_access_mode"] = "fixed_fleet_redistribution"


def interchangeable_groups(data, config):
    """Group only physically identical, model-equivalent kiln slots."""
    from collections import defaultdict
    import pandas as pd

    plants = data["plants"].set_index("plant_id")
    site_names = pd.read_excel(config.DATA_INPUT / "plants" / "plant_data.xlsx",
                               usecols=["id", "name"]).set_index("id")["name"]
    site_names = site_names[~site_names.index.duplicated(keep=False)]
    eligible = set(data.get("af_eoy_eligible_ids", plants.index))
    delivery = defaultdict(list)
    # Provincial routes start at a common province node. The province below
    # then identifies market access, and there are no kiln-specific arcs.
    for (i, market), length in (data.get("demand_arcs") or {}).items():
        delivery[i].append((market, length))
    groups = defaultdict(list)
    for i, row in plants.iterrows():
        name = site_names.get(i)
        if (pd.isna(name) or not str(name).strip()
                or pd.isna(row["latitude"]) or pd.isna(row["longitude"])):
            groups[("unverified_site", i)].append(i)
            continue
        signature = (
            name, row["province"], row["capacity"], row["commission_year"],
            row["latitude"], row["longitude"], i in eligible,
            fingerprint(data.get("line_availability", {}).get(i)),
            data["baseyear_utilization"][i], data["baseyear_af_supply_ktce"][i],
            tuple(sorted(data["plant_emission_factors"][i].items())),
            data.get("af_share_bio_base_year", data["af_share_bio"])[i],
            data.get("af_share_wst_base_year", data["af_share_wst"])[i],
            data["af_share_bio"][i], data["af_share_wst"][i],
            tuple(sorted(delivery[i])), tuple(sorted(data["plant_storage"].get(i, []))),
            fingerprint(config.INITIAL_CCS_PROJECTS.get(i)),
        )
        groups[signature].append(i)
    candidates = [tuple(group) for group in groups.values()]
    if data.get("af_release_policy") != CELL_MATCH:
        return candidates

    # S1 and S4 use the same definition of physical interchangeability. Verify
    # exact cell IDs and road distances on the full compiled graph, including
    # arcs beyond the current radius. Identical coordinates alone do not suffice.
    by_province = defaultdict(list)
    verified = []
    for group in candidates:
        if len(group) == 1:
            verified.append(group)
        else:
            by_province[plants.at[group[0], "province"]].append(group)
    if not by_province:
        return verified
    path = Path(config.FLEET_REVISION_DIR) / "af_cells.npz"
    if sha256(path) != data["af_cells_sha256"]:
        raise ValueError("Cannot certify identity groups with a different cell graph")
    with np.load(path, allow_pickle=False) as arrays:
        for p, local in by_province.items():
            cells, kilns, km = (arrays[p + "_" + field] for field in ("cell", "kiln", "km"))
            for group in local:
                classes = defaultdict(list)
                for i in group:
                    mask = kilns == i
                    classes[cells[mask].tobytes(), km[mask].tobytes()].append(i)
                verified.extend(tuple(members) for members in classes.values())
    return verified
