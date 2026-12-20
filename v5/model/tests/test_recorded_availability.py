"""Keep partial base-year activity separate from an observed subsequent closure."""
import pandas as pd
import pytest
from types import SimpleNamespace
from pyomo.environ import Binary, ConcreteModel, Set, Var, value

from src_v5 import config_v5
from src_v5.data_loader_v5 import load_line_availability
from src_v5.model.final_builder import V4Model


def test_dated_events_preserve_baseyear_and_forbid_future_renewal(tmp_path, monkeypatch):
    event_path = tmp_path / "line_availability.csv"
    event_path.write_text("line_id,confirmed_unavailable_by,reason,source_url\n"
                          "7,2025-08-06,verified_permanent_closure,https://example.org/event\n")
    monkeypatch.setattr(config_v5, "FLEET_REVISION_DIR", tmp_path)
    events = load_line_availability(pd.DataFrame({"plant_id":[7,8]}))
    model = object.__new__(V4Model)
    model.data = {"line_availability":events}
    model.config = SimpleNamespace(MIN_OPERATING_UTILIZATION=.3)
    model.T, model.years, model.I = [0,1,2], [2025,2030,2035], [7,8]
    model.baseyear_utilization = {7:.4,8:.75}
    model.same_site_renewal_period = {7:1,8:None}
    model.expiry_year = {7:2029,8:2060}
    m = ConcreteModel()
    m.I,m.T = Set(initialize=model.I), Set(initialize=model.T)
    m.y,m.r,m.close = [Var(m.I,m.T,domain=Binary) for _ in range(3)]
    m.u = Var(m.I,m.T)
    model._production_constraints(m)
    assert m.u[7,0].fixed and value(m.u[7,0]) == .4
    assert set(m.recorded_unavailability) == {(7,1),(7,2)}
    m.y[7,1].value = 0
    m.r[7,1].value = 1
    assert value(m.recorded_unavailability[7,1].body) > value(m.recorded_unavailability[7,1].upper)
    with pytest.raises(ValueError,match="unknown line identity"):
        load_line_availability(pd.DataFrame({"plant_id":[8]}))
