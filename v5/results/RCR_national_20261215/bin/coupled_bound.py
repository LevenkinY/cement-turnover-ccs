"""A bound on *all* sufficiently low-cost planner paths using a linked two-domain LP.
For positive costs define relative suboptimality as (C - P*) / C. P* <= U_P, hence every
eps-optimal plan has cost <= U_P/(1-eps). We round that limit OUT and add a margin.
Relax both planner and true domains, equate only y and r, and minimize G over this superset.
Then subtract any verified free-domain cost upper bound. A nonpositive difference proves nothing.
This feasibility screen does not assume a unique optimal plan or an optimal S1 quantity vector.
"""
from separation import *
from dispatch import pathof
def issued(name):
    p=F/'planners';s=js(p/(name+'.json'))
    assert sha(p/(name+'.npz'))==s['vector_sha']
    a=Core(s['matrix']);x=np.load(p/(name+'.npz'))['x']
    assert s['mps_sha']==a.sha and s['x_digest']==packed_hash(x) and not a.net
    assert max(verify(a,x,quiet=True)[0].values())<1.e-6
    assert abs(dot(a.c,x)-s['obj'])<.01
    return s,a,x
def setup(key,tol,flavor='fine'):
    s,p,start=issued(key)
    assert s['matrix'] in ('check_N','check_Y') and 0.<=tol<.1
    # The nominal target is implied by a valid upper bound. A positive 1000 kCNY
    # buffer (+0.01 in 100-million CNY) avoids boundary sensitivity, never narrows the set.
    limit=math.ceil((s['obj']+1000.)/(1.-tol))
    u=Problem(p.A,p.c,p.l.copy(),p.u.copy(),p.lo,p.up,p.int.copy())
    strengthen(p,u)
    assert max(u.check(start).values())<2.e-5
    if flavor=='fine':
        a,g,scope=build('central_Lplus','q')
    elif flavor=='gated':
        a=Core('B');g,_,_=unify(a,'lower',disaggregate=True);strengthen(a,g)
        scope={'matrix':'B','core_sha':a.sha,'net_sha':sha(a.net),'disaggregation':True}
    else:raise ValueError(flavor)
    ix=a.lockid;jx=np.array([p.byname[a.names[j]] for j in ix])
    assert len(ix)==len(p.lockid) and set(jx)==set(p.lockid)
    # Equate the same host variables, without equating captures, investments, utilization, or flows.
    ca=len(g.c);n=len(ix);rows=np.arange(n)
    link=sp.csc_matrix((np.r_[np.ones(n),-np.ones(n)],(np.tile(rows,2),np.r_[ix,jx+ca])),shape=(n,ca+len(u.c)))
    geo=sp.block_diag([g.A,u.A],format='csc')
    cost=sp.csc_matrix(np.r_[np.zeros(ca),u.c/1024.].reshape(1,-1))
    M=sp.vstack([geo,link,cost],format='csc')
    z=Problem(M,np.r_[g.c,np.zeros(len(u.c))],np.r_[g.l,u.l],np.r_[g.u,u.u],
        np.r_[g.lo,u.lo,np.zeros(n),-np.inf],np.r_[g.up,u.up,np.zeros(n),limit/1024.],np.zeros(M.shape[1],bool))
    info=dict(kind='coupled_near_lower',rule=key,planner=s['matrix'],planner_sha=p.sha,
              upper=s['obj'],cutoff=limit,upper_vector_sha=s['vector_sha'],epsilon=tol,
              tolerance_definition='(cost-optimum)/cost',equalities=n,actual=scope,flavor=flavor,
              true_columns=ca,true_rows=len(g.lo),planner_rows=len(u.lo))
    print('joint LP',M.shape,M.nnz,info,flush=True)
    return z,info
def solve(key,name,tol,sec,flavor='fine'):
    m,scope=setup(key,float(tol),flavor);gc.collect()
    r,z=copt(m,R/name,float(sec),.001,threads=8,tasks=1,mem=34000,
             extras=dict(LpMethod=2,Crossover=0,BarThreads=8,DualTol=1.e-7),scope=scope)
    if r['status']==1:
        q=evaluate(m,np.load(R/name/'pi.npy'));q.update(domain=scope,pi_sha=r['pi_sha'],model=r['problem_sha'],solver_lp=r['ub'])
        assert q['lower']<=r['ub']+500.
        dump(R/name/'certificate.json',q)
        print('joint bound',q['lower'],flush=True)
def review(name):
    run=js(R/name/'summary.json');s=run['domain'];q=js(R/name/'certificate.json')
    assert not run['ismip'] and run['status']==1 and q['domain']==s and s['kind']=='coupled_near_lower'
    assert run['pi_sha']==q['pi_sha']==sha(R/name/'pi.npy')
    m,scope=setup(s['rule'],s['epsilon'],s['flavor'])
    assert scope==s and q['model']==run['problem_sha']
    loc=evaluate(m,np.load(R/name/'pi.npy'))
    assert abs(q['cert']-loc['cert'])<2.
    info=dict(cloud=q['lower'],local=loc['lower'],adopted=min(loc['lower'],q['lower']),
        cloud_matrix=q['model'],local_matrix=digest_problem(m),replay=loc,scope=scope,pi_sha=q['pi_sha'])
    dump(W/'cert'/('bounds_'+name+'.json'),info)
    print(name,info['adopted'],flush=True)
if __name__=='__main__':
    if sys.argv[1]=='check':
        for name in sys.argv[2:]:review(name);gc.collect()
    else:solve(*sys.argv[1:])
