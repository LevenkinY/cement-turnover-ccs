r"""Evaluate the paired RCR experiments on the unpooled S1 grid.

Run from the repository root with the same CEMENT_FLEET_REVISION_DIR as S1:

    .venv/bin/python -B v5/scenarios/rcr_mechanisms.py --s1 G.json --s4 N.json \
        --s5 G_on_N.json --self G_on_G.json --reverse N_on_G.json \
        --s4-self N_on_N.json --bridge B.json --province P.json --output DIR

Only S1, S4, S5 and a new output directory are required. Run separately for
annual, cumulative and free treatments. No optimization model is modified.
For a closed pilot, add --closed-region with the exact region passed to the pilot.
The LPs are *annual local upper bounds* conditional on the indicated kiln
choices. They exclude freight costs, the AF ramp, market and carbon constraints.
"""
import argparse
from copy import deepcopy
from dataclasses import dataclass
import gzip
import hashlib
from itertools import groupby
import json
import math
from pathlib import Path
import re
import sys

import numpy as np
import pandas as pd
import pyomo.environ as pe
from scipy.optimize import linprog
from scipy.sparse import coo_matrix

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "model"))
from src_v5 import config_v5, data_loader_v5, rcr_settings
from src_v5.counterfactual import extract_capacity_turnover_path, validate_reference_incumbent
from src_v5.model.af_freight import FuelFreight
from src_v5.model.af_matching import networks
from src_v5.model.final_builder import V4Model
from src_v5.provenance import fingerprint, model_code_fingerprint, sha256

FUELS = {"bio": "af_bio_ktce", "wst": "af_waste_ktce"}
ACCESS = {"s1": "real_year_end_access", "s5": "real_year_end_access",
          "self": "real_year_end_access", "s4": "national", "reverse": "national",
          "s4_self": "national", "bridge": "bridge", "province": "plant_only"}
FIXED = {"s5": "s4", "self": "s1", "reverse": "s1", "s4_self": "s4"}
ENERGY_TOL = 1e-4  # ktce per province, fuel and year, as in the arc audit


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_close(value, expected, label, atol=ENERGY_TOL):
    require(math.isfinite(value) and math.isfinite(expected)
            and math.isclose(value, expected, abs_tol=atol, rel_tol=1e-9),
            f"{label}: {value} vs {expected}")


@dataclass
class Flow:
    supply: np.ndarray
    src: np.ndarray
    dst: np.ndarray
    n_kilns: int

    @classmethod
    def compress(cls, net):
        """Merge only identical recipient sets, never approximate distances.

        For an unpriced flow, splitting each group's shipments proportionally
        to the source capacities reconstructs a feasible cell-level witness.
        """
        k = len(net.kilns)
        require(np.isfinite(net.capacity).all() and (net.capacity >= 0).all(),
                f"Invalid grid supply in {net.key}")
        if not len(net.capacity):
            return cls(np.empty(0), np.empty(0, int), np.empty(0, int), k)
        bits = np.zeros((len(net.capacity), (k+7)//8), dtype=np.uint8)
        np.bitwise_or.at(bits, (net.cell, net.kiln//8), (1 << (net.kiln % 8)).astype(np.uint8))
        keys, group = np.unique(bits, axis=0, return_inverse=True)
        supply = np.bincount(group.ravel(), weights=net.capacity)
        src, dst = np.nonzero(np.unpackbits(keys, axis=1, count=k, bitorder="little"))
        return cls(supply, src, dst, k)

    def joint(self, other):
        """Keep fuel-specific sources distinct. Only receiver limits are shared."""
        require(self.n_kilns == other.n_kilns, "Mismatched kiln counts")
        return Flow(np.r_[self.supply, other.supply],
                    np.r_[self.src, other.src + len(self.supply)],
                    np.r_[self.dst, other.dst], self.n_kilns)

    def coverage(self, active, baseline):
        def mask(open_kilns):
            return np.bincount(self.src[open_kilns[self.dst]], minlength=len(self.supply)) > 0
        a, b = mask(active), mask(baseline)
        return {"reachable": self.supply[a].sum(), "common": self.supply[a & b].sum(),
                "lost": self.supply[~a & b].sum(), "gained": self.supply[a & ~b].sum()}

    def maximum(self, limit):
        """Continuous max flow in ktce without integer scaling or rounding."""
        require(len(limit) == self.n_kilns and np.isfinite(limit).all()
                and (limit >= -ENERGY_TOL).all(), "Invalid receiver ceiling")
        used = limit[self.dst] > 0
        if not used.any():
            return 0.
        sources, inv = np.unique(self.src[used], return_inverse=True)
        caps = np.r_[self.supply[sources], np.maximum(0., limit)]
        j = np.arange(used.sum())
        rows = np.r_[inv, self.dst[used] + len(sources)]
        a = coo_matrix((np.ones(2*len(j)), (rows, np.r_[j, j])),
                       shape=(len(caps), len(j))).tocsr()
        result = linprog(-np.ones(len(j)), A_ub=a, b_ub=caps, method="highs-ds",
                         options={"primal_feasibility_tolerance": 1e-9,
                                  "dual_feasibility_tolerance": 1e-9})
        require(result.success and np.isfinite(result.fun)
                and (a @ result.x <= caps + 1e-7).all(), f"Max flow failed: {result.message}")
        return float(-result.fun)


def capacity_overlap(cap, sites, active, reference):
    """One-sided and symmetric nameplate differences; co-located swaps cancel."""
    a, b = cap*active, cap*reference
    out = {"retained_ktpy": a.sum(), "s1_retained_ktpy": b.sum(),
           "retained_lines": active.sum(), "s1_only_lines": (~active & reference).sum(),
           "added_lines": (active & ~reference).sum(), "net_ktpy": a.sum()-b.sum()}
    for key, x, y in (("line", a, b),
                      ("site", np.bincount(sites, weights=a), np.bincount(sites, weights=b))):
        out.update({f"{key}_s1_only_ktpy": np.maximum(0, y-x).sum(),
                    f"{key}_added_ktpy": np.maximum(0, x-y).sum(),
                    f"{key}_symdiff_ktpy": abs(x-y).sum(),
                    f"{key}_intersection_ktpy": np.minimum(x, y).sum(),
                    f"{key}_union_ktpy": np.maximum(x, y).sum()})
    return out


def make_builder(data, config):
    """Recreate statutory eligibility only, with no path fixing and no AF variables."""
    b = V4Model(data, config)
    b.model = m = pe.ConcreteModel()
    m.I = pe.Set(initialize=b.I)
    m.T = pe.Set(initialize=b.T, ordered=True)
    m.y = pe.Var(m.I, m.T, within=pe.Binary)
    m.r = pe.Var(m.I, m.T, within=pe.Binary)
    m.u = pe.Var(m.I, m.T, within=pe.UnitInterval)
    m.close = pe.Var(m.I, m.T, within=pe.UnitInterval)
    b._production_constraints(m)
    b.fuel_freight = FuelFreight(b)
    return b


def physical_tables(b, runs):
    """Stream one province at a time. All results are evaluated on the same graph."""
    points = b.data["plants"].set_index("plant_id")
    rows = []
    for p, graphs in groupby(networks(b, ()), lambda n: n.key[0]):
        blocks = {n.key[1:]: (n.kilns, Flow.compress(n)) for n in graphs}
        ids = blocks["bio", 1][0]
        coords = points.loc[ids, ["latitude", "longitude"]].to_numpy()
        require(np.isfinite(coords).all(), f"Missing co-location coordinates: {p}")
        sites = np.unique(coords, axis=0, return_inverse=True)[1].ravel()
        cap = np.array([b.cap[i] for i in ids])
        design_heat = cap * np.array([b.plant_heat_intensity[i] for i in ids])
        for t in b.T[1:]:
            year, y = b.years[t], str(b.years[t])
            require(all(np.array_equal(ids, blocks[f, t][0]) for f in FUELS),
                    f"Grid recipients do not match for {p}/{y}")
            flows = {f: blocks[f, t][1] for f in FUELS}
            joint = flows["bio"].joint(flows["wst"])
            heat = design_heat * (1 - b.ee_path[year])
            theta = b.technical_tsr_at(t)

            def read(label, field):
                plants = runs[label]["plants"]
                a = np.array([plants[str(i)][field][y] for i in ids], dtype=float)
                require(np.isfinite(a).all(), f"Invalid {label}/{p}/{y}/{field}")
                return a

            base = read("s1", "y") > .5
            renew = read("s1", "r") > .5
            for label in runs:
                active = read(label, "y") > .5
                u = read(label, "u")
                k = read(label, "k_af_ktce")
                r = read(label, "r") > .5
                use = {f: read(label, field) for f, field in FUELS.items()}
                total = use["bio"] + use["wst"]
                require((u >= -1e-6).all() and (u <= active + 1e-6).all()
                        and (k <= design_heat*theta*active + ENERGY_TOL).all()
                        and (total <= np.minimum(u*heat*theta, k) + ENERGY_TOL).all()
                        and (abs(read(label, "af_supply_ktce")-total) <= ENERGY_TOL).all(),
                        f"Inconsistent heat, equipment or fuel balance: {label}/{p}/{y}")
                row = dict(case=label, province=p, year=year,
                           weight=runs[label]["period_weights_years"][y],
                           renewal_events=r.sum(), changed_renewal_events=(r != renew).sum(),
                           heat_ktce=heat@u, equipment_ktce=k.sum(), use_ktce=total.sum(),
                           **capacity_overlap(cap, sites, active, base))
                real = ACCESS[label] in ("real_year_end_access", "bridge")
                for f, flow in flows.items():
                    name = f"{label}/{p}/{y}/{f}"
                    pool = float(b.data["af_alloc_"+f][p, year])
                    require(0 <= flow.supply.sum() <= pool+ENERGY_TOL,
                            f"Supply exceeds the provincial endowment: {name}")
                    amounts = flow.coverage(active, base)
                    q = use[f].sum()
                    fuel = "bio" if f == "bio" else "waste"
                    source = runs[label]["af_resource_utilization"][p][y]
                    if ACCESS[label] != "national":
                        check_close(source[fuel+"_pool_ktce"], pool, f"Endowment {name}")
                    check_close(source[fuel+"_used_ktce"], q, f"Consumption {name}")
                    if label == "province":
                        require(q <= pool + ENERGY_TOL, f"Exceeded provincial supply: {name}")
                    served = flow.maximum(use[f])
                    missing = max(0., q-served)
                    if real:
                        require(missing <= ENERGY_TOL, f"Undeliverable real plan: {name}")
                        arc = runs[label]["af_matching_ledger"][f"{p}/{f}/{y}"]
                        check_close(arc["used_ktce"], q, f"Shipment balance {name}")
                        require(arc["max_violation_ktce"] <= ENERGY_TOL, f"Arc imbalance: {name}")
                    amounts.update(pool=pool, eligible=flow.supply.sum(), used=q,
                                   delivered=min(q, served), missing=missing)
                    row.update({f"{f}_{key}_ktce": val for key, val in amounts.items()})
                # y substitutes for u only for the first, nameplate ceiling.
                limits = {"full": heat*theta*active, "output": heat*theta*u,
                          "equipment": np.minimum(heat*theta*u, k)}
                previous = sum(row[f+"_reachable_ktce"] for f in FUELS)
                for key, limit in limits.items():
                    value = joint.maximum(limit)
                    require(value <= previous + ENERGY_TOL, f"Inverted flow bounds: {label}/{p}/{y}")
                    row[f"joint_{key}_ktce"] = previous = value
                row["missing_ktce"] = sum(row[f+"_missing_ktce"] for f in FUELS)
                require(total.sum()-row["missing_ktce"] <= previous+2*ENERGY_TOL,
                        f"Delivered fuel exceeds joint bound: {label}/{p}/{y}")
                for field in CARBON:
                    row[field] = read(label, field).sum()
                row["bio_avoided_fossil_kt"] = b.coal_ef*b.beta_bio*row["bio_used_ktce"]
                row["wst_avoided_fossil_kt"] = b.coal_ef*b.beta_rdf*row["wst_used_ktce"]
                row["fossil_fuel_co2_kt"] = read(label, "co2_fuel").sum()
                row["process_co2_kt"] = read(label, "co2_process").sum()
                row["net_direct_kt"] = read(label, "co2_net_commercial").sum()
                check_close(row["fossil_fuel_co2_kt"], row["heat_ktce"]*b.coal_ef
                            - row["bio_avoided_fossil_kt"] - row["wst_avoided_fossil_kt"],
                            f"Fossil displacement {label}/{p}/{y}", 1e-3)
                check_close(row["net_direct_kt"], row["process_co2_kt"] + row["fossil_fuel_co2_kt"]
                            - row["credited_storage_kt"], f"Direct emissions {label}/{p}/{y}", 1e-3)
                rows.append(row)
    return pd.DataFrame(rows)


CARBON = ("physical_captured_co2_kt", "captured_biogenic_co2_kt", "captured_fossil_process_kt",
          "biomass_dsa_credit_kt", "capture_utility_co2_kt", "budget_co2_kt",
          "net_direct_before_biomass_credit_kt", "credited_storage_kt")


def interval(low, high):
    """Reject incoherent bounds. Collapse only solver round-off inversions."""
    require(all(type(x) in (float, int) and math.isfinite(x) for x in (low, high))
            and low <= high + max(1e-5, abs(high)*1e-10),
            f"Inconsistent lower and upper bounds: {low}, {high}")
    return min(low, high), high


def domain_bounds(free, rival, own=None, *, same=False):
    """Bounds for two paths reoptimized in ONE environment; all money in kCNY.

    The free incumbent is feasible for its own path. Only the free lower bound
    can be used for the unrestricted optimum. Never use the other domain's cost.
    """
    low, high = interval(*free)
    rival = interval(*rival)
    if own is not None:
        own = interval(*own)
    home = interval(max(low, own[0]), min(high, own[1])) if own else (low, high)
    foreign = interval(max(low, rival[0]), rival[1])
    if same:
        home = foreign = interval(max(home[0], foreign[0]), min(home[1], foreign[1]))
    best = min(home[1], foreign[1])
    low, best = interval(low, best)
    signed = (0., 0.) if same else (foreign[0]-home[1], foreign[1]-home[0])
    return {"free": [low, best], "home_fixed": home, "foreign_fixed": foreign,
            "same_path": same, "self_fixed_available": own is not None,
            "path_comparison": ("identical" if same else "home_dominated" if signed[1] < -1e-5
                                else "foreign_dominated" if signed[0] > 1e-5 else "unresolved"),
            "foreign_minus_home": signed, "raw_incumbent_difference": rival[1]-high,
            "opportunity_cost": [max(0., foreign[0]-best), max(0., foreign[1]-low)]}


def loss_tables(bounds, same):
    out = {"G": domain_bounds(bounds["s1"], bounds["s5"], bounds.get("self"), same=same)}
    if "reverse" in bounds:
        out["N"] = domain_bounds(bounds["s4"], bounds["reverse"], bounds.get("s4_self"), same=same)
    # N ⊇ P ⊇ B only with identical fuel controls and marginal prices. Propagate
    # bounds solely in the direction licensed by feasible-set inclusion.
    chain = [label for label in ("s4", "province", "bridge") if label in bounds]
    pool = dict(bounds)
    if "N" in out:
        pool["s4"] = out["N"]["free"]
    elif "s4_self" in bounds:
        low, high = pool["s4"]
        left, right = bounds["s4_self"]
        interval(max(low, left), min(high, right))
        pool["s4"] = interval(low, min(high, right))
    nested = {k: interval(max(pool[j][0] for j in chain[:n+1]),
                          min(pool[j][1] for j in chain[n:])) for n, k in enumerate(chain)}
    out["nested_price_controlled"] = {
        f"{b}_minus_{a}": [max(0., nested[b][0]-nested[a][1]), nested[b][1]-nested[a][0]]
        for i, a in enumerate(chain) for b in chain[i+1:]}
    return out


def checked_bounds(r):
    validate_reference_incumbent(r)
    s = r["solver"]
    lo, hi = interval(s.get("objective_bound"), s["objective_value"])
    check_close(hi, r["total_cost_kCNY"], "Solver objective vs reported cost", 1e-3)
    check_close(hi, r["cost_breakdown_total"]["discounted_total_kCNY"], "Cost ledger", 1e-3)
    require(abs(r["total_slack_kt"]) <= 1e-5, "Positive carbon slack")
    require(r["effective_config"]["planning_mode"] == "joint"
            and not (r.get("near_optimal_identity") or {}).get("enabled")
            and (r.get("capacity_path_guard") or {}).get("status") not in {"FAIL", "failed"},
            "Unverified or altered optimization domain")
    return lo, hi


def validate_path(label, r, hashes, paths, years):
    fixed = r.get("capacity_path_counterfactual") or {}
    if label not in FIXED:
        require(not fixed.get("enabled"), f"{label} must be unrestricted")
        return
    source = FIXED[label]
    require(fixed.get("enabled") and not fixed.get("historical_market_replay")
            and fixed.get("source_sha256") == hashes[source]
            and set(fixed["fixed_variables"]) == {"y", "r"}
            and not fixed["bounded_variables"] and not fixed.get("dispatch_fixing")
            and fixed["fixed_years"] == list(years)
            and paths[label] == paths[source],
            f"{label}: not the full y/r path of {source} with free dispatch")


def validate_inputs(b, runs, reference):
    """Replay the two pre-solve input hashes, without overwriting builder data."""
    c = runs["s1"]["effective_config"]
    source = {k: v for k, v in b.data.items()
              if k not in {"model_input_sha256", "review_base_sha256", "market_input_provenance"}}
    for key in ("turnover_anchor_sha256", "model_code_sha256", "scenario_settings_sha256"):
        source[key] = c[key]
    require(fingerprint(source) == c["review_base_sha256"],
            "Rebuilt real inputs differ from the common pre-treatment fingerprint")
    source["review_base_sha256"] = c["review_base_sha256"]
    for label in ("s1", "s4", "province", "bridge"):
        if label not in runs:
            continue
        data = dict(source)
        cfg = runs[label]["effective_config"]
        if label != "s1":
            rcr_settings.apply_af_allocation(data, ACCESS[label], b.config)
            data["af_s1_match"] = reference
            require(fingerprint((c["scenario_settings_sha256"], ACCESS[label], reference))
                    == cfg["scenario_settings_sha256"], f"Wrong treatment fingerprint: {label}")
        for key in ("turnover_anchor_sha256", "scenario_settings_sha256"):
            data.pop(key)
        require(fingerprint(data) == cfg["model_input_sha256"], f"Input mismatch: {label}")


def validate_cases(b, runs, hashes):
    base = runs["s1"]["effective_config"]
    require(set(runs) == set(hashes) and {"s1", "s4", "s5"} <= set(runs) <= set(ACCESS),
            "Missing or unknown case")
    require(base["model_code_sha256"] == model_code_fingerprint()
            and base["af_release_policy"] == "cell_match_v1"
            and base["af_cells_sha256"] == b.data["af_cells_sha256"]
            and base["af_release_group_sha256"] == b.data["af_release_group_sha256"]
            and base["turnover_anchor_sha256"] == rcr_settings.turnover_anchor_fingerprint(b.data, b.config)
            and base["market_input_provenance"]["market_sha256"] == b.data["market_input_provenance"]["market_sha256"]
            and runs["s1"]["af_freight_accounting"]["geometry_sha256"] == b.data["af_freight_sha256"],
            "S1 does not match the installed code, roster, market, grid or radii")
    for t in b.T:
        year = b.years[t]
        check_close(base["af_technical_tsr_by_year"][str(year)], b.technical_tsr_at(t), "TSR", 1e-10)
    signatures = ("review_base_sha256", "model_input_sha256", "scenario_settings_sha256",
                  "model_code_sha256", "turnover_anchor_sha256", "af_cells_sha256")
    allowed = {"model_input_sha256", "scenario_settings_sha256", "af_source_pool", "af_s1_match"}
    bounds, paths = {}, {}
    reference = runs["s4"]["effective_config"]["af_s1_match"]
    require(reference["mode"] in ("annual", "cumulative", "free")
            and reference["s1_result_sha256"] == hashes["s1"], "Wrong S1 price or quantity source")
    for label, r in runs.items():
        bounds[label] = checked_bounds(r)
        c, freight = r["effective_config"], r["af_freight_accounting"]
        require(all(re.fullmatch("[a-f0-9]{64}", c.get(k) or "") for k in signatures),
                f"Missing version fingerprint: {label}")
        peer = runs["s4"]["effective_config"] if ACCESS[label] == "national" else base
        skip = allowed if label in ("bridge", "province") else set()
        for other, exempt in ((peer, skip), (base, allowed)):
            diff = [key for key in (c.keys() | other.keys()) - exempt if c.get(key) != other.get(key)]
            require(not diff, f"Uncontrolled configuration differences in {label}: {diff}")
        require(r["period_weights_years"] == {str(y): b.period_weight[y] for y in b.years}
                and r["model_assumptions"]["af_plant_access_mode"] == ACCESS[label]
                and freight["geometry_sha256"] == b.data["af_freight_sha256"],
                f"Time, access or geometry mismatch: {label}")
        want_match = None if ACCESS[label] == "real_year_end_access" else reference
        require(c.get("af_s1_match") == freight.get("match") == want_match,
                f"Fuel contracts do not match: {label}")
        pricing = "S1_national_mean_by_year_and_fuel" if want_match else "physical_haul"
        require(freight.get("future_pricing") == pricing, f"Wrong marginal price: {label}")
        allocation = {"national": "national_shared", "plant_only": "provincial_shared"}
        require(freight["allocation"] == allocation.get(ACCESS[label], "cell_match_v1"),
                f"Unrecognized resource pool: {label}")
        path = extract_capacity_turnover_path(r, b.I, b.years, include_utilization=True)
        paths[label] = {k: v for k, v in path.items() if k[0] != "u"}
    for label, r in runs.items():
        validate_path(label, r, hashes, paths, b.years)
    validate_inputs(b, runs, reference)
    return loss_tables(bounds, paths["s1"] == paths["s4"])


def check_contract(annual, runs, config):
    """Recompute fuel totals, target timing and matched bills from kiln usage."""
    ref = runs["s4"]["effective_config"]["af_s1_match"]
    quantities = annual.set_index(["case", "year"])
    for f in FUELS:
        yearly = []
        for year in config.T_LIST[1:]:
            y = str(year)
            field = f+"_used_ktce"
            q = quantities.at[("s1", year), field]
            if q <= 1e-8:
                q = 0.
            check_close(ref["annual_target_ktce"][y][f], q, f"S1 quantity {y}/{f}", 1e-7)
            yearly.append(config.PERIOD_WEIGHTS[year]*q)
            item = runs["s1"]["af_freight_shipments"][y][f]
            price = (item["delivered_purchase_kCNY"]/q if q else
                     config.COAL_PRICE_SCHEDULE[year]*runs["s1"]["af_freight_accounting"]["future_price_ratio"][f])
            require(ref["zero_reference"][y][f] is bool(q == 0.), f"S1 zero flag {y}/{f}")
            check_close(ref["delivered_CNY_per_tce"][y][f], price, f"S1 price {y}/{f}", 1e-5)
            for label, r in runs.items():
                q2 = quantities.at[(label, year), field]
                item = r["af_freight_shipments"][y][f]
                mass = r["af_freight_accounting"]["tonnes_per_tce"][f]
                check_close(item["delivered_mass_kt"], q2*mass, f"Mass {label}/{y}/{f}")
                if ACCESS[label] != "real_year_end_access":
                    check_close(item["delivered_purchase_kCNY"], q2*price, f"Bill {label}/{y}/{f}", 1e-3)
                    if ref["mode"] == "annual":
                        check_close(q2, q, f"Annual match {label}/{y}/{f}")
        target = math.fsum(yearly)
        check_close(ref["target_ktce"][f], target, f"S1 weighted {f}")
        if ref["mode"] != "free":
            for label, frame in annual.groupby("case"):
                if ACCESS[label] != "real_year_end_access":
                    check_close(frame[field] @ frame.weight, target, f"Weighted match {label}/{f}", 1e-3)


def summarize(local, runs, b):
    annual = local.drop(columns="province").groupby(["case", "year", "weight"], as_index=False).sum()
    for idx, rec in annual.iterrows():
        label, year = rec["case"], str(rec["year"])
        r = runs[label]
        summary = r["summary"][year]
        check_close(summary["clinker_balance_gap_kt"], 0., f"Clinker {label}/{year}", 1e-3)
        check_close(summary["total_af_supply_ktce"], rec["use_ktce"], f"AF {label}/{year}")
        check_close(summary["total_fuel_energy_ktce"], rec["heat_ktce"], f"Heat {label}/{year}")
        for field in CARBON:
            check_close(rec[field], summary[field], f"{label}/{year}/{field}", 1e-3)
        check_close(rec["physical_captured_co2_kt"],
                    rec["captured_biogenic_co2_kt"]+rec["captured_fossil_process_kt"],
                    f"Physical capture {label}/{year}", 1e-3)
        check_close(rec["net_direct_kt"], rec["net_direct_before_biomass_credit_kt"]-rec["biomass_dsa_credit_kt"],
                    f"DSA credit {label}/{year}", 1e-3)
        check_close(rec["net_direct_kt"], summary["net_co2_kt"], f"Direct {label}/{year}", 1e-3)
        check_close(rec["budget_co2_kt"], rec["net_direct_kt"]+rec["capture_utility_co2_kt"],
                    f"Capture utilities {label}/{year}", 1e-3)
        for f in FUELS:
            item = r["af_freight_shipments"][year][f]
            if ACCESS[label] == "national":
                fuel = "bio" if f == "bio" else "waste"
                ledger = r["af_national_resource_utilization"][year]
                limit = math.fsum(v for (p, y), v in b.data["af_alloc_"+f].items() if y == int(year))
                check_close(ledger[fuel+"_pool_ktce"], limit, f"National supply {label}/{year}/{f}")
                check_close(ledger[fuel+"_used_ktce"], rec[f+"_used_ktce"], f"National use {label}/{year}/{f}")
                require(rec[f+"_used_ktce"] <= limit+ENERGY_TOL, f"Exceeded national supply {label}/{year}/{f}")
            discount = (1+r["effective_config"]["discount_rate"])**(int(year)-b.years[0])
            annual.at[idx, f+"_purchase_pv_kCNY"] = item["delivered_purchase_kCNY"]/discount
    check_contract(annual, runs, b.config)
    totals = annual.drop(columns=["year", "weight"]).copy()
    for k in totals.columns:
        if k != "case" and not k.endswith("_events"):
            totals[k] = totals[k]*annual.weight
    totals = totals.groupby("case", as_index=False).sum()
    for frame in (local, annual, totals):
        for unit in ("line", "site"):
            frame[unit+"_jaccard"] = frame[unit+"_intersection_ktpy"]/frame[unit+"_union_ktpy"].replace(0, np.nan)
        frame["equipment_utilization"] = frame["use_ktce"]/frame["equipment_ktce"].replace(0, np.nan)
        frame["tsr"] = frame["use_ktce"]/frame["heat_ktce"].replace(0, np.nan)
        frame["undeliverable_share"] = frame["missing_ktce"]/frame["use_ktce"].replace(0, np.nan)
    totals.rename(columns={k: k.replace("_ktpy", "_ktpy_years").replace("_lines", "_line_years")
                           for k in totals}, inplace=True)
    return annual, totals


def replanning(annual, totals):
    """A signed accounting identity; S5 can use less than physically deliverable."""
    out = []
    periods = list(annual.groupby("year")) + [("weighted_total", totals)]
    for year, frame in periods:
        a, n, g = (frame.set_index("case").loc[k] for k in ("s1", "s4", "s5"))
        for f in (*FUELS, "both"):
            use = "use_ktce" if f == "both" else f+"_used_ktce"
            gap = "missing_ktce" if f == "both" else f+"_missing_ktce"
            delivered = n[use]-n[gap]
            out.append(dict(year=year, fuel=f, s1_ktce=a[use], planned_s4_ktce=n[use],
                            max_original_delivery_ktce=delivered, planned_gap_ktce=n[gap],
                            reoptimized_s5_ktce=g[use], s5_minus_deliverable_ktce=g[use]-delivered,
                            s4_minus_s5_ktce=n[use]-g[use], s1_minus_s5_ktce=a[use]-g[use]))
    return pd.DataFrame(out)


def rebuild(r, region=None):
    """Reload the real-resource inputs, before all counterfactual pooling."""
    from src_v5.revision_controls import apply_review_controls
    c = r["effective_config"]
    if region:
        from rcr_closed_pilot import prep
        # The alternate map is roster-wide. Validate it before the pilot drops
        # out-of-region plants, as in rcr_closed_pilot.prep.
        geometry = c["af_delivery_settings"]["future_geometry"]
        require(geometry in {"grid5km_50_50", "grid5km_75_30"}, "Unsupported pilot geometry")
        access = (Path(config_v5.config.FLEET_REVISION_DIR) / f"af_access_eoy_{geometry}.csv"
                  if geometry == "grid5km_75_30" else None)
        data, config = prep(region, access)
    else:
        config = deepcopy(config_v5.config)
        data = data_loader_v5.load_all(provincial_cement_market=True)
    config.CARBON_BUDGET_CASE, config.DEMAND_SCENARIO = c["carbon_budget_case"], c["demand_scenario"]
    if c["af_release_group_sha256"] != data["af_release_group_sha256"]:
        files = Path(config.FLEET_REVISION_DIR).glob("af_release_groups_grid5km_*.json")
        candidates = [p for p in files if sha256(p) == c["af_release_group_sha256"]]
        require(len(candidates) == 1, "Cannot identify the configured geometry")
        p = candidates[0]
        path = p.with_name(p.stem.replace("af_release_groups_", "af_access_eoy_")+".csv")
        rcr_settings.apply_af_access_input(data, path, None, config)
    if (r.get("scenario_adjustments") or {}).get("_rcr_baseyear_tilt"):
        rcr_settings.apply_utilization_tilt(data, config)
    apply_review_controls(data, config, c["review_settings"])
    for key in ("biomass_dsa_credit", "ccs_reconnect_fraction"):
        if key in c["af_delivery_settings"]:
            data["af_delivery_settings"][key] = c["af_delivery_settings"][key]
    if c["seasonal_calendar"] != "none":
        data["_rcr_calendar"] = c["seasonal_calendar"]
        limits = rcr_settings.seasonal_capacity_limits(c["seasonal_calendar"], config.DAYS_PER_YEAR)
        provinces = set(data["plants"].province)
        data["seasonal_capacity_limits"] = {k: v for k, v in limits.items() if not region or k[0] in provinces}
    for key in ("ordered_exit", "high_load_settings"):
        if c.get(key):
            data[key] = c[key]
    if c["capacity_renewal_late_screen"]:
        data["_rcr_late_renewal"] = True
    if c["af_technical_tsr_by_year"][str(config.T_LIST[1])] != config.AF_TECHNICAL_TSR_CEILING:
        data["_rcr_af_ceiling"] = rcr_settings.AF_CEILING_SENSITIVITY
    return make_builder(data, config)


def analyze(paths, output, *, builder=None, region=None):
    """Load actual artifacts, verify every arm, then write only to a new directory."""
    output = Path(output)
    require(not output.exists(), f"Refusing to overwrite {output}")
    runs, hashes = {}, {}
    for k, path in paths.items():
        path = Path(path)
        raw = path.read_bytes()
        hashes[k] = hashlib.sha256(raw).hexdigest()
        runs[k] = json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)
        del raw
    b = rebuild(runs["s1"], region) if builder is None else builder
    costs = validate_cases(b, runs, hashes)
    local = physical_tables(b, runs)
    annual, totals = summarize(local, runs, b)
    cf = runs["s4"]["effective_config"]
    meta = {"result_sha256": hashes, "analysis_sha256": sha256(__file__),
            "market": cf["market_input_provenance"], "provinces": sorted(b.P),
            "review_base_sha256": cf["review_base_sha256"],
            "model_code_sha256": cf["model_code_sha256"], "match_mode": cf["af_s1_match"]["mode"],
            "cost_bounds_kCNY": costs,
            "notes": [
                "G: home=π1, foreign=π4. N: home=π4, foreign=π1. Bounds use only supplied solves.",
                "Opportunity compares the foreign path with the free optimum in that domain.",
                "If N reports home_dominated, improve S4 before interpreting its selected path.",
                "Spatial differences are relative to S1. A site means identical province and coordinates.",
                "Years after the baseline only. Totals use period weights, except renewal events.",
                "Jaccard and share columns are ratios of sums. Blank denotes a zero denominator.",
                "Coverage counts each source once, even when several retained kilns can reach it.",
                "Joint local flow limits in sequence: retained nameplate, output, installed AF equipment.",
                "These flow bounds relax intertemporal, market, price and emissions constraints.",
                "Missing is the unreachable part of the original kiln/fuel/year plan, before replanning.",
                "S5 minus deliverable is a signed change, not recovery of identifiable fuel parcels.",
                "Avoided fossil CO2 holds output and heat intensity fixed at the recorded values.",
                "Use and carbon describe the recorded plan; pooled plans need not be physically deliverable.",
                "PV columns are annual discounted purchase bills before period weighting in totals."]}
    payload = json.dumps(meta, ensure_ascii=False, indent=2, allow_nan=False)
    output.mkdir(parents=True)
    for name, df in (("province_year", local), ("annual", annual), ("totals", totals),
                     ("replanning", replanning(annual, totals))):
        df.to_csv(output/(name+".csv"), index=False, encoding="utf-8-sig")
    (output/"mechanisms.json").write_text(payload+"\n", encoding="utf-8")
    return meta


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ACCESS:
        parser.add_argument("--"+name.replace("_", "-"), type=Path, required=name in {"s1", "s4", "s5"})
    parser.add_argument("--closed-region", help="Same closed pilot region as rcr_closed_pilot.py")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    analyze({k: vars(args)[k] for k in ACCESS if vars(args)[k]}, args.output, region=args.closed_region)
