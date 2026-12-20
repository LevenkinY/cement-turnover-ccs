"""What changes when the portfolio is selected independently of the allocation rule?
Identify the two rules' witnessed intersection. Bound dispersion for tested histories only."""
from panel import *
from roster_eight import CASES
from itertools import combinations
BASE={'Y_A':'A','N_N':'N','Y_I':'I','Y_K':'K','gPrimeY':'Y1','giY2':'Y2','gPrimeN':'N1','giN':'N2'}
def generate(folder):
    def get(t):return pd.read_csv(folder/(t+'.csv'),keep_default_na=False,na_values=[''])
    old=folder/'membership_recheck.csv'
    if not old.is_file():return
    samples=get('qualified_implementations')
    roster=get('pairs').set_index('series')
    original=W/'checkpoints/r/qualified_implementations.csv'
    byid=pd.read_csv(original)
    assert set(zip(byid.rule,byid.portfolio))==set(zip(samples.rule,samples.portfolio))
    assert set(byid.selected)==set(BASE)|{'Y_N'} and len(byid)==9
    maximum=get('review_cases').set_index('key')
    evidence={};locations={};fees={}
    for item in samples.itertuples():
        h=roster.loc[item.series]
        assert h.real=='B' and h.planner=='check_'+item.rule
        assert item.portfolio==h.plan_path and item.plan_gap_pct<=.1 and item.replay_gap_pct<=.1
        name=BASE.get(item.selected,'N')
        if name=='N':assert item.selected in ('Y_N','N_N')
        if name in locations:assert locations[name]==item.portfolio and fees[name]==(h.replay_L,h.replay_U,h.replay)
        locations[name]=item.portfolio
        fees[name]=(h.replay_L,h.replay_U,h.replay)
        assert information(h.replay)['path_sha']==information(h.plan)['path_sha']==item.portfolio
        assert abs(information(h.plan)['obj']/1.e5-h.plan_U)<.000001
        evidence[name,item.rule]=(h.plan,h.plan_L,h.plan_U,'original',h.plan_path)
    assert len(set(locations.values()))==len(locations)==8 and len(evidence)==9
    fine=get('membership_recheck').query("key=='B'")
    if not len(fine):return
    h=fine.iloc[0];assert h.belongs_N=='exists' and h.shared_witness
    evidence['A','N']=(h.job,h.conditional_L,h.latest_cost,'refined',h.asset)
    for f in sorted((W/'cert/roster_eight').glob('*.json')):
        d=js(f);job=d['job'];k=d['key'];side=CASES[k]
        assert d['raw']==sha(R/job/'other_rule.json') and d['matrix']=='check_'+side
        assert d['problem']==js(R/job/'summary.json')['problem_sha']
        assert d['contract']==js(B/'contract.json')['s1_result_sha256']
        assert d['residual']<=1.e-6 and d['max_annual_error']<.00001
        if side=='N':assert d['max_line_error']<.000002
        assert (BASE[k],side) not in evidence
        evidence[BASE[k],side]=(job,d['lower'],d['upper'],'secondary',d['asset'])
    tests=[]
    incoming=dict(evidence)
    for proof in sorted((W/'cert/roster_followup').glob('*.json')):
        d=js(proof);job=d['job'];target=R/job
        assert d['solver']==sha(target/'summary.json') and d['trial']==sha(target/'eligible.npz')
        k=BASE[d['key']];rule=CASES[d['key']]
        old0,lo0,hi0,flag,sig=incoming[k,rule]
        assert sig==d['asset'] and old0==d['start'] and flag=='secondary'
        assert d['residual']<=1.e-6 and d['annual']<.00001 and d['worst']<.000002
        assert d['matrix']=='check_'+rule and abs(hi0-d['first'])<.00001
        assert lo0<=d['latest']+.00001
        if d['latest']<evidence[k,rule][2]:evidence[k,rule]=(job,lo0,d['latest'],flag,sig)
        tests.append(dict(portfolio=k,rule=rule,receipt=sha(proof),**d))
    if tests:output(tests,folder,'eight_refinements')
    if len(evidence)<16:
        print('roster comparison still open',len(evidence),flush=True)
        return
    cells=[];members={k:set() for k in ['Y','N','both']}
    for name in BASE.values():
        for rule in ['Y','N']:
            v=maximum.loc['S4'+rule];job,lo,hi,kind,asset=evidence[name,rule]
            assert asset==locations[name] and v.planner=='check_'+rule
            floor=max(lo,v.L4);upper=min(hi,v.U4)
            assert floor<=hi+.00001
            inward=(v.L4-.01)/.999;outward=(upper+.01)/.999
            state='exists' if hi<=inward else ('excluded' if floor>outward else 'unresolved')
            if kind!='secondary':assert state=='exists'
            if state=='exists':members[rule].add(name)
            a,b,economy=fees[name]
            cells.append(dict(portfolio=name,rule=rule,asset=asset,source=job,scope=kind,
               national_L=v.L4,national_U=v.U4,conditional_L=floor,conditional_U=hi,
               inward=inward,outward=outward,gap_pct=100.*(1.-v.L4/hi),decision=state,
               G_source=economy,G_L=a,G_U=b,G_gap_pct=100.*(1.-a/b)))
    assert len(cells)==16 and members['Y']|members['N']==set(locations)
    members['both']=members['Y']&members['N']
    assert {'A','N'}<=members['both']
    diffs=[];spread=[]
    for rule,s in members.items():
        rows=[]
        for i,j in combinations(sorted(s),2):
            a,b,c=fees[i];d,e,f=fees[j]
            assert locations[i]!=locations[j]
            lo=a-e;up=b-d
            same=lo<=0.<=up
            rows.append(dict(sample=rule,first=i,second=j,lower_difference=lo,upper_difference=up,
                 minimum_absolute=max(0.,lo,-up),maximum_absolute=max(abs(lo),abs(up)),
                 separated=not same,asset_A=locations[i],asset_B=locations[j],physical_A=c,physical_B=f))
        diffs.extend(rows)
        L=max(x['minimum_absolute'] for x in rows);U=max(x['maximum_absolute'] for x in rows)
        assert abs(L-max(0.,max(fees[i][0] for i in s)-min(fees[i][1] for i in s)))<.00001
        hi=max(s,key=lambda j:(fees[j][0],j));lo=min(s,key=lambda j:(fees[j][1],j))
        spread.append(dict(sample=rule,observations=len(s),comparisons=len(rows),separated=sum(q['separated'] for q in rows),
            minimum_range=L,maximum_sample_range=U,higher=hi if L>0 else '',lower=lo if L>0 else '',
            histories='|'.join(sorted(s))))
    cash=[];front=[]
    for rule0 in ('S4Y','S4N'):
        t0=maximum.loc[rule0]
        assert t0.anchor=='B' and t0.physical=='B'
    y=maximum.loc['S4Y'];n=maximum.loc['S4N']
    cash.append(dict(holding='free',Y_L=y.L4,Y_U=y.U4,N_L=n.L4,N_U=n.U4,
              premium_L=max(0.,n.L4-y.U4),premium_U=n.U4-y.L4))
    for key in BASE.values():
        star={x['rule']:x for x in cells if x['portfolio']==key}
        ylo,yhi,nlo,nhi=[star[rule0]['conditional_'+side] for rule0 in ['Y','N'] for side in ['L','U']]
        a=max(0.,nlo-yhi);b=nhi-ylo
        assert a<=b+.000001 and star['Y']['G_source']==star['N']['G_source']
        cash.append(dict(holding=key,Y_L=ylo,Y_U=yhi,N_L=nlo,N_U=nhi,
                 premium_L=a,premium_U=b,G_difference=0.,regret_difference=0.,
                 correction_change_L=-b,correction_change_U=-a,asset=star['Y']['asset']))
        lower=[];upper=[]
        for rule0 in ('Y','N'):
            z=star[rule0]
            lo=max(0.,1.-(min(z['national_U'],z['conditional_U'])+.01)/z['conditional_L'])
            hi=max(0.,1.-(z['national_L']-.01)/z['conditional_U'])
            assert lo<=hi+.000001 and ((hi<=.001)==(z['decision']=='exists'))
            lower.append(lo*100.);upper.append(hi*100.)
        front.append(dict(portfolio=key,Y_low=lower[0],N_low=lower[1],joint_low=max(lower),
             Y_high=upper[0],N_high=upper[1],joint_high=max(upper),
             verified_010=max(upper)<=.10,asset=star['Y']['asset']))
    output(cash,folder,'allocation_premium');output(front,folder,'common_tolerance')
    tolerances={q['portfolio']:q for q in front}
    joint=[]
    for one,two in combinations(sorted(locations),2):
        f1=tolerances[one];f2=tolerances[two]
        l1,u1,_=fees[one];l2,u2,_=fees[two]
        low=max(f1['joint_low'],f2['joint_low']);upper=max(f1['joint_high'],f2['joint_high'])
        bound0=max(0.,l1-u2,l2-u1)
        joint.append(dict(first=one,second=two,lower_pct=low,sufficient_pct=upper,
             higher=one if l1>u2 else (two if l2>u1 else ''),lower=two if l1>u2 else (one if l2>u1 else ''),
             cost_gap_L=bound0,cost_gap_U=max(u1-l2,u2-l1),separated=bound0>0.,within_010=upper<=.10))
    assert len(joint)==28
    output(sorted(joint,key=lambda t:(t['sufficient_pct'],t['first'],t['second'])),folder,'joint_ordering')
    output(cells,folder,'eight_eligibility')
    output(diffs,folder,'eight_differences')
    output(spread,folder,'eight_spread')
    print('common eligibility',sorted(members['both']),'candidate histories',len(locations),flush=True)
if __name__=='__main__':generate(Path(sys.argv[1]))
