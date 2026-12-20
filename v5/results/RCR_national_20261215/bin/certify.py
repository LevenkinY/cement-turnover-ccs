"""A weak-duality bound evaluated with outward-rounded residual corrections.
The objective cutoff propagates column bounds only; it never constrains the search."""
from relax import *
import ctypes as ct
def evaluate(m,pi,threshold=5e9):
    # Every actual optimum must be below the cutoff OR already exceeds this reported lower bound.
    assert np.isfinite(pi).all() and len(pi)==len(m.lo)
    both=np.isfinite(m.lo)&np.isfinite(m.up)
    assert np.all(m.lo[both]==m.up[both]) and (np.isfinite(m.lo)|np.isfinite(m.up)).all()
    sense=np.where(both,'=',np.where(np.isfinite(m.lo),'>','<')).astype('S1')
    b=np.ascontiguousarray(np.where(np.isfinite(m.lo),m.lo,m.up))
    assert b.dtype==np.float64
    G=m.A.tocsr();G.sum_duplicates();G.sort_indices()
    nr,nc=G.shape
    assert nr==len(b) and nc==len(m.c) and G.indices.dtype==G.indptr.dtype==np.int32
    c=m.c.copy();l=m.l.copy();u=m.u.copy()
    vals=[G.indptr,G.indices,G.data,sense,b,c,l,u,pi]
    assert all(x.flags['C_CONTIGUOUS'] for x in vals)
    assert all(x.dtype==np.float64 for x in [G.data,b,c,l,u,pi])
    def p(x):return ct.c_void_p(x.ctypes.data)
    out=np.zeros(6)
    worker=ct.CDLL(str(W/'work/round_down.so')).certify
    status=worker(nr,nc,p(G.indptr),p(G.indices),p(G.data),p(sense),p(b),p(c),ct.c_double(0.),p(l),p(u),p(pi),ct.c_double(threshold),p(out))
    print('RC',status,'infinite',np.isinf(l).sum(),np.isinf(u).sum(),'stats',out,flush=True)
    assert status==0 and np.isfinite(out).all() and out[5]<threshold
    return dict(cutoff=threshold,rounds=int(out[0]),clipped=int(out[1]),bpi=out[2],reduced_costs=out[3],negative=out[4],cert=out[5],lower=math.floor(out[5])-1000.)
def load_lock(tag,src):
    a=Core(tag)
    from dispatch import pathof
    return pathof(a,src)
def circulation(a,m):
    """Cycle-free flow representative, used only for the dual evaluation.
    Every directed cycle of nonnegative-cost product shipments can be subtracted
    without changing production or provincial net shipments. Every remaining arc
    carries no more than total annual demand (nonnegative local production).
    The slack 2x factor avoids roundoff and does not enter the solver's matrix."""
    if a.meta.get('overlay')!='m29':return None
    assert m.A.format=='csc'
    years=a.meta['years'];caps={};n=0
    for j,k in enumerate(a.names):
        if not k.startswith('f_cement_eq('):continue
        i,b,t=rowid(k);s=slice(m.A.indptr[j],m.A.indptr[j+1])
        assert m.c[j]>=0. and m.l[j]==0.
        assert sorted(m.A.data[s])==[-1.,1.]
        assert {a.rn[u] for u in m.A.indices[s]}=={f'c_e_cement_equivalent_balance({p}_{t})_' for p in (i,b)}
        if m.c[j]!=0.:continue
        y=str(years[t]);dem=a.meta['provincial_demand'][y]
        assert min(dem.values())>=0. and t>0 and len(dem)==31
        assert abs(sum(dem.values())-1000*a.meta['cement_demand_Mt'][y])<.01
        cap=2.*math.ceil(math.fsum(dem.values()))
        m.u[j]=min(cap,m.u[j]);n+=1;caps[y]=cap
    assert n==42
    return dict(zero_arcs=n,upper_kt_by_year=caps,scope='dual only, cycle-free optimum exists')
def certify(name,src=None):
    out=R/name
    r=js(out/'summary.json')
    s=r['domain'];assert not r['ismip'] and r['status']==1
    assert sha(out/'pi.npy')==r['pi_sha']
    x=load_lock(s['matrix'],src) if s['lock'] else None
    a,m,scope=prepare(s['matrix'],s['kind'],s['width'],x,s.get('through',7),s['extra'])
    m.int=np.zeros(len(m.c),bool)
    assert scope==s and digest_problem(m)==r['problem_sha']
    lim=circulation(a,m)
    q=evaluate(m,np.load(out/'pi.npy'))
    if lim:q.update(cycle_free=lim)
    q.update(domain=s,pi_sha=r['pi_sha'],model=r['problem_sha'],solver_lp=r['ub'])
    assert q['lower']<=r['ub']+500.
    print(name,q,flush=True)
    dump(out/'certificate.json',q)
if __name__=='__main__':
    for arg in sys.argv[1:]:certify(*arg.split(':'))
