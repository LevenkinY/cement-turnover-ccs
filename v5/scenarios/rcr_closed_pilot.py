"""Closed provincial smoke tests using the formal parser and solver.

For testing only. The national carbon cap and national cement demand scale with
regional shares of 2025 clinker. Within-region demand follows 2025 production.
Run in a new directory. No official national manifest is produced.
"""
import argparse
import contextlib
import csv
from copy import deepcopy
import gc
from pathlib import Path
import sys
from unittest.mock import patch

import run_rcr_revision as batch
import run_mac_rcr_case as local
from src_v5 import config_v5 as cfg, data_loader_v5 as dl, main as app, rcr_settings as rs
from src_v5.provenance import fingerprint, sha256


def prep(region, access_file=None):
    prov=region.split('+')
    c=deepcopy(cfg.config)
    d=dl.load_all(provincial_cement_market=True)
    if not c.REVIEWED_CELL_FLEET:
        raise ValueError("Pilot needs the matched fleet")
    if access_file:
        rs.apply_af_access_input(d, access_file, None, c)
    pts=d['plants']; q=pts.capacity*pts.plant_id.map(d['baseyear_utilization'])*c.CAPACITY_T_DAY_TO_KT_YR
    scale=q[pts.province.isin(prov)].sum()/q.sum()
    shares=q.groupby(pts.province).sum().loc[prov];shares/=shares.sum()
    d['plants']=pts[pts.province.isin(prov)].copy()
    ids=set(d['plants'].plant_id)
    d['af_eoy_eligible_ids']=tuple(i for i in d['af_eoy_eligible_ids'] if i in ids)
    for k in ('plant_storage','line_availability','baseyear_af_supply_ktce','baseyear_utilization','af_share_bio','af_share_wst','af_share_bio_base_year','af_share_wst_base_year'):
        d[k]={i:v for i,v in d[k].items() if i in ids}
    sinks={s for routes in d['plant_storage'].values() for s,_,_ in routes}
    d['storage']=d['storage'][d['storage'].storage_idx.isin(sinks)]
    for k in ('af_alloc_bio','af_alloc_wst','province_af_pool_channel','province_af_pool_ktce'):
        d[k]={i:v for i,v in d[k].items() if i[0] in prov}
    heat=sum(v*d['plant_emission_factors'][i]['fuel_ef']/c.COAL_EF_TCO2_PER_TCE for i,v in zip(pts.plant_id,q) if i in ids)
    c.INITIAL_AF_RATE=sum(d['baseyear_af_supply_ktce'].values())/heat
    market=d['provincial_cement_market'];sh=market['demand_shares'];rt=market['routes']
    sh=sh[sh.province.isin(prov)].copy();sh['share']=sh.province.map(shares)
    market['demand_shares']=sh; market['routes']=rt[rt.origin.isin(prov)&rt.destination.isin(prov)]
    d['market_input_provenance']=dict(mode='closed_diagnostic',market_sha256=fingerprint(market))
    d["demand"] = {key: {y: v*scale for y, v in values.items()} for key, values in d["demand"].items()}
    c.REFERENCE_CUMULATIVE_BAU_KT_YEAR *= scale
    c.REFERENCE_2025_DIRECT_EMISSIONS_KT *= scale
    for budget in c.CARBON_BUDGET_CASES.values():
        for k in ("cumulative_budget_kt_year", "terminal_2060_cap_kt"):
            budget[k] *= scale
    return d, c


def main():
    cases = batch.matrix()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default="海南")
    parser.add_argument("--case", choices=cases, action="append")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seconds", type=int, default=20)
    parser.add_argument("--gap", type=float, default=.002)
    parser.add_argument("--lns-rounds", type=int, default=0)
    args = parser.parse_args()
    names = batch.ordered_cases(args.case or batch.REVIEW_SUITE, cases)
    if any(batch.case_inputs(cases[name])[0] != cfg.FLEET_REVISION_DIR for name in names):
        parser.error("Run each fleet separately with its matching CEMENT_FLEET_REVISION_DIR")
    if args.output.exists():
        parser.error("Select a new pilot directory")
    d, config = prep(args.region)
    calendar = rs.seasonal_capacity_limits
    def limits(*args):
        return {k: v for k, v in calendar(*args).items() if k[0] in set(d["plants"].province)}
    alternate = {}
    args.output.mkdir(parents=True)
    rows = []
    for name in names:
        case = cases[name]
        common, active = d, config
        options = list(case.options)
        if "--rcr-af-access-file" in options:
            i = options.index("--rcr-af-access-file")
            filename = options[i+1]
            if filename not in alternate:
                alternate[filename] = prep(args.region, filename)
            common, active = alternate[filename]
            del options[i:i+2]
        path = batch.result_path(args.output, name)
        path.parent.mkdir()
        print(name, flush=True)
        opts = ["run_mac_rcr_case.py", "-s", "S1_baseline", "--solver", "gurobi",
                "-o", str(path.parent), "--time-limit", str(args.seconds),
                "--mip-gap", str(args.gap), "--local-threads", "2", *options]
        if case.source:
            source = batch.result_path(args.output, case.source)
            opts += ["--fixed-capacity-path", str(source), "--expected-source-sha256", sha256(source)]
        if case.fuel_reference:
            ref = batch.result_path(args.output, case.fuel_reference)
            opts += ["--rcr-match-s1", str(ref), "--expected-s1-sha256", sha256(ref)]
        if case.near_reference:
            ref = batch.result_path(args.output, case.near_reference)
            opts += ["--near-opt-identity-reference", str(ref), "--near-opt-cost-reference", str(ref)]
        if args.lns_rounds and not (case.source or case.near_reference):
            opts += ["--lns-rounds", str(args.lns_rounds), "--lns-round-seconds", "1",
                     "--lns-lines", "4", "--lns-seed-seconds", str(max(1, args.seconds//3))]
        with (path.parent/"pilot.log").open("w") as stream, contextlib.redirect_stdout(stream), \
                patch.object(app, "load_all", lambda **kw: deepcopy(common)), \
                patch.object(app, "config", deepcopy(active)), patch.object(app, "V4Model", app.V4Model), \
                patch.object(app, "SOLVER_OPTIONS", app.SOLVER_OPTIONS), \
                patch.object(rs, "seasonal_capacity_limits", limits), patch.object(sys, "argv", opts):
            local.run_child()
        r = batch.checked_result(path)
        s, ec = r["solver"], r["effective_config"]
        rows.append(dict(region=args.region, case=name, n=len(r["plants"]), status=s["term_cond"],
                         ub_kCNY=s["objective_value"], lb_kCNY=s["objective_bound"], gap=s["mip_gap"],
                         seconds=s["solve_time_s"], reviewed=ec["review_base_sha256"],
                         code=ec["model_code_sha256"], result_sha256=sha256(path)))
        with (args.output/"summary.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)
        gc.collect()


if __name__ == "__main__":
    main()
