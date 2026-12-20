"""Same full supplier relaxation as LPgroup, now on the 2030-only commitment domains.
Adding bounds on the y and r columns leaves every future arc and every other decision in place.
These are partial-commitment lower bounds, never national free lower bounds."""
from source_prices import *
from dispatch import pathof
def locked_stage(owner,prices=('mixTight',)):
    assert owner in ['A','B']
    a,m,d=construct(prices)
    origin=R/('earlyPlus' if owner=='A' else 'wdBaseBL')/'summary.json'
    record=js(origin)['domain']
    assert record['matrix']=='B' and record['core_sha']==a.sha and record['through']==1
    x=pathof(a,owner)
    ix=np.array([j for j in a.lockid if rowid(a.names[j])[1]<=1])
    assert len(ix)==record['lock']==4635
    tag=hashlib.sha256(json.dumps({a.names[k]:round(x[k]) for k in ix},sort_keys=True).encode()).hexdigest()
    assert tag==record['path_sha'] and record['lock_source']==owner
    cut=np.rint(x[ix]);assert max(abs(cut-x[ix]))<1.e-6
    assert np.all(m.l[ix]<=cut) and np.all(m.u[ix]>=cut)
    m.l[ix]=m.u[ix]=cut
    d.update(lock=len(ix),through=1,path_sha=tag,lock_source=owner,full_kernel_fixed=True)
    return a,m,d
def solve(name,owner,limit,prices):
    a,m,v=locked_stage(owner,prices)
    tests=test_map(a,m,v,['A','wdN30s0'] if owner=='A' else ['B','horizonBfixed'])
    if name=='test':return
    q,z=copt(m,R/name,int(limit),.001,threads=6,tasks=1,mem=22100,
      extras=dict(LpMethod=2,Crossover=1,BarThreads=6,DualTol=1.e-7),scope=v)
    dump(R/name/'mapped.json',tests)
    if q['status']==1:
        e=evaluate(m,np.load(R/name/'pi.npy'),threshold=1.61e9)
        assert e['lower']<q['ub']+500.
        e.update(domain=v,model=q['problem_sha'],pi_sha=q['pi_sha'],solver_lp=q['ub'])
        dump(R/name/'certificate.json',e)
        np.savez_compressed(R/name/'root.npz',x=z[:len(a.c)])
        print('partial',owner,name,e['lower'],flush=True)
if __name__=='__main__':solve(sys.argv[1],sys.argv[2],sys.argv[3],sys.argv[4:])
