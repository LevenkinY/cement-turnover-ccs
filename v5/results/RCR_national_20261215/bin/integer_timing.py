"""Integer timing envelope on the original planner equations.
A bound on early physical capture is never used as a bound on national cost.
"""
from network import *
from jobs import room,task
from decimal import Decimal,ROUND_CEILING
import fcntl,traceback
REG={'ab30':'gBio','bhalf':'gZbhalf','relhi':'gZrelhi','n':'gnY','b75':'gB75','rad':'gRad'}
DEST=W/'cert/integer_timing'
def build(key):
    src=REG[key];d=js(R/src/'audit.json');tag=d['matrix']
    from cases import plan
    assert tag==plan(key) and d['pass_check'] and d['solution_sha']==sha(R/src/'solution.npz')
    a=Core(tag)
    assert not a.net and a.sha==d['core_sha'] and a.int.sum()>23175
    x,_=unpack(a,src)
    assert max(verify(a,x,None,True)[0].values())<=1.e-6 and abs(dot(a.c,x)-d['obj'])<.01
    signature=a.locked(x);assert signature['lock']==23175 and (not d['lock'] or signature['path_sha']==d['path_sha'])
    roof=int(((Decimal(str(d['obj']))+1000)/Decimal('.999')).to_integral_value(rounding=ROUND_CEILING))
    selector=np.zeros(len(a.c));n=np.zeros((2,4),int)
    for j,c in enumerate(a.names):
        if not c.startswith(('f_p_eor(','f_p_dsa(')):continue
        t=rowid(c)[-1]
        if 1<=t<=4:selector[j]=-5000.;n[int(c.startswith('f_p_eor(')),t-1]+=1
    assert n.min()>0 and np.all(n==n[:,0:1])
    A=sp.vstack([a.A,sp.csc_matrix(a.c.reshape(1,-1)/1024)],format='csc')
    m=Problem(A,selector,a.l.copy(),a.u.copy(),np.r_[a.lo,-np.inf],np.r_[a.up,roof/1024.],a.int.copy())
    assert (m.A[:-1]-a.A).nnz==0 and np.array_equal(m.A[-1].toarray().ravel()*1024,a.c)
    assert max(m.check(x).values())<.000002
    info=dict(kind='integer_early_envelope',key=key,matrix=tag,source=src,core_sha=a.sha,
           prior_vector=d['solution_sha'],start_money=d['obj'],cap=roof,source_capture=-dot(selector,x)/1.e6,
           counters=n.tolist(),sense='negative tonnes',**signature)
    return a,m,x,info
def test(a,m,s,info,z):
    assert s['ismip'] and s['solver']=='COPT' and s['status'] in (1,8)
    assert s['domain']==info and s['problem_sha']==digest_problem(m)
    assert s['solutions'] and s['lb'] is not None and np.isfinite(s['lb']) and abs(s['lb'])<1.e11
    residual=verify(a,z,None,True)[0]
    assert max(residual.values())<=1.e-6 and max(m.check(z).values())<.000002
    assert a.locked(z)['path_sha']==info['path_sha']
    money=dot(a.c,z);physical=-dot(m.c,z)/1.e6
    assert money<=info['cap']+.01 and abs(physical+s['ub']/1.e6)<.000001
    assert s['lb']<=min(s['ub'],-info['source_capture']*1.e6)+.01
    upper=(1000.-math.floor(s['lb']))/1.e6
    assert upper>=max(info['source_capture'],physical)
    return dict(timing_bound=upper,candidate=physical,cost=money,residual=residual,native_lower=s['lb'])
def solve(k,j):
    a,m,x,d=build(k);gc.collect()
    r,z=copt(m,R/j,620,.0006,x,threads=5,tasks=2,mem=12900,
         extras=dict(HeurLevel=2,LpMethod=2,BarThreads=5,RootCutRounds=3),scope=d)
    if r['status'] not in (1,8) or not r['solutions']:return
    e=test(a,m,r,d,z)
    dump(R/j/'timelimit.json',dict(**e,run=sha(R/j/'summary.json'),plan=sha(R/j/'inc.npz')))
    print('time bound',k,e['timing_bound'],'point',e['candidate'],flush=True)
def check(entry):
    from ledger import Extractor,lockkey
    folder=entry.parent;job=folder.name;path=DEST/(job+'.json');s=js(folder/'summary.json')
    v=js(entry);d=s['domain'];k=d['key']
    assert v['run']==sha(folder/'summary.json') and v['plan']==sha(folder/'inc.npz')==s['inc_sha']
    if path.exists():assert js(path)['original']==sha(entry);return
    a,m,x,t=build(k)
    # A scalar diagnostic from a BLAS dot product can differ in the last bit.
    # The full problem digest and every other domain field must be identical.
    assert {**t,'source_capture':d['source_capture']}==d and digest_problem(m)==s['problem_sha']
    err=abs(t['source_capture']-d['source_capture']);assert err<1.e-10
    z=np.load(folder/'inc.npz')['x'];ans=test(a,m,s,d,z)
    assert lockkey(a,z)['path_sha']==lockkey(a,x)['path_sha']==d['path_sha']
    assert np.array_equal(np.rint(x[a.lockid]),np.rint(z[a.lockid]))
    assert abs(ans['timing_bound']-v['timing_bound'])<.0000001 and abs(ans['cost']-v['cost'])<.01
    ids=[a.byname[c] for c in a.names if any(c.startswith(p) for p in ('f_p_eor(','f_p_dsa(')) and c.endswith(('_1)','_2)','_3)','_4)'))]
    assert len(ids)==sum(sum(x0) for x0 in d['counters'])
    assert abs(math.fsum(z[ids])*.005-ans['candidate'])<.000001
    assert abs(math.fsum(x[ids])*.005-d['source_capture'])<.000001
    DEST.mkdir(exist_ok=True)
    dump(path,dict(**ans,original=sha(entry),domain=d,job=job,matrix=sha(folder/'summary.json'),
          status=s['status'],start_dot_error=err,local_start_value=t['source_capture']))
    print(k,'rechecked',ans['timing_bound'],ans['candidate'],flush=True)
def run():
    end=time.monotonic()+5.*3600
    for k in REG:
        while not room(60) or os.getloadavg()[0]>20.:
            if time.monotonic()>end or (W/'STOP').exists():return
            time.sleep(49)
        j='timePlan_'+k
        task(j,f'bin/integer_timing.py solve {k} {j}',939,'plannerTiming')
if __name__=='__main__':
    if sys.argv[1]=='solve':solve(*sys.argv[2:])
    if sys.argv[1]=='batch':run()
    if sys.argv[1]=='check':
        for f in sorted(R.glob('timePlan_*/timelimit.json')):
            with (W/'work/mac_audit.lock').open('a') as h:
                fcntl.flock(h,fcntl.LOCK_EX);check(f);gc.collect()
    if sys.argv[1]=='pre':
        for k in sys.argv[2:]:
            a,m,x,d=build(k);print(k,d['counters'],d['source_capture'],flush=True)
