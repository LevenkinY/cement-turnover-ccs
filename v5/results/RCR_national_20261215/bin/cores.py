"""Report common surviving sets and identity uncertainty, always respecting the sampled order.
Intersections are sample statistics. They are not universal optimality certificates."""
from panel import *
def coverage(label,paths):
    out=[];groups=[];sets=[]
    for y in YEARS[1:]:
        m={n:assets(k).loc[y] for n,k in paths.items()}
        universe=next(iter(m.values()))
        assert all(universe.index.equals(t.index) and np.allclose(universe.cap,t.cap,atol=1.e-8,rtol=0.) for t in m.values())
        v=np.array([q.y.values>.5 for q in m.values()])
        count=v.sum(axis=0);whole=count==len(paths);union=count>0
        out.append(dict(ensemble=label,year=y,n=len(paths),path_list='|'.join(paths.values()),shared_count=int(sum(whole)),union_count=int(sum(union)),
                   partial_count=int(sum(union&~whole)),shared_Mtpa=universe.cap[whole].sum(),union_Mtpa=universe.cap[union].sum(),
                   jaccard=universe.cap[whole].sum()/universe.cap[union].sum()))
        for n,df in m.items():
            current=df.y>.5;sz=df.cap
            q=df.q;fv=df.af_bio+df.wst;cc=df.k_ccs
            groups.append(dict(ensemble=label,year=y,slot=n,point=paths[n],active=int(current.sum()),capacity_Mtpa=sz[current].sum(),
                               active_shared_pct=100.*sum(whole)/sum(current),capacity_shared_pct=100.*sz[whole].sum()/sz[current].sum(),
                               output_shared_pct=100.*q[whole].sum()/q.sum(),fuel_shared_pct=100.*fv[whole].sum()/fv.sum() if fv.sum()>0. else None,
                               capture_design_shared_pct=100.*cc[whole].sum()/cc.sum() if cc.sum()>1.e-5 else None))
        frame=pd.DataFrame(dict(plant_id=universe.index.values,year=y,ensemble=label,capacity_Mtpa=universe.cap.values,active_count=count,active_in_all=whole))
        sets.append(frame[union])
    return out,groups,sets
def summarize(folder):
    b=Evidence(folder);s=b.points
    inputs={'demand_frozen':{'slow':joint('hi'),'medium':'B','deep':joint('lo')},
      'demand_best':{'slow':b.expense(joint('hi')).hi,'medium':b.expense('B').hi,'deep':b.expense(joint('lo')).hi},
      'demand_same_relative':{'slow':joint('relhi'),'medium':'B','deep':joint('rello')},
      'old_Y_replications':{'A':'Y_A','I':'Y_I','K':'Y_K'},
      'allocation_rules':{'Y':'Y_A','N':'N_N'},
      'matched_anchors':{'B':'B','C':'C','H':'seedCenter'}}
    e=endpoint_alts()
    if e:inputs['matched_anchors']['E']=e[0][1]
    if all(b.expense(joint(k)) for k in ('xhi','x','xlo')):
        inputs['demand_no_pace_frozen']={'slow':joint('xhi'),'medium':joint('x'),'deep':joint('xlo')}
        inputs['demand_no_pace_best']={n:b.expense(joint(k)).hi for n,k in [('slow','xhi'),('medium','x'),('deep','xlo')]}
        inputs['both_paces_frozen']={**inputs['demand_frozen'],**{'no_cap_'+key:x for key,x in inputs['demand_no_pace_frozen'].items()}}
    for tag,threshold,key in [('B',.010,'real_one_percent'),('check_Y',.001,'pool_one_per_mille'),('check_N',.001,'uniform_one_per_mille')]:
        e=b.expense(tag)
        relevant=s[(s.matrix==tag)&(s.obj_kCNY<=e.L*1.e5/(1.-threshold))].sort_values('obj_kCNY')
        # The exchange experiment is mechanically assigned and reported separately.
        relevant=relevant[~relevant.job.str.startswith('swap')]
        points=relevant.drop_duplicates('path_sha').job.to_list()
        assert all(1.-e.L/total(p)['obj']<=threshold+1.e-12 for p in points)
        if len(points)>1:inputs[key]={v:v for v in points}
    high=['pool_one_per_mille','uniform_one_per_mille']
    if all(k in inputs for k in high):
        seen=set();unique={}
        for k in high:
            for label,point in inputs[k].items():
                mark=s.at[point,'path_sha']
                if mark in seen:continue
                unique[label]=point;seen.add(mark)
        inputs['both_rules_qualified']=unique
    out=[];g=[];sets=[];shift=[]
    for k,v in inputs.items():
        if not set(v.values()).issubset(s.index):continue
        a,more,r=coverage(k,v);out+=a;g+=more;sets+=r
        for u,w in combinations(v.values(),2):
            shift.extend(movement(u,w,k))
    output(out,folder,'common_sets');output(g,folder,'common_contribution')
    output(pd.concat(sets,ignore_index=True),folder,'common_membership')
    output(shift,folder,'within_ensemble_differences')
    print(pd.DataFrame(out).query('year==2060')[['ensemble','n','shared_count','union_count','shared_Mtpa','jaccard']].round(4).to_string(index=False))
if __name__=='__main__':summarize(Path(sys.argv[1]))
