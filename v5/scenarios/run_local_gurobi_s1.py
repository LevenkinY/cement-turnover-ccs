"""Repair a historical S1 asset path or solve the new annual-network S1 locally."""
import argparse
from contextlib import contextmanager
import gzip
import hashlib
import json
import math
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory, mkdtemp

import gurobipy as gp
import numpy as np

V5 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V5 / "model"))
from src_v5.fleet_inputs import WORKING_FLEET_NAME
from src_v5.model.rolling_search import asset, binary, OBJECTIVE_TOLERANCE
from src_v5.model.af_projection import INTEGER_TOLERANCE, _FullCheck, _read_highs

DEFAULT_BUNDLE = V5 / "results" / f"national_s1_{WORKING_FLEET_NAME}_provincial_cement"
FROZEN_W1 = (V5 / "results/national_s1_annual99_gurobi/runs"
             / "gurobi_le2a6mvt/verified.sol")
OLD_BEST = (V5 / "results/national_s1_m9_portfolio_20261127/runs"
            / "local_gurobi_wjshsrww/verified.sol")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_summary(out, report):
    temp = out / "summary.tmp"
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    temp.replace(out / "summary.json")


def read_solution(path, prefixes=None):
    values = {}
    with path.open() as stream:
        for line in stream:
            if line.startswith("#") or not line.strip():
                continue
            name, value = line.split()
            if prefixes and not name.startswith(prefixes):
                continue
            if name in values:
                raise ValueError(f"Duplicate column {name} in {path}")
            values[name] = float(value)
            if not math.isfinite(values[name]):
                raise ValueError(f"Non-finite column {name} in {path}")
    return values


@contextmanager
def checked_model(bundle, meta, args):
    with TemporaryDirectory() as tmp, gp.Env(empty=True) as env:
        path = Path(tmp) / "s1.mps"
        with gzip.open(bundle / "s1.mps.gz", "rb") as src, path.open("wb") as dst:
            shutil.copyfileobj(src, dst)
        if digest(path) != meta["mps_sha256"]:
            raise ValueError("Model fingerprint differs from bundle.json")
        check = _FullCheck(_read_highs(path, {"output_flag": False}).getLp())
        env.setParam("OutputFlag", 0)
        env.start()
        with gp.read(str(path), env=env) as model:
            variables = model.getVars()
            names = model.getAttr("VarName", variables)
            if len(names) != len(check.names) or set(names) != check.columns.keys():
                raise ValueError("Gurobi and the independent MPS reader disagree on columns")
            check_order = np.array([check.columns[n] for n in names])
            model.Params.Threads = args.threads
            model.Params.SoftMemLimit = args.memory_gb
            model.Params.IntFeasTol = INTEGER_TOLERANCE
            model.Params.OutputFlag = 1
            yield model, variables, names, check, check_order


def certified_vector(path, check):
    values = read_solution(path)
    if values.keys() != check.columns.keys():
        raise ValueError(f"Expected the complete set of new-model columns in {path}")
    x = np.fromiter((values[n] for n in check.names), dtype=float, count=len(values))
    cost = check.cost_if_feasible(x)
    if cost is None:
        raise ValueError(f"Saved solution violates original MPS rows, bounds or integrality: {path}")
    return x, cost


def repair_assets(model, variables, old, scope):
    """Transfer selected integers only. Reoptimise all other decisions."""
    kinds = {"yr": ("y", "r"), "yrz": ("y", "r", "z"),
             "all": ("y", "r", "z", "mix_bit", "send_eor")}[scope]
    path = read_solution(old, tuple(k+"(" for k in kinds))
    selected = {}
    domains = model.getAttr("VType", variables)
    for j, kind in enumerate(domains):
        if kind == gp.GRB.CONTINUOUS:
            continue
        v = variables[j]
        if asset(v.VarName)[0] in kinds:
            selected[v.VarName] = v
    if not selected or set(selected) != set(path):
        raise ValueError(f"Historical {scope} columns do not match target selected assets "
                         f"(missing={len(selected.keys()-path.keys())}, extra={len(path.keys()-selected.keys())})")
    values = {name: binary(path[name], v.LB, v.UB, name) for name, v in selected.items()}
    for name, v in selected.items():
        v.LB = v.UB = values[name]
    return values


def prepare(bundle, meta, args):
    old = args.repair_from.resolve()
    audit = old.parent / "audit_local.json"
    if audit.is_file():
        evidence = json.loads(audit.read_text())
        source_hash = evidence["solution_sha256"]
        source_cost = evidence["objective_kCNY"]
    elif (old.parent / "freeze_audit.json").is_file():
        evidence = json.loads((old.parent / "freeze_audit.json").read_text())
        source_hash = evidence["source_solution_sha256"]
        source_cost = evidence["matrix99"]["recalculated_kCNY"]
    else:
        evidence = json.loads((old.parent / "summary.json").read_text())
        source_hash = evidence["solution_sha256"]
        source_cost = evidence["verified_upper_kCNY"]
    if not math.isfinite(source_cost) or digest(old) != source_hash:
        raise ValueError("Historical solution checksum differs from its feasibility audit")
    dest = bundle / "warm_start"
    if dest.exists():
        existing = json.loads((dest / "summary.json").read_text())
        if (existing["model_sha256"] != meta["mps_sha256"]
                or existing["source_sha256"] != source_hash
                or existing.get("repair_scope") != args.repair_scope
                or digest(dest / "verified.sol") != existing["solution_sha256"]):
            raise ValueError(f"Existing repaired start differs. Select a separate bundle: {dest}")
        print(f"Already prepared {dest / 'verified.sol'}")
        return
    with TemporaryDirectory(dir=bundle, prefix="repair-") as staging:
        out = Path(staging) / "warm_start"
        out.mkdir()
        with checked_model(bundle, meta, args) as (m, vs, names, check, order):
            m.Params.LogFile = str(out / "repair.log")
            path = repair_assets(m, vs, old, args.repair_scope)
            m.Params.TimeLimit = args.seconds
            m.optimize()
            if not m.SolCount:
                raise RuntimeError(f"Could not repair asset path. Gurobi status {m.Status}")
            m.write(str(out / "verified.sol"))
            x, cost = certified_vector(out / "verified.sol", check)
            if abs(cost - m.ObjVal) > .01:
                raise ValueError("Recomputed objective differs from Gurobi")
            if any(abs(x[check.columns[n]] - path[n]) > INTEGER_TOLERANCE for n in path):
                raise ValueError("Saved dispatch changed a historical integer decision")
            row_values = check.matrix @ x
            report = dict(model_sha256=meta["mps_sha256"], solution_sha256=digest(out / "verified.sol"),
                          source_sha256=source_hash, source_objective_kCNY=source_cost,
                          fixed_assets=len(path), repair_scope=args.repair_scope,
                          bound_scope="restricted_candidate_only", verified_upper_kCNY=cost, status=m.Status,
                          seconds=m.Runtime, rows=m.NumConstrs, columns=m.NumVars,
                          max_row_violation=float(max(0., (row_values-check.row_upper).max(),
                                                      (check.row_lower-row_values).max())),
                          max_bound_violation=float(max(0., (check.lower-x).max(), (x-check.upper).max())),
                          max_integrality_violation=float(np.abs(x[check.integer]-np.rint(x[check.integer])).max()))
            write_summary(out, report)
        out.rename(dest)
    print(f"Repaired seed: {dest / 'verified.sol'} ({cost:.6f} kCNY)")


def solve(bundle, meta, args):
    start = (args.start or bundle / "warm_start/verified.sol").resolve()
    if not start.is_file() and args.start is None:
        raise FileNotFoundError(f"No verified start for {bundle}. Run this entry point with "
                                "--prepare-only and the same bundle before solving.")
    seed_meta = json.loads((start.parent / "summary.json").read_text())
    if seed_meta["model_sha256"] != meta["mps_sha256"] or digest(start) != seed_meta["solution_sha256"]:
        raise ValueError("Warm-start solution or matrix fingerprint differs from its certificate")
    with checked_model(bundle, meta, args) as (m, vs, names, check, order):
        x, upper = certified_vector(start, check)
        if not math.isclose(upper, seed_meta["verified_upper_kCNY"], rel_tol=0., abs_tol=OBJECTIVE_TOLERANCE):
            raise ValueError("Saved start cost does not match its verified objective")
        m.setAttr("Start", vs, x[order].tolist())
        runs = bundle / "runs"
        runs.mkdir(exist_ok=True)
        out = Path(mkdtemp(prefix="gurobi_", dir=runs))
        print(f"Results: {out}\nFull MIP start: {upper:.6f} kCNY", flush=True)
        shutil.copyfile(start, out / "verified.sol")
        report = dict(model_sha256=meta["mps_sha256"], solution_sha256=digest(start),
                      start_cost_kCNY=upper, verified_upper_kCNY=upper,
                      bound_scope="unrestricted asset decisions for the supplied MPS",
                      af_release_retained_mass_fraction=meta.get("af_release_retained_mass_fraction"))
        write_summary(out, report)
        m.Params.LogFile = str(out / "gurobi.log")
        m.Params.NodefileDir = str(out)
        m.Params.NodefileStart = .5
        m.Params.MIPFocus = 3
        m.Params.Method = 2
        m.Params.MIPGap = args.gap if args.gap_abs_kcny is None else 0.
        if args.gap_abs_kcny is not None:
            m.Params.MIPGapAbs = args.gap_abs_kcny
        report.update(relative_target=m.Params.MIPGap, absolute_target_kCNY=m.Params.MIPGapAbs)
        m.Params.TimeLimit = args.seconds
        m.optimize()
        report.update(status=m.Status, nodes=m.NodeCount, seconds=m.Runtime)
        if m.SolCount and m.ObjVal < upper:
            candidate = out / "candidate.sol"
            m.write(str(candidate))
            try:
                _, cost = certified_vector(candidate, check)
                if abs(cost - m.ObjVal) > .01:
                    raise ValueError("Saved incumbent objective differs from Gurobi")
                if cost < upper:
                    upper = cost
                    candidate.replace(out / "verified.sol")
                    report["solution_sha256"] = digest(out / "verified.sol")
            except ValueError as exc:
                report["candidate_verification_error"] = str(exc)
        report["verified_upper_kCNY"] = upper
        if m.Status in (gp.GRB.OPTIMAL, gp.GRB.TIME_LIMIT, gp.GRB.MEM_LIMIT, gp.GRB.INTERRUPTED):
            bound = m.ObjBoundC
            if abs(bound) < gp.GRB.INFINITY:
                if bound > upper + OBJECTIVE_TOLERANCE:
                    raise ValueError("Full solve bound exceeds verified upper cost")
                width = max(0., upper-bound)
                report.update(lower_kCNY=min(bound, upper), gap_abs_kCNY=width)
                if upper or not width:
                    report["certified_gap"] = width/abs(upper) if upper else 0.
        write_summary(out, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))


def find_first_incumbent(bundle, meta, args):
    runs = bundle / "runs"
    runs.mkdir(exist_ok=True)
    out = Path(mkdtemp(prefix="cold_seed_", dir=runs))
    print(f"Stage 1: cold-start feasibility search; log: {out / 'gurobi.log'}", flush=True)
    with checked_model(bundle, meta, args) as (model, _, _, check, _):
        model.Params.LogFile = str(out / "gurobi.log")
        model.Params.MIPFocus = 1
        model.Params.SolutionLimit = 1
        model.Params.FeasibilityTol = 1e-8
        model.Params.IntFeasTol = 1e-8
        model.Params.NodefileDir = str(out)
        model.Params.NodefileStart = .5
        model.Params.TimeLimit = args.seed_seconds
        model.optimize()
        report = dict(model_sha256=meta["mps_sha256"], start_method="cold",
                      status=model.Status, seconds=model.Runtime, solution_count=model.SolCount)
        write_summary(out, report)
        if not model.SolCount:
            raise SystemExit(f"No incumbent found in stage 1. See {out / 'gurobi.log'}")
        candidate = out / "candidate.sol"
        model.write(str(candidate))
        _, upper = certified_vector(candidate, check)
        if abs(upper - model.ObjVal) > .01:
            raise ValueError("Recomputed cold-start objective differs from Gurobi")
        path = out / "verified.sol"
        candidate.replace(path)
        report.update(solution_sha256=digest(path), verified_upper_kCNY=upper)
        write_summary(out, report)
    print(f"Stage 2: starting with verified incumbent {upper:.6f} kCNY", flush=True)
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=DEFAULT_BUNDLE)
    parser.add_argument("--prepare-only", action="store_true", help="repair audited historical integer choices on the target matrix")
    parser.add_argument("--repair-scope", choices=("yr", "yrz", "all"), default="yrz",
                        help="yrz leaves capture mix and storage type free, yr also frees CCS")
    parser.add_argument("--cold-start", action="store_true", help="find a new incumbent, then optimize from it")
    parser.add_argument("--seed-seconds", type=float, help="cold-start search budget, additional to --seconds (default: 1200)")
    parser.add_argument("--repair-from", type=Path, help="Audited source .sol supplying the historical asset path")
    parser.add_argument("--start", type=Path, help="Same-matrix verified.sol with its sibling summary.json")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--memory-gb", type=float, default=10)
    parser.add_argument("--gap-abs-kcny", type=float, help="absolute cost gap, disables relative stopping")
    parser.add_argument("--gap", type=float, default=.005)
    parser.add_argument("--seconds", type=float, default=3600)
    args = parser.parse_args()
    if args.gap_abs_kcny is not None and (not math.isfinite(args.gap_abs_kcny) or args.gap_abs_kcny <= 0):
        parser.error("Expected a positive finite cost gap")
    if args.prepare_only and args.start or not args.prepare_only and (args.repair_from or args.repair_scope != "yrz"):
        parser.error("--repair-from/--repair-scope require --prepare-only, without --start")
    if args.cold_start and (args.prepare_only or args.repair_from or args.start):
        parser.error("--cold-start requires an independent first-stage search")
    if args.seed_seconds is not None and (not args.cold_start or not math.isfinite(args.seed_seconds) or args.seed_seconds <= 0):
        parser.error("--seed-seconds requires --cold-start and a finite positive value")
    if (not all(math.isfinite(z) and z > 0 for z in (args.threads, args.seconds, args.memory_gb))
            or not 0 <= args.gap < 1):
        parser.error("Require positive resource limits and a relative gap in [0, 1)")
    bundle = args.bundle.resolve()
    if not (bundle / "bundle.json").is_file():
        parser.error(f"Missing {bundle}/bundle.json. Export the target matrix with "
                     f"export_rcr_s1_highs_cold.py {bundle} --readback")
    meta = json.loads((bundle / "bundle.json").read_text())
    from export_rcr_s1_highs_cold import validate_central_bundle
    validate_central_bundle(meta)
    if args.prepare_only:
        if args.repair_from is None:
            args.repair_from = FROZEN_W1 if meta.get("fleet") == WORKING_FLEET_NAME else OLD_BEST
        prepare(bundle, meta, args)
    else:
        if args.cold_start:
            if args.seed_seconds is None:
                args.seed_seconds = 1200
            args.start = find_first_incumbent(bundle, meta, args)
        solve(bundle, meta, args)
