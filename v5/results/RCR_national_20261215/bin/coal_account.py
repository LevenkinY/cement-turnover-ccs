"""Independently add the omitted common coal baseline to each matched objective.
Do not add purchases twice. Origin prices, kiln-specific heat and 2025 road charges come
from the original model inputs, and all operating plans keep their own accounting basis."""
from panel import *
from functools import lru_cache
@lru_cache(None)
def geometry(fleet,digest):
    choices=list((DATA/'fleet_revisions'/fleet).glob('af_freight_grid*.json'))
    candidates=[f for f in choices if sha(f)==digest]
    assert len(candidates)==1
    f=candidates[0];return js(f)['annual_km']
@lru_cache(None)
def external(fleet):
    p=DATA/'fleet_revisions'/fleet/'model_input/technology/external_technology_paths.csv'
    ee=pd.read_csv(p).set_index('year').ee_central
    assert ee.loc[2025]==0 and (ee.reindex(YEARS).notna()).all()
    return ee
def initial(k,m,ds):
    fr=m['fr'];km=geometry(m['fleet'],fr['geometry_sha256'])
    with gzip.open(OUT/k/'lines.csv.gz','rt') as file:
        rows=[]
        for r in csv.DictReader(file):
            if int(r['year'])!=2025:break
            rows.append(r)
    assert len(rows)==int(ds['y']) and len(set(r['plant_id'] for r in rows))==len(rows)
    base_rate=0.
    for fuel,field in [('bio','af_bio'),('wst','wst')]:
        masses=[float(r[field]) for r in rows]
        assert abs(math.fsum(masses)/1000.-ds[field])<1.e-7
        charge=math.fsum(q*(km[fuel][r['plant_id']]-fr['reference_road_km'][fuel]) for q,r in zip(masses,rows))
        base_rate+=charge*fr['rate_CNY_per_t_km'][fuel]*fr['tonnes_per_tce'][fuel]/1000.
    return base_rate
def compute(key):
    q=information(key)
    folder=F/('s1_ordered' if q['matrix']=='B' else q['matrix'])
    m=js(folder/'meta.json')
    assert m['core_sha']==q['core_sha']
    d=cal(key).set_index('year');s=pd.read_csv(OUT/key/'cost_100M.csv').set_index('year')
    f=pd.read_csv(OUT/key/'AF.csv').groupby('year').sum(numeric_only=True)
    base=d.loc[2025];h0=base.heat/base.q;ee=external(m['fleet'])
    std=schedule(m)[1];listed=[]
    local=initial(key,m,base)
    for t,y in enumerate(YEARS):
        r=d.loc[y];price=m['coal'][str(y)];fee=s.loc[y];pv=std[t]
        assert abs(pv-r.pv)<1.e-7
        # Independent route 1, from the demand input and the 2025 mean heat rate.
        required=m['cement_demand_Mt'][str(y)]*m['clinker_ratio'][str(y)]
        assert abs(required-r.q)<1.e-5
        constant=required*h0*(1-ee.loc[y])*pv*price/100.
        expense_coal=r.purchased_coal_Mtce*price*pv/100.
        assert abs(r.heat-r.purchased_coal_Mtce-r.af_supply)<1.e-6
        if t:
            assert abs(f.loc[y].ktce-r.af_supply*1000.)<.0001
            af=f.loc[y].bill_kCNY*pv/1.e5
            handle=r.af_supply*m['af_opex']*pv/100.
            delta=fee.heat_dispatch+fee.AF_bio_premium+fee.AF_operation_and_procurement+fee.AF_trucking-handle
        else:
            af=(r.af_supply*price+local)*pv/100.
            # Base AF has parity at its reference distance, plus the initial road difference.
            delta=local*pv/100.
            assert abs(fee.fixed_constant-(40.*r.capacity+r.af_supply*m['af_opex'])*pv/100.-delta)<2.e-5,(key,fee.fixed_constant,delta)
        # Independent route 2, actual coal and prepared AF invoices minus the
        # original objective's dispatch deviations and purchase differences.
        actual=expense_coal+af;alternate=actual-delta
        assert abs(constant-alternate)<.00004,(key,y,constant,alternate)
        listed.append(dict(job=key,matrix=q['matrix'],year=y,pv=pv,required_Mt=required,efficiency=ee.loc[y],
              mean_heat_tce_per_t=h0,coal_rate=price,actual_coal_Mtce=r.purchased_coal_Mtce,coal_bill=expense_coal,
              AF_bill=af,full_fuel=actual,objective_increment=delta,add_back=constant,
              add_back_verified=alternate,difference=constant-alternate))
    return listed
def report(folder):
    panels=pd.read_csv(folder/'pairs.csv',keep_default_na=False)
    roster=set()
    for name in ('plan','anchor','replay','ref_self_Usource','upper_source'):
        roster.update(panels[name])
    for name in ['B','C','adjacentClean','seedCenter']:roster.add(name)
    base=[];data={};summaries=[]
    for name in sorted(roster):
        entries=compute(name);base.extend(entries)
        x=pd.DataFrame(entries)
        data[name]=x.add_back.to_numpy()
        summaries.append(dict(job=name,matrix=x.matrix.iloc[0],model_cost=cny(information(name)['obj']),
              omitted_coal=x.add_back.sum(),omitted_2025=x.add_back.iloc[0],future_base=x.add_back.iloc[1:].sum(),
              full_fuel_total=x.full_fuel.sum(),actual_coal=x.coal_bill.sum(),actual_AF=x.AF_bill.sum(),
              model_including_coal=cny(information(name)['obj'])+x.add_back.sum(),error=x.difference.abs().max()))
    results=[]
    for t in panels.itertuples():
        K=data[t.anchor];v=math.fsum(K)
        refs=[t.plan,t.replay,t.ref_self_Usource,t.upper_source]
        err=max(abs(K-data[name]).max() for name in refs)
        assert err<1.e-5 and v>0.,(t.series,err)
        # A wider additive rounding guard is used in denominators only. The
        # common constant cancels algebraically from every matched cost difference.
        lo=t.global_L+v-.001;hi=t.global_U+v+.001
        l,u=t.regret_L,t.regret_U
        assert abs(max(0.,t.replay_L+v-(t.global_U+v))-l)<.00001
        assert abs((t.replay_U+v)-(t.global_L+v)-u)<.00001
        results.append(dict(series=t.series,env=t.real,plan=t.plan,replay=t.replay,original_L=t.global_L,original_U=t.global_U,
             original_gap_pct=t.gap1_pct,baseline_coal=v,mismatch_max=err,inclusive_L=lo,inclusive_U=hi,
             gap_inclusive_pct=100.*(1.-lo/hi),loss_L=l,loss_U=u,original_loss_low_pct=t.regret_low_pct,
             original_loss_high_pct=t.regret_high_pct,inclusive_loss_low_pct=100.*l/hi,inclusive_loss_high_pct=100.*u/lo))
    output(base,folder,'coal_baseline_years');output(summaries,folder,'coal_bills')
    output(results,folder,'cost_including_coal')
    print('coal audit',len(summaries),'points',len(results),'pairs',max(abs(d['difference']) for d in base))
if __name__=='__main__':report(Path(sys.argv[1]))
