"""Exact resource blocks, projection candidates, transport dual supports and full-domain checks."""
from engine import *
from types import SimpleNamespace
from scipy.optimize import linprog
def blocks(a):
    pos=0;off=0
    with np.load(a.net,allow_pickle=False) as f:
        for j in range(420):
            key=f'key{j}';p,fuel,t=f[key]
            d={k:f[f'D{j}_{k}'] for k in ['cell','kiln','kilns','capacity','km','offset']}
            assert int(d['offset'])==off
            yield SimpleNamespace(j=j,p=str(p),fuel=str(fuel),t=int(t),pos=pos,haul=pos+len(d['kilns']),**d)
            off+=len(d['km']);pos+=1+len(d['kilns'])
    assert pos==len(a.ports) and off==a.meta.get('arcs',a.meta.get('shipment_variables'))
def open_mask(a,g):
    allow=np.array([a.u[a.byname[f'y({i}_{g.t})']]>.5 for i in g.kilns])
    return np.flatnonzero(allow[g.kiln])
def scale(a):
    return a.meta.get('arcs',a.meta.get('shipment_variables',0))
def group(g,keep,width=None):
    # Identical eligible sets imply an exact projection onto kiln totals.
    # The minimum of each distance column is a valid shipment lower cost.
    # Optional refinement splits origin groups by a common grid, never drops choices.
    c=g.cell[keep];k=g.kiln[keep];km=g.km[keep];n=len(g.kilns)
    code=np.zeros((len(g.capacity),(n+7)//8),np.uint8)
    np.bitwise_or.at(code,(c,k//8),(1<<(k%8)).astype(np.uint8))
    if width:
        residual=np.zeros((len(g.capacity),n),np.uint8)
        residual[c,k]=(km//width).astype(np.uint8)
        code=np.column_stack([code,residual])
    _,bucket=np.unique(code,axis=0,return_inverse=True);bucket=bucket.ravel()
    amounts=np.bincount(bucket,weights=g.capacity)
    ids,back=np.unique(bucket[c]*n+k,return_inverse=True);back=back.ravel()
    cost=np.full(len(ids),np.inf);np.minimum.at(cost,back,km)
    cap=np.bincount(back,weights=g.capacity[c])
    assert np.allclose(cap,amounts[ids//n],rtol=1.e-10,atol=1.e-10)
    return ids//n,ids%n,amounts*(1.+1e-12),cost,back
def unify(a,kind='lower',width=0,plan=None,disaggregate=False):
    """Build exact free or fixed model, or a relaxation of exactly that model.
    For a fixed host set only forced-zero shipments may be removed."""
    assert a.net is not None and kind in ('exact','lower','mean')
    start=time.monotonic();base=len(a.c);offset=0
    parts=[];warm=[];caps=[];mapping=[]
    rhs=np.zeros(len(a.ports))
    for g in blocks(a):
        keep=open_mask(a,g)
        if not len(keep):continue
        if kind=='exact':
            c=g.cell[keep];k=g.kiln[keep];cap=g.capacity;km=g.km[keep];back=np.arange(len(keep))
            mapping.append(keep+g.offset)
        else:
            c,k,cap,km,back=group(g,keep,width)
            if kind=='mean':
                cap=cap/(1.+1e-12)
                km=np.bincount(back,weights=g.capacity[g.cell[keep]]*g.km[keep])/cap[c]
        if plan is not None:
            f=plan[1][g.offset+keep]
            warm.append(np.bincount(back,weights=f,minlength=len(km)))
        sites=np.array([a.byname[f'y({i}_{g.t})'] for i in g.kilns])
        parts.append((c+offset,k+g.pos,np.full(len(c),g.haul),km,sites[k],cap[c]))
        caps.append(cap);offset+=len(cap)
    c,k,h,d,yi,ci=map(np.concatenate,zip(*parts));cap=np.concatenate(caps)
    columns=len(c);idx=np.arange(columns)
    deg=np.bincount(c,minlength=len(cap))
    shared=np.flatnonzero(deg>1);bound=np.full(columns,np.inf)
    singleton=deg[c]==1;bound[singleton]=cap[c[singleton]]
    supply=sp.csc_matrix((np.ones(columns),(c,idx)),shape=(len(cap),columns))[shared]
    A=sp.csc_matrix((-np.r_[np.ones(columns),d],(np.r_[a.ports[k],a.ports[h]],np.r_[idx,idx])),shape=(len(a.lo),columns))
    lo=a.lo.copy();up=a.up.copy()
    assert not lo[a.ports].any() and not up[a.ports].any()
    if kind=='lower':up[a.ports[np.unique(h)]]=np.inf
    full=sp.bmat([[a.A,A],[None,supply]],format='csc')
    lo=np.r_[lo,np.full(len(shared),-np.inf)];up=np.r_[up,cap[shared]]
    if disaggregate:
        jj=np.flatnonzero((a.l[yi]<.5)&(ci>0.))
        gate=sp.csr_matrix((np.r_[np.ones(len(jj)),-ci[jj]],(np.tile(np.arange(len(jj)),2),np.r_[base+jj,yi[jj]])),shape=(len(jj),base+columns))
        full=sp.vstack([full,gate],format='csc');lo=np.r_[lo,np.full(len(jj),-np.inf)];up=np.r_[up,np.zeros(len(jj))]
    m=Problem(full,np.r_[a.c,np.zeros(columns)],np.r_[a.l,np.zeros(columns)],np.r_[a.u,bound],lo,up,np.r_[a.int,np.zeros(columns,dtype=bool)])
    z=None
    if plan is not None:
        z=np.r_[plan[0],np.concatenate(warm)]
        if kind=='mean':z[[a.byname[f'af_haul({j})'] for j in range(420)]]=np.bincount(h,weights=z[base:]*d,minlength=len(a.ports))[[g.haul for g in blocks(a)]]
    print('network',kind,full.shape,'arcs',columns,'nonzeros',full.nnz,'time',round(time.monotonic()-start,3),flush=True)
    return m,z,np.concatenate(mapping) if mapping else None
def lift(a,z,found):
    v=np.zeros(scale(a));v[found]=z[len(a.c):]
    return z[:len(a.c)].copy(),v
def unpack(a,p):
    if str(p) in ('B','C','route3'):
        path={'B':old/'best/s1.sol','C':old/'route2/s1.sol','route3':B/'route3.sol.gz'}[p]
        if not path.exists() and p=='C':path=W.parent/'neutral_B_20261214/cloud/verified_cloud/S1run/route2/s1.sol'
        f=gzip.open if str(path).endswith('.gz') else open
        arc=np.full(scale(a),np.nan);core=np.full(len(a.c),np.nan)
        with f(path,'rt') as h:
            for r in h:
                k,v=r.split()
                if k.startswith('routes_x('):arc[int(k[9:-1])]=float(v)
                else:core[a.byname[k]]=float(v)
        assert np.isfinite(arc).all() and np.isfinite(core).all()
        return core,arc
    path=B/(p+'.npz') if p in ('A','N','Y') else R/p/'solution.npz'
    with np.load(path) as f:return f['x'],f['arc'] if 'arc' in f else None
def verify(a,x,arc=None,quiet=False):
    assert len(x)==len(a.c)
    lo=a.lo.copy();up=a.up.copy()
    extra={};bills=[]
    if a.net:
        assert len(arc)==scale(a) and np.isfinite(arc).all()
        vals=np.zeros(len(a.ports));supply=0.;nonneg=0.
        for g in blocks(a):
            z=arc[g.offset:g.offset+len(g.km)]
            y=np.bincount(g.cell,weights=z,minlength=len(g.capacity))
            supply=max(supply,float(np.max(y-g.capacity,initial=0.)))
            nonneg=max(nonneg,float(-z.min(initial=0.)))
            vals[g.pos:g.haul]=np.bincount(g.kiln,weights=z,minlength=len(g.kilns))
            vals[g.haul]=z@g.km
            bills.append((g.p,g.fuel,g.t,float(z.sum()),float(z@g.km),float(g.capacity.sum())))
        lo[a.ports]=up[a.ports]=vals
        extra=dict(supply=supply,nonnegative=nonneg)
    err=errors(a.A,x,lo,up,a.l,a.u,a.int)
    err.update(extra)
    if not quiet:
        q=a.A@x;worst=np.maximum(q-up,lo-q);print('audit',err,'cost',dot(a.c,x),'worst',a.rn[np.argmax(worst)],flush=True)
    return err,bills
def save(a,d,x,arc=None,**kw):
    e,bills=verify(a,x,arc)
    ok=max(e.values())<=1e-6
    record={**kw,'core_sha':a.sha,'net_sha':sha(a.net) if a.net else None,'obj':dot(x,a.c),'residuals':e,'pass_check':ok}
    if ok:
        np.savez_compressed(d/'solution.npz',x=x,**({'arc':arc} if arc is not None else {}))
        record['solution_sha']=sha(d/'solution.npz')
        if bills:
            with (d/'shipments.csv').open('w') as f:
                w=csv.writer(f);w.writerow(['province','fuel','period','ktce','ktce_km','geometric_supply']);w.writerows(bills)
    dump(d/'audit.json',record)
    return record
def main():
    tag,name,seed,lock,sec,eps=sys.argv[1:7]
    a=Core(tag)
    z,v=unpack(a,seed)
    assert max(verify(a,z,v)[0].values())<=1e-6
    label=dict(matrix=tag,core_sha=a.sha,mode='exact',seed=seed)
    if int(lock):label.update(a.locked(z,int(lock)))
    m,w,ix=unify(a,'exact',plan=(z,v))
    print('warm',m.check(w),dot(m.c,w),flush=True)
    summary,sol=copt(m,R/name,int(sec),float(eps),w,threads=4,tasks=1,mem=32000,extras=dict(RootCutRounds=2,HeurLevel=2),scope=label)
    if sol is not None:
        x,v=lift(a,sol,ix)
        save(a,R/name,x,v,**label)
if __name__=='__main__':main()
