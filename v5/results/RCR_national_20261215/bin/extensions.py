"""Study-only controls registered in v5/parameters/parameter_results_20261215.md.
Each invocation is isolated and leaves the production loader and the 2025 calibration unchanged.
"""
from contextlib import contextmanager,ExitStack
from unittest.mock import patch
from pathlib import Path
import hashlib,json
import numpy as np
from cases import names,joint,plan
from run_rcr_revision import Case,matrix
from src_v5.provenance import sha256
D=Path(__file__).resolve().parents[1];ROOT=D.parents[2]
EXTRA={'r30':(),'r50':(),'road':(),'m29':(),'b75':(),'r30km':(),
    'yr15':('--ccs-min-operating-years','15'),'tilt':('--rcr-utilization-tilt',),
    'late':('--rcr-late-renewal',),'cal35':(),'hload':()}
def cases():
    d=matrix()
    for k,t in EXTRA.items():
        opt=d['s1_ordered'].options
        if k=='cal35':opt=tuple('through2035' if x=='through2030' else x for x in opt)
        if k=='hload':opt=tuple(x for x in opt if x!='--rcr-high-load-cost')
        d[joint(k)]=Case(opt+t)
        d[plan(k)]=Case(('--rcr-af-allocation','national')+opt+t+('--rcr-match-mode','annual'),fuel_reference=joint(k))
    return d
def code(case):
    return next((k for k in EXTRA if case in (joint(k),plan(k))),None)
def manifest(case):
    k=code(case)
    if not k:return {}
    return dict(overlay=k,overlay_sha=sha256(Path(__file__)),
                sensitivity_registration=sha256(ROOT/'v5/parameters/parameter_results_20261215.md'))
def rates(m,rows,years,ratios,k):
    """Recompute the delivered cost for each physical alternative, not its incumbent mix."""
    byprovince={p:i for i,p in m.names.items()};best={};bth={'北京','天津','河北'}
    for r in rows.sort_values('route_id').itertuples(index=False):
        i,j=byprovince[r.origin],byprovince[r.destination]
        if r.mode=='water' and k=='road':continue
        if k in ('r30','r50'):
            rate=.3 if k=='r30' else .5
            amount=rate*r.road_km+r.water_cny_per_t_km*r.water_km+r.terminal_cny_per_t+r.ferry_cny_per_t
            assert abs(amount-(r.unit_cost_cny_per_physical_t+(rate-.4)*r.road_km))<1e-6
        else:amount=r.unit_cost_cny_per_physical_t
        if k=='m29' and r.origin in bth and r.destination in bth:amount=0.
        for t,y in enumerate(years):
            if t==0:continue
            key=i,j,t
            val=amount*(ratios[y] if r.cargo=='clinker' else 1.)
            if key not in best or val<best[key][0]:best[key]=(val,r)
    m._inactive=[]
    for key in list(m.cost):
        if key[2]==0:continue
        if key not in best:
            assert k=='road';m._inactive.append(key)
        else:m.cost[key],m.route[key]=best[key]
    if k=='m29':assert sum(v==0 for v in m.cost.values())==42
    if k=='road':assert all(r.mode!='water' for p,r in m.route.items() if p[2]>0 and p not in m._inactive)
@contextmanager
def controls(case):
    k=code(case)
    with ExitStack() as stack:
        if k in ('road','m29','r30','r50'):
            from src_v5.model.provincial_cement_market import ProvincialCementMarket as M
            init=M.__init__;install=M.install
            def new_init(self,builder,tables):
                init(self,builder,tables)
                rates(self,tables['routes'],builder.years,builder.clinker_ratio_path,k)
            def new_install(self,builder,model):
                install(self,builder,model)
                for ij in self._inactive:model.f_cement_eq[ij].setub(0.)
            stack.enter_context(patch.object(M,'__init__',new_init));stack.enter_context(patch.object(M,'install',new_install))
        if k in ('b75','r30km'):
            from src_v5.model import af_matching as af
            def channels(owner,fixed):
                assert not fixed
                offset=0
                folders=[D/'inputs'/name for name in ('s1_ordered','short_radius_joint')]
                meta=[json.loads((f/'meta.json').read_text()) for f in folders]
                for path,params in zip(folders,meta):
                    assert sha256(path/'net.npz')==params['net_sha'] and params['af_cells_sha256']==owner.data['af_cells_sha256']
                    assert params['fr']['reference_road_km_future']==owner.fuel_freight.reference_future
                    for y,counts in params['pools'].items():
                        if int(y)>2025:
                            for f,v in counts.items():
                                assert all(abs(owner.data['af_alloc_'+f].get((p,int(y)),0)-q)<1e-9 for p,q in v.items())
                with np.load(folders[0]/'net.npz') as a,np.load(folders[1]/'net.npz') as b:
                    for j in range(420):
                        assert np.array_equal(a[f'key{j}'],b[f'key{j}'])
                        p,f,t=a[f'key{j}'];t=int(t)
                        record=b if (f=='bio' and k=='b75') or (f=='wst' and k=='r30km') else a
                        z=lambda name:record[f'D{j}_{name}']
                        net=af.Network((str(p),str(f),t),z('kilns'),z('origins'),z('capacity'),z('cell'),z('kiln'),z('km'),offset)
                        assert all(owner.province_map[int(i)]==p for i in net.kilns)
                        assert np.max(net.km,initial=0)<=1.36*({'b75':{'bio':75,'wst':50},'r30km':{'bio':50,'wst':30}}[k][str(f)])+1e-8
                        yield net
                        offset+=len(net.cell)
            stack.enter_context(patch.object(af,'networks',channels))
        yield
