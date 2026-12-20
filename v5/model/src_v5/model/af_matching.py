"""Exact 5 km origin-to-kiln transport for biomass and RDF.

One sparse block per (province, fuel, period). The native Pyomo constraints
and the low-memory MPS writer use the same arrays and the same column IDs.
"""
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from pyomo.core.base.matrix_constraint import MatrixConstraint
from pyomo.environ import (Block, ConcreteModel, Constraint, ConstraintList,
                           NonNegativeReals, Var, quicksum)

from src_v5.provenance import sha256
from .af_release import _possible_receivers


class SupplyRows(MatrixConstraint):
    """Pyomo's MPS writer passes a sort flag to the ordered CSR row iterator."""

    def values(self, sort=None, ordered=False):
        return (self[i] for i in self)

    def items(self, sort=None, ordered=False):
        return ((i, self[i]) for i in self)


@dataclass
class Network:
    key: tuple
    kilns: np.ndarray
    origins: np.ndarray
    capacity: np.ndarray
    cell: np.ndarray
    kiln: np.ndarray
    km: np.ndarray
    offset: int

    def variables(self):
        return range(self.offset, self.offset + len(self.km))

    def degree(self):
        """Number of eligible destination arcs at each origin in this period."""
        return np.bincount(self.cell, minlength=len(self.capacity))

    def singleton_bounds(self):
        # Same column numbers in the native model and the streamed MPS.
        for j in np.flatnonzero(self.degree()[self.cell] == 1):
            yield self.offset + int(j), float(self.capacity[self.cell[j]])

    def ports(self, model):
        _, fuel, t = self.key
        for i in self.kilns:
            bio = model.af_bio[int(i), t]
            yield bio if fuel == "bio" else model.af_supply[int(i), t] - bio
        yield model.af_haul[model.haul_index[self.key]]

    def audit(self, owner, results):
        p, f, t = self.key
        year = owner.years[t]
        field = "af_bio_ktce" if f == "bio" else "af_waste_ktce"
        burn = np.array([results["plants"][int(i)][field][year] for i in self.kilns])
        def read(j):
            v = owner._gm.getVarByName(f"routes_x({j})")
            if v is None:
                raise ValueError(f"Missing shipment column {j}")
            return float(v.X)
        x = np.fromiter((read(j) for j in self.variables()), dtype=float, count=len(self.km))
        sent = np.bincount(self.cell, weights=x, minlength=len(self.capacity))
        received = np.bincount(self.kiln, weights=x, minlength=len(burn))
        haul = owner._solution_value("af_haul", owner.model.haul_index[self.key])
        error = max(float(np.max(sent - self.capacity, initial=0.)),
                    float(np.max(abs(burn-received), initial=0.)),
                    float(-np.min(x, initial=0.)))
        if (not np.all(np.isfinite(x)) or error > 1e-4
                or not np.isclose(x @ self.km, haul, atol=1e-4, rtol=1e-9)):
            raise ValueError(f"Fuel shipment reconciliation failed for {self.key}: {error}")
        return dict(used_ktce=float(sent.sum()), reachable_ktce=float(self.capacity.sum()),
                    road_ktce_km=haul, max_violation_ktce=error,
                    cells=len(sent), routes=len(x), used_routes=int((x>1e-7).sum()))


def networks(owner, fixed_periods):
    d, m = owner.data, owner.model
    path = Path(owner.config.FLEET_REVISION_DIR) / "af_cells.npz"
    if sha256(path) != d["af_cells_sha256"]:
        raise ValueError("AF cell data changed after loading")
    periods = owner.T[1:]
    eligible = set(owner.I).intersection(d["af_eoy_eligible_ids"])
    possible = _possible_receivers(m, eligible, periods, owner.T)
    for t in fixed_periods:
        if t in periods:
            if any(not m.y[i,t].fixed or m.y[i,t].value not in (0, 1) for i in eligible):
                raise ValueError("Fixed delivery periods require verified kiln states")
            possible[t] = {i for i in possible[t] if m.y[i,t].value == 1}
    bio_radius, rdf_radius = d["af_freight_file"].removesuffix(".json").split("_")[-2:]
    offset = 0
    with np.load(path, allow_pickle=False) as arrays:
        for name in ("model_roster.csv", "annual_and_year_end_cohorts.csv"):
            if str(arrays[name]) != sha256(path.parent / name):
                raise ValueError(f"Cell graph and {name} are from different fleets")
        factor = owner.fuel_freight.metadata["road_factor"]
        if float(arrays["road_factor"]) != factor:
            raise ValueError("Fuel road factors disagree")
        for p in owner.P:
            ids = np.array(sorted(i for i in owner.I if owner.province_map[i] == p), dtype=np.int32)
            cells, kiln, road = (arrays[p+"_"+k] for k in ("cell","kiln","km"))
            for f, radius in (("bio",bio_radius),("wst",rdf_radius)):
                share = arrays[p+"_"+f]
                valid = (share[cells] > 0) & (road <= factor * int(radius) + 1e-9)
                for t in periods:
                    pool = d["af_alloc_"+f][p,owner.years[t]]
                    mask = valid & np.isin(kiln, list(possible[t])) & (pool > 0)
                    origins, src = np.unique(cells[mask], return_inverse=True)
                    dst = np.searchsorted(ids, kiln[mask]).astype(np.int32)
                    if not np.array_equal(ids[dst], kiln[mask]):
                        raise ValueError(f"Foreign kiln in {p} fuel network")
                    yield Network((p,f,t), ids, origins, share[origins]*pool,
                                  src.ravel().astype(np.int32), dst, road[mask], offset)
                    offset += len(dst)


def _native_block(m, arcs):
    # Each arc uses one origin, supplies one kiln and contributes its road km.
    m.routes = block = Block()
    count = sum(len(net.km) for net in arcs)
    block.x = Var(range(count), within=NonNegativeReals)
    block.balance = Constraint(range(sum(len(net.kilns)+1 for net in arcs)))
    pos = 0
    for k, net in enumerate(arcs):
        variables = [block.x[j] for j in net.variables()]
        # A singleton supply row is exactly the upper bound of its only arc.
        # Shared sources retain their joint supply rows, even for unordered arcs.
        degree = net.degree()
        for j, upper in net.singleton_bounds():
            block.x[j].setub(upper)
        shared = degree > 1
        if shared.any():
            col = np.flatnonzero(shared[net.cell]).astype(np.int32)
            if np.any(np.diff(net.cell[col]) < 0):
                col = col[np.argsort(net.cell[col], kind="stable")]
            ptr = np.r_[0, np.cumsum(degree[shared])]
            block.add_component(f"supply_{k}", SupplyRows(
                np.ones(len(col)), col, ptr, [None]*int(shared.sum()),
                net.capacity[shared].tolist(), variables))
        order = np.argsort(net.kiln, kind="stable")
        ptr = np.r_[0, np.cumsum(np.bincount(net.kiln, minlength=len(net.kilns)))]
        for i, term in enumerate(net.ports(m)):
            if i == len(net.kilns):
                flow = quicksum(float(km)*v for km,v in zip(net.km,variables))
            else:
                flow = quicksum(variables[j] for j in order[ptr[i]:ptr[i+1]])
            block.balance[pos] = term == flow
            pos += 1


def strengthen_reachability(owner):
    """Disaggregate each fuel's reachable supply by the binary operating state.

    If a kiln operates it cannot receive more than all adjacent sources combined.
    If closed it already has zero heat demand. Only the LP relaxation changes.
    The joint origin constraints still govern competition for the same sources.
    """
    m = owner.model
    m.af_reachable_if_operating = rows = ConstraintList()
    for net in m.cell_networks:
        _, fuel, t = net.key
        reachable = np.bincount(net.kiln, weights=net.capacity[net.cell],
                                minlength=len(net.kilns))
        theta = owner.technical_tsr_at(t) * (1.0 - owner.ee_path[owner.years[t]])
        for kiln, upper in zip(net.kilns, reachable):
            i = int(kiln)
            # The technical ceiling times u <= y already implies larger bounds.
            if (m.y[i,t].fixed or upper <= 0.0 or
                    upper >= theta * owner.plant_heat_intensity[i] * owner.cap[i]):
                continue
            bio = m.af_bio[i, t]
            use = bio if fuel == "bio" else m.af_supply[i, t] - bio
            rows.add(use <= float(upper) * m.y[i, t])


def install(owner, fixed_periods):
    m = owner.model
    # Since 2026-12-09 the base-year-only share cap (AF_LINE_SHARE_CAP_FUTURE=False)
    # is no longer built for the decision horizon, so these components may be absent.
    for t in owner.T[1:]:
        for i in owner.I:
            for component in (m.af_bio_access, m.af_waste_access):
                if (i, t) in component:
                    component[i, t].deactivate()
    owner.shipment_counts = dict.fromkeys(owner.T[1:], 0)
    if owner.fuel_freight.neutral:
        if "af_national_pool" in owner.data:
            install_national_pools(owner)
        eligible = set(owner.data["af_eoy_eligible_ids"])
        for i in set(owner.I) - eligible:
            for t in owner.T[1:]:
                m.af_supply[i, t].setub(0.)
        return
    m.cell_networks = list(networks(owner, fixed_periods))
    for net in m.cell_networks:
        owner.shipment_counts[net.key[2]] += len(net.km)
    m.haul_index = {net.key: j for j,net in enumerate(m.cell_networks)}
    m.af_haul = Var(range(len(m.cell_networks)), within=NonNegativeReals)
    _native_block(m, m.cell_networks)


def install_national_pools(owner):
    """Replace every future province guard, including the combined bio + RDF cap."""
    m = owner.model
    periods = owner.T[1:]
    for t in periods:
        for p in owner.P:
            m.af_province_pool[p, t].deactivate()
            m.af_province_bio[p, t].deactivate()
            m.af_province_waste[p, t].deactivate()

    def supply(mm, fuel, t):
        total = owner.data["af_national_pool"][owner.years[t]][fuel]
        if fuel == "bio":
            return quicksum(mm.af_bio[i,t] for i in owner.I) <= total
        return quicksum(mm.af_supply[i,t] - mm.af_bio[i,t] for i in owner.I) <= total

    m.af_national_cap = Constraint(("bio", "wst"), periods, rule=supply)


class MatchingModel(ConcreteModel):
    """Stream the large continuous block instead of building Pyomo's full column map."""
    def write(self, filename=None, *args, **kwargs):
        opts = kwargs.get("io_options") or {}
        if not (hasattr(self, "routes") and self.routes.active and str(filename).endswith(".mps")
                and opts.get("symbolic_solver_labels") and not opts.get("labeler")):
            return super().write(filename, *args, **kwargs)
        with TemporaryDirectory() as directory:
            core = Path(directory) / "core.mps"
            block = self.routes
            block.deactivate()
            try:
                # Use the normal writer for all kiln-side terms, including fixed values.
                self.af_port = Constraint(range(len(block.balance)))
                keys = []
                for net in self.cell_networks:
                    keys.append(len(self.af_port))
                    for term in net.ports(self):
                        self.af_port[len(self.af_port)] = term == 0
                _, symbols = super().write(str(core), *args, **kwargs)
                self._write_network(core, filename, keys)
            finally:
                self.del_component("af_port")
                block.activate()
        return str(filename), symbols

    def _write_network(self, core, filename, keys):
        with core.open() as src, open(filename,"w") as dst:
            section = 0
            for line in src:
                if line.strip() == "COLUMNS":
                    section += 1
                    for k, net in enumerate(self.cell_networks):
                        dst.writelines(f" L af_origin({k}_{g})\n" for g in np.flatnonzero(net.degree() > 1))
                elif line.strip() == "RHS":
                    section += 1
                    for k, (net, start) in enumerate(zip(self.cell_networks, keys)):
                        haul = start+len(net.kilns)
                        shared = net.degree() > 1
                        for j,g,i,km in zip(net.variables(),net.cell,net.kiln,net.km):
                            origin = f" af_origin({k}_{g}) 1" if shared[g] else ""
                            dst.write(f" routes_x({j}){origin} c_e_af_port({start+int(i)})_ -1\n"
                                      f" routes_x({j}) c_e_af_port({haul})_ {-km:.17g}\n")
                elif line.strip() == "BOUNDS":
                    section += 1
                    for k, net in enumerate(self.cell_networks):
                        dst.writelines(f" RHS af_origin({k}_{g}) {net.capacity[g]:.17g}\n"
                                       for g in np.flatnonzero(net.degree() > 1))
                elif line.strip() == "ENDATA":
                    section += 1
                    for net in self.cell_networks:
                        dst.writelines(f" UP BOUND routes_x({j}) {v:.17g}\n"
                                       for j,v in net.singleton_bounds())
                dst.write(line)
            if section != 4:
                raise ValueError("Incomplete MPS sections in cell matching export")

