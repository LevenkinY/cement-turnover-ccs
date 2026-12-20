"""Open-boundary physical screen on the exact schedules carried into this checkpoint.
No cross-border delivery is added to the economic solution or to its objective."""
from border import *
def report(folder):
    p=pd.read_csv(folder/'pairs.csv',keep_default_na=False).set_index('series')
    ix=pd.read_csv(folder/'source_index.csv',keep_default_na=False).set_index('series')
    mask=p.planner.isin(['check_Y','check_N'])|p.planner.str.startswith('alt_')
    group=p[(p.real=='B')&mask]
    assert {'Y','N','NA','YN'}.issubset(group.index)
    names=ix.loc[group.index,'verified_name']
    if any(not (CROSS/k/'tests.json').exists() for k in names):run(names.tolist())
    tables=[];rows=[]
    for label,k in names.items():
        r=group.loc[label];file=CROSS/k
        tests=js(file/'tests.json')
        assert tests['checked'] and tests['source']==sha(CROSS.parent/'bin/border.py')
        assert tests['evidence']==ix.at[label,'diagnostic_sha']==sha(PHY/k/'evidence.json')
        assert tests['geometry']==base['af_cells_sha256'] and tests['domain']==base['net_sha']
        q=pd.read_csv(file/'summary.csv',keep_default_na=False)
        assert set(q.rule)=={'domestic','open'} and len(q)==2
        assert set(q.plan)=={r.plan} and set(q.real)=={r.replay} and all(q.y_r==r.plan_path)
        h=q.set_index('rule');a=h.loc['domestic'];b=h.loc['open']
        assert b.max_AF>=a.max_AF-.0001 and b.receivable>=a.receivable-.0001 and b.through_2045<=a.through_2045+.0001
        close(a.actual,r.AF_G,.0001);close(a.planned,r.AF_P,.0001)
        tables.append(q.assign(series=label,control=r.planner,anchor=r.anchor,plan_gap=r.plan_global_gap_pct,
           treatment='physical upper bounds only'))
        rows.append(dict(series=label,planner=r.planner,anchor=r.anchor,plan=r.plan,path=r.plan_path,
                   quantity=r.AF_P,annual_prescription_unserved_pct=b.unserved_pct,closed_bound=a.max_AF,
                   open_bound=b.max_AF,max_fuel_recovery_gain=b.max_AF-a.max_AF,shortfall_pct=b.shortfall_bound_pct,
                   planned_by_2045=r.capture2045_P,closed_requirement=a.through_2045,open_requirement=b.through_2045,
                   extra_even_open=b.through_2045-r.capture2045_P,explicit_within_010=r.plan_global_gap_pct<=.1))
    output(pd.concat(tables,ignore_index=True),folder,'border_summary');output(rows,folder,'border_bounds')
    print('paired open-border diagnostics',len(rows),flush=True)
if __name__=='__main__':report(Path(sys.argv[1]))
