"""Reconstruct economic components from physical decisions, not MPS family labels.
The final y coefficient includes a renewal terminal credit. This module separates it
from operating cost, checks both asset vintages, and checks physical-flow O&M.
All money columns are 100 million discounted CNY unless named otherwise."""
from panel import *
from physics import lineframes
from scipy.optimize import linprog
from src_v5.model.terminal_service import remaining_share
ACCOUNTS=W/'accounts';ACCOUNTS.mkdir(exist_ok=True)
def parameters(name):
    tag=information(name)['matrix'];tag=CEN if tag=='B' else tag
    return js(F/tag/'meta.json'),F/tag
def constant(m,fl):
    # Every market alternative keeps the original 2025 origin/destination services.
    # This transport LP is separable from all subsequent decisions.
    surf=DATA/'provincial_cement_market'
    routes=pd.read_csv(surf/'routes.csv');n=len(routes)
    targets=m['provincial_demand']['2025'];names=sorted(targets)
    pos={p:i for i,p in enumerate(names)};kappa=m['clinker_ratio']['2025']
    production=(fl.base_u*fl.cap_ktpa).groupby(fl.province).sum().reindex(names,fill_value=0.)
    rhs=pd.Series(targets).reindex(names).to_numpy()-production.to_numpy()/kappa
    assert abs(rhs.sum())<1.e-5
    d=np.zeros((len(names),n))
    for j,f in enumerate(routes.itertuples(index=False)):
        d[pos[f.destination],j]=1.;d[pos[f.origin],j]=-1.
    price=routes.unit_cost_cny_per_physical_t.to_numpy()*np.where(routes.cargo=='clinker',kappa,1.)
    assert price.min()>0.
    res=linprog(price,A_eq=d,b_eq=rhs,method='highs-ds')
    assert res.success
    pi=res.eqlin.marginals;frac=max(1.,np.max((d.T@pi)/price))
    pi=pi/(frac+1.e-12)
    assert np.max(d.T@pi-price)<=1.e-8
    best=math.fsum(rhs*pi)
    assert abs(res.fun-best)<.01 and first_bad(d@res.x-rhs)<1.e-5
    return ((best-.01)*2.5/1.e5,(res.fun+.01)*2.5/1.e5)
def revalue(name):
    target=ACCOUNTS/name
    if (target/'checked.json').exists():return js(target/'checked.json')
    x=lineframes(name);m,folder=parameters(name)
    f=pd.read_csv(folder/'fleet.csv').set_index('plant_id').sort_index()
    assert x[0].index.equals(f.index) and f.base_u.min()>0.
    cap=f.cap_ktpa.to_numpy();q0=x[0].q.to_numpy();r=m['discount'];w,pv=schedule(m)
    avg=x[0].heat.sum()/q0.sum()
    dist=(1.+r)**(2025-YEARS)
    ef=(x[0].co2_process.to_numpy()+2.6604*x[0].heat.to_numpy())/q0
    design=np.maximum(1.,.9*cap*ef*1.05)/1000.
    imult=np.clip(design**(-.20),.6,1.3);omult=np.clip(design**(-.10),.6,1.3)
    last=x[7].y.to_numpy()
    age=np.cumsum(w[::-1])[::-1]
    redate=np.array([x[t].r.to_numpy() for t in range(8)])
    assert max(redate.sum(axis=0))<=1.
    window=np.where(redate.sum(axis=0)>.5,40.-age@redate,np.maximum(f.expiry.values-2060.,0.))
    assert np.min(window)>-1.e-7
    old=pd.read_csv(OUT/name/'cost_100M.csv').set_index('year')
    charge=pd.read_csv(OUT/name/'AF.csv')
    version=m.get('terminal_value_mode','host_service')
    assert version in ('none','host_service')
    decline=np.array([m.get('capture_multiplier',{str(y):z for y,z in zip(YEARS,[1.,.934,.872,.815,.761,.711,.664,.620])})[str(y)] for y in YEARS])
    external=pd.read_csv(DATA/'fleet_revisions'/m['fleet']/'model_input/technology/external_technology_paths.csv').set_index('year')
    raw=old.loc[2025]
    clo,chi=constant(m,f)
    assert raw.product_trade>=clo-1.e-5
    baseline=raw.fixed_constant;cost0=baseline+raw.product_trade
    credits=defaultdict(float);rows=[];vintages=[];power=[]
    for t,year in enumerate(YEARS[1:],1):
        data=x[t];n=old.loc[year]
        keep=data.y.to_numpy();add=data.ccs_new_design.to_numpy();renew=data.r.to_numpy()
        full=(data.f_p_dsa+data.f_p_eor).to_numpy();inst=data.k_ccs.to_numpy()
        prev=x[t-1].k_ccs.to_numpy()
        ref=1500.*decline[t]*imult
        scale=1.e-5
        capture=ref*add*dist[t]*scale
        renewal=400.*cap*renew*dist[t]*scale
        fee=40.*np.dot(cap,keep)*pv[t]*scale
        variable=325.*decline[t]*np.dot(omult,full)*pv[t]*scale
        ref_variable=325.*decline[t]*np.sum(full)*pv[t]*scale
        fixed=60.*decline[t]*np.dot(omult,inst)*pv[t]*scale
        recon=.05*dist[t]*scale*np.dot(ref,prev*renew*keep)
        close(data.ccs_reconnected.to_numpy(),prev*renew*keep,2.e-5,'reconnection')
        close(n.capture_investment,capture.sum(),2.e-5,'capital')
        close(n.renewal_net,renewal.sum(),2.e-5,'renewal')
        close(n.capture_reconnection,recon,2.e-5,'reconnection value')
        close(n.capture_fixed_OM,fixed,2.e-5,'fixed O&M')
        close(n.capture_variable_fossil+n.capture_variable_bio+n.capture_variable_RDFbio,variable,2.e-5,'variable O&M')
        af_capital=dist[t]*m['af_capex']*data.af_add.sum()*scale
        close(af_capital,n.AF_investment,2.e-5,'AF capital')
        early=17.*dist[t]*scale*np.dot(cap*np.maximum(0.,f.expiry.values-year)/40.,data.close-data.exit_recorded)
        close(n.early_retirement,early,2.e-5,'exit cost')
        # The CCS stock has survived to the horizon only at the selected terminal hosts.
        def credit(cost,life):
            if version=='none':return 0.
            d0=min(age[t],life);d1=np.minimum(age[t]+window,life)
            fraction=((1.+r)**(-d0)-(1.+r)**(-d1))/(1.-(1.+r)**(-life))
            return -float(np.dot(cost*last,fraction))
        cc,rr=credit(capture,25),credit(renewal,40)
        credits['CCS']+=cc;credits['renewal']+=rr
        vintages.append(dict(vintage=year,age=age[t],surviving_CCS_Mtpa=(add@last)/1000.,
                lost_CCS_Mtpa=add@(1.-last)/1000.,capture_additions_Mtpa=add.sum()/1000.,
                gross_capture=capture.sum(),credit_CCS=cc,gross_renewal=renewal.sum(),credit_renewal=rr,
                reference_variable=ref_variable,scaled_variable=variable,
                fixed_OM=fixed,physical_Mt=full.sum()/1000.,variable_scale=(variable/ref_variable if ref_variable>1.e-7 else None),
                additions_above_stock_increase_kt=float(sum(np.maximum(0.,add-np.maximum(0.,inst-prev))))))
        close(fee+(credits['renewal'] if t==7 else 0.),n.capacity_retention,2.e-5,'fixed operating incl terminal')
        close(credits['CCS'] if t==7 else 0.,n.capture_terminal,2.e-5,'end capture service')
        tariff=charge[charge.year==year];total=tariff.ktce.sum()
        price=m['coal'][str(year)]
        assert abs(total-data.af_bio.sum()-data.wst.sum())<.001
        purchases=tariff.bill_kCNY.sum()*pv[t]*scale
        saved=-price*total*pv[t]*scale
        handling=total*m['af_opex']*pv[t]*scale
        close(purchases+saved+handling,n.AF_bio_premium+n.AF_operation_and_procurement+n.AF_trucking,3.e-5,'delivered purchases net')
        deviation=(data.heat.sum()-(1.-external.ee_central.loc[year])*avg*data.q.sum())*price*pv[t]*scale
        close(deviation,n.heat_dispatch,3.e-5,'departure from base heat')
        rec=dict(year=year,capacity_operation=fee,renewal_gross=renewal.sum(),renewal_residual=credits['renewal'] if t==7 else 0.,
                    early_exit=early,high_load=n.high_load,dispatch_fuel=deviation,product_transport=n.product_trade,
                    AF_capital=af_capital,AF_handling=handling,AF_delivered_purchase=purchases,avoided_coal=saved,
                    capture_capital=capture.sum(),capture_residual=credits['CCS'] if t==7 else 0.,capture_reconnect=recon,
                    capture_fixed_OM=fixed,capture_variable_OM=variable,DSA_shipping_storage=n.DSA_transport_storage,EOR_shipping_storage=n.EOR_transport_storage_net)
        rec['sum']=math.fsum(v for k,v in rec.items() if k!='year')
        close(n.total,rec['sum'],4.e-5,'economic ledger')
        rows.append(rec)
    df=pd.DataFrame(rows).set_index('year');tot=df.sum()
    close(cost0+tot['sum'],information(name)['obj']/1.e5,1.e-4,'discounted total')
    d0=ACCOUNTS/name;d0.mkdir(parents=True,exist_ok=True)
    output(df.reset_index(),d0,'annual');output(vintages,d0,'vintages')
    report=dict(job=name,constant=baseline,observed_2025_trade=raw.product_trade,min_2025_trade_L=clo,min_2025_trade_U=chi,
                separable_L=baseline+clo,separable_U=baseline+chi,base_raw=cost0,base_trade_excess_L=max(0.,raw.product_trade-chi),
                reference_variable=sum(v['reference_variable'] for v in vintages),**tot.to_dict(),
                recomputed=tot['sum']+cost0,check=tot['sum']+cost0-information(name)['obj']/1.e5,
                terminal_mode=version,code=sha(__file__))
    dump(target/'checked.json',report);return report
def decompose(src,dst):
    P=total(src);G=total(dst)
    e=G['fossil_eor']-P['fossil_eor']
    delta=lambda key:G[key]-P[key]
    bio_lost=-2.6604*delta('af_bio');rdf_lost=-1.3302*delta('wst')
    fossil=delta('co2_total')
    close(fossil,bio_lost+rdf_lost+delta('no_AF_gross'))
    # Accounted = gross fossil/process - fossil capture + EOR return - credit + utilities.
    credit_loss=-delta('credit');slack=-delta('accounted')
    assert parameters(src)[0]['eor_retention']==parameters(dst)[0]['eor_retention']==.90
    relief=.10*e+slack+delta('utility')
    close(delta('captured'),fossil+credit_loss+relief,1.e-5,'capture')
    close(delta('physical'),delta('captured')+delta('bio_captured')+delta('rdf_captured'),1.e-5,'all physical')
    balance=dict(gross_change=fossil,biomass_displacement=bio_lost,rdf_displacement=rdf_lost,no_AF_gross_change=delta('no_AF_gross'),
         credit_decline=credit_loss,fossil_EOR_return=.10*e,utility_change=delta('utility'),accounted_minus_change=slack,
         fossil_capture_change=delta('captured'),bio_capture_change=delta('bio_captured'),rdf_biogenic_change=delta('rdf_captured'),
         pure_bio_net=delta('bio_captured')+credit_loss,physical_change=delta('physical'),
         early_physical=delta('capture_by2045'),late_physical=delta('physical')-delta('capture_by2045'))
    a=revalue(src);b=revalue(dst)
    cols=['capacity_operation','renewal_gross','renewal_residual','early_exit','high_load','dispatch_fuel','product_transport','AF_capital',
          'AF_handling','AF_delivered_purchase','avoided_coal','capture_capital','capture_residual','capture_reconnect','capture_fixed_OM',
          'capture_variable_OM','DSA_shipping_storage','EOR_shipping_storage']
    values={k:b[k]-a[k] for k in cols};values['initial_difference']=b['base_raw']-a['base_raw']
    values['net']=sum(values.values())
    close(values['net'],delta('obj'),1.e-4,'net change')
    if G['physical']>0. and P['physical']>0.:
        low=a['reference_variable']/P['physical'];high=b['reference_variable']/G['physical']
        volume=(low+high)*.5*delta('physical')
        timing=(high-low)*.5*(G['physical']+P['physical'])
        scale=(b['capture_variable_OM']-b['reference_variable'])-(a['capture_variable_OM']-a['reference_variable'])
        close(volume+timing+scale,values['capture_variable_OM'])
        balance.update(variable_OM_volume=volume,variable_OM_timing=timing,variable_OM_scale=scale,variable_OM_total=values['capture_variable_OM'])
    return balance,values
def write_panel(folder):
    panel=pd.read_csv(folder/'pairs.csv',keep_default_na=False)
    keys=set(pd.read_csv(folder/'summary_by_point.csv').job)
    for col in ['ref_self_Usource','upper_source','anchor','replay','plan']:keys.update(panel[col])
    summary=[revalue(k) for k in sorted(keys)]
    output(summary,folder,'physical_cost_reconstruction')
    rows=[];intervals=[];effects=[];energy=[]
    for t in panel.itertuples(index=False):
        for comp,src,dst in [('correction',t.plan,t.replay),('fixed_assets',t.ref_self_Usource,t.replay),('paired_vector',t.anchor,t.replay),('best_upper',t.upper_source,t.replay)]:
            balance,costs=decompose(src,dst)
            kind=dict(series=t.series,contrast=comp,source=src,destination=dst)
            rows.append(dict(kind,**costs));effects.append(dict(kind,**balance))
        d=revalue(t.anchor);den1=t.global_U-d['separable_L'];den2=t.global_L-d['separable_U']
        assert den1>0. and den2>0.
        intervals.append(dict(series=t.series,initial_L=d['separable_L'],initial_U=d['separable_U'],global_U=t.global_U,global_L=t.global_L,
                initial_fraction_pct=100.*d['separable_L']/t.global_U,incremental_gap_pct=100.*(t.global_U-t.global_L)/(t.global_U-d['separable_U']),
                future_regret_L_pct=100.*t.regret_L/den1,future_regret_U_pct=100.*t.regret_U/den2))
    for k in sorted(keys):
        q=total(k);s=information(k)
        base=cal(k).iloc[0]
        for regime in ['direct','clean_electric','clean_gas','historic_gas']:
            f=utility_intensity(regime)
            em=q['co2_net']+q['physical']*f+base.co2_net*base.w
            terminal=q['co2_net_2060']+q['physical_2060']*f
            energy.append(dict(job=k,regime=regime,intensity_t_per_t=f,physical=q['physical'],utility_total=q['physical']*f,scope_total=em,
                          cumulative_excess_Mt=em-s['budget_Mt'],terminal=terminal,terminal_excess_Mt=terminal-s['terminal_Mt']))
    output(rows,folder,'cost_changes');output(effects,folder,'capture_changes');output(intervals,folder,'net_of_common_cost');output(energy,folder,'utilities_static')
    print(len(summary),'points',len(rows),'contrasts',flush=True)
if __name__=='__main__':
    if sys.argv[1]=='panel':write_panel(Path(sys.argv[2]))
    else:
        for k in sys.argv[1:]:
            q=revalue(k)
            print(k,round(q['recomputed'],3),round(q['renewal_residual'],4),round(q['capture_residual'],4),q['check'],flush=True)
