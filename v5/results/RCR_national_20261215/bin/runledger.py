"""Read-only inventory of solver runs, incumbents, and eligible bounds.
The only paths admitted to the paper-level tables are independently verified original-domain vectors.
Raw MIP-gap columns describe only the solve that produced them. A proposal or a freeze has no usable lower bound."""
from ledger import *
from cases import *
from collections import defaultdict
import re
def num(v):
    if v is None:return None
    if not math.isfinite(float(v)) or abs(float(v))>1.e16:return None
    return float(v)
def delta(u,l):return 100.*(1.-l/u) if u and l and u>0. else None
def timing(s,folder):
    raw=(folder/'solver.log').read_text(errors='replace') if (folder/'solver.log').exists() else ''
    is_mip=s.get('ismip',True);solver=s.get('solver','Gurobi')
    warm='was accepted' in raw and 'Initial MIP solution' in raw or 'Loaded user MIP start' in raw or s.get('warm_accepted_s') is not None
    timed=s.get('warm_accepted_s') if warm else s.get('candidate_s')
    first=None;event='no observed feasible point' if not s.get('solutions') else 'not timed'
    if not is_mip:event='continuous relaxation'
    elif timed is not None:first=float(timed);event='accepted start' if warm else 'incumbent callback'
    elif warm:event='accepted before first timed node'
    until=[];trace=[];cutoff=None
    if (folder/'progress.csv').exists():
        with (folder/'progress.csv').open() as f:
            for row in csv.DictReader(f):
                try:
                    sec=float(row.get('s') or row.get('seconds'))
                    u=num(row.get('upper') or row.get('best') or None)
                    l=num(row.get('lower') or row.get('bound') or None)
                    if first is None and not warm and row.get('event') in ('candidate','sol'):
                        first=sec;event='incumbent callback'
                    if u is not None and abs(u)>1.e-7:until.append(sec)
                    if is_mip and (u is not None or l is not None):trace.append(dict(seconds=sec,kind='callback',native_event=row.get('event'),native_upper=u,native_lower=l,native_pct=delta(u,l) if u and l and u>=l else None,nodes=num(row.get('nodes') or None)))
                except (TypeError,ValueError):pass
    if is_mip and solver=='COPT':
        for line in raw.splitlines():
            f=line.split()
            if len(f)<8 or not f[-1].endswith('s') or f[0] in ('Max','Best'):continue
            try:
                sec=float(f[-1][:-1]);u=float(f[-3]);l=float(f[-4])
                nodes=float(f[1] if f[0] in ['H','R','*'] else f[0])
                if not f[-2].endswith('%') and f[-2]!='--':continue
            except ValueError:continue
            if num(u) is not None:until.append(sec)
            trace.append(dict(seconds=sec,kind='rounded solver log',native_event='node',native_upper=num(u),native_lower=num(l),native_pct=delta(u,l) if u>0 else None,nodes=nodes))
    if is_mip:
        trace.append(dict(seconds=s.get('seconds'),kind='terminal',native_event='stop',native_upper=num(s.get('ub')),native_lower=num(s.get('lb')),native_pct=100*s['gap'] if s.get('gap') is not None else None,nodes=s.get('nodes')))
    if first is None and until and s.get('solutions') and is_mip:
        cutoff=min(until)+(1. if solver=='COPT' else 0.)
        if not warm:event='first visible incumbent by this time'
    if not warm and not s.get('solutions') and s.get('candidate_s') is not None:event='callback candidate, no accepted solution'
    if solver=='HiGHS':stop=s['status_message']
    elif solver=='COPT':
        vals=re.findall(r'^(?:MIP status\s*:|Status:|Solution status\s*:)\s*(.*)',raw,flags=re.M)
        stop=' / '.join(v.split('  ')[0].strip() for v in vals[-2:])
        if not stop:stop={1:'solver tolerance',2:'infeasible',8:'time limit'}.get(s['status'],'solver status '+str(s['status']))
    else:stop={2:'solver tolerance',3:'infeasible',8:'node limit',9:'time limit',11:'interrupted',15:'feasible objective target',17:'memory limit'}.get(s['status'],'solver status '+str(s['status']))
    note=''
    if folder.name=='recheck_gPrimeNG':
        assert solver=='Gurobi' and s['status']==9 and s['domain']['lock']==23175
        note='Process paused for relocation on 15 Dec 2026 at 13:35:44 CST and resumed at 13:53:23 CST. Solver runtime includes the interruption.'
    return dict(accepted_warm=warm,first_seconds=first,first_by_seconds=cutoff,first_basis=event,termination=stop,runtime_note=note),trace
def origin(k):
    if k=='B':return js(B/'proof.json')['core']
    return js(F/k/'meta.json')['core_sha']
def source_basis(name):
    return js(OUT/name/'checks.json')
def eligibility(k,s):
    d=s.get('domain') or {};mode=d.get('kind',d.get('mode','unknown'))
    tag=d.get('matrix',d.get('tag',''))
    if mode=='coupled_near_lower':return 'joint near-optimal certificate',None
    if mode=='universal_physical':return 'physical bound over planner set',None
    if mode=='free_near_minimum_fuel':return 'fuel bound over true set',None
    if mode=='terminal_over_planner_set':return 'terminal compatibility bound',None
    if mode=='fixed_dispatch_set':return 'physical bound over fixed near-optimal dispatches',None
    if mode=='tight_planner_set':return 'sharpened physical bound over planner set',None
    if mode=='policy_set':return 'policy-specific joint near-optimal certificate',None
    if mode=='negative_component':return 'national annual balance diagnostic',None
    if mode=='treatment_placement':return 'fixed intermediate treatment balance',None
    if mode=='sign_restriction':return 'fixed-portfolio cost and sign check',None
    if mode=='portfolio_membership':return 'conditional test of eligibility under the uniform rule',None
    if mode=='other_rule_eligibility':return 'central portfolio under the alternative rule',None
    if mode=='roster_eligibility_followup':return 'feasibility search near cross-rule threshold',None
    if mode=='portfolio_credit':return 'eligible biomass credit over a cost-bounded set',None
    if mode=='national_planner_floor':return 'independent continuous bound on the national planning objective',None
    if mode in ('terminal_distance_prices','terminal_cost_prices'):return 'row price proposal for the separate terminal-capacity problem',None
    if mode=='fuel_treatment_alignment':return 'fuel and treatment association bound',None
    if mode=='planner_set_carbon':return 'physical response to any near-optimal plan',None
    if mode=='asset_distance':return 'distance between low-cost asset sets',None
    if mode=='enhanced_time_floor':return 'strengthened early capture test',None
    if mode=='integer_early_envelope':return 'integer upper bound for planned capture through 2045',None
    if mode=='integer_physical_envelope':return 'integer lower bound for capture with the actual supply network',None
    if mode=='heat_witness':return 'fuel quantity witness under fixed binaries',None
    if mode=='balance_multiplier':return 'auxiliary price construction for original balance bound',None
    if mode=='planner_response':return 'supplementary planner dual for coupled bound',None
    if mode in ('fixed_cost_component','delivery_alternative'):return {'fixed_cost_component':'cost component conditional on near-optimal dispatch','delivery_alternative':'assignment feasibility diagnostic'}[mode],None
    lock=d.get('lock',0);status=s.get('status')
    if mode in ('candidate_only','primal_only','mean') or mode.startswith('seedLP_'):return 'search only',None
    if not tag or mode not in ('lower','exact','priced_projection','strengthened_planner'):return 'unclassified',None
    if mode=='strengthened_planner':
        assert not lock and d['asset_choices']==23175 and d['extra']>=d['tight_plan']>0 and s.get('ismip')
    assert d['core_sha']==origin(tag),(k,d)
    scope=('partial' if d.get('through',7)<7 else 'fixed') if lock else 'free'
    if lock:assert d['path_sha']
    if not s.get('ismip',True):
        cert=R/k/'certificate.json';local=W/'cert'/('bounds_'+k+'.json')
        if (not cert.exists() or not local.exists()):return scope+' LP pending dual replay',None
        a=js(cert);b=js(local)
        assert d==a['domain']==b['domain'] and s['pi_sha']==a['pi_sha']==b['source_pi_sha']
        assert b['adopted']<=a['lower'] and a['model']==s['problem_sha']
        from box_values import final
        amount=final(k,b['adopted'])
        return scope+(' dual with physical bounds' if amount>b['adopted'] else ' dual'),amount
    if mode=='priced_projection' and not (R/k/'envelope.json').exists():return scope+' decomposition incomplete',None
    ok=status in ((1,8) if s.get('solver')=='COPT' else (2,8,9,17))
    value=num(s.get('lb'))
    if not ok or value is None or value<=0:return scope+' no admissible positive bound',None
    if s.get('solutions') and value>s['ub']+.1:raise ValueError(k+' inconsistent upper')
    return scope+(' MIP' if mode=='exact' else ' outer MIP'),value
def old_material():
    return {'Y_A':PR/'selfMain','Y_B':PR/'reverse','Y_I':ST/'I1','Y_K':ST/'K2','Y_J':IY/'Yself','N_N':NE/'Nself',
            'N_Nc':IN/'Yself','Y_N':NE/'N_on_Y','N_A':NE/'A_on_N','A':PR/'main5','N':NE/'Vneutral',
            'G_I':ST/'V1','G_K':ST/'V2','G_J':IY/'Vindependent','G_Nc':IN/'Vindependent',
            'issuedC_A':NE/'A_on_C','issuedC_I':NE/'I_on_C','issuedC_K':NE/'K_on_C'}
def archived_free(books,timeline):
    resolved=[
        ('archive/Y-all',ST/'A4','check_Y','Y_A',js(ST/'verify4.json')['A4']['global_L']),
        ('archive/Nfree',NE/'Nfree','check_N','N_N',js(NE/'Nfree'/'summary.json')['lb']),
        ('archive/original_warm',NE/'free_B','B','B',js(B/'adopted.json')['lower_candidates_kCNY']['original_warm'])]
    for label,fd,tag,vector,bound in resolved:
        s=js(fd/'summary.json')
        data=pd.read_csv(fd/'progress.csv')
        memory=data.rss_GB.max();point=source_basis(vector)
        solverlog=(fd/'solver.log').read_text(errors='replace')
        version=re.search(r'Gurobi Optimizer version ([\d.]+)',solverlog)
        assert point['matrix']==tag and point['pass_check']
        if tag=='B':
            mps=s['mps'];assert mps==js(B/'adopted.json')['original']
            assert s['sol']==js(F/'check_Y'/'meta.json')['parent_sha']
            fields=['s','U_kCNY','L_kCNY','node']
            s.update(lb=s['bound'],ub=s['obj'],params=s['settings'],solutions=s['count'],
                     mem_peak_GB=s['mem_GB'],start='frozen B recheck',candidate_s=s['first_candidate_s'])
        else:
            mps=sha((ST/'S4.mps') if tag=='check_Y' else NE/'S4.mps')
            assert mps==point['core_sha'] and s['fixed']=='free'
            fields=['s','best','bound','nodes']
        assert abs(s['lb']-bound)<.001 and abs(s['ub']-point['obj'])<.01
        timed,_=timing(s,fd)
        q0=data[data.event=='candidate']
        if len(q0):
            timed.update(first_seconds=float(q0.s.min()),first_basis='first recorded incumbent callback')
        if tag=='B':timed.update(first_accepted_by_s=s['first_accepted_s'],origin_note='Independent national recheck loaded B, not its construction time')
        books.append(dict(job=label,solver='Gurobi',version=version.group(1) if version else None,
              matrix=tag,domain='exact',use='archived free MIP',status=s['status'],seconds=s['seconds'],nodes=s['nodes'],
              rss_GB=memory,mem_MB=1000.*s['mem_peak_GB'],time_limit=s['params']['TimeLimit'],threads=s['params']['Threads'],
              requested_gap=s['params']['MIPGap'],solutions=s['solutions'],native_upper_kCNY=s['ub'],native_lower_kCNY=s['lb'],
              native_pct=100.*s['gap'],eligible_lower_kCNY=bound,core_sha=point['core_sha'],matrix_sha=mps,
              warm=s['start'],fixed_count=0,summary_sha=sha(fd/'summary.json'),progress_sha=sha(fd/'progress.csv'),**timed))
        for vs in data.to_dict('records'):
            z,U,L,N=[num(vs[t]) for t in fields];gap=delta(U,L) if U and L and U>=L else None
            timeline.append(dict(job=label,interpretation='archived free MIP',seconds=z,kind='callback',
                native_event=vs['event'],native_upper=U,native_lower=L,native_pct=gap,nodes=N))
        timeline.append(dict(job=label,interpretation='archived free MIP',seconds=s['seconds'],kind='terminal',
                native_event='stop',native_upper=s['ub'],native_lower=s['lb'],native_pct=100.*s['gap'],nodes=s['nodes']))
def survey(dest):
    dest=Path(dest);dest.mkdir(exist_ok=True,parents=True);books=[];timeline=[];evidence=[];points=[]
    def item(tag,scope,via,lb,path='',through=0,kind=''):
        assert scope in ('free','fixed','partial')
        assert num(lb) and lb>0
        assert (scope=='free')==bool(not path)
        evidence.append(dict(matrix=tag,scope=scope,source=via,lower_kCNY=lb,path_sha=path,through=through,kind=kind))
    for f in sorted(R.glob('*/summary.json')):
        k=f.parent.name;s=js(f);d=s.get('domain') or {}
        if 'status' not in s:continue
        who=d.get('matrix',d.get('tag',d.get('planner')))
        mode=d.get('kind',d.get('mode'))
        purpose,lb=eligibility(k,s)
        if lb is not None:item(who,purpose.split()[0],k,lb,d.get('path_sha',''),d.get('through',0),purpose)
        timed,trace=timing(s,f.parent);params=s.get('params',{})
        entry=dict(job=k,solver=s.get('solver'),version=s.get('version'),matrix=who,domain=mode,use=purpose,
              status=s['status'],seconds=s.get('seconds'),nodes=s.get('nodes'),mem_MB=s.get('mem_MB'),rss_GB=s.get('rss_GB'),
              core_sha=d.get('core_sha'),matrix_sha=s.get('problem_sha'),fixed_count=d.get('lock',0),
              path_sha=d.get('path_sha',''),warm=d.get('seed',d.get('source')),time_limit=params.get('TimeLimit'),requested_gap=params.get('RelGap',params.get('MIPGap')),
              n_cols=s.get('cols'),n_rows=s.get('rows'),nonzeros=s.get('coefficients'),binaries=s.get('binaries'),threads=params.get('Threads'),
              solutions=s.get('solutions',0),native_upper_kCNY=num(s.get('ub')),native_lower_kCNY=num(s.get('lb')),
              native_pct=100*s['gap'] if s.get('gap') is not None else None,eligible_lower_kCNY=lb,
              input_feasible_cost_kCNY=s.get('warm_obj'),**timed)
        books.append(entry)
        timeline.extend(dict(job=k,interpretation=purpose,**v) for v in trace)
    for folder in sorted(OUT.iterdir()):
        if not (folder/'checks.json').exists():continue
        k=folder.name;q=source_basis(k);tag=q['matrix']
        assert q['pass_check'] and q['core_sha']==origin(tag)
        assert max(q['max_errors'].values())<=1.e-6 and q['obj']>0.
        if (R/k/'audit.json').exists():
            old=js(R/k/'audit.json')
            assert old['pass_check'] and abs(q['obj']-old['obj'])<.01 and sha(R/k/'solution.npz')==old['solution_sha']
            if tag=='B' and (old.get('kind')=='recovered_original' or old.get('polish')):
                raw=js(W/'cert'/('unpartitioned_'+k+'.json'))
                assert raw['passed'] and raw['solution_sha']==old['solution_sha'] and abs(raw['obj']-q['obj'])<.01
        points.append(dict(job=k,matrix=tag,core_sha=q['core_sha'],path_sha=q['path_sha'],obj_kCNY=q['obj'],
                   residual=max(q['max_errors'].values()),budget_slack_Mt=q['unused_budget_Mt'],terminal_slack_Mt=q['unused_terminal_Mt'],
                   market_residual_kt=q['market_error_kt'],fuel_residual_ktce=q['fuel_error_ktce'],**{'lock_'+t:v for t,v in q['commitment'].items()}))
    for k,folder in old_material().items():
        if not (OUT/k/'checks.json').exists():continue
        q=source_basis(k);s=js(folder/'summary.json')
        assert abs(q['obj']-s['ub'])<.01 and s['status'] in (2,9,17)
        item(q['matrix'],'fixed','archive/'+k,s['lb'],q['path_sha'],7,'archived full conditional')
        timed,trace=timing(s,folder)
        version=re.search(r'Gurobi Optimizer version ([\d.]+)',(folder/'solver.log').read_text(errors='replace'))
        memory=s.get('mem_peak_GB',s.get('mem_GB'))
        assert memory is not None and memory>0
        history=pd.read_csv(folder/'progress.csv')
        rss=history.rss_GB.max() if 'rss_GB' in history else None
        books.append(dict(job='archive/'+k,solver='Gurobi',version=version.group(1) if version else None,
                      matrix=q['matrix'],domain='exact',use='fixed MIP',status=s['status'],
                      seconds=s['seconds'],nodes=s.get('nodes'),rss_GB=rss,mem_MB=memory*1000,
                      time_limit=s['params'].get('TimeLimit'),threads=s['params'].get('Threads'),solutions=s['solutions'],
                      n_cols=s.get('variables'),n_rows=s.get('rows'),nonzeros=s.get('nonzeros'),binaries=s.get('binary'),
                      native_upper_kCNY=s['ub'],native_lower_kCNY=s['lb'],native_pct=100*s['gap'],eligible_lower_kCNY=s['lb'],
                      requested_gap=s.get('params',{}).get('MIPGap'),core_sha=q['core_sha'],path_sha=q['path_sha'],fixed_count=q['lock'],**timed))
        timeline.extend(dict(job='archive/'+k,interpretation='archived conditional',**v) for v in trace)
    for k,v in js(B/'adopted.json')['lower_candidates_kCNY'].items():item('B','free','archive/'+k,v,kind='historical central national')
    assert js(ST/'S4_meta.json')['matrix_sha256']==origin('check_Y')
    assert js(NE/'native_N/S4_meta.json')['matrix_sha256']==origin('check_N')
    item('check_Y','free','archive/Y-all',js(ST/'verify4.json')['A4']['global_L'],kind='archived national')
    item('check_N','free','archive/Nfree',js(NE/'Nfree/summary.json')['lb'],kind='archived national')
    archived_free(books,timeline)
    from site_certificate import JOB as branch_job, CHECK as branch_check, release as checked_site_sum
    if branch_check.exists():
        item('B','free',branch_job,checked_site_sum(dest),kind='national dual with complete kiln partitions')
    # A local objective may omit expenditure fixed outside its neighbourhood.
    # Physical objectives and artificial search metrics never enter the money columns.
    national={'lower','exact','priced_projection','strengthened_planner','policy_set','coupled_near_lower','treatment_placement','sign_restriction','portfolio_membership','other_rule_eligibility','roster_eligibility_followup','national_planner_floor'}
    units={}
    for row in books:
        money=row['domain'] in national
        unit='kCNY' if money else ('search objective' if row['use']=='search only' else 'auxiliary objective')
        row['objective_unit']=units[row['job']]=unit
        for side in ['upper','lower']:
            field='native_'+side+'_kCNY'
            row['native_'+side]=row[field]
            if not money:row[field]=None
        if not money:
            assert row['eligible_lower_kCNY'] is None
            row['input_feasible_cost_kCNY']=None
        if row['domain'] not in national or not row.get('binaries'):row['gap_scope']='own solve only'
        else:row['gap_scope']='recorded solver formulation'
    for row in timeline:row['objective_unit']=units[row['job']]
    output(books,dest,'solver_runs');output(timeline,dest,'solver_trace')
    output(points,dest,'original_points');output(evidence,dest,'bounds')
    print('runs',len(books),'points',len(points),'bounds',len(evidence),'trace',len(timeline))
    todo=[]
    for f in sorted((W/'cloud_logs').glob('*.status')):
        r=js(f)
        if r['rc']!=0:todo.append(r)
    output(pd.DataFrame(todo,columns='name cmd resource rc seconds ended'.split()),dest,'unsuccessful_attempts')
if __name__=='__main__':survey(Path(sys.argv[1]))
