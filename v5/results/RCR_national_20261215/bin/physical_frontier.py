"""Independent outward dual replay at a grid of objective tolerances.
This test can certify strict inequality between sets only for the same physical model and endpoints.
Profiles use the same fixed policy and original B prices/quantities at all tolerances."""
from matched_hull import *
from real_limit import make as build_real
from ledger import OUT,readpoint
from decimal import Decimal,ROUND_CEILING
import pandas as pd
import fcntl
BASIS=(0,5,10,15,20,25,50)
CERT=W/'cert'/'fuel_profile'
def cap(upper,bp):
    return int(((Decimal(str(upper))+1000)/(1-Decimal(bp)/10000)).to_integral_value(rounding=ROUND_CEILING))
def profile(job,point):
    out=CERT/(job+'_'+point+'.json')
    local=W/'cert'/('bounds_'+job+'.json')
    if not local.exists():
        print('awaiting certificate',job,flush=True);return
    CERT.mkdir(exist_ok=True,parents=True)
    if out.exists():return
    check=js(local)
    src=R/job;s=js(src/'summary.json');d=s['domain']
    assert s['status']==1 and not s['ismip'] and d==js(src/'certificate.json')['domain']
    h=sha(src/'pi.npy');assert h==s['pi_sha']==check['source_pi_sha']
    true=d['kind']=='free_near_minimum_fuel'
    tag='B' if true else d['matrix']
    key=js(OUT/point/'checks.json')
    assert key['pass_check'] and key['matrix']==tag
    a=Core(tag)
    assert a.sha==key['core_sha']
    x,v=readpoint(a,point)
    assert max(verify(a,x,v,True)[0].values())<=1.e-6
    upper=key['obj']
    assert abs(dot(x,a.c)-upper)<.01
    if true:
        assert js(W/'cert'/('unpartitioned_'+point+'.json'))['passed']
        m,t=build_real(d['eps'],d['reference'],'split_real_flows' in d['base'],
                      tuple(o['source'] for o in d['base'].get('grouped_supports',[])))
        assert t['base']==d['base'] and t['cutoff']==d['cutoff']
        i=len(m.up)-1;end=None
    elif d['kind']=='tight_planner_set':
        m,t=assemble(d['planner'],d['target'],d['reference'])
        i=t['cap_row'];end=t['original_rows']
        assert digest_problem(m)==check['model']
    else:
        assert d['kind']=='universal_physical'
        m,t=create(d['planner'],d['target'])
        ix=np.flatnonzero(m.up==d['limit']/1024.)
        ids=[j for j in ix if np.array_equal(m.A[j,:len(a.c)].toarray()[0]*1024.,a.c)]
        assert len(ids)==1
        i=ids[0];end=len(m.up)
        assert digest_problem(m)==check['local_fingerprint']
    assert (true or d['target']=='heat') and np.array_equal(m.A[i,:len(a.c)].toarray()[0]*1024.,a.c)
    assert np.isneginf(m.lo[i])
    start=m.up[i];digest=digest_problem(m)
    pi=np.load(src/'pi.npy');assert pi[i]<0.
    # Widen the national mass implication on the physically relaxed side, using
    # the same safe convention as the original bound. Original G retains its exact rows.
    if not true:
        residue=national_clinker_error()
        assert max(residue.values())<.00001
        for j in range(end-7,end):
            assert m.lo[j]==m.up[j]
            if pi[j]<0.:m.lo[j]=-np.inf;m.up[j]+=.001
            else:m.up[j]=np.inf;m.lo[j]-=.001
    results=[];before=None
    for bp in BASIS:
        limit=cap(upper,bp)
        m.up[i]=limit/1024.;z=evaluate(m,pi)
        assert z['lower']==math.floor(z['cert'])-1000.
        if before is not None:assert z['lower']<=before+1.
        before=z['lower']
        answer=z['lower']*(1. if true else -1.)/d['scale']/1000.
        results.append(dict(basis_points=bp,limit=limit,amount=answer,**z))
        print('test',job,point,bp,answer,flush=True)
    dump(out,dict(reference=point,job=job,matrix=tag,quantity='lower' if true else 'upper',
                  upper=upper,sha=key['x_digest'],cap_row=int(i),start=start*1024,dual=h,coefficient=float(pi[i])/1024.,
                  assembly=digest,points=results,source=sha(__file__)))
def report(folder):
    from ledger import output
    data=[]
    for p in sorted(CERT.glob('*.json')):
        c=js(p);h=js(OUT/c['reference']/'checks.json')
        assert c['dual']==sha(R/c['job']/'pi.npy') and c['sha']==h['x_digest'] and h['pass_check']
        assert tuple(r['basis_points'] for r in c['points'])==BASIS
        for r in c['points']:
            assert r['limit']==cap(h['obj'],r['basis_points'])
            assert r['lower']==math.floor(r['cert'])-1000.
            data.append(dict(problem=c['matrix'],role=c['quantity'],reference=c['reference'],job=c['job'],
                         tolerance_pct=r['basis_points']/100.,basis_points=r['basis_points'],verified_cost=h['obj']/1.e5,
                         cap=r['limit']/1.e5,AF_Mtce=r['amount'],certificate=p.name))
    if not data:return
    frame=pd.DataFrame(data);out=[]
    output(frame,folder,'fuel_bound_sources')
    for bp,g in frame.groupby('basis_points'):
        true=g[g.problem=='B']
        if true.empty:continue
        t=true.loc[true.AF_Mtce.idxmax()]
        for rule in ('Y','N'):
            f=g[g.problem=='check_'+rule]
            if f.empty:continue
            z=f.loc[f.AF_Mtce.idxmin()]
            amount=t.AF_Mtce-z.AF_Mtce
            out.append(dict(rule=rule,basis_points=bp,tolerance_pct=bp/100.,
                 min_G_free=t.AF_Mtce,max_G_after_planner=z.AF_Mtce,signed_lower=amount,guarantee=bool(amount>.0001),
                 real_certificate=t.certificate,planning_certificate=z.certificate,
                 real_cap=t.cap,planning_cap=z.cap))
    if out:
        output(out,folder,'free_heat_separation')
        print(pd.DataFrame(out)[['rule','tolerance_pct','min_G_free','max_G_after_planner','signed_lower']].round(3).to_string(index=False))
if __name__=='__main__':
    if sys.argv[1]=='table':report(Path(sys.argv[2]))
    else:
        for item in sys.argv[1:]:
            with (W/'work/mac_audit.lock').open('a') as f:
                fcntl.flock(f,fcntl.LOCK_EX);profile(*item.split(':'));gc.collect()
