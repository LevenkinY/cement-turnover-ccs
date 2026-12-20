"""Which finite sets of observed portfolios require a decrease in eligible storage?
A free planning lower bound vs a conditional implementation upper bound.
"""
from panel import *
from policy_sets import cap
from confirmed_rosters import BASE
from roster_credit import PLAN,DEST,INPUTS
def evidence(folder):
    near=pd.read_csv(folder/'near_dispatch.csv',keep_default_na=False)
    p=pd.read_csv(folder/'review_cases.csv',keep_default_na=False).set_index('key')
    active={};records=[];pairs=[]
    for rec in sorted(DEST.glob('*.json')):
        d=js(rec);s=d['domain'];job=d['job'];point=s['reference'];key=s['code']
        r=R/job;info=js(r/'summary.json')
        assert d['proof']==sha(r/'eligible.json') and d['model']==info['problem_sha']
        assert s==info['domain'] and info['pi_sha']==sha(r/'pi.npy')
        assert info['status']==1 and not info['ismip']
        vec=information(point);name='nation' if key in PLAN else BASE[key]
        assert s['core_sha']==vec['core_sha']==origin(s['matrix']) and vec['matrix']==s['matrix']
        assert vec['pass_check'] and abs(s['cash']-vec['obj'])<.01
        amount=total(point)['credit']
        assert abs(s['observed']-amount)<.000002
        if key in PLAN:
            assert s['lock']==0 and s['sign']==1 and s['matrix']=='check_'+key
            assert s['ceiling']>1.e5*float(p.loc['S4'+key].U4)/.999
            assert sha(R/point/'solution.npz')==s['point']
        else:
            assert s['lock']==23175 and s['through']==7 and s['sign']==-1 and s['matrix']=='B'
            assert s['point']==sha(INPUTS/(key+'.npz'))
            assert s['path_sha']==vec['path_sha']==information(key)['path_sha']
        assert [v['bp'] for v in d['values']]==[0,5,10]
        for v in d['values']:
            assert v['limit']==cap(s['cash'],v['bp'])
            assert v['lower']+.001>=v['bound']*s['sign']*1.e6
            assert s['sign']*(amount-v['bound'])>-.0001
            z=dict(code=key,who=name,side='plan' if key in PLAN else 'real',basis_points=v['bp'],
                monetary_source=point,model=s['matrix'],asset=s.get('path_sha',''),observed=amount,source_cost=s['cash']/1.e5,
                limit=v['limit']/1.e5,credit_bound=v['bound'],job=job,certificate=sha(rec),dual=info['pi_sha'])
            records.append(z)
            if v['bp']==10:
                index=('P',key) if key in PLAN else ('G',name)
                if index not in active or s['sign']*(z['credit_bound']-active[index]['credit_bound'])>0:active[index]=z
    if records:output(records,folder,'eight_credit_source')
    for key in ['A','N']:
        sig=information(key)['path_sha']
        r=near[(near.matrix=='B')&(near.test=='maxCredit')&(near.path==sig)]
        best=r.loc[r.bound.idxmin()]
        assert best.source==key and best.fixed_fields==23175
        assert best.epsilon_pct==.1 and best.outer_cost_limit>best.cost_feasible/.999
        active['G',key]=dict(asset=sig,credit_bound=best.bound,certificate=best.certificate,job=best.job,
              limit=best.outer_cost_limit,observed=total(key)['credit'],monetary_source=key)
    if len(active)<10 or not (folder/'eight_eligibility.csv').exists():
        print('available credit outer bounds',len(active),'of 10');return
    grid=pd.read_csv(folder/'eight_eligibility.csv',keep_default_na=False)
    for entry in grid.itertuples():
        g=active['G',entry.portfolio];y=active['P',entry.rule]
        assert g['asset']==entry.asset and g['limit']>entry.G_U/.999 and y['limit']>entry.national_U/.999
        lo=y['credit_bound'];hi=g['credit_bound']
        assert hi>=g['observed']-.00001 and lo<=y['observed']+.00001
        pairs.append(dict(portfolio=entry.portfolio,asset=entry.asset,rule=entry.rule,eligibility=entry.decision,
            real_cost_limit=g['limit'],national_cost_limit=y['limit'],national_min=lo,real_max=hi,
            lower_delta=lo-hi,identified=(lo-hi>.001),admitted=entry.decision=='exists',
            fixed_dispatch=g['monetary_source'],actual_credit=g['observed'],
            plan_job=y['job'],real_job=g['job'],plan_receipt=y['certificate'],real_receipt=g['certificate']))
    assert len(pairs)==16
    output(pairs,folder,'eight_credit_comparison')
    print('lower credit in implementation',sum(x['admitted'] and x['identified'] for x in pairs),'of',sum(x['admitted'] for x in pairs))
if __name__=='__main__':evidence(Path(sys.argv[1]))
