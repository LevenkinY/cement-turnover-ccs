"""Recreate complete near-optimal planner sets in three distinct policy domains.
Currency bounds, nominees and reference schedules never move between these policy problems."""
from matched_hull import strengthen_plan
from certify import *
from cases import *
from decimal import Decimal,ROUND_CEILING
import fcntl
from jobs import room,task
SOURCES={'wY':'gwY','nY':'gnY','xY':'gExit','wN':'zn_wF','nN':'zn_npost','xN':'zn_xF'}
STEPS=(0,5,10,15,20,25,50)
def verify_load(a):
    # Historical exports stored the capture-load minimum, but not always the
    # production floor. Read the production rows themselves on BOTH matrices.
    rows={s:i for i,s in enumerate(a.rn)}
    cells=[rowid(s) for s in a.names if s.startswith('y(') and rowid(s)[1]>0]
    assert len(cells)==10815 and a.meta['mixture']==15
    positions=np.array([rows[f'c_u_util_lower({i}_{t})_'] for i,t in cells])
    y=np.array([a.byname[f'y({i}_{t})'] for i,t in cells])
    u=np.array([a.byname[f'u({i}_{t})'] for i,t in cells])
    assert np.isneginf(a.lo[positions]).all() and (a.up[positions]==0.).all()
    base=a.A[positions,:]
    assert base.nnz==2*len(y)
    assert np.all(np.asarray(base[np.arange(len(y)),y])==.30)
    assert np.all(np.asarray(base[np.arange(len(y)),u])==-1.)
    assert a.meta.get('min_utilization',.30)==.30
def cap(u,bp):return int(((Decimal(str(u))+1000)/(Decimal(1)-Decimal(bp)/Decimal(10000))).to_integral_value(rounding=ROUND_CEILING))
def load_money(asset,tag):
    d=R/asset;s=js(d/'audit.json')
    assert s['pass_check'] and s['solution_sha']==sha(d/'solution.npz') and s['matrix']==tag.tag and s['core_sha']==tag.sha
    z,v=unpack(tag,asset)
    assert abs(dot(tag.c,z)-s['obj'])<.01 and max(verify(tag,z,v,True)[0].values())<=1.e-6
    return z,s
def setup(spec,ref,prices=False):
    k=spec[0];rule=spec[1]
    assert spec in SOURCES
    t=joint(k);h=plan(k) if rule=='Y' else 'uniform_add_'+k
    a=Core(t);p=Core(h)
    assert a.net and not p.net
    assert p.meta['parent']==t and p.meta['parent_sha']==js(R/t/'reference.json')['solution']
    assert js(F/h/'contract.json')['mode']==('annual' if rule=='Y' else 'per_clinker')
    for field in ['budget','terminal','util_intensity','credit','mixture','years','ordered_exit','theta','inherit']:
        assert p.meta[field]==a.meta[field]
    assert a.meta['mixture']==15
    verify_load(p);verify_load(a)
    point,s=load_money(ref,p);_,q=load_money(t,a)
    u=Problem(p.A,p.c,p.l.copy(),p.u.copy(),p.lo,p.up,p.int.copy())
    strengthen(p,u)
    C,hp=strengthen_plan(p,point)
    u.A=sp.vstack([u.A,C],format='csc')
    u.lo=np.r_[u.lo,np.full(len(hp),-np.inf)];u.up=np.r_[u.up,hp]
    assert max(u.check(point).values())<.00002
    g,_,_=unify(a,'lower',disaggregate=True)
    strengthen(a,g)
    base_end=len(g.up)
    if prices:
        from separation import extend
        from mixed_hull import extend_mix
        from dualcheck import embed
        origin=k+'Gate';c0=js(R/origin/'summary.json')
        assert c0['status']==1 and not c0['ismip'] and c0['domain']['disaggregation']
        assert c0['domain']['matrix']==t and c0['domain']['lock']==0 and c0['domain']['core_sha']==a.sha
        assert c0['domain']['net_sha']==sha(a.net) and sha(R/origin/'inc.npz')==c0['inc_sha']
        assert c0['cols']==len(g.c) and c0['rows']==base_end
        prior=extend(a,g,origin,'q')
        assert a.meta['mixture']==15
        extend_mix(a,g,None,level=1)
        diagnostic=embed(a,g,{'width':0,'excess':prior,'excess_mode':'q'},t)
        assert abs(diagnostic['obj']-q['obj'])<.01
    c=len(g.c);r=len(g.lo)
    left=a.lockid;right=np.array([p.byname[a.names[j]] for j in left])
    assert set(right)==set(p.lockid) and len(left)==len(right)==23175
    n=len(left);i=np.arange(n)
    link=sp.csc_matrix((np.r_[np.ones(n),-np.ones(n)],(np.r_[i,i],np.r_[left,right+c])),shape=(n,c+len(u.c)))
    caprow=sp.csc_matrix(np.r_[np.zeros(c),u.c/1024.].reshape(1,-1))
    A=sp.vstack([sp.block_diag([g.A,u.A]),link,caprow],format='csc')
    lim=cap(s['obj'],10)
    m=Problem(A,np.r_[g.c,np.zeros(len(u.c))],np.r_[g.l,u.l],np.r_[g.u,u.u],
          np.r_[g.lo,u.lo,np.zeros(n),-np.inf],np.r_[g.up,u.up,np.zeros(n),lim/1024.],np.zeros(A.shape[1],bool))
    ceiling=math.ceil(q['obj']*1.12)
    scope=dict(kind='policy_set',spec=spec,planner=h,physical=t,source=ref,charge=s['obj'],planning_vector=s['solution_sha'],
        plan_core=p.sha,physical_core=a.sha,network=sha(a.net),parent=p.meta['parent_sha'],nominal=q['obj'],ties=n,
        price_limit=lim,threshold=ceiling,row0=r,columns0=c,steps=list(STEPS),epsilon=.001)
    if prices:scope.update(haul_cuts=True,base_end=base_end,extra=prior,reference=origin,vector=c0['inc_sha'])
    print(spec,ref,A.shape,A.nnz,scope['price_limit'],flush=True)
    return m,scope
def solve(spec,job,time_limit,technique='simple'):
    key=spec[0];target=plan(key) if spec[1]=='Y' else 'uniform_add_'+key
    offers={}
    for f in sorted(R.glob('*/audit.json')):
        x=js(f)
        if x.get('matrix')!=target or not x.get('pass_check'):continue
        if not (f.parent/'solution.npz').exists():continue
        assert sha(f.parent/'solution.npz')==x['solution_sha']
        offers[f.parent.name]=x['obj']
    assert SOURCES[spec] in offers
    best=min(offers,key=offers.get)
    assert technique in ('simple','prices')
    m,s=setup(spec,best,technique=='prices');gc.collect()
    q,v=copt(m,R/job,int(time_limit),.001,threads=7,tasks=1,mem=29500,extras=dict(LpMethod=2,Crossover=0,BarThreads=7,DualTol=1.e-7),scope=s)
    dump(R/job/'planner_selection.json',dict(eligible=offers,chosen=best,criterion='least verified plan cost'))
    if q['status']!=1:return
    d=evaluate(m,np.load(R/job/'pi.npy'),threshold=s['threshold'])
    assert d['lower']<q['ub']+100.
    d.update(domain=s,model=q['problem_sha'],pi_sha=q['pi_sha'],solver_lp=q['ub'])
    dump(R/job/'certificate.json',d);print(job,d['lower'],flush=True)
def replay(job):
    f=W/'cert'/('bounds_'+job+'.json')
    if f.exists():return
    q=js(R/job/'summary.json');s=q['domain'];d=js(R/job/'certificate.json');proof=sha(R/job/'pi.npy')
    assert s==d['domain'] and proof==d['pi_sha']==q['pi_sha'] and q['status']==1 and not q['ismip']
    m,h=setup(s['spec'],s['source'],s.get('haul_cuts',False));assert h==s
    my=digest_problem(m);their=q['problem_sha'];assert d['model']==their
    pi=np.load(R/job/'pi.npy');assert pi[-1]<=0.
    fcost=js(W/'measurements'/s['source']/'checks.json')
    assert fcost['pass_check'] and abs(fcost['obj']-s['charge'])<.01 and fcost['matrix']==s['planner']
    origin=js(W/'measurements'/s['physical']/'checks.json')
    assert origin['pass_check'] and origin['core_sha']==s['physical_core'] and abs(origin['obj']-s['nominal'])<.01
    tests=[];diff=0.
    if my!=their:
        a=R/('haul_'+s['network']+'_open');meta=js(a/'rhs.json')
        assert sha(a/'supports.npz')==meta['sha']
        rhs=np.load(a/'supports.npz')['rhs'];hi=m.up[:s.get('base_end',s['row0'])]
        pos=np.flatnonzero((hi>0.)&np.isfinite(hi))[-len(rhs):]
        before=hi[pos].copy();diff=float(abs(before-rhs).max())
        assert diff<1.e-7 and np.max(abs(before-rhs)/(1.+abs(rhs)))<1.e-12
        hi[pos]=rhs;assert digest_problem(m)==their
        hi[pos]=before;assert digest_problem(m)==my
    prev=np.inf
    for bp in STEPS:
        u=cap(s['charge'],bp);m.up[-1]=u/1024.
        z=evaluate(m,pi,threshold=s['threshold'])
        if bp==10:
            assert u==s['price_limit'] and abs(z['cert']-d['cert'])<2.
        assert z['lower']<=prev+1. and z['lower']==math.floor(z['cert'])-1000.
        prev=z['lower']
        tests.append(dict(tolerance=bp,cutoff_money=u,adopted=min(z['lower'],d['lower']) if bp==10 else z['lower'],**z))
    result=dict(domain=s,model_cloud=their,model_mac=my,support_difference=diff,source_pi_sha=proof,
        checked=tests,checker=sha(__file__))
    dump(f,result);print(job,'verified',[(r['tolerance'],r['adopted']/1.e5) for r in tests])
def queue(cases):
    end=time.monotonic()+14*3600
    for spec in cases:
        if (W/'STOP').exists() or time.monotonic()>end:return
        job='allPlans'+spec
        task(job,f'bin/policy_sets.py solve {spec} {job} 1940',2440,'full')
def report(folder):
    from panel import Evidence,output,information,origin
    from box_values import final
    b=Evidence(folder);rows=[]
    for file in sorted((W/'cert').glob('bounds_allPlans*.json')):
        j=file.stem.removeprefix('bounds_');v=js(file);d=v['domain']
        assert sha(R/j/'pi.npy')==v['source_pi_sha'] and v['model_cloud']==js(R/j/'summary.json')['problem_sha']
        assert origin(d['physical'])==d['physical_core'] and origin(d['planner'])==d['plan_core']
        assert d['network']==information(d['physical'])['net_sha']
        x=b.expense(d['physical']);y=b.expense(d['planner'])
        for z in v['checked']:
            k=z['tolerance'];assert z['cutoff_money']==cap(d['charge'],k)
            lb=final(j,z['adopted'],k)/1.e5
            rows.append(dict(arm=d['spec'][0],rule=d['spec'][1],job=j,basis_points=k,tolerance_pct=k/100.,haul_cuts=d.get('haul_cuts',False),
                initial_lower=z['adopted']/1.e5,improved_columns=lb>z['adopted']/1.e5,
                nominal=d['physical'],plan=d['planner'],planner_U=d['source'],ceiling=z['cutoff_money']/1.e5,
                best_plan_gap_pct=y.gap,covered_minimum=lb,verified_spatial=x.hi,true_U=x.U,signed_minimum=lb-x.U,
                loss_lower=max(0.,lb-x.U),separated=lb>x.U))
    if rows:
        import pandas as pd
        entire=pd.DataFrame(rows)
        output(entire,folder,'policy_bound_sources')
        keys=['arm','rule','basis_points']
        chosen=entire.loc[entire.groupby(keys).covered_minimum.idxmax()].sort_values(keys)
        assert not chosen.duplicated(keys).any()
        for _,x in chosen.groupby(['arm','rule']):
            assert len(x)==7 and x.loss_lower.is_monotonic_decreasing
        output(chosen,folder,'policy_set_bounds')
    print('policy-wide certifications',len(rows))
if __name__=='__main__':
    if sys.argv[1]=='test':
        for spec in sys.argv[2:]:m,d=setup(spec,SOURCES[spec]);del m;gc.collect()
    elif sys.argv[1]=='solve':solve(*sys.argv[2:])
    elif sys.argv[1]=='check':replay(sys.argv[2])
    elif sys.argv[1]=='table':report(Path(sys.argv[2]))
    else:queue(sys.argv[1:])
