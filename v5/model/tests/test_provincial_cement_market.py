"""Product balances, cargo conversions and annual route selection are independently checked."""
from pathlib import Path
import sys
from types import SimpleNamespace

import pandas as pd
import pytest
from pyomo.environ import ConcreteModel, Set, Var, value

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src_v5.model.provincial_cement_market import ProvincialCementMarket


def test_annual_balances_cargo_switch_and_report_without_sink_kilns():
    owner = SimpleNamespace(years=[2025, 2030], cap={7: 1000.}, province_map={7: "甲"},
                            demand_path={2025: 1., 2030: 1.}, clinker_ratio_path={2025: .7, 2030: .5})
    shares = pd.DataFrame([(year, p, w) for year in owner.years for p, w in [("甲", .6), ("乙", .4)]],
                          columns=["year", "province", "share"])
    routes = pd.DataFrame([("甲", "乙", "road", "cement", 100, 100, 0, 6, "truck"),
                           ("甲", "乙", "water", "clinker", 200, 10, 190, 10, "barge")],
                          columns=["origin", "destination", "mode", "cargo", "distance_km", "road_km",
                                   "water_km", "unit_cost_cny_per_physical_t", "route_id"])
    market = ProvincialCementMarket(owner, {"demand_shares": shares, "routes": routes})
    m = ConcreteModel()
    m.T = Set(initialize=[0, 1])
    m.u = Var([7], m.T)
    market.install(owner, m)
    p, r = market.arcs[0]
    for t, year in enumerate(owner.years):
        m.u[7, t].set_value(owner.clinker_ratio_path[year])
        m.f_cement_eq[p, r, t].set_value(400)
        for k in market.names:
            c = m.cement_equivalent_balance[k, t]
            assert value(c.body) == pytest.approx(value(c.lower))
    owner._solution_value = lambda name, *indices, **kwargs: value(getattr(m, name)[indices])
    results = {}
    market.extract(owner, results)
    annual = results["cement_equivalent_market"]["per_period"]
    shipments = results["cement_equivalent_delivery_routes"]
    assert [v["route_id"] for v in shipments] == ["truck", "barge"]
    assert [v["implied_physical_cargo_kt"] for v in shipments] == [400., 200.]
    assert shipments[1]["road_kt_km"] == 2000.
    assert shipments[1]["water_kt_km"] == 38000.
    assert [annual[y]["annual_cost_kCNY"] for y in owner.years] == [2400., 2000.]
    for t, y in enumerate(owner.years):
        assert value(market.transport_cost(t, lambda a, b, t: m.f_cement_eq[a, b, t])) == annual[y]["annual_cost_kCNY"]
        assert annual[y]["max_abs_province_residual_equivalent_kt"] < 1.e-9


def test_provincial_freight_ledger_keeps_water_out_of_truck_proxy():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scenarios"))
    from rcr_emissions_ledger import calculate, PRODUCT_TRUCK_KG_PER_T_KM

    years = ("2025", "2030")
    payload = {
        "summary": {y: {"captured_co2_gross_kt": 0., "gross_co2_kt": 8., "net_co2_commercial_kt": 8.}
                    for y in years},
        "period_weights_years": dict.fromkeys(years, 5.),
        "effective_config": {"eor_storage_retention": .75},
        "co2_flow_routes": dict.fromkeys(years, []),
        "cement_equivalent_market": {},
        "cement_equivalent_delivery_routes": [
            {"year": 2025, "road_kt_km": 1000., "water_kt_km": 0.},
            {"year": 2030, "road_kt_km": 2000., "water_kt_km": 3000.}],
    }
    out = calculate(payload)
    assert out["annual"]["2025"]["product_freight_co2_kt"] == pytest.approx(PRODUCT_TRUCK_KG_PER_T_KM)
    assert out["annual"]["2030"]["product_freight_co2_kt"] is None
    assert out["cumulative"]["product_freight_co2_kt"] is None
    assert out["cumulative"]["product_road_freight_co2_kt"] == pytest.approx(15. * PRODUCT_TRUCK_KG_PER_T_KM)
