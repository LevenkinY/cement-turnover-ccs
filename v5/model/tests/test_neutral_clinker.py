from types import SimpleNamespace
from pathlib import Path
import sys
import pytest
from pyomo.environ import ConcreteModel, Var, value
from src_v5.model.af_freight import clinker_intensities, install_clinker_match

def example():
    m = ConcreteModel()
    ids, periods = [2, 5, 9], [0, 1]
    for name in ("u", "af_supply", "af_bio"):
        setattr(m, name, Var(ids, periods))
    market = SimpleNamespace(names=[1,2], demand={(1,1):60., (2,1):40.})
    return SimpleNamespace(I=ids, T=periods, cap={2:50.,5:50.,9:20.}, model=m,
        data={"_af_plant_access_mode":"national"}, provincial_market=market,
        clinker_ratio_path={2030:.5}, demand_path={2030:.1}, years=[2025,2030])

def test_actual_output_not_design_and_base_excluded():
    b = example()
    install_clinker_match(b, {2030:{"bio":1., "wst":.5}})
    m = b.model
    for i, u in zip(b.I, [.25,.75,0.]):
        m.u[i,1].value = u
        m.af_bio[i,1].value = u
        m.af_supply[i,1].value = 1.5*u
        for eq in (m.af_match_bio, m.af_match_rdf):
            assert (i,0) not in eq and eq[i,1].body.polynomial_degree() == 1
            assert value(eq[i,1].body) == pytest.approx(0)
    m.af_bio[2,1].value = m.af_bio[5,1].value = .5
    assert abs(value(m.af_match_bio[2,1].body)) > .1
    assert abs(value(m.af_match_rdf[2,1].body)) > .1

@pytest.mark.parametrize("invalid", ["share","zero","bridge","negative","nan"])
def test_reject_invalid_market_or_contract(invalid):
    b = example()
    amounts = {2030:{"bio":0., "wst":1.}}
    assert clinker_intensities(b, amounts)["bio",1] == 0
    if invalid == "share": b.demand_path[2030] = .2
    if invalid == "zero": b.clinker_ratio_path[2030] = 0
    if invalid == "bridge": b.data["_af_plant_access_mode"] = "bridge"
    if invalid == "negative": amounts[2030]["wst"] = -.1
    if invalid == "nan": amounts[2030]["bio"] = float("nan")
    with pytest.raises(ValueError):
        clinker_intensities(b, amounts)

def test_neutral_dependencies():
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scenarios"))
    import run_rcr_revision as runner
    cases = runner.matrix()
    n = "matched_s4_neutral_ordered"
    assert cases[n].fuel_reference == "s1_ordered"
    assert cases[n].options == cases["matched_s4_ordered"].options[:-1]+("per_clinker",)
    s = cases["s5_neutral_ordered"]
    assert s.source == n and s.fuel_reference is None and s.options == cases["s1_ordered"].options
    assert cases["s4_self_neutral_ordered"].source == n
    assert cases["reverse_neutral_ordered"].source == "s1_ordered"
    assert "bridge_neutral_ordered" not in cases
    assert runner.fixed_benchmarks()["s5_neutral_ordered"] == "s1_ordered"
