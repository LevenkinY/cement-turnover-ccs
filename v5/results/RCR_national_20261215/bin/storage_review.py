"""Fixed-physical-flow check of storage candidate screening.
Hold every source-year and the DSA/EOR split, expand destinations to all usable sites
within 500 km, and retain annual injection rates and cumulative inventory jointly.
This is not a free asset/technology bound and includes no economies of shared infrastructure."""
from ledger import *
from scipy.optimize import linprog
STORE=W/'storage_review'
def graph(tag):
    a=Core(tag)
    m,f=physical_metadata(a);fl=pd.read_csv(f/'fleet.csv').set_index('plant_id').sort_index()
    tab=pd.read_csv(DATA/'fleet_revisions'/m['fleet']/'model_input/storage/storage_data_tif.csv')
    s=tab.loc[(tab.dsa_capacity+tab.eor_capacity)>=10.].set_index('storage_idx',verify_integrity=True).sort_index()
    p=fl.index.values;idx=s.index.values
    x,y=np.deg2rad(fl.latitude.values),np.deg2rad(s.latitude.values)
    v=np.sin((x[:,None]-y)/2.)**2+np.cos(x[:,None])*np.cos(y)*np.sin(np.deg2rad(fl.longitude.values[:,None]-s.longitude.values)/2.)**2
    km=2.*6371.*np.arcsin(np.sqrt(v))
    native={};rate={};volume={}
    for k in ['dsa','eor']:
        src=np.array([rowid(n)[:2] for n in a.names if n.startswith('f_p_'+k+'(') and n.endswith('_1)')])
        assert len(src)==m[k+'_count']
        live=np.zeros(km.shape,bool)
        live[np.searchsorted(p,src[:,0]),np.searchsorted(idx,src[:,1])]=True
        assert live.sum()==len(src) and np.max(km[live])<=500.+1.e-8
        native[k]=live
        volume[k]=s[k+'_capacity'].values*1000.
        rate[k]=np.minimum(35000.,np.minimum(volume[k]/30.,s[k+'_rate'].values*1000.))
    assert s.is_offshore.dtype==bool
    return SimpleNamespace(s=s,p=p,j=idx,km=km,native=native,capacity=volume,rate=rate,offshore=s.is_offshore.values,fl=fl)
def one(key,obj):
    info=js(OUT/key/'checks.json');tag=info['matrix']
    m=js((F0 if tag=='B' else F/tag)/'meta.json')
    factor=np.array([1.,.934,.872,.815,.761,.711,.664,.620]) if m['review_settings']['ts_learning'] else np.ones(8)
    w,df=schedule(m)
    data=pd.read_csv(OUT/key/'storage.csv');data['t']=(data.year-2025)//5
    checks=[];facts=[]
    for k in ['dsa','eor']:
        use=data[data.kind==k].copy()
        space=obj.capacity[k];rate=obj.rate[k]
        eligible=(obj.km<=500.)&(rate[None,:]>0.)&(space[None,:]>0.)
        nominal=obj.native[k]
        unit=.26*obj.km*(1+.55*obj.offshore[None,:])+(25 if k=='dsa' else 20)*(1.+2.*obj.offshore[None,:])
        actual=use.physical_kt.to_numpy()
        record=dict(key=key,kind=k,total_active_hosts=int(use.source.nunique()),total_active_sinks=int(use.sink.nunique()),
                    all_eligible=int(eligible.sum()),eligible_in_model=int((nominal&eligible).sum()),
                    host_without_positive_rate=int(sum(eligible.sum(axis=1)==0)),existing_100M=use.pv_100M.sum())
        if not len(use):
            checks.append(dict(record,full_optimum_100M=0.,difference_100M=0.,full_energy_Mt=0.,full_dual_gap_kCNY=0.))
            continue
        src=np.searchsorted(obj.p,use.source);dst=np.searchsorted(obj.j,use.sink);tt=use.t.to_numpy()
        assert np.all(eligible[src,dst]) and np.all(nominal[src,dst])
        weight=df[tt]*factor[tt]
        old=actual*unit[src,dst]*weight/1.e5
        close(old,use.pv_100M,1.e-6,'T&S cost by route')
        record.update(existing_haul_100M=float((actual*.26*obj.km[src,dst]*(1+.55*obj.offshore[dst]))@weight/1.e5),
                existing_storage_100M=float((actual*(25 if k=='dsa' else 20)*(1.+2.*obj.offshore[dst]))@weight/1.e5),
                annual_weighted_Mt=float(w[tt]@actual/1000),mean_km=float((w[tt]*actual)@obj.km[src,dst]/(w[tt]@actual)),
                offshore_Mt=float((w[tt]*actual)@obj.offshore[dst]/1000))
        count=len(obj.j)
        annual=np.bincount(tt*count+dst,weights=actual,minlength=8*count).reshape(8,count)
        total=w@annual
        assert np.max(annual-rate[None,:])<.001 and np.max(total-space)<.001
        record.update(annual_cap_hits=int(np.sum((annual>1.e-7)&(abs(annual-rate[None,:])<1.e-4))),
             stock_cap_hits=int(np.sum((total>1.e-7)&(abs(total-space)<1.e-4))),
             max_stock_util=float(np.divide(total,space,out=np.zeros_like(total),where=space>0).max()))
        for t in range(1,8):
            rr=annual[t];ix=rr>1.e-6
            rates=rr[ix]/rate[ix]
            facts.append(dict(key=key,kind=k,year=YEARS[t],sinks=int(sum(ix)),active_Mt=rr.sum()/1.e3,
                              at_limit=int(sum(abs(rr[ix]-rate[ix])<1.e-4)),in_top_decile=int(sum(rates>=.9)),
                              frac_at_limit=float(rr[ix][abs(rr[ix]-rate[ix])<1.e-4].sum()/rr.sum()) if sum(ix) else None,
                              max_rate=float(rates.max(initial=0.)),max_stock=float((total[ix]/space[ix]).max(initial=0.))))
        # The input includes 2025 only if a positive observed pilot was modeled.
        demand=use.groupby(['source','t'],as_index=False).physical_kt.sum()
        pid=np.searchsorted(obj.p,demand.source)
        eq,dest=np.where(eligible[pid]);source=pid[eq];period=demand.t.to_numpy()[eq];n=len(period)
        c=unit[source,dest]*factor[period]*df[period]
        h=np.arange(n)
        I=sp.csc_matrix((np.ones(n),(eq,h)),shape=(len(demand),n))
        J=sp.csc_matrix((np.r_[np.ones(n),w[period]],(np.r_[dest+period*count,dest+8*count],np.tile(h,2))),shape=(count*9,n))
        caps=np.r_[np.tile(rate,8),space];needs=demand.physical_kt.to_numpy()
        res=linprog(c,A_ub=J,b_ub=caps,A_eq=I,b_eq=needs,method='highs-ds',options=dict(primal_feasibility_tolerance=1.e-8,dual_feasibility_tolerance=1.e-8))
        assert res.success,res.message
        pi=res.eqlin.marginals;mu=np.minimum(0.,res.ineqlin.marginals)
        discount=np.zeros(len(needs));np.maximum.at(discount,eq,I.T@pi+J.T@mu-c)
        dual=math.fsum((pi-discount)*needs)+math.fsum(mu*caps)
        assert abs(dual-res.fun)<.05 and first_bad(I@res.x-needs)<.0001 and max(J@res.x-caps)<.0001
        assert res.fun/1.e5<=old.sum()+.0001,(res.fun,old.sum())
        extra=~nominal[source,dest]
        record.update(full_optimum_100M=res.fun/1.e5,difference_100M=old.sum()-res.fun/1.e5,full_dual_gap_kCNY=abs(dual-res.fun),
                full_energy_Mt=float(w[period]@res.x/1000),outside_Mt=float(w[period[extra]]@res.x[extra]/1000),
                extra_positive=int(sum(res.x[extra]>1.e-7)),full_sinks=int(len(np.unique(dest[res.x>1.e-7]))),
                full_mean_km=float((res.x*w[period])@obj.km[source,dest]/(w[period]@res.x)))
        checks.append(record)
    d=STORE/key;d.mkdir(parents=True,exist_ok=True)
    output(checks,d,'sensitivity');output(facts,d,'annual')
    dump(d/'check.json',dict(name=key,code=sha(__file__),source=info['x_digest'],checked=True))
    print(key,[(r['kind'],round(r['existing_100M'],4),round(r['difference_100M'],5)) for r in checks],flush=True)
def run(keys):
    group=defaultdict(list)
    for k in keys:
        if (STORE/k/'check.json').exists():continue
        a=js(OUT/k/'checks.json');tag=a['matrix']
        meta=js((F0 if tag=='B' else F/tag)/'meta.json')
        group[meta['fleet'],meta['review_settings']['sink_graph'],meta['dsa_count'],meta['eor_count']].append(k)
    for kk,items in group.items():
        a=graph(js(OUT/items[0]/'checks.json')['matrix'])
        for k in items:one(k,a)
        del a;gc.collect()
if __name__=='__main__':run(sys.argv[1:])
