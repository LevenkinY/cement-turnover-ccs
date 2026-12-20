"""Signed cost changes of policy bundles, including the 2x2 controls.
Use interval arithmetic. Never infer signs from two incumbent estimates or compare unmatched domains."""
from readout import *
from itertools import combinations
factories=[
    ('Budget × credit','S4Y','w','n','wn'),
    ('Slower contraction × exit limit removal','S4Y','hi','x','xhi'),
    ('Deeper contraction × exit limit removal','S4Y','lo','x','xlo'),
    ('Biomass × RDF collection radius','S4Y','b75','r30km','rad'),
    ('RDF map × roster exclusion','S4Y','rdf','drop','rd')]
def levels(y):
    if y is None:return {}
    return {key:(float(y[low]),float(y[high])) for key,low,high in
            [('free_real','L1','U1'),('free_planning','L4','U4'),('actual_commitment','L5','U5'),
             ('regret','loss_L','loss_U'),('correction','correction_L','correction_U')]
            if low in y and high in y and y[low]!='' and y[high]!=''}
def contrast(inter,keys,coeff):
    assert len(keys)==len(coeff) and len(set(keys))==len(keys)
    records=[]
    for m in ['free_real','free_planning','actual_commitment','regret','correction']:
        if not all(k in inter and m in inter[k] for k in keys):continue
        L=sum(c*(inter[k][m][0] if c>0 else inter[k][m][1]) for k,c in zip(keys,coeff))
        U=sum(c*(inter[k][m][1] if c>0 else inter[k][m][0]) for k,c in zip(keys,coeff))
        assert L<=U+.00001
        records.append(dict(object=m,L_100M=L,U_100M=U,L_bn=L/10.,U_bn=U/10.,
                         sign='increase' if L>1.e-6 else 'decrease' if U < -1.e-6 else 'unresolved'))
    return records
def effects(folder):
    tab=read(folder,'review_cases').set_index('key',drop=False)
    inter={k:levels(w) for k,w in tab.iterrows()}
    changes=[];joint=[];flows=[]
    for j in KEYS:
        for rec in contrast(inter,['S4Y',j],[-1.,1.]):changes.append(dict(base='S4Y',intervention=j,**rec))
    for baseline,key in [('lo','rello'),('hi','relhi'),('yr10','yr15'),('ce','cg'),('b75','rad'),('r30km','rad'),
                ('xlo','xhi'),('w','wn'),('n','wn'),('lo','xlo'),('hi','xhi'),('r30','r50'),('ccfast','ccslow')]:
        for rec in contrast(inter,[baseline,key],[-1.,1.]):changes.append(dict(base=baseline,intervention=key,**rec))
    for label,base,first,second,both in factories:
        names=[base,first,second,both];coeff=[1,-1,-1,1]
        for rec in contrast(inter,names,coeff):
            joint.append(dict(comparison=label,base=base,first=first,second=second,joint=both,**rec))
        if not all(tab.at[n,'status']=='verified' for n in names):continue
        a=tab.loc[names]
        for field in ['removed','gained','active_reference','active_chosen','symmetric_count','capacity_removed_Mtpa',
                'planned_Mtce','realized_Mtce','after_loss_Mtce','after_loss_pct','credit_decline_Mt','extra_physical_capture_Mt',
                'planned_early_Mt','replay_early_Mt','early_change_Mt','required_early_Mt','budget_slack_Mt','terminal_slack_Mt']:
            vals=a[field].to_numpy(dtype=float)
            flows.append(dict(comparison=label,metric=field,base=vals[0],first=vals[1],second=vals[2],joint=vals[3],
                     first_given_baseline=vals[1]-vals[0],first_given_second=vals[3]-vals[2],
                     interaction=float(vals@np.array(coeff))))
    output(changes,folder,'policy_cost_intervals');output(joint,folder,'interactions_cost');output(flows,folder,'interactions_incumbents')
    paired=read(folder,'transplanted')
    if not len(paired):return
    lookup={(r['case'],r.trajectory):r for _,r in paired.iterrows()}
    levels_held=lambda r:(float(r.lower),float(r.upper))
    matched=[];pc=read(folder,'pairs').set_index('series').loc['Y']
    for k in ['w','n','yr10','yr15','noTV','u10','u40']:
        if not ((k,'A') in lookup and (k,'B') in lookup):continue
        a,b=(lookup[(k,n)] for n in ('A','B'))
        L=a.lower-b.upper;U=a.upper-b.lower
        rec=dict(key=k,A=a.source,B=b.source,A_minus_B_L=L,A_minus_B_U=U,shift_vs_main_L=L-pc.fixed_G_U,shift_vs_main_U=U-pc.fixed_G_L)
        for field in ['af_supply','credit','capture_by2045','physical','budget_slack','terminal_slack']:
            rec['A_'+field]=total(a.source)[field];rec['B_'+field]=total(b.source)[field]
        matched.append(rec)
    output(matched,folder,'same_commitments')
    print('cost contrasts',len(changes),'two-way',len(joint),'fixed commitments',len(matched),flush=True)
if __name__=='__main__':effects(Path(sys.argv[1]))
