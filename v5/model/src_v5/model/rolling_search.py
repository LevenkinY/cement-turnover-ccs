"""Rolling Gurobi neighbourhoods followed by the original, unrestricted target.

Only a candidate's *upper* bound survives a local round. All columns, including
shipment arcs, participate in every round. A fixed-path target such as S5 keeps
all its original restrictions, including any columns removed by the MPS writer.
"""
from collections import Counter
from hashlib import file_digest
import json
import math
from pathlib import Path
import random
import re
from tempfile import mkdtemp
from time import monotonic
from types import SimpleNamespace

import numpy as np

from src_v5.counterfactual import validate_reference_incumbent
from .af_projection import FEASIBILITY_TOLERANCE, INTEGER_TOLERANCE

OBJECTIVE_TOLERANCE = .1  # kCNY, independent objective recomputation
ASSET = re.compile(r"(y|r|z|send_eor|mix_bit)\((\d+)_(\d+)(?:_(\d+))?\)")
BATCH = 100_000


def digest(path):
    with Path(path).open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def _chunks(variables):
    for i in range(0, len(variables), BATCH):
        yield i, variables[i:i+BATCH]


def _numeric(model, variables, attr):
    out = np.empty(len(variables))
    for i, batch in _chunks(variables):
        out[i:i+len(batch)] = model.getAttr(attr, batch)
    return out


def asset(name):
    m = ASSET.fullmatch(name)
    if not m or (m[1] == "mix_bit") != (m[4] is not None):
        raise ValueError(f"Unrecognised integer decision: {name}")
    return m[1], int(m[2]), int(m[3])


def binary(value, lower, upper, name):
    value = float(value)
    if not math.isfinite(value) or abs(value-round(value)) > INTEGER_TOLERANCE:
        raise ValueError(f"Invalid integer value for {name}: {value}")
    value = round(value)
    if value not in (0, 1) or not lower <= value <= upper:
        raise ValueError(f"Asset value outside target bounds: {name}")
    return value


class Columns:
    """Index millions of routes with one integer array, not Python strings."""
    def __init__(self, model, variables):
        self.core = {}
        self.routes = np.full(len(variables), -1, dtype=np.int32)
        self.integers = {}
        for offset, batch in _chunks(variables):
            types = model.getAttr("VType", batch)
            for j, name in enumerate(model.getAttr("VarName", batch)):
                pos = offset+j
                if name.startswith("routes_x("):
                    k = int(name[9:-1])
                    if not 0 <= k < len(variables) or self.routes[k] >= 0 or name != f"routes_x({k})":
                        raise ValueError(f"Duplicate or invalid route {name}")
                    self.routes[k] = pos
                else:
                    if name in self.core:
                        raise ValueError(f"Duplicate MPS column {name}")
                    self.core[name] = pos
                if types[j] != "C":
                    if types[j] not in {"B", "I"}:
                        raise ValueError(f"Unsupported variable domain for {name}")
                    self.integers[pos] = asset(name)

    def lookup(self, name):
        if not name.startswith("routes_x("):
            return self.core.get(name)
        k = int(name[9:-1])
        if 0 <= k < len(self.routes) and self.routes[k] >= 0 and name == f"routes_x({k})":
            return int(self.routes[k])
        return None


class OriginalMatrix:
    """Evaluate the unpresolved MPS rows in SciPy, independently of solver slacks."""
    def __init__(self, model, variables, cols):
        if (model.ModelSense != 1 or model.NumObj != 1 or model.NumQNZs or model.NumSOS
                or model.NumGenConstrs or model.NumQConstrs or model.NumPWLObjVars):
            raise ValueError("Rolling search requires a single linear cost minimisation")
        self.matrix = model.getA()
        self.lower = _numeric(model, variables, "LB")
        self.upper = _numeric(model, variables, "UB")
        self.cost = _numeric(model, variables, "Obj")
        self.offset = model.ObjCon
        self.idx = np.array(list(cols.integers), dtype=np.int32)
        if (self.lower[self.idx] < 0).any() or (self.upper[self.idx] > 1).any():
            raise ValueError("Only binary asset decisions are supported")
        rhs = np.asarray(model.getAttr("RHS"))
        sense = np.asarray(model.getAttr("Sense"))
        self.row_lower = np.where(sense == "<", -np.inf, rhs)
        self.row_upper = np.where(sense == ">", np.inf, rhs)

    def verify(self, x, reported):
        if x.shape != self.cost.shape or not np.isfinite(x).all() or not math.isfinite(reported):
            raise ValueError("Invalid incumbent or objective")
        lhs = self.matrix @ x
        z = x[self.idx]
        row = float(max(0., np.max(lhs-self.row_upper, initial=0), np.max(self.row_lower-lhs, initial=0)))
        bound = float(max(0., np.max(x-self.upper, initial=0), np.max(self.lower-x, initial=0)))
        integer = float(np.max(np.abs(z-np.rint(z)), initial=0.))
        cost = float(self.cost @ x + self.offset)
        if not np.isfinite(lhs).all() or row > FEASIBILITY_TOLERANCE or bound > FEASIBILITY_TOLERANCE or integer > INTEGER_TOLERANCE:
            raise ValueError(f"Original target violations: row={row}, bound={bound}, integer={integer}")
        if not math.isclose(cost, reported, rel_tol=0., abs_tol=OBJECTIVE_TOLERANCE):
            raise ValueError(f"Original target objective {cost} differs from {reported}")
        return dict(verified_upper_kCNY=cost, max_row_violation=row, max_bound_violation=bound,
                    max_integrality_violation=integer, objective_difference_kCNY=abs(cost-reported))


def _full_start(path, model_hash, cols, check):
    path = Path(path)
    record = json.loads((path.parent / "summary.json").read_text())
    if record["model_sha256"] != model_hash or record["solution_sha256"] != digest(path):
        raise ValueError("Full start has a different matrix or solution checksum")
    x = np.full(len(check.cost), np.nan)
    with path.open() as source:
        for line in source:
            if not line.strip() or line.startswith("#"):
                continue
            name, value = line.split()
            pos = cols.lookup(name)
            if pos is None or not np.isnan(x[pos]) or not math.isfinite(float(value)):
                raise ValueError(f"Unknown, duplicate or non-finite start entry: {name}")
            x[pos] = float(value)
    return x, check.verify(x, record["verified_upper_kCNY"])


def _asset_hints(path, builder, free, check):
    data = json.loads(Path(path).read_text())
    validate_reference_incumbent(data)
    source_config = data.get("effective_config", {})
    anchor = builder.data.get("turnover_anchor_sha256")
    if not anchor or source_config.get("turnover_anchor_sha256") != anchor:
        raise ValueError("Asset seed differs from the current turnover anchor")
    plants = data["plants"]
    if set(plants) != {str(i) for i in builder.I}:
        raise ValueError("Asset seed line IDs differ from target")
    hints = {}
    for pos, (kind, line, period) in free.items():
        if kind in ("y", "r", "z"):
            year = builder.years[period]
            val = plants[str(line)][kind][str(year)]
            hints[pos] = binary(val, check.lower[pos], check.upper[pos], (line, year, kind))
    return hints


def _peers(builder, centre, mode):
    """Identify neighbours using only the target's actual candidate networks."""
    if mode == "shared_source":
        competitors = set()
        for net in getattr(builder.model, "cell_networks", ()):
            if net.key[0] != builder.province_map[centre]:
                continue
            ids = net.kilns[net.kiln]
            origins = net.cell[ids == centre]
            if len(origins):
                competitors.update(map(int, np.unique(ids[np.isin(net.cell, origins)])))
        if competitors:
            return competitors
    if mode == "shared_sink":
        peers = set()
        for arcs in (getattr(builder, "ps_dsa", ()), getattr(builder, "ps_eor", ())):
            targets = {s for i, s in arcs if i == centre}
            peers.update(i for i, s in arcs if s in targets)
        if peers:
            return peers
    if mode == "coverage":
        return set()
    return {i for i in builder.I if builder.province_map[i] == builder.province_map[centre]}


def choose_lines(builder, free, best, hints, seen, rng, round_id, size):
    lines = sorted({i for _, i, _ in free.values()})
    changed = {free[j][1] for j, value in hints.items() if round(best[j]) != value}
    mode = ("coverage", "shared_source", "shared_sink", "province")[round_id % 4]
    if mode == "province" and changed:
        mode = "seed_difference"
    candidates = sorted(changed) if mode == "seed_difference" else lines
    centre = min(candidates, key=lambda i: (seen[i], rng.random()))
    peers = changed if mode == "seed_difference" else _peers(builder, centre, mode)
    order = sorted(lines, key=lambda i: (i != centre, i not in peers, seen[i], rng.random()))
    chosen = order[:size]
    seen.update(chosen)
    return chosen, mode


class Result:
    """Minimal immutable access to the best verified point after closing Gurobi."""
    def __init__(self, cols, x, report):
        self.cols, self.x = cols, x
        self.SolCount = int(x is not None)
        self.ObjVal = report.get("verified_upper_kCNY")
        self.Runtime = report["solver_seconds"]
        final = report["phases"][-1]
        self.NodeCount, self.IterCount = final["nodes"], final["iterations"]
        if "lower_kCNY" in report:
            self.ObjBound = report["lower_kCNY"]
            if "certified_gap" in report:
                self.MIPGap = report["certified_gap"]

    def getVarByName(self, name):
        pos = self.cols.lookup(name)
        return None if pos is None else SimpleNamespace(X=self.x[pos])


def _save(out, report):
    path = out / "summary.tmp"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+"\n")
    path.replace(out / "summary.json")


def _write_point(out, model, variables, x):
    path = out / "candidate.sol"
    with path.open("w") as stream:
        for offset, batch in _chunks(variables):
            for i, name in enumerate(model.getAttr("VarName", batch)):
                stream.write(f"{name} {x[offset+i]:.17g}\n")
    path.replace(out / "verified.sol")
    return digest(out / "verified.sol")


def solve_rolling(builder, path, opts, outdir, args):
    """Single MPS read. The time budget counts each optimiser call's Runtime.

    Export, verification and checkpoint I/O are measured separately. As with a
    normal Gurobi run, finalisation can exceed a specified TimeLimit slightly.
    """
    import gurobipy as gp

    start = monotonic()
    total = float(opts["TimeLimit"])
    seed_cap = args.asset_seconds if args.asset_seconds is not None else args.lns_seed_seconds
    if seed_cap is None:
        seed_cap = min(600., total/6)
    if not (math.isfinite(total) and 0 < seed_cap <= total/2):
        raise ValueError("Require a positive finite budget and at most half for seed search")
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    out = Path(mkdtemp(prefix="rolling_", dir=outdir))
    print(f"Rolling search records: {out}", flush=True)
    report = dict(model_sha256=digest(path), directory=out.name, phases=[], solver_seconds=0.,
                  time_limit_s=total, seed_budget_s=seed_cap, seed=args.lns_seed,
                  planned_rounds=args.lns_rounds, lines_per_round=args.lns_lines,
                  round_limit_s=args.lns_round_seconds, gurobi_version=gp.gurobi.version(),
                  budget_basis="sum of Gurobi runtimes; export, verification and file I/O excluded")
    for key in ("review_base_sha256", "scenario_settings_sha256", "turnover_anchor_sha256",
                "model_code_sha256", "model_input_sha256"):
        if key in builder.data:
            report[key] = builder.data[key]
    with gp.Env(empty=True) as env:
        env.setParam("OutputFlag", 0)
        env.start()
        with gp.read(str(path), env=env) as model:
            for key, value in opts.items():
                if key != "tee":
                    model.setParam(key, value)
            model.Params.LogToConsole = int(bool(opts.get("tee", False)))
            model.Params.LogFile = str(out / "gurobi.log")
            model.Params.OutputFlag = 1
            model.Params.NodefileDir = str(out)
            model.Params.Seed = args.lns_seed
            # Candidate acceptance has a stricter integer test than Gurobi's default.
            model.Params.IntFeasTol = min(model.Params.IntFeasTol, INTEGER_TOLERANCE)
            keys = ("MIPFocus", "SolutionLimit", "MIPGap", "MIPGapAbs")
            original_params = {k: getattr(model.Params, k) for k in keys}
            variables = model.getVars()
            cols = Columns(model, variables)
            check = OriginalMatrix(model, variables, cols)
            free = {j: info for j, info in cols.integers.items() if check.lower[j] < check.upper[j]}
            if not {i for _, i, _ in free.values()}.issubset(builder.I):
                raise ValueError("Integer decisions do not belong to the current roster")
            indices = list(free)
            discrete = [variables[j] for j in indices]
            lower, upper = check.lower[indices].tolist(), check.upper[indices].tolist()
            fingerprint = model.Fingerprint
            report.update(rows=model.NumConstrs, columns=model.NumVars, nonzeros=int(model.DNumNZs),
                          original_fingerprint=fingerprint, original_free_integers=len(free),
                          integer_classes=dict(Counter(k for k, _, _ in free.values())),
                          original_parameters=original_params, threads=model.Params.Threads)
            best, hints = None, {}
            if args.lns_start:
                best, verification = _full_start(args.lns_start, report["model_sha256"], cols, check)
                report.update(verification, source_sha256=digest(args.lns_start), start_method="verified_full")
            elif args.asset_seed:
                hints = _asset_hints(args.asset_seed, builder, free, check)
                report.update(source_sha256=digest(args.asset_seed), start_method="asset_hint", hints=len(hints))
            else:
                report["start_method"] = "cold"
            report["setup_seconds"] = monotonic()-start
            _save(out, report)

            def phase(name, cap, fixed, chosen=None):
                nonlocal best
                final = name == "full_target"
                model.reset(1)  # drop old starts, branching information and hints
                lo, hi = lower.copy(), upper.copy()
                for k, j in enumerate(indices):
                    if j in fixed:
                        lo[k] = hi[k] = fixed[j]
                if discrete:
                    model.setAttr("LB", discrete, lo)
                    model.setAttr("UB", discrete, hi)
                model.update()
                if final:
                    if (fixed or model.Fingerprint != fingerprint
                            or (discrete and (model.getAttr("LB", discrete) != lower
                                              or model.getAttr("UB", discrete) != upper))):
                        raise RuntimeError("Full target was not restored after neighbourhood search")
                    report.update(final_fingerprint=model.Fingerprint, restored_original_matrix=True,
                                  bound_scope="full_target")
                for k, v in original_params.items():
                    model.setParam(k, v)
                model.Params.TimeLimit = cap
                if not final:
                    model.Params.MIPFocus = 1
                    if best is None:
                        model.Params.SolutionLimit = 1
                        for j, value in hints.items():
                            variables[j].VarHintVal = value
                    else:
                        model.Params.MIPGap = model.Params.MIPGapAbs = 0.
                if best is not None:
                    for offset, batch in _chunks(variables):
                        model.setAttr("Start", batch, best[offset:offset+len(batch)].tolist())
                info = dict(stage=name, seconds_limit=cap, temporary_fixes=len(fixed),
                            accepts_bound=final, full_start=best is not None)
                if chosen is not None:
                    info["released_lines"] = chosen
                print(f"  {name}: {len(fixed)} temporary fixes, {cap:.2f}s", flush=True)

                def progress(m, where):
                    if where == gp.GRB.Callback.MIPSOL and "first_incumbent_s" not in info:
                        info["first_incumbent_s"] = m.cbGet(gp.GRB.Callback.RUNTIME)
                    elif where == gp.GRB.Callback.MIP and "first_branch_s" not in info:
                        if m.cbGet(gp.GRB.Callback.MIP_NODCNT) > 1:
                            info["first_branch_s"] = m.cbGet(gp.GRB.Callback.RUNTIME)

                model.optimize(progress)
                report["solver_seconds"] += model.Runtime
                info.update(status=model.Status, seconds=model.Runtime, nodes=model.NodeCount,
                            iterations=model.IterCount, solutions=model.SolCount, work=model.Work,
                            peak_solver_memory_gb=model.MaxMemUsed)
                report["phases"].append(info)
                if model.SolCount:
                    candidate = _numeric(model, variables, "X")
                    try:
                        stats = check.verify(candidate, model.ObjVal)
                        if any(abs(candidate[j]-value) > INTEGER_TOLERANCE for j, value in fixed.items()):
                            raise ValueError("Candidate changed a temporarily fixed integer")
                    except ValueError as error:
                        info["rejection"] = str(error)
                    else:
                        cost = stats["verified_upper_kCNY"]
                        info.update(stats)
                        if best is None or cost < report["verified_upper_kCNY"]:
                            best = candidate
                            report.update(stats, best_stage=len(report["phases"])-1)
                            # Save the first viable point before potentially expensive rounds.
                            if "solution_sha256" not in report:
                                report["solution_sha256"] = _write_point(out, model, variables, best)
                            else:
                                # A previous checkpoint must never certify a newer incumbent.
                                report.pop("solution_sha256")
                if best is not None:
                    info["best_kCNY"] = report["verified_upper_kCNY"]
                report["elapsed_seconds"] = monotonic()-start
                _save(out, report)

            if best is None:
                tried = set()
                for mode, share in (("yrz", 1/3), ("yr", 1/2), ("", 1.)):
                    fixed = {j: v for j, v in hints.items() if free[j][0] in mode}
                    if (mode and not fixed) or tuple(fixed) in tried:
                        continue
                    tried.add(tuple(fixed))
                    cap = min(seed_cap*share, seed_cap-report["solver_seconds"])
                    if cap <= 0:
                        break
                    phase("seed_"+(mode or "free"), cap, fixed)
                    if best is not None or model.Status in (gp.GRB.INTERRUPTED, gp.GRB.MEM_LIMIT):
                        break

            rng, seen = random.Random(args.lns_seed), Counter()
            for iteration in range(args.lns_rounds):
                cap = min(args.lns_round_seconds, total/2-report["solver_seconds"])
                if best is None or not free or cap <= 0:
                    break
                chosen, mode = choose_lines(builder, free, best, hints, seen, rng, iteration, args.lns_lines)
                fixed = {j: round(best[j]) for j, (_, line, _) in free.items() if line not in chosen}
                if not fixed:  # This would duplicate the unrestricted solve.
                    break
                phase("local_"+mode, cap, fixed, chosen)
                if model.Status in (gp.GRB.INTERRUPTED, gp.GRB.MEM_LIMIT):
                    break
            report["line_coverage"] = len(seen)
            builder._last_mip_start_applied = len(variables) if best is not None else 0
            phase("full_target", max(.001, total-report["solver_seconds"]), {})
            report["status"] = model.Status
            if best is not None:
                if model.Status in (gp.GRB.INFEASIBLE, gp.GRB.INF_OR_UNBD, gp.GRB.UNBOUNDED):
                    raise RuntimeError("Full solve contradicts an independently verified incumbent")
                upper_cost = report["verified_upper_kCNY"]
                if model.Status in (gp.GRB.OPTIMAL, gp.GRB.TIME_LIMIT, gp.GRB.MEM_LIMIT,
                                    gp.GRB.INTERRUPTED, gp.GRB.WORK_LIMIT, gp.GRB.NODE_LIMIT):
                    lower_cost = model.ObjBoundC
                    if abs(lower_cost) < gp.GRB.INFINITY:
                        if lower_cost > upper_cost + OBJECTIVE_TOLERANCE:
                            raise ValueError("Full target bound exceeds the verified upper bound")
                        width = max(0., upper_cost-lower_cost)
                        report.update(lower_kCNY=min(lower_cost, upper_cost), gap_abs_kCNY=width)
                        if upper_cost or not width:
                            report["certified_gap"] = width/abs(upper_cost) if upper_cost else 0.
                if "solution_sha256" not in report:
                    report["solution_sha256"] = _write_point(out, model, variables, best)
            report["elapsed_seconds"] = monotonic()-start
            _save(out, report)
            status = {gp.GRB.INFEASIBLE: "infeasible", gp.GRB.TIME_LIMIT: "timeLimit",
                      gp.GRB.UNBOUNDED: "unbounded"}.get(model.Status, "unknown")
            if best is not None:
                if model.Status == gp.GRB.OPTIMAL and "lower_kCNY" in report and "rejection" not in report["phases"][-1]:
                    status = "optimal"
                elif status != "timeLimit":
                    status = "feasible"
            builder.rolling_report = report
            builder._gm = Result(cols, best, report)
            builder._solve_status = status
            return SimpleNamespace(solver=SimpleNamespace(status=status, termination_condition=status),
                                   _objval=builder._gm.ObjVal)
