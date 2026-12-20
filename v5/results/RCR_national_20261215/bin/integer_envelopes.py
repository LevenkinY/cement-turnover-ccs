"""Conservative aggregation of extra integer timing bounds and the valid LP envelopes.
The two assets must agree and each monetary ceiling must cover the entire set to which it applies.
"""
from panel import *
from integer_timing import REG
def merge(output_folder):
    def dataset(n):return pd.read_csv(output_folder/(n+'.csv'),keep_default_na=False,na_values=[''])
    portfolio=dataset('review_cases').set_index('key')
    src=dataset('pairs').set_index('series')
    out=[];caps={}
    for side,branch,file in [('P','integer_timing','timelimit.json'),('G','physical_timing','physical_time.json')]:
        for ticket in sorted((W/'cert'/branch).glob('*.json')):
            s=js(ticket);d=s['domain'];k=d['key'];job=s['job']
            assert k in REG and d['lock']==23175 and d['through']==7
            r=portfolio.loc[k];p=src.loc[r.series]
            assert r.chosen_y_r==d['path_sha']==p.plan_path
            assert s['matrix']==sha(R/job/'summary.json') and s['original']==sha(R/job/file)
            trial=js(R/job/'summary.json');stored=js(R/job/file)
            assert trial['domain']==d and trial['status']==s['status'] and trial['status'] in (1,8)
            assert trial['inc_sha']==sha(R/job/'inc.npz') and stored['run']==s['matrix']
            assert max(s['residual'].values())<=1.e-6 and s['native_lower']==trial['lb']
            assert d['core_sha']==origin(d['matrix']) and d['prior_vector']==sha(R/d['source']/'solution.npz')
            c=information(d['source'])
            assert c['matrix']==d['matrix'] and c['pass_check'] and c['path_sha']==d['path_sha']
            assert abs(c['obj']-d['start_money'])<.01
            if side=='P':
                assert d['matrix']==r.planner==p.planner and d['source']==REG[k]
                label='max2045';lower=p.plan_L;high=p.plan_U
                bound=(1000.-math.floor(trial['lb']))/1.e6
                assert d['source_capture']<=bound+.0001 and s['candidate']<=bound+.0001
                assert d['sense']=='negative tonnes'
            else:
                assert d['matrix']==r.physical==p.real and c['net_sha']==d['supply_hash']
                assert d['prior_plan']==sha(R/REG[k]/'solution.npz') and s['blocks']==420
                label='min2045';lower=p.replay_L;high=p.replay_U
                bound=max(0.,math.floor(trial['lb'])-1000.)/1.e6
                assert d['source_capture']>=bound-.0001 and s['candidate']>=bound-.0001
                assert d['sense']=='positive tonnes'
            assert 0.<lower<=high and d['cap']>high*1.e5/.999
            assert abs(bound-s['timing_bound'])<1.e-7
            assert s['cost']<=d['cap']+.1 and s['cost']>=1.e5*lower-.1
            assert (k,side) not in caps;caps[k,side]=bound
            out.append(dict(key=k,side=side,metric=label,job=job,matrix=d['matrix'],asset=d['path_sha'],
                source=d['source'],status=s['status'],candidate_fee=s['cost']/1.e5,
                actual_L=lower,actual_U=high,ceiling=d['cap']/1.e5,source_capture=d['source_capture'],
                signed_optimistic_t=trial['lb'],outward_t=1000,bound=bound,candidate_Mt=s['candidate'],
                qualifies=(s['cost']*.999+1000.<=lower*1.e5),residual=max(s['residual'].values()),
                receipt=sha(ticket),matrix_hash=trial['problem_sha']))
    if out:output(out,output_folder,'integer_capture_checks')
    return caps
def summary(folder,rows,limits):
    if not limits:return
    frame=pd.DataFrame(rows)
    items=[]
    for k in REG:
        t=frame[(frame.key==k)&(frame.basis_points==10)].iloc[0]
        assert abs(t.relaxed_lower-t.relaxed_plan-t.increment_LP)<.000001
        items.append(dict(key=k,series=t.series,asset=t.asset,plan_outer=t.relaxed_plan,
              plan_integral=limits.get((k,'P')),plan_final=t.plan_upper,actual_outer=t.relaxed_lower,
              actual_integral=limits.get((k,'G')),actual_final=t.replay_lower,
              increment_before=t.increment_LP,increment_after=t.increment_lower,
              improved=t.increment_lower>t.increment_LP+.000001,required=t.required))
    output(items,folder,'timing_integer_comparison')
