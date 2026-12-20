"""Pre-registered external exposure tests. These deliberately do not revise the primary fleet."""
from further import ExitStack,patch,contextmanager,D,ROOT,Case,joint,plan,sha256
from pathlib import Path
import pandas as pd
import further
MAPPING={'gem':'operating_envelope.csv','pms':'inflow_share.csv'}
def select(tag):
    return next((k for k in MAPPING if tag in (joint(k),plan(k))),None)
def cases():
    c=further.cases()
    for k in MAPPING:
        opt=c['s1_ordered'].options
        c[joint(k)]=Case(opt)
        c[plan(k)]=Case(('--rcr-af-allocation','national')+opt+('--rcr-match-mode','annual'),fuel_reference=joint(k))
    return c
def manifest(tag):
    k=select(tag)
    if not k:return further.manifest(tag)
    return dict(overlay=k,overlay_sha=sha256(Path(__file__)),external_sha=sha256(D/'historical'/MAPPING[k]),
                sensitivity_registration=sha256(ROOT/'v5/parameters/parameter_external_controls_20261215.md'))
@contextmanager
def controls(tag):
    k=select(tag)
    with ExitStack() as context:
        context.enter_context(further.controls(tag))
        if k=='gem':
            from src_v5.model.final_builder import V4Model
            from pyomo.environ import Constraint,quicksum
            v=pd.read_csv(D/'historical'/MAPPING[k]).set_index('province')
            assert len(v)==31 and abs(v.operating_Mtpa.sum()-1637.1)<1.e-7
            fn=V4Model._production_constraints
            def cap(builder,model):
                fn(builder,model)
                provinces=sorted(set(builder.province_map.values()))
                assert builder.years[1]==2030 and len(provinces)==30
                by={p:[i for i in builder.I if builder.province_map[i]==p] for p in provinces}
                for p in provinces:
                    current=sum(builder.cap[i] for i in by[p] if i in builder.data['af_eoy_eligible_ids'])
                    assert abs(current/1000.-v.loc[p,'design_Mtpa'])<1.e-6
                def limit(m,j):
                    p=provinces[j-1]
                    return quicksum(builder.cap[i]*m.y[i,1] for i in by[p])<=float(v.loc[p,'operating_Mtpa'])*1000.
                model.external_operating_capacity=Constraint(range(1,len(provinces)+1),rule=limit)
            context.enter_context(patch.object(V4Model,'_production_constraints',cap))
        if k=='pms':
            from src_v5.model.provincial_cement_market import ProvincialCementMarket as Market
            fn=Market.__init__
            def alt(self,builder,tables):
                v=tables['demand_shares'].copy()
                source=pd.read_csv(D/'historical'/MAPPING[k]).set_index(['province','year']).share
                assert len(source)==len(v)==248
                for j,r in v.iterrows():
                    if r.year>2025:v.loc[j,'share']=source[r.province,r.year]
                    else:assert abs(v.loc[j,'share']-source[r.province,r.year])<1.e-10
                assert max(abs(v.groupby('year').share.sum()-1.))<1.e-10
                fn(self,builder,dict(tables,demand_shares=v))
            context.enter_context(patch.object(Market,'__init__',alt))
        yield
