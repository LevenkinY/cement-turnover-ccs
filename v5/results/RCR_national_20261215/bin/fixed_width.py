"""A common absolute allowance tied to the original 0.10% criterion.
All cost-cap expansions use a fresh outward price replay with fresh column ranges."""
from dispatch_limits import setup
from certify import *
from panel import information,output
import fcntl,pandas as pd
from decimal import Decimal,ROUND_CEILING
ROOT=W/'cert'/'absolute_width'
def allowance():
    points=['A','N','cycleBioAClean','boundOffN']
    q={k:information(k) for k in points}
    assert q['A']['path_sha']==q['cycleBioAClean']['path_sha']
    assert q['N']['path_sha']==q['boundOffN']['path_sha']
    assert {q[k]['matrix'] for k in points[:2]}=={'B'}
    assert {q[k]['matrix'] for k in points[2:]}=={'no_credit_joint'}
    assert all(v['pass_check'] for v in q.values())
    cost={k:v['obj'] for k,v in q.items()}
    d=int((Decimal(str(max(cost.values())))/Decimal(999)).to_integral_value(rounding=ROUND_CEILING))
    return cost,d
def verify(host,test):
    jobs='range_'+host+'_'+test
    if not (W/'cert'/('bounds_'+jobs+'.json')).exists():jobs+='Cross'
    p=W/'cert'/('bounds_'+jobs+'.json')
    original=js(p);s=original['domain'];source=R/jobs
    x=js(source/'summary.json');assert x['status']==1 and not x['ismip']
    assert s['matrix']=='B' and s['test']==test and s['reference']==host and s['through']==7
    assert s['scale']==1000. and s['sign']==1 and s['path_sha']==information(host)['path_sha']
    assert x['pi_sha']==original['source_pi_sha']==sha(source/'pi.npy')
    provenance=dict(dual=sha(p),model=original['model'],source=x['pi_sha'],script=sha(__file__),
            isolation=sha(W/'cert/credit_isolation.json'),hosts=allowance()[0])
    out=ROOT/(host+'_'+test+'.json')
    if out.exists():assert js(out)['provenance']==provenance;return
    m,t=setup(host,test,.001)
    assert t==s and digest_problem(m)==original['model']==x['problem_sha']
    pi=np.load(source/'pi.npy')
    assert pi[-1]<=0. and m.up[-1]==s['cost_cap']/1024.
    old=evaluate(m,pi)
    assert abs(old['cert']-original['local']['cert'])<1.
    costs,cash=allowance()
    assert abs(costs[host]-s['upper'])<.01
    new=math.ceil(costs[host]+1000.+cash)
    assert new>=s['cost_cap'] and new>costs[host]+cash
    m.up[-1]=new/1024.
    # evaluate() recomputes all interval corrections from the unpropagated bounds.
    pricing=evaluate(m,pi)
    floor=max(0.,pricing['lower']/1.e6)
    assert floor<=s['value_in_input']+.00001
    ROOT.mkdir(exist_ok=True,parents=True)
    dump(out,dict(provenance=provenance,host=host,test=test,job=jobs,asset=s['path_sha'],
                 source_cost=s['upper'],original_cap=s['cost_cap'],common_amount=cash,new_cap=new,
                 original_floor=original['value'],new_price=pricing,new_floor=floor,changed=digest_problem(m)))
    print(host,test,'absolute money',cash/1.e5,'credit-on minimum',floor,flush=True)
def report(folder):
    costs,cash=allowance()
    if not (folder/'credit_flexibility.csv').exists():return
    credited=pd.read_csv(folder/'credit_flexibility.csv',keep_default_na=False)
    limits=pd.read_csv(folder/'dispatch_variation.csv',keep_default_na=False).set_index(['code','fuel'])
    points=pd.read_csv(folder/'dispatch_witnesses.csv',keep_default_na=False)
    basis=pd.read_csv(folder/'dispatch_basis.csv',keep_default_na=False).set_index('code')
    rows=[]
    for r in credited.itertuples():
        mode='minAF' if r.fuel=='af' else 'minBio'
        dest=ROOT/(r.roster+'_'+mode+'.json')
        if not dest.exists():continue
        q=js(dest);p=q['provenance']
        assert p['hosts']==costs and q['common_amount']==cash and q['asset']==r.asset
        assert p['script']==sha(__file__) and p['isolation']==sha(W/'cert/credit_isolation.json')
        assert p['dual']==sha(W/'cert'/('bounds_'+q['job']+'.json'))
        assert p['source']==sha(R/q['job']/'pi.npy')
        checked=points[points.code==r.no_credit]
        if not len(checked):continue
        o=basis.loc[r.no_credit]
        assert o.asset==r.asset
        marginal=max((checked.cost-checked.lower).max(),o.nominal-o.admitted_lower)
        assert marginal<=cash/1.e5+.000001
        inner=limits.loc[r.no_credit,r.fuel]
        outer=limits.loc[r.credited,r.fuel]
        # Only the physics-only ceiling is independent of the cost tolerance.
        ceiling=(pd.read_csv(folder/'physics.csv',keep_default_na=False).set_index('series')
              .loc[outer.series,'heat_bound' if r.fuel=='af' else 'single_bio_bound'])
        assert inner.witness_upper<=ceiling+.00001 and outer.witness_lower>=q['new_floor']-.00001
        upper=ceiling-q['new_floor']
        width=inner.attainable_span
        rows.append(dict(roster=r.roster,fuel=r.fuel,asset=r.asset,common_allowance=cash/1.e5,
                   largest_witness_excess=marginal,credit_UB=q['source_cost']/1.e5,outer_allowance=q['new_cap']/1.e5,
                   floor_credit=q['new_floor'],ceiling_credit=ceiling,credit_width_upper=upper,off_width_lower=width,
                   expansion_lower=width-upper,identified=width-upper>.001,receipt=sha(dest)))
    if rows:
        output(rows,folder,'absolute_width')
        print('equal allowances',len(rows),'positive separations',sum(v['identified'] for v in rows))
if __name__=='__main__':
    if sys.argv[1]=='report':report(Path(sys.argv[2]))
    else:
        for name in ['A','N']:
            for test in ['minAF','minBio']:
                with (W/'work/mac_audit.lock').open('a') as f:
                    fcntl.flock(f,fcntl.LOCK_EX);verify(name,test);gc.collect()
