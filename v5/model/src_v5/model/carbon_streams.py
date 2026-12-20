"""Annual physical capture streams. The current W5 model additionally calls
mixed_capture.bind_mixture and applies a separate biomass-DSA budget credit.
The following variable-mix description applies only to legacy fleets.

For phi > 0, annual production is partitioned into treated streams delivered to
each sink and an untreated remainder. Each stream has one capture efficiency
for fossil and biogenic carbon. AF shares may differ between annual operating
segments; this is not a constant-composition whole-year flue-gas assumption.
"""
from pyomo.environ import Constraint, Expression, NonNegativeReals, Var


def add_carbon_streams(owner, m, efficiency, phi):
    theta_at = getattr(owner, "technical_tsr_at", None)
    if theta_at is None:
        theta_at = lambda t: float(owner.config.AF_TECHNICAL_TSR_CEILING)
    beta = float(owner.config.BETA_AF)
    coal = float(owner.coal_ef)
    by_plant = {i: [] for i in owner.I}
    fossil_terms = {i: [] for i in owner.I}
    af_terms = {i: [] for i in owner.I}

    def coefficients(i, t):
        year = owner.years[t]
        heat = owner.plant_heat_intensity[i] * (1 - owner.ee_path[year])
        arm = owner.arm_path.get((owner.province_map[i], year), 0.0)
        process = float(owner.emission_factors[i]['proc_ef']) * (1 - arm)
        return heat, process + coal * heat

    for kind, pairs in [('dsa', owner.ps_dsa), ('eor', owner.ps_eor)]:
        index = getattr(m, 'PS_' + kind)
        q = Var(index, m.T, within=NonNegativeReals)
        a = Var(index, m.T, within=NonNegativeReals)
        setattr(m, 'capture_stream_q_' + kind, q)
        setattr(m, 'capture_stream_af_' + kind, a)
        fossil = Expression(index, m.T, rule=lambda mm, i, s, t, q=q, a=a:
                            efficiency * (coefficients(i, t)[1] * q[i, s, t]
                                          - beta * coal * a[i, s, t]))
        setattr(m, 'fossil_flow_' + kind, fossil)
        flow = getattr(m, 'f_p_' + kind)
        setattr(m, 'capture_stream_flow_' + kind, Constraint(
            index, m.T, rule=lambda mm, i, s, t, flow=flow, fossil=fossil, a=a:
            flow[i, s, t] == fossil[i, s, t] + efficiency * phi * a[i, s, t]))
        setattr(m, 'capture_stream_heat_' + kind, Constraint(
            index, m.T, rule=lambda mm, i, s, t, q=q, a=a:
            a[i, s, t] <= theta_at(t) * coefficients(i, t)[0] * q[i, s, t]))
        for i, s in pairs:
            by_plant[i].append((q, s))
            af_terms[i].append((a, s))
            fossil_terms[i].append((fossil, s))

    m.capture_stream_production = Expression(m.I, m.T, rule=lambda mm, i, t:
        sum(q[i, s, t] for q, s in by_plant[i]))
    m.af_captured_energy = Var(m.I, m.T, within=NonNegativeReals)
    m.capture_stream_af_balance = Constraint(m.I, m.T, rule=lambda mm, i, t:
        mm.af_captured_energy[i, t] == sum(a[i, s, t] for a, s in af_terms[i]))
    m.capture_stream_fossil_balance = Constraint(m.I, m.T, rule=lambda mm, i, t:
        mm.captured[i, t] == sum(f[i, s, t] for f, s in fossil_terms[i]))
    m.capture_stream_production_bound = Constraint(m.I, m.T, rule=lambda mm, i, t:
        mm.capture_stream_production[i, t] <= owner.cap[i] * mm.u[i, t])
    m.capture_stream_status = Constraint(m.I, m.T, rule=lambda mm, i, t:
        mm.capture_stream_production[i, t] <= owner.cap[i] * mm.z[i, t])
    m.capture_stream_af_bound = Constraint(m.I, m.T, rule=lambda mm, i, t:
        mm.af_captured_energy[i, t] <= mm.af_supply[i, t])
    m.capture_stream_untreated_heat = Constraint(m.I, m.T, rule=lambda mm, i, t:
        mm.af_supply[i, t] - mm.af_captured_energy[i, t]
        <= theta_at(t) * coefficients(i, t)[0]
        * (owner.cap[i] * mm.u[i, t] - mm.capture_stream_production[i, t]))
    m.captured_gross = Expression(m.I, m.T, rule=lambda mm, i, t:
        mm.captured[i, t] + efficiency * phi * mm.af_captured_energy[i, t])


def fossil_flow_value(owner, kind, i, s, t):
    if owner.split_fuel_carbon:
        physical = owner._solution_value('f_p_' + kind, i, s, t)
        gross = sum(owner._solution_value('f_p_' + kind, i, j, t)
                    for j in owner.capture_sinks_by_type[i, kind])
        bio = split_fuel_biogenic_capture(owner, i, kind, t)
        return physical * (1 - bio / gross) if gross > 1e-12 else 0.
    if owner.af_biogenic_co2_per_tce <= 0:
        return owner._solution_value('f_p_' + kind, i, s, t)
    year = owner.years[t]
    heat = owner.plant_heat_intensity[i] * (1 - owner.ee_path[year])
    process = float(owner.emission_factors[i]['proc_ef']) * (
        1 - owner.arm_path.get((owner.province_map[i], year), 0.0))
    q = owner._solution_value('capture_stream_q_' + kind, i, s, t)
    a = owner._solution_value('capture_stream_af_' + kind, i, s, t)
    return float(owner.config.CCS_PARAMS['capture_efficiency']) * (
        (process + owner.coal_ef * heat) * q
        - float(owner.config.BETA_AF) * owner.coal_ef * a)


def add_split_fuel_streams(owner, m, efficiency):
    """Track annual segments by storage type, the level at which retention differs.

    Sinks of one type share retention. Their pipelines and injectors still carry
    distinct physical flows, but do not need individual production/fuel splits.
    """
    from pyomo.environ import Set

    sinks = {}
    kinds = {i: [] for i in owner.I}
    for kind, pairs in (("dsa", owner.ps_dsa), ("eor", owner.ps_eor)):
        for i, s in pairs:
            sinks.setdefault((i, kind), []).append(s)
    for i, kind in sinks:
        kinds[i].append(kind)
    owner.capture_sinks_by_type = sinks
    m.capture_segments = Set(dimen=3, initialize=[
        (i, kind, t) for i, kind in sinks for t in owner.T
        if not (m.z[i, t].fixed and m.z[i, t].value == 0)])
    m.treated_clinker = Var(m.capture_segments, within=NonNegativeReals)
    m.treated_bio = Var(m.capture_segments, within=NonNegativeReals)
    m.treated_rdf = Var(m.capture_segments, within=NonNegativeReals)

    def heat(i, t):
        return owner.plant_heat_intensity[i] * (1 - owner.ee_path[owner.years[t]])

    def fossil(mm, i, kind, t):
        arm = owner.arm_path.get((owner.province_map[i], owner.years[t]), 0.)
        process = owner.emission_factors[i]["proc_ef"] * (1 - arm)
        q = mm.treated_clinker[i, kind, t]
        credit = (owner.beta_bio * mm.treated_bio[i, kind, t]
                  + owner.beta_rdf * mm.treated_rdf[i, kind, t])
        return efficiency * (process * q + owner.coal_ef * (heat(i, t) * q - credit))

    m.treated_fossil = Expression(m.capture_segments, rule=fossil)
    m.treated_biogenic = Expression(m.capture_segments, rule=lambda mm, i, k, t:
        efficiency * (owner.phi_bio * mm.treated_bio[i, k, t]
                      + owner.phi_rdf * mm.treated_rdf[i, k, t]))
    m.treated_heat_cap = Constraint(m.capture_segments, rule=lambda mm, i, k, t:
        mm.treated_bio[i, k, t] + mm.treated_rdf[i, k, t]
        <= owner.technical_tsr_at(t) * heat(i, t) * mm.treated_clinker[i, k, t])

    def pipeline_balance(mm, i, k, t):
        flows = getattr(mm, "f_p_" + k)
        total = sum(flows[i, s, t] for s in sinks[i, k])
        if (i, k, t) not in mm.capture_segments:
            return total == 0
        return total == mm.treated_fossil[i, k, t] + mm.treated_biogenic[i, k, t]

    m.stream_pipeline_balance = Constraint(list(sinks), m.T, rule=pipeline_balance)

    def total(component, i, t):
        return sum(component[i, k, t] for k in kinds[i] if (i, k, t) in m.capture_segments)

    m.treated_bio_total = Expression(m.I, m.T, rule=lambda mm, i, t: total(mm.treated_bio, i, t))
    m.treated_rdf_total = Expression(m.I, m.T, rule=lambda mm, i, t: total(mm.treated_rdf, i, t))
    m.treated_clinker_total = Expression(m.I, m.T, rule=lambda mm, i, t: total(mm.treated_clinker, i, t))
    m.treated_bio_limit = Constraint(m.I, m.T, rule=lambda mm, i, t:
        mm.treated_bio_total[i, t] <= mm.af_bio[i, t])
    m.treated_rdf_limit = Constraint(m.I, m.T, rule=lambda mm, i, t:
        mm.treated_rdf_total[i, t] <= mm.af_supply[i, t] - mm.af_bio[i, t])
    m.untreated_heat_limit = Constraint(m.I, m.T, rule=lambda mm, i, t:
        mm.af_supply[i, t] - mm.treated_bio_total[i, t] - mm.treated_rdf_total[i, t]
        <= owner.technical_tsr_at(t) * heat(i, t)
        * (owner.cap[i] * mm.u[i, t] - mm.treated_clinker_total[i, t]))
    m.treated_clinker_limit = Constraint(m.I, m.T, rule=lambda mm, i, t:
        mm.treated_clinker_total[i, t] <= owner.cap[i] * mm.u[i, t])
    m.stream_fossil_capture = Constraint(m.I, m.T, rule=lambda mm, i, t:
        mm.captured[i, t] == total(mm.treated_fossil, i, t))
    m.captured_gross = Expression(m.I, m.T, rule=lambda mm, i, t:
        mm.captured[i, t] + total(mm.treated_biogenic, i, t))


def split_fuel_biogenic_capture(owner, i, kind, t):
    if (i, kind, t) not in owner.model.capture_segments:
        return 0.
    return owner.config.CCS_PARAMS["capture_efficiency"] * (
        owner.phi_bio * owner._solution_value("treated_bio", i, kind, t)
        + owner.phi_rdf * owner._solution_value("treated_rdf", i, kind, t))
