"""New matching rules must survive export, including full and fixed-path matrices."""
from types import SimpleNamespace

import highspy
import numpy as np
import pytest
from pyomo.environ import ConcreteModel, Constraint, Objective, Var, NonNegativeReals

from src_v5.model.af_matching import MatchingModel, Network, install
from src_v5.model import af_matching


def fixture_model(monkeypatch, shared=False):
    model = MatchingModel()
    ids = [1, 2]
    model.af_bio = Var(ids, [1], domain=NonNegativeReals)
    model.af_supply = Var(ids, [1], domain=NonNegativeReals)
    model.af_bio_access = Constraint(ids, [1], rule=lambda m,i,t:m.af_bio[i,t] <= 50)
    model.af_waste_access = Constraint(ids, [1], rule=lambda m,i,t:m.af_supply[i,t]-m.af_bio[i,t] <= 20)
    model.bio_cap = Constraint(expr=sum(model.af_bio.values()) <= 100)
    model.rdf_cap = Constraint(expr=sum(model.af_supply.values())-sum(model.af_bio.values()) <= 40)
    owner = SimpleNamespace(model=model, T=[0,1], I=ids, data={"af_eoy_eligible_ids":ids},
                            fuel_freight=SimpleNamespace(neutral=shared))
    # Two cells have the same buyers, but opposite relative transport costs.
    def example(owner, fixed):
        yield Network(('P','bio',1),np.array(ids),np.array([0,1]),np.array([40.,60.]),
                      np.array([0,0,1,1]),np.array([0,1,0,1]),np.array([1.,9.,8.,2.]),0)
        yield Network(('P','wst',1),np.array(ids),np.array([0]),np.array([40.]),
                      np.array([0,0]),np.array([0,1]),np.array([3.,4.]),4)
    monkeypatch.setattr(af_matching,'networks',example)
    install(owner,[])
    model.target1 = Constraint(expr=model.af_bio[1,1]==90)
    model.target2 = Constraint(expr=model.af_bio[2,1]==10)
    model.total1 = Constraint(expr=model.af_supply[1,1]==95)
    model.total2 = Constraint(expr=model.af_supply[2,1]==45)
    model.cost = Objective(expr=sum(model.af_haul.values()) if not shared else model.af_supply[1,1])
    return model


def optimize(path):
    solver=highspy.Highs()
    solver.setOptionValue('output_flag',False)
    assert solver.readModel(str(path))==highspy.HighsStatus.kOk
    try:
        assert solver.run() != highspy.HighsStatus.kError
        return solver.getModelStatus(),solver.getObjectiveValue()
    finally:
        solver.resetGlobalScheduler(True)


def test_free_matching_prices_each_cell_and_matches_native(monkeypatch,tmp_path):
    m=fixture_model(monkeypatch)
    streamed=tmp_path/'stream.mps'
    native=tmp_path/'native.mps'
    m.write(str(streamed),io_options={'symbolic_solver_labels':True})
    assert m.routes.active and not hasattr(m,'af_port')
    ConcreteModel.write(m,str(native),io_options={'symbolic_solver_labels':True})
    for path in (native,streamed):
        status,cost=optimize(path)
        assert status==highspy.HighsModelStatus.kOptimal
        assert cost==pytest.approx(40*1+50*8+10*2+5*3+35*4)
    m.bio_cap.deactivate()
    m.target1.set_value(m.af_bio[1,1]==91)
    m.write(str(streamed),io_options={'symbolic_solver_labels':True})
    assert optimize(streamed)[0]==highspy.HighsModelStatus.kInfeasible


def test_shared_pool_allows_asymmetric_purchases_without_exit(monkeypatch,tmp_path):
    m=fixture_model(monkeypatch,shared=True)
    assert not hasattr(m,'routes')
    path=tmp_path/'s4.mps'
    m.write(str(path),io_options={'symbolic_solver_labels':True})
    assert optimize(path)[0]==highspy.HighsModelStatus.kOptimal
    m.total2.set_value(m.af_supply[2,1]==46)
    m.write(str(path),io_options={'symbolic_solver_labels':True})
    assert optimize(path)[0]==highspy.HighsModelStatus.kInfeasible


def test_national_pool_removes_all_future_province_guards(tmp_path):
    from src_v5.model.af_matching import install_national_pools
    from src_v5.rcr_settings import apply_af_allocation
    from src_v5.fleet_inputs import CELL_MATCH

    m = ConcreteModel()
    periods = [0, 1]
    provinces = ["A", "B"]
    data = dict(af_release_policy=CELL_MATCH,
                af_alloc_bio={("A", 2030): 50., ("B", 2030): 50.},
                af_alloc_wst={("A", 2030): 20., ("B", 2030): 20.})
    apply_af_allocation(data, "national", SimpleNamespace(T_LIST=[2025, 2030]))
    m.af_bio = Var(provinces, periods, domain=NonNegativeReals)
    m.af_supply = Var(provinces, periods, domain=NonNegativeReals)
    m.af_province_bio = Constraint(provinces, periods, rule=lambda m,p,t: m.af_bio[p,t] <= 50)
    m.af_province_waste = Constraint(provinces, periods, rule=lambda m,p,t: m.af_supply[p,t]-m.af_bio[p,t] <= 20)
    m.af_province_pool = Constraint(provinces, periods, rule=lambda m,p,t: m.af_supply[p,t] <= 70)
    owner = SimpleNamespace(model=m, P=provinces, I=provinces, T=periods, years=[2025,2030], data=data)
    install_national_pools(owner)
    for rows in (m.af_province_pool, m.af_province_bio, m.af_province_waste):
        for p in provinces:
            assert rows[p,0].active and not rows[p,1].active
    m.a_bio = Constraint(expr=m.af_bio["A",1] == 90)
    m.b_bio = Constraint(expr=m.af_bio["B",1] == 10)
    m.a_total = Constraint(expr=m.af_supply["A",1] == 95)
    m.b_total = Constraint(expr=m.af_supply["B",1] == 45)
    m.cost = Objective(expr=m.af_supply["A",1])
    path = tmp_path/"national.mps"
    def status():
        m.write(str(path), io_options={"symbolic_solver_labels": True})
        return optimize(path)[0]
    assert status() == highspy.HighsModelStatus.kOptimal
    # At constant combined use, neither channel can borrow the other's supply.
    for amount in (89, 91):
        m.a_bio.set_value(m.af_bio["A",1] == amount)
        assert status() == highspy.HighsModelStatus.kInfeasible

