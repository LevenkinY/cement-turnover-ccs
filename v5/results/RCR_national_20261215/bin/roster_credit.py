"""Separate the role of eligible DSA biomass storage from a change in fuel use.
Use national planner cost sets, and conditional real cost sets on known histories.
"""
from policy_sets import *
from roster_eight import CASES
from mixed_hull import extend_mix
from priced_flow import tangents
from recourse import reroute
import traceback
DEST=W/'cert/portfolio_credit'
INPUTS=F/'credit_group'
PLAN={'Y':'gPrimeY','N':'gPrimeN'}
def goal(a,n):
    c=np.zeros(n)
    for j,k in enumerate(a.names):
        if k.startswith('treated_bio(') and '_dsa_' in k:
            t=int(k[:-1].split('_')[-1])
            if t:c[j]=(.90*3.223836)*(5000. if t<7 else 2500.)
    assert c.max()>14000. and np.count_nonzero(c)==5956 and np.count_nonzero(c==c[c>0].min())==860
    return c
def build(k,server):
    if k in PLAN:
        a=Core('check_'+k);who=PLAN[k];sig=dict(lock=0)
        assert not a.net and a.meta['parent_sha']==js(B/'contract.json')['s1_result_sha256']
        z,d=load_money(who,a);cash=d['obj'];point=d['solution_sha']
        m=Problem(a.A,a.c,a.l.copy(),a.u.copy(),a.lo,a.up,a.int.copy())
        strengthen(a,m)
        A,h=strengthen_plan(a,z)
        m.A=sp.vstack([m.A,A],format='csc')
        m.lo=np.r_[m.lo,np.full(len(h),-np.inf)];m.up=np.r_[m.up,h]
        other={};rhs=np.array([]);sign=1
    else:
        assert k in CASES
        a=Core('B');r=js(INPUTS/(k+'.json'));who=r['name'];file=INPUTS/(k+'.npz')
        with np.load(file) as f:x=f['x'];w=f['arc']
        point=r['point'];cash=r['total'];sign=-1
        assert point==sha(file) and r['verified_real'] and a.sha==r['core'] and sha(a.net)==r['net']
        assert max(verify(a,x,w,True)[0].values())<=1.e-6 and abs(dot(a.c,x)-cash)<.01
        sig=a.locked(x);assert sig['path_sha']==r['path'] and sig['lock']==23175
        td=R/('rosterPrice_'+k);raw=td/'support.npz'
        if server and not raw.exists():
            td.mkdir(exist_ok=True);values={};b,flow,rec=reroute(a,x,w,values)
            assert len(rec)==420 and len(values)==420 and max(verify(a,b,flow,True)[0].values())<=1.e-6
            np.savez_compressed(raw,**{f'k{j}_{i}':a0 for j,items in values.items() for i,a0 in enumerate(items)})
        with np.load(raw) as f:prices={j:tuple(f[f'k{j}_{i}'] for i in (0,1)) for j in range(420)}
        m,z,_=unify(a,'lower',plan=(x,w));first=len(m.up)
        z=np.r_[z,tangents(a,m,x,prices,1)];after=len(m.up);rhs=m.up[first:after].copy()
        z=extend_mix(a,m,z,level=2);strengthen(a,m,'nohaul')
        other=dict(network=r['net'],start=first,end=after,support=sha(raw))
    meta=js(F/'s1_ordered/meta.json') if a.tag=='B' else a.meta
    assert meta['credit'] and meta['mixture']==15 and meta['util_intensity']==0.
    assert abs(dot(m.c,z)-cash)<.01 and max(m.check(z).values())<.00002
    roof=cap(cash,10)
    m.A=sp.vstack([m.A,sp.csc_matrix(m.c.reshape(1,-1)/1024.)],format='csc')
    m.lo=np.r_[m.lo,-np.inf];m.up=np.r_[m.up,roof/1024.]
    m.c=goal(a,len(m.c))*sign;m.int[:]=False
    info=dict(kind='portfolio_credit',matrix=a.tag,reference=who,code=k,core_sha=a.sha,
        point=point,cash=cash,ceiling=roof,sign=sign,observed=round(dot(m.c,z)*sign/1.e6,6),**sig,**other)
    print(k,a.tag,'loaded',m.A.shape,'eligible',info['observed'],flush=True)
    return m,info,rhs
def price(m,d,pi,bp):
    assert pi[-1]<=0.
    upper=cap(d['cash'],bp)
    m.up[-1]=upper/1024.
    vals=evaluate(m,pi)
    vals.update(bp=bp,limit=upper,bound=d['sign']*vals['lower']/1.e6)
    return vals
def solve(k,job,cross):
    m,d,rhs=build(k,True);gc.collect()
    rec,_=copt(m,R/job,1250,.001,threads=4,tasks=1,mem=15600,
           extras=dict(LpMethod=2,Crossover=int(cross),BarThreads=4,DualTol=1.e-7,FeasTol=1.e-7),scope=d)
    if rec['status']!=1:return
    v=price(m,d,np.load(R/job/'pi.npy'),10)
    assert v['lower']<=rec['ub']+500 and d['sign']*(d['observed']-v['bound'])>=-.0001
    v.update(price=rec['pi_sha'],model=rec['problem_sha'],domain=d,extra=rhs.tolist())
    dump(R/job/'eligible.json',v)
    print('eligible credit',k,v['bound'],flush=True)
def check(file):
    folder=file.parent;job=folder.name;r=js(folder/'summary.json');v=js(file);d=v['domain'];k=d['code']
    target=DEST/(job+'.json')
    assert v['price']==r['pi_sha']==sha(folder/'pi.npy') and r['domain']==d
    assert not r['ismip'] and r['status']==1 and r['problem_sha']==v['model']
    if target.exists():assert js(target)['proof']==sha(file);return
    q=js(W/'measurements'/d['reference']/'checks.json')
    assert q['pass_check'] and abs(q['obj']-d['cash'])<.01 and q['core_sha']==d['core_sha']
    if k not in PLAN:
        t=js(INPUTS/(k+'.json'));assert t['summary']==sha(W/'measurements'/d['reference']/'checks.json')
        assert q['path_sha']==d['path_sha']==t['path'] and q['net_sha']==t['net']
    m,info,rhs=build(k,False)
    divisor=int(d.get('scale_divisor',1));assert divisor in (1,64)
    assert info=={a:b for a,b in d.items() if a not in ('scale_divisor','source_model')}
    if divisor!=1:
        old=js(R/('rosterCredit_'+k)/'run.json')
        assert d['source_model']==old['problem_sha'] and old['domain']==info
        c0=m.c.copy();m.c/=divisor
    original=digest_problem(m)
    if k in PLAN:
        assert original==v['model']
        if divisor!=1:assert digest_problem(Problem(m.A,c0,m.l,m.u,m.lo,m.up,m.int))==d['source_model']
    else:
        sl=slice(d['start'],d['end']);earlier=np.asarray(v['extra'])
        diff=abs(earlier-rhs)
        assert diff.max()<1.e-7 and (diff/(abs(earlier)+1.)).max()<1.e-12
        m.up[sl]=earlier;assert digest_problem(m)==v['model']
        if divisor!=1:assert digest_problem(Problem(m.A,c0,m.l,m.u,m.lo,m.up,m.int))==d['source_model']
        m.up[sl]=rhs;assert digest_problem(m)==original
    pi=np.load(folder/'pi.npy')*divisor;results=[]
    if divisor!=1:
        m.c*=divisor;assert np.array_equal(m.c,c0) and packed_hash(pi)==v['restored']
    for bp in (0,5,10):
        ans=price(m,d,pi,bp)
        if bp==10:
            assert abs(ans['cert']-v['cert'])<3.
            ans['bound']=min(ans['lower'],v['lower'])*d['sign']/1.e6
        results.append(ans)
    DEST.mkdir(exist_ok=True)
    dump(target,dict(job=job,domain=d,local=original,model=v['model'],proof=sha(file),values=results))
    print('verified',k,results[-1]['bound'],flush=True)
def batch(keys):
    end=time.monotonic()+6.2*3600
    for k in keys:
        assert k in list(PLAN)+list(CASES)
        for step in ('','Cross'):
            while not room(59) or os.getloadavg()[0]>19.:
                if time.monotonic()>end or (W/'STOP').exists():return
                time.sleep(68)
            if (W/'STOP').exists() or time.monotonic()>end:return
            job='rosterCredit_'+k+step
            task(job,f'bin/roster_credit.py solve {k} {job} {int(bool(step))}',1650,'creditLP')
            if (R/job/'eligible.json').exists() or not (R/job/'summary.json').exists():break
if __name__=='__main__':
    if sys.argv[1]=='solve':solve(*sys.argv[2:])
    elif sys.argv[1]=='batch':batch(sys.argv[2:] or list(PLAN)+list(CASES))
    elif sys.argv[1]=='pre':
        for k in sys.argv[2:]:build(k,False)
    elif sys.argv[1]=='check':
        for file in sorted(R.glob('rosterCredit_*/eligible.json')):
            with (W/'work/mac_audit.lock').open('a') as h:
                fcntl.flock(h,fcntl.LOCK_EX);check(file);gc.collect()
