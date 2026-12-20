"""Independent quantity and treatment-rate identities and matched costs on the original assets.
Cumulative CO2 is in Mt. All finite cost differences are in CNY 100 million."""
from panel import *
from treatment_allocation import prepare,MODES
import traceback,fcntl
RECEIPTS=W/'cert'/'treatment'
COEFF={'bio':.9*3.223836,'rdf':.9*1.3302}
TITLES={'bio':('af_bio','treated_bio','bio_captured'),'rdf':('wst','treated_rdf','rdf_captured')}
def check(job):
    d=R/job;q=js(d/'summary.json');s=q['domain']
    f=RECEIPTS/(job+'.json');stored=js(d/'allocation.json')
    assert q['solver']=='COPT' and q['status'] in (1,8) and q['ismip']
    assert s['kind']=='treatment_placement' and s['lock']==23175 and s['through']==7
    assert stored['hash']==q['problem_sha'] and stored['result']==sha(d/'summary.json')
    if f.exists():
        z=js(f);assert z['result']==stored['result'] and z['probe']==sha(d/'allocation.json')
        return
    owner=s['owner'];mode=s['allocation'];p,m,baseline,H,z=prepare(owner,mode)
    assert z==s and s['path_sha']==information(owner)['path_sha']
    assert digest_problem(m)==q['problem_sha']
    assert m.A.shape==(q['rows'],q['cols']) and int(m.int.sum())==q['binaries']
    assert s['core_sha']==information('Y_'+owner)['core_sha']
    assert s['added']==(14 if mode=='both' else 7)
    assert not (m.A[:len(p.lo)]-p.A).nnz and np.array_equal(m.c,p.c)
    q0=information('N_'+owner);assert q0['path_sha']==s['path_sha'] and abs(q0['obj']-dot(p.c,baseline))<.01
    candidates={'uniform':q0['obj']};answer=baseline
    if 'point' in stored['candidates']:
        assert sha(d/'inc.npz')==q['inc_sha']
        x=np.load(d/'inc.npz')['x']
        assert max(m.check(x).values())<=1.e-6 and max(verify(p,x,None,True)[0].values())<=1.e-6
        assert p.locked(x)['path_sha']==q0['path_sha']
        assert abs(dot(p.c,x)-q['ub'])<.01
        assert np.max(abs((H@x)[s['rows']]))<1.e-6
        candidates['point']=dot(p.c,x)
        if candidates['point']<candidates['uniform']:answer=x
    assert 0<q['lb']<=min(candidates.values())+.01 and abs(min(candidates.values())-stored['feasible'])<.01
    w=np.array([5.]*6+[2.5]);term=(H@answer).reshape(2,7)
    report=dict(job=job,asset=s['path_sha'],owner=owner,mode=mode,added=s['added'],matrix=q['problem_sha'],
                probe=sha(d/'allocation.json'),result=stored['result'],source=min(candidates,key=candidates.get),
                lower=cny(q['lb']),upper=cny(min(candidates.values())),max_error=max(m.check(answer).values()),
                alignment_bio_Mt=COEFF['bio']*(term[0]@w)/1.e3,alignment_rdf_Mt=COEFF['rdf']*(term[1]@w)/1.e3)
    RECEIPTS.mkdir(exist_ok=True,parents=True);dump(f,report)
    print('verified treatment criterion',job,report['lower'],report['upper'],report['source'],flush=True)
def review():
    failed=[]
    for p in sorted(R.glob('align_*/allocation.json')):
        with (W/'work/mac_audit.lock').open('a') as h:
            fcntl.flock(h,fcntl.LOCK_EX)
            try:check(p.parent.name)
            except Exception:traceback.print_exc();failed.append(p.parent.name)
            gc.collect()
    print('issues',failed,flush=True)
    if failed:raise SystemExit(1)
def calendar(job):
    d=cal(job).set_index('year').loc[2030:]
    assert np.all(d.q>0.) and d.index.to_list()==list(range(2030,2061,5))
    terms=[]
    for fuel,(name,mixed,observed) in TITLES.items():
        gamma=COEFF[fuel];kept=d.treated_clinker/d.q
        raw=gamma*d[name]*kept;rel=gamma*(d[mixed]-d[name]*kept)
        assert np.max(abs(raw+rel-d[observed]))<1.e-6
        for i,v in d.iterrows():
            terms.append(dict(point=job,year=i,fuel=fuel,future_weight=v.w,clinker_Mt=v.q,
                AF_Mtce=v[name],treated_Mtce=v[mixed],mean_treatment_share=kept.loc[i],
                proportional_capture_Mt=raw.loc[i],alignment_Mt=rel.loc[i],gross_biogenic_capture_Mt=v[observed],
                eligible_credit_Mt=v.credit if fuel=='bio' else 0.,uncredited_Mt=v[observed]-(v.credit if fuel=='bio' else 0.)))
    return terms
def linecheck(key,annual):
    s=pd.read_csv(OUT/key/'lines.csv.gz',usecols=['plant_id','year','af_bio','wst','q','treated_clinker','treated_bio','treated_rdf'])
    s=s[s.year>2025].copy()
    a=annual[annual.point==key].set_index(['fuel','year'])
    checks=[]
    for y,group in s.groupby('year'):
        status=group.q>1.e-7
        active=group.loc[status]
        treated=active.treated_clinker/active.q
        assert treated.min()>-1.e-5 and treated.max()<1.+1.e-5
        for f,(field,processed,_obs) in TITLES.items():
            r=a.loc[(f,y)]
            share=active[field]/active.q;avg=active[field].sum()/active.q.sum()
            aligned=(share-avg)*(treated-active.treated_clinker.sum()/active.q.sum())
            measure=math.fsum(aligned*active.q)*COEFF[f]/1.e3
            homogeneous=max(abs(active[field]*treated-active[processed]))
            delta=abs(measure-r.alignment_Mt)
            assert delta<1.e-5 and homogeneous<=5.e-5 and abs(group[field].sum()/1.e3-r.AF_Mtce)<1.e-6
            checks.append(dict(point=key,year=int(y),fuel=f,covariance_contribution_Mt=measure,
                         sum_identity_Mt=r.alignment_Mt,difference=delta,mixing_difference=homogeneous,active=int(sum(status))))
    return checks
def split(annual,first,second,label,kind):
    x=annual[annual.point==first].sort_values(['fuel','year']).reset_index(drop=True)
    y=annual[annual.point==second].sort_values(['fuel','year']).reset_index(drop=True)
    assert np.all(x.fuel==y.fuel) and np.all(x.year==y.year) and np.array_equal(x.future_weight,y.future_weight)
    out=[]
    for f in COEFF:
        a,b=x[x.fuel==f],y[y.fuel==f];w=a.future_weight
        change=COEFF[f]*.5*float(w@((a.AF_Mtce-b.AF_Mtce)*(a.mean_treatment_share+b.mean_treatment_share)))
        use=COEFF[f]*.5*float(w@((a.AF_Mtce+b.AF_Mtce)*(a.mean_treatment_share-b.mean_treatment_share)))
        alignment=float(w@(a.alignment_Mt-b.alignment_Mt))
        eligibility=-float(w@(a.uncredited_Mt-b.uncredited_Mt))
        total=float(w@(a.eligible_credit_Mt-b.eligible_credit_Mt))
        gross=float(w@(a.gross_biogenic_capture_Mt-b.gross_biogenic_capture_Mt))
        assert abs(eligibility+gross-total)<.00001 and abs(change+use+alignment-gross)<.00001
        out.append(dict(series=label,contrast=kind,first=first,second=second,fuel=f,quantity=change,
               mean_treatment=use,alignment=alignment,uncredited_adjustment=eligibility,
               physical_biogenic_difference=gross,eligible_credit_difference=total))
    return out
def comparisons(folder):
    raw=[];costs=[];effects=[];paths=Evidence(folder)
    for file in sorted(RECEIPTS.glob('*.json')):
        q=js(file);assert q['result']==sha(R/q['job']/'summary.json')
        assert information(q['owner'])['path_sha']==q['asset']
        raw.append(q)
    if raw:output(raw,folder,'treatment_trials')
    for owner in ('A','N'):
        p=paths.expense('check_Y','Y_'+owner);z=paths.expense('check_N','N_'+owner)
        intervals={'Y':(p.L,p.U),'N':(z.L,z.U)}
        # Additional fixed-Y runs tighten only these conditional cost comparisons.
        # Keep the original schedules for the delivery and carbon ledgers.
        checks=[js(file) for file in sorted((W/'cert'/'treatment_sign').glob('*.json'))]
        checks=[v for v in checks if v['owner']==owner]
        for aux in checks:
            assert aux['source']==sha(R/aux['job']/'sign_test.json') and aux['asset']==information(owner)['path_sha']
            if aux['mode']=='pool':
                a0,a1=intervals['Y']
                intervals['Y']=(max(a0,aux['lower']),min(a1,aux['upper']))
        for f in MODES:
            valid=[v for v in raw if v['mode']==f and v['owner']==owner]
            if valid:intervals[f]=(max(v['lower'] for v in valid),min(v['upper'] for v in valid))
        if len(intervals)!=5:continue
        # Annual RDF neutrality implies cumulative nonnegative association.
        for aux in checks:
            if aux['mode']=='nonnegative':
                low0,high0=intervals['rdf']
                intervals['rdf']=(max(low0,aux['lower']),high0)
        before={n:[] for n in intervals}
        before.update(bio=['Y'],rdf=['Y'],both=['Y','bio','rdf'],N=['Y','bio','rdf','both'])
        fixed={}
        for current in ('Y','bio','rdf','both','N'):
            low,high=intervals[current]
            l=max([low]+[intervals[k][0] for k in before[current]])
            u=min([high]+[intervals[k][1] for k in before if current in before[k]])
            assert l<=u+1.e-5,(owner,current,l,u)
            fixed[current]=(l,u)
            costs.append(dict(owner=owner,mode=current,asset=information(owner)['path_sha'],underlying_lower=low,
                       underlying_upper=high,L=l,U=u,gap_pct=100.*(1.-l/u)))
        changes={}
        for k1,k2 in [('Y','N'),('Y','bio'),('Y','rdf'),('bio','both'),('rdf','both'),('Y','both'),('both','N')]:
            low=max(0.,fixed[k2][0]-fixed[k1][1]);high=fixed[k2][1]-fixed[k1][0]
            assert high>=low-1.e-5
            changes[k1,k2]=(low,high)
            effects.append(dict(owner=owner,first=k1,second=k2,L=low,U=high))
        for f,other in [('bio','rdf'),('rdf','bio')]:
            l,u=(np.array(changes['Y',f])+np.array(changes[other,'both']))/2.
            effects.append(dict(owner=owner,first='two orders',second=f,L=l,U=u))
        l0,u0=fixed['Y'];ln,un=fixed['N'];la,ua=fixed['both']
        assert ln>u0
        ell=max(0.,(la-u0)/(un-u0));upper=min(1.,(ua-l0)/(ln-l0))
        assert ell<=upper+1.e-5
        effects.append(dict(owner=owner,first='share of Y-to-N',second='both',L=100*ell,U=100*upper))
    if costs:output(costs,folder,'treatment_costs')
    if effects:output(effects,folder,'treatment_effects')
    print('treatment tests',len(raw),'nested cells',len(costs))
def report(folder):
    pairs=pd.read_csv(folder/'pairs.csv',keep_default_na=False)
    basket=set()
    for k in ('anchor','upper_source','plan','replay','ref_self_Usource'):basket.update(pairs[k])
    annual=pd.DataFrame([x for p in sorted(basket) for x in calendar(p)])
    assert not annual.duplicated(['point','year','fuel']).any() and len(annual)==14*len(basket)
    output(annual,folder,'treatment_by_year')
    subset=['Y_A','Y_N','N_A','N_N','A','B','N','selfB','C','seedCenter','adjacentClean']
    subset.extend(pairs.query("series=='Y'").upper_source.to_list())
    for v in pairs.itertuples():
        if v.planner=='check_N' or v.planner.startswith('uniform_add_') or v.planner.startswith('alt_') and v.planner.endswith('_N'):
            assert max(abs(annual[annual.point==v.plan].alignment_Mt))<1.e-5
            subset.append(v.plan)
    check=[v for k in sorted(set(subset)&basket) for v in linecheck(k,annual)]
    output(check,folder,'treatment_line_check')
    values=[]
    for k in sorted(basket):
        for f in COEFF:
            frame=annual[(annual.point==k)&(annual.fuel==f)];w=frame.future_weight
            row=dict(point=k,fuel=f)
            for col in ('AF_Mtce','proportional_capture_Mt','alignment_Mt','gross_biogenic_capture_Mt','eligible_credit_Mt','uncredited_Mt'):
                row[col]=w@frame[col]
            values.append(row)
    output(values,folder,'treatment_components')
    among=[];lookup=pd.DataFrame(values).set_index(['point','fuel'])
    for file in sorted((W/'cert'/'treatment_profiles').glob('*.json')):
        h=js(file);q=h['domain'];key=q['reference'];row=lookup.loc[key,q['fuel']]
        assert abs(row.alignment_Mt-q['before'])<1.e-5
        assert h['source']==sha(R/h['job']/'price_profile.json')
        for v in h['points']:
            assert q['sign']*(v['released']-q['before'])<.001
            among.append(dict(reference=key,area='fixed' if q['lock'] else 'free',fuel=q['fuel'],side=q['sense'],
                  tolerance_pct=v['bp']/100.,basis_points=v['bp'],cap=v['cost_cap'],bound=v['released'],
                  selected=q['before'],job=h['job'],receipt=sha(file)))
    if among:output(among,folder,'treatment_profiles')
    changes=[]
    for v in pairs.itertuples():
        for name,first,second in [('plan minus replay',v.plan,v.replay),('reference implementation minus chosen',v.ref_self_Usource,v.replay)]:
            changes.extend(split(annual,first,second,v.series,name))
    for k in ('A','N'):changes.extend(split(annual,'Y_'+k,'N_'+k,k,'pool minus uniform'))
    output(changes,folder,'treatment_changes')
    comparisons(folder)
if __name__=='__main__':
    if sys.argv[1:] and sys.argv[1]=='table':report(Path(sys.argv[2]))
    else:review()
