"""Compare the 2030 decision for each recipient without pooling objective domains.
Record G on each issued reference's asset schedule. A free lower bound is admissible in
the conditional problem, but evidence of the conditional calculation is checked separately."""
from panel import *
from functools import lru_cache
CHOICES=('n','w','bhalf','rhalf','b75','ccfast','ccslow','cg')
OWNERS={'A':'A','B':'B','E':'adjacentClean'}
def assert_source(book,env,p,src,day):
    i=book.points.loc[src];x=book.points.loc[p.hi]
    assert i['lock_'+str(day)]==x['lock_'+str(day)] and x.matrix==env
    q=book.bounds[book.bounds.source==p.lo].iloc[0]
    assert q.matrix==env and abs(cny(q.lower_kCNY)-p.L)<1.e-6
    if q.scope!='free':
        assert 0<q.through<=(day-2025)//5
        assert q.path_sha==i['lock_'+str(2025+5*q.through)]
    assert p.L<=p.U+.00001
    assert abs(cny(x.obj_kCNY)-p.U)<1.e-5
    prior=cal(src);new=cal(p.hi)
    assert np.array_equal(prior.year.values,new.year.values)
    n=(day-2025)//5+1
    for label in ['y','r','capacity']:
        assert abs(prior[label].values[:n]-new[label].values[:n]).max()<1.e-5
    return information(p.hi)
def anchors(b,folder):
    out=[]
    for k in names:
        tag=joint(k);src=b.points.loc[tag]
        ref=js(R/tag/'reference.json');s=information(tag)
        assert src.matrix==tag and ref['solution']==sha(R/tag/'solution.npz')
        o=b.expense(tag,tag);g=b.expense(tag)
        r=assert_source(b,tag,o,tag,2060)
        assert s['core_sha']==r['core_sha'] and s['net_sha']==r['net_sha'] and r['path_sha']==src.path_sha
        c=b.bounds
        f=c[(c.matrix==tag)&(c.path_sha==src.path_sha)&(c.through==7)&(c.scope=='fixed')]
        ok=len(f)>0
        assert ok==b.conditional_run(tag,src.path_sha)
        srcobj=cny(src.obj_kCNY)
        assert o.U<=srcobj+.000001 and o.L>=g.L-1.e-6
        out.append(dict(key=k,domain=tag,issued_vector=ref['chosen'],tariff_sha=ref['solution'],asset=src.path_sha,
              issued_cost=srcobj,issued_gap_pct=100.*(1-g.L/srcobj),reoptimized_lower=o.L,reoptimized_upper=o.U,
              L_source=o.lo,U_source=o.hi,fixed_bound_present=ok,number_fixed=len(f),
              conditional_gap_pct=o.gap,best_fixed=f.loc[f.lower_kCNY.idxmax(),'source'] if ok else None,
              saved_L=max(0.,srcobj-o.U),saved_U=srcobj-o.L,free_L=g.L,free_U=g.U,
              regret_L=max(0.,o.L-g.U),regret_U=o.U-g.L))
    output(out,folder,'issued_redispatch')
    return sum(v['fixed_bound_present'] for v in out)
def report(folder):
    b=Evidence(folder);s=b.points
    assert s.loc['A'].lock_2030==s.loc['N'].lock_2030
    count=anchors(b,folder);catalogue=[];contrasts=[];miss=[]
    for k in CHOICES:
        env=joint(k);g=b.expense(env);z={}
        for label,src in OWNERS.items():
            stamp=s.loc[src].lock_2030
            spec=b.bounds
            attest=spec[(spec.matrix==env)&(spec.scope=='partial')&(spec.through==1)&(spec.path_sha==stamp)]
            trials=s[(s.matrix==env)&(s.lock_2030==stamp)]
            if not len(attest) or not len(trials):
                miss.append(dict(key=k,prior=label,domain=env,partial_bounds=len(attest),candidates=len(trials)))
                continue
            v=b.expense(env,trials.obj_kCNY.idxmin(),1)
            record=assert_source(b,env,v,src,2030)
            assert record['core_sha']==information(env)['core_sha'] and record['net_sha']==information(env)['net_sha']
            q=total(v.hi)
            check=attest.loc[attest.lower_kCNY.idxmax(),'source']
            z[label]=v
            catalogue.append(dict(key=k,domain=env,prior=label,origin=src,commitment=stamp,through=2030,
                L=v.L,U=v.U,U_source=v.hi,L_source=v.lo,partial_evidence=check,gap_pct=v.gap,
                free_L=g.L,free_U=g.U,free_L_source=g.lo,free_U_source=g.hi,loss_L=max(0.,v.L-g.U),loss_U=v.U-g.L,
                q_2030=q['q_2030'] if 'q_2030' in q else cal(v.hi).q.iloc[1],duty_2030=q['utilization_2030'],
                lines_2030=int(q['y_2030']),capacity_2030=q['capacity_2030'],AF_future=q['af_supply'],
                capture_early=q['capture_by2045'],capture=q['physical'],biomass_credit=q['credit'],
                budget_slack=q['budget_slack'],terminal_slack=q['terminal_slack']))
        if 'A' not in z:continue
        for prior in ('B','E'):
            if prior not in z:continue
            q,v=z[prior],z['A'];low=v.L-q.U;hi=v.U-q.L
            assert hi>=low-.0001
            contrasts.append(dict(key=k,domain=env,benchmark=prior,through=2030,scope='A minus '+prior,
                signed_L=low,signed_U=hi,candidate=v.U-q.U,
                identified='higher' if low>.0001 else ('lower' if hi<-.0001 else 'unresolved'),
                first_L=q.lo,first_U=q.hi,second_L=v.lo,second_U=v.hi))
    if catalogue:output(catalogue,folder,'early_information')
    if contrasts:output(contrasts,folder,'early_comparison')
    output(pd.DataFrame(miss,columns=['key','prior','domain','partial_bounds','candidates']),folder,'pending_early')
    print('issued asset assessments',count,'of',len(names),'early environments',len(catalogue),'contrasts',len(contrasts))
if __name__=='__main__':report(Path(sys.argv[1]))
