"""How many distinct economic problems meet a given precision? A tariff supplier
and a bound on the free optimum can come from different physical cost vectors.
Count each real domain once. Count infeasible commitments outside cost comparisons."""
from panel import *
def build(folder):
    raw=pd.read_csv(folder/'review_cases.csv',keep_default_na=False,na_values=[''])
    rolls=pd.read_csv(folder/'issued_redispatch.csv',keep_default_na=False,na_values=['']).set_index('key')
    assert len(raw)==raw.planner.nunique()==55 and raw.physical.nunique()==54
    compare=raw[raw.key.isin(['S4Y','S4N'])]
    assert len(compare)==2 and len(compare.drop_duplicates(['physical','L1','U1','anchor','anchor_value']))==1
    rows=pd.read_csv(folder/'pairs.csv',keep_default_na=False).set_index('series')
    items=[]
    def add(stage,source,k,tag,lo,hi,test):
        gap=100.*(1.-lo/hi)
        assert 0.<lo<=hi+.00001 and hi>0. and abs(gap-test)<.000001
        items.append(dict(stage=stage,key=k,model=tag,source=source,lower=lo,upper=hi,gap_pct=gap,
                          within_010=gap<=.1,within_025=gap<=.25,within_050=gap<=.5,within_100=gap<=1.))
    for q in raw.itertuples():
        if q.key!='S4N':
            add('spatial',q.S1_upper,q.key,q.physical,q.L1,q.U1,q.gap1_pct)
            add('contract',q.anchor,q.key,q.physical,q.L1,q.anchor_value,q.actual_anchor_gap_pct)
            if q.key=='S4Y':
                base=rows.loc['Y'];assert base.ref_self_Usource==q.ref_self_solution
                add('issuer_fixed',q.ref_self_solution,q.key,q.physical,base.ref_self_L,base.ref_self_U,q.ref_lock_gap_pct)
            else:
                t=rolls.loc[q.key]
                if t.fixed_bound_present:
                    assert t.domain==q.physical and abs(t.issued_cost-q.anchor_value)<.00001
                    add('issuer_fixed',t.U_source,q.key,t.domain,t.reoptimized_lower,t.reoptimized_upper,t.conditional_gap_pct)
        add('planner',q.planner_best,q.key,q.planner,q.L4,q.U4,q.free_plan_gap_pct)
        add('selected_plan',q.plan,q.key,q.planner,q.L4,q.chosen_plan_U,q.chosen_plan_gap_pct)
        if q.status!='verified':
            assert q.status=='certified infeasible';continue
        add('planned_fixed',q.plan,q.key,q.planner,q.fixed_plan_L,q.chosen_plan_U,q.fixed_plan_gap_pct)
        add('replay',q.replay,q.key,q.physical,q.L5,q.U5,q.gap5_pct)
    table=pd.DataFrame(items)
    assert table.source.notna().all() and not table.duplicated(['stage','key']).any()
    result=[]
    for stage,b in table.groupby('stage',sort=False):
        high=b.loc[b.gap_pct.idxmax()]
        result.append(dict(stage=stage,problems=len(b),median_pct=b.gap_pct.median(),largest_pct=high.gap_pct,
                   largest_key=high.key,within_010=int(b.within_010.sum()),within_025=int(b.within_025.sum()),
                   within_050=int(b.within_050.sum()),within_100=int(b.within_100.sum())))
    output(table,folder,'accuracy_by_case');output(result,folder,'accuracy_by_stage')
    source=pd.read_csv(folder/'bounds.csv',keep_default_na=False,na_values=['']).set_index('source')
    covered=raw[raw.status=='verified']
    primary=set(zip(covered.physical,covered.chosen_y_r));audit=[]
    for (domain,history),part in rows.groupby(['real','plan_path']):
        assert part.replay.nunique()==1 and part.replay_L.nunique()==part.replay_U.nunique()==1
        assert part.replay_bound.nunique()==1
        h=part.iloc[0];pt=information(h.replay);b=source.loc[h.replay_bound]
        assert b.matrix==domain==pt['matrix'] and b.path_sha==history==pt['path_sha']
        assert b.scope=='fixed' and b.through==7 and pt['pass_check']
        c=js(F/('s1_ordered' if domain=='B' else domain)/'meta.json')
        assert c['core_sha']==pt['core_sha'] and pt['net_sha']
        assert abs(h.replay_U-pt['obj']/1.e5)<.000001 and abs(h.replay_L-b.lower_kCNY/1.e5)<.000001
        assert abs(h.gap5_pct-100.*(1.-h.replay_L/h.replay_U))<.000001
        assert part.gap5_pct.nunique()==1 and h.gap5_pct>=0.
        audit.append(dict(physical=domain,asset=history,point=h.replay,lower_source=h.replay_bound,lower_scope=b.kind,
              L=h.replay_L,U=h.replay_U,gap_pct=h.gap5_pct,within_010=h.gap5_pct<=.10,
              primary=(domain,history) in primary,count=len(part),series='|'.join(sorted(part.index)),
              matrix=pt['core_sha'],network=pt['net_sha'],full_receipt=sha(OUT/h.replay/'checks.json')))
    assert sum(int(s['count']) for s in audit)==len(rows)
    assert sum(int(s['primary']) for s in audit)==len(primary)==54
    output(audit,folder,'implementation_audit')
    print('distinct physical implementation domains',len(audit),'at 0.10%',sum(t['within_010'] for t in audit))
    print('distinct spatial',raw.physical.nunique(),'eligible assessments',len(items),flush=True)
if __name__=='__main__':build(Path(sys.argv[1]))
