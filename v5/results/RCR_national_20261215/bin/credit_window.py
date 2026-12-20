"""Minimum negative component of future national annual balances under a cost ceiling.
The accounting identity is per national year, not per line. All choices remain free except
the y,r of named portfolios. No new annual minimum or carbon-credit parameter is imposed."""
from assignment_dispatch import read,SEEDS
from matched_hull import strengthen_plan
from dispatch_limits import setup as locked
from real_limit import make as spatial
from certify import *
from jobs import room,task
from decimal import Decimal,ROUND_CEILING
import fcntl
WEIGHTS=np.array([5.]*6+[2.5])
KEYS=['Y_A','N_N','Y_N','N_A','gPrimeY','gPrimeN','selfB','adjacentClean','shadowClean']
def cap(upper):return int(((Decimal(str(upper))+1000)/Decimal('.999')).to_integral_value(rounding=ROUND_CEILING))
def budget(key):
    if key in ['selfB','adjacentClean']:
        p=Core('B')
        v,d=locked(key,'minCredit')
        x,arc=unpack(p,key)
        return p,v,d,x,d['cost_cap'],d['upper'],d['lock']
    if key=='shadowClean':
        p=Core('B')
        v,d=spatial(.001,key,False,('mixTight',))
        x,arc=unpack(p,key)
        return p,v,d,x,d['cutoff'],d['UB'],0
    if key in SEEDS:
        p,x,q,ls=read(key);fee=q['cost'];code=q['point']
    else:
        q=js(R/key/'audit.json');assert q['pass_check'] and q['matrix'] in ['check_Y','check_N']
        p=Core(q['matrix']);x,_=unpack(p,key);ls=dict(lock=0)
        code=sha(R/key/'solution.npz');assert code==q['solution_sha'];fee=q['obj']
    assert max(verify(p,x,None,True)[0].values())<=1.e-6 and abs(dot(p.c,x)-fee)<.01
    u=Problem(p.A,p.c.copy(),p.l.copy(),p.u.copy(),p.lo.copy(),p.up.copy(),p.int.copy())
    strengthen(p,u)
    C,h=strengthen_plan(p,x)
    u.A=sp.vstack([u.A,C,sp.csc_matrix(u.c.reshape(1,-1)/1024.)],format='csc')
    u.lo=np.r_[u.lo,np.full(len(h)+1,-np.inf)];u.up=np.r_[u.up,h,cap(fee)/1024.]
    u.int[:]=False
    assert max(u.check(x).values())<1.e-5
    d=dict(matrix=p.tag,core_sha=p.sha,reference=key,source=code,**ls)
    return p,u,d,x,cap(fee),fee,ls['lock']
def create(key):
    assert key in KEYS
    p,m,d,x,right,upper,nlocked=budget(key)
    gate=js(F/'s1_ordered'/'meta.json') if p.tag=='B' else p.meta
    assert gate['credit'] and gate['util_intensity']==0. and gate['mixture']==15
    assert abs(right-cap(upper))<=1 and right>upper
    assert m.up[-1]==right/1024. and np.array_equal(m.A[-1,:len(p.c)].toarray()[0]*1024.,p.c)
    cols=[];rows=[]
    for j,k in enumerate(p.names):
        if not k.startswith('co2_net('):continue
        _,t=rowid(k)
        if t>0:cols.append(j);rows.append(t-1)
    assert len(cols)==10815 and len(set(cols))==len(cols) and set(rows)==set(range(7))
    M=sp.csc_matrix((np.ones(len(cols)),(rows,cols)),shape=(7,len(m.c)))
    annual=M[:,:len(p.c)]@x
    C=sp.bmat([[m.A,None],[M,sp.eye(7)]],format='csc')
    ref=dict(kind='negative_component',matrix=p.tag,reference=key,core_sha=p.sha,base=d,
        cost_bound=right,source_value=upper,lock=nlocked,annual=annual.tolist(),scale=1000.,
        observed=WEIGHTS@np.maximum(0.,-annual)/1000.,cost_row=len(m.lo)-1)
    f=Problem(C,np.r_[np.zeros(len(m.c)),WEIGHTS*1000.],np.r_[m.l,np.zeros(7)],np.r_[m.u,np.full(7,np.inf)],
                np.r_[m.lo,np.zeros(7)],np.r_[m.up,np.full(7,np.inf)],np.zeros(C.shape[1],bool))
    print('negative annual part',key,p.tag,nlocked,ref['observed'],C.shape,flush=True)
    return f,ref
def run(key,name,length,cross):
    m,s=create(key);gc.collect()
    r,z=copt(m,R/name,int(length),.001,threads=5,tasks=1,mem=21500,
              extras=dict(LpMethod=2,Crossover=int(cross),BarThreads=5,DualTol=1.e-7),scope=s)
    if r['status']!=1:return
    q=evaluate(m,np.load(R/name/'pi.npy'))
    assert q['lower']<r['ub']+201 and q['lower']<s['observed']*1.e6+100.
    q.update(domain=s,pi_sha=r['pi_sha'],model=r['problem_sha'],floor_Mt=max(0.,q['lower']/1.e6))
    dump(R/name/'credit_limit.json',q);print('certified',key,name,q['floor_Mt'],flush=True)
def queue(keys):
    end=time.monotonic()+8.7*3600
    for k in keys:
        while not room(60) and time.monotonic()<end and not (W/'STOP').exists():time.sleep(67)
        if time.monotonic()>end or (W/'STOP').exists():break
        assert k in KEYS
        label='credits_'+k;period=2440 if k=='shadowClean' else 811
        for suffix,cross in [('',0),('Cross',1)]:
            job=label+suffix
            if suffix and not (R/label/'summary.json').exists():break
            task(job,f'bin/credit_window.py solve {k} {job} {period} {cross}',period+358,'balanceLP')
            if (R/job/'credit_limit.json').exists():break
if __name__=='__main__':
    if sys.argv[1:] and sys.argv[1]=='solve':run(*sys.argv[2:])
    else:queue(sys.argv[1:] or KEYS)
