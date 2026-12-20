"""Audit post-hoc delivery tie breaking on the Mac against all original constraints,
the actual cell network and authorized cost caps. The economic comparisons remain unchanged."""
from assignment_floor import *
from assignment_target import alternative
from ledger import readpoint,lockkey,OUT,output
from physics import maxflow
import fcntl,pandas as pd,traceback
directory=W/'delivery_limits'/'assignment'
def identity(p,seed,q):
    x,_=readpoint(p,seed)
    assert q['name']==seed and q['core']==p.sha and q['x_digest']==packed_hash(x)
    assert q['asset']==lockkey(p,x)['path_sha'] and abs(q['cost']-dot(x,p.c))<.01
    z=js(OUT/seed/'checks.json')
    assert z['pass_check'] and z['matrix']==q['matrix'] and q['x_digest']==z['x_digest']
    return x
def verify_info(job):
    hint=R/job;summary=js(hint/'summary.json');s=summary['domain']
    if summary['solver']=='HiGHS':assert summary['status']==7 and summary['status_message']=='Optimal'
    else:assert summary['solver']=='COPT' and summary['status']==1
    assert not summary['ismip'] and s['kind']=='delivery_alternative'
    seed=s['seed'];mode=s['case'];q=s['proposal']
    temp=directory/job;temp.mkdir(exist_ok=True,parents=True)
    dest=temp/'checked.json'
    flag=mode in ('outer','floor')
    proof=hint/('delivery_bound.json' if flag else 'delivery_witness.json')
    if dest.exists():
        prev=js(dest)
        assert prev['record']==sha(hint/'summary.json') and prev['origin']==sha(proof) and prev['checked']
        return
    artifact=js(proof);assert s==artifact['domain']
    if mode=='threshold':p,m,test=alternative(seed)
    elif mode=='floor':p,m,test=construct(seed)
    else:p,m,test=build(seed,mode)
    assert test==s and digest_problem(m)==summary['problem_sha']
    x=identity(p,seed,q)
    v=dict(checked=True,record=sha(hint/'summary.json'),origin=sha(proof),kind=mode,asset=q['asset'],plan=seed,
           source=q['series'],core=p.sha,matrix=summary['problem_sha'],job=job,cost_limit=s['fee']/1.e5 if 'fee' in s else None,
           prior_cost=q['cost']/1.e5,script=sha(__file__))
    if flag:
        h=sha(hint/'pi.npy');pi=np.load(hint/'pi.npy')
        assert h==summary['pi_sha']==artifact['pi_sha'] and artifact['model']==summary['problem_sha']
        fee=s['fee_row'];assert pi[fee]<=0.
        assert np.array_equal(m.A[fee,:len(p.c)].toarray()[0]*1024.,p.c)
        assert m.A[fee,len(p.c):].nnz==0 and m.up[fee]*1024==s['fee'] and np.isneginf(m.lo[fee])
        checks=[]
        for bp in [0,5,10,25]:
            cap=int(((Decimal(str(q['cost']))+1000)/(1-Decimal(bp)/Decimal(10000))).to_integral_value(rounding=ROUND_CEILING))
            m.up[fee]=cap/1024.
            z=evaluate(m,pi);lb=z['lower']
            if bp==10:
                assert abs(artifact['cert']-z['cert'])<2. and s['fee']==cap
                lb=min(lb,artifact['lower'])
            value=lb*(1. if mode=='floor' else -1.)/1.e6
            checks.append(dict(basis=bp,ceiling=cap/1.e5,heat=value,conservative=lb,**z))
        v.update(dual_sha=h,points=checks,level=checks[2]['heat'])
    else:
        assert artifact['solution']==summary['inc_sha']==sha(hint/'inc.npz')
        z=np.load(hint/'inc.npz')['x'];trial=z[:len(p.c)]
        assert max(m.check(z).values())<=2.e-6 and max(verify(p,trial,None,True)[0].values())<=1.e-6
        assert artifact['planner_vector']==packed_hash(trial) and s['locked_all_integer']
        assert np.array_equal(np.rint(x[p.int]),np.rint(trial[p.int]))
        assert q['asset']==lockkey(p,trial)['path_sha']
        cost=dot(p.c,trial)
        assert abs(cost-artifact['cost'])<.01
        if mode=='threshold':
            assert abs(dot(m.c,z)-cost)<.01 and artifact['delivered']*1000.+.0001>=s['target_ktce']
            peer=js(directory/s['neutral_bound']/'checked.json')
            assert peer['asset']==s['path_sha'] and peer['checked'] and peer['kind']=='outer'
            v.update(target=s['target_ktce']/1000.,N_upper=peer['level'])
        else:
            assert cost<=s['fee']+.01
            assert abs(dot(m.c,z)+artifact['delivered']*1.e6)<.05
        if mode=='cost':assert cost<q['cost']
        if mode=='matched':assert cost<=q['cost']+.01
        if mode=='nation':assert (1.-q['global_lower']/cost)*100.<.1
        if mode=='fixed':assert (1.-q['conditional_lower']/cost)*100.<.1
        # Independent uncompressed real cells. Do not reuse or assume the solver flow.
        rows=[];a=Core('B');assert sha(a.net)==s['true_haul']
        for g in blocks(a):
            ids=[p.byname[f'af_bio({i}_{g.t})'] for i in g.kilns]
            f=trial[ids]
            if g.fuel=='wst':
                f=trial[[p.byname[f'af_supply({i}_{g.t})'] for i in g.kilns]]-f
            else:assert g.fuel=='bio'
            assert f.min(initial=0.)>=-1.e-6
            maxamt,e=maxflow(g.cell,g.kiln,g.capacity,np.maximum(f,0.))
            assert maxamt<=sum(f)+.0001 and e<2.e-5
            rows.append(dict(year=2025+g.t*5,fuel=g.fuel,province=g.p,weight=2.5 if g.t==7 else 5.,
                         demand_ktce=float(sum(f)),delivered_ktce=maxamt,error=e))
        assert len(rows)==420
        panel=pd.DataFrame(rows);output(panel,temp,'replay')
        volume=panel.weight@panel.demand_ktce/1000.;actual=panel.weight@panel.delivered_ktce/1000.
        if mode=='threshold':
            assert actual+.000001>=artifact['delivered'] and actual>v['N_upper'] and actual+.000001>=v['target']
        else:assert abs(actual-artifact['delivered'])<.001
        assert volume>=actual
        v.update(level=actual,plan_cost=cost/1.e5,expenditure_target=q['cost']/1.e5,
             revised_conditional_gap=100.*(1-q['conditional_lower']/cost),revised_national_gap=100.*(1-q['global_lower']/cost),
             recovered=sha(temp/'replay.csv'),vector=artifact['planner_vector'],solver_delivery=artifact['delivered'],
             original_networks=len(rows),volume=volume,error=max(panel.error))
    dump(dest,v);print('verified dispatch',job,v['level'],flush=True)
def runlist():
    todo=[f.parent.name for f in sorted(R.glob('deliver_*/delivery_*.json'))]
    failed=[]
    for job in todo:
        with (W/'work/mac_audit.lock').open('a') as h:
            fcntl.flock(h,fcntl.LOCK_EX)
            try:verify_info(job)
            except Exception:traceback.print_exc();failed.append(job)
            gc.collect()
    print('replayed',len(todo),'failed',failed,flush=True)
    if failed:raise SystemExit(1)
def report(folder):
    from panel import Evidence
    book=Evidence(folder);records=[];frontier=[];check=[]
    original=pd.read_csv(folder/'allocation.csv',keep_default_na=False).set_index('series')
    for f in sorted(directory.glob('*/checked.json')):
        z=js(f);source=R/z['job'];s=js(source/'summary.json');d=s['domain'];ref=d['proposal']
        assert z['record']==sha(source/'summary.json') and z['checked'] and z['asset']==ref['asset']
        assert ref['matrix']==book.points.loc[z['plan']].matrix and ref['asset']==book.points.loc[z['plan']].path_sha
        tag=ref['matrix'];old=original.loc[z['source']]
        for name,typ in [('global','free'),('conditional','fixed')]:
            line=book.bounds.loc[book.bounds.source==ref[name+'_source']].iloc[0]
            assert line.scope==typ and line.matrix==tag
            if typ=='fixed':assert line.through==7 and line.path_sha==ref['asset']
            assert abs(line.lower_kCNY-ref[name+'_lower'])<.01
        assert ref['cost']/1.e5>=book.expense(tag,z['plan']).U-.00001
        if 'points' in z:
            for k in z['points']:
                frontier.append(dict(assignment=z['plan'],path=z['plan'][-1],rule=z['plan'][0],series=z['source'],
                     asset=z['asset'],kind=z['kind'],tolerance_pct=k['basis']/100.,basis_points=k['basis'],
                     cost_max=k['ceiling'],bound=k['heat'],original_max=old.delivered_Max_Mtce,
                     job=z['job'],digest=sha(f)))
        else:
            assert sha(f.parent/'replay.csv')==z['recovered'] and z['original_networks']==420
            assert abs(z['volume']-old.planned_Mtce)<1.e-5
            records.append(dict(assignment=z['plan'],path=z['plan'][-1],rule=z['plan'][0],series=z['source'],
                 asset=z['asset'],case=z['kind'],primary_cost=z['prior_cost'],trial_cost=z['plan_cost'],
                 gap_conditional_pct=z['revised_conditional_gap'],gap_national_pct=z['revised_national_gap'],
                 required=z['volume'],primary_deliverable=old.delivered_Max_Mtce,trial_deliverable=z['level'],
                 gain=z['level']-old.delivered_Max_Mtce,unfilled_pct=100.*(1-z['level']/z['volume']),
                 networks=z['original_networks'],max_error=z['error'],source=z['job'],digest=sha(f),
                 price_change_100M=z['plan_cost']-z['prior_cost'],target=z.get('target'),N_upper=z.get('N_upper')))
    if records:output(records,folder,'assignment_witnesses')
    if frontier:
        t=pd.DataFrame(frontier);output(t,folder,'assignment_limits')
        for (p,bp),v in t.groupby(['path','basis_points']):
            y=v.query("rule=='Y' and kind=='outer'")
            n=v.query("rule=='N' and kind=='floor'")
            nmax=v.query("rule=='N' and kind=='outer'")
            if y.empty or n.empty or nmax.empty:continue
            yhi=y.bound.min();nlo=n.bound.max();nhi=nmax.bound.min()
            assert nlo<=nhi+.00001
            check.append(dict(path=p,basis_points=bp,tolerance_pct=bp/100.,Y_upper=yhi,N_lower=nlo,N_upper=nhi,
                     signed_minimum_N_minus_Y=nlo-yhi,strictly_better_N=nlo-yhi>.0001))
        if check:output(check,folder,'assignment_order')
    print('plan witnesses',len(records),'bounds',len(frontier),'separation',len(check))
if __name__=='__main__':
    if sys.argv[1:] and sys.argv[1]=='table':report(Path(sys.argv[2]))
    else:runlist()
