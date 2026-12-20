"""Stabilize price construction on an auxiliary cost-tilted LP. Transfer the
two price terms back to the original cost-limit rows and recompute the complete
weak-duality certificate there. The proposal objective is never reported."""
from asset_distance import *
from distance_pricing import proposal
def form():
    m,d0=build_distance('Y','end')
    ref=js(R/'distance_end_Y'/'run.json')
    assert d0==ref['domain']
    prior=m.c.copy()
    bias=1./8;unit=8192
    net=m.A[-2:].toarray().sum(axis=0)*1024.
    assert not (net*prior).any() and max(net)>0.
    tilt=(prior+net*bias)/unit
    info=dict(kind='terminal_cost_prices',matrix='check_Y',core_sha=d0['core_sha'],source=d0,
         target=ref['problem_sha'],bias=bias,unit=unit,adjustment=bias*1024.)
    q=Problem(m.A,tilt,m.l,m.u,m.lo,m.up,m.int)
    return m,q,info
def back(v,d):
    v=v*d['unit'];v[-2:]=np.minimum(v[-2:]-d['adjustment'],0.)
    assert np.isfinite(v).all()
    return v
def solve(job):
    m,q,meta=form();assert digest_problem(m)==meta['target'];gc.collect()
    r,p=proposal(q,R/job,meta)
    if p is None:return
    pi=back(p,meta);d=meta['source'];v=profile(m,pi,d,10)
    assert v['amount']<=d['observed']+.001
    np.save(R/job/'original_pi.npy',pi)
    v.update(domain=d,hash=r['problem_sha'],target=meta['target'],price=r['pi_sha'],independent_pricing=True,
       source_status=r['status'],source_check=sha(R/job/'summary.json'),original_price=sha(R/job/'original_pi.npy'))
    dump(R/job/'separation.json',v)
    print('terminal unmodified test',v['amount'],flush=True)
def verify(job):
    folder=R/job;file=folder/'separation.json';z=js(file);s=js(folder/'summary.json')
    f=DEST/(job+'.json')
    assert s['solver']=='COPT' and s['prices_only'] and not s['accepted_primal'] and not s['ismip']
    assert s['status'] in (1,5,7) and s['status']==z['source_status'] and s['solutions']==1
    assert s['problem_sha']==z['hash'] and z['source_check']==sha(folder/'summary.json')
    assert s['pi_sha']==z['price']==sha(folder/'pi.npy') and z['original_price']==sha(folder/'original_pi.npy')
    if f.exists():assert js(f)['source']==sha(file);return
    m,q,info=form();d=info['source']
    assert s['domain']==info and d==z['domain'] and info['target']==z['target']
    a=identity(m,z['target']);b=identity(q,z['hash'])
    pi=back(np.load(folder/'pi.npy'),info)
    assert np.array_equal(pi,np.load(folder/'original_pi.npy'))
    for j,u in [(d['real_point'],'GU'),(d['plan_point'],'PU')]:
        v=js(W/'measurements'/j/'checks.json')
        assert v['pass_check'] and abs(v['obj']-d[u])<.01
    assert js(W/'cert'/('unpartitioned_'+ORIGINAL+'.json'))['passed']
    results=[]
    for bp in STEPS:
        r=profile(m,pi,d,bp)
        if bp==10:
            assert abs(r['cert']-z['cert'])<3.
            r['amount']=min(r['amount'],z['amount'])
        results.append(r)
    assert max(np.diff([c['amount'] for c in results]))<.00001
    DEST.mkdir(exist_ok=True,parents=True)
    dump(f,dict(name=job,source=sha(file),domain=d,model=b,original_matrix=a,mapped_dual=z['original_price'],points=results))
    print(job,'cost tilt replay',results[2]['amount'],flush=True)
if __name__=='__main__':
    if sys.argv[1]=='solve':solve(sys.argv[2])
    elif sys.argv[1]=='batch' and room(65):
        if not any(R.glob('distance_end_Y*/separation.json')):
            job='distance_end_YTilt';task(job,f'bin/terminal_tilt.py solve {job}',5535,'terminalLP')
