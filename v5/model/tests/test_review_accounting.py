"""Regression checks for the physical ledgers, unrelated to the archived V4 solutions."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scenarios"))

from rcr_emissions_ledger import calculate
from src_v5.results.accounting import _fleet_and_investment, _groups, exit_category
from src_v5.results.extract import (
    costs, emission_contribution, national_frontend_ccs_bridge, plant_emission_balance,
)
from src_v5.results.utilities import utility_intensity


@pytest.mark.parametrize(("case", "expected"), [
    ("direct", 0.), ("clean_electric", .120966374269), ("clean_gas", .241056311111),
    ("historic_gas", .305048255556),
])
def test_utility_cases(case, expected):
    assert utility_intensity(case) == pytest.approx(expected)
    with pytest.raises(ValueError):
        utility_intensity("unspecified")


def _payload():
    route = dict(type="DSA", flow_kt=60., fossil_flow_kt=48., biomass_flow_kt=8.,
                 rdf_biogenic_flow_kt=4., biomass_dsa_credit_kt=8.)
    summary = dict(captured_co2_gross_kt=60., captured_co2_kt=48., gross_co2_kt=70.,
                   commercial_captured_co2_kt=48., observed_pilot_captured_co2_kt=13.,
                   biomass_dsa_credit_kt=8., net_co2_commercial_kt=14., net_co2_kt=14.,
                   cement_demand_mt=.2, baseline_clinker_ratio=.5, clinker_production_kt=80.)
    return dict(summary={2030: summary}, period_weights_years={2030: 5.},
                cumulative_budget=dict(bau_by_year_kt={2030: 80.}),
                co2_flow_routes={2030: [route]}, clinker_delivery_routes=[],
                af_freight_accounting=dict(future_distance="cell_to_kiln"),
                af_freight_shipments={2030: {"bio": {"road_kt_km": 800.},
                                           "wst": {"road_kt_km": 200.}}},
                effective_config=dict(eor_storage_retention=.9, capture_utility_case="clean_electric"))


def test_expanded_budget_uses_whole_stream_once():
    d = _payload()
    r = calculate(d)
    expected = 14. + .120966374269 * 60.
    assert r["cumulative"]["budget_co2_kt"] == pytest.approx(expected * 5.)
    assert r["annual"][2030]["credited_storage_kt"] == 56.
    assert r["annual"][2030]["af_freight_co2_kt"] is None
    assert calculate(json.loads(json.dumps(d)), af_kg_per_t_km=.1,
                     factor_source="test fixture")["cumulative"]["af_freight_co2_kt"] == .5
    with pytest.raises(ValueError, match="factor source"):
        calculate(d, af_kg_per_t_km=.1)
    d["co2_flow_routes"][2030][0]["type"] = "EOR"
    with pytest.raises(ValueError, match="Ineligible"):
        calculate(d)


def test_pool_distances_are_never_physical():
    d = _payload()
    d["af_freight_accounting"]["future_distance"] = "S1_national_mean_by_year_and_fuel"
    d["summary"][2025] = d["summary"][2030].copy()
    d["co2_flow_routes"][2025] = d["co2_flow_routes"][2030]
    d["period_weights_years"][2025] = 2.5
    d["af_freight_shipments"][2025] = d["af_freight_shipments"][2030]
    r = calculate(d, af_kg_per_t_km=.1, factor_source="fixture")
    assert r["annual"][2025]["af_bio_road_kt_km"] == 800.
    assert r["annual"][2030]["af_bio_road_kt_km"] is None
    assert r["cumulative"]["af_freight_co2_kt"] is None


def test_no_demo_in_capture_and_no_lcc_mix_confounding():
    d = _payload()
    d["plants"] = {1: {k: {2030: v} for k, v in {
        "u": 1., "co2_fuel": 20., "co2_process": 50., "co2_gross": 70.,
        "captured_observed_pilot": 13., "captured_physical": 60., "captured_commercial": 48.,
        "biomass_dsa_credit_kt": 8., "co2_net_commercial": 14., "co2_net": 14.,
    }.items()}}
    meta = pd.DataFrame([dict(plant_id="1", province="P", capacity=100.)])
    a = emission_contribution(d, meta).set_index("period").loc[2030]
    assert a["total_ccs_capture_kt"] == 60.
    assert a["credited_storage_kt"] == 56.
    assert a["lcc_demand_clinker_reduction_proxy_kt"] == pytest.approx(16.)
    assert a["fleet_dispatch_mix_kt"] == pytest.approx(-7.5)
    assert a["clinker_mix_interaction_kt"] == pytest.approx(1.5)
    assert a["direct_balance_gap_kt"] == pytest.approx(0.)
    assert plant_emission_balance(d, meta).set_index("period").loc[2030, "captured"] == 60.
    b = national_frontend_ccs_bridge(d).iloc[0]
    assert b["actual_captured"] == 60.
    assert b["capture_share_of_direct"] == pytest.approx(48. / 70.)


@pytest.mark.parametrize(("deadline", "expiry", "renewed", "expected"), [
    (2025, 2050, False, "baseyear_unavailable"), (2027, 2030, False, "recorded_unavailable"),
    (None, 2029, False, "expired_unrenewed"), (None, 2030, False, "at_lifetime"),
    (2035, 2040, False, "optimized_early"), (None, 2025, True, "post_renewal"),
])
def test_distinct_exit_categories(deadline, expiry, renewed, expected):
    assert exit_category(2030, 2025, deadline, expiry, renewed) == expected


def test_inherited_nameplate_and_nonminimal_additions():
    owner = SimpleNamespace(I=[3], cap={3: 100.}, years=[2025, 2030], expiry_year={3: 2045},
                            inherit_af_design=True)
    p = {k: {2025: a, 2030: b} for k, (a, b) in {
        "close": (0., 0.), "y": (1, 1), "r": (0, 0), "k_af_ktce": (5., 7.),
        "af_add_ktce": (0., 2.), "k_ccs": (0., 5.), "ccs_new_design": (0., 6.),
    }.items()}
    d = dict(plants={3: p}, line_availability={})
    _fleet_and_investment(owner, d)
    assert d["design_addition_audit"]["checks"]["ccs_kt_per_year"]["max_surplus"] == 1.
    assert not d["design_addition_audit"]["all_minimal_within_1e_4"]
    owner.inherit_af_design = False
    with pytest.raises(ValueError, match="Insufficient"):
        _fleet_and_investment(owner, d)
    p["af_add_ktce"][2030] = 7.
    p["ccs_new_design"][2030] = 5.
    _fleet_and_investment(owner, d)
    assert d["design_addition_audit"]["all_minimal_within_1e_4"]


def test_cost_partition_is_verified_and_diagnostics_are_not_payments():
    terms = dict(fuel=99., early_retirement=1., af_freight_delta=0.)
    groups = dict(fuels=["fuel", "af_freight_delta"], exits=["early_retirement"])
    r = dict(total_cost_kCNY=100., cost_calibers=dict(component_groups=groups, fuels_kCNY=99.,
                                                     exits_kCNY=1.),
             cost_breakdown_total=dict(components_discounted_kCNY=terms),
             cost_breakdown={2030: dict(components_nominal_kCNY=terms,
                 diagnostics_nominal_kCNY=dict(carbon=12., af_fuel_delta=-4.))})
    _groups(r)
    assert r["cost_calibers"]["closure_check_kCNY"] == 0.
    c = costs(r).iloc[0]
    assert c["shutdown_cost"] == 1.
    assert c["carbon_cost"] == 0.
    assert c["af_cost"] == -4.
    assert c["baseline_fuel_cost"] == 103.
    groups["exits"].append("af_freight_delta")
    with pytest.raises(ValueError, match="exactly one"):
        _groups(r)
