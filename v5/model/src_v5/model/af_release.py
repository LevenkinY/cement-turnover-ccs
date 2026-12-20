"""Conserve retirement-released AF rights through subsets of eligible receivers."""

from collections import defaultdict
import csv
from dataclasses import dataclass, field
from math import fsum, isfinite
from pathlib import Path

from pyomo.environ import ConstraintList, NonNegativeReals, Var

from ..provenance import sha256
from .af_source_pool import POLICY, common_receiver_rights, retained_release_sources


@dataclass
class ReleaseChannel:
    province: str
    fuel: str
    kilns: tuple
    sources: list = field(default_factory=list)
    rows: list = field(default_factory=list)
    arcs: int = 0
    arcs_by_period: dict = field(default_factory=dict)
    first_period_fraction: float = 1.
    site_sources: list = field(default_factory=list)


@dataclass
class DeliveryNode:
    kiln: int | None
    donors: dict
    incoming: list = field(default_factory=list)
    outgoing: list = field(default_factory=list)
    site_only: bool = False


def _site_keys(model, eligible, settings):
    """Site IDs take priority. Never coalesce missing names or cross provinces."""
    path = Path(model.config.FLEET_REVISION_DIR) / "model_roster.csv"
    if "release_roster_sha256" in settings and sha256(path) != settings["release_roster_sha256"]:
        raise ValueError("AF release site roster changed after configuration")
    sites = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            i = int(row["id"])
            if i not in eligible:
                continue
            if i in sites or row["province"] != model.province_map[i]:
                raise ValueError(f"Inconsistent AF release roster for kiln {i}")
            site = (row.get("site_id") or "").strip()
            name = (row.get("name") or "").strip()
            key = ("id", site) if site else (("name", name) if name else ("line", i))
            sites[i] = (row["province"], key)
    if sites.keys() != eligible:
        raise ValueError("Incomplete AF release site roster")
    return sites


def _site_sources(sources, sites):
    """Keep each original geometry key for pricing; a pooled donor need not be a receiver."""
    for group, donors in sources:
        receivers = defaultdict(set)
        by_site = defaultdict(dict)
        for i in group:
            receivers[sites[i]].add(i)
        for i, w in donors.items():
            local = receivers.get(sites[i])
            if w > 0 and local and (len(local) > 1 or i not in local):
                by_site[sites[i]][i] = w
        for site, weights in by_site.items():
            yield frozenset(receivers[site]), weights, group


def _site_routes(graph, site_sources, possible, first_edge, distances, arcs, m, t):
    """Add disjoint transition supplies, never routed through a wider receiver group."""
    ends = {node.kiln: node for node in graph if node.kiln is not None}
    merged = defaultdict(lambda: defaultdict(float))
    for members, donors, group in site_sources:
        recipients = members & possible
        if not recipients:
            continue
        routes = tuple((i, distances[group][i] if distances is not None else None)
                       for i in sorted(recipients))
        for j, w in donors.items():
            if len(recipients) == 1 and j in recipients:
                continue
            # A fixed open donor, or one already closed last period, has no new release.
            if ((m.y[j, t].fixed and m.y[j, t].value == 1)
                    or (m.y[j, t-1].fixed and m.y[j, t-1].value == 0)):
                continue
            merged[routes][j] += w
    edge = first_edge
    for routes, donors in merged.items():
        source = DeliveryNode(None, donors, site_only=True)
        for i, km in routes:
            if km is not None:
                arcs.append((edge, i, km))
            ends[i].incoming.append(edge)
            source.outgoing.append(edge)
            edge += 1
        graph.append(source)
    return edge


def release_factor(on, previous, first_fraction, site_only):
    """Only a new exit splits the current period's entitlement. Nothing is banked."""
    restricted = (1. - first_fraction) * (previous - on)
    return restricted if site_only else 1. - on - restricted


def _possible_receivers(m, ids, periods, all_periods):
    """Exclude only receivers whose operating state the production constraints force to zero."""
    closed = getattr(m, "recorded_unavailability", {})
    expired = getattr(m, "natural_retirement", {})
    no_renewal = getattr(m, "same_site_renewal_eligibility", {})
    possible = {}
    for t in periods:
        through_t = tuple(s for s in all_periods if s <= t)
        possible[t] = {
            i for i in ids
            if (i, t) not in closed and m.y[i, t].ub != 0
            and not ((i, t) in expired and all((i, s) in no_renewal for s in through_t))
        }
    return possible


def _period_graph(sources, possible, first_edge):
    """Intersect rights with possible receivers, preserving even donors outside the intersection."""
    rights = defaultdict(lambda: defaultdict(float))
    for group, donors in sources:
        receivers = group.intersection(possible)
        if receivers:
            merged = rights[receivers]
            for i, weight in donors.items():
                merged[i] += weight

    # A node can pass a release only to subsets of its own receiver set.
    # Singleton receiving groups are direct entitlements and need no routing arc.
    nodes = {}
    parents = defaultdict(set)
    children = {}

    def register(group):
        if group in nodes:
            return nodes[group]
        destinations = set()
        if len(group) > 1:
            first = max((s for s in nodes if s < group), key=len)
            destinations = {nodes[first], register(group - first)}
        index = len(nodes)
        nodes[group] = index
        children[index] = destinations
        for dest in destinations:
            parents[dest].add(index)
        return index

    groups = set(rights) | {frozenset([i]) for i in possible}
    for group in sorted(groups, key=lambda s: (len(s), sorted(s))):
        register(group)
    for group, node in reversed(tuple(nodes.items())):
        if len(group) > 1 and group not in rights and len(parents[node]) == 1:
            parent, = parents[node]
            children[parent].remove(node)
            for dest in children.pop(node):
                parents[dest].remove(node)
                parents[dest].add(parent)
                children[parent].add(dest)

    delivery = {
        n: DeliveryNode(next(iter(g)) if len(g) == 1 else None, rights.get(g, {}))
        for g, n in nodes.items() if n in children
    }
    edge = first_edge
    for n, dests in children.items():
        for dest in sorted(dests):
            delivery[n].outgoing.append(edge)
            delivery[dest].incoming.append(edge)
            edge += 1
    return list(delivery.values()), edge


def _priced_graph(sources, possible, first_edge, distances):
    """Direct source/receiver links retain the unit freight for each shipment.

    Merge two sources only when all surviving receivers and their prices coincide.
    A single remaining receiver still needs a priced variable, since a delivery
    can replace the kiln's own fuel at a different unit cost.
    """
    by_route = defaultdict(lambda: defaultdict(float))
    for group, donors in sources:
        routes = tuple(sorted((i, distances[group][i]) for i in group & possible))
        if routes:
            total = by_route[routes]
            for i, weight in donors.items():
                total[i] += weight
    ends = {i: DeliveryNode(i, {}) for i in sorted(possible)}
    graph = []
    tariffs = []
    edge = first_edge
    for routes, donors in by_route.items():
        source = DeliveryNode(None, donors)
        for i, km in routes:
            tariffs.append((edge, i, km))
            ends[i].incoming.append(edge)
            source.outgoing.append(edge)
            edge += 1
        graph.append(source)
    return graph + list(ends.values()), edge, tariffs


def add_release(model, data, neutral, raw, fixed_periods=()):
    m = model.model
    periods = tuple(model.T)[1:]
    eligible = set(model.I).intersection(data["af_eoy_eligible_ids"])
    settings = data.get("af_delivery_settings") or {}
    first_fraction = float(settings.get("release_first_period_fraction", 1.))
    if not 0 <= first_fraction <= 1:
        raise ValueError("AF first-period release fraction must be in [0, 1]")
    site_exception = settings.get("release_site_exception", True)
    sites = _site_keys(model, eligible, settings) if first_fraction < 1 and site_exception else {}
    possible = _possible_receivers(m, eligible, periods, model.T)
    for t in set(fixed_periods).intersection(periods):
        if any(not m.y[i, t].fixed or m.y[i, t].value not in (0, 1) for i in eligible):
            raise ValueError("AF path reduction requires fixed binary operating states")
        possible[t] = {i for i in possible[t] if m.y[i, t].value == 1}
    fraction = float(data.get("af_release_retained_mass_fraction", 1.0))
    if not 0 < fraction <= 1:
        raise ValueError("AF retained release mass fraction must be in (0, 1]")
    channels = {}
    graphs = {}
    edge_counts = dict.fromkeys(periods, 0)
    for p in model.P:
        ids = tuple(i for i in model.I if model.province_map[i] == p and i in eligible)
        if not ids:
            continue
        valid_ids = set(ids)
        for fuel in ("bio", "wst"):
            shares = data["af_share_" + fuel]
            groups = [(ids, 1.0)] if neutral else raw[p + fuel]
            if any(not g or not set(g) <= valid_ids or len(set(g)) != len(g)
                   or not isfinite(w) or w < 0 for g, w in groups):
                raise ValueError(f"Invalid year-end access group in {p}/{fuel}")
            mass = {frozenset(g): w for g, w in groups}
            if len(mass) != len(groups) or fsum(mass.values()) > 1 + 1e-8:
                raise ValueError(f"Duplicate groups or excess provincial weight in {p}/{fuel}")
            freight = getattr(model, "fuel_freight", None)
            raw_to_core = {} if freight and not neutral else None
            if neutral:
                rights = {frozenset(ids): {i: shares[i] for i in ids}}
            elif data.get("af_source_pool") == POLICY:
                rights = common_receiver_rights(groups, raw_to_core)
            else:
                rights = {g: {i: w / len(g) for i in g} for g, w in mass.items()}

            if freight and not neutral:
                mapping = (raw_to_core if data.get("af_source_pool") == POLICY else {g: g for g in mass})
                distances = freight.pooled_distances(p + fuel, groups, mapping)
            if not neutral:
                initial = defaultdict(float)
                for donors in rights.values():
                    for i, amount in donors.items():
                        initial[i] += amount
                if max(abs(initial[i] - shares[i]) for i in ids) >= 1e-8:
                    raise ValueError(f"Release groups and end-year shares disagree in {p}/{fuel}")
            sources = retained_release_sources(rights, 1.0 if neutral else fraction)
            channel = ReleaseChannel(p, fuel, ids, sources=[(tuple(sorted(g)), d) for g, d in sources])
            channel.first_period_fraction = first_fraction
            if sites:
                channel.site_sources = list(_site_sources(sources, sites))
            channels[p, fuel] = channel
            for t in periods:
                first = edge_counts[t]
                active_sources = sources
                if t in fixed_periods:
                    active_sources = []
                    for receivers, donors in sources:
                        released = {i: w for i, w in donors.items() if w > 0 and m.y[i, t].value == 0}
                        if released:
                            active_sources.append((receivers, released))
                if freight and not neutral:
                    graph, edge_counts[t], arcs = _priced_graph(active_sources, possible[t] & valid_ids,
                                                               first, distances)
                    freight.arcs[p, fuel, t] = arcs
                else:
                    graph, edge_counts[t] = _period_graph(active_sources, possible[t] & valid_ids, first)
                if channel.site_sources:
                    priced = freight and not neutral
                    edge_counts[t] = _site_routes(
                        graph, channel.site_sources, possible[t] & valid_ids, edge_counts[t],
                        distances if priced else None, arcs if priced else None, m, t)
                graphs[p, fuel, t] = graph
                channel.arcs_by_period[t] = edge_counts[t] - first
            channel.arcs = sum(channel.arcs_by_period.values())

    m.af_transfer = Var([(e, t) for t, count in edge_counts.items() for e in range(count)],
                        within=NonNegativeReals)
    m.af_transfer_balance = ConstraintList()
    for i in model.I:
        for t in periods:
            m.af_bio_access[i, t].deactivate()
            m.af_waste_access[i, t].deactivate()
    for (p, fuel, t), graph in graphs.items():
        pool = data["af_alloc_" + fuel].get((p, model.years[t]), 0.0)
        shares = data["af_share_" + fuel]
        rows = channels[p, fuel].rows
        for node in graph:
            incoming = sum(m.af_transfer[e, t] for e in node.incoming)
            # Only the other donors introduce a release term at a singleton.
            # Combine the singleton's own open/closed shares below before scaling.
            if first_fraction < 1:
                freed = pool * sum(w * release_factor(m.y[j, t], m.y[j, t-1], first_fraction, node.site_only)
                                   for j, w in node.donors.items() if j != node.kiln)
            else:
                freed = pool * sum(w * (1 - m.y[j, t]) if j in possible[t] else w
                                   for j, w in node.donors.items() if j != node.kiln)
            if node.kiln is None:
                outgoing = sum(m.af_transfer[e, t] for e in node.outgoing)
                rows.append(m.af_transfer_balance.add(outgoing <= freed + incoming))
            else:
                i = node.kiln
                burn = m.af_bio[i, t] if fuel == "bio" else m.af_supply[i, t] - m.af_bio[i, t]
                # With an exit lag the own release cannot be folded into a constant.
                direct_self = node.donors.get(i, 0.) if first_fraction == 1 else 0.
                own_if_open = pool * (shares[i] - direct_self)
                # Initial shares come from CSV, direct shares from sums of source
                # weights. Equal entitlements can differ at floating-point precision.
                if direct_self and abs(own_if_open) < 1e-11:
                    own_if_open = 0.
                available = pool * direct_self + own_if_open * m.y[i, t] + incoming + freed
                rows.append(m.af_transfer_balance.add(burn <= available))
                if node.incoming:
                    rows.append(m.af_transfer_balance.add(incoming <= burn))
    model._af_release_channels = channels

    def audit(result):
        ledger = {}
        plants = result["plants"]
        for (p, fuel, t), graph in graphs.items():
            year = model.years[t]
            pool = data["af_alloc_" + fuel].get((p, year), 0.0)
            shares = data["af_share_" + fuel]
            channel = channels[p, fuel]
            burn_key = "af_" + ("bio" if fuel == "bio" else "waste") + "_ktce"
            on = {i: plants[i]["y"][year] for i in channel.kilns}
            previous = ({i: plants[i]["y"][model.years[t-1]] for i in channel.kilns}
                        if first_fraction < 1 else on)
            burn = {i: plants[i][burn_key][year] for i in channel.kilns}
            own = {i: pool * shares[i] * on[i] for i in channel.kilns}
            total_released = pool * fsum(shares[i] * (1 - on[i]) for i in channel.kilns)
            transferable = 0.0
            received = 0.0
            violation = 0.0
            local_used = 0.
            restricted = pool * (1. - first_fraction) * fsum(
                w * (previous[i] - on[i]) for _, donors in channel.sources for i, w in donors.items())
            for node in graph:
                inbound = [model._solution_value("af_transfer", e, t) for e in node.incoming]
                inc = fsum(inbound)
                freed = pool * fsum(w * release_factor(on[i], previous[i], first_fraction, node.site_only)
                                    for i, w in node.donors.items()
                                    if first_fraction == 1 or i != node.kiln)
                transferable += freed
                violation = max(violation, -min(inbound, default=0.))
                if node.kiln is None:
                    out = fsum(model._solution_value("af_transfer", e, t) for e in node.outgoing)
                    violation = max(violation, out - inc - freed)
                    if node.site_only:
                        local_used += out
                else:
                    i = node.kiln
                    # Direct-only release is an allowance. Count only what is
                    # needed in addition to the line's own rights and routed inflow.
                    direct = max(0., burn[i] - own[i] - inc)
                    received += inc + direct
                    violation = max(violation, direct - freed, inc - burn[i])
            for i in channel.kilns:
                if i not in possible[t]:
                    violation = max(violation, abs(on[i]), abs(burn[i]))
            row = dict(released_ktce=total_released, modeled_release_capacity_ktce=transferable,
                       received_ktce=received, used_ktce=fsum(burn.values()),
                       minimum_extra_use_ktce=fsum(max(0., burn[i] - own[i]) for i in burn),
                       max_violation_ktce=violation)
            if first_fraction < 1:
                row.update(release_first_period_fraction=first_fraction,
                           new_exit_site_reserved_ktce=restricted if site_exception else 0.,
                           site_reserved_used_ktce=local_used,
                           new_exit_withheld_ktce=0. if site_exception else restricted)
            key = f"{p}/{fuel}/{year}"
            if max(violation, row["used_ktce"] - pool, received - transferable,
                   transferable - total_released, local_used - restricted, -restricted) > .001:
                raise ValueError(f"{key} transfer audit failed: {row}")
            ledger[key] = row
        return ledger

    return audit
