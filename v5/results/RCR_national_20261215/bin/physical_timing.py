"""Physical counterpart of integer_timing. Minimize early capture with an
outer ceiling on true cost. Preserve all 420 original networks and all technology choices.
"""
from integer_timing import REG
from network import *
from jobs import room,task
from decimal import Decimal,ROUND_CEILING
import traceback,fcntl
DEST=W/'cert/physical_timing'
POINTS={'ab30':'cycleHeatClean','bhalf':'bhalf5','relhi':'gZrelhiGeo',
        'n':'cycleBioYClean','b75':'gB75G','rad':'gRadG'}
def prepare(k):
    from cases import joint,plan
    from dispatch import pathof
    src=POINTS[k];a=Core(joint(k))
    report=js(R/src/'audit.json');plan0=js(R/REG[k]/'audit.json')
    assert a.net and report['matrix']==a.tag and report['core_sha']==a.sha
    assert report['pass_check'] and sha(R/src/'solution.npz')==report['solution_sha']
    assert plan0['matrix']==plan(k) and plan0['pass_check']
    x,w=unpack(a,src)
    assert max(verify(a,x,w,True)[0].values())<=1.e-6
    assert abs(dot(a.c,x)-report['obj'])<.01
    u=pathof(a,REG[k]);assert np.array_equal(np.rint(u[a.lockid]),np.rint(x[a.lockid]))
    locked=a.locked(x);assert locked['through']==7 and locked['lock']==23175
    m,z,idx=unify(a,'exact',plan=(x,w))
    assert np.isfinite(z).all() and len(np.unique(idx))==len(idx)
    assert max(m.check(z).values())<.000002
    assert np.allclose(w[idx],z[len(a.c):],atol=1.e-7,rtol=0.)
    cap=int(((Decimal(str(report['obj']))+1000)/Decimal('.999')).to_integral_value(rounding=ROUND_CEILING))
    m.A=sp.vstack([m.A,sp.csc_matrix(m.c.reshape(1,-1)/1024.)],format='csc')
    m.lo=np.r_[m.lo,-np.inf];m.up=np.r_[m.up,cap/1024.]
    assert np.array_equal(m.A[-1].toarray().ravel()*1024,m.c)
    m.c=np.zeros(len(m.c))
    for j,c in enumerate(a.names):
        if c.startswith(('f_p_eor(','f_p_dsa(')) and 1<=rowid(c)[-1]<=4:m.c[j]=5000.
    assert np.array_equal(m.int[:len(a.c)],a.int) and not m.int[len(a.c):].any()
    info=dict(kind='integer_physical_envelope',key=k,matrix=a.tag,source=src,core_sha=a.sha,
       prior_vector=report['solution_sha'],prior_plan=plan0['solution_sha'],supply_hash=sha(a.net),mapping=packed_hash(idx),
       start_money=report['obj'],cap=cap,source_capture=round(dot(m.c,z)/1.e6,6),sense='positive tonnes',**locked)
    return a,m,z,idx,info
def verify_time(a,m,idx,s,u,v):
    assert s['ismip'] and s['solver']=='COPT' and s['status'] in (1,8)
    assert s['domain']==u and s['problem_sha']==digest_problem(m)
    assert s['solutions'] and math.isfinite(s['lb']) and abs(s['lb'])<1.e11
    assert max(m.check(v).values())<.000002
    x,w=lift(a,v,idx)
    err,detail=verify(a,x,w)
    assert max(err.values())<=1.e-6 and len(detail)==420
    assert a.locked(x)['path_sha']==u['path_sha']
    objective=dot(m.c,v);money=dot(a.c,x)
    assert abs(s['ub']-objective)<.01 and s['lb']<=min(s['ub'],u['source_capture']*1.e6+1.)+.1
    assert money<=u['cap']+.1
    bound=max(0.,math.floor(s['lb'])-1000.)/1.e6
    assert bound<=objective/1.e6+.000001 and bound<=u['source_capture']+.000001
    return dict(timing_bound=bound,candidate=objective/1.e6,cost=money,residual=err,blocks=len(detail),native_lower=s['lb'])
def solve(k,name):
    a,m,z,idx,d=prepare(k);gc.collect()
    s,v=copt(m,R/name,822,.0006,z,threads=7,tasks=2,mem=28100,
          extras=dict(LpMethod=2,BarThreads=7,HeurLevel=2,RootCutRounds=2),scope=d)
    if s['status'] not in (1,8) or not s['solutions']:return
    ans=verify_time(a,m,idx,s,d,v)
    dump(R/name/'physical_time.json',dict(**ans,run=sha(R/name/'summary.json'),point=sha(R/name/'inc.npz')))
    print('physical timing',k,ans['timing_bound'],ans['candidate'],flush=True)
def check_one(file):
    folder=file.parent;name=folder.name;target=DEST/(name+'.json')
    u=js(file);s=js(folder/'summary.json');d=s['domain']
    assert u['run']==sha(folder/'summary.json') and u['point']==s['inc_sha']==sha(folder/'inc.npz')
    if target.exists():assert js(target)['original']==sha(file);return
    info=js(W/'measurements'/d['source']/'checks.json')
    assert info['pass_check'] and info['path_sha']==d['path_sha'] and info['net_sha']==d['supply_hash']
    a,m,z,idx,p=prepare(d['key'])
    v=np.load(folder/'inc.npz')['x'];ans=verify_time(a,m,idx,s,p,v)
    flow=[j for j,t in enumerate(a.names) if t.startswith(('f_p_dsa(','f_p_eor(')) and t.endswith(('_1)','_2)','_3)','_4)'))]
    assert abs(math.fsum(v[flow])*.005-ans['candidate'])<.000001
    assert abs(math.fsum(z[flow])*.005-d['source_capture'])<.000001
    assert abs(ans['timing_bound']-u['timing_bound'])<1.e-7 and abs(ans['cost']-u['cost'])<.01
    DEST.mkdir(exist_ok=True)
    dump(target,dict(**ans,original=sha(file),domain=p,job=name,matrix=sha(folder/'summary.json'),status=s['status']))
    print('verified',name,ans['timing_bound'],ans['candidate'],flush=True)
def batch(keys):
    assert set(keys)<=set(REG)
    end=time.monotonic()+6.55*3600
    for k in keys:
        if time.monotonic()>end or (W/'STOP').exists():return
        name='timeReal_'+k
        task(name,f'bin/physical_timing.py solve {k} {name}',1160,'full')
if __name__=='__main__':
    if sys.argv[1]=='solve':solve(*sys.argv[2:])
    elif sys.argv[1]=='batch':batch(sys.argv[2:] or list(REG))
    elif sys.argv[1]=='check':
        for p in sorted(R.glob('timeReal_*/physical_time.json')):
            with (W/'work/mac_audit.lock').open('a') as h:
                fcntl.flock(h,fcntl.LOCK_EX);check_one(p);gc.collect()
    elif sys.argv[1]=='pre':
        for k in sys.argv[2:]:
            a,m,z,i,d=prepare(k);print(k,d['source_capture'],len(i),max(m.check(z).values()),flush=True)
            del a,m,z,i,d;gc.collect()
