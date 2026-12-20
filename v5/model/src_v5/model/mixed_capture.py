"""One kiln-year gas mixture. See parameter_af_bioccs_20261203.md.

Use log2(N+1) binary digits for a fraction n/N (including both endpoints).
A digit gates the entire (output, biomass, RDF) vector, never just one fuel.
"""
from math import fsum, isclose

from pyomo.environ import Binary, ConstraintList, NonNegativeReals, Var, quicksum

from .terminal_service import capture_unit_cost


def bind_mixture(owner, m):
    n = owner.mixed_capture_intervals
    bits = range(n.bit_length())
    active = sorted({(i, t) for i, kind, t in m.capture_segments})
    dual = [(i, t) for i, t in active
            if (i, "eor", t) in m.capture_segments and (i, "dsa", t) in m.capture_segments]
    m.send_eor = Var(dual, within=Binary)
    m.mix_bit = Var(active, bits, within=Binary)
    m.mix_output = Var(active, bits, within=NonNegativeReals)
    m.mix_bio = Var(active, bits, within=NonNegativeReals)
    m.mix_rdf = Var(active, bits, within=NonNegativeReals)
    m.mix_balance = rows = ConstraintList()
    for i, t in active:
        cap = owner.cap[i]
        heat_cap = (owner.technical_tsr_at(t) * owner.plant_heat_intensity[i]
                    * (1 - owner.ee_path[owner.years[t]]))
        output = cap * m.u[i, t]
        bio = m.af_bio[i, t]
        rdf = m.af_supply[i, t] - bio
        # The selected and complementary vectors both lie in the same heat cone.
        # If a digit is zero the selected output and both fuels are zero.
        # If it is one the complement vanishes, forcing all three exact products.
        for b in bits:
            bit = m.mix_bit[i, t, b]
            q, x, w = (v[i, t, b] for v in (m.mix_output, m.mix_bio, m.mix_rdf))
            rows.add(q <= cap * bit)
            rows.add(output - q <= cap * (m.y[i, t] - bit))
            rows.add(q <= output)
            rows.add(x <= bio)
            rows.add(w <= rdf)
            rows.add(x + w <= heat_cap * q)
            rows.add(bio + rdf - x - w <= heat_cap * (output - q))
        level = quicksum((1 << b) * m.mix_bit[i, t, b] for b in bits)
        rows.add(level <= n * m.z[i, t])
        rows.add(level >= m.z[i, t])
        for total, part in ((m.treated_clinker_total, m.mix_output),
                            (m.treated_bio_total, m.mix_bio), (m.treated_rdf_total, m.mix_rdf)):
            rows.add(total[i, t] == quicksum(((1 << b) / n) * part[i, t, b] for b in bits))
    for i, t in dual:
        eor = m.send_eor[i, t]
        rows.add(m.treated_clinker[i, "eor", t] <= owner.cap[i] * eor)
        rows.add(m.treated_clinker[i, "dsa", t] <= owner.cap[i] * (m.z[i, t] - eor))


def add_reconnections(owner, m):
    """Exact product of the renewal decision and existing installed capacity."""
    if not owner.reconnect_fraction:
        return
    index = [(i, t) for i in owner.I for t in owner.T[1:]
             if (i, t) not in m.same_site_renewal_eligibility
             and not (m.z[i, t - 1].fixed and m.z[i, t - 1].value == 0)]
    m.ccs_reconnected = Var(index, within=NonNegativeReals)
    m.reconnection_bounds = rows = ConstraintList()
    for i, t in index:
        prior = m.k_ccs[i, t - 1]
        amount = m.ccs_reconnected[i, t]
        maximum = owner.plant_big_m[i]
        rows.add(amount <= prior)
        rows.add(amount <= maximum * m.r[i, t])
        rows.add(amount <= maximum * m.y[i, t])
        rows.add(amount >= prior - maximum * (2 - m.r[i, t] - m.y[i, t]))


def reconnection_cost(owner, t, numeric=False):
    """One-time kCNY at the renewal date. No period weight or salvage credit."""
    if not t or not owner.reconnect_fraction:
        return 0.
    m = owner.model
    parts = []
    for i in owner.I:
        if (i, t) not in m.ccs_reconnected:
            continue
        if numeric:
            read = owner._solution_value
            amount = read("k_ccs", i, t - 1) if min(read("r", i, t), read("y", i, t)) > .5 else 0.
            if not isclose(read("ccs_reconnected", i, t), amount, abs_tol=1e-4, rel_tol=1e-6):
                raise ValueError(f"CCS reconnection stock mismatch at {i}/{t}")
        else:
            amount = m.ccs_reconnected[i, t]
        parts.append(capture_unit_cost(owner, i, t) * amount)
    return owner.reconnect_fraction * (fsum(parts) if numeric else quicksum(parts))


def audit_mixture(owner, results):
    """Rebuild route and budget ledgers from whole-kiln fuel, independent of treated fuel."""
    from collections import defaultdict

    read = owner._solution_value
    n = owner.mixed_capture_intervals
    efficiency = owner.config.CCS_PARAMS["capture_efficiency"]
    retention = owner.config.CCS_PARAMS.get("eor_storage_retention", 1.)
    results["direct_carbon_boundary"] = {
        "metric": "industry_net_direct",
        "eligible": "W5_residues_assumed_eligible_DSA_only" if owner.biomass_dsa_credit else "none",
        "excluded": ["capture_utilities", "upstream_supply", "transport_energy"],
        "lifecycle_removal_verified": False,
    }
    for t, year in enumerate(owner.years):
        routes = defaultdict(list)
        for row in results["co2_flow_routes"][year]:
            routes[row["plant_id"]].append(row)
        totals = defaultdict(float)
        for i in owner.I:
            plant = results["plants"][i]
            streams = routes[i]
            if len({row["type"] for row in streams}) > 1:
                raise ValueError(f"Mixed storage types at {i}/{year}")
            level = sum((1 << b) * round(read("mix_bit", i, t, b)) for b in range(n.bit_length())
                        if (i, t, b) in owner.model.mix_bit)
            share = level / n
            factor = share * efficiency
            F = plant["co2_gross"][year]
            B = owner.phi_bio * plant["af_bio_ktce"][year]
            R = owner.phi_rdf * plant["af_waste_ktce"][year]
            physical = factor * (F + B + R)
            dsa = bool(streams and streams[0]["type"] == "DSA")
            stored = factor * F * (1. if dsa else retention)
            biomass_dsa = factor * B if dsa else 0.
            credit = biomass_dsa if owner.biomass_dsa_credit else 0.
            def check(measured, expected, label):
                if not isclose(measured, expected, abs_tol=1e-4, rel_tol=2e-6):
                    raise ValueError(f"{label} mismatch {i}/{year}: {measured} vs {expected}")
            check(plant["captured_physical"][year], physical, "mixed physical capture")
            check(plant["captured"][year], factor * F, "mixed fossil/process capture")
            check(fsum(row["flow_kt"] for row in streams), physical, "mixed routes")
            check(plant["co2_net"][year], F - stored - credit, "net direct CO2")
            for row in streams:
                proportion = row["flow_kt"] / (F + B + R) if F + B + R > 0 else 0.
                check(row["fossil_flow_kt"], proportion * F, "route fossil/process")
                row["biomass_flow_kt"] = proportion * B
                row["rdf_biogenic_flow_kt"] = proportion * R
                row["biomass_dsa_credit_kt"] = proportion * B if dsa and owner.biomass_dsa_credit else 0.
            plant.setdefault("treated_smoke_fraction", {})[year] = share
            plant.setdefault("biomass_dsa_credit_kt", {})[year] = credit
            inherited = (plant["k_ccs"][owner.years[t-1]] if t and plant["r"][year]
                         and plant["y"][year] else 0.)
            plant.setdefault("ccs_reconnected_ktpa", {})[year] = inherited
            totals["ccs_reconnected_ktpa"] += inherited
            totals["captured_biomass_kt"] += factor * B
            totals["captured_rdf_biogenic_kt"] += factor * R
            totals["fossil_process_retained_kt"] += stored
            totals["biomass_dsa_stored_kt"] += biomass_dsa
            totals["biomass_dsa_credit_kt"] += credit
            totals["net_direct_before_biomass_credit_kt"] += F - stored
        results["summary"][year].update(totals)
