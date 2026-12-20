"""Lower supporting hyperplanes for physical AF haul. All receiver sets and cells remain available.
A group represents a set of source cells with identical eligible kilns. X_gi is their
aggregate delivery to site i and q_c is a physical source bound. At every integer solution
0<=x_ci<=q_c y_i. Thus, for arbitrary threshold d_gi and any nonnegative lambda_c,
  H >= sum d_gi X_gi - sum q_c lambda_c - sum_i y_i sum_c q_c (d_gi - km_ci - lambda_c)_+.
Thresholds come from the current LP, but the inequality applies to every original solution.
The optional extension creates one nonnegative excess-distance variable per selected arc
and adds individual perspective tangents with lambda=0. No switch supplies a primal solution.
"""
from certify import *
def marginal(g,keep,back,x,y,fract=None):
    real=g.km[keep]
    ix=np.lexsort((real,back));ids=back[ix];q=g.capacity[g.cell[keep[ix]]]
    cut=np.r_[0,np.flatnonzero(np.diff(ids))+1];end=np.r_[cut[1:],len(ids)]
    co=np.r_[0,np.cumsum(q)]
    assert np.array_equal(ids[cut],np.arange(len(cut)))
    if fract is None:
        share=np.divide(x,y,out=np.zeros_like(x),where=y>1.e-7)
    else:share=fract*(co[end]-co[cut])
    l=np.clip(np.searchsorted(co[1:],co[cut]+share,side='left'),cut,end-1)
    d=real[ix[l]]
    p=np.bincount(back,weights=g.capacity[g.cell[keep]]*np.maximum(0.,d[back]-real))
    return d,p*(1.+2.e-12)+1.e-11
def describe(a,name):
    v=np.load(R/name/'inc.npz')['x'];offset=len(a.c);rows=[]
    for g in blocks(a):
        keep=open_mask(a,g)
        if not len(keep):continue
        c,k,cap,km,back=group(g,keep);n=len(km);sites=np.array([a.byname[f'y({i}_{g.t})'] for i in g.kilns])
        x=v[offset:offset+n];y=v[sites[k]];offset+=n
        h=a.byname[f'af_haul({g.j})'];u,p=marginal(g,keep,back,x,y)
        q=u*x-p*y;lift=q-km*x
        ma=a.c[h]/1e5
        rows.append([g.j,g.t,g.fuel,n,int(sum(np.bincount(back)>1)),int(sum(lift>1e-4)),np.sum(lift)*ma,max(0.,np.sum(q)-v[h])*ma,(v[h]-km@x)*ma,v[h]*ma])
    assert offset<=len(v)
    out=np.asarray([r[3:] for r in rows])
    print('all',out.sum(axis=0),'bio',out[[r[2]=='bio' for r in rows]].sum(axis=0),flush=True)
    return rows
def extend(a,m,src,mode='q'):
    # Each original grouped flow can be assigned its actual nonnegative extra travel.
    # The new system is a relaxation, even if not all grouped arcs get tangents.
    v=np.load(R/src/'inc.npz')['x']
    off=len(a.c);base=len(m.c);cols=[];n=0;added=0;heights=[]
    for g in blocks(a):
        keep=open_mask(a,g)
        if not len(keep):continue
        c,k,cap,km,back=group(g,keep);n=len(km);sites=np.array([a.byname[f'y({i}_{g.t})'] for i in g.kilns])
        x=v[off:off+n];y=v[sites[k]];h=a.byname[f'af_haul({g.j})']
        dd,pp=marginal(g,keep,back,x,y)
        weighted=g.capacity[g.cell[keep]]*(g.km[keep]-km[back])
        slack=np.bincount(back,weights=weighted)
        assert np.all(slack>=-1.e-8)
        if mode=='q':mask=(slack*a.c[h]>.12)
        elif mode=='lite':mask=(slack*a.c[h]>.5)&((x>1.e-7)|(y>.01))
        elif mode=='mid':mask=(slack*a.c[h]>.5)
        elif mode=='plus':mask=(slack*a.c[h]>1.e-6)
        else:raise ValueError(mode)
        j=np.flatnonzero(mask)
        if len(j):
            arc=off+j;site=sites[k[j]];z=added+np.arange(len(j))
            heights.append((z,a.ports[g.haul]))
            choices=[(dd,pp),marginal(g,keep,back,x,y,1.)]
            if mode in ['q','plus']:choices.append(marginal(g,keep,back,x,y,.48))
            if mode=='plus':choices+=[marginal(g,keep,back,x,y,f) for f in (.20,.78)]
            used=[]
            for d,p in choices:
                good=d[j]-km[j]>1.e-7
                for du in used:good&=abs(d[j]-du)>1.e-7
                used.append(d[j])
                if good.any():cols.append((arc[good],site[good],z[good],np.maximum(0.,d[j][good]-km[j][good]-1.e-10),p[j][good]))
            added+=len(j)
        off+=n
    assert off==base
    # Existing port row is H - sum min(km) X >=0. Subtract all excesses from its LHS.
    z,h=map(np.concatenate,zip(*[(zz,np.full(len(zz),hh)) for zz,hh in heights]))
    assert np.array_equal(z,np.arange(added)) and np.all(m.lo[h]==0.) and np.all(np.isposinf(m.up[h]))
    E=sp.csc_matrix((-np.ones(added),(h,z)),shape=(len(m.lo),added))
    arc,site,z,d,p=map(np.concatenate,zip(*cols));nrows=len(d)
    G=sp.csc_matrix((np.r_[d,-p,-np.ones(nrows)],(np.tile(np.arange(nrows),3),np.r_[arc,site,base+z])),shape=(nrows,base+added))
    m.A=sp.vstack([sp.hstack([m.A,E]),G],format='csc')
    m.c=np.r_[m.c,np.zeros(added)];m.l=np.r_[m.l,np.zeros(added)];m.u=np.r_[m.u,np.full(added,np.inf)]
    m.lo=np.r_[m.lo,np.full(nrows,-np.inf)];m.up=np.r_[m.up,np.zeros(nrows)]
    m.int=np.r_[m.int,np.zeros(added,bool)]
    print('extra',added,nrows,m.A.shape,m.A.nnz,flush=True)
    return dict(variables=added,rows=nrows)
def build(src,mode):
    s=js(R/src/'summary.json');v=s['domain']
    assert s['status']==1 and v['disaggregation'] and not int(v['width'])
    assert sha(R/src/'inc.npz')==s['inc_sha']
    tag=v['matrix'];a=Core(tag);assert a.sha==v['core_sha'] and sha(a.net)==v['net_sha']
    if v['lock']:
        from dispatch import pathof
        lk=a.locked(pathof(a,v['lock_source']),v['through'])
        assert all(v[k]==lk[k] for k in lk)
    m,_,_=unify(a,'lower',disaggregate=True)
    strengthen(a,m)
    m.int[:]=False
    h=digest_problem(m)
    if h!=s['problem_sha']:
        # Cross-CPU dot-product reductions can differ in the support RHS only.
        # Require the full element-by-element audit, never accept a generic mismatch.
        direct=W/'cert'/('platform_'+src+'.json')
        if direct.exists():
            oscheck=js(direct)
            assert h==oscheck['mac'] and oscheck['cloud']==s['problem_sha']
            assert set(oscheck['differences'])=={'upper'}
            diff=oscheck['differences']['upper']
            assert diff['absolute']<1.e-7 and diff['rel']<1.e-12 and min(diff['first'])>=len(a.lo)
        else:
            oscheck=js(W/'cert'/'coefficient_replay'/(src+'.json'))
            assert oscheck['verified'] and oscheck['job']==src and oscheck['matrix']==a.tag
            assert h==oscheck['mac'] and oscheck['post_overwrite']==oscheck['cloud']==s['problem_sha']
            assert oscheck['absolute']<1.e-7 and oscheck['relative']<1.e-12 and oscheck['changed_from_row']>=len(a.lo)
    meta=extend(a,m,src,mode)
    return a,m,dict(v,excess=meta,excess_mode=mode,excess_at=src,inc_reference=s['inc_sha'])
def solve(src,name,mode,limit):
    a,m,s=build(src,mode)
    res,sol=copt(m,R/name,int(limit),.001,threads=7,tasks=1,mem=24500,extras=dict(LpMethod=2,Crossover=0,BarThreads=7,DualTol=1.e-7),scope=s)
    if res['status']==1:
        q=evaluate(m,np.load(R/name/'pi.npy'));q.update(domain=s,pi_sha=res['pi_sha'],model=res['problem_sha'],solver_lp=res['ub'])
        assert q['lower']<=res['ub']+500.
        np.savez_compressed(R/name/'root.npz',x=sol[:len(a.c)])
        dump(R/name/'certificate.json',q)
        print('lower',q,flush=True)
if __name__=='__main__':
    if sys.argv[1]=='stats':describe(Core('B'),sys.argv[2])
    else:solve(*sys.argv[1:5])
