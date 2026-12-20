"""Source-specific delivery charges must survive path fixing and charge only burned tonnes."""
from types import SimpleNamespace

import pytest
from pyomo.environ import ConcreteModel, Constraint, NonNegativeReals, Var, value

from src_v5.model.af_freight import FuelFreight, relaxed_freight
from src_v5.model.af_release import add_release
from src_v5.model.af_source_pool import POLICY
from src_v5.model.final_builder import V4Model


def test_local50_and_prior_rosters_use_their_own_geometry(tmp_path):
    from pathlib import Path
    from src_v5.fleet_inputs import future_geometry, WORKING_FLEET_NAME, LOCAL75_FLEET_NAME
    from preprocessing.build_af_grid5 import grid_radii

    fleets = Path(__file__).resolve().parents[2] / "data/fleet_revisions"
    for suffix in ("", "_exclude_1606"):
        current = fleets / (WORKING_FLEET_NAME + suffix)
        previous = fleets / (LOCAL75_FLEET_NAME + suffix)
        assert future_geometry(current) == "grid5km_50_50"
        assert future_geometry(previous) == "grid5km_75_50"
        assert grid_radii(current)[-1] == (50, 50)
        assert (50, 50) not in grid_radii(previous)
        damaged = tmp_path / current.name
        damaged.mkdir()
        marker = "af_delivery_settings.json"
        (damaged / marker).write_bytes((previous / marker).read_bytes())
        with pytest.raises(ValueError, match="geometry"):
            future_geometry(damaged)


def test_reference_price_uses_actual_fuel_split_only_after_calibration():
    prices = {2025: 707., 2030: 760.}
    builder = SimpleNamespace(config=SimpleNamespace(COAL_PRICE_SCHEDULE=prices,
                              COAL_PRICE=1000., AF_FUEL_PRICE=prices), data={})
    assert V4Model._af_purchase_delta(builder, 2030, 10., 7.) == 0
    builder.data["af_delivery_settings"] = dict(bio_price_ratio=.95, rdf_price_ratio=.85)
    assert V4Model._af_purchase_delta(builder, 2025, 10., 7.) == 0
    assert V4Model._af_purchase_delta(builder, 2030, 10., 7.) == pytest.approx(-38*7 - 114*3)


def test_uncovered_weight_stays_in_province_denominator():
    import numpy as np
    import pandas as pd
    from preprocessing.build_af_grid5 import provincial_groups, xyz

    # A's second cell is next to a plant in B and an ineligible plant in A.
    plants = pd.DataFrame(dict(province=["A", "A", "B"], longitude=[100., 103., 103.],
                               latitude=[30.]*3), index=[1, 2, 3])
    eligible = pd.Series([True, False, True], index=plants.index)
    sources = {"A": (xyz([100., 103.], [30., 30.]), np.array([3., 7.]), np.array([1., 4.]))}
    totals, mass, moments = provincial_groups(sources, plants, eligible, "bio", 150)
    assert totals["A"] == 10.
    assert dict(mass) == {("A", (1,)): 3.}
    assert moments["A", (1,)][0] == pytest.approx(0.)


@pytest.mark.parametrize("neutral,fixed", [(False, False), (False, True), (True, False)])
def test_freight_physical_volume_and_delivered_price_reference(neutral, fixed):
    ids = [1, 2, 3]
    m = ConcreteModel()
    m.y = Var(ids, [1]); m.af_supply = Var(ids, [0, 1]); m.af_bio = Var(ids, [0, 1])
    m.af_bio_access = Constraint(ids, [1], rule=lambda m,i,t: m.af_bio[i,t] <= 100.)
    m.af_waste_access = Constraint(ids, [1], rule=lambda m,i,t: m.af_supply[i,t]-m.af_bio[i,t] <= 100.)
    for i in ids:
        m.y[i,1].fix(float(i != 1))
        for t in (0, 1):
            m.af_bio[i,t].value = 0.
            m.af_supply[i,t].value = 0.
    # Two source groups A(1,2;50%) and B(2,3;50%). Kiln 2 earns 50% of the pool
    # in own rights and can take kiln 1's 25% released from A, but none from B.
    m.af_bio[2,1].value = m.af_supply[2,1].value = 75.
    freight = object.__new__(FuelFreight)
    freight.match = None
    freight.reference = {"bio": 20., "wst": 5.}
    freight.reference_future = dict(freight.reference)
    freight.rate = {"bio":1., "wst":.8}; freight.mass = {"bio":2., "wst":2.5}
    freight.own_km = {f:{1:0., 2:10., 3:0.} for f in freight.rate}
    freight.annual_km = freight.own_km
    freight.raw_groups = {"P"+f:[[0., 5.], [15., 0.]] for f in freight.rate}
    freight.arcs = {}; freight.neutral = neutral
    b = SimpleNamespace(I=ids, P=["P"], province_map=dict.fromkeys(ids, "P"), T=[0,1],
                        years=[2025,2030], model=m, period_weight={2025:1.,2030:5.},
                        fuel_freight=freight)
    data = dict(af_eoy_eligible_ids=ids, af_source_pool=POLICY)
    raw = {}
    for f in freight.rate:
        data["af_alloc_"+f] = {("P",2030):100.}
        data["af_share_"+f] = {1:.25,2:.50,3:.25}
        raw["P"+f] = [([1,2], .5), ([2,3], .5)]
    add_release(b, data, neutral, raw, fixed_periods={1} if fixed else ())
    freight.install(b)
    for v in m.af_transfer.values(): v.value = 0.
    if not neutral:
        e, = [edge for edge, i, km in freight.arcs["P","bio",1] if i==2 and km==5.]
        m.af_transfer[e,1].value = 25.
        for c in m.af_transfer_balance.values():
            assert value(c.body) <= value(c.upper) + 1e-8
    read = lambda name, i, t: value(getattr(m, name)[i,t])
    b._solution_value = read
    physical = 2 * (75*20 if neutral else 50*10 + 25*5)
    delta = (physical - 75*20*2)*5
    for numeric in (False, True):
        actual, detail = freight.costs(b, 1, numeric)
        assert value(detail["af_freight_bio"]) == pytest.approx(physical*5)
        assert value(actual) == pytest.approx(delta)
    with relaxed_freight(b, b._af_release_channels.values()):
        assert value(freight.costs(b, 1)[0]) <= delta
    assert value(freight.costs(b, 1)[0]) == pytest.approx(delta)


def test_matched_s4_counts_future_energy_and_only_the_mean_freight_difference():
    m = ConcreteModel()
    m.af_bio = Var([1], range(3), initialize=0)
    m.af_supply = Var([1], range(3), initialize=0)
    m.af_bio[1, 0].value = m.af_supply[1, 0].value = 100.
    m.af_bio[1, 1].value = m.af_supply[1, 1].value = 2.
    m.af_supply[1, 2].value = 3.
    b = SimpleNamespace(model=m, I=[1], P=["P"], province_map={1: "P"}, T=[0, 1, 2],
                        years=[2025, 2030, 2060], period_weight={2025: 2.5, 2030: 5., 2060: 2.5})
    f = object.__new__(FuelFreight)
    f.neutral = True
    f.rate = f.mass = dict(bio=1., wst=1.)
    f.reference = dict(bio=20., wst=10.)
    f.reference_future = dict(f.reference)
    f.annual_km = f.own_km = dict(bio={1: 21.}, wst={1: 12.})
    f.arcs = {}
    f.match = dict(target_ktce=dict(bio=10., wst=7.5),
                   mean_road_km={2030: dict(bio=15., wst=5.), 2060: dict(bio=18., wst=8.)})
    f.install(b)
    assert value(m.af_match_bio.body) == value(m.af_match_bio.lower) == 10.
    assert value(m.af_match_rdf.body) == value(m.af_match_rdf.lower) == 7.5
    assert [value(f.costs(b, t)[0]) for t in b.T] == pytest.approx([250., -50., -15.])


def test_decision_horizon_uses_the_future_geometry_reference():
    """2026-12-09: t > 0 is priced against reference_km_future; t = 0 keeps the 2025 anchor."""
    m = ConcreteModel()
    m.af_bio = Var([1], [0, 1], initialize=0)
    m.af_supply = Var([1], [0, 1], initialize=0)
    m.af_bio[1, 0].value = m.af_supply[1, 0].value = 10.
    m.af_bio[1, 1].value = m.af_supply[1, 1].value = 10.
    b = SimpleNamespace(model=m, I=[1], P=["P"], province_map={1: "P"}, T=[0, 1],
                        years=[2025, 2030], period_weight={2025: 1., 2030: 1.})
    f = object.__new__(FuelFreight)
    f.neutral = False
    f.match = None
    f.match_cells = False
    f.rate = f.mass = dict(bio=1., wst=1.)
    f.reference = dict(bio=20., wst=10.)
    f.reference_future = dict(bio=8., wst=10.)
    f.annual_km = dict(bio={1: 21.}, wst={1: 11.})
    f.own_km = dict(bio={1: 12.}, wst={1: 11.})
    f.arcs = {}
    f.band_km = None
    f.install(b)
    b._solution_value = lambda name, i, t: value(getattr(m, name)[i, t])
    assert value(f.costs(b, 0)[0]) == pytest.approx(10. * (21. - 20.))
    assert value(f.costs(b, 1)[0]) == pytest.approx(10. * (12. - 8.))


def test_own_bands_split_boundary_cell_before_grouping():
    import numpy as np
    import pandas as pd
    from preprocessing.build_af_freight import ROAD_FACTOR, equal_mass_distances, own_bands
    from preprocessing.build_af_grid5 import xyz
    # The two cells have the same eligible recipients. Grouping first erases the slope.
    assert equal_mass_distances([10., 4.], [3., 1.]) == pytest.approx([7., 10.])
    x = np.degrees(10. / 6371.)
    plants = pd.DataFrame(dict(province=["P", "P"], longitude=[0., x], latitude=[0., 0.]), index=[1,2])
    sources = {"P": (xyz([0., x], [0., 0.]), np.array([1., 3.]), np.array([0., 0.]))}
    result = own_bands(sources, plants, pd.Series(True, index=plants.index), "bio", 150,
                       {1: 7.5*ROAD_FACTOR, 2: 2.5*ROAD_FACTOR}, {1:.5, 2:.5})
    assert result[1] == pytest.approx([5.*ROAD_FACTOR, 10.*ROAD_FACTOR])
    assert result[2] == pytest.approx([0., 5.*ROAD_FACTOR])


def test_equal_mass_bands_rebuild_and_audit_receipts_once(tmp_path):
    from pyomo.environ import Objective
    from src_v5.model.af_candidate import contract_rows
    m = ConcreteModel()
    ids = (1, 2)
    m.y = Var(ids, [1])
    m.y[1,1].fix(0)
    m.y[2,1].fix(1)
    m.af_bio = Var(ids, [0,1], initialize=0)
    m.af_supply = Var(ids, [0,1], initialize=0)
    m.af_bio_access = Constraint(ids, [1], rule=lambda m,i,t: m.af_bio[i,t] <= 50.)
    m.af_waste_access = Constraint(ids, [1], rule=lambda m,i,t: m.af_supply[i,t]-m.af_bio[i,t] <= 40.)
    f = object.__new__(FuelFreight)
    f.match = None
    f.neutral = False
    f.reference = {"bio": 20., "wst": 10.}
    f.reference_future = dict(f.reference)
    f.rate = f.mass = {"bio":1., "wst":1.}
    f.own_km = {k: {1:10., 2:10.} for k in f.rate}
    f.annual_km = {k: {1:12., 2:12.} for k in f.rate}
    f.band_km = {k: {1:(2.,18.), 2:(2.,18.)} for k in f.rate}
    f.raw_groups = {"P"+k: [[10., 10.]] for k in f.rate}
    f.arcs = {}
    f.metadata = {"future_price_ratio": {"bio":1., "wst":1.}}
    data = dict(af_eoy_eligible_ids=ids, af_source_pool=POLICY)
    raw = {}
    for fuel, q in zip(f.rate, (100.,80.)):
        data["af_alloc_"+fuel] = {("P",2030):q}
        data["af_share_"+fuel] = {1:.5,2:.5}
        raw["P"+fuel] = [([1,2],1.)]
    b = SimpleNamespace(model=m, T=[0,1], years=[2025,2030], period_weight={2025:2.5,2030:5.},
                        I=ids, P=["P"], province_map={1:"P",2:"P"}, data=data, cap={1:100.,2:100.},
                        config=SimpleNamespace(COAL_PRICE_SCHEDULE={2025:200.,2030:200.}),
                        fuel_freight=f)
    b._solution_value = lambda name, i, t: value(getattr(m, name)[i,t])
    m.af_supply[2,0].value = m.af_bio[2,0].value = 3.
    m.af_bio[2,1].value, m.af_supply[2,1].value = 50., 60.
    for fixed in ((), (1,)):
        if fixed:
            m.del_component(m.af_transfer_balance)
            m.del_component(m.af_transfer)
            f.arcs.clear()
        add_release(b, data, False, raw, fixed_periods=fixed)
        f.install(b)
        if not fixed:
            m.obj = Objective(expr=f.costs(b, 1)[0])
        for var in m.af_transfer.values():
            var.value = 0.
        edge, = [e for e,i,km in f.arcs["P","bio",1] if i == 2]
        m.af_transfer[edge,1].value = 20.
        m.af_own_far_bio[2,1].value = 5.
        m.af_own_far_wst[2,1].value = 0.
        assert m.af_own_far_bio[2,1].ub == 25.
        assert m.af_own_far_wst[2,1].ub == 20.
        assert all(value(row.lower) <= value(row.body) <= value(row.upper)
                   for row in m.af_own_band_balance.values())
        expected = (25*2 + 5*18 + 20*10 + 10*2 - 50*20 - 10*10)*5
        assert value(m.obj) == pytest.approx(expected)
        assert f.costs(b, 1, numeric=True)[0] == pytest.approx(expected)
        assert f.costs(b, 0, numeric=True)[0] == pytest.approx(3*(12-20)*2.5)
        plants = {i: {"af_bio_ktce": {y:value(m.af_bio[i,t]) for t,y in enumerate(b.years)},
                      "af_waste_ktce": {y:value(m.af_supply[i,t]-m.af_bio[i,t]) for t,y in enumerate(b.years)}}
                  for i in ids}
        rows = {y: {"diagnostics_nominal_kCNY": dict(f.costs(b, t, numeric=True)[1], af_fuel_delta=0.)}
                for t,y in enumerate(b.years)}
        ledger = f.shipment_audit(b, dict(plants=plants, cost_breakdown=rows))
        assert ledger[2030]["bio"]["road_kt_km"] == pytest.approx(340.)
        assert ledger[2030]["bio"]["received_ktce"] == pytest.approx(20.)
        assert ledger[2030]["bio"]["own_near_ktce"] == pytest.approx(25.)
        assert ledger[2030]["bio"]["own_far_ktce"] == pytest.approx(5.)
        with relaxed_freight(b, b._af_release_channels.values()):
            assert value(m.obj) == pytest.approx((60*2 - 50*20 - 10*10)*5)
        with contract_rows(b):
            assert all(not row.active for row in m.af_own_band_balance.values())
            path = tmp_path / "candidate.mps"
            m.write(str(path), io_options={"symbolic_solver_labels": True})
            assert "af_own_far_" not in path.read_text() and "af_transfer(" not in path.read_text()
        assert value(m.obj) == pytest.approx(expected)

    # Lift the transfer-free candidate with the original far-band upper bounds.
    highspy = pytest.importorskip("highspy")
    from src_v5.model.af_projection import _FullCheck
    from src_v5.model.af_candidate import _lift_deliveries
    full = tmp_path / "full.mps"
    m.write(str(full), io_options={"symbolic_solver_labels": True})
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    assert h.readModel(str(full)) == highspy.HighsStatus.kOk
    check = _FullCheck(h.getLp())
    inputs = {f"{k}({i}_1)": value(getattr(m,k)[i,1]) for k in ("af_bio","af_supply") for i in ids}
    lifted, cost = _lift_deliveries(check, inputs, 5.)
    # 25 near + 25 released gives less cost than 25 near + 5 far + 20 released.
    assert cost == pytest.approx(expected - 5*(18-10)*5)
    assert lifted["af_own_far_bio(2_1)"] == pytest.approx(0.)
