"""Post-solve checks on physical, financial and fleet accounts.

Operates only on a solved in-memory model. The original fossil/process fields
stay intact for consumers of historical JSON. New explicit fields distinguish
physical capture, retained fossil/process CO2 and qualified biomass credit.
"""
from collections import Counter, defaultdict
from math import fsum, isclose, isfinite

from .utilities import utility_intensity

EXIT_TYPES = ("baseyear_unavailable", "recorded_unavailable", "post_renewal",
              "expired_unrenewed", "at_lifetime", "optimized_early")


def _check(label, actual, expected, *, atol=1e-4):
    if not isfinite(actual) or not isclose(actual, expected, rel_tol=1.e-8, abs_tol=atol):
        raise ValueError(f"{label} mismatch: {actual} vs {expected}")


def exit_category(year, base, deadline, expiry, renewed):
    """Classify an observed 1→0 transition, with verified availability first."""
    if deadline is not None and deadline <= year:
        return "baseyear_unavailable" if deadline <= base else "recorded_unavailable"
    if renewed:
        return "post_renewal"
    if expiry < year:
        return "expired_unrenewed"
    return "at_lifetime" if expiry == year else "optimized_early"


def _fleet_and_investment(builder, results):
    years = builder.years
    base = years[0]
    deadlines = {int(i): int(event["confirmed_unavailable_by"][:4])
                 for i, event in results["line_availability"].items()}
    opening = [i for i in builder.I if deadlines.get(i, base + 1) > base]
    inherit = builder.inherit_af_design
    exits = {y: {key: {"lines": 0, "capacity_ktpa": 0.} for key in EXIT_TYPES} for y in years}
    checks = {key: {"max_deficit": 0., "max_surplus": 0., "sum_surplus": 0., "excess_count": 0}
              for key in ("af_ktce_per_year", "ccs_kt_per_year")}
    for i, p in results["plants"].items():
        p["exit_category"] = dict.fromkeys(years)
        renewed = False
        for t, y in enumerate(years):
            prior = years[t - 1] if t else base
            closed = p["y"][prior] - p["y"][y]
            _check(f"close {i}/{y}", p["close"][y], closed)
            if closed < 0 or (t and deadlines.get(i, y+1) <= y and p["y"][y]):
                raise ValueError(f"Invalid availability {i}/{y}")
            if closed:
                key = exit_category(y, base, deadlines.get(i), builder.expiry_year[i], renewed)
                p["exit_category"][y] = key
                exits[y][key]["lines"] += 1
                exits[y][key]["capacity_ktpa"] += builder.cap[i]
            renewed = renewed or bool(p["r"][y])
            if not t:
                continue
            prior_af = 0. if t == 1 and not inherit else p["k_af_ktce"][prior]
            for key, addition, change in (
                ("af_ktce_per_year", p["af_add_ktce"][y], p["k_af_ktce"][y] - prior_af),
                ("ccs_kt_per_year", p["ccs_new_design"][y], p["k_ccs"][y] - p["k_ccs"][prior]),
            ):
                gap = addition - max(0., change)
                if not isfinite(gap) or gap < -1.e-4:
                    raise ValueError(f"Insufficient design addition {key} at {i}/{y}: {gap}")
                audit = checks[key]
                audit["max_deficit"] = max(audit["max_deficit"], -gap)
                audit["max_surplus"] = max(audit["max_surplus"], gap)
                audit["sum_surplus"] += max(gap, 0.)
                audit["excess_count"] += int(gap > 1.e-4)
    results["design_addition_audit"] = {
        "checks": checks, "all_minimal_within_1e_4": not any(v["excess_count"] for v in checks.values()),
        "note": "Lower bounds apply after calibration. Excess design spending needs review before cost comparisons.",
    }
    results["exit_accounting"] = {
        "annual_lines": len(builder.I), "annual_capacity_ktpa": fsum(builder.cap[i] for i in builder.I),
        "eoy_lines": len(opening), "eoy_capacity_ktpa": fsum(builder.cap[i] for i in opening),
        "by_transition_year": exits,
        "note": ("The first model transition includes base-year-only lines. Exclude baseyear_unavailable "
                 "when comparing to the opening year-end fleet. A closure exactly at lifetime is optional."),
    }


def _carbon(builder, results):
    eff = results["effective_config"]
    intensity = utility_intensity(eff["capture_utility_case"])
    retention = eff["eor_storage_retention"]
    budget_total = 0.
    for y, s in results["summary"].items():
        retained = defaultdict(float)
        for row in results["co2_flow_routes"][y]:
            retained[row["plant_id"]] += row["fossil_flow_kt"] * (retention if row["type"] == "EOR" else 1.)
        aggregate = defaultdict(float)
        for i, p in results["plants"].items():
            gross = p["co2_gross"][y]
            net = p["co2_net_commercial"][y]
            physical = p["captured_physical"][y]
            fossil = p["captured_commercial"][y]
            credit = p.get("biomass_dsa_credit_kt", {}).get(y, 0.)
            _check(f"commercial net {i}/{y}", net, gross - retained[i] - credit)
            for key, value in {
                "physical_captured_co2_kt": physical,
                "captured_fossil_process_kt": fossil,
                "captured_biogenic_co2_kt": physical - fossil,
                "credited_fossil_process_storage_kt": retained[i],
                "credited_storage_kt": retained[i] + credit,
                "net_direct_before_biomass_credit_kt": net + credit,
                "capture_utility_co2_kt": physical * intensity,
                "budget_co2_kt": net + physical * intensity,
            }.items():
                p.setdefault(key, {})[y] = value
                aggregate[key] += value
        _check(f"physical capture {y}", aggregate["physical_captured_co2_kt"], s["captured_co2_gross_kt"])
        _check(f"storage credit {y}", aggregate["credited_storage_kt"],
               s["gross_co2_kt"] - s["net_co2_commercial_kt"])
        for key, value in aggregate.items():
            if key in s:
                _check(f"{key} {y}", s[key], value)
            else:
                s[key] = value
        budget_total += results["period_weights_years"][y] * s["budget_co2_kt"]
    _check("cumulative emissions", budget_total, results["cumulative_budget"]["actual_kt_year"])


def _groups(results):
    """A partition check detects duplicated zero-valued terms as well."""
    calibers = results["cost_calibers"]
    components = results["cost_breakdown_total"]["components_discounted_kCNY"]
    groups = calibers["component_groups"]
    occurrences = Counter(name for names in groups.values() for name in names)
    if any(n != 1 for n in occurrences.values()) or set(components) - set(occurrences):
        raise ValueError("Objective components must occur in exactly one reported cost group")
    for group, names in groups.items():
        _check(f"Cost group {group}", calibers[group + "_kCNY"],
               fsum(components.get(k, 0.) for k in names), atol=.01)
    calibers["group_total_kCNY"] = fsum(calibers[g + "_kCNY"] for g in groups)
    calibers["closure_check_kCNY"] = calibers["group_total_kCNY"] - results["total_cost_kCNY"]
    # Some diagnostics deliberately replace the Gurobi objective. Report a gap
    # explicitly, so such runs cannot be read as reconciled main-objective costs.
    calibers["reconciled_to_solver"] = isclose(calibers["group_total_kCNY"],
        results["total_cost_kCNY"], rel_tol=1.e-8, abs_tol=.01)


def _physical_costs(builder, results):
    cfg = builder.config
    ccs = cfg.CCS_PARAMS
    series = cfg.CCS_COST_DECLINE_SCENARIOS[cfg.CCS_COST_DECLINE_CASE]
    full = results["include_full_fuel_cost_in_objective"]
    ledger = {}
    for y, c in results["cost_breakdown"].items():
        w = results["period_weights_years"][y]
        obj = c["components_nominal_kCNY"]
        diag = c["diagnostics_nominal_kCNY"]
        s = results["summary"][y]
        routes = results["co2_flow_routes"][y]
        factor = series[y] if builder.transport_storage_learning else 1.
        def offshore(row, key):
            return cfg.OFFSHORE_PARAMS.get(key, 1.) if row["is_offshore"] else 1.
        pipe = (ccs["pipeline_investment"] + ccs.get("pipeline_om", 0.)) * factor
        expected = {
            "transport": w * pipe * fsum(r["flow_kt"] * r["distance_km"] *
                offshore(r, "pipeline_cost_factor") for r in routes),
            "dsa_storage": w * ccs["dsa_cost"] * factor * fsum(
                r["flow_kt"] * offshore(r, "storage_cost_factor") for r in routes if r["type"] == "DSA"),
            "eor_storage": w * ccs["eor_storage_cost"] * factor *
                fsum(r["flow_kt"] for r in routes if r["type"] == "EOR"),
            "eor_revenue_credit": -w * ccs["eor_revenue"] *
                fsum(r["flow_kt"] for r in routes if r["type"] == "EOR"),
            "ccs_opex": diag["ccs_fixed_opex"] + diag["ccs_variable_opex"],
            "af_capex": cfg.AF_INVESTMENT_CNY_PER_TCE *
                fsum(p["af_add_ktce"][y] for p in results["plants"].values()),
            "af_opex": w * cfg.AF_OM_CNY_PER_TCE * s["total_af_supply_ktce"],
            "early_retirement": cfg.EARLY_RETIREMENT_REPLACEMENT_COST_CNY_PER_T_ANNUAL_CAPACITY *
                fsum(builder.cap[i] * (builder.expiry_year[i] - y) * p["close"][y]
                     for i, p in results["plants"].items() if p["exit_category"][y] == "optimized_early")
                / cfg.PLANT_LIFETIME_YEARS,
        }
        for name, value in expected.items():
            _check(f"{name} cost {y}", obj[name], value, atol=.1)
        price = cfg.COAL_PRICE_SCHEDULE.get(y, cfg.COAL_PRICE)
        coal = s["total_fuel_energy_ktce"] - s["total_af_supply_ktce"]
        shipment = results.get("af_freight_shipments", {}).get(y)
        if shipment:
            af_bill = fsum(shipment[f]["delivered_purchase_kCNY"] for f in ("bio", "wst"))
        else:
            af_bill = price * s["total_af_supply_ktce"] + diag["af_fuel_delta"] / w
        paid = w * (price * coal + af_bill)
        accounted = obj["fuel"] + obj["dispatch_fuel"] + obj.get("af_freight_delta", 0.)
        omitted = 0. if full else diag["fuel_baseline_coal"]
        if builder.af_energy_caliber == "plant_heat_demand":
            _check(f"Physical fuel bill {y}", paid, accounted + omitted, atol=.1)
        ledger[y] = {
            "period_weight_years": w, "discount_factor": c["discount_factor"],
            "coal_ktce_per_year": coal, "coal_price_CNY_per_tce": price,
            "coal_bill_kCNY_per_year": price * coal, "af_delivered_bill_kCNY_per_year": af_bill,
            "fuel_purchases_kCNY": paid, "fuel_in_objective_kCNY": accounted,
            "excluded_baseline_coal_kCNY": omitted, "fuel_gap_kCNY": paid - accounted - omitted,
            "af_bill_from_shipments": bool(shipment),
            "transport_storage_cost_factor": factor,
        }
    results["cost_ledger"] = {
        "periods": ledger,
        "discounted_kCNY": {key.removesuffix("_kCNY"): fsum(row[key] * row["discount_factor"]
                            for row in ledger.values()) for key in (
            "fuel_purchases_kCNY", "fuel_in_objective_kCNY", "excluded_baseline_coal_kCNY", "fuel_gap_kCNY")},
        "note": ("Annual purchases use actual kiln heat and delivered prices. Period totals include "
                 "time weights, discounted totals also include the discount factor. AF freight deviation "
                 "is already in delivered fuel purchases. Policy carbon payments follow the objective flag. "
                 "External EE, ARM and clinker-ratio expenditures remain indicative only."),
    }


def finalize_accounting(builder, results):
    """Append audited results without changing any variable, constraint or input."""
    data = builder.data
    results["accounting_version"] = "v5_physical_credit_cost_v1"
    results["effective_config"].update({
        "review_base_sha256": data.get("review_base_sha256"),
        "review_settings": data.get("review_settings"),
        "af_s1_match": data.get("af_s1_match"),
    })
    # Embed the solved cohort. A later rebuild or regional test must not join to
    # a different national master by coincidentally matching integer plant IDs.
    cols = [k for k in ("plant_id", "capacity", "province", "city", "longitude", "latitude",
                         "commission_year") if k in builder.plants.columns]
    meta = builder.plants[cols].astype(object)
    results["plant_metadata"] = meta.where(meta.notna(), None).to_dict("records")
    _fleet_and_investment(builder, results)
    _carbon(builder, results)
    _groups(results)
    _physical_costs(builder, results)
