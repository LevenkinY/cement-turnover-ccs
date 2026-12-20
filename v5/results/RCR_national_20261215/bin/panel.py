"""Cost evidence on common domains. Scenario, numerical, and near-path uncertainty stay separate.
Frozen fuel anchors govern the match, not necessarily the cheapest admissible national primal.
Only post-audited vectors and verified dual/solver bounds enter the paired comparisons."""
from runledger import *
from physics import PHY,information,lineframes
from functools import lru_cache
from itertools import combinations
from uniform_extra import TESTS as UNIFORMS,marker as extra_neutral
from types import SimpleNamespace
def endpoint_alts():
    p=W/'anchors/E.json'
    if not p.exists():return []
    s=js(p);k=s['anchor']
    assert s['control']=='B' and s['proof']==sha(W/'anchors'/k/'certificate.json')
    assert s['source']==sha(R/k/'solution.npz') and s['original']==sha(B/'contract.json')
    assert s['rules']==sha(W/'docs/endpoint_anchor.md') and s['name']=='E'
    return [(s[c],k,'Eref'+c) for c in ['Y','N']]
def cny(v):return float(v)/1.e5
def cal(v):return pd.read_csv(OUT/v/'annual.csv')
def pathr(x):return information(x)['path_sha']
def first(q,field):
    h=q[q[field]>1.e-5];return int(h.year.min()) if len(h) else None
@lru_cache(maxsize=130)
def assets(name):
    d=pd.read_csv(OUT/name/'lines.csv.gz',usecols=['plant_id','province','year','y','r','z','k_ccs','q','af_bio','wst'])
    x=identifier(name)
    f=pd.read_csv((F0 if x=='B' else F/x)/'fleet.csv').set_index('plant_id')
    d['cap']=d.plant_id.map(f.cap_ktpa)/1.e3;d['lon']=d.plant_id.map(f.longitude);d['lat']=d.plant_id.map(f.latitude)
    return d.set_index(['year','plant_id']).sort_index()
def movement(a,b,label):
    # Non-overlapping lines counted on both sides. Sum by co-located capacity as a separate measure.
    d,e=assets(a),assets(b)
    assert d.index.equals(e.index)
    out=[]
    for yr in YEARS[1:]:
        l=d.loc[yr];r=e.loc[yr];cap=l.cap
        assert first_bad(cap-r.cap)<1.e-7
        g=dict(series=label,first=a,second=b,year=yr)
        for k in ('y','z','r'):
            both=l[k]*r[k];only1=l[k]-both;only2=r[k]-both
            for col,measure in [('common',both),('first',only1),('second',only2),('xor',only1+only2),('net',only2-only1)]:
                g[k+'_'+col]=int(round(measure.sum()))
                g[k+'_'+col+'_Mtpa']=cap@measure
            if k=='y':
                g['displaced_share_first_count']=only1.sum()/l.y.sum()
                g['displaced_share_first_capacity']=cap@only1/(cap@l.y)
                g['xor_share_first_capacity']=cap@(only1+only2)/(cap@l.y)
                g['capacity_Jaccard']=cap@both/(cap@(l.y+r.y-both))
                dd=cap*(l.y-r.y)
                g['province_abs_Mtpa']=dd.groupby(l.province).sum().abs().sum()
                g['coordinate_abs_Mtpa']=dd.groupby([l.province,l.lon,l.lat],dropna=False).sum().abs().sum()
                g['within_province_offset_Mtpa']=((cap@(only1+only2))-g['province_abs_Mtpa'])/2.
                g['within_colocation_offset_Mtpa']=((cap@(only1+only2))-g['coordinate_abs_Mtpa'])/2.
                g['first_Mtpa']=cap@l.y;g['second_Mtpa']=cap@r.y
                g['first_lines']=int(l.y.sum());g['second_lines']=int(r.y.sum())
        g['CCS_design_abs_Mtpa']=abs(l.k_ccs-r.k_ccs).sum()/1000
        g['Q_abs_Mt']=abs(l.q-r.q).sum()/1000
        out.append(g)
    return out
@lru_cache(maxsize=450)
def total(name):
    data=cal(name);q=data.query('year>2025');a=information(name)
    w=q.w;early=q.year<=2045
    vals={k:float(w@q[k]) for k in ['q','heat','af_supply','af_bio','wst','physical','captured','bio_captured','rdf_captured',
        'f_p_eor','f_p_dsa','fossil_eor','credit','co2_total','co2_net','accounted','utility','ccs_heat_PJ','ccs_power_TWh','electric_steam_TWh',
        'gas_input_PJ','clean_electric_Mt','clean_gas_Mt','historic_gas_Mt','bio_product_Mt','rdf_product_Mt',
        'no_AF_gross','AF_direct_reduction','direct_fossil_stored','purchased_coal_Mtce','cement_Mt']}
    for k in ['y','z','capacity','k_ccs','utilization','tsr','af_supply','af_bio','wst','physical','co2_net','accounted','credit']:
        for year in (2030,2040,2045,2050,2060):vals[k+'_'+str(year)]=float(q.loc[q.year==year,k].iloc[0])
    for k in ['r','close','exit_recorded','exit_after_renewal','exit_expired','exit_at_life','exit_early','exit_early_Mtpa',
              'af_add','ccs_new_design','ccs_reconnected','new_capture_sites','ccs_hosts_lost','heat_limit_count','floor','ceiling','above85']:
        vals[k+'_sum']=float(q[k].sum())
    vals['peak_y']=int(q.y.max());vals['line_years']=int(q.y.sum())
    vals['capture_first']=first(q,'physical')
    vals['capture_by2045']=float(w[early]@q.physical[early])
    vals['capture_by2050']=float(w[q.year<=2050]@q.loc[q.year<=2050,'physical'])
    vals['first_50_Mt']=int(q.loc[q.physical>=50.,'year'].min()) if q.physical.max()>=50 else None
    vals['AF_intensity_kgce']=1000*vals['af_supply']/vals['q']
    vals['AF_thermal_share']=vals['af_supply']/vals['heat']
    vals['budget_slack']=a['unused_budget_Mt'];vals['terminal_slack']=a['unused_terminal_Mt']
    vals['obj']=cny(a['obj'])
    return vals
def write_basics(keys,folder):
    records=[];all_years=[];cost=[];green=[];tariffs=[];cohorts=[]
    for name in keys:
        a=information(name);m=a['matrix']
        records.append(dict(job=name,matrix=m,path_sha=a['path_sha'],**total(name)))
        paths=OUT/name
        t=cal(name);t.insert(0,'job',name);all_years.append(t)
        f=pd.read_csv(paths/'cost_100M.csv').set_index('year')
        r=pd.read_csv(paths/'trade.csv')
        b=pd.read_csv(paths/'AF.csv')
        tariffs.append(b.assign(job=name))
        for window,h in [('total',f),('future',f.loc[2030:]),('base',f.loc[:2025])]:
            s=h.sum();cost.append(dict(job=name,window=window,**s.to_dict()))
        for yr in YEARS[1:]:
            d=t.loc[t.year==yr].iloc[0]
            tr=r.query('year==@yr and internal==0');atr=b.query('year==@yr')
            green.append(dict(job=name,year=yr,w=d.w,physical_Mt=d.physical,
                  gross_direct_Mt=d.co2_total,net_direct_Mt=d.co2_net,accounted_Mt=d.accounted,credit_Mt=d.credit,
                  heat_PJ=d.ccs_heat_PJ,electric_TWh=d.ccs_power_TWh,gas_PJ=d.gas_input_PJ,electric_steam_TWh=d.electric_steam_TWh,
                  clean_electric=d.clean_electric_Mt,clean_gas=d.clean_gas_Mt,historic_gas=d.historic_gas_Mt,
                  product_road_Mtkm=tr.road_Mtkm.sum(),product_water_Mtkm=tr.water_Mtkm.sum(),
                  product_footprint_MtCO2e=tr.footprint_MtCO2e.sum(),diesel_road_only_Mt=tr.road_diesel_MtCO2.sum(),
                  AF_footprint_MtCO2e=atr.footprint_MtCO2e.sum(min_count=1),
                  AF_trucking_Mtkm=atr.physical_ktkm.sum(min_count=1)/1000,product_trade_PV_100M=tr.PV_100M.sum()))
        annual=pd.read_csv(paths/'provinces.csv')
        cohorts.append(annual.assign(job=name))
    output(records,folder,'summary_by_point');output(pd.concat(all_years),folder,'annual_by_point')
    output(cost,folder,'cost_by_point');output(green,folder,'energy_transport')
    output(pd.concat(tariffs),folder,'fuel_prices');output(pd.concat(cohorts),folder,'province_by_point')
class Evidence:
    def __init__(self,folder):
        self.path=Path(folder)
        self.bounds=pd.read_csv(self.path/'bounds.csv',keep_default_na=False)
        self.points=pd.read_csv(self.path/'original_points.csv',keep_default_na=False).set_index('job',drop=False)
        assert self.points.index.is_unique
        self.closure=[];self.excluded=[]
    def conditional_run(self,tag,digest):
        # Verify that the exact y,r restriction was actually assessed. The strongest
        # lower bound may still be an admissible one from a larger domain.
        b=self.bounds
        return bool(((b.matrix==tag)&(b.path_sha==digest)&(b.through==7)&(b.scope=='fixed')).any())
    def expense(self,tag,reference=None,through=7):
        q=self.points.query('matrix==@tag');b=self.bounds.query('matrix==@tag')
        if reference:
            k=self.points.loc[reference]
            assert k.matrix==tag
            same=q['lock_'+str(2025+5*through)]==k['lock_'+str(2025+5*through)]
            q=q.loc[same]
            take=(b.scope=='free')
            for t in range(1,through+1):take|=((b.through==t)&(b.path_sha==k['lock_'+str(2025+5*t)]))
            b=b[take]
        else:
            b=b[(b.scope=='free')&(b.through==0)&(b.path_sha=='')]
            assert not len(b) or set(b.scope)=={'free'}
        if not len(q) or not len(b):return None
        lb=b.loc[b.lower_kCNY.idxmax()]
        ub=q.loc[q.obj_kCNY.idxmin()]
        if reference and abs(k.obj_kCNY-ub.obj_kCNY)<.01:ub=k
        assert ub.obj_kCNY+.1>=lb.lower_kCNY,(tag,reference,ub.obj_kCNY,lb)
        return SimpleNamespace(tag=tag,L=cny(lb.lower_kCNY),U=cny(ub.obj_kCNY),lo=lb.source,hi=ub.job,
            gap=delta(ub.obj_kCNY,lb.lower_kCNY),path_sha=ub.path_sha,bound_kind=lb.scope)
    def table(self):
        rows=[]
        for k in sorted(self.points.matrix.unique()):
            val=self.expense(k)
            if val:rows.append(vars(val))
        output(rows,self.path,'national')
        return rows
    def link(self,series,anchor,source,replay,priority):
        for key in (anchor,source,replay):
            if key not in self.points.index:
                self.excluded.append(dict(series=series,anchor=anchor,source=source,replay=replay,why='missing local check '+key));return None
        v,z,x=(self.points.loc[k] for k in (anchor,source,replay))
        assert v.matrix==x.matrix,(series,anchor,replay)
        assert x.path_sha==z.path_sha,(series,source,replay,'path mismatch')
        neutral=js(F/z.matrix/'meta.json')
        assert neutral.get('parent')
        if anchor=='B':assert neutral['parent_sha']==js(B/'contract.json')['s1_result_sha256']
        elif anchor in ('C','seedCenter') or (z.matrix,anchor) in [(t,k) for t,k,l in endpoint_alts()]:
            assert neutral['parent_sha']==js(W/'anchors'/anchor/'certificate.json')['source']
            assert neutral['reference_variant']==anchor
        elif neutral.get('renewed_contract'):
            receipt=neutral['renewed_contract'];d0=W/'anchors/recheck'/receipt['key']
            assert receipt==js(d0/'receipt.json') and sha(d0/'receipt.json')==neutral['renewal_receipt']
            assert receipt['improved']==anchor and receipt['physical']==neutral['parent']==v.matrix
            assert receipt['parent']==neutral['parent_sha']==sha(R/anchor/'solution.npz')
        else:
            assert anchor==neutral['parent'] and neutral['parent_sha']==js(R/anchor/'reference.json')['solution']
        free=self.expense(v.matrix);pstar=self.expense(z.matrix)
        g5=self.expense(v.matrix,replay);p4=self.expense(z.matrix,source);g1=self.expense(v.matrix,anchor)
        if not all([free,pstar,g5,p4,g1]):
            self.excluded.append(dict(series=series,anchor=anchor,source=source,replay=replay,why='missing same-domain lower or upper'));return None
        # Preserve the specifically named anchor for prices even if it has been improved elsewhere.
        s1=total(anchor);planq=total(p4.hi);actual=total(g5.hi);q=s1['q']
        close([q,q],[planq['q'],actual['q']],1.e-4)
        Rmin=max(0.,g5.L-free.U);Rmax=g5.U-free.L
        s4gap=100.*(1.-pstar.L/p4.U)
        info=dict(series=series,priority=priority,real=v.matrix,planner=z.matrix,anchor=anchor,requested_plan=source,requested_replay=replay,
           reference_U=cny(v.obj_kCNY),reference_gap_pct=delta(cny(v.obj_kCNY),free.L),source_path=v.path_sha,plan_path=z.path_sha,
           global_L=free.L,global_U=free.U,lower_source=free.lo,upper_source=free.hi,gap1_pct=free.gap,
           ref_self_L=g1.L,ref_self_U=g1.U,ref_self_Lsource=g1.lo,ref_self_Usource=g1.hi,ref_self_gap_pct=g1.gap,
           free4_L=pstar.L,free4_U=pstar.U,free4_bound=pstar.lo,free4_candidate=pstar.hi,
           plan=p4.hi,plan_L=p4.L,plan_U=p4.U,plan_bound=p4.lo,plan_ub_source=p4.hi,plan_global_gap_pct=s4gap,plan_fixed_gap_pct=p4.gap,
           at_010=bool(s4gap<=.10),at_025=bool(s4gap<=.25),
           at_010_lower_denominator=bool(p4.U<=1.001*pstar.L),
           replay=g5.hi,replay_L=g5.L,replay_U=g5.U,replay_bound=g5.lo,gap5_pct=g5.gap,
           correction_point=g5.U-p4.U,correction_L=g5.L-p4.U,correction_U=g5.U-p4.L,
           fixed_G_L=g5.L-g1.U,fixed_G_U=g5.U-g1.L,
           regret_L=Rmin,regret_U=Rmax,regret_point=g5.U-cny(v.obj_kCNY),
           regret_L_at_reference=max(0.,g5.L-cny(v.obj_kCNY)),
           regret_low_pct=100*Rmin/free.U,regret_high_pct=100*Rmax/free.L,
           regret_low_CNY_per_t=100*Rmin/q,regret_high_CNY_per_t=100*Rmax/q,
           AF_P=planq['af_supply'],AF_G=actual['af_supply'],AF_reduction=planq['af_supply']-actual['af_supply'],
           AF_short_pct=100*(1.-actual['af_supply']/planq['af_supply']) if planq['af_supply']>0. else None,
           bio_P=planq['af_bio'],bio_G=actual['af_bio'],rdf_P=planq['wst'],rdf_G=actual['wst'],
           credit_P=planq['credit'],credit_G=actual['credit'],credit_reduction=planq['credit']-actual['credit'],
           capture_P=planq['physical'],capture_G=actual['physical'],capture_extra=actual['physical']-planq['physical'],
           capture2045_P=planq['capture_by2045'],capture2045_G=actual['capture_by2045'],capture2045_S1=s1['capture_by2045'],
           first_capture_P=planq['capture_first'],first_capture_G=actual['capture_first'],first_capture_S1=s1['capture_first'],
           first_mass_P=planq['first_50_Mt'],first_mass_G=actual['first_50_Mt'],first_mass_S1=s1['first_50_Mt'],
           budget_slack_G=actual['budget_slack'],terminal_slack_G=actual['terminal_slack'])
        rev=self.points[(self.points.matrix==z.matrix)&(self.points.path_sha==v.path_sha)]
        if len(rev):
            reverse=self.expense(z.matrix,rev.obj_kCNY.idxmin())
            info.update(reverse=reverse.hi,reverse_L=reverse.L,reverse_U=reverse.U,reverse_gap=reverse.gap,
                apparent_saving_L=reverse.L-p4.U,apparent_saving_U=reverse.U-p4.L,apparent_saving_point=reverse.U-p4.U,
                correction_on_reference_L=g1.L-reverse.U,correction_on_reference_U=g1.U-reverse.L)
            residual=(g5.U-g1.U)-(g5.U-p4.U)+(g1.U-reverse.U)+(reverse.U-p4.U)
            assert abs(residual)<1.e-8;info['identity_residual']=residual
        m=movement(anchor,p4.hi,series);self.closure.extend(m)
        info.update({k+'_2060':v for k,v in m[-1].items() if k not in ('series','first','second','year')})
        return info
    def family(self):
        # Select by plan value only. A, N and historical stability paths retain their labels.
        data=[];pending=[]
        def add(label,ref,planner,real,kind):
            rec=self.link(label,ref,planner,real,kind)
            if rec:data.append(rec)
        for label,source,actual in [('Y','Y_A','A'),('N','N_N','N'),('I','Y_I','G_I'),('K','Y_K','G_K'),
             ('J','Y_J','G_J'),('Nc','N_Nc','G_Nc'),('YN','Y_N','N'),('NA','N_A','A'),
             ('P','ps','replay_prov1'),('P2','p2','real_p2'),('S','s1','replay_strict'),
             ('Cum','cs','replay_cum'),('U','u1','replay_unmatched')]:
            add(label,'B',source,actual,'main' if label in ('Y','N') else 'central_control')
        for suffix,real in [('A','A'),('I','G_I'),('K','G_K')]:
            add('Cref'+suffix,'C','issuedC_'+suffix,real,'reference')
        # Numerical re-dispatches with the exact same asset trajectory are shared, not counted as new paths.
        for tag,ref,label in [('check_Y','B','Y'),('check_N','B','N'),('alt_C_Y','C','Cref'),('alt_C_N','C','CrefN'),('alt_seedCenter_Y','seedCenter','HrefY'),
                ('alt_seedCenter_N','seedCenter','HrefN'),('bridge_ordered','B','BridgeY'),('bridge_cumulative_ordered','B','BridgeC'),
                ('bridge_free_ordered','B','BridgeU'),
                ('province_y_ordered','B','Province'),('strict_y_ordered','B','Strict'),('matched_s4_free_ordered','B','Free'),
                ('matched_s4_cumulative_ordered','B','Cumulative')]+endpoint_alts()+[(plan(k),joint(k),k) for k in names]+[
                    (extra_neutral(k),joint(k),'Uniform_'+k) for k in UNIFORMS]+[
                    (f.parent.name,js(f)['renewed_contract']['improved'],'Recheck_'+js(f)['renewed_contract']['key'])
                    for f in sorted(F.glob('pricecheck_*/meta.json'))]:
            points=self.points
            if ref not in points.index:continue
            original=points.loc[ref].matrix
            pp=points[points.matrix==tag].sort_values('obj_kCNY',kind='stable')
            p0=points.loc[ref].path_sha
            for key,src in pp.drop_duplicates('path_sha').iterrows():
                if key.startswith(('map_','rvs_','wmTU','Uon','TUon','swap')):continue
                if key.startswith(('issuedY_','issuedN_')):continue
                if key.startswith('issuedC_') and label=='Cref':continue
                if src.path_sha==p0 and not key.startswith(('bridge','brC','alt')):continue
                proxy=points[(points.matrix==original)&(points.path_sha==src.path_sha)].sort_values('obj_kCNY')
                if not len(proxy):
                    pending.append(dict(group=label,planner=tag,source=key,plan_objective=cny(src.obj_kCNY),why='replay not yet verified'))
                    continue
                # A seed or start without a bound for its path cannot be treated as a final replay.
                ready=self.expense(original,proxy.iloc[0].job)
                if not ready or (not self.conditional_run(original,src.path_sha) and src.path_sha!=p0):
                    pending.append(dict(group=label,planner=tag,source=key,plan_objective=cny(src.obj_kCNY),why='conditional bound pending'))
                    continue
                if any(r['planner']==tag and r['plan_path']==src.path_sha for r in data):continue
                if label in names:
                    keyname=label if all(i['planner']!=tag for i in data) else label+'_'+key
                    use='sensitivity' if keyname==label else 'secondary'
                else:keyname=label+'_'+key;use='extra'
                add(keyname,ref,key,proxy.iloc[0].job,use)
        assert len({r['series'] for r in data})==len(data)
        output(data,self.path,'pairs');output(self.closure,self.path,'movement')
        output(pd.DataFrame(pending,columns='group planner source plan_objective why'.split()),self.path,'pending_replays')
        output(pd.DataFrame(self.excluded,columns='series anchor source replay why'.split()),self.path,'pending_checks')
        return data
    def staged(self):
        rows=[]
        groups=[('B','B','A',['ast','stage30_lift','stage35_seed','s40','stage45_seed','A']),
             ('hi',joint('hi'),None,['shockHi_seed','shockHi_lift']),('lo',joint('lo'),None,['shockLo_seed','shockLo_lift'])]
        for label,tag,actual,cases in groups:
            free=self.expense(tag)
            if not free:continue
            full=self.expense(tag,actual) if actual else None
            seen=set()
            for candidate in cases:
                if candidate not in self.points.index:continue
                t={'stage35_seed':2,'s40':3,'stage45_seed':4,'A':7}.get(candidate,1)
                if t in seen:continue
                key='lock_'+str(2025+t*5)
                assert self.points.loc[candidate][key]==self.points.loc['A'][key]
                held=self.expense(tag,candidate,t)
                if not held:continue
                seen.add(t)
                r=dict(group=label,matrix=tag,until=2025+t*5,lock_sha=self.points.loc[candidate][key],
                    L=held.L,U=held.U,L_source=held.lo,U_source=held.hi,global_L=free.L,global_U=free.U,
                    lower_scope=held.bound_kind,gap=held.gap,regret_min=max(0.,held.L-free.U),regret_max=held.U-free.L)
                if full:
                    r['recoverable_min']=max(0.,full.L-held.U)
                    r['recoverable_max']=0. if t==7 else full.U-held.L
                rows.append(r)
        output(rows,self.path,'commitments')
    def execute(self):
        national=self.table();data=self.family();self.staged()
        selected=set()
        for row in data:
            for k in ['anchor','plan','replay','upper_source','ref_self_Usource','reverse']:
                if row.get(k):selected.add(row[k])
        if selected:write_basics(sorted(selected),self.path)
        print('matrices',len(national),'pairs with verified vectors and matching domains',len(data),'jobs',len(selected),'missing',len(self.excluded))
        print(pd.DataFrame(data)[['series','gap1_pct','plan_global_gap_pct','gap5_pct','regret_L','regret_U','AF_short_pct']].round(3).head(30).to_string(index=False))
if __name__=='__main__':
    folder=Path(sys.argv[1])
    if 'reuse' not in sys.argv[2:]:survey(folder)
    Evidence(folder).execute()
