"""Independent product-flow LPs. Compare fixed production with capacity-only minimum trade.
Gross segment shipments include transshipment. Net surplus is the minimum quantity that must
leave the supply region. Neither measure is a forecast of observed origin-destination traffic."""
from panel import *
from scipy.optimize import linprog
from functools import lru_cache
@lru_cache(maxsize=180)
def graph(tag):
    f=F0 if tag=='B' else F/tag;m=js(f/'meta.json');t=market(m,f)
    p=[m['province_codes'][str(i+1)] for i in range(31)]
    return m,t,p
def optimize(demand,lo,hi,price,A):
    raw=sp.hstack([sp.eye(len(demand)),A],format='csc')
    c=np.r_[np.zeros(len(demand)),price]
    # Any cycle can be removed without increasing a nonnegative invoice.
    assert min(price)>=0.
    l=np.r_[lo,np.zeros(len(price))]
    h=np.r_[hi,np.full(len(price),2.*sum(demand))]
    ans=linprog(c,A_eq=raw,b_eq=demand,bounds=np.column_stack([l,h]),method='highs-ds',
           options=dict(primal_feasibility_tolerance=1.e-8,dual_feasibility_tolerance=1.e-8))
    if not ans.success:raise ValueError(ans.message)
    mu=ans.eqlin.marginals;rc=c-raw.T@mu
    dual=math.fsum(demand*mu)+math.fsum(np.minimum(rc*l,rc*h))
    assert abs(dual-ans.fun)<.1
    assert np.max(abs(raw@ans.x-demand))<1.e-5 and max(np.max(l-ans.x),np.max(ans.x-h))<1.e-5
    # Monetary objective unit is kCNY per year. Subtract 0.1 kCNY after the correction.
    return max(0.,dual-.1),ans.fun,abs(dual-ans.fun),ans.x[31:]
def measure(name,environment):
    g0=identifier(name);config,tariffs,p=graph(environment)
    q0,_,source=graph(g0);assert p==source
    assert q0['cement_demand_Mt']==config['cement_demand_Mt'] and q0['clinker_ratio']==config['clinker_ratio']
    d=pd.read_csv(OUT/name/'provinces.csv');trades=pd.read_csv(OUT/name/'trade.csv')
    w,pv=schedule(config);annual=[];transfers=[]
    merge=config.get('overlay')=='m29'
    group=np.array(['京津冀' if merge and j in ('北京','天津','河北') else j for j in p])
    applied=g0==environment
    for t,yr in enumerate(YEARS[1:],1):
        y=str(yr);ratio=config['clinker_ratio'][y]
        rhs=np.array([config['provincial_demand'][y][k] for k in p])
        m=d[d.year==yr].set_index('province').reindex(p).fillna(0.)
        given=m.q.values/ratio;supply=m.capacity.values/ratio
        assert abs(sum(given)-sum(rhs))<1.e-5
        net=pd.Series(given-rhs,index=group).groupby(level=0).sum().clip(lower=0.).sum()
        arcs=[(i-1,j-1,b[0],b[3],b[1]) for (i,j,tau),b in tariffs.items() if tau==t]
        both=np.arange(len(arcs));spend=np.asarray([a[2] for a in arcs]);cost=np.array([1.-float(a[3]) for a in arcs])
        A=sp.csc_matrix((np.r_[-np.ones(len(arcs)),np.ones(len(arcs))],
                (np.r_[[a[0] for a in arcs],[a[1] for a in arcs]],np.r_[both,both])),shape=(len(rhs),len(arcs)))
        # Accounting-tolerance expansion of 0.1 t per province. Encloses the realized production.
        low=np.maximum(0.,given-.0001);high=given+.0001
        fixed,up,e1,delivery=optimize(rhs,low,high,spend,A)
        floor=config.get('min_utilization',.30)
        lower=np.maximum(0.,supply*floor-.0001);upper=supply+.0001
        # Mechanical lower test omits seasonal, remaining production costs, upgrades, fuel and carbon.
        flex,fu,e2,_=optimize(rhs,lower,upper,spend,A)
        kmu,ku,e3,_=optimize(rhs,lower,upper,cost,A)
        assert flex<=fixed+.11 and kmu<=delivery@cost+.2
        route=trades[trades.year==yr];active=route[route.internal==0]
        actual=active.PV_100M.sum();outcome=dict(job=name,market=environment,applied=applied,year=yr,w=w[t],year_PV_factor=pv[t],
               minimum_net_export_at_given_q_Mt=net/1.e3,minimum_net_share=net/sum(rhs),
               physical_market_segments_Mt=active.physical_Mt.sum() if applied else None,
               gross_eq_segments_Mt=active.cement_eq_Mt.sum() if applied else None,
               actual_PV_100M=actual if applied else None,
               fixed_q_freight_PV_L=fixed*pv[t]/1.e5,fixed_q_freight_PV=up*pv[t]/1.e5,
               y_only_freight_PV_L=flex*pv[t]/1.e5,y_only_min_segment_Mt=kmu/1000.,
               maximum_dual_residual=max(e1,e2,e3),released_costs_and_seasonal=True)
        if applied:
            assert actual+1.e-5>=fixed*pv[t]/1.e5
            assert active.cement_eq_Mt.sum()>=net/1000.-1.e-6
            outcome.update(avoidable_given_output_PV_100M=actual-fixed*pv[t]/1.e5,
                 additional_vs_net_Mt=active.cement_eq_Mt.sum()-net/1000.)
            for r in active.itertuples():
                transfers.append(dict(job=name,year=yr,route=r.route,origin=r.origin,destination=r.destination,cargo=r.cargo,mode=r.mode,
                    integrated_eq_Mt=w[t]*r.cement_eq_Mt,integrated_cargo_Mt=w[t]*r.physical_Mt,
                    distance_km=(r.road_Mtkm+r.water_Mtkm)/r.physical_Mt,invoice_PV_100M=r.PV_100M,
                    footprint_MtCO2e=w[t]*r.footprint_MtCO2e))
        annual.append(outcome)
    return annual,transfers
def group(folder):
    data=pd.read_csv(folder/'review_cases.csv',keep_default_na=False)
    choices=['B','A','N','Y_A','N_N','C','selfB','exactCenter','seedCenter']
    if (OUT/'selfC'/'checks.json').exists():choices+=['selfC']
    marketcases=['m29','lihigh','bth10','flat','pms','r30','r50','road']
    for row in data.itertuples(index=False):
        if row.status!='verified' or row.key not in ['S4Y','S4N',*marketcases]:continue
        choices.extend([row.anchor,row.plan,row.replay,row.S1_upper,row.ref_self_solution])
    transfers=pd.read_csv(folder/'transplanted.csv',keep_default_na=False)
    choices+=list(transfers[transfers.case.isin(marketcases)].source)
    trips=[];annual=[]
    for name in sorted(set(choices)):
        targets=[identifier(name)]
        if identifier(name)=='B':targets+=[joint(k) for k in marketcases]
        for tag in targets:
            a,b=measure(name,tag)
            annual+=a;trips+=b
    a=pd.DataFrame(annual);b=pd.DataFrame(trips)
    q=[]
    for (name,tag),v in a.groupby(['job','market'],sort=False):
        assert len(v)==7
        used=v.applied.iloc[0]
        r=dict(job=name,market=tag,occurs_in_model=bool(used),given_net_Mt=v.w@v.minimum_net_export_at_given_q_Mt,
               given_output_PV_100M=v.fixed_q_freight_PV.sum(),minimum_given_output_PV_100M=v.fixed_q_freight_PV_L.sum(),
               minimum_capacity_only_PV_100M=v.y_only_freight_PV_L.sum(),minimum_segment_Mt=v.w@v.y_only_min_segment_Mt)
        if used:
            f=total(name);s=b[b.job==name]
            r.update(national_market_Mt=f['cement_Mt'],net_transfers_pct=100.*r['given_net_Mt']/f['cement_Mt'],
                     segment_Mt=v.w@v.gross_eq_segments_Mt,
                     cargo_Mt=v.w@v.physical_market_segments_Mt,dispatch_PV=v.actual_PV_100M.sum(),
                     max_possible_rerouting_savings=v.avoidable_given_output_PV_100M.sum())
            close(s.integrated_cargo_Mt.sum(),r['cargo_Mt']);close(s.invoice_PV_100M.sum(),r['dispatch_PV'])
        q.append(r)
    od=b.groupby(['job','origin','destination','route','mode','cargo'],as_index=False)[
             ['integrated_eq_Mt','integrated_cargo_Mt','invoice_PV_100M','footprint_MtCO2e']].sum()
    for n,x in od.groupby('job'):assert n in choices and x.invoice_PV_100M.sum()>0.
    output(a,folder,'freight_constraints');output(q,folder,'freight_alternatives');output(b,folder,'product_route_years');output(od,folder,'product_corridors')
    print('markets',len(q),'periods',len(a),'routes',len(od),flush=True)
if __name__=='__main__':group(Path(sys.argv[1]))
