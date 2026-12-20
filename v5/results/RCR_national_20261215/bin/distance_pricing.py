"""Get candidate row multipliers for an independent weak-duality calculation.
No primal, optimum, solver bound or gap from this price construction is used.
On both platforms certify the ORIGINAL physical objective after restoring its
units. All rows, including the two monetary ceilings, are explicitly priced.
"""
from asset_distance import *
DIVISOR=16384
def proposal(m,out,d):
    import coptpy as cp
    out.mkdir(exist_ok=False)
    n=len(m.c);rows=len(m.up)
    assert not m.int.any() and m.A.shape==(rows,n)
    pars=dict(Threads=5,TimeLimit=5140,MemLimit=20800,LpMethod=2,Crossover=0,
        BarThreads=5,BarIterLimit=760,FeasTol=1.e-6,DualTol=1.e-6,LogToConsole=0)
    history=dict(label=out.name,solver='COPT',version='.'.join(str(getattr(cp.COPT,'VERSION_'+i))
         for i in ('MAJOR','MINOR','TECHNICAL')),driver_sha=sha(__file__),domain=d,
         problem_sha=digest_problem(m),ismip=False,params=pars,rows=rows,cols=n,binaries=0,
         coefficients=m.A.nnz,started_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),
         prices_only=True,accepted_primal=False)
    dump(out/'run.json',history)
    e=cp.Envr();model=e.createModel('distance_prices')
    model.setLogFile(str(out/'solver.log'))
    for key,x in pars.items():model.setParam(key,x)
    lim=cp.COPT.INFINITY
    model.loadMatrix(m.c,m.A,np.maximum(m.lo,-lim),np.minimum(m.up,lim),
                  np.maximum(m.l,-lim),np.minimum(m.u,lim),np.full(n,'C'))
    assert (model.cols,model.rows,model.bins,model.elems)==(n,rows,0,m.A.nnz)
    with (out/'timeline.csv').open('x',buffering=1) as f:
        stream=csv.writer(f);stream.writerow(['seconds','peak_GB','event'])
        class Clock(cp.LogCallback):
            def Display(self,line):
                stream.writerow([time.monotonic()-start,rss(),line])
        log=Clock();model.setLogCallback(log)
        start=time.monotonic();model.solve()
        history.update(status=int(model.status),seconds=float(model.solvingtime),
           mem_MB=float(model.mempeak),nodes=0.,wall_s=time.monotonic()-start,
           solutions=int(bool(model.haslpsol)),lp_iters=int(model.barrieriter))
    pi=None
    if model.haslpsol and history['status'] in (1,5,7):
        pi=np.asarray(model.getInfo(cp.COPT.Info.Dual,model.getConstrs()))
        assert np.isfinite(pi).all() and len(pi)==rows
        np.save(out/'pi.npy',pi)
        history.update(pi_sha=sha(out/'pi.npy'))
    model.dispose();e.close();gc.collect()
    history['rss_GB']=rss()
    dump(out/'summary.json',history)
    print('price construction',out.name,history['status'],history['solutions'],flush=True)
    return history,pi
def solve(parent,job):
    revision=js(R/parent/'run.json');p=revision['domain']
    m,d=build_distance(p['code'],p['span'])
    assert p==d and revision['problem_sha']==digest_problem(m)
    c=m.c.copy();m.c/=DIVISOR;gc.collect()
    detail=dict(**d,objective_divisor=DIVISOR,original_proposal=parent)
    s,pi=proposal(m,R/job,detail)
    if pi is None:return
    m.c*=DIVISOR;pi*=DIVISOR
    assert np.array_equal(m.c,c) and digest_problem(m)==revision['problem_sha']
    v=profile(m,pi,d,10)
    assert v['amount']<=d['observed']+.001
    v.update(domain=detail,hash=s['problem_sha'],price=s['pi_sha'],prices_in_original_units=packed_hash(pi),
             unscaled=revision['problem_sha'],independent_pricing=True,source_status=s['status'])
    dump(R/job/'separation.json',v)
    print('outward lower in original units',job,v['amount'],flush=True)
def queue(family):
    assert family in ('end','total')
    deadline=time.monotonic()+5.6*3600
    for code in (('Y','N') if family=='end' else ('N','Y')):
        k='distance_'+family+'_'+code
        wait=k+('Cross' if family=='total' else '')
        def done():
            return any((R/(k+s)/'separation.json').is_file() for s in ('','Stable','Cross','Pricing'))
        while not done() and (not (W/'logs'/(wait+'.status')).exists() or not room(71) or os.getloadavg()[0]>21.):
            if (W/'STOP').exists() or time.monotonic()>deadline:return
            time.sleep(49)
        if done():continue
        name=k+'Pricing'
        task(name,f'bin/distance_pricing.py solve {k} {name}',5525,'distanceLP')
if __name__=='__main__':
    if sys.argv[1]=='solve':solve(*sys.argv[2:])
    else:queue(sys.argv[1])
