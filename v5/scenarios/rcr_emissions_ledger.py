"""Reconcile physical capture, direct credit, capture utilities and freight.

The utility cases below are conditional inventories for a given solution.
Only the one identified by capture_utility_case enters its budget. Freight
emissions are outside the budget. Missing factors and infeasible-to-observe
pool distances propagate to totals as nulls.
"""
import argparse
from collections import defaultdict
import json
from math import fsum, isclose, isfinite
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model"))

from src_v5.results.utilities import (
    ELECTRIC_STEAM_KWH_PER_T, GAS_INPUT_GJ_PER_T, GAS_KG_CO2_PER_GJ,
    HEAT_GJ_PER_T, POWER_KWH_PER_T, utility_intensity,
)

PRODUCT_TRUCK_KG_PER_T_KM = .12008


def _total(*values):
    return None if None in values else fsum(values)


def _freight(distance, factor):
    if distance is None:
        return None
    if distance < -1.e-5 or not isfinite(distance):
        raise ValueError("Invalid physical freight distance")
    if distance <= 0:
        return 0.
    return None if factor is None else distance * factor / 1000


def _check(year, label, measured, expected):
    if not isclose(measured, expected, abs_tol=1.e-4, rel_tol=1.e-8):
        raise ValueError(f"{label} ledger mismatch in {year}: {measured} vs {expected}")


def calculate(payload, *, water_kg_per_t_km=None, af_kg_per_t_km=None, factor_source=None):
    """Accept either in-memory results or loaded JSON. Distances are kt·km."""
    for factor in (water_kg_per_t_km, af_kg_per_t_km):
        if factor is not None and (not isfinite(factor) or factor < 0 or not (factor_source or "").strip()):
            raise ValueError("Supply nonnegative finite freight factors with a documented factor source")
    years = payload["summary"]
    weights = payload["period_weights_years"]
    config = payload["effective_config"]
    retention = float(config["eor_storage_retention"])
    case = config.get("capture_utility_case", "direct")
    road, water = defaultdict(list), defaultdict(list)
    provincial = "cement_equivalent_market" in payload
    if provincial:
        for row in payload["cement_equivalent_delivery_routes"]:
            y = str(row["year"])
            road[y].append(row["road_kt_km"])
            water[y].append(row["water_kt_km"])
    else:
        for row in payload["clinker_delivery_routes"]:
            road[str(row["year"])].append(row["flow_kt"] * row["distance_km"])
    freight = payload.get("af_freight_accounting", {})
    physical_distance = freight.get("future_distance") == "cell_to_kiln"
    annual = {}
    for y, summary in years.items():
        gross = summary["captured_co2_gross_kt"]
        routes = payload["co2_flow_routes"][y]
        if any(row["type"] not in ("EOR", "DSA") for row in routes):
            raise ValueError(f"Unknown storage type in {y}")
        _check(y, "Physical capture", fsum(row["flow_kt"] for row in routes), gross)
        fossil = fsum(row["fossil_flow_kt"] for row in routes)
        retained = fsum(row["fossil_flow_kt"] * (retention if row["type"] == "EOR" else 1)
                        for row in routes)
        for row in routes:
            credit = row.get("biomass_dsa_credit_kt", 0.)
            if credit < -1.e-5 or credit > (row.get("biomass_flow_kt", 0.) if row["type"] == "DSA" else 0.) + 1.e-5:
                raise ValueError(f"Ineligible biomass credit in {y}")
            if "rdf_biogenic_flow_kt" in row:
                _check(y, "Flue gas", row["flow_kt"],
                       row["fossil_flow_kt"] + row["biomass_flow_kt"] + row["rdf_biogenic_flow_kt"])
        biomass_credit = fsum(row.get("biomass_dsa_credit_kt", 0.) for row in routes)
        _check(y, "Biomass storage", biomass_credit, summary.get("biomass_dsa_credit_kt", 0.))
        credited = retained + biomass_credit
        direct = summary["gross_co2_kt"]
        net = summary["net_co2_commercial_kt"]
        _check(y, "Credited capture", direct - net, credited)
        budget = net + gross * utility_intensity(case)
        _check(y, "Budget", budget, summary.get("budget_co2_kt", budget))
        road_km, water_km = fsum(road[str(y)]), fsum(water[str(y)])
        truck = _freight(road_km, PRODUCT_TRUCK_KG_PER_T_KM)
        ship = _freight(water_km, water_kg_per_t_km)
        annual[y] = result = {
            "physical_capture_kt": gross,
            "captured_fossil_process_kt": fossil,
            "captured_biogenic_co2_kt": gross - fossil,
            "captured_biomass_kt": summary.get("captured_biomass_kt"),
            "captured_rdf_biogenic_kt": summary.get("captured_rdf_biogenic_kt"),
            "biomass_dsa_stored_kt": summary.get("biomass_dsa_stored_kt"),
            "credited_storage_kt": credited,
            "credited_fossil_process_storage_kt": retained,
            "credited_biomass_dsa_kt": biomass_credit,
            "net_direct_before_biomass_credit_kt": net + biomass_credit,
            "direct_before_capture_kt": direct,
            "net_direct_commercial_kt": net,
            "budget_co2_kt": budget,
            "capture_and_conditioning_twh": POWER_KWH_PER_T * gross / 1e6,
            "reboiler_heat_pj": HEAT_GJ_PER_T * gross / 1000,
            "gas_boiler_input_pj": GAS_INPUT_GJ_PER_T * gross / 1000,
            "gas_boiler_combustion_co2_kt": GAS_INPUT_GJ_PER_T * GAS_KG_CO2_PER_GJ * gross / 1000,
            "electric_steam_twh": ELECTRIC_STEAM_KWH_PER_T * gross / 1e6,
            "product_road_kt_km": road_km, "product_water_kt_km": water_km,
            "product_road_freight_co2_kt": truck, "product_water_freight_co2_kt": ship,
            "product_freight_co2_kt": _total(truck, ship),
        }
        for kind, name in (("historic_gas", "historic_grid_gas"), ("clean_gas", "clean_grid_gas"),
                           ("clean_electric", "clean_grid_electric")):
            term = gross * utility_intensity(kind)
            result[f"{name}_utility_co2_kt"] = term
            result[f"{name}_net_plus_utility_co2_kt"] = net + term
        for fuel in ("bio", "wst"):
            shipment = payload.get("af_freight_shipments", {}).get(y, {}).get(fuel, {})
            distance = shipment.get("road_kt_km")
            # Historical pools often saved an imputed pricing distance under
            # road_kt_km. These are never physical tonne-kilometres.
            if int(y) > min(map(int, years)) and not physical_distance:
                distance = None
            result[f"af_{fuel}_road_kt_km"] = distance
            result[f"af_{fuel}_freight_co2_kt"] = _freight(distance, af_kg_per_t_km)
        result["af_freight_co2_kt"] = _total(result["af_bio_freight_co2_kt"],
                                             result["af_wst_freight_co2_kt"])
        result["product_and_af_freight_co2_kt"] = _total(result["af_freight_co2_kt"],
                                                        result["product_freight_co2_kt"])
    if not annual or any(not isfinite(weights[y]) or weights[y] <= 0 for y in annual):
        raise ValueError("Missing years or invalid integration weights")
    cumulative = {
        k: (None if any(row[k] is None for row in annual.values())
            else fsum(row[k] * weights[y] for y, row in annual.items()))
        for k in next(iter(annual.values()))
    }
    if "actual_kt_year" in payload.get("cumulative_budget", {}):
        _check("cumulative", "Budget", cumulative["budget_co2_kt"],
               payload["cumulative_budget"]["actual_kt_year"])
    return {"annual": annual, "cumulative": cumulative,
            "capture_utility_case": case,
            "freight_factors_kg_per_t_km": {"product_road_proxy": PRODUCT_TRUCK_KG_PER_T_KM,
                "water": water_kg_per_t_km, "af_road": af_kg_per_t_km, "supplement_source": factor_source},
            "boundary": ("Net direct excludes capture utilities. The budget includes only the selected "
                         "utility case. Freight is diagnostic. Null denotes unidentified physical "
                         "distance or missing emissions factors. Uniform-price real deliveries may "
                         "represent one of multiple optimal routings. No lifecycle removal is inferred.")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--water-kg-per-t-km", type=float)
    parser.add_argument("--af-kg-per-t-km", type=float)
    parser.add_argument("--factor-source")
    args = parser.parse_args()
    data = calculate(json.loads(args.result.read_text()), water_kg_per_t_km=args.water_kg_per_t_km,
                     af_kg_per_t_km=args.af_kg_per_t_km, factor_source=args.factor_source)
    args.output.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
