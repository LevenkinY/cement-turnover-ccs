"""Lower bound on the amount of kiln capacity with different operating status in
two independent near-optimal portfolios. Only individual cost caps. No y or r ties."""
from policy_sets import cap,load_money,verify_load,STEPS
from matched_hull import strengthen_plan
from source_prices import *
from physical_boxes import boxes
from dualcheck import embed
from jobs import task,room
import fcntl,traceback
DEST=W/'cert'/'asset_distance'
CHOICE={'Y':'gPrimeY','N':'gPrimeN'}
ORIGINAL='remainingClean'
def build_distance(code,span):
    assert code in CHOICE and span in ['total','end']
    a,g,scope=construct(['mixTight'])
    base=js(R/'LPgroup'/'summary.json')
    assert scope==base['domain'] and base['status']==1 and base['domain']['matrix']=='B'
    true_hash=digest_problem(g)
    if true_hash!=base['problem_sha']:
        m=js(W/'cert/coefficient_replay/LPgroup.json')
        assert m['verified'] and true_hash==m['mac'] and m['cloud']==base['problem_sha']
    p=Core('check_'+code)
    assert p.meta['parent_sha']==js(B/'contract.json')['s1_result_sha256']
    assert js(F/p.tag/'contract.json')['mode']==('annual' if code=='Y' else 'per_clinker')
    # The legacy B bundle omits the mixture key. Match both fingerprints
    # before reading the central export of exactly the same model.
    central=js(F/'s1_ordered/meta.json')
    from transport_identity import identity as same_network
    same=same_network()
    assert a.sha==central['core_sha']==same['matrix'] and sha(a.net)==same['earlier']
    assert central['net_sha']==same['current'] and same['verified']
    a.meta=central
    verify_load(a);verify_load(p)
    v,t=load_money(ORIGINAL,a);x,s=load_money(CHOICE[code],p)
    info=boxes(a,g,True,ORIGINAL)
    assert info['after_excess']==len(g.c) and np.isfinite(g.u[len(a.c):]).all()
    mapping=embed(a,g,scope,ORIGINAL);assert abs(mapping['obj']-t['obj'])<.01
    u=Problem(p.A,p.c,p.l.copy(),p.u.copy(),p.lo,p.up,p.int.copy());strengthen(p,u)
    C,H=strengthen_plan(p,x)
    u.A=sp.vstack([u.A,C],format='csc')
    u.lo=np.r_[u.lo,np.full(len(H),-np.inf)];u.up=np.r_[u.up,H]
    assert max(u.check(x).values())<.00002
    with (F/'s1_ordered/fleet.csv').open() as f:caps={int(r['plant_id']):float(r['cap_ktpa']) for r in csv.DictReader(f)}
    with (F/p.tag/'fleet.csv').open() as f:
        assert {int(r['plant_id']):float(r['cap_ktpa']) for r in csv.DictReader(f)}==caps
    w=js(F/'s1_ordered/meta.json')['periods']
    tspan=[7] if span=='end' else range(1,8)
    keys=[(i,y) for y in tspan for i in sorted(caps)]
    names=[f'y({i}_{y})' for i,y in keys]
    ai=np.array([a.byname[k] for k in names]);pi=np.array([p.byname[k] for k in names])
    assert len(ai)==len(pi)==1545*len(tspan)
    assert a.int[ai].all() and p.int[pi].all()
    n=len(keys);c=len(g.c);h=len(u.c);cols=c+h+n
    weight=np.array([caps[i]*(float(w[str(2025+y*5)]) if span=='total' else 1.) for i,y in keys])
    z=np.abs(np.rint(v[ai])-np.rint(x[pi]))
    assert (z<=1.).all() and weight.min()>0.
    observed=math.fsum(weight*z)/1000.
    # |yG-yP| <= delta, variable delta belongs to [0,1] for binary decisions.
    low=np.arange(n);rows=np.tile(low,3)
    cols0=np.r_[ai,c+pi,c+h+low]
    up=np.ones(n)
    J=sp.csc_matrix((np.r_[up,-up,-up],(rows,cols0)),shape=(n,cols))
    K=sp.csc_matrix((np.r_[-up,up,-up],(rows,cols0)),shape=(n,cols))
    ic=sp.csc_matrix(np.r_[v,np.zeros(c-len(v)),x,z].reshape(-1,1))
    assert np.max((J@ic).toarray())<.00001 and np.max((K@ic).toarray())<.00001
    gcap=cap(t['obj'],10);pcap=cap(s['obj'],10)
    gc0=sp.csc_matrix(np.r_[g.c/1024.,np.zeros(h+n)].reshape(1,-1))
    pc0=sp.csc_matrix(np.r_[np.zeros(c),u.c/1024.,np.zeros(n)].reshape(1,-1))
    A=sp.vstack([sp.block_diag([g.A,u.A,sp.csc_matrix((0,n))],format='csc'),J,K,gc0,pc0],format='csc')
    scale=50. if span=='total' else 1000.
    m=Problem(A,np.r_[np.zeros(c+h),scale*weight],np.r_[g.l,u.l,np.zeros(n)],np.r_[g.u,u.u,up],
              np.r_[g.lo,u.lo,np.full(2*n+2,-np.inf)],np.r_[g.up,u.up,np.zeros(2*n),gcap/1024.,pcap/1024.],
              np.zeros(cols,bool))
    info0=dict(kind='asset_distance',span=span,code=code,physical='B',matrix=p.tag,core_sha=p.sha,
           plan_point=CHOICE[code],real_point=ORIGINAL,physical_core=a.sha,transport=sha(a.net),
           geo_model=base['problem_sha'],parent=sha(R/'LPgroup/summary.json'),planner_model=digest_problem(u),
           weight=packed_hash(weight),link_count=0,comparisons=n,measure='Mt' if span=='total' else 'Mtpa',
           gcap=gcap,pcap=pcap,PU=s['obj'],GU=t['obj'],plan=s['solution_sha'],geo=t['solution_sha'],
           scale=scale,observed=observed,box=info,common_network=same['digest'],rowsG=len(g.up),columnsG=c)
    assert m.A.shape==(len(g.up)+len(u.up)+2*n+2,cols) and (np.isfinite(m.lo)|np.isfinite(m.up)).all()
    print('compare',code,span,m.A.shape,m.A.nnz,observed,flush=True)
    return m,info0
def profile(m,pi,d,bp):
    assert len(pi)==len(m.up) and (pi[-2:]<=0.).all()
    c1=cap(d['GU'],bp);c2=cap(d['PU'],bp)
    m.up[-2:]=[c1/1024.,c2/1024.]
    r=evaluate(m,pi)
    r.update(bp=bp,real_cap=c1,planning_cap=c2,amount=max(0.,r['lower']/d['scale']/1000.))
    return r
def solve(code,span,name,mode):
    m,d=build_distance(code,span)
    assert d['geo_model']==js(R/'LPgroup/summary.json')['problem_sha'];gc.collect()
    r,_=copt(m,R/name,2800,.001,threads=6,tasks=1,mem=20300,
             extras=dict(LpMethod=2,Crossover=int(mode),BarThreads=6,DualTol=1.e-7),scope=d)
    if r['status']!=1:return
    val=profile(m,np.load(R/name/'pi.npy'),d,10)
    assert val['lower']<=r['ub']+300. and val['amount']<=d['observed']+.001
    val.update(domain=d,hash=r['problem_sha'],price=r['pi_sha'])
    dump(R/name/'separation.json',val);print('capacity',code,span,val['amount'],flush=True)
def identity(m,target):
    digest=digest_problem(m)
    if digest==target:return dict(local=digest,cloud=target,changed=0)
    q=js(W/'cert/coefficient_replay/LPgroup.json')
    path=R/('haul_'+q['domain'])/'supports.npz';assert sha(path)==q['support'] and q['verified']
    rhs=np.load(path)['rhs']
    base=js(R/'LPgroup/summary.json');s=base['domain']
    end=base['rows']-s.get('extra_mixed',0)-s.get('added_group_rows',0)
    start=q['changed_from_row']
    pos=np.flatnonzero((m.up[:end]>0)&np.isfinite(m.up[:end]))[-len(rhs):]
    assert len(pos)==len(rhs) and pos[0]==start
    raw=m.up[pos].copy();abs_err=abs(rhs-raw)
    assert max(abs_err)<=1.e-7 and max(abs_err/(abs(rhs)+1.))<=1.e-12
    assert int((abs_err>0.).sum())==q['count']
    m.up[pos]=rhs;assert digest_problem(m)==target
    m.up[pos]=raw;assert digest_problem(m)==digest
    return dict(local=digest,cloud=target,changed=q['count'],max_error=abs_err.max(),reference=q['support'])
def replay(name):
    root=R/name;r=js(root/'summary.json');b=js(root/'separation.json');d=b['domain']
    if r['domain']['kind']=='terminal_cost_prices':
        from terminal_tilt import verify as restored
        return restored(name)
    if r['domain']['kind']=='terminal_distance_prices':
        from terminal_prices import verify as certificate
        return certificate(name)
    assert d==r['domain'] and not r['ismip'] and d['kind']=='asset_distance'
    if r.get('prices_only'):
        assert not r['accepted_primal'] and not {'ub','gap','lb'}.intersection(r)
        assert b['independent_pricing'] and r['status']==b['source_status']
        if r.get('ipx_prices'):
            assert r['solver']=='HiGHS' and r['dual_vector'] and r['status'] in (7,13,15)
        elif r.get('mac_prices'):
            assert r['solver']=='Gurobi' and r['status'] in (2,13)
        else:assert r['solver']=='COPT' and r['status'] in (1,5,7)
        assert r['solutions']==1 and d['objective_divisor'] in (1024,16384) and name.endswith('Pricing')
    else:assert r['status']==1
    assert b['price']==r['pi_sha']==sha(root/'pi.npy') and b['hash']==r['problem_sha']
    receipt=DEST/(name+'.json')
    if receipt.exists():assert js(receipt)['source']==sha(root/'separation.json');return
    for pt,k in [(d['real_point'],'GU'),(d['plan_point'],'PU')]:
        u=js(W/'measurements'/pt/'checks.json')
        assert u['pass_check'] and abs(u['obj']-d[k])<.01
    assert js(W/'cert'/('unpartitioned_'+ORIGINAL+'.json'))['passed']
    m,s=build_distance(d['code'],d['span'])
    divisor=int(d.get('objective_divisor',1))
    assert divisor in (1,1024,16384)
    assert {k:v for k,v in d.items() if k not in ('objective_divisor','original_proposal')}==s
    if divisor!=1:
        label=d['original_proposal'];original=js(R/label/'run.json')
        assert original['domain']==s and original['problem_sha']==b['unscaled']
        identity(m,b['unscaled'])
        cost=m.c.copy();m.c/=divisor
    pair=identity(m,b['hash']);pi=np.load(root/'pi.npy')*divisor;values=[]
    if divisor!=1:
        m.c*=divisor
        assert np.array_equal(m.c,cost) and packed_hash(pi)==b['prices_in_original_units']
    for bp in STEPS:
        res=profile(m,pi,d,bp)
        if bp==10:
            assert abs(res['cert']-b['cert'])<3.
            res['amount']=min(res['amount'],b['amount'])
        values.append(res)
    assert max(np.diff([v['amount'] for v in values]))<.00001
    DEST.mkdir(exist_ok=True,parents=True)
    dump(receipt,dict(name=name,source=sha(root/'separation.json'),domain=d,model=pair,points=values))
    print(name,'capacity separation',values[2]['amount'])
def schedule(spans):
    end=time.monotonic()+8.*3600
    for span in spans:
        for code in ('Y','N'):
            if (W/'STOP').exists() or time.monotonic()>end:return
            key='distance_'+span+'_'+code
            if (R/key/'run.json').exists():continue
            while not room(72) or os.getloadavg()[0]>21.5 or not (R/'allPlanswYFiner/summary.json').exists():
                if (W/'STOP').exists() or time.monotonic()>end:return
                time.sleep(62)
            task(key,f'bin/asset_distance.py solve {code} {span} {key} 0',3190,'assetLP')
def review():
    failed=[]
    for p in sorted(R.glob('distance_*/separation.json')):
        with (W/'work/mac_audit.lock').open('a') as h:
            fcntl.flock(h,fcntl.LOCK_EX)
            try:replay(p.parent.name)
            except Exception:traceback.print_exc();failed.append(p.parent.name)
            gc.collect()
    print('errors',failed)
    if failed:raise SystemExit(1)
if __name__=='__main__':
    if sys.argv[1]=='solve':solve(*sys.argv[2:])
    if sys.argv[1]=='prep':build_distance(*sys.argv[2:])
    if sys.argv[1]=='batch':schedule(sys.argv[2:])
    if sys.argv[1]=='check':review()
