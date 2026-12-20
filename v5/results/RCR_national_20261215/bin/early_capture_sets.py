"""Reuse certificates only inside their proved outer domain. No interpolation
of MIP costs or physical responses. An existing lower bound is increased solely
by the downward-rounded change of its capped cost row times its clipped dual."""
from panel import *
from fractions import Fraction
from decimal import Decimal,ROUND_CEILING
BPS=(0,5,10)
def read(folder,k):return pd.read_csv(folder/(k+'.csv'),keep_default_na=False,na_values=[''])
def profile(folder):
    targets=read(folder,'near_dispatch');cases=read(folder,'review_cases')
    known=read(folder,'capture_timing_robustness').set_index('key')
    pairs=read(folder,'pairs').set_index('series')
    pack=Evidence(folder)
    prices=[];summary=[]
    import integer_envelopes
    caps=integer_envelopes.merge(folder)
    for item in cases[cases.status=='verified'].itertuples():
        z=pairs.loc[item.series];v=known.loc[item.key]
        if pd.isna(v.plan_upper):continue
        def possibilities(tag,model,metric,sign):
            expense=pack.expense(tag,model)
            h=information(expense.hi)
            assert h['pass_check'] and h['matrix']==tag and h['path_sha']==item.chosen_y_r
            assert abs(expense.U*1.e5-h['obj'])<.0001
            table=targets[(targets.matrix==tag)&(targets.path==item.chosen_y_r)&(targets.test==metric)]
            results={p0:[] for p0 in BPS}
            for q in table.itertuples():
                if q.job.startswith('closeTiming_'):
                    file=W/'cert/early_hulls'/(q.job+'.json');rec=js(file);d=rec['domain']
                    assert sha(file)==q.certificate and d['kind']=='enhanced_time_floor'
                    assert d['matrix']==tag and d['path_sha']==item.chosen_y_r and h['core_sha']==d['core_sha']
                    assert sign==1 and metric=='min2045' and rec['source']==sha(R/q.job/'early_test.json')
                    a=js(R/q.job/'early_test.json')
                    assert a['vector']==sha(R/q.job/'pi.npy') and rec['cloud']==a['model']
                    pi=min(0.,float(np.load(R/q.job/'pi.npy',mmap_mode='r')[-1]));dual=Fraction.from_float(pi)
                    for z0 in rec['points']:
                        bp=z0['bp'];old=z0['ceiling']
                        start=min(z0['lower'],a['lower']) if bp==10 else z0['lower']
                        cost=Decimal(str(h['obj']));factor=Decimal(1)-Decimal(bp)/10000
                        cut=min(old,int(((cost+1000)/factor).to_integral_value(rounding=ROUND_CEILING)))
                        assert (cost+10)/factor<=cut<=old
                        gain=math.floor(dual*(cut-old)/1024)
                        assert gain>=0. and start+gain<z0['cutoff']
                        bound=max(0.,(start+gain)/1.e6)
                        results[bp].append(bound)
                        prices.append(dict(key=item.key,asset=item.chosen_y_r,tag=tag,metric=metric,job=q.job,
                             basis_points=bp,original_cap=old,improved_cap=cut,replacement=expense.hi,
                             money=h['obj'],multiplier=pi,numerator=dual.numerator,denominator=dual.denominator,
                             native_lower=start,addition=gain,bound=bound,certificate=q.certificate))
                    continue
                file=W/'cert'/('bounds_'+q.job+'.json');rec=js(file);d=rec['domain']
                assert d['sign']==sign and d['test']==metric and d['kind']=='fixed_dispatch_set' and d['scale']==1000.
                assert d['matrix']==tag and d['through']==7 and d['path_sha']==item.chosen_y_r and d['epsilon']==.001
                assert d['core_sha']==h['core_sha'] and abs(h['obj']-min(d['upper'],h['obj']))<1.
                assert rec['source_pi_sha']==sha(R/q.job/'pi.npy') and sha(file)==q.certificate
                assert abs(rec['adopted']/1.e6*sign-q.bound)<.00001
                value=min(0.,float(np.load(R/q.job/'pi.npy',mmap_mode='r')[-1]))
                dual=Fraction.from_float(value)
                old=int(d['cost_cap']);assert old==d['cost_cap']
                assert rec['adopted']<=rec['local']['lower'] and rec['adopted']<=rec['cloud']
                for bp in BPS:
                    cost=Decimal(str(h['obj']));factor=Decimal(1)-Decimal(bp)/10000
                    cut=min(old,int(((cost+1000)/factor).to_integral_value(rounding=ROUND_CEILING)))
                    assert (cost+10)/factor<=cut<=old
                    gain=math.floor(dual*(cut-old)/1024)
                    assert gain>=0.
                    new=rec['adopted']+gain;assert new<rec['local']['cutoff']
                    bound=sign*new/1.e6
                    results[bp].append(bound)
                    prices.append(dict(key=item.key,asset=item.chosen_y_r,tag=tag,metric=metric,job=q.job,
                           basis_points=bp,original_cap=old,improved_cap=cut,replacement=expense.hi,
                           money=h['obj'],multiplier=value,numerator=dual.numerator,denominator=dual.denominator,
                           native_lower=rec['adopted'],addition=gain,bound=bound,certificate=q.certificate))
            return results
        pp=possibilities(z.planner,z.plan,'max2045',-1)
        gg=possibilities(z.real,z.replay,'min2045',1)
        last=np.inf
        for bp in BPS:
            assert pp[bp]
            plan=min(pp[bp]);actual=max([item.required_early_Mt,0.]+gg[bp])
            oldG=actual;oldP=plan
            if (item.key,'P') in caps:plan=min(plan,caps[item.key,'P'])
            if (item.key,'G') in caps:actual=max(actual,caps[item.key,'G'])
            delta=actual-plan
            assert delta>=v.signed_lower-.00001 and delta<=last+.00001
            last=delta
            zero=max(abs(item.planned_early_Mt),abs(item.replay_early_Mt))<=.00001
            possible=zero and max(item.fixed_plan_gap_pct,item.gap5_pct)<=bp/100.
            if possible:assert delta<.001
            if item.fixed_plan_gap_pct<=bp/100.:assert item.planned_early_Mt<=plan+.001
            if item.gap5_pct<=bp/100.:assert item.replay_early_Mt>=actual-.001
            summary.append(dict(key=item.key,series=item.series,basis_points=bp,asset=item.chosen_y_r,
                   relaxed_plan=oldP,relaxed_lower=oldG,increment_LP=oldG-oldP,
                   plan_upper=plan,replay_lower=actual,physical_floor=item.required_early_Mt,increment_lower=delta,
                   required=delta>.001,zero_witness=possible,original_010=v.signed_lower,
                   more_informative=bp==10 and delta>v.signed_lower+.00001))
    integer_envelopes.summary(folder,summary,caps)
    output(summary,folder,'timing_tolerance');output(prices,folder,'timing_repricing')
    print(pd.DataFrame(summary).groupby('basis_points')[['required','zero_witness','more_informative']].sum(),flush=True)
if __name__=='__main__':profile(Path(sys.argv[1]))
