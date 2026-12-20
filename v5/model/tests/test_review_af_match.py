"""Check S1 conversion, S4 controls and the physical-versus-billed bridge independently."""
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from pyomo.environ import Binary, ConcreteModel, Objective, Var, value

from src_v5.config_v5 import AF_REFERENCE_ROAD_KM_FUTURE
from src_v5.fleet_inputs import CELL_MATCH
from src_v5.model.af_freight import FuelFreight
from src_v5.model.final_builder import V4Model
from src_v5.near_optimal_identity import (
    NearOptimalIdentityError, configure_near_optimal_identity, solve_near_optimal_identity,
)
from src_v5.provenance import sha256
from src_v5.rcr_settings import apply_af_access_input, apply_af_allocation, s1_fuel_match

FUELS = ("bio", "wst")
YEARS = [2025, 2030, 2060]
WEIGHTS = {2025: 2.5, 2030: 5., 2060: 2.5}


@pytest.mark.parametrize("suffix", ["", "_exclude_1606", "_wastegrid", "_wastegrid_exclude_1606"])
def test_compiled_radius_changes_leave_source_price_and_annual_geometry_intact(suffix):
    root = Path(__file__).resolve().parents[2] / "data/fleet_revisions" / ("20261204_w5_match50" + suffix)
    settings = json.loads((root / "af_delivery_settings.json").read_text())
    roster = pd.read_csv(root / "af_access_eoy_grid5km_50_50.csv")
    d = dict(plants=roster, af_eoy_eligible_ids=roster.plant_id[roster.year_end_production_candidate],
             af_share_bio={}, af_share_wst={}, af_delivery_settings=settings,
             af_release_policy=CELL_MATCH, af_cells_sha256=sha256(root / "af_cells.npz"))
    cfg = SimpleNamespace(FLEET_REVISION_DIR=root, AF_REFERENCE_ROAD_KM_FUTURE=AF_REFERENCE_ROAD_KM_FUTURE)
    variants = []
    for radii in ("50_50", "75_30"):
        apply_af_access_input(d, root / f"af_access_eoy_grid5km_{radii}.csv", None, cfg)
        assert d["_af_plant_access_mode"] == "real_year_end_access"
        assert d["af_delivery_settings"]["future_geometry"] == "grid5km_" + radii
        variants.append(FuelFreight(SimpleNamespace(data=d, config=cfg)))
        assert variants[-1].reference_future == AF_REFERENCE_ROAD_KM_FUTURE
    assert variants[0].reference == variants[1].reference
    assert variants[0].annual_km == variants[1].annual_km
    assert variants[0].metadata["geometry_sha256"] != variants[1].metadata["geometry_sha256"]
    with pytest.raises(ValueError, match="compiled"):
        apply_af_access_input(d, root / "af_access_eoy_grid5km_150_50.csv", None, cfg)


def fixture(tmp_path):
    """One kiln, two tariffs, zero RDF in 2030. Geometry prices differ from historical prices."""
    geom = tmp_path / "af_freight_grid5km_50_50.json"
    geom.write_text(json.dumps(dict(
        source_basis="all", release_group_sha256="groups", reference_km={"bio": 80., "wst": 40.},
        own_km={f: {1: 10.} for f in FUELS}, annual_km={f: {1: 20.} for f in FUELS},
        group_km={}, road_factor=1.36)))
    cfg = SimpleNamespace(T_LIST=YEARS, PERIOD_WEIGHTS=WEIGHTS, FLEET_REVISION_DIR=tmp_path,
                          COAL_PRICE_SCHEDULE=dict.fromkeys(YEARS, 1000.),
                          AF_REFERENCE_ROAD_KM_FUTURE={"bio": 30., "wst": 25.})
    hashes = dict(review_base_sha256="base", model_code_sha256="code", turnover_anchor_sha256="anchor",
                  scenario_settings_sha256="scenario")
    d = dict(**hashes, plants=pd.DataFrame(dict(plant_id=[1], province=["P"], capacity=[1.])),
             af_freight_file=geom.name, af_freight_sha256=sha256(geom), af_cells_sha256="cells",
             af_release_group_sha256="groups", af_release_policy=CELL_MATCH,
             af_alloc_bio={("P", y): 10. for y in YEARS}, af_alloc_wst={("P", y): 10. for y in YEARS},
             af_delivery_settings=dict(bio_price_ratio=.95, rdf_price_ratio=.85,
                                       bio_lhv=14.6538, rdf_lhv=9.7692, bio_rate=1., rdf_rate=.8,
                                       source_basis="all"))
    meta = FuelFreight(SimpleNamespace(data=d, config=cfg)).metadata
    ref = dict(status="optimal", solver=dict(solution_count=1, objective_value=100.),
               effective_config=dict(**hashes, planning_mode="joint", seasonal_calendar="none"),
               model_assumptions=dict(af_plant_access_mode="real_year_end_access"),
               af_freight_accounting=meta, period_weights_years=WEIGHTS,
               plants={1: dict(af_bio_ktce={2030: 2., 2060: 3.}, af_waste_ktce={2030: 0., 2060: 4.})},
               af_freight_shipments={}, af_matching_ledger={}, cost_breakdown={})
    for y, bio, waste in ((2030, 2., 0.), (2060, 3., 4.)):
        rows = ref["af_freight_shipments"][y] = {}
        detail = dict(af_fuel_delta=(-50 * bio - 150 * waste) * WEIGHTS[y])
        ref["cost_breakdown"][y] = dict(diagnostics_nominal_kCNY=detail)
        for f, q, mass, p, rate, km, anchor in (
                ("bio", bio, 2., 950., 1., 40., 30.), ("wst", waste, 3., 850., .8, 10., 25.)):
            source = p / mass - anchor * rate
            bill, base = q * mass * rate * km, q * mass * rate * anchor
            rows[f] = dict(mean_road_km=km if q else None, delivered_mass_kt=q*mass,
                           road_kt_km=q*mass*km, delivered_purchase_kCNY=q*mass*source + bill,
                           reference_price_CNY_per_tce=p, source_price_CNY_per_t=source,
                           physical_freight_kCNY=bill, reference_freight_kCNY=base,
                           freight_delta_kCNY=bill-base)
            ref["af_matching_ledger"][f"P/{f}/{y}"] = dict(used_ktce=q, road_ktce_km=q*km)
            detail["af_freight_"+f] = bill * WEIGHTS[y]
            detail["af_reference_freight_"+f] = base * WEIGHTS[y]
    return d, cfg, ref


def test_reject_stale_reference_and_bad_physical_or_economic_accounts(tmp_path):
    data, config, ref = fixture(tmp_path)
    apply_af_allocation(data, "national", config)
    path = tmp_path / "ref.json"
    for keys, bad in (
        (("effective_config", "review_base_sha256"), "different"),
        (("effective_config", "model_code_sha256"), "stale"),
        (("af_freight_accounting", "reference_road_km_future", "bio"), 80.),
        (("af_freight_accounting", "geometry_sha256"), "stale"),
        (("af_freight_shipments", 2030, "bio", "delivered_purchase_kCNY"), 1740.),
        (("af_freight_shipments", 2030, "wst", "delivered_purchase_kCNY"), .001),
        (("af_freight_shipments", 2030, "bio", "delivered_mass_kt"), float("nan")),
        (("af_matching_ledger", "P/bio/2030", "road_ktce_km"), 81.),
        (("period_weights_years", 2060), 5.),
        (("cost_breakdown", 2030, "diagnostics_nominal_kCNY", "af_fuel_delta"), -501.),
        (("capacity_path_counterfactual",), dict(enabled=True)),
        (("near_optimal_identity",), dict(enabled=True)),
    ):
        changed = deepcopy(ref)
        target = changed
        for k in keys[:-1]:
            target = target[k]
        target[keys[-1]] = bad
        path.write_text(json.dumps(changed))
        with pytest.raises(ValueError, match="S1"):
            s1_fuel_match(path, data, config, mode="annual")


@pytest.mark.parametrize("allocation", ["national", "bridge", "plant_only"])
@pytest.mark.parametrize("mode", ["annual", "cumulative", "free"])
def test_controlled_match_and_two_freight_accounts(tmp_path, allocation, mode):
    data, config, ref = fixture(tmp_path)
    apply_af_allocation(data, allocation, config)
    path = tmp_path / "S1.json.gz"
    path.write_bytes(gzip.compress(json.dumps(ref).encode()))
    contract = data["af_s1_match"] = s1_fuel_match(path, data, config, mode=mode)
    assert contract["s1_result_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert contract["target_ktce"] == {"bio": 17.5, "wst": 10.}
    assert contract["annual_target_ktce"][2030] == {"bio": 2., "wst": 0.}
    assert contract["zero_reference"][2030] == {"bio": False, "wst": True}
    assert contract["delivered_CNY_per_tce"][2030] == {"bio": 970., "wst": 850.}
    assert contract["delivered_CNY_per_tce"][2060]["wst"] == pytest.approx(814.)
    m = ConcreteModel()
    b = SimpleNamespace(model=m, data=data, config=config, I=[1], P=["P"], province_map={1: "P"},
                        T=[0,1,2], years=YEARS, period_weight=WEIGHTS)
    m.af_bio = Var(b.I, b.T, initialize=0.)
    m.af_supply = Var(b.I, b.T, initialize=0.)
    # C shifts RDF to 2030 at the fallback tariff. U also changes cumulative use.
    rdf = {"annual": [0., 0., 4.], "cumulative": [0., 1., 2.], "free": [0., 1., 3.]}[mode]
    bio = [0., 2., 3.]
    for t in b.T:
        m.af_bio[1,t].value = bio[t]
        m.af_supply[1,t].value = bio[t] + rdf[t]
    if allocation == "bridge":
        m.haul_index = {("P",f,t): 2*t+j for j,f in enumerate(FUELS) for t in b.T[1:]}
        m.af_haul = Var(list(m.haul_index.values()), initialize=0.)
        for (_,f,t), idx in m.haul_index.items():
            m.af_haul[idx].value = (bio if f == "bio" else rdf)[t] * 15.
    freight = FuelFreight(b)
    freight.install(b)
    b._solution_value = lambda name, *key: value(getattr(m, name)[key])
    if mode == "free":
        assert not hasattr(m, "af_match_bio") and not hasattr(m, "af_match_rdf")
    else:
        for rows in (m.af_match_bio, m.af_match_rdf):
            assert len(rows) == (2 if mode == "annual" else 1)
            for row in rows.values():
                assert value(row.body) == pytest.approx(value(row.upper))
    plants = {1: dict(af_bio_ktce=dict(zip(YEARS, bio)), af_waste_ktce=dict(zip(YEARS, rdf)))}
    costs = {}
    for t,y in enumerate(YEARS):
        delta, detail = freight.costs(b, t, numeric=True)
        assert delta == pytest.approx(value(freight.costs(b,t)[0]))
        detail["af_fuel_delta"] = (-50*bio[t] - 150*rdf[t])*WEIGHTS[y]
        costs[y] = dict(diagnostics_nominal_kCNY=detail)
    report = freight.shipment_audit(b, dict(plants=plants, cost_breakdown=costs))
    row = report[2030]["bio"]
    assert row["priced_road_kt_km"] == 160.
    assert row["delivered_purchase_kCNY"] == 1940.
    assert report[2030]["wst"]["delivered_purchase_kCNY"] == pytest.approx(850. * rdf[1])
    if allocation == "bridge":
        assert row["road_kt_km"] == row["physical_freight_kCNY"] == 60.
        assert freight.metadata["future_distance"] == "cell_to_kiln"
    else:
        assert row["road_kt_km"] is row["physical_freight_kCNY"] is row["mean_road_km"] is None


def test_national_near_optimal_requires_same_contract_and_restores_cost(tmp_path, monkeypatch):
    pytest.importorskip("highspy")
    from pyomo.environ import Constraint
    monkeypatch.setattr("src_v5.rcr_settings.interchangeable_groups", lambda *_: [(1,)])
    data, cfg, source = fixture(tmp_path)
    apply_af_allocation(data, "national", cfg)
    path = tmp_path / "S1.json"
    path.write_text(json.dumps(source))
    contract = data["af_s1_match"] = s1_fuel_match(path, data, cfg, mode="annual")
    data.update(model_input_sha256="matched-input", scenario_settings_sha256="matched-scenario")
    cfg.CARBON_BUDGET_CASE, cfg.COST_BOUNDARY, cfg.SOLVER_OPTIONS = "B40", "incremental_mitigation", {}
    wrapper = object.__new__(V4Model)
    wrapper.data, wrapper.config, wrapper.demand_scenario = data, cfg, "medium"
    wrapper.I, wrapper.T, wrapper.years = [1], [0, 1, 2], YEARS
    wrapper.period_weight, wrapper.cap = WEIGHTS, {1: 10.}
    m = wrapper.model = ConcreteModel()
    m.y = Var(wrapper.I, wrapper.T, within=Binary)
    m.initial = Constraint(expr=m.y[1,0] == 1)
    m.exit = Constraint(expr=m.y[1,1] >= m.y[1,2])
    m.total_cost = Objective(expr=100 + .4*(1 - m.y[1,1]) + .1*(1 - m.y[1,2]))
    effective = {k: v for k,v in data.items() if k.endswith("_sha256")}
    effective.update(planning_mode="joint", af_s1_match=contract)
    ref = dict(status="optimal", scenario="S1_baseline", demand_scenario="medium",
               carbon_budget_case="B40", cost_boundary=cfg.COST_BOUNDARY, effective_config=effective,
               model_assumptions=dict(af_plant_access_mode="national"),
               af_freight_accounting=FuelFreight(wrapper).metadata, total_cost_kCNY=100.,
               plants={1: dict(y=dict.fromkeys(YEARS, 1), r=dict.fromkeys(YEARS, 0))},
               solver=dict(solution_count=1, objective_value=100., objective_bound=100.))
    s4 = tmp_path / "S4.json.gz"
    args = dict(active_scenario="S1_baseline", identity_reference_path=s4, cost_reference_path=s4,
                cost_tolerance=.0025, direction="farthest", certified=True)
    for k, field, bad in (
        ("effective_config", "review_base_sha256", "stale"),
        ("effective_config", "turnover_anchor_sha256", "stale"),
        ("effective_config", "af_s1_match", dict(contract, mode="cumulative")),
        ("af_freight_accounting", "match", dict(contract, s1_result_sha256="different")),
        ("af_freight_accounting", "match", dict(contract, delivered_CNY_per_tce={})),
        ("solver", "objective_bound", 90.),
        ("solver", "objective_bound", 100.1),
        ("solver", "objective_bound", float("nan")),
        ("solver", "status", "suboptimal"),
    ):
        bad_ref = deepcopy(ref)
        bad_ref[k][field] = bad
        s4.write_bytes(gzip.compress(json.dumps(bad_ref).encode()))
        with pytest.raises(NearOptimalIdentityError):
            configure_near_optimal_identity(wrapper, **args)
    s4.write_bytes(gzip.compress(json.dumps(ref).encode()))
    study = configure_near_optimal_identity(wrapper, **args)
    _, report = solve_near_optimal_identity(wrapper, solver="highs", cost_options={}, study=study)
    assert report["cost_cap_kCNY"] == pytest.approx(100.25)
    assert report["identity_distance_incumbent"] == report["identity_distance_bound"] == 25.
    assert report["identity_bound_type"] == "upper"
    assert report["realized_identity_distance"] == 25.
    assert report["economic_bound_scope"] == "identity_lock_only"
    assert report["economic_tiebreak_solver"]["bound_type"] == "lower"
    assert report["realized_cost_kCNY"] == pytest.approx(100.1)
    assert m.total_cost.active and not m.near_optimal_identity_objective.active


def test_site_grouping_uses_province_and_physical_constraints_when_kiln_arcs_absent(monkeypatch):
    from src_v5.rcr_settings import interchangeable_groups
    ids = list(range(1, 9))
    names = pd.DataFrame({"id": ids[:-1], "name": ["A"] * 7})
    monkeypatch.setattr(pd, "read_excel", lambda *args, **kwargs: names)
    plants = pd.DataFrame(dict(plant_id=ids, capacity=3000., commission_year=2010, longitude=108.,
                               latitude=30., province="P"))
    plants.loc[plants.plant_id == 4, "longitude"] = 109.
    plants.loc[plants.plant_id == 5, "province"] = "Q"
    d = dict(plants=plants, demand_arcs=None, plant_storage={6: [(2, 15., "dsa")]},
             plant_emission_factors=dict.fromkeys(ids, {"fuel_ef": 2.}),
             af_eoy_eligible_ids=[i for i in ids if i != 7], line_availability={3: {"date": "2031"}},
             baseyear_utilization=dict.fromkeys(ids, .5), baseyear_af_supply_ktce=dict.fromkeys(ids, .1),
             af_share_bio=dict.fromkeys(ids, 0.), af_share_wst=dict.fromkeys(ids, 0.))
    cfg = SimpleNamespace(DATA_INPUT=Path("dummy"), INITIAL_CCS_PROJECTS={})
    assert interchangeable_groups(d, cfg) == [(1,2), (3,), (4,), (5,), (6,), (7,), (8,)]
    d["demand_arcs"] = {(1, 9): 30., (2, 9): 40.}
    assert interchangeable_groups(d, cfg) == [(i,) for i in ids]
