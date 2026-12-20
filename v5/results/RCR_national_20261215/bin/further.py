"""Single-difference checks registered in parameter_demand_diagnostics_20261215.md.
This module leaves all v5 production source files and previous overlays intact."""
import extensions as base
from extensions import ExitStack,patch,contextmanager,D,ROOT,Case,joint,plan,sha256
import pandas as pd
from pathlib import Path
import math
CONFIG={'lihigh':(),'bth10':(),'flat':(),'relhi':('--demand-scenario','d_high'),
        'rello':('--demand-scenario','d_low'),'blend':('--ccr-path-case','high'),
        'u10':('--min-operating-utilization','0.10'),'u40':('--min-operating-utilization','0.40'),
        'noTV':('--terminal-value-mode','none')}
POLICY={'relhi':'s2_slow_ordered','rello':'s3_deep_ordered'}
TRADE=['lihigh','bth10','flat']
def select(tag):return next((k for k in CONFIG if tag in (joint(k),plan(k))),None)
def cases():
    ans=base.cases();orig=ans['s1_ordered'].options
    for k,extra in CONFIG.items():
        ans[joint(k)]=Case(orig+extra)
        ans[plan(k)]=Case(('--rcr-af-allocation','national')+orig+extra+('--rcr-match-mode','annual'),fuel_reference=joint(k))
    return ans
def manifest(tag):
    k=select(tag)
    if not k:return base.manifest(tag)
    v=dict(overlay=k,overlay_sha=sha256(Path(__file__)),sensitivity_registration=sha256(ROOT/'v5/parameters/parameter_demand_diagnostics_20261215.md'))
    if k in TRADE:v['proportions_sha']=sha256(D/'tables'/('provincial_weights_'+k+'.csv'))
    if k in POLICY:v['normalization_sha']=sha256(D/'tables/policy_basis.csv')
    return v
@contextmanager
def controls(tag):
    k=select(tag)
    with ExitStack() as stack:
        stack.enter_context(base.controls(tag))
        if k in TRADE:
            from src_v5.model.provincial_cement_market import ProvincialCementMarket as Market
            init=Market.__init__
            def repoint(self,builder,tables):
                v=tables['demand_shares'].copy()
                changed=pd.read_csv(D/'tables'/('provincial_weights_'+k+'.csv')).set_index(['province','year']).share
                assert len(changed)==len(v)==248
                for j,r in v.iterrows():
                    if r.year>2025:v.loc[j,'share']=changed[r.province,r.year]
                    else:assert abs(r.share-changed[r.province,r.year])<1.e-10
                assert max(abs(v.groupby('year').share.sum()-1.))<1.e-10
                init(self,builder,dict(tables,demand_shares=v))
            stack.enter_context(patch.object(Market,'__init__',repoint))
        if k in POLICY:
            from src_v5.model.final_builder import V4Model
            fn=V4Model._demand_and_target_constraints
            profile=pd.read_csv(D/'tables/policy_basis.csv').set_index('matrix').loc[POLICY[k]]
            def normalized(self,model):
                fn(self,model)
                assert abs(self._cumulative_bau-profile.BAU_kt)<1.e-4
                assert abs(self._cumulative_target-profile.absolute_budget_kt)<1.e-5
                assert abs(self._terminal_2060_cap-profile.terminal_kt)<1.e-5
                value=float(profile.proportional_budget_kt)
                assert abs(.60*self._cumulative_bau-value)<1.e-4
                self._cumulative_target=value
                model.cumulative_budget.set_value(model.cumulative_budget.body<=value)
            stack.enter_context(patch.object(V4Model,'_demand_and_target_constraints',normalized))
        yield
