"""Certify time windows in the 29-market case after removing only free circulation.
The original solve is unchanged. A cycle-free representative has the same production,
capture and fuel quantities, with no greater product freight or total expenditure."""
from certify import *
def finite_market(m,d):
    a=Core(d['matrix'])
    assert a.meta.get('overlay')=='m29' and a.sha==d['core_sha']
    slots=[i for i,t in enumerate(a.names) if t.startswith('f_cement_eq(')]
    assert len(slots)>42
    assert (a.c[slots]>=0).all() and not m.c[slots].any()
    assert np.array_equal(m.A[-1,slots].toarray().ravel()*1024.,a.c[slots])
    assert not (m.A[:len(a.lo),slots]-a.A[:,slots]).nnz
    assert not m.A[len(a.lo):-1,slots].nnz
    if hasattr(a,'int'):assert not a.int[slots].any()
    info=circulation(a,a);assert info and info['zero_arcs']==42
    ix=np.array([i for i in slots if a.c[i]==0.])
    assert len(ix)==42 and np.all(m.l[ix]==0.) and np.all(np.isfinite(a.u[ix]))
    m.u[ix]=np.minimum(m.u[ix],a.u[ix])
    info.update(unchanged_money_row=True,subject=d['test'],stored_columns=packed_hash(ix),limit=packed_hash(m.u[ix]))
    return info
def complete(job):
    from dispatch_limits import setup
    f=R/job;result=js(f/'summary.json');d=result['domain']
    assert result['status']==1 and not result['ismip'] and result['pi_sha']==sha(f/'pi.npy')
    assert d['kind']=='fixed_dispatch_set' and d['matrix'].startswith('market29_')
    m,s=setup(d['reference'],d['test'],d['epsilon'])
    assert s==d and digest_problem(m)==result['problem_sha']
    adj=finite_market(m,d)
    q=evaluate(m,np.load(f/'pi.npy'))
    assert q['lower']<=result['ub']+100.
    value=q['lower']/d['scale']/1000.*d['sign']
    assert d['sign']*(d['value_in_input']-value)>=-.00001
    q.update(pi_sha=result['pi_sha'],domain=d,model=result['problem_sha'],solver_lp=result['ub'],physical=value,
             cycle_free=adj,adjusted_matrix=digest_problem(m))
    out=f/'certificate.json'
    if out.exists():assert js(out)==q
    else:dump(out,q)
    print('market auxiliary',job,value,flush=True)
if __name__=='__main__':
    for job in sys.argv[1:]:complete(job);gc.collect()
