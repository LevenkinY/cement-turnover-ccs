"""All comparable cells of the two-by-two rule exchange, conditional on a fixed y,r history."""
from panel import *
start_dir=Path.cwd()
from rule_exchange import PINS
os.chdir(start_dir)
from physics import maxflow,compress,geometry
def diagnostic(name):
    h=information(name)
    tag=h['matrix'];p=js(F/tag/'meta.json')
    parent=p['parent'];meta=js(F/parent/'meta.json')
    assert meta['fleet']==p['fleet'] and meta['theta']==p['theta']
    folder=W/'cross_rules'/sha(__file__)[:16]/name
    record=folder/'certificate.json'
    if record.is_file():
        q=js(record)
        assert q['signature']==h['x_digest'] and q['network']==meta['net_sha'] and q['source']==sha(__file__)
        return q
    loads=lineframes(name);source=F/parent/'net.npz'
    assert sha(source)==meta['net_sha']
    with np.load(source) as z:ports=range(meta['port_start']['419']+1+len(z['D419_kilns']))
    a=SimpleNamespace(net=source,meta=meta,ports=ports);S=0.;Q=0.;res=0.;count=0;rows=[]
    for g in blocks(a):
        use=loads[g.t].loc[g.kilns]
        x=use.af_bio if g.fuel=='bio' else use.wst
        planned=np.maximum(0.,x.values)
        status=(use.y.to_numpy()>.5)
        assert planned[~status].max(initial=0.)<1.e-6
        live=np.flatnonzero(status[g.kiln])
        cell,k,amount=compress(g,live)
        y,error=maxflow(cell,k,amount,planned)
        factor=meta['periods'][str(YEARS[g.t])]/1.e3
        S+=y*factor;Q+=planned.sum()*factor;count+=1
        rows.append(dict(t=g.t,province=g.p,channel=g.fuel,paid=planned.sum(),maxflow=y,error=error,weight=factor*1.e3))
        res=max(res,error)
    close(Q,total(name)['af_supply'],.00001)
    assert count==420 and res<1.e-5 and Q>0.
    folder.mkdir(exist_ok=True,parents=True);output(rows,folder,'by_block')
    q=dict(signature=h['x_digest'],network=meta['net_sha'],source=sha(__file__),n=count,total=Q,max_delivery=S,
           deficit=100*(1.-S/Q),flow_error=res,point=name)
    dump(record,q)
    return q
def table(folder,strict=False):
    b=Evidence(folder);s=b.points;cases=[];rows=[];comparisons=[]
    v=pd.read_csv(folder/'pairs.csv',keep_default_na=False)
    p=pd.read_csv(folder/'physics.csv',keep_default_na=False).set_index('series')
    for k,(y,n) in PINS.items():
        ytag=plan(k);ntag='uniform_add_'+k;target=joint(k)
        for rule,key in [('Y',y),('N',n)]:
            case=dict(key=k,source_rule=rule,source=key,same=False)
            if key not in s.index:
                cases.append(dict(**case,stage='absent source'));continue
            signed=pathr(key);param=js(F/ytag/'contract.json')
            assert js(F/ntag/'contract.json')=={**param,'mode':'per_clinker'}
            pair={};q=s[s.path_sha==signed]
            for policy,model in [('Y',ytag),('N',ntag)]:
                ix=q[q.matrix==model]
                if ix.empty:continue
                label=b.expense(model,ix.job.iloc[0])
                if not label or not b.conditional_run(model,signed):continue
                point=label.hi;id0=total(point)
                w=diagnostic(point)
                assert abs(id0['af_supply']-w['total'])<1.e-5
                candidates=v[(v.planner==model)&(v.plan_path==signed)]
                for cand in candidates.itertuples(index=False):
                    if cand.plan==point:close(w['deficit'],p.loc[cand.series,'unserved_pct'],.00001)
                mark=dict(key=k,source_rule=rule,source=key,asset_path=signed,policy=policy,matrix=model,solution=point,
                        cost_lower=label.L,cost_upper=label.U,cost_gap_pct=label.gap,quantity=w['total'],
                        strongest_lower=label.lo,lower_scope=label.bound_kind,
                        eligible_credit=id0['credit'],early_capture=id0['capture_by2045'],attainable=w['max_delivery'],
                        delivery_failure_pct=w['deficit'],maxflow_error=w['flow_error'],parent=target)
                pair[policy]=mark;rows.append(mark)
            if len(pair)<2:
                cases.append(dict(**case,stage='missing paired estimate'));continue
            a=pair['Y'];c=pair['N'];close(a['quantity'],c['quantity'],.0001)
            # N implies the two annual equalities at fixed national clinker, so the optimal N bill cannot be lower.
            L=max(0.,c['cost_lower']-a['cost_upper']);U=c['cost_upper']-a['cost_lower']
            assert L<=U+.0001
            completions=set(v[(v.real==target)&(v.plan_path==signed)].replay)
            if k=='hg':
                infeasible=set(pd.read_csv(folder/'infeasible.csv').proof_path)
                if (folder/'neutral_terminal_test.csv').exists():
                    data=pd.read_csv(folder/'neutral_terminal_test.csv');infeasible.update(data.loc[data.proof,'y_r'])
                status='certified infeasible' if signed in infeasible else 'pending implementation'
            else:status='verified' if completions else 'pending implementation'
            case.update(stage=status,same=len({s.loc[v,'path_sha'] for v in [y,n] if v in s.index})==1)
            cases.append(case)
            comparisons.append(dict(key=k,source_rule=rule,source=key,asset_path=signed,Y=a['solution'],N=c['solution'],
                 premium_L=L,premium_U=U,unserved_Y=a['delivery_failure_pct'],unserved_N=c['delivery_failure_pct'],
                 reduction_pp=a['delivery_failure_pct']-c['delivery_failure_pct'],
                 planned_capture_change=c['early_capture']-a['early_capture'],status=status,
                 real='|'.join(sorted(completions))))
    if strict:
        assert len(comparisons)==14 and len(rows)==28
        assert all(x['stage'] in ('verified','certified infeasible') for x in cases)
    output(cases,folder,'cross_rule_coverage')
    if rows:output(rows,folder,'cross_rule_costs')
    if comparisons:output(comparisons,folder,'cross_rule_changes')
    print('complete conditional cells',len(rows),'of 28','paired',len(comparisons))
if __name__=='__main__':table(Path(sys.argv[1]).resolve(),'strict' in sys.argv[2:])
