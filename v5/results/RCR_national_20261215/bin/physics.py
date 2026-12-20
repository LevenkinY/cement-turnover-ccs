"""Path-specific physical tests, distinct from the welfare comparisons.
Inputs are independently verified ledger points. Production is in kt, heat in ktce.
The preventive bounds are deliberately optimistic and omit product markets, equipment,
expansion, capture siting, operating continuity of technologies, and all economic restrictions."""
from ledger import *
from scipy.optimize import linprog
PHY=W/'physics'
def information(k):
    q=js(OUT/k/'checks.json');assert q['pass_check'] and q['name']==k
    return q
def lineframes(k):
    d=pd.read_csv(OUT/k/'lines.csv.gz')
    return {int((y-2025)//5):u.set_index('plant_id').sort_index() for y,u in d.groupby('year')}
def flows(name):
    if name in ('A','N'):
        with np.load(B/(name+'.npz')) as f:arc=f['arc']
    elif name in ('B','C','route3') or name in ARCHIVE:
        a=Core(identifier(name));x,arc=readpoint(a,name)
    else:
        with np.load(R/name/'solution.npz') as f:arc=f['arc']
    assert packed_hash(arc)==information(name)['arc_digest']
    return arc
def maxflow(cell,k,cap,burn):
    # Dual of a bipartite maximum flow gives a covering certificate for each edge.
    q=burn[k]>1.e-10
    if not q.any():return 0.,0.
    arc=cell[q];ij=k[q]
    c,ci=np.unique(arc,return_inverse=True);ii,ki=np.unique(ij,return_inverse=True)
    m=len(arc)
    A=sp.csc_matrix((np.ones(2*m),(np.r_[ci.ravel(),len(c)+ki.ravel()],np.tile(np.arange(m),2))),shape=(len(c)+len(ii),m))
    rhs=np.r_[cap[c],burn[ii]]
    r=linprog(-np.ones(m),A_ub=A,b_ub=rhs,method='highs-ds',
        options=dict(primal_feasibility_tolerance=1.e-8,dual_feasibility_tolerance=1.e-8))
    if not r.success:raise ValueError(r.message)
    v=np.maximum(0.,-r.ineqlin.marginals)
    v+=max(0.,1.-np.min(A.T@v))/2
    err=max(abs(r.fun+rhs@v),max(A@r.x-rhs,default=0.),-min(r.x,default=0.))
    assert err<2.e-5
    return -r.fun,err
def compress(g,keep):
    if not len(keep):return [np.zeros(0,int),np.zeros(0,int),np.zeros(0,float)]
    c,k,cap,d,back=group(g,keep)
    return [c,k,cap]
def mat_lp(g,lim,eq,rhs,c,lo,hi):
    res=linprog(c,A_ub=g,b_ub=lim,A_eq=eq,b_eq=rhs,bounds=np.column_stack([lo,hi]),method='highs-ds',
                options=dict(primal_feasibility_tolerance=1.e-8,dual_feasibility_tolerance=1.e-8))
    if not res.success:
        # Presolve may misclassify narrow decimal replays. Keep every row, bound,
        # tolerance, objective and the independent reduced-cost test unchanged.
        print('Repeat physical LP without presolve',g.shape,res.message,flush=True)
        res=linprog(c,A_ub=g,b_ub=lim,A_eq=eq,b_eq=rhs,bounds=np.column_stack([lo,hi]),method='highs-ds',
                    options=dict(primal_feasibility_tolerance=1.e-8,dual_feasibility_tolerance=1.e-8,presolve=False))
    if not res.success:raise ValueError(res.message)
    assert max(np.max(g@res.x-lim),np.max(np.abs(eq@res.x-rhs)),np.max(lo-res.x),np.max(res.x-hi))<2.e-6
    pi=np.minimum(0.,res.ineqlin.marginals);mu=res.eqlin.marginals
    rc=c-g.T@pi-eq.T@mu
    # Finite primal bounds permit a correction even if returned reduced costs are not exact.
    dual=math.fsum(lim*pi)+math.fsum(rhs*mu)+math.fsum(np.minimum(rc*lo,rc*hi))
    delta=abs(dual-res.fun)
    assert delta<.0005,(delta,dual,res.fun)
    return dual-.001,delta
def envelope(t,arrays,base,v,network,compare=False):
    # Individual line bounds retained, province and payment constraints relaxed.
    status=v['y'].to_numpy()>.5
    idx=np.flatnonzero(status);N=len(idx);mapping=np.full(len(status),-1);mapping[idx]=np.arange(N)
    cap=arrays['capacity'][idx];heat=arrays['thermal'][t,idx];gross=arrays['gross'][t,idx]
    assert np.array_equal(v.index.to_numpy(),arrays['ids'])
    i=[];j=[];src=[];bio=[];available=[]
    z=0
    for block in network:
        if not len(block.k):continue
        slots=mapping[block.ii[block.k]]
        assert np.min(slots)>=0
        i.append(block.c+N+z);j.append(slots);src.append(block.capacity)
        bio.append(np.full(len(slots),block.f=='bio',dtype=bool))
        z+=len(block.capacity)
    supply=np.concatenate(src);r=np.concatenate(i);y=np.concatenate(j);b=np.concatenate(bio)
    energy=np.where(b,2.6604,1.3302);n=len(y)+N
    arcs=np.arange(N,n)
    A=sp.csr_matrix((np.r_[-heat,np.ones(2*len(y))],(np.r_[np.arange(N),r,y],np.r_[np.arange(N),arcs,arcs])),shape=(N+z,n))
    limits=np.r_[np.zeros(N),supply]
    if 'biomass_ceiling' in base:
        solo=heat*(base['biomass_ceiling']/base['theta'][t])
        H=sp.csr_matrix((np.r_[-solo,np.ones(sum(b))],(np.r_[np.arange(N),y[b]],np.r_[np.arange(N),arcs[b]])),shape=(N,n))
        A=sp.vstack([A,H],format='csr');limits=np.r_[limits,np.zeros(N)]
    eq=sp.csr_matrix((cap,(np.zeros(N,int),np.arange(N))),shape=(1,n))
    yr=str(YEARS[t]);target=1000*base['cement_demand_Mt'][yr]*base['clinker_ratio'][yr]
    rhs=np.array([target])
    minimum=float(base.get('min_utilization',.3))
    low=np.r_[np.full(N,minimum),np.zeros(len(y))];upper=np.r_[np.ones(N),limits[r]]
    if compare:
        val,err=mat_lp(A,limits,eq,rhs,np.r_[np.zeros(N),-np.ones(len(y))],low,upper)
        return -val,err
    adj=base['util_intensity'];cred=float(base['credit']);late=.1+.9*adj
    answers={};dual=0.
    for k,c in [('early',np.r_[gross,-energy]),('late',np.r_[late*gross,-late*energy-np.where(b,max(0.,cred-adj)*.9*3.223836,0.)]),
                ('max_AF',np.r_[np.zeros(N),-np.ones(len(y))]),('max_bio',np.r_[np.zeros(N),-b.astype(float)]),
                ('max_wst',np.r_[np.zeros(N),-(~b).astype(float)])]:
        val,err=mat_lp(A,limits,eq,rhs,c,low,upper)
        dual=max(dual,err)
        answers[k]=val if k in ('early','late') else -val
    hold=v.u.to_numpy()[idx]
    assert hold.min()>=minimum-1.e-6 and hold.max()<=1.+1.e-6
    # Closed-form production fixing, with a small relaxation for decimal re-reading.
    l=low.copy();u=upper.copy();l[:N]=np.maximum(minimum,hold-2.e-8);u[:N]=np.minimum(1.,hold+2.e-8)
    fixed,delta=mat_lp(A,limits,eq,rhs,np.r_[np.zeros(N),-np.ones(len(y))],l,u)
    answers['max_given_production']=-fixed
    answers['max_lp_check']=max(dual,delta)
    assert answers['max_AF']+.003>=-fixed>=v.af_bio.sum()+v.wst.sum()-.003
    assert answers['max_bio']+answers['max_wst']+.003>=answers['max_AF']
    return answers
def geometry(meta):
    label=meta['tag']
    if label=='short_radius_joint':return 75,30
    if meta.get('overlay')=='b75':return 75,50
    if meta.get('overlay')=='r30km':return 50,30
    return 50,50
def compute(key,basecase,plan,replay,dest,freeze=True):
    q=information(replay);r=information(basecase);p=information(plan)
    assert q['matrix']==r['matrix'] or (q['matrix'] in ('B',CEN) and r['matrix'] in ('B',CEN))
    assert q['path_sha']==p['path_sha']
    folder=F/(CEN if q['matrix']=='B' else q['matrix']);base=js(folder/'meta.json')
    assert q['core_sha']==base['core_sha'] and r['core_sha']==base['core_sha']
    v=lineframes(replay);x=lineframes(basecase);z=lineframes(plan)
    arr=np.load(OUT/replay/'rated.npz')
    years=YEARS;w=schedule(base)[0];active={t:set(v[t].index[v[t].y>.5]) for t in v}
    early={t:set(x[t].index[x[t].y>.5]) for t in x}
    for t in v:
        assert np.array_equal(v[t][['y','r']].values,z[t][['y','r']].values)
        assert np.array_equal(v[t].index.values,x[t].index.values) and np.array_equal(v[t].index.values,z[t].index.values)
    arc=flows(replay) if freeze else None
    dataset=DATA/'fleet_revisions'/base['fleet']/'af_cells.npz'
    assert sha(dataset)==base['af_cells_sha256'] and sha(folder/'net.npz')==base['net_sha']
    geo=np.load(dataset)
    gfile=np.load(folder/'net.npz')
    bundle=SimpleNamespace(net=folder/'net.npz',meta=base,ports=range(base['port_start']['419']+1+len(gfile['D419_kilns'])))
    years_bundles=defaultdict(list);years_frozen=defaultdict(list)
    ref2030={};rows=[];prior=None;potential={}
    rad=dict(zip(('bio','wst'),geometry(base)))
    for g in blocks(bundle):
        ii=g.kilns;ids=np.searchsorted(arr['ids'],ii)
        assert np.array_equal(arr['ids'][ids],ii)
        t=g.t;year=years[t];fuel=g.fuel;prov=g.p
        field='af_bio' if fuel=='bio' else 'wst'
        y_on=v[t].y.to_numpy()[ids]>.5;y_ref=x[t].y.to_numpy()[ids]>.5
        live=y_on[g.kiln];origin=gfile[f'D{g.j}_origins']
        if prior!=(prov,fuel):
            prior=prov,fuel
            gcells,gids,km,portion=(geo[prov+'_'+k] for k in ('cell','kiln','km',fuel))
            accept=(km<=rad[fuel]*base['fr']['road_factor']+1.e-9)&(portion[gcells]>0)
            cc=gcells[accept];kk=gids[accept]
            def degree(group):return np.bincount(cc[np.isin(kk,list(group))],minlength=len(portion))
            eoy=degree(base['eligible'])
            geos={tau:degree(active[tau]) for tau in range(1,8)}
            bases={tau:degree(early[tau]) for tau in range(1,8)}
        m=geos[t];mn=bases[t]
        pool=base['pools'][str(year)][fuel][prov]
        mass=portion*pool;raw=mass[origin]
        close(raw,g.capacity,1.e-8,'grid shares')
        if pool>0.:
            close(np.bincount(origin[g.cell[live]],minlength=len(m)),m,what='active graph')
            close(np.bincount(origin[g.cell[y_ref[g.kiln]]],minlength=len(m)),mn,what='reference graph')
        actual=v[t][field].to_numpy()[ids]
        planned=np.maximum(0.,z[t][field].to_numpy()[ids])
        assert planned[~y_on].sum()<1.e-4
        keep=np.flatnonzero(live)
        c,k,cap=compress(g,keep)
        low=SimpleNamespace(c=c,k=k,capacity=cap,f=fuel,ii=ids)
        years_bundles[t].append(low)
        single=np.minimum(planned,np.bincount(k,weights=cap[c],minlength=len(ii))).sum()
        served,duality=maxflow(c,k,cap,planned)
        lost=(mn>0)&(m==0);added=(m>0)&(mn==0)
        row=dict(year=year,w=w[t],province=prov,fuel=fuel,radius=rad[fuel],pool=pool,
                 eoy_coverage=mass[eoy>0].sum(),potential_coverage=raw.sum(),reference_coverage=mass[mn>0].sum(),
                 active_coverage=mass[m>0].sum(),shared_coverage=mass[m>1].sum(),one_host_coverage=mass[m==1].sum(),
                 sources=int(sum(m>0)),shared_sources=int(sum(m>1)),overlap_without_exclusion=mass@m,
                 gross_lost=mass[lost].sum(),gross_added=mass[added].sum(),
                 lost_by2030=mass[lost&(geos[1]==0)].sum(),lost_by2035=mass[lost&(geos[min(t,2)]==0)].sum(),
                 lost_by2040=mass[lost&(geos[min(t,3)]==0)].sum(),lost_by2045=mass[lost&(geos[min(t,4)]==0)].sum(),
                 planned=planned.sum(),actual=actual.sum(),deliverable=served,unserved=planned.sum()-served,
                 no_single_access=planned.sum()-single,competition=single-served,flow_check=duality)
        assert min(row['competition'],row['no_single_access'],row['active_coverage']-row['actual'])>-2.e-5
        close(row['reference_coverage']-row['active_coverage'],row['gross_lost']-row['gross_added'])
        if freeze:
            # No new allocation parameter: lock the shares physically shipped in 2030 to the same recipients.
            # The unassigned fraction remains a flexible cell. Capacity of a reserved but closed host is lost.
            off=g.offset;f=np.maximum(0.,arc[off:off+len(g.km)])
            shipment=np.bincount(origin[g.cell],weights=f,minlength=len(mass))
            if t==1:
                denom=np.maximum(mass,shipment);use=f>1.e-12
                oc=origin[g.cell[use]];ik=g.kiln[use];oldshare=f[use]/denom[oc]
                total=np.bincount(oc,weights=oldshare,minlength=len(mass))
                assert total.max(initial=0)<=1.+1.e-8
            keepassigned=y_on[ik]
            cell_reserved=np.bincount(oc[keepassigned],weights=oldshare[keepassigned],minlength=len(mass))
            dedicated=np.bincount(ik[keepassigned],weights=oldshare[keepassigned]*mass[oc[keepassigned]],minlength=len(ii))
            flexible=mass[origin]*np.maximum(0.,1.-total[origin])
            assert abs(dedicated.sum()-mass@cell_reserved)<1.e-5
            assigned_lost=np.maximum(0.,total-cell_reserved)*mass
            exposed=np.maximum(0.,shipment+assigned_lost-mass).sum()
            row.update(reserved_all=mass@total,reserved_lost=assigned_lost.sum(),reserved_lost_still_reachable=assigned_lost[m>0].sum(),
                       min_freed_share_used=exposed,max_freed_share_used=np.minimum(assigned_lost,shipment).sum())
            extra=np.flatnonzero(dedicated>0)
            # Aggregate identical recipient sets for the flexible residue, append one singleton per live site.
            fgroup=SimpleNamespace(**vars(g));fgroup.capacity=flexible
            cf,kf,qf=compress(fgroup,keep)
            c2=np.r_[cf,len(qf)+np.arange(len(extra))];k2=np.r_[kf,extra];q2=np.r_[qf,dedicated[extra]]
            years_frozen[t].append(SimpleNamespace(c=c2,k=k2,capacity=q2,f=fuel,ii=ids))
        rows.append(row)
    assert len(rows)==420
    geo.close();gfile.close()
    table=pd.DataFrame(rows);output(table,dest,'origin_blocks')
    annual=table.groupby(['year','fuel'],as_index=False).sum(numeric_only=True).drop(columns=['radius','w'])
    annual['w']=annual.year.map(dict(zip(years,w)));output(annual,dest,'coverage')
    floors=[]
    for t in range(1,8):
        stat=envelope(t,arr,base,v[t],years_bundles[t])
        if freeze:
            fixed,err=envelope(t,arr,base,v[t],years_frozen[t],True)
            assert fixed<=stat['max_AF']+.01
            if t==1:assert fixed>=v[t].af_bio.sum()+v[t].wst.sum()-.002
            stat.update(max_frozen=fixed,frozen_check=err,change_upper=stat['max_AF']-fixed)
        floors.append(dict(year=years[t],w=w[t],actual=v[t].af_bio.sum()+v[t].wst.sum(),
                           planned=z[t].af_bio.sum()+z[t].wst.sum(),**stat))
    arr.close()
    bounds=pd.DataFrame(floors)
    v0=v[0].accounted.sum()*w[0]
    earlyp=np.array([z[t].f_p_dsa.sum()+z[t].f_p_eor.sum() for t in range(1,8)])
    earlyg=np.array([v[t].f_p_dsa.sum()+v[t].f_p_eor.sum() for t in range(1,8)])
    bounds['plan_capture_to']=np.cumsum(earlyp*w[1:])
    bounds['real_capture_to']=np.cumsum(earlyg*w[1:])
    raw=(v0+(bounds.late@w[1:])+np.cumsum((bounds.early-bounds.late)*w[1:])-base['budget'])/(1.-base['util_intensity'])
    bounds['required_capture_to']=np.maximum(0.,raw)
    assert np.all(bounds.real_capture_to+.01>=bounds.required_capture_to)
    output(bounds,dest,'bounds')
    wt=lambda name:float(bounds[name]@w[1:])/1000
    summary=dict(key=key,base=basecase,plan=plan,replay=replay,path_sha=p['path_sha'],dataset=base['tag'],code=sha(__file__),
                 network=base['net_sha'],fixed_shares=freeze,actual=wt('actual'),planned=wt('planned'),heat_bound=wt('max_AF'),
                 given_q_bound=wt('max_given_production'),single_bio_bound=wt('max_bio'),single_wst_bound=wt('max_wst'),
                 joint_heat_penalty=wt('max_bio')+wt('max_wst')-wt('max_AF'),
                 annual_reoptimization=wt('max_AF')-wt('max_given_production'),
                 remaining_to_bound=wt('max_AF')-wt('actual'),maximum_lp_error=float(bounds.max_lp_check.max()))
    for f in ['bio','wst']:
        ad=annual.query('fuel==@f')
        for col in ['planned','actual','pool','active_coverage','shared_coverage','one_host_coverage','potential_coverage','eoy_coverage',
                    'reference_coverage','gross_added','gross_lost','lost_by2030','lost_by2035','lost_by2040','lost_by2045','unserved',
                    'competition','no_single_access','deliverable','reserved_lost','reserved_lost_still_reachable','min_freed_share_used','max_freed_share_used']:
            if col in ad:summary[f+'_'+col]=float(ad.w@ad[col])/1000
    close(summary['bio_actual']+summary['wst_actual'],summary['actual'],1.e-5)
    close(summary['bio_planned']+summary['wst_planned'],summary['planned'],1.e-5)
    summary.update(delivery_deficit=summary['bio_unserved']+summary['wst_unserved'],after_deficit=summary['planned']-summary['actual'])
    if freeze:summary.update(frozen_bound=wt('max_frozen'),gain_in_maximum=wt('change_upper'),
            excess_over_frozen=summary['actual']-wt('max_frozen'))
    for i,y in enumerate(years[1:]):
        for k in ['plan_capture_to','required_capture_to','real_capture_to']:summary[k+'_'+str(y)]=bounds.loc[i,k]/1000
    dump(dest/'evidence.json',summary)
    print(key,*[round(summary[k],3) for k in ('planned','actual','heat_bound','delivery_deficit','required_capture_to_2045')],flush=True)
def process(queries):
    PHY.mkdir(exist_ok=True);failed=[]
    for spec in queries:
        args=spec.split(':');name=args[0]
        if (PHY/name/'evidence.json').exists():continue
        try:
            assert len(args)==4
            with tempfile.TemporaryDirectory(dir=PHY) as folder:
                d=Path(folder)/name;d.mkdir()
                compute(*args,d,freeze='NOFREEZE' not in os.environ)
                d.rename(PHY/name)
        except Exception:
            traceback.print_exc();print('FAILED',spec,flush=True)
            failed.append(spec)
        gc.collect()
    print('FAILED_JOBS',failed,flush=True)
    if failed:raise SystemExit(1)
if __name__=='__main__':process(sys.argv[1:])
