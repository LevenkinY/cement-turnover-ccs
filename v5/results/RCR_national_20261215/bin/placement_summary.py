"""Nested and non-nested restrictions on fuel concentration. Exact cost differences
are bounded in original CNY 100 million, the equalities are separate from the sign test."""
from panel import *
from decimal import Decimal,ROUND_CEILING,ROUND_FLOOR
def fee(upper,high=True):
    q=Decimal(str(upper))*100000
    c=(q+(1000 if high else -1000))/Decimal('.999')
    return float(c.to_integral_value(rounding=ROUND_CEILING if high else ROUND_FLOOR))/1.e5
def run(folder):
    def read(k):return pd.read_csv(folder/(k+'.csv'),keep_default_na=False)
    if not (folder/'treatment_costs.csv').exists():return
    selected=read('treatment_costs').set_index(['owner','mode'])
    all_trials=read('treatment_trials').set_index(['owner','mode'])
    intervals=read('treatment_effects').set_index(['owner','first','second'])
    paths=Evidence(folder)
    checks=[]
    for file in sorted((W/'cert/treatment_sign').glob('*.json')):
        r=js(file);name=r['job']
        assert r['source']==sha(R/name/'sign_test.json') and r['raw']==sha(R/name/'summary.json')
        assert r['asset']==information(r['owner'])['path_sha']
        checks.append(r)
    if checks:output(checks,folder,'sign_checks')
    test=[];base=[];delta=[]
    for who in ('A','N'):
        if (who,'bio') not in selected.index:continue
        y=selected.loc[who,'Y'];u=selected.loc[who,'N']
        q=selected.loc[who,'rdf'];b=selected.loc[who,'bio'];j=selected.loc[who,'both']
        assert all(x.asset==y.asset for x in [q,b,u,j])
        compare=intervals.loc[who,'share of Y-to-N','both']
        direct=q.L-b.U,q.U-b.L
        assert direct[0]>0. and direct[0]<=direct[1]
        # Recheck the share extrema at all vertices of the intervals.
        endpoints=[(v-h)/(k-h) for v in (j.L,j.U) for h in (y.L,y.U) for k in (u.L,u.U)]
        assert min(endpoints)>=0. and abs(100*min(endpoints)-compare.L)<.00001 and abs(100*max(endpoints)-compare.U)<.00001
        delta.append(dict(owner=who,asset=y.asset,restrict_RDF_minus_restrict_biomass_L=direct[0],
                     restrict_RDF_minus_restrict_biomass_U=direct[1],both_share_L_pct=compare.L,both_share_U_pct=compare.U))
        more=[r for r in checks if r['owner']==who]
        low=max([y.L]+[r['lower'] for r in more if r['mode']=='pool'])
        high=min([y.U]+[x.U for x in (q,b,u,j)]+[r['upper'] for r in more])
        assert 0<low<=high and high>=y.L
        inward=fee(low,False);outward=fee(high)
        initial=paths.expense('check_Y','Y_'+who)
        base.append(dict(owner=who,asset=y.asset,original_L=initial.L,original_U=initial.U,combined_L=low,combined_U=high,
                        inner_cost=inward,outer_cost=outward,eps_pct=.10))
        def add(k,lo,hi):
            assert lo<=hi and lo>=low-.00001 and hi>=high-.00001
            g='exists' if hi<=inward else ('excluded' if lo>outward else 'unresolved')
            test.append(dict(owner=who,asset=y.asset,restriction=k,L=lo,U=hi,base_L=low,base_U=high,
                 cost_diff_L=max(0.,lo-high),cost_diff_U=hi-low,eps_pct=.10,inner_cost=inward,
                 outer_cost=outward,margin_vs_outer=lo-outward,witness_gap_pct=100.*(1.-low/hi),
                 result=g))
        sign=[r for r in more if r['mode']=='nonnegative']
        # Any annual-zero allocation is feasible for the cumulative nonnegative problem.
        sL=max([low]+[r['lower'] for r in sign]);sU=min([q.U]+[r['upper'] for r in sign])
        for k,s0 in [('bio',b),('rdf',q),('both',j)]:
            add(k,max(low,s0.L,sL if k!='bio' else 0.),s0.U)
        if sign:add('rdf_cumulative_nonnegative',sL,sU)
        assert abs(all_trials.loc[who,'bio'].alignment_bio_Mt)<.00001
    if test:
        output(delta,folder,'placement_value');output(test,folder,'placement_tests');output(base,folder,'placement_base')
    print('nested and sign tests',len(test),'separate checks',len(checks),flush=True)
if __name__=='__main__':run(Path(sys.argv[1]))
