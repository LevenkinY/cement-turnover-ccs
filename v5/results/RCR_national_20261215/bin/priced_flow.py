"""Conditional national MIP decomposition with all real supply cells and prices.
The integer optimization uses an outer approximation of real transportation, never an average price.
Shipment subproblems restore every actual cell and minimize haul at the incumbent purchases. Only
the resulting audited physical cost is an upper bound. Only the projection lower bound is retained.
This optional accelerator also checks archived full replays on an independent representation.
"""
from recourse import *
from dispatch import pathof
def tangents(a,m,x,prices,profile=0):
    # For each block H >= sum_i h_i - sum_c lambda_c Q_c.
    # For each eligible kiln i and each threshold t, h_i>=t A_i - sum_c Q_c max(0,t-km_ci-lambda_c).
    # This holds for any lambda>=0, any feasible delivery and any competing use of cells.
    b=len(m.c);ports=a.A[a.ports].tocsr();burn=ports@x;extra=[];groups=[];size=0
    props=[.08,.25,.5,.75,.94,1.] if not profile else [.025,.08,.17,.27,.40,.55,.70,.85,.925,.975,1.]
    for g in blocks(a):
        keep=open_mask(a,g)
        if not len(keep):continue
        kiln=g.kiln[keep];c=g.cell[keep];distance=g.km[keep];weights=g.capacity[c]
        haul=a.byname[f'af_haul({g.j})']
        assert a.c[haul]>0.
        lamb,price=prices[g.j]
        assert lamb.min(initial=0.)>=0.
        for q in ([lamb,np.zeros_like(lamb)] if lamb.max(initial=0.)>1.e-5 else [lamb]):
            d=distance+q[c]
            order=np.lexsort((d,kiln))
            slots,first,count=np.unique(kiln[order],return_index=True,return_counts=True)
            end=first+count;h=np.arange(len(slots))+size;size+=len(slots)
            port=g.pos+slots
            starts=np.r_[0.,np.cumsum(weights[order])]
            cap=starts[end]-starts[first]
            demand=burn[port]
            t=np.concatenate([np.array([demand]),np.array(props)[:,None]*cap],axis=0)
            choices=np.clip(np.searchsorted(starts[1:],t+starts[first],side='left'),first,end-1)
            mu=d[order[choices]]
            mu=np.row_stack([price[slots],mu])
            warm=np.zeros(len(h))
            for j,v in enumerate(mu):
                use=v>1.e-12
                if j:use&=np.all(np.abs(mu[:j]-v)>1.e-8,axis=0)
                if not use.any():continue
                lookup=np.zeros(len(g.kilns));lookup[slots]=v
                reject=np.maximum(0.,lookup[kiln]-d)
                penalty=np.bincount(kiln,weights=weights*reject,minlength=len(g.kilns))[slots]
                penalty=penalty*(1.+2.e-12)+1.e-9
                extra.append((port[use],h[use],v[use],penalty[use]))
                warm[use]=np.maximum(warm[use],v[use]*demand[use]-penalty[use])
            right=float(g.capacity@q)*(1.+2.e-12)+1.e-8
            assert warm.sum()<=x[haul]+right+1.e-4
            groups.append((h,warm,haul,right))
    port,h,mu,bound=map(np.concatenate,zip(*extra))
    n=len(port)
    cols=ports[port].multiply(mu[:,None])
    T=sp.hstack([cols,sp.csr_matrix((n,b-len(a.c))),sp.csr_matrix((-np.ones(n),(np.arange(n),h)),shape=(n,size))],format='csc')
    gidx=np.repeat(np.arange(len(groups)),[len(i[0]) for i in groups])
    upper=np.array([i[3] for i in groups])
    G=sp.csc_matrix((np.r_[np.ones(size),-np.ones(len(groups))],
                    (np.r_[gidx,np.arange(len(groups))],np.r_[b+np.arange(size),[i[2] for i in groups]])),shape=(len(groups),b+size))
    m.A=sp.vstack([sp.hstack([m.A,sp.csr_matrix((len(m.lo),size))]),T,G],format='csc')
    m.c=np.r_[m.c,np.zeros(size)];m.l=np.r_[m.l,np.zeros(size)];m.u=np.r_[m.u,np.full(size,np.inf)]
    m.lo=np.r_[m.lo,np.full(n+len(groups),-np.inf)];m.up=np.r_[m.up,bound,upper];m.int=np.r_[m.int,np.zeros(size,bool)]
    print('support',n,size,len(groups),flush=True)
    return np.concatenate([r[1] for r in groups])
def run(tag,warm,name,seconds,eps,profile=0):
    a=Core(tag);assert a.net
    x,v=unpack(a,warm)
    if warm not in ('B','A','N','C','route3'):
        s=js(R/warm/'audit.json')
        assert s['matrix']==tag and s['pass_check'] and sha(R/warm/'solution.npz')==s['solution_sha']
    lk=a.locked(x)
    assert max(verify(a,x,v)[0].values())<=1.e-6
    dual={}
    y,w,r=reroute(a,x,v,dual)
    assert max(verify(a,y,w)[0].values())<=1.e-6
    m,z,_=unify(a,'lower',plan=(y,w))
    extension=tangents(a,m,y,dual,int(profile));z=np.r_[z,extension]
    if int(profile)>=2:
        from mixed_hull import extend_mix
        z=extend_mix(a,m,z,level=2 if int(profile)>=3 else 1)
    assert max(m.check(z).values())<1.e-5
    scope=dict(matrix=tag,core_sha=a.sha,network=sha(a.net),kind='priced_projection',source=warm,profile=int(profile),**lk)
    s,t=copt(m,R/name,float(seconds),float(eps),z,threads=4,tasks=2,mem=15300,extras=dict(RootCutRounds=2,HeurLevel=2,LpMethod=2,BarThreads=4),scope=scope)
    if s['status'] not in (1,8) or not s['solutions']:return
    path=R/name
    np.savez_compressed(path/'multipliers.npz',**{f'{j}_{q}':z for j,v in dual.items() for q,z in enumerate(v)})
    with (path/'baseflow.csv').open('w') as file:
        def table(file,rows):
            writer=csv.writer(file)
            writer.writerow('block province fuel t ktce previous_haul actual_haul max_error dual_gap'.split());writer.writerows(rows)
        table(file,r)
    try:
        x1,w1,rows=reroute(a,t[:len(a.c)])
        with (path/'postflow.csv').open('w') as f:table(f,rows)
        err=verify(a,x1,w1)[0]
        if max(err.values())<=1.e-6 and dot(a.c,x1)<dot(a.c,y):y,w=x1,w1
    except (ValueError,AssertionError) as exc:
        (path/'incomplete_lift.txt').write_text(str(exc))
    rec=save(a,path,y,w,**scope)
    assert rec['pass_check']
    envelope=dict(upper=rec['obj'],lower=s['lb'],gap=1.-s['lb']/rec['obj'],raw_relaxed=s['ub'],
         support_sha=sha(path/'multipliers.npz'),matrix=s['problem_sha'],commitment=lk['path_sha'])
    assert envelope['gap']>=-1.e-8
    dump(path/'envelope.json',envelope)
    print('coupled gap',envelope,flush=True)
if __name__=='__main__':run(*sys.argv[1:])
