"""Nested upper limits on preserving a plan. This is a physical feasibility analysis, not an economic ordering.
Start with deliveries to named kilns. Progressively allow changes in the receiver, then the province
of use, then the location of production. In every step keep real origin supplies and provincial borders.
No fuel substitution between calendar years or channels in the first three relaxations."""
from physics import *
RESCUE=W/'delivery_limits'
def screen(d,heat,ct,arr,t,m,base):
    status=d.y.to_numpy()>.5;ix=np.flatnonzero(status);N=len(ix)
    assert arr['ids'].tolist()==list(d.index)
    cap=arr['capacity'][ix];g=arr['thermal'][t,ix]
    by=np.full(len(d),-1);by[ix]=np.arange(N);z=0
    rows=[];cols=[];val=[];province=[];channel=[];goals=[];types=[]
    for j,o in enumerate(heat):
        plans=ct.loc[o.kilns,'af_bio' if o.f=='bio' else 'wst'].sum()
        assert plans>=-1.e-6
        goals.append(max(0.,plans));types.append(int(o.f=='wst'))
        if not len(o.k):continue
        rows.append(o.c+z+N);cols.append(by[o.ii[o.k]]);val.append(o.capacity)
        province.append(np.full(len(o.c),j));channel.append(np.full(len(o.c),int(o.f=='wst')))
        z+=len(o.capacity)
    r=np.concatenate(rows);y=np.concatenate(cols);Q=np.concatenate(val);p=np.concatenate(province);f=np.concatenate(channel)
    assert y.min()>=0
    n=len(y)+N;arcs=np.arange(N,n);F=len(y)
    thermal=sp.csr_matrix((np.r_[-g,np.ones(2*F)],(np.r_[np.arange(N),r,y],np.r_[np.arange(N),arcs,arcs])),shape=(N+z,n))
    lim=np.r_[np.zeros(N),Q];seq=sp.csr_matrix((cap,(np.zeros(N,int),np.arange(N))),shape=(1,n))
    if 'biomass_ceiling' in m:
        solo=g*(m['biomass_ceiling']/m['theta'][t]);bio=(f==0)
        H=sp.csr_matrix((np.r_[-solo,np.ones(sum(bio))],(np.r_[np.arange(N),y[bio]],np.r_[np.arange(N),arcs[bio]])),shape=(N,n))
        thermal=sp.vstack([thermal,H],format='csr');lim=np.r_[lim,np.zeros(N)]
    rhs=np.array([1000*m['cement_demand_Mt'][str(YEARS[t])]*m['clinker_ratio'][str(YEARS[t])]])
    c=np.r_[np.zeros(N),-np.ones(F)];u_min=m.get('min_utilization',.3)
    bounds=np.asarray(d.u)[ix]
    lo=np.r_[np.full(N,u_min),np.zeros(F)];up=np.r_[np.ones(N),lim[r]]
    l=lo.copy();u=up.copy()
    l[:N]=np.maximum(u_min,bounds-2.e-8);u[:N]=np.minimum(1.,bounds+2.e-8)
    results={};error=0.
    for key,allow_transfer,variable in [('same_province_prescriptions',False,False),('same_national_prescriptions',True,False),
        ('annual_caps_free_production',True,True)]:
        limits=np.bincount(types,weights=goals,minlength=2) if allow_transfer else np.array(goals)
        restrict=sp.csr_matrix((np.ones(F),(f if allow_transfer else p,arcs)),shape=(len(limits),n))
        A=sp.vstack([thermal,restrict],format='csr')
        obj,gap=mat_lp(A,np.r_[lim,limits],seq,rhs,c,lo if variable else l,up if variable else u)
        results[key]=min(-obj,sum(goals));error=max(error,gap)
    return dict(**results,max_corrected_gap=error)
def run(name,dest=None):
    d=PHY/name;record=js(d/'evidence.json')
    out=RESCUE/(dest or name)
    if (out/'profile.json').exists():
        assert js(out/'profile.json')['evidence']==sha(d/'evidence.json');return
    replay=record['replay'];plan=record['plan'];where=F/record['dataset'];base=js(where/'meta.json')
    assert record['network']==sha(where/'net.npz')
    x=lineframes(plan);pools=defaultdict(list)
    with np.load(where/'net.npz') as f:n=base['port_start']['419']+1+len(f['D419_kilns'])
    ng=SimpleNamespace(net=where/'net.npz',meta=base,ports=range(n))
    with np.load(OUT/replay/'rated.npz') as arr:
        for g in blocks(ng):
            ids=np.searchsorted(arr['ids'],g.kilns)
            assert np.array_equal(arr['ids'][ids],g.kilns)
            open_=x[g.t].y.to_numpy()[ids]>.5
            c,k,cap=compress(g,np.flatnonzero(open_[g.kiln]))
            pools[g.t].append(SimpleNamespace(c=c,k=k,capacity=cap,f=g.fuel,ii=ids,kilns=g.kilns))
        xx=pd.read_csv(d/'coverage.csv').groupby('year').sum(numeric_only=True)
        annual=pd.read_csv(d/'bounds.csv').set_index('year')
        rows=[]
        for t in range(1,8):
            year=YEARS[t];ref=xx.loc[year];hi=annual.loc[year]
            h=screen(x[t],pools[t],x[t],arr,t,base,record)
            a=ref.deliverable;b=h['same_province_prescriptions'];c=h['same_national_prescriptions'];v=h['annual_caps_free_production']
            assert min(b-a,c-b,v-c,hi.max_AF-v,ref.planned-v)>-.004,(name,t,a,b,c,v,hi.max_AF,ref.planned)
            rows.append(dict(year=year,w=hi.w,planned=ref.planned,exact_schedules=a,**h,unmatched_max=hi.max_AF,
                reassignment_within_province=b-a,change_province_of_burn=c-b,move_production=v-c,
                unfilled_annual=v*-1+ref.planned,release_annual_caps=hi.max_AF-v,real_use=ref.actual))
    table=pd.DataFrame(rows)
    summary=dict(series=name,plan=plan,replay=replay,code=sha(__file__),evidence=sha(d/'evidence.json'))
    summary.update({k:table.w@table[k]/1000 for k in table if k not in ['year','w','max_corrected_gap']})
    summary['max_dual_discrepancy']=table.max_corrected_gap.max()
    close(summary['planned']-summary['exact_schedules'],record['delivery_deficit'],1.e-5)
    close(summary['unfilled_annual']+summary['move_production']+summary['change_province_of_burn']+summary['reassignment_within_province'],record['delivery_deficit'])
    out.mkdir(parents=True,exist_ok=True);output(table,out,'annual_ktce');dump(out/'profile.json',summary)
    print(name,'same slots, province, aggregate, movable output, open quantities, actual',*[round(summary[k],3) for k in ['exact_schedules','same_province_prescriptions','same_national_prescriptions','annual_caps_free_production','unmatched_max','real_use']],flush=True)
if __name__=='__main__':
    for name in sys.argv[1:]:run(name);gc.collect()
