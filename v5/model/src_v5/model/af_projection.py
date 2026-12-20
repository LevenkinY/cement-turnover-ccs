"""Project selected AF transport networks and certify incumbents on the full model."""

from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from time import monotonic

import numpy as np
from pyomo.environ import ConstraintList, NonNegativeReals, Var
from scipy.sparse import csc_matrix, csr_matrix
from scipy.sparse.csgraph import breadth_first_order, maximum_flow

# The max-flow search uses integer capacities. All returned cuts are rebuilt
# and checked with the original coefficients. Full-model checks certify any incumbent.
FLOW_SCALE = 10**9
CUT_TOLERANCE_KTCE = 1e-5
FEASIBILITY_TOLERANCE = 1e-5
INTEGER_TOLERANCE = 1e-6
ROOT_ROUNDS = 8
MASTER_ROUNDS = 3


def _burn(model, fuel, kiln, period):
    bio = model.af_bio[kiln, period]
    return bio if fuel == "bio" else model.af_supply[kiln, period] - bio


class _DeliveryNetwork:
    def __init__(self, channel, shares):
        self.channel = channel
        index = {kiln: i for i, kiln in enumerate(channel.kilns)}
        self.own = np.array([shares[i] for i in channel.kilns])
        self.n = len(index)
        self.k = len(channel.sources)
        self.sink = 1 + self.n + self.k
        source_idx, receiver_idx = [], []
        donor_source, donor_idx, weights = [], [], []
        for j, (receivers, donors) in enumerate(channel.sources):
            for i in receivers:
                source_idx.append(j)
                receiver_idx.append(index[i])
            for i, weight in donors.items():
                donor_source.append(j)
                donor_idx.append(index[i])
                weights.append(weight)
        shape = (self.k, self.n)
        self.receivers = csr_matrix((np.ones(len(source_idx)), (source_idx, receiver_idx)), shape=shape)
        self.weights = csr_matrix((weights, (donor_source, donor_idx)), shape=shape)
        self.total = np.asarray(self.weights.sum(axis=1)).ravel()
        self.flow_rows = np.r_[np.zeros(self.n, dtype=int), np.array(receiver_idx) + 1,
                               np.arange(self.k) + 1 + self.n]
        self.flow_cols = np.r_[np.arange(self.n) + 1, np.array(source_idx) + 1 + self.n,
                               np.full(self.k, self.sink)]
        self.unbounded_arcs = np.full(len(source_idx), 2 * FLOW_SCALE, dtype=np.int64)

    def initial_subsets(self):
        weighted = self.receivers.multiply(self.total[:, None])
        overlap = (self.receivers.T @ weighted).toarray()
        subsets = {(i,) for i in range(self.n)}
        for i, row in enumerate(overlap):
            neighbors = [j for j in np.argsort(-row, kind="stable") if j != i and row[j] > 0]
            subsets.add(tuple(sorted([i, *neighbors[:3]])))
        return sorted(subsets)

    def cut(self, subset):
        hit = np.asarray(self.receivers[:, list(subset)].sum(axis=1)).ravel() > 0
        donor_weights = np.asarray(self.weights[hit].sum(axis=0)).ravel()
        # Donors outside a pool's common receiver set still contribute release.
        active = donor_weights.copy()
        active[list(subset)] -= self.own[list(subset)]
        return active, float(donor_weights.sum())

    def violated_subset(self, on, burn, pool):
        if pool <= 0:
            return ()
        need = np.maximum(burn / pool - self.own * on, 0.0)
        if need.sum() * pool <= CUT_TOLERANCE_KTCE:
            return ()
        released = np.maximum(self.weights @ (1 - on), 0.0)
        capacities = np.r_[np.rint(need * FLOW_SCALE).astype(np.int64), self.unbounded_arcs,
                            np.rint(released * FLOW_SCALE).astype(np.int64)]
        graph = csr_matrix((capacities, (self.flow_rows, self.flow_cols)),
                           shape=(self.sink + 1, self.sink + 1))
        flow = maximum_flow(graph, 0, self.sink)
        if flow.flow_value >= capacities[:self.n].sum():
            return ()
        residual = graph - flow.flow
        residual.eliminate_zeros()
        reachable = breadth_first_order(residual, 0, return_predecessors=False)
        subset = tuple(sorted(int(i - 1) for i in reachable if 0 < i <= self.n))
        active, limit = self.cut(subset)
        violation = burn[list(subset)].sum() + pool * (active @ on - limit)
        return subset if violation > CUT_TOLERANCE_KTCE else ()


def export_master(builder, path, channel_limit):
    """Write the compact model and restore the full Pyomo model for certification."""
    channels = sorted(
        (c for c in getattr(builder, "_af_release_channels", {}).values() if c.arcs and c.sources),
        key=lambda c: (-c.arcs, c.province, c.fuel),
    )[:channel_limit]
    if not channels:
        raise ValueError("AF projection requires at least one limited-release channel with transfers")
    m, data = builder.model, builder.data
    periods = tuple(builder.T)[1:]
    networks = [_DeliveryNetwork(c, data["af_share_" + c.fuel]) for c in channels]
    index = [(c.fuel, i, t) for c in channels for i in c.kilns for t in periods]
    m.af_projected_extra = Var(index, domain=NonNegativeReals)
    m.af_projected_bounds = ConstraintList()
    try:
        for net in networks:
            c = net.channel
            donor_totals = np.asarray(net.weights.sum(axis=0)).ravel()
            for row in c.rows:
                row.deactivate()
            for t in periods:
                pool = data["af_alloc_" + c.fuel].get((c.province, builder.years[t]), 0.0)
                extras = [m.af_projected_extra[c.fuel, i, t] for i in c.kilns]
                for j, i in enumerate(c.kilns):
                    m.af_projected_bounds.add(extras[j] >= _burn(m, c.fuel, i, t) - pool * net.own[j] * m.y[i, t])
                m.af_projected_bounds.add(
                    sum(extras) <= pool * sum(w * (1 - m.y[i, t])
                                             for i, w in zip(c.kilns, donor_totals) if w)
                )
        from .af_freight import relaxed_freight
        with relaxed_freight(builder, channels):
            m.write(str(path), io_options={"symbolic_solver_labels": True})
    finally:
        m.del_component(m.af_projected_bounds)
        m.del_component(m.af_projected_extra)
        for c in channels:
            for row in c.rows:
                row.activate()
    return networks


@dataclass
class _Block:
    network: _DeliveryNetwork
    period: int
    pool: float
    indices: np.ndarray
    fixed: np.ndarray
    extra: np.ndarray

    def values(self, padded):
        on, bio, total = padded[self.indices] + self.fixed
        return on, bio if self.network.channel.fuel == "bio" else total - bio


def _blocks(builder, networks, columns):
    m = builder.model
    for net in networks:
        c = net.channel
        for t in tuple(builder.T)[1:]:
            pool = builder.data["af_alloc_" + c.fuel].get((c.province, builder.years[t]), 0.0)
            if pool <= 0:
                continue
            indices = np.full((3, net.n), -1, dtype=np.int32)
            fixed = np.zeros(indices.shape)
            for k, name in enumerate(("y", "af_bio", "af_supply")):
                for j, kiln in enumerate(c.kilns):
                    label = f"{name}({kiln}_{t})"
                    if label in columns:
                        indices[k, j] = columns[label]
                    else:
                        var = getattr(m, name)[kiln, t]
                        if not var.fixed:
                            raise ValueError(f"Missing projected-model column {label}")
                        fixed[k, j] = var.value
            extra = np.array([columns[f"af_projected_extra({c.fuel}_{i}_{t})"] for i in c.kilns])
            yield _Block(net, t, pool, indices, fixed, extra)


def _check(status):
    import highspy

    if status != highspy.HighsStatus.kOk:
        raise RuntimeError(f"HiGHS rejected a projection operation: {status}")


def _add_cut(highs, block, subset):
    active, limit = block.network.cut(subset)
    weights = np.zeros((3, block.network.n))
    weights[0] = block.pool * active
    if block.network.channel.fuel == "bio":
        weights[1, list(subset)] = 1
    else:
        weights[1, list(subset)] = -1
        weights[2, list(subset)] = 1
    upper = block.pool * limit - float(np.sum(weights * block.fixed))
    _, minimum = highs.getOptionValue("small_matrix_value")
    active_columns = block.indices >= 0
    small_active = active_columns[0] & (np.abs(weights[0]) <= minimum)
    # HiGHS drops tiny coefficients. Since 0 <= y <= 1, keeping their minimum
    # contribution on the right-hand side leaves a valid, weaker inequality.
    upper -= float(np.minimum(weights[0, small_active], 0.).sum())
    mask = active_columns & (np.abs(weights) > minimum)
    indices, coeff = block.indices[mask], weights[mask]
    _check(highs.addRow(-highs.getInfinity(), upper, len(indices), indices, coeff))


def _add_violations(highs, blocks, values, installed):
    added = 0
    padded = np.r_[values, 0.]
    for j, block in enumerate(blocks):
        subset = block.network.violated_subset(*block.values(padded), block.pool)
        if subset and (j, subset) not in installed:
            _add_cut(highs, block, subset)
            installed.add((j, subset))
            added += 1
    return added


def _incumbent(highs):
    import highspy

    solution = highs.getSolution()
    if solution.value_valid and highs.getInfo().primal_solution_status == highspy.kSolutionStatusFeasible:
        return np.asarray(solution.col_value)
    return None


def _cost(lp, values):
    return float(np.asarray(lp.col_cost_) @ values + lp.offset_)


class _FullCheck:
    def __init__(self, lp):
        import highspy

        self.lp = lp
        self.names = lp.col_names_
        self.columns = {name: i for i, name in enumerate(self.names)}
        self.integer = np.flatnonzero(
            np.fromiter((domain != highspy.HighsVarType.kContinuous for domain in lp.integrality_), dtype=bool)
        ).astype(np.int32)
        self.lower = np.asarray(lp.col_lower_)
        self.upper = np.asarray(lp.col_upper_)
        self.row_lower = np.asarray(lp.row_lower_)
        self.row_upper = np.asarray(lp.row_upper_)
        a = lp.a_matrix_
        if a.format_ != highspy.MatrixFormat.kColwise:
            raise ValueError("Expected a column-oriented HiGHS matrix")
        self.matrix = csc_matrix((a.value_, a.index_, a.start_), shape=(lp.num_row_, lp.num_col_))

    def cost_if_feasible(self, x):
        if x is None or not np.isfinite(x).all():
            return None
        integer = x[self.integer]
        if np.max(np.abs(integer - np.rint(integer)), initial=0) > INTEGER_TOLERANCE:
            return None
        q = self.matrix @ x
        if max(np.max(self.lower - x), np.max(x - self.upper),
               np.max(self.row_lower - q), np.max(q - self.row_upper)) > FEASIBILITY_TOLERANCE:
            return None
        return _cost(self.lp, x)

    def read_start(self, path, project_deliveries=None):
        values = {}
        with Path(path).open() as stream:
            for line in stream:
                if line.startswith("# Columns "):
                    break
            else:
                raise ValueError("Expected a HiGHS solution with named primal columns")
            for _ in range(int(line.split()[-1])):
                name, number = next(stream).split()
                if name in values:
                    raise ValueError(f"Duplicate start column {name}")
                values[name] = float(number)
        if project_deliveries is not None:
            values = project_deliveries(values)
        transfer = lambda name: name.startswith("af_transfer(")
        expected = {name for name in self.names if not transfer(name)}
        if expected != {name for name in values if not transfer(name)}:
            raise ValueError("The feasible start does not match the full model's non-transfer columns")
        # Zero transfers can be carried across graph revisions. Other starts
        # need every column, followed by the same full feasibility check.
        if any(value != 0 for name, value in values.items() if transfer(name)) and set(values) != set(self.names):
            raise ValueError("A nonzero transfer start must match every full-model column")
        x = np.array([values.get(name, 0.) for name in self.names])
        cost = self.cost_if_feasible(x)
        if cost is None:
            raise ValueError("The start is infeasible on the original complete model")
        return x, cost


def _read_highs(path, options):
    import highspy

    highs = highspy.Highs()
    for key, setting in options.items():
        if key != "time_limit":
            _check(highs.setOptionValue(key, setting))
    if highs.readModel(str(path)) != highspy.HighsStatus.kOk:
        raise RuntimeError(f"HiGHS could not read the exported model {path}")
    return highs


def _run(highs, deadline):
    import highspy

    remaining = deadline - monotonic()
    if remaining <= 0:
        return None
    # HiGHS applies the option to the cumulative runtime of this instance.
    _check(highs.setOptionValue("time_limit", highs.getRunTime() + remaining))
    if highs.run() == highspy.HighsStatus.kError:
        raise RuntimeError("HiGHS failed in the AF projection solve")
    return highs.getModelStatus()


def solve_projection(builder, full_path, master_path, options, channel_limit, start_path):
    """Share the solver budget between root separation, the master and repair LPs."""
    import highspy

    optimal = highspy.HighsModelStatus.kOptimal
    start = monotonic()
    networks = export_master(builder, master_path, channel_limit)
    full = _read_highs(full_path, options)
    master = _read_highs(master_path, options)
    check = _FullCheck(full.getLp())
    master_lp = master.getLp()
    if not np.isclose(master_lp.offset_, check.lp.offset_, rtol=0., atol=1e-9):
        raise ValueError("Projected and full model objective offsets differ")
    master_names = master_lp.col_names_
    columns = {name: i for i, name in enumerate(master_names)}
    full_costs = {n: c for n, c in zip(check.names, check.lp.col_cost_) if c}
    master_costs = {n: c for n, c in zip(master_names, master_lp.col_cost_) if c}
    # A projected kiln receives its least feasible haul rate regardless of supply availability.
    # The reference freight credit stays in both objectives.
    freight_terms = ("af_supply(", "af_bio(", "af_transfer(", "af_own_far_bio(", "af_own_far_wst(")
    for name in full_costs.keys() | master_costs.keys():
        if full_costs.get(name, 0.) != master_costs.get(name, 0.):
            if not getattr(builder, "fuel_freight", None) or not name.startswith(freight_terms):
                raise ValueError(f"Unexpected objective difference in projected model: {name}")
    blocks = list(_blocks(builder, networks, columns))
    installed = set()
    seeds = {id(n): n.initial_subsets() for n in networks}
    for j, block in enumerate(blocks):
        for subset in seeds[id(block.network)]:
            _add_cut(master, block, subset)
            installed.add((j, subset))

    span = float(options["time_limit"])
    limit = start + span
    root_limit = start + span / 4
    bound = None
    upper = None
    best = None
    if start_path:
        project = None
        if hasattr(builder, "deliveries"):
            def project(values):
                return builder.deliveries.project_start(values, builder.T, complete=True)
        best, upper = check.read_start(start_path, project)
    mip_lp_solver = options.get("mip_lp_solver", "ipx")
    report = {
        "channels": [{"province": n.channel.province, "fuel": n.channel.fuel,
                      "arcs_removed": n.channel.arcs, "arcs_removed_by_period": n.channel.arcs_by_period} for n in networks],
        "full_columns": full.getNumCol(), "full_rows": full.getNumRow(),
        "master_columns": master.getNumCol(), "master_initial_rows": master.getNumRow(),
        "initial_cuts": len(installed), "start_cost_kCNY": upper,
        "solver_algorithms": {
            "root_without_basis": "ipx", "root_with_basis": "dual_simplex",
            "run_crossover": "on", "mip_lp_solver": mip_lp_solver,
        },
        "root": [], "integer": [],
    }
    _check(master.setOptionValue("solve_relaxation", True))
    _check(master.setOptionValue("run_crossover", "on"))
    _check(master.setOptionValue("simplex_strategy", 1))
    for _ in range(ROOT_ROUNDS):
        use_basis = master.getBasis().valid
        algorithm = "dual_simplex" if use_basis else "ipx"
        _check(master.setOptionValue("solver", "simplex" if use_basis else "ipx"))
        phase = monotonic()
        state = _run(master, root_limit)
        if state is None:
            break
        info = master.getInfo()
        root = dict(status=str(state), algorithm=algorithm, used_existing_basis=use_basis,
                    ipm_iterations=info.ipm_iteration_count, simplex_iterations=info.simplex_iteration_count,
                    crossover_iterations=info.crossover_iteration_count)
        report["root"].append(root)
        x = _incumbent(master)
        if state != optimal:
            root["seconds"] = monotonic() - phase
            break
        if x is None or info.dual_solution_status != highspy.kSolutionStatusFeasible:
            root["seconds"] = monotonic() - phase
            break
        lp_bound = _cost(master_lp, x)
        bound = lp_bound if bound is None else max(bound, lp_bound)
        cuts = _add_violations(master, blocks, x, installed)
        root.update(bound_kCNY=lp_bound, cuts=cuts, seconds=monotonic() - phase)
        print(f"  AF projection root ({algorithm}): bound={lp_bound:.3f} kCNY, cuts={cuts}", flush=True)
        if not cuts:
            break

    _check(master.setOptionValue("solve_relaxation", False))
    _check(master.setOptionValue("solver", "choose"))
    _check(master.setOptionValue("mip_lp_solver", mip_lp_solver))
    _check(master.clearSolver())
    _check(full.setOptionValue("solve_relaxation", True))
    shared = [(i, check.columns[n]) for i, n in enumerate(master_names) if n in check.columns]
    to_master, from_full = (np.array(v, dtype=np.int32) for v in zip(*shared))
    int_master = np.array([columns[check.names[i]] for i in check.integer], dtype=np.int32)
    master_indices = np.arange(len(master_names), dtype=np.int32)

    for attempt in range(MASTER_ROUNDS):
        gap = _gap(upper, bound)
        if gap is not None and gap <= options["mip_rel_gap"]:
            break
        left = limit - monotonic()
        if left <= 0:
            break
        if best is not None:
            start_values = np.zeros(len(master_names) + 1)
            start_values[to_master] = best[from_full]
            for block in blocks:
                on, burn = block.values(start_values)
                start_values[block.extra] = np.maximum(0., burn - block.pool * block.network.own * on)
            _check(master.setSolution(len(master_indices), master_indices, start_values[:-1]))
        phase = monotonic()
        state = _run(master, phase + 0.75 * left)
        candidate = _incumbent(master)
        if state is None:
            break
        log = dict(status=str(state), seconds=monotonic() - phase, mip_lp_solver=mip_lp_solver)
        report["integer"].append(log)
        if candidate is None:
            break
        master_value = _cost(master_lp, candidate)
        info = master.getInfo()
        # Root time-outs can report a bound in presolved units in HiGHS 1.16.
        # Retain LP bounds unless the MIP reports a comparable original-space incumbent.
        dual = float(info.mip_dual_bound)
        if ((state == optimal or info.mip_node_count > 0) and isfinite(dual)
                and np.isclose(info.objective_function_value, master_value, rtol=0., atol=0.01)
                and dual <= master_value + 0.01):
            bound = dual if bound is None else max(bound, dual)
            log["master_bound_kCNY"] = dual
        cuts = _add_violations(master, blocks, candidate, installed)
        log.update(master_incumbent_kCNY=master_value, cuts=cuts)
        path = candidate[int_master]
        fixed = np.rint(path)
        if np.max(np.abs(path - fixed), initial=0.) > INTEGER_TOLERANCE:
            raise ValueError("Projected MIP returned a noninteger asset path")
        _check(full.changeColsBounds(len(fixed), check.integer, fixed, fixed))
        phase = monotonic()
        remaining = max(0., limit - phase)
        recovery_limit = limit if attempt == MASTER_ROUNDS - 1 or not cuts else phase + remaining / 2
        recovery = _run(full, recovery_limit)
        verified = _incumbent(full) if recovery is not None else None
        cost = check.cost_if_feasible(verified)
        log.update(repair_status=str(recovery), repair_seconds=monotonic() - phase,
                   certified_cost_kCNY=cost)
        if cost is not None and (upper is None or cost < upper):
            best, upper = verified, cost
        print(f"  AF projection MIP: cuts={cuts}, full-feasible cost={cost}, bound={bound}", flush=True)
        if not cuts:
            break
    report.update(bound_kCNY=bound, incumbent_kCNY=upper, gap=_gap(upper, bound),
                  seconds=monotonic() - start)
    return check.names, best, report


def _gap(upper, lower):
    if upper is None or lower is None:
        return None
    if lower > upper + 0.01:
        raise RuntimeError("Projection bound exceeds the verified full-model incumbent")
    difference = max(0.0, upper - lower)
    return difference / abs(upper) if upper else (0.0 if difference == 0 else None)
