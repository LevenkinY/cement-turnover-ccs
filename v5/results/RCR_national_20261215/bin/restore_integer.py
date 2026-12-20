"""Reoptimize continuous operations after rounding all integer decisions to their nearest legal values.
Retain only the physical upper on the original countrywide model. Never a cost lower bound.
This avoids applying a ratio test to microscopic residuals at shut-down kilns."""
from network import *
def solve(src,label,secs,tag='B'):
    a=Core(tag)
    q=js(R/src/'audit.json');assert q['pass_check'] and q['core_sha']==a.sha and q['matrix']==tag and q['net_sha']==sha(a.net)
    assert sha(R/src/'solution.npz')==q['solution_sha']
    x,v=unpack(a,src)
    assert max(verify(a,x,v,True)[0].values())<=1.e-6
    j=np.flatnonzero(a.int);integer=np.rint(x[j])
    assert np.max(abs(integer-x[j]))<=1.e-6 and np.all(integer>=a.l[j]) and np.all(integer<=a.u[j])
    a.l[j]=a.u[j]=integer;lk=a.locked(x)
    model,_,arcindex=unify(a,'exact')
    free=np.flatnonzero(model.l!=model.u)
    base=np.where(model.l==model.u,model.l,0.)
    b,constant=model.sub(base,free)
    assert not b.int.any() and len(j)==58888
    s=dict(matrix=tag,kind='candidate_only',core_sha=a.sha,source=src,all_fixed=len(j),constant=constant,
        original_vector=q['solution_sha'],fixed_sha=packed_hash(integer),network=sha(a.net),**lk)
    status,cont=copt(b,R/(label+'_inner'),float(secs),.0001,threads=4,tasks=1,mem=14000,
             extras=dict(LpMethod=2,Crossover=1,BarThreads=4,DualTol=1.e-8),scope=s)
    assert status['status']==1 and cont is not None
    base[free]=cont;u,w=lift(a,base,arcindex)
    assert np.array_equal(u[j],integer) and abs(status['ub']+constant-dot(a.c,u))<.01
    d=R/label;d.mkdir()
    c=save(a,d,u,w,matrix=tag,kind='full_domain_primal',source=src,lock=0,polish=s)
    assert c['pass_check']
    print('exact fixed-integer reoptimization',src,label,c['obj'],c['obj']-q['obj'],flush=True)
if __name__=='__main__':solve(*sys.argv[1:])
