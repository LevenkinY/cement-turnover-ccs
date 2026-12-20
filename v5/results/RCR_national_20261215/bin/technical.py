"""Additional paired demands on individual technologies, registered before implementation.
These cases are scoped to the batch. The 2025 controls and native commercial model are untouched."""
from external_validity import D,ROOT,Case,joint,plan,sha256
from pathlib import Path
import external_validity as prior
controls=prior.controls
FIELDS={'ab30':dict(biomass_ceiling=.30),'well26':dict(sink_ceiling_Mtpa=26.6)}
def cases():
    result=prior.cases()
    for k in FIELDS:
        opts=result['s1_ordered'].options
        result[joint(k)]=Case(opts)
        result[plan(k)]=Case(('--rcr-af-allocation','national')+opts+('--rcr-match-mode','annual'),fuel_reference=joint(k))
    return result
def manifest(case):
    for k,values in FIELDS.items():
        if case in (joint(k),plan(k)):
            return dict(overlay=k,overlay_sha=sha256(Path(__file__)),**values,
                        sensitivity_registration=sha256(ROOT/'v5/parameters/parameter_technical_limits_20261215.md'))
    return prior.manifest(case)
def impose(builder,m,spec):
    if spec.get('overlay') not in FIELDS:return
    from pyomo.environ import Constraint,value
    later=list(builder.T)[1:]
    assert [builder.years[t] for t in later]==list(range(2030,2061,5))
    if 'biomass_ceiling' in spec:
        limit=spec['biomass_ceiling']
        assert limit==.3 and all(builder.technical_tsr_at(t)==.6 for t in later)
        def ceiling(model,i,t):return model.af_bio[i,t]<=limit*builder._heat_demand(model,i,t)
        m.revision_biomass_limit=Constraint(m.I,later,rule=ceiling)
        assert len(m.revision_biomass_limit)==10815
    if 'sink_ceiling_Mtpa' in spec:
        ceiling=spec['sink_ceiling_Mtpa']*1.e3
        assert ceiling==26600. and ceiling==50.*.532*1000.
        changed=0
        for kind in ['dsa','eor']:
            for (s,t),row in getattr(m,kind+'_rate_cap').items():
                if not t:continue
                previous=float(value(row.upper))
                assert previous>=0. and row.lower is None
                if previous>ceiling:
                    row.set_value(row.body<=ceiling)
                    changed+=1
        assert changed>0
        spec['tight_rows']=changed
