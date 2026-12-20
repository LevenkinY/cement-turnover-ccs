"""Search with legal, reserved AF shares; certify and polish on the unrestricted MPS."""
from collections import defaultdict
from contextlib import contextmanager
from hashlib import file_digest
import json
from math import fsum, isfinite
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from time import monotonic
from types import SimpleNamespace

import highspy
import numpy as np
from pyomo.environ import ConstraintList, quicksum
from scipy.optimize import linprog
from scipy.sparse import coo_matrix, vstack

from .af_projection import _FullCheck, _burn, _check, _read_highs
from .af_release import _possible_receivers, release_factor
from .final_builder import _HighsResultAdapter


class ReferenceDeliveryError(ValueError):
    """A reference burn has no usable allocation at decomposition tolerance."""


def _reserved_shares(groups, need):
    """Decompose a feasible reference burn into withdrawals from released groups."""
    if not need:
        return {}
    receivers = {i: k for k, i in enumerate(need)}
    links = [(k, i) for k, (members, _, release) in enumerate(groups) if release > 0
             for i in members if i in receivers]
    if not links:
        raise ReferenceDeliveryError("Reference AF deficits have no eligible released supply")
    pos = np.arange(len(links))
    unit = np.ones(len(links))
    source = coo_matrix((unit, ([k for k, _ in links], pos)), shape=(len(groups), len(pos)))
    dest = coo_matrix((unit, ([receivers[i] for _, i in links], pos)), shape=(len(need), len(pos)))
    result = linprog(np.zeros(len(pos)), A_ub=source, b_ub=[g[2] for g in groups],
                     A_eq=dest, b_eq=list(need.values()), bounds=(0, None), method="highs")
    if not result.success:
        raise ReferenceDeliveryError(f"Reference AF allocation cannot be decomposed: {result.message}")
    assigned = defaultdict(dict)
    for (k, i), amount in zip(links, result.x):
        if amount > 0:
            assigned[k][i] = amount / groups[k][2]
    return assigned


def _reference_value(start, m, name, i, t):
    key = f"{name}({i}_{t})"
    if key in start:
        return start[key]
    variable = getattr(m, name)[i, t]
    if variable.fixed:
        return float(variable.value)
    raise ValueError(f"Reference is missing the free AF model column {key}")


@contextmanager
def contract_rows(builder, start=None):
    m = builder.model
    periods = tuple(builder.T)[1:]
    possible = _possible_receivers(m, builder.data["af_eoy_eligible_ids"], periods, builder.T)
    active = [row for c in builder._af_release_channels.values() for row in c.rows if row.active]
    m.af_reserved_burn = ConstraintList()
    try:
        for row in active:
            row.deactivate()
        for (province, fuel), channel in builder._af_release_channels.items():
            shares = builder.data["af_share_" + fuel]
            for t in periods:
                eligible = possible[t].intersection(channel.kilns)
                pool = builder.data["af_alloc_" + fuel].get((province, builder.years[t]), 0.)
                on, need = set(), {}
                if start is not None:
                    for i in eligible:
                        if _reference_value(start, m, "y", i, t) < .5:
                            continue
                        on.add(i)
                        bio = _reference_value(start, m, "af_bio", i, t)
                        burn = bio if fuel == "bio" else _reference_value(start, m, "af_supply", i, t) - bio
                        deficit = burn - pool * shares[i]
                        if deficit > 1e-8:
                            need[i] = deficit
                fraction = channel.first_period_fraction
                previous = set()
                if fraction < 1 and start is not None:
                    previous = {i for i in channel.kilns if _reference_value(start, m, "y", i, t-1) >= .5}
                groups = []
                for local, source in ((False, channel.sources), (True, channel.site_sources)):
                    for g, donors, *_ in source:
                        members = eligible.intersection(g)
                        if not members:
                            continue
                        available = fsum(w * release_factor(int(j in on), int(j in previous), fraction, local)
                                         for j, w in donors.items())
                        groups.append((members, (donors, local), pool * available))
                assigned = _reserved_shares(groups, need)
                coeff = defaultdict(lambda: defaultdict(float))
                for k, (members, (donors, local), _) in enumerate(groups):
                    reserved = assigned.get(k, {})
                    used = fsum(reserved.values())
                    capacity = fsum(builder.cap[i] for i in members)
                    for i in members:
                        share = reserved.get(i, 0.) / max(1., used)
                        share += max(0., 1. - used) * builder.cap[i] / capacity
                        for j, w in donors.items():
                            coeff[i][j, local] += share * pool * w
                for i in sorted(eligible):
                    if fraction < 1:
                        released = quicksum(w * release_factor(m.y[j, t], m.y[j, t-1], fraction, local)
                                            for (j, local), w in coeff[i].items())
                    else:
                        released = quicksum(w * (1 - m.y[j, t]) if j in eligible else w
                                            for (j, _), w in coeff[i].items())
                    m.af_reserved_burn.add(_burn(m, fuel, i, t) <= pool * shares[i] * m.y[i, t] + released)
        from .af_freight import relaxed_freight
        with relaxed_freight(builder, builder._af_release_channels.values(), candidate=True):
            yield
    finally:
        m.del_component(m.af_reserved_burn)
        for row in active:
            row.activate()


def _values(model):
    return {v.VarName: float(v.X) for v in model.getVars()} if model.SolCount else {}


def _verified(check, values):
    if values.keys() != check.columns.keys():
        return None
    return check.cost_if_feasible(np.fromiter((values[n] for n in check.names), dtype=float))


_DELIVERY_COLUMNS = ("af_transfer(", "af_own_far_bio(", "af_own_far_wst(", "routes_x(", "af_haul(")


def _lift_deliveries(check, candidate, seconds):
    """Complete just the missing AF columns, then test every original constraint."""
    transfer = np.array([n.startswith(_DELIVERY_COLUMNS) for n in check.names])
    if not all(n in candidate for n, omitted in zip(check.names, transfer) if not omitted):
        return None, None
    x = np.array([candidate.get(n, 0.) for n in check.names])
    # The original routing inequalities permit unused supply. Restrict the LP
    # to their rows; asset and other matrix rows are checked after lifting.
    if not transfer.any():
        cost = check.cost_if_feasible(x)
        return (dict(zip(check.names, x)), cost) if cost is not None else (None, None)
    x[transfer] = 0.
    arcs = check.matrix[:, transfer].tocsr()
    used = np.flatnonzero(np.diff(arcs.indptr))
    arcs = arcs[used]
    fixed = (check.matrix @ x)[used]
    high = np.isfinite(check.row_upper[used])
    low = np.isfinite(check.row_lower[used])
    result = linprog(np.asarray(check.lp.col_cost_)[transfer],
        A_ub=vstack((arcs[high], -arcs[low]), format="csr"),
        b_ub=np.r_[check.row_upper[used][high] - fixed[high], fixed[low] - check.row_lower[used][low]],
        bounds=np.column_stack((check.lower[transfer], check.upper[transfer])),
        method="highs", options={"time_limit": seconds})
    if result.x is None:
        return None, None
    x[transfer] = result.x
    cost = check.cost_if_feasible(x)
    return (dict(zip(check.names, x)), cost) if cost is not None else (None, None)


def _digest(path):
    with Path(path).open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _seed_file(path, target=None):
    certificate = Path(path).parent / "summary.json"
    if certificate.is_file():
        evidence = json.loads(certificate.read_text())
        if (evidence.get("solution_sha256") != _digest(path) or
                (target is not None and evidence.get("model_sha256") != _digest(target))):
            raise ValueError("AF start differs from its solution or target certificate")
    values = {}
    with Path(path).open() as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            name, value = line.split()
            if name in values:
                raise ValueError(f"Duplicate start column {name}")
            values[name] = float(value)
            if not isfinite(values[name]):
                raise ValueError(f"Non-finite start column {name}")
    return values


def _save_seed(directory, values, cost, matrix):
    if directory is None:
        return
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    # One unique folder per invocation; publish its certificate only after the solution.
    out = Path(mkdtemp(prefix="af_verified_", dir=directory))
    path = out / "verified.sol"
    with path.open("w") as stream:
        stream.write(f"# Full-model feasible objective {cost:.17g} kCNY\n")
        for n, x in values.items():
            stream.write(f"{n} {x:.17g}\n")
    certificate = dict(verified_upper_kCNY=cost, model_sha256=_digest(matrix),
                       solution_sha256=_digest(path))
    (out / "summary.json").write_text(json.dumps(certificate, indent=2) + "\n")
    return str(path)


def solve_with_candidate(builder, full_path, solver, options, mip_start, budget, start_file, output):
    total = float(options["TimeLimit"])
    if not isfinite(total) or not 0 < budget < total:
        raise ValueError("AF candidate and redispatch budget must be between zero and the total time limit")
    cell_network = hasattr(builder.model, "routes")
    if not cell_network and not getattr(builder, "_af_release_channels", None):
        raise ValueError("AF candidate search requires a limited-release network")
    begin = monotonic()
    full = _read_highs(full_path, {"output_flag": False})
    check = _FullCheck(full.getLp())
    start = _seed_file(start_file, full_path) if start_file is not None else mip_start
    if start and hasattr(builder, "deliveries"):
        start = builder.deliveries.project_start(start, builder.T, complete=start_file is not None)
    upper = _verified(check, start) if start else None
    if start_file is not None and upper is None:
        raise ValueError("AF candidate start file is not feasible on the target full matrix")
    best = start if upper is not None else None
    report = dict(candidate_and_repair_budget_s=budget, full_columns=len(check.names),
                  lower_bound_scope="unrestricted full target MPS",
                  reference_upper_kCNY=upper, allocation="reference_and_capacity" if best else "capacity")
    builder.af_candidate_report = report
    with TemporaryDirectory() as temp:
        candidate = Path(temp) / "candidate.mps"
        try:
            if cell_network:
                # Exact matching has no reserved rights. Use the first budget for
                # a feasibility-focused solve, with the original transportation LP.
                report["allocation"] = "full_cell_matching"
                candidate = Path(full_path)
            else:
                with contract_rows(builder, best):
                    builder.model.write(str(candidate), io_options={"symbolic_solver_labels": True})
        except ReferenceDeliveryError as exc:
            # A full-matrix-feasible seed can have small residuals distributed over many arcs.
            # Preserve it for unrestricted search if fitting its exact delivery quotas fails.
            if best is None:
                raise
            report.update(candidate_status="skipped_reference_decomposition", detail=str(exc))
        candidate_time = .65 * (budget - (monotonic() - begin))
        stage_options = dict(options)
        if solver == "gurobi":
            stage_options.update(MIPFocus=1, NoRelHeurTime=0)
        found = {}
        if candidate_time > 0 and candidate.is_file():
            hint = start
            if start and not cell_network:
                hint = {n: x for n, x in start.items() if not n.startswith(_DELIVERY_COLUMNS)}
            builder._solve_file(candidate, solver, dict(stage_options, TimeLimit=candidate_time), hint,
                                diagnostic=False)
            found = _values(builder._gm)
            report.update(candidate_status=builder._solve_status, candidate_columns=len(found) if found else None, candidate_seconds=builder._gm.Runtime)
            del builder._gm
            builder.__dict__.pop("_highs", None)
        remaining = budget - (monotonic() - begin)
        if found and cell_network:
            cost = _verified(check, found)
            if cost is not None and (upper is None or cost < upper):
                best, upper = found, cost
                report["checkpoint"] = _save_seed(output, best, upper, full_path)
        elif found and remaining > 0:
            # Preserve every original column and original variable bounds outside y/r.
            indices = [i for i in check.integer if check.names[i].startswith(("y(", "r("))]
            levels = np.asarray([found[check.names[i]] for i in indices])
            fixed = np.rint(levels)
            if max(abs(levels - fixed), default=0.) > 1e-5:
                raise ValueError("Candidate returned fractional turnover decisions")
            repair_hint = found
            if best is not None and all(round(best[check.names[i]]) == level for i, level in zip(indices, fixed)):
                repair_hint = best
            else:
                lift, cost = _lift_deliveries(check, found, min(20., remaining / 3))
                report["lift_upper_kCNY"] = cost
                if cost is not None:
                    repair_hint = lift
                    if upper is None or cost < upper:
                        best, upper = lift, cost
                        report["checkpoint"] = _save_seed(output, best, upper, full_path)
            _check(full.changeColsBounds(len(indices), np.asarray(indices, dtype=np.int32), fixed, fixed))
            repair = Path(temp) / "redispatch.mps"
            _check(full.writeModel(str(repair)))
            remaining = budget - (monotonic() - begin)
            if remaining > 0:
                builder._solve_file(repair, solver, dict(stage_options, TimeLimit=remaining), repair_hint,
                                    diagnostic=False)
                repaired = _values(builder._gm)
                cost = _verified(check, repaired)
                report.update(repair_status=builder._solve_status, repair_seconds=builder._gm.Runtime,
                              repair_upper_kCNY=cost)
                if cost is not None and (upper is None or cost < upper):
                    best, upper = repaired, cost
                    report["checkpoint"] = _save_seed(output, best, upper, full_path)
                del builder._gm
                builder.__dict__.pop("_highs", None)
            del repair_hint
        del found, full
    builder.__dict__.pop("_highs", None)
    report["full_start_kCNY"] = upper
    remaining = max(.01, total - (monotonic() - begin))
    report["unrestricted_budget_s"] = remaining
    print(f"AF candidate search: {report}", flush=True)
    result = builder._solve_file(full_path, solver, dict(options, TimeLimit=remaining), best or mip_start)
    final = builder._gm
    final_values = _values(final)
    final_cost = _verified(check, final_values)
    if final_cost is not None and (upper is None or final_cost <= upper):
        report["verified_upper_kCNY"] = final_cost
        if upper is None or final_cost < upper:
            report["final_checkpoint"] = _save_seed(output, final_values, final_cost, full_path)
        return result
    if not best and not final_values:
        return result
    if not best:
        raise ValueError("Final incumbent failed the unrestricted full-matrix check")
    # A good seed survives even if the final solve cannot load it in time.
    bound = getattr(final, "ObjBound", None)
    if solver in {"highs", "highspy"} and (final_cost is None or abs(final_cost - final.ObjVal) > .01):
        bound = None
    if bound is not None and (not isfinite(bound) or abs(bound) >= 1e30):
        bound = None
    if bound is not None and bound > upper + .01:
        raise ValueError("Full-model lower bound exceeds verified incumbent")
    status = "timeLimit" if builder._solve_status == "timeLimit" else "suboptimal"
    gap = max(0., upper - bound) / abs(upper) if bound is not None else None
    builder._gm = _HighsResultAdapter.from_projection(best.keys(), list(best.values()),
        dict(incumbent_kCNY=upper, bound_kCNY=bound, gap=gap, seconds=final.Runtime), status)
    builder._solve_status = status
    report["verified_upper_kCNY"] = upper
    return SimpleNamespace(solver=SimpleNamespace(status=status, termination_condition=status), _objval=upper)
