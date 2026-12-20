"""Identify what the early capture evidence supports in every matched environment.
One selected asset sequence per arm, no averaging of incompatible policy costs."""
from panel import *
def read(folder,k):return pd.read_csv(folder/(k+'.csv'),keep_default_na=False,na_values=[''])
def run(folder):
    cases=read(folder,'review_cases')
    inner=read(folder,'near_dispatch_timing').set_index('series')
    pairs=read(folder,'pairs').set_index('series')
    targets=read(folder,'near_dispatch')
    stats=[];requests=[];links=[]
    for x in cases.itertuples():
        if x.status!='verified':continue
        r=pairs.loc[x.series]
        assert x.plan==r.plan and x.replay==r.replay and x.chosen_y_r==r.plan_path
        plan_max=None;track=None
        def identify_rule(d,k,hi):
            levels=targets[(targets.matrix==d)&(targets.path==x.chosen_y_r)&(targets.test==k)]
            if levels.empty:return
            y=levels.loc[(levels.bound.idxmin() if hi else levels.bound.idxmax())]
            # Explicit coverage variants remove one disputed unit from both matrices.
            # Count each actual fleet and verify all eight y and seven r entries per unit.
            fleet=pd.read_csv(F/('s1_ordered' if d=='B' else d)/'fleet.csv')
            assert not fleet.plant_id.duplicated().any()
            assert len(fleet)==(1544 if x.key in ('drop','rd') else 1545)
            assert y.epsilon_pct==.1 and y.fixed_fields==15*len(fleet) and y.outer_cost_limit>=y.cost_feasible/.999
            assert y.best_current<=y.cost_feasible+.00001
            links.append(dict(key=x.key,scope=d,asset=x.chosen_y_r,answer=k,job=y.job,proof=y.certificate,
                 eligible_cost=y.cost_feasible,cost_ceiling=y.outer_cost_limit,answer_Mt=y.bound))
            return y.bound
        plan_max=identify_rule(r.planner,'max2045',True)
        track=identify_rule(r.real,'min2045',False)
        lo=max(float(x.required_early_Mt),track if track is not None else 0.)
        if plan_max is not None:
            observed=inner.loc[x.series]
            assert observed.y_r==x.chosen_y_r and abs(lo-observed.adopted_replay_min)<.00001
            assert abs(observed.fixed_plan_near_max-plan_max)<.00001
        guarantee=lo-plan_max if plan_max is not None else None
        if plan_max is not None and x.fixed_plan_gap_pct<=.1:assert plan_max+.001>=x.planned_early_Mt
        if track is not None and x.gap5_pct<=.1:assert track<=x.replay_early_Mt+.001
        zero=abs(x.replay_early_Mt)<=.00001 and abs(x.planned_early_Mt)<=.00001
        zero_qualified=zero and x.fixed_plan_gap_pct<=.1 and x.gap5_pct<=.1
        status='awaiting plan bound' if guarantee is None else ('required' if guarantee>.001 else ('zero feasible on both sides' if zero_qualified else 'unresolved'))
        if guarantee is None:
            requests.append(dict(key=x.key,problem=x.planner,source=x.plan,objective='max2045',asset=x.chosen_y_r,observed_zero=zero))
        elif guarantee<=.001 and not zero_qualified and track is None:
            requests.append(dict(key=x.key,problem=x.physical,source=x.replay,objective='min2045',asset=x.chosen_y_r,observed_zero=zero))
        stats.append(dict(key=x.key,series=x.series,plan=x.plan,implementation=x.replay,asset=x.chosen_y_r,qualified_pct=.1,
               point_in_plan=x.planned_early_Mt,point_in_replay=x.replay_early_Mt,point_difference=x.early_change_Mt,
               physical_floor=x.required_early_Mt,fixed_dispatch_lower=track,replay_lower=lo,
               plan_upper=plan_max,signed_lower=guarantee,assessment=status,near_zero_witness=zero_qualified,
               selected_plan_gap_pct=x.fixed_plan_gap_pct,selected_replay_gap_pct=x.gap5_pct))
    stats=pd.DataFrame(stats)
    output(stats,folder,'capture_timing_robustness');output(links,folder,'capture_timing_sources')
    output(pd.DataFrame(requests,columns=['key','problem','source','objective','asset','observed_zero']),folder,'pending_dispatch')
    print('early capture',len(stats),'proof cases',sum(stats.assessment=='required'),'remaining',len(requests))
if __name__=='__main__':run(Path(sys.argv[1]))
