"""Cross-check timing of a negative sectoral emissions balance and the maximum
compatible with actual resources. All weights and balances use physical national totals."""
from credit_window import *
from panel import Evidence,information,output,cal
import pandas as pd
import traceback
folder0=W/'cert'/'negative_part'
def source_data(key):
    p=information(key)
    a=cal(key).set_index('year')
    v=a.loc[2030:].copy()
    assert np.all(v.w.to_numpy()==WEIGHTS) and abs(a.loc[2025].credit)<1.e-8
    # Deducted pure biomass credit can offset residual accounted CO2 and utilities.
    left=v.co2_total-v.captured+v.fossil_eor*(1.-js((F/'s1_ordered' if p['matrix']=='B' else F/p['matrix'])/'meta.json')['eor_retention'])+v.utility
    neg=(-v.accounted).clip(lower=0.);pos=v.accounted.clip(lower=0.)
    assert left.min()>=-1.e-6 and max(abs(left-v.credit-v.accounted))<.00001
    assert max(abs(pos-neg-v.accounted))<.00001 and max(neg-v.credit)<.00001
    assert max(abs(v.credit-neg-np.minimum(left,v.credit)))<.00001
    return v,neg,pos
def check(name):
    out=folder0/(name+'.json');here=R/name;q=js(here/'summary.json');d=q['domain'];key=d['reference']
    v=js(here/'credit_limit.json')
    assert d['kind']=='negative_component' and d==v['domain'] and not q['ismip']
    if q['solver']=='HiGHS':assert q['status']==7 and q['status_message']=='Optimal'
    else:assert q['solver']=='COPT' and q['status']==1
    pi=np.load(here/'pi.npy');assert q['pi_sha']==v['pi_sha']==sha(here/'pi.npy') and q['problem_sha']==v['model']
    s,neg,pos=source_data(key)
    assert np.max(abs(s.accounted.values*1.e3-d['annual']))<1.e-5 and abs(float(neg@s.w)-d['observed'])<1.e-5
    h=information(key);assert h['core_sha']==d['core_sha'] and h['matrix']==d['matrix'] and abs(h['obj']-d['source_value'])<.01
    if d['lock']:assert d['base']['path_sha']==h['path_sha'] and d['lock']==23175
    if out.exists():
        old=js(out);assert old['vector']==q['pi_sha'] and old['original']==q['problem_sha']
        return
    m,w=create(key)
    for k,r in w.items():
        if k in ('annual','observed'):continue
        if k=='base':
            for field,y in r.items():
                if field not in ('observed','value_in_input'):assert d[k][field]==y,(k,field)
        else:assert r==d[k],k
    h0=digest_problem(m);maximum=0.
    if h0!=q['problem_sha']:
        assert key=='shadowClean'
        mirror=js(W/'cert'/'coefficient_replay'/'LPdistance.json')
        assert mirror['verified']
        z=R/('haul_'+d['base']['base']['net_sha']+'_open')
        assert sha(z/'supports.npz')==mirror['support']
        rhs=np.load(z/'supports.npz')['rhs'];end=js(R/'LPdistance'/'summary.json')['rows']
        idx=np.flatnonzero((m.up[:end]>0.)&np.isfinite(m.up[:end]))[-len(rhs):]
        original=m.up[idx].copy();maximum=float(max(abs(original-rhs)))
        assert maximum<1.e-7 and max(abs(original-rhs)/(1.+abs(rhs)))<1.e-12
        m.up[idx]=rhs;assert digest_problem(m)==q['problem_sha']
        m.up[idx]=original;assert digest_problem(m)==h0
    index=d['cost_row'];assert m.up[index]==d['cost_bound']/1024. and pi[index]<=0.
    data=[]
    for bp in [0,5,10,25]:
        cutoff=int(((Decimal(str(d['source_value']))+1000)/(1-Decimal(bp)/10000)).to_integral_value(rounding=ROUND_CEILING))
        assert cutoff>=d['source_value']/(1.-bp/10000.)
        if bp==10:assert cutoff==d['cost_bound']
        m.up[index]=cutoff/1024.;c=evaluate(m,pi)
        adopted=c['lower']
        if bp==10:
            assert abs(c['cert']-v['cert'])<2.
            adopted=min(adopted,v['lower'])
        floor=max(0.,adopted/1.e6)
        assert floor<=d['observed']+.001
        data.append(dict(basis_points=bp,min_Mt=floor,ceiling=cutoff/1.e5,**c))
    assert np.all(np.diff([z['min_Mt'] for z in data])<=1.e-6)
    folder0.mkdir(exist_ok=True,parents=True)
    dump(out,dict(job=name,source=key,domain=d,profile=data,vector=q['pi_sha'],original=q['problem_sha'],
                  local=h0,program=sha(__file__),max_difference=maximum))
    print('verified credit timing',key,d['observed'],data[2]['min_Mt'],flush=True)
def review():
    failed=[]
    for f in sorted(R.glob('credits_*/credit_limit.json')):
        with (W/'work/mac_audit.lock').open('a') as guard:
            fcntl.flock(guard,fcntl.LOCK_EX)
            try:check(f.parent.name)
            except Exception:traceback.print_exc();failed.append(f.parent.name)
            gc.collect()
    print('failed',failed,flush=True)
    if failed:raise SystemExit(1)
def report(folder):
    book=Evidence(folder)
    roster=set(pd.read_csv(folder/'summary_by_point.csv').job)
    roster.update(x for x in KEYS if x in book.points.index)
    annual=[];totals=[];profiles=[];contrasts=[]
    for key in sorted(roster):
        q=information(key);d,neg,pos=source_data(key);n=float(d.w@neg);price=d.credit-neg
        annual.extend(dict(point=key,year=k,net=d.at[k,'accounted'],w=d.at[k,'w'],credit=d.at[k,'credit'],
                        against_residual=price.loc[k],negative_part=neg.loc[k],positive_part=pos.loc[k])
                      for k in d.index)
        totals.append(dict(point=key,matrix=q['matrix'],future_credit=d.w@d.credit,against_residual=d.w@price,
                      negative_part=n,positive_part=d.w@pos,direct_account_future=d.w@d.accounted,
                      budget_slack=q['unused_budget_Mt'],held_schedule_above_if_surplus_removed=n-q['unused_budget_Mt'],
                      negative_nodes=int(sum(neg>1.e-6)),first_negative=(int(neg[neg>1.e-6].index.min()) if n>1.e-4 else None)))
    for p in sorted(folder0.glob('*.json')):
        g=js(p);d=g['domain'];h=g['source'];q=information(h)
        assert sha(R/g['job']/'pi.npy')==g['vector'] and q['core_sha']==d['core_sha']
        assert abs(d['source_value']-q['obj'])<.01
        profiles.extend(dict(reference=h,job=g['job'],matrix=d['matrix'],scope='fixed' if d['lock'] else 'free',
                      cost=q['obj']/1.e5,qualified_pct=item['basis_points']/100.,basis_points=item['basis_points'],
                      cost_ceiling=item['ceiling'],candidate=d['observed'],lower=item['min_Mt'],certificate=p.name) for item in g['profile'])
    floors=pd.read_csv(folder/'annual_limits_kt.csv',keep_default_na=False)
    pp=pd.read_csv(folder/'pairs.csv',keep_default_na=False).set_index('series')
    z=pd.DataFrame(totals).set_index('point')
    for key in ['Y','N','YN','NA']:
        a=pp.loc[key];l=floors[floors.series==key].sort_values('year')
        assert len(l)==7 and np.all(l.w.to_numpy()==WEIGHTS)
        upper=math.fsum(l.w*(-l.late).clip(lower=0.))/1000.+.001
        assert max(l.max_lp_check)<.001 and z.at[a.replay,'negative_part']<=upper
        p=z.loc[a.plan];g=z.loc[a.replay]
        dq=p.future_credit-g.future_credit;net=p.negative_part-g.negative_part;local=p.against_residual-g.against_residual
        assert abs(dq-net-local)<.00001
        pv=[row['lower'] for row in profiles if row['basis_points']==10 and row['reference']==a.plan]
        minimum=max(pv) if pv else None
        contrasts.append(dict(series=key,planner=a.plan,physical=a.replay,credit_reduction=dq,reduction_local=local,
              reduction_surplus=net,planned_negative=p.negative_part,observed_negative=g.negative_part,real_ceiling=upper,
              signed_change_min=p.negative_part-upper,near_negative_floor=minimum,
              guaranteed_change=minimum-upper if pv else None))
    for name,data in [('negative_account_years',annual),('negative_account',totals),('negative_contrasts',contrasts),('negative_profiles',profiles)]:
        if data:output(data,folder,name)
    print('annual credit checks',len(annual),'paired',len(contrasts),'bounds',len(profiles))
if __name__=='__main__':
    if sys.argv[1:] and sys.argv[1]=='table':report(Path(sys.argv[2]))
    else:review()
