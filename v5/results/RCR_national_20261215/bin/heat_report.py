"""Keep demonstrated dispatch variation distinct from outer bounds on full optimization."""
from panel import *
from collections import defaultdict
def run(folder):
    book=Evidence(folder)
    roster=pd.read_csv(W/'docs/conditional_portfolios.csv',keep_default_na=False).set_index('key')
    pairs=pd.read_csv(folder/'pairs.csv',keep_default_na=False).set_index('series')
    phys=pd.read_csv(folder/'physics.csv',keep_default_na=False).set_index('series')
    bounds=pd.read_csv(folder/'near_dispatch.csv',keep_default_na=False)
    requests={'centralY':('B','Y'),'centralN':('B','N'),'offY':('n','Y'),'offN':('n','N')}
    requests.update(heldA=('B','Y'),heldN=('B','N'))
    identity=js(W/'cert/credit_isolation.json')
    assert identity['passed'] and identity['program']==sha(W/'bin/credit_pair_integrity.py')
    dump(folder/'credit_isolation.json',identity)
    exposed=[];controls=[];measures=[];plans=[]
    for code,(case,rule) in requests.items():
        profile=W/'inputs/heat_checks'/(code+'.json')
        if not profile.is_file():continue
        param=js(profile);start=param['reference'];tag=param['matrix'];path=param['asset']
        registrations={code:param}
        if code=='heldN' and (W/'inputs/heat_checks/heldN2.json').exists():
            extra=W/'inputs/heat_checks/heldN2.json';improved=js(extra)
            if (book.bounds.source==improved['lb']).any():
                assert all(param[t]==improved[t] for t in ('asset','reference','ledger','core','matrix','physical','fee','vector'))
                assert improved['lower']>=param['lower'] and improved['ceiling']>=param['ceiling']
                registrations['heldN2']=improved;profile=extra;param=improved
        if start not in book.points.index:
            print('Witness source will enter the next checkpoint',code,start,flush=True)
            continue
        marker=roster.at[case,'path_'+rule];model=roster.at[case,rule+'_model']
        retained=code in ('heldA','heldN')
        target=information(roster.at[case,'anchor'])['matrix']
        assert marker==path
        if retained:
            assert target=='B' and tag=='no_credit_joint'
            assert identity['enabled']['raw']==origin(target)
            assert identity['disabled']['raw']==origin(tag)
        else:assert tag==target
        assert pathr(start)==path and param['ledger']==sha(OUT/start/'checks.json')
        row=book.expense(tag,start)
        if row is None:continue
        chosen=pairs[(pairs.planner==model)&(pairs.plan_path==path)&(pairs.real==target)]
        assert len(chosen)>0
        key=chosen.index[0]
        assert row.L*1.e5+.01>=param['lower'] and row.U*1.e5<=param['fee']+.01
        p=phys.loc[key];observed=total(start);cumulative=total(row.hi)
        best=information(row.hi)
        data=[]
        for f in sorted((W/'cert/heat_flexibility').glob('*.json')):
            t=js(f)
            if t['code'] not in registrations:continue
            reg=registrations[t['code']]
            assert abs(t['lower']*1.e5-reg['lower'])<.01 and abs(t['inner_cap']*1.e5-reg['ceiling'])<.01
            t['registration']=t['code'];t['code']=code
            assert t['hash']==sha(R/t['job']/'witness.json') and t['asset']==path and t['matrix']==tag
            assert t['source']==start and t['error']<=1.e-6 and t['network_count']==420
            assert t['gap_pct']<=.1 and t['cost']<=param['ceiling']/1.e5+.000001
            assert t['af']<=p.heat_bound+.00001 and t['bio']<=p.single_bio_bound+.00001
            witness=js(R/t['job']/'witness.json')
            t['source_graph']='restricted then true repricing' if witness.get('restricted_search',False) else 'original'
            t['priced_with_all_links']=True
            t['unrestricted_shipment_saving']=max(0.,witness.get('before_repricing',witness['cost'])-witness['cost'])/1.e5
            data.append(t);exposed.append(t)
        if not data:continue
        for fuel,field,objective,col,physical,plan in [('af','af_supply','AF','af',p.heat_bound,p.planned),
                                          ('bio','af_bio','Bio','bio',p.single_bio_bound,p.bio_planned)]:
            possible={row.hi:cumulative[field],start:observed[field]}
            assert 100*(1.-row.L/row.U)<=.1 and param['fee']<=param['ceiling']
            possible.update({rec['job']:rec[col] for rec in data})
            keep={start:observed[field],**{rec['job']:rec[col] for rec in data}}
            carried=[t['metric'] for t in data if t['metric'].endswith(objective)]
            windows=bounds[(bounds.matrix==tag)&(bounds.path==path)]
            bottom=windows[windows.test==('min'+objective)];top=windows[windows.test==('max'+objective)]
            floor0=max([0.]+list(bottom.bound));ceiling=min([physical]+list(top.bound))
            assert floor0<=min(possible.values())+.00001 and ceiling>=max(possible.values())-.00001
            low=min(keep,key=keep.get);high=max(keep,key=keep.get)
            assert observed[field]>=keep[low]-.00001 and observed[field]<=keep[high]+.00001
            measures.append(dict(code=code,case=case,rule=rule,asset=path,series=key,fuel=fuel,unit='Mtce',
                             quantity=None if retained else plan,baseline=start,baseline_heat=observed[field],economic=row.hi,economic_heat=cumulative[field],
                             baseline_gap_pct=100*(1.-param['lower']/param['fee']),
                             witness_lower=keep[low],witness_upper=keep[high],point_low=low,point_high=high,
                             attainable_span=keep[high]-keep[low],range_lower=floor0,range_upper=ceiling,
                             span_ceiling=ceiling-floor0,minimum_source=bottom.loc[bottom.bound.idxmax()].job if len(bottom) else 'nonnegative',
                             maximum_source=top.loc[top.bound.idxmin()].job if ceiling<physical else 'physical relaxation',
                             gap_limit_pct=.10,witnesses=len(keep),targeted=len(carried)))
        controls.append(dict(code=code,case=case,rule=rule,asset=path,source=start,nominal=param['fee']/1.e5,
           threshold=param['ceiling']/1.e5,authority=param['lb'],admitted_lower=param['lower']/1.e5,confirmed=sha(profile),
           contract=roster.loc[case,'paired_issuer'],gap_pct=100.*(1.-param['lower']/param['fee'])))
    for key,name in [('offY','gnYG'),('offY','recheck_gnYG'),('offY','cycleBioYClean'),
                     ('offN','gFollowNnGeo'),('offN','cycleBioNClean')]:
        if name not in book.points.index:continue
        point=information(name);base=roster.at['n',key[-1]];assert point['path_sha']==pathr(base)
        money=book.expense(point['matrix'],name);td=total(name);planned=total(base)
        plans.append(dict(code=key,plan=base,implementation=name,asset=point['path_sha'],price=cny(point['obj']),
                    best_fixed_lower=money.L,gap_pct=100.*(1.-money.L/cny(point['obj'])),af=td['af_supply'],
                    bio=td['af_bio'],rdf=td['wst'],heat_decline_pct=100.*(1.-td['af_supply']/planned['af_supply']),
                    credit=td['credit'],physical=td['physical'],through_2045=td['capture_by2045']))
    contrasts=[];lookup={(v['code'],v['fuel']):v for v in measures}
    for first,second in [('centralY','heldA'),('centralN','heldN')]:
        for fuel in ['af','bio']:
            if (first,fuel) not in lookup or (second,fuel) not in lookup:continue
            x=lookup[first,fuel];y=lookup[second,fuel]
            assert x['asset']==y['asset'] and x['series']==y['series']
            contrasts.append(dict(asset=x['asset'],roster='A' if first=='centralY' else 'N',fuel=fuel,credited=first,no_credit=second,
               observed_with_credit=x['economic_heat'],observed_without_credit=y['economic_heat'],
               span_with_credit_L=x['attainable_span'],span_with_credit_U=x['span_ceiling'],
               span_without_credit_L=y['attainable_span'],span_without_credit_U=y['span_ceiling'],
               expansion_lower=y['attainable_span']-x['span_ceiling'],expansion_upper=y['span_ceiling']-x['attainable_span'],
               identified=y['attainable_span']>x['span_ceiling']+.001))
    if contrasts:output(contrasts,folder,'credit_flexibility')
    if plans:output(plans,folder,'no_credit_schedules')
    if exposed:
        output(exposed,folder,'dispatch_witnesses')
        output(measures,folder,'dispatch_variation')
        output(controls,folder,'dispatch_basis')
    print('flexibility',len(exposed),'witnesses',len(controls),'portfolios',len(measures),'intervals')
if __name__=='__main__':run(Path(sys.argv[1]))
