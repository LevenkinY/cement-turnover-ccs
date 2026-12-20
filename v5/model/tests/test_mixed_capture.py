"""Independent tiny MILPs for the approved W5 gas balance and connection cost."""
from types import SimpleNamespace
from pathlib import Path
import sys

import pytest
from pyomo.environ import (Binary, ConcreteModel, Constraint, NonNegativeReals,
                           Objective, Set, SolverFactory, Var, value, maximize)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scenarios"))
from src_v5.model.carbon_streams import add_split_fuel_streams
from src_v5.model.mixed_capture import bind_mixture, add_reconnections, reconnection_cost


def kiln(n):
    m = ConcreteModel()
    m.I = Set(initialize=[1])
    m.T = Set(initialize=[1])
    m.PS_dsa = Set(initialize=[(1, 3), (1, 4)], dimen=2)
    m.PS_eor = Set(initialize=[(1, 2)], dimen=2)
    for name in ('u', 'af_supply', 'af_bio', 'captured'):
        setattr(m, name, Var(m.I, m.T, within=NonNegativeReals))
    m.z = Var(m.I, m.T, within=Binary)
    m.y = Var(m.I, m.T, within=Binary)
    m.f_p_dsa = Var(m.PS_dsa, m.T, within=NonNegativeReals)
    m.f_p_eor = Var(m.PS_eor, m.T, within=NonNegativeReals)
    owner = SimpleNamespace(model=m, I=[1], T=[1], years=[2025, 2045], cap={1:100},
        mixed_capture_intervals=n, config=SimpleNamespace(CCS_PARAMS={'capture_efficiency':.9}),
        coal_ef=2.6604, split_fuel_carbon=True, beta_bio=1., beta_rdf=.5,
        phi_bio=3.223836, phi_rdf=1.3302, plant_heat_intensity={1:.1},
        ee_path={2045:0}, arm_path={}, province_map={1:'P'}, emission_factors={1:{'proc_ef':.5}},
        ps_dsa=[(1,3),(1,4)], ps_eor=[(1,2)], technical_tsr_at=lambda t:.6)
    add_split_fuel_streams(owner,m,.9)
    bind_mixture(owner,m)
    m.u[1,1].fix(.8)
    m.y[1,1].fix(1)
    m.af_supply[1,1].fix(4.)
    m.af_bio[1,1].fix(2.5)
    m.obj = Objective(expr=m.treated_bio_total[1,1], sense=maximize)
    return m


def solve(m, load=True):
    solver = SolverFactory("appsi_highs")
    if not solver.available(False):
        pytest.skip("HiGHS is unavailable")
    return str(solver.solve(m, load_solutions=load).solver.termination_condition)


@pytest.mark.parametrize("n", [15, 31])
@pytest.mark.parametrize("f", [0., .17, .68, 1.])
def test_whole_kiln_mixture(n, f):
    m = kiln(n)
    m.limit = Constraint(expr=m.treated_clinker_total[1,1] <= f*80.)
    assert solve(m) == "optimal"
    level = int(f*n) / n
    assert value(m.treated_clinker_total[1,1]) == pytest.approx(level * 80)
    assert value(m.treated_bio_total[1,1]) == pytest.approx(level * 2.5)
    assert value(m.treated_rdf_total[1,1]) == pytest.approx(level * 1.5)
    F = 40 + 2.6604 * (8 - 2.5 - .5*1.5)
    assert value(m.captured_gross[1,1]) == pytest.approx(.9*level*(F+3.223836*2.5+1.3302*1.5))


def test_one_sink_type_multiple_sites_and_no_fuel_sorting():
    m = kiln(15)
    m.f_p_dsa[1,3,1].setlb(1.)
    m.f_p_dsa[1,4,1].setlb(1.)
    assert solve(m) == "optimal"
    m.f_p_eor[1,2,1].setlb(1.)
    assert solve(m, False) == "infeasible"
    m.f_p_eor[1,2,1].setlb(0.)
    m.treated_bio[1,'dsa',1].fix(0.)
    assert solve(m, False) == "infeasible"


@pytest.mark.parametrize('renew,operate,prior,rate,expected', [
    (1,1,80,.05,3600), (1,1,0,.05,0), (0,1,80,.05,0), (0,0,80,.05,0), (1,1,80,0,0)])
def test_once_only_on_inherited_capacity(renew,operate,prior,rate,expected):
    m = ConcreteModel()
    for k in ('k_ccs','r','y','z'):
        setattr(m,k,Var([1],[0,1],within=NonNegativeReals))
    m.same_site_renewal_eligibility = Constraint([])
    cfg = SimpleNamespace(CCS_PARAMS={'capture_investment':1500}, CCS_COST_DECLINE_CASE='mid',
                          CCS_COST_DECLINE_SCENARIOS={'mid':{2045:.8}})
    b = SimpleNamespace(config=cfg, model=m,I=[1],T=[0,1],years=[2040,2045],
                        plant_ccs_cost_multiplier={1:.75},plant_big_m={1:200},reconnect_fraction=rate)
    add_reconnections(b,m)
    m.k_ccs[1,0].fix(prior)
    m.k_ccs[1,1].fix(150 if operate else 0)
    m.r[1,1].fix(renew)
    m.y[1,1].fix(operate)
    if rate:
        m.obj = Objective(expr=reconnection_cost(b,1), sense=maximize)
        assert solve(m) == 'optimal'
    assert value(reconnection_cost(b,1)) == pytest.approx(expected)
    b._solution_value = lambda name,*ix: value(getattr(m,name)[ix])
    assert reconnection_cost(b,1,numeric=True) == pytest.approx(expected)


@pytest.mark.parametrize("kind,enabled,net", [("DSA", True, -8.), ("DSA", False, 10.),
                                              ("EOR", True, 19.), ("EOR", False, 19.)])
def test_ledger_excludes_rdf_and_eor_biogenic_credit(kind, enabled, net):
    from src_v5.model.mixed_capture import audit_mixture
    from rcr_emissions_ledger import calculate
    import json
    m = SimpleNamespace(mix_bit={(1,0,b) for b in range(4)})
    owner = SimpleNamespace(I=[1], years=[2060], mixed_capture_intervals=15,
                            config=SimpleNamespace(CCS_PARAMS={"capture_efficiency":.9,
                                                   "eor_storage_retention":.9}),
                            model=m, _solution_value=lambda *args: 1.,
                            biomass_dsa_credit=enabled, phi_bio=2., phi_rdf=1.)
    plant = {key: {2060:x} for key, x in dict(co2_gross=100., af_bio_ktce=10., af_waste_ktce=5.,
             captured_physical=112.5, captured=90., co2_net=net).items()}
    route = dict(plant_id=1, type=kind, flow_kt=112.5, fossil_flow_kt=90.)
    out = dict(plants={1:plant}, summary={2060:dict(captured_co2_gross_kt=112.5,
               gross_co2_kt=100., net_co2_commercial_kt=net)}, co2_flow_routes={2060:[route]},
               period_weights_years={2060:2.5}, clinker_delivery_routes=[],
               effective_config=dict(eor_storage_retention=.9))
    audit_mixture(owner,out)
    assert route["rdf_biogenic_flow_kt"] == pytest.approx(4.5)
    assert route["biomass_flow_kt"] == pytest.approx(18.)
    expected = 18. if kind=="DSA" and enabled else 0.
    assert route["biomass_dsa_credit_kt"] == pytest.approx(expected)
    assert calculate(json.loads(json.dumps(out)))["cumulative"]["credited_biomass_dsa_kt"] == pytest.approx(2.5*expected)
    plant["co2_net"][2060] -= 4.5
    with pytest.raises(ValueError,match="net direct CO2"):
        audit_mixture(owner,out)
