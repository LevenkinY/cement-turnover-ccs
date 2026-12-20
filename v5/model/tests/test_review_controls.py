"""2026-12-12 paper defaults, dependency routing, controls and exclusions."""
import copy
import csv
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scenarios"))
import run_rcr_revision as batch
from src_v5 import config_v5
from src_v5.revision_controls import apply_review_controls
from src_v5.storage_graph import injectable_costs


def controls():
    d = {"af_release_policy": "cell_match_v1", "af_delivery_settings": {"bio_price_ratio": .95, "rdf_price_ratio": .85},
         "af_alloc_bio": {}, "af_alloc_wst": {}, "province_af_pool_channel": {}, "province_af_pool_ktce": {}}
    for k, b, r, g in ((("p", 2025), 8., 1., 1.), (("p", 2030), 12., 2., 1.2), (("p", 2060), 32., 3., 1.6)):
        d["af_alloc_bio"][k] = b
        d["af_alloc_wst"][k] = r
        d["province_af_pool_ktce"][k] = b+r
        d["province_af_pool_channel"][k] = {"bio": b, "wst": r, "bio_growth": g}
    return d, SimpleNamespace(REVIEWED_CELL_FLEET=True, COAL_PRICE_CASES=config_v5.COAL_PRICE_CASES)


@pytest.mark.parametrize("switch,bio,rdf", [
    ({}, [12, 32], [2, 3]),
    ({"biomass_case": "static"}, [10, 20], [2, 3]),
    ({"biomass_case": "competition"}, [6, 16], [2, 3]),
    ({"rdf_case": "competition"}, [12, 32], [1, 1.5]),
])
def test_resources_preserve_calibration_and_maturity(switch, bio, rdf):
    d, cfg = controls()
    before = copy.deepcopy(d)
    apply_review_controls(d, cfg, switch)
    for k in ("af_alloc_bio", "af_alloc_wst", "province_af_pool_ktce", "province_af_pool_channel"):
        assert d[k]["p", 2025] == before[k]["p", 2025]
    for y, b, r in zip((2030, 2060), bio, rdf):
        key = "p", y
        assert d["af_alloc_bio"][key] == pytest.approx(b)
        assert d["af_alloc_wst"][key] == r
        assert d["province_af_pool_ktce"][key] == pytest.approx(b+r)
    with pytest.raises(ValueError, match="once"):
        apply_review_controls(d, cfg, switch)


def test_settings_reset_and_unknown_keys():
    d, cfg = controls()
    apply_review_controls(d, cfg, dict(coal_case="rising", af_parity=True, mixed_intervals=30,
                                       no_af_inheritance=True, ts_learning=True, capture_utility_case="clean_gas"))
    assert list(cfg.COAL_PRICE_SCHEDULE.values()) == [895,962,1012,1076,1139,1202,1266,1329]
    assert cfg.AF_FUEL_PRICE is cfg.COAL_PRICE_SCHEDULE
    assert d["transport_storage_learning"] and not d["inherit_af_design"]
    assert d["capture_utility_case"] == "clean_gas"
    assert d["af_delivery_settings"] == {"bio_price_ratio": 1., "rdf_price_ratio": 1., "mixed_capture_intervals": 30}
    base, _ = controls()
    apply_review_controls(base, cfg)
    assert set(cfg.COAL_PRICE_SCHEDULE.values()) == {895}
    assert not base["transport_storage_learning"] and base["inherit_af_design"]
    assert base["af_delivery_settings"]["mixed_capture_intervals"] == 15
    for bad in ({"coal_case": "invalid"}, {"af_parity": "False"}, {"extra": 5}):
        with pytest.raises(ValueError):
            apply_review_controls(*controls(), bad)


def test_injectable_rank_excludes_zero_and_counts_offshore_cost():
    s = pd.DataFrame({"storage_idx": [1,2,3,4,5], "dsa_capacity": [99,1,1,0,2],
                      "dsa_rate": [0,1,1,1,1], "is_offshore": [False,True,False,False,False]})
    rank = injectable_costs(s, config_v5.config)
    assert list(rank(np.array([1., 5., 100., 1., 501.]), 500., 20)) == [2, 1]


def test_family_matching_and_reciprocal_references():
    cases = batch.matrix()
    for tag in batch.sensitivities():
        a, b, c = [cases[tag + s] for s in ("_joint", "_source", "_fixed")]
        assert b.fuel_reference == tag + "_joint" and c.source == tag + "_source"
        assert b.options[2:-2] == a.options == c.options
        assert b.options[-2:] == ("--rcr-match-mode", "annual")
        assert len({batch.case_inputs(case)[0] for case in (a,b,c)}) == 1
        assert ("--rcr-ordered-exit" in a.options) == (tag != "no_exit_limit")
    for tag in ("", "_cumulative", "_free"):
        s4 = "matched_s4" + tag + "_ordered"
        replay = "s4_self" + tag + "_ordered"
        assert cases[replay].source == s4 and cases[replay].fuel_reference == "s1_ordered"
        assert batch.ordered_cases([replay], cases) == ["s1_ordered", s4, replay]
        assert cases["reverse" + tag + "_ordered"].source == "s1_ordered"
        assert cases["s5" + tag + "_ordered"].source == s4


def test_malformed_manifest_rejected(tmp_path):
    dst = tmp_path / "validation"
    dst.mkdir()
    manifest = dst / "final_input_manifest.csv"
    first = tmp_path / "first.txt"
    first.write_text("already checked")
    for copies, reason in ((2, "Duplicate"), (1, "Incomplete")):
        manifest.write_text("path,sha256\n" + (str(first)+","+batch.sha256(first)+"\n")*copies)
        (dst/"final_input_validation_summary.json").write_text(json.dumps(
            dict(status_counts={"PASS":1},manifest_sha256=batch.sha256(manifest))))
        with pytest.raises(ValueError, match=reason):
            batch.validate_fleet_manifest(tmp_path)


def test_case_command_uses_both_sources(tmp_path, monkeypatch):
    cases = batch.matrix()
    for name in ("s1_ordered", "matched_s4_ordered"):
        p = batch.result_path(tmp_path, name)
        p.parent.mkdir()
        p.write_text(name)
        p.with_name("run_manifest.json").write_text(json.dumps(dict(result_sha256=batch.sha256(p))))
    monkeypatch.setattr(batch, "checked_result", lambda f: {})
    monkeypatch.setattr(batch, "run_signature", lambda *a: "test")
    def fake_run(cmd, **kwargs):
        for ref, flag, verify in [("s1_ordered","--rcr-match-s1","--expected-s1-sha256"),
                                  ("matched_s4_ordered","--fixed-capacity-path","--expected-source-sha256")]:
            path = batch.result_path(tmp_path, ref)
            assert cmd[cmd.index(flag)+1] == str(path)
            assert cmd[cmd.index(verify)+1] == batch.sha256(path)
        batch.result_path(tmp_path, "s4_self_ordered").write_text("done")
    monkeypatch.setattr(batch.subprocess, "run", fake_run)
    batch.run_case("s4_self_ordered", cases["s4_self_ordered"], tmp_path, .002, 45)
