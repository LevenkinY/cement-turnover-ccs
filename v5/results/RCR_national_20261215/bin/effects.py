"""Controlled comparisons, order-specific decomposition and sensitivity index."""
from accounts import *
from cases import *
from itertools import combinations
GROUPS=[
('Demand and budget','hi lo relhi rello blend w'),
('Turnover','x u10 u40 cal35 late hload tilt initial gem'),
('Access and supply','b75 r30km rad stat bhalf rhalf rdf drop rd tech ab30'),
('Fuel costs','inv coal eq'),
('Capture and storage','n yr10 yr15 noTV ccslow ccfast learn mix old well26'),
('Energy boundary','ce cg hg'),
('Cement markets','lihigh bth10 flat pms m29 road r30 r50'),
('Interactions','xhi xlo wn')]
KEYS=[k for _,line in GROUPS for k in line.split()]
assert len(KEYS)==len(set(KEYS)) and set(KEYS)==set(names)
LABELS=dict(ab30='Biomass heat share ≤30%',well26='Injection ≤26.6 Mt per year',hi='Slower contraction',lo='Deeper contraction',relhi='Slower contraction, relative cap',rello='Deeper contraction, relative cap',
  blend='Slower blending',w='Wider cumulative budget',x='No exit cap',u10='10% minimum load',u40='40% minimum load',cal35='Seasonal limits to 2035',
  late='Later renewal threshold',hload='No high-load charge',tilt='Large-line base tilt',initial='No AF equipment inheritance',
  b75='Biomass 75 km',r30km='RDF 30 km',rad='Biomass 75 km and RDF 30 km',stat='Static biomass supply',bhalf='Half biomass availability',
  rhalf='Half RDF availability',rdf='Alternative RDF geography',drop='Roster exclusion',rd='RDF geography and roster',
  tech='50% thermal ceiling',inv='Higher AF capital cost',coal='Rising coal price',eq='AF price parity',n='No biomass credit',
  yr10='Ten-year CCS commitment',yr15='Fifteen-year CCS commitment',noTV='No terminal credit',
  ccslow='Slow capture cost decline',ccfast='Fast capture cost decline',learn='Transport and storage learning',mix='30 capture intervals',
  old='Smaller storage menu',ce='Clean electric heat',cg='Clean power and gas heat',hg='Historical power and gas heat',
  lihigh='Alternative regional shares',bth10='Ten-year regional split',flat='2030 shares held fixed',m29='29 product regions',
  road='No inland water links',r30='Road freight 0.30',r50='Road freight 0.50',gem='External stock ceiling',pms='Historical inflow shares')
LABELS.update(xhi='Slower contraction without exit cap',xlo='Deeper contraction without exit cap',wn='Wider budget without biomass credit')
assert set(LABELS)==set(KEYS)
def allocation(folder,pairs):
    movement=[];cross=[]
    idx=pd.read_csv(folder/'source_index.csv',keep_default_na=False).set_index('series') if (folder/'source_index.csv').exists() else None
    for case,first,second in [('A','Y','NA'),('N','YN','N')]:
        y=pairs.loc[first];n=pairs.loc[second]
        assert y.plan_path==n.plan_path and y.replay==n.replay
        row=dict(path=case,plan_Y=y.plan,plan_N=n.plan,real=y.replay,
                 premium_L=n.plan_L-y.plan_U,premium_U=n.plan_U-y.plan_L,
                 cost_feasible=n.plan_U-y.plan_U,real_cost=y.replay_U)
        for label,q in [('Y',y),('N',n)]:
            src=q.name if idx is None else idx.at[q.name,'verified_name']
            a=js(PHY/src/'evidence.json');assert a['path_sha']==q.plan_path
            from evidence_layers import identifiers,raw_inputs
            assert identifiers(raw_inputs(a))==identifiers((q.anchor,q.plan,q.replay))
            close(a['planned'],q.AF_P,.001)
            raw=cal(q.plan).iloc[1:];warm=revalue(q.plan)
            val=dict(path=case,rule=label,series=q.name,plan=q.plan,real=q.replay,gap_plan=q.plan_global_gap_pct,
                 planned_Mtce=q.AF_P,unserved_Mtce=a['delivery_deficit'],delivered_Max_Mtce=a['planned']-a['delivery_deficit'],
                 single_ktce_million=a['bio_no_single_access']+a['wst_no_single_access'],competition_Mtce=a['bio_competition']+a['wst_competition'],
                 unserved_pct=100*a['delivery_deficit']/q.AF_P,AF_after_Mtce=q.AF_G,short_after_pct=q.AF_short_pct,
                 AF_capital=warm['AF_capital'],grant_Mt=q.credit_P,capital_PV=warm['capture_capital'],captured_by2045=q.capture2045_P,
                 early_required=a['required_capture_to_2045'],actual_by2045=q.capture2045_G,planned_cost=q.plan_U,real_cost=q.replay_U,
                 active_kiln_year=int(raw.y.sum()),dual_fuel_kiln_year=int(raw.dual_receivers.sum()),design_binding=int(raw.AF_equipment_full.sum()),
                 both2030=int(raw.dual_receivers.iloc[0]),active2030=int(raw.y.iloc[0]),bio2030=int(raw.bio_receivers.iloc[0]),rdf2030=int(raw.rdf_receivers.iloc[0]))
            row[label+'_undelivered']=val['unserved_pct'];movement.append(val)
        row['difference_pp']=row['Y_undelivered']-row['N_undelivered'];cross.append(row)
    output(movement,folder,'allocation');output(cross,folder,'rule_comparison')
def spatial(folder,book,pairs):
    tests=js(W/'cert/nesting.json')
    assert len(tests)==6
    scopes={'Y':'check_Y','P':'province_y_ordered','S':'strict_y_ordered','T':'bridge_ordered',
        'C':'matched_s4_cumulative_ordered','TC':'bridge_cumulative_ordered','U':'matched_s4_free_ordered'}
    points={key:book.expense(t) for key,t in scopes.items()};values=[]
    for p,q in [('Y','P'),('Y','S'),('P','T'),('Y','T'),('U','C'),('U','Y'),('C','TC')]:
        a,b=points[p],points[q]
        if not a or not b:continue
        assert b.U>a.L-.001 and b.U>=b.L-.001
        values.append(dict(first=p,second=q,lo_first=a.L,up_first=a.U,lo_second=b.L,up_second=b.U,
                           delta_L=max(0.,b.L-a.U),delta_U=b.U-a.L,first_Gap=a.gap,second_Gap=b.gap))
    output(values,folder,'uniform_price_value')
    y,p,b=(points[j] for j in ('Y','P','T'))
    if not all([y,p,b]):return
    assert b.L>y.L
    floor=max(0.,b.L-p.U)/(b.L-y.L)
    cap=1.-max(0.,p.L-y.U)/(b.U-y.U) if b.U>y.U else 1.
    assert 0<=floor<=cap<=1.
    report=dict(Y=vars(y),P=vars(p),T=vars(b),within_fraction_min=floor,within_fraction_max=cap,
                basis='Uniform prices, the same annual targets, and first retaining provincial quotas, then adding cell reachability.')
    if points['TC'] and points['C']:
        c,e=points['C'],points['TC']
        report.update(delta_time_min=max(0.,e.L-c.U)-(b.U-y.L),delta_time_max=(e.U-c.L)-max(0.,b.L-y.U))
    dump(folder/'spatial_ratio.json',report)
def contrasts(folder,pairs):
    group=[]
    for domain,z in pairs.groupby('real'):
        if len(z)<2:continue
        for (na,x),(nb,y) in combinations(z.iterrows(),2):
            same=x.plan_path==y.plan_path
            low,high=(0.,0.) if same else (x.replay_L-y.replay_U,x.replay_U-y.replay_L)
            group.append(dict(domain=domain,first=na,second=nb,identical_path=same,L=low,U=high,
                         includes_zero=low<=0<=high,AF_after_first_minus_second=x.AF_G-y.AF_G,
                         capture_first_minus_second=x.capture_G-y.capture_G))
    output(group,folder,'portfolio_contrasts')
def selection(folder,pairs):
    all_rows=[];missing=[]
    # No use of real costs, fuel shortfall, emissions or direction when ranking the planner candidates.
    for heading,s in GROUPS:
        for k in s.split():
            df=pairs[pairs.planner==plan(k)].sort_values(['plan_U','requested_plan'])
            if df.empty:missing.append(dict(key=k,group=heading,description=LABELS[k]));continue
            chosen=df.iloc[0]
            all_rows.append(dict(key=k,group=heading,description=LABELS[k],series=chosen.name,n_portfolios=len(df),**chosen.to_dict()))
    output(all_rows,folder,'sensitivity');output(pd.DataFrame(missing,columns=['key','group','description']),folder,'pending_sensitivity')
    return all_rows
def analyze_effects(folder):
    book=Evidence(folder);pairs=pd.read_csv(folder/'pairs.csv',keep_default_na=False).set_index('series')
    endpoints=selection(folder,pairs)
    allocation(folder,pairs);contrasts(folder,pairs)
    if (W/'cert/nesting.json').exists() and len(js(W/'cert/nesting.json'))==6:spatial(folder,book,pairs)
    vals=[]
    for k in ['r30','r50','m29','road','lihigh','bth10','flat','pms','yr10','yr15','u10','u40','noTV','n','w']:
        v=next((z for z in endpoints if z['key']==k),None)
        dom=joint(k)
        g=book.expense(dom)
        if not g:continue
        for orig,who in [('A','Y'),('B','B')]:
            p=book.points[(book.points.matrix==dom)&(book.points.path_sha==pathr(orig))]
            if p.empty:continue
            fix=book.expense(dom,p.iloc[0].job)
            if not fix or not book.conditional_run(dom,pathr(orig)):continue
            row=dict(case=k,trajectory=orig,plan_env=who,real=dom,source=fix.hi,lower=fix.L,upper=fix.U,gap5=fix.gap,
                     regret_L=max(0.,fix.L-g.U),regret_U=fix.U-g.L)
            if v is not None:row.update(new_selected=v['series'],new_replay=v['replay'],
                 imported_minus_new_L=fix.L-v['replay_U'],imported_minus_new_U=fix.U-v['replay_L'])
            vals.append(row)
    output(pd.DataFrame(vals),folder,'transplanted')
    print('supplemental cases',len(endpoints),'pair records',len(pairs),'transfers',len(vals),flush=True)
if __name__=='__main__':analyze_effects(Path(sys.argv[1]))
