"""Exact matrix implications and lower-cost transportation supports. Never returns an S1 primal."""
from network import *
def strengthen(a,m,mode='struct'):
    """Valid for single-renewal v5. Do not assume positive inheritance or an ordered exit constraint."""
    idx=a.byname;row={k:j for j,k in enumerate(a.rn)}
    I=[];J=[];V=[];H=[];cols=m.A.shape[1]
    def le(items,right=0.):
        k=len(H)
        for name,c in items:
            if c:
                assert name in idx,name
                I.append(k);J.append(idx[name]);V.append(float(c))
        H.append(right)
    def var(key,i,t):return f'{key}({i}_{t})'
    def rowno(key,i,t):return row[f'c_u_{key}({i}_{t})_']
    A=a.A.tocsr()
    for j in a.lockid:
        key=a.names[j]
        if not key.startswith('y('):continue
        i,t=rowid(key)
        if t==0:continue
        def cur(n):return var(n,i,t)
        def prev(n):return var(n,i,t-1)
        if t>=2:
            # A closed line cannot renew or resume operation.
            assert A[rowno('operating_continuity',i,t),j]==1
            assert A[rowno('same_site_renewal_requires_prior_operation',i,t),idx[prev('y')]]==-1
            le([(key,1),(prev('y'),-1)])
            for asset,lim,gate in [('k_ccs','ccs_design_upper','z'),('k_af','af_technical_design','y')]:
                if prev(gate) not in idx:continue
                r=rowno(lim,i,t-1);M=-A[r,idx[prev(gate)]]
                assert M>0 and a.up[r]==0 and A[r,idx[prev(asset)]]==1
                le([(prev(asset),1),(cur(asset),-1),(prev('y'),-M),(key,M)])
                if gate=='z':
                    le([(prev('z'),1),(prev('y'),-1),(key,1)]+([(cur('z'),-1)] if cur('z') in idx else []))
                    if cur('ccs_reconnected') in idx:
                        r=rowno('natural_retirement',i,t)
                        assert all(f'c_e_same_site_renewal_eligibility({i}_{u})_' in row for u in range(t))
                        assert A[r,j]==1 and A[r,idx[cur('r')]]==-1
                        le([(prev('k_ccs'),1),(cur('ccs_reconnected'),-1),(prev('y'),-M),(key,M)])
        init=a.up[rowno('af_capacity_addition',i,1)]
        assert init>=-1.e-8
        le([(cur('k_af'),1),(key,-max(0.,init))]+[(var('af_add',i,s),-1) for s in range(1,t+1)])
    if a.net:
        for g in blocks(a):
            keep=open_mask(a,g)
            c=g.cell[keep];ki=g.kiln[keep];km=g.km[keep]
            q=g.capacity
            totals=np.bincount(ki,weights=q[c],minlength=len(g.kilns))
            for i,available in zip(g.kilns,totals):
                gate=var('z',i,g.t)
                typ='bio' if g.fuel=='bio' else 'rdf'
                if gate not in idx:continue
                part=[f'treated_{typ}({i}_{k}_{g.t})' for k in ('dsa','eor')]
                used=[(k,1) for k in part if k in idx]
                if used:le(used+[(gate,-available*(1.+1e-11))])
            if not len(keep) or mode=='nohaul' or a.meta.get('access')=='bridge':continue
            # For any nonnegative cell shadow price, derive the support
            # mu*burn-H <= sum Q*lambda + sum_i y_i sum Q*(mu-d-lambda)+.
            order=np.lexsort((km,c));src,first,count=np.unique(c[order],return_index=True,return_counts=True)
            kk=g.kilns[np.unique(ki)]
            burn=[(var('af_bio',i,g.t),1) for i in kk] if g.fuel=='bio' else [(var('af_supply',i,g.t),1) for i in kk]+[(var('af_bio',i,g.t),-1) for i in kk]
            for rank in (1,2,4,8):
                cutoff=np.full(len(q),np.inf);yes=count>=rank
                cutoff[src[yes]]=km[order[first[yes]+rank-1]]
                for mu in (45.,60.,110.,400.):
                    lam=np.maximum(0.,mu-cutoff)
                    pen=np.bincount(ki,weights=q[c]*np.maximum(0.,mu-km-lam[c]),minlength=len(g.kilns))
                    le([(v,u*mu) for v,u in burn]+[(var('y',i,g.t),-x) for i,x in zip(g.kilns,pen) if x>0]+[(f'af_haul({g.j})',-1)],float(q@lam)+1.e-8)
    C=sp.csc_matrix((V,(I,J)),shape=(len(H),cols))
    m.A=sp.vstack([m.A,C],format='csc');m.lo=np.r_[m.lo,np.full(len(H),-np.inf)];m.up=np.r_[m.up,H]
    print('added implications',len(H),C.nnz,flush=True)
def prepare(tag,kind='lower',width=0,lock=None,through=7,extra=True):
    a=Core(tag)
    scope=dict(matrix=tag,core_sha=a.sha,net_sha=sha(a.net) if a.net else None,kind=kind,lock=0,width=width,extra=extra)
    if lock is not None:
        scope.update(a.locked(lock,through))
    if a.net:m,_,_=unify(a,kind,width=width,disaggregate=False)
    else:m=Problem(a.A,a.c,a.l.copy(),a.u.copy(),a.lo,a.up,a.int.copy())
    if extra:strengthen(a,m)
    return a,m,scope
def run(tag,name,sec,width=0,lock=None,through=7):
    a,m,scope=prepare(tag,'lower',width,lock,through)
    original=m.int.copy()
    m.int=np.zeros(len(m.c),bool)
    res,sol=copt(m,R/name,sec,.001,threads=8,tasks=1,mem=26000,extras=dict(LpMethod=2,Crossover=0,BarThreads=8,DualTol=1e-7),scope=scope)
    if sol is not None:
        np.savez_compressed(R/name/'root.npz',x=sol[:len(a.c)],binary=original[:len(a.c)])
    return res
if __name__=='__main__':
    run(sys.argv[1],sys.argv[2],int(sys.argv[3]),int(sys.argv[4]) if len(sys.argv)>4 else 0)
