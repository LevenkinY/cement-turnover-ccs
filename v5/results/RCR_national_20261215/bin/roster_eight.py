"""Complementary conditional tests on every distinct qualifying central history.
Secondary feasibility evidence only. No change to the issued contract or primary points.
"""
from network import *
from jobs import room,task
import fcntl,traceback
REG=F/'roster_eight'
DEST=W/'cert/roster_eight'
CASES={'gPrimeY':'N','giY2':'N','Y_I':'N','Y_K':'N','gPrimeN':'Y','giN':'Y'}
def registry():
    from ledger import readpoint,lockkey,OUT
    q=W/'checkpoints/r/qualified_implementations.csv'
    with q.open() as f:items=list(csv.DictReader(f))
    assert len({v['portfolio'] for v in items})==8 and len(items)==9
    assert all(max(float(v['plan_gap_pct']),float(v['replay_gap_pct']))<=.1 for v in items)
    REG.mkdir(exist_ok=False)
    for k,side in CASES.items():
        r,=[v for v in items if v['selected']==k]
        m=Core('check_'+r['rule'])
        x,b=readpoint(m,k);assert b is None and m.net is None
        got=lockkey(m,x);assert got['path_sha']==r['portfolio'] and got['lock']==23175
        original=js(OUT/k/'checks.json')
        assert original['pass_check'] and original['path_sha']==got['path_sha']
        assert packed_hash(x)==original['x_digest'] and abs(dot(m.c,x)-original['obj'])<.01
        assert max(verify(m,x,None,True)[0].values())<=1.e-6
        assert side!=r['rule'] and {side,r['rule']}=={'Y','N'}
        file=REG/(k+'.npz');np.savez_compressed(file,x=x)
        dump(REG/(k+'.json'),dict(reference=k,target='check_'+side,initial=m.tag,original=m.sha,
          digest=packed_hash(x),roster_register=sha(q),vector=sha(file),source_hash=sha(OUT/k/'checks.json'),**got))
        print(k,m.tag,'to',side,got['path_sha'][:9],flush=True)
        del m,x;gc.collect()
def build(k):
    f=REG/(k+'.json');r=js(f);file=REG/(k+'.npz')
    assert r['vector']==sha(file) and r['reference']==k and r['target']=='check_'+CASES[k]
    m=Core(r['initial']);a=Core(r['target']);x=np.load(file)['x']
    assert r['original']==m.sha and r['digest']==packed_hash(x)
    assert {m.tag,a.tag}=={'check_Y','check_N'} and not a.net and not m.net
    assert max(verify(m,x,None,True)[0].values())<=1.e-6
    assert m.meta['parent_sha']==a.meta['parent_sha']==js(B/'contract.json')['s1_result_sha256']
    cy=js(F/'check_Y/contract.json');cn=js(F/'check_N/contract.json')
    assert {**cn,'mode':'annual'}==cy and cn['mode']=='per_clinker'
    assert len(m.c)==len(a.c) and set(m.names)==set(a.names)
    copied=np.array([x[m.byname[n]] for n in a.names])
    sig=a.locked(copied)
    assert sig['path_sha']==r['path_sha']==m.locked(x)['path_sha'] and sig['lock']==23175
    warm=None
    if CASES[k]=='Y':
        assert max(verify(a,copied,None,True)[0].values())<=1.e-6 and abs(dot(m.c,x)-dot(a.c,copied))<.01
        warm=copied
    meta=dict(kind='other_rule_eligibility',source=k,matrix=a.tag,original=m.tag,core_sha=a.sha,
              contract=m.meta['parent_sha'],input=sha(f),**sig)
    return a,copied,warm,meta
def accept(a,x,d,s,z):
    assert s['domain']==d and s['status'] in (1,8) and s['solutions']==1 and s['ismip']
    assert s['problem_sha']==digest_problem(a)
    assert np.array_equal(np.rint(z[a.lockid]),np.rint(x[a.lockid]))
    err=verify(a,z,None,True)[0]
    assert max(err.values())<=1.e-6 and abs(dot(a.c,z)-s['ub'])<.01 and 0.<s['lb']<=s['ub']+.02
    return err
def solve(k,name):
    a,x,w,d=build(k);gc.collect()
    s,z=copt(a,R/name,1070,.000035,w,threads=5,tasks=2,mem=12600,
        extras=dict(HeurLevel=3,LpMethod=2,BarThreads=5,RootCutRounds=2),scope=d)
    if s['status'] not in (1,8) or not s['solutions']:return
    e=accept(a,x,d,s,z)
    dump(R/name/'other_rule.json',dict(original=sha(R/name/'summary.json'),signature=d['path_sha'],residual=e,point=s['inc_sha']))
    print('upper and lower',k,a.tag,s['ub']/1.e5,s['lb']/1.e5,flush=True)
def audit(result):
    from ledger import OUT,Extractor,lockkey
    folder=result.parent;job=folder.name
    dest=DEST/(job+'.json');v=js(result);r=js(folder/'summary.json');d=r['domain'];k=d['source']
    assert v['original']==sha(folder/'summary.json') and v['point']==sha(folder/'inc.npz')==r['inc_sha']
    if dest.exists():assert js(dest)['raw']==sha(result);return
    source=js(REG/(k+'.json'));assert source['source_hash']==sha(OUT/k/'checks.json')
    assert source['roster_register']==sha(W/'checkpoints/r/qualified_implementations.csv')
    a,x,w,info=build(k);z=np.load(folder/'inc.npz')['x']
    resid=accept(a,x,info,r,z)
    assert lockkey(a,z)['path_sha']==d['path_sha']==v['signature']
    arr=Extractor(a).arr(z)
    c=js(F/a.tag/'contract.json');worst=0.;mass=0.
    for t in range(1,8):
        year=str(2025+5*t)
        amount=1000.*a.meta['cement_demand_Mt'][year]*a.meta['clinker_ratio'][year]
        assert abs(arr['q'][t].sum()-amount)<.00001
        for f0,p in [('bio','af_bio'),('wst','wst')]:
            goal=c['annual_target_ktce'][year][f0]
            mass=max(mass,abs(float(arr[p][t].sum())-goal))
            if CASES[k]=='N':worst=max(worst,abs(arr[p][t]-arr['q'][t]*(goal/amount)).max())
    assert mass<.00001 and worst<.000002
    DEST.mkdir(exist_ok=True,parents=True)
    dump(dest,dict(raw=sha(result),job=job,matrix=a.tag,key=k,asset=info['path_sha'],contract=d['contract'],
          problem=digest_problem(a),residual=max(resid.values()),lower=r['lb']/1.e5,upper=dot(a.c,z)/1.e5,
          max_annual_error=mass,max_line_error=worst if CASES[k]=='N' else None))
    print(k,CASES[k],'verified',dot(a.c,z)/1.e5,flush=True)
def batch(names):
    end=time.monotonic()+6.*3600
    for k in names:
        assert k in CASES
        while not room(62) or os.getloadavg()[0]>20.:
            if time.monotonic()>end or (W/'STOP').exists():return
            time.sleep(57)
        if (W/'STOP').exists() or time.monotonic()>end:return
        out='otherRule_'+k
        task(out,f'bin/roster_eight.py solve {k} {out}',1440,'crossRoster')
if __name__=='__main__':
    if sys.argv[1]=='registry':registry()
    elif sys.argv[1]=='solve':solve(*sys.argv[2:])
    elif sys.argv[1]=='batch':batch(sys.argv[2:] or list(CASES))
    elif sys.argv[1]=='pre':
        for k in CASES:
            a,x,w,d=build(k);print(k,a.tag,d['path_sha'][:9],w is not None,flush=True)
            del a,x,w;gc.collect()
    elif sys.argv[1]=='check':
        for r in sorted(R.glob('otherRule_*/other_rule.json')):
            with (W/'work/mac_audit.lock').open('a') as h:
                fcntl.flock(h,fcntl.LOCK_EX);audit(r);gc.collect()
