"""Exhaustive verification on small signed, coupled, discrete models.
No empirical coefficients are used. Every computed bound must be below the enumerated optimum.
"""
from site_tree import *
from itertools import product
from contextlib import redirect_stdout
import io
def one(rng,serial):
    # A global column, two independent blocks of binary choices and signed continuous terms
    # pinned to an affine function of the binary variables or to a global value.
    groups=np.array([0,1,1,1,1,2,2,2,2],np.int32)
    n=len(groups);binary=np.ones(n,dtype=bool);binary[[4,8]]=False
    cost=rng.integers(-100,100,n).astype(float)/16.
    objective=np.zeros((9,n))
    for p,j in ((0,1),(3,5)):
        objective[p,j:j+4]=[1.,-2.,0.,1.]
        objective[p+1:p+3,j:j+3]=rng.integers(-4,5,(2,3))
    objective[6:]=rng.integers(-4,5,(3,n))
    states=np.array(list(product((0.,1.),repeat=7)))
    x=np.c_[states[:,:4],2*states[:,2]-states[:,1],states[:,4:],2*states[:,5]-states[:,4]]
    y=x@objective.T;w=y[serial%len(y)]
    lower=w.copy();upper=w.copy()
    for idx in (1,2,4,5,6,7,8):
        if (idx+serial)%2:lower[idx]=-np.inf;upper[idx]+=rng.integers(0,4)
        else:upper[idx]=np.inf;lower[idx]-=rng.integers(0,4)
    valid=((y>=lower)&(y<=upper)).all(axis=1)
    exact=min((x@cost)[valid]);assert np.isfinite(exact)
    l=np.where(binary,0.,-1.);u=np.where(binary,1.,2.)
    row=np.array([1]*3+[2]*3+[0]*3,np.int32)
    m=Problem(sp.csc_matrix(objective),cost,l,u,lower,upper,binary)
    ref=objective.T.copy();p=rng.normal(0.,2.,len(w))
    sense=np.array(['=' if a==b else ('<' if np.isneginf(a) else '>') for a,b in zip(lower,upper)],'S1')
    with redirect_stdout(io.StringIO()):lo,up,charges,info=raw_price(m.A.tocsr(),sense,np.where(np.isfinite(lower),lower,upper),m,p,row,groups)
    assert info[5]<=exact and np.all(x[valid]>=lo) and np.all(x[valid]<=up)
    total=info[8];cuts=0
    for j in (1,2):
        r=row==j;c=groups==j
        z=Problem(sp.csc_matrix(objective[r][:,c]),charges[c],lo[c],up[c],lower[r],upper[r],binary[c])
        t=Tiny(z);start=t.prices([],p[r]);a,b,seed,_=grow(t,p[r],35,.7)
        answer,n0=replay(t,start,a,b)
        assert abs(answer-seed)<1.e-6
        total=flooradd(total,answer);cuts+=n0
    assert total<=exact,(serial,total,exact)
    return dict(test=serial,feasible_states=int(valid.sum()),optimum=exact,base=info[5],tree=total,branches=cuts)
def main(dest):
    rng=np.random.default_rng(99416)
    dest.mkdir(exist_ok=False)
    values=[one(rng,i) for i in range(160)]
    with (dest/'enumeration.csv').open('x') as f:
        out=csv.DictWriter(f,fieldnames=list(values[0]));out.writeheader();out.writerows(values)
    branch=sum(v['branches'] for v in values)
    assert branch>0
    record=dict(tests=len(values),enumerated=len(values)*128,branches=branch,
          samples=sha(dest/'enumeration.csv'),all_passed=True,code={p:sha(W/'bin'/p) for p in CODE+('site_examples.py',)})
    dump(dest/'result.json',record)
    print('enumerated',record['enumerated'],'states, checks',len(values),'branches',branch,flush=True)
if __name__=='__main__':main(Path(sys.argv[1]))
