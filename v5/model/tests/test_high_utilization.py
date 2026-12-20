"""The working cost curve remains a variable production cost on the 310-day basis."""
import pytest
from pyomo.environ import ConcreteModel, Set, Var, value

from src_v5.model.high_utilization import add_operating_cost_curve, operating_cost_chords


def test_curve_saturates_at_registered_average_and_skips_2025():
    settings = dict(threshold=.85, peak=10., segments=4)
    chords = operating_cost_chords(**settings)
    for k in range(5):
        u = .85 + .15*k/4
        assert max(0, *(s*u+b for s,b in chords)) == pytest.approx(10*.15/2*(k/4)**2)
    m = ConcreteModel()
    m.I = Set(initialize=[7])
    m.T = Set(initialize=[0,1])
    m.u = Var(m.I, m.T)
    m.y = Var(m.I, m.T)
    add_operating_cost_curve(m, {7: 1500.}, [1], settings)
    assert (7,0) not in m.high_load_cost
    assert len(m.high_load_bounds) == 4
    for u, y, expected_kcny in [(0.,0.,0.), (.30,1.,0.), (1.,1.,1125.)]:
        m.u[7,1].value, m.y[7,1].value, m.high_load_cost[7,1].value = u, y, 0.
        assert max(0, *(value(c.body) for c in m.high_load_bounds.values())) == pytest.approx(expected_kcny)
