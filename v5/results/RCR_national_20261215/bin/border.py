"""Drop only the requirement that a kiln and its source belong to the same province
in the optimistic physical test. Every portion of an original cell remains distinct."""
from physics import *
from scipy.spatial import cKDTree
from functools import lru_cache
CROSS=W/'border'
base=js(F0/'meta.json')
def geo():
    fl=pd.read_csv(F0/'fleet.csv').set_index('plant_id').sort_index()
    keep=fl.index.isin(base['eligible']);indices=np.flatnonzero(keep)
    lon,lat=np.deg2rad(fl.longitude.values),np.deg2rad(fl.latitude.values)
    xyz=np.column_stack([np.cos(lon)*np.cos(lat),np.sin(lon)*np.cos(lat),np.sin(lat)])
    src=DATA/'fleet_revisions'/base['fleet']/'af_cells.npz';assert sha(src)==base['af_cells_sha256']
    offers=defaultdict(list);checkrows=[]
    with np.load(src) as f:
        tree=cKDTree(xyz[indices]);road=float(f['road_factor']);assert road==1.36
        for p in sorted(fl.province.unique()):
            points=f[p+'_xyz'];c,i,km=(f[p+'_'+k] for k in ['cell','kiln','km'])
            assert np.max(abs(np.linalg.norm(points,axis=1)-1.))<1.e-10
            ext=cKDTree(points).sparse_distance_matrix(tree,2*np.sin((50.+2.e-9)/(2*6371.)),output_type='coo_matrix')
            a=ext.row;b=indices[ext.col];d=2*6371.*np.arcsin(ext.data/2.)*road
            s=np.lexsort((b,a));a=a[s];b=b[s];d=d[s]
            same=fl.province.to_numpy()[b]==p;live=km<=50.*road+1.e-9
            assert np.array_equal(a[same],c[live]) and np.array_equal(fl.index.values[b[same]],i[live])
            er=close(d[same],km[live],1.e-7,'historical distance')
            assert (d<=50.*road+3.e-9).all()
            # Independent haversine cross-check of all new arcs.
            sites=b[~same];where=points[a[~same]]
            err=0.
            if len(sites):
                lo=np.arctan2(where[:,1],where[:,0]);la=np.arctan2(where[:,2],np.hypot(where[:,0],where[:,1]))
                v=np.sin((lat[sites]-la)/2)**2+np.cos(la)*np.cos(lat[sites])*np.sin((lon[sites]-lo)/2)**2
                err=close(2.*6371.*np.arcsin(np.sqrt(v))*road,d[~same],1.e-7,'extended distance')
            for field in ['bio','wst']:
                portion=f[p+'_'+field]
                assert len(portion)==len(points) and portion.min()>=0. and abs(portion.sum()-1.)<1.e-9
                k=np.flatnonzero(portion[a]>0.)
                origin=a[k];kiln=b[k];inside=same[k]
                offers[field].append((p,origin,kiln,inside,portion))
                checkrows.append(dict(province=p,fuel=field,origins=len(portion),original_edges=int(inside.sum()),
                     additional_edges=int((~inside).sum()),maximum_distance_delta=max(er,err),share_total=portion.sum()))
    assert len(checkrows)==60
    return fl,offers,checkrows
def grouped(offers,t,status,policy):
    # Group only source portions with identical eligible consumers. Capacity stays on the source side.
    items=[];report=[]
    for field,sources in offers.items():
        for p,origin,kiln,inside,portion in sources:
            pool=base['pools'][str(YEARS[t])][field][p]
            mask=status[kiln]&(inside if policy=='domestic' else True)
            if pool<=0. or not mask.any():continue
            keys,k=np.unique(kiln[mask],return_inverse=True)
            # Remove the zero-degree bucket before testing covered mass. Its capacity
            # belongs in the provincial denominator, but it has no delivery column.
            selected,local=np.unique(origin[mask],return_inverse=True)
            unit=SimpleNamespace(cell=local.ravel(),kiln=k.ravel(),kilns=keys,capacity=portion[selected]*pool,km=np.zeros(len(k)),fuel=field)
            c,ik,q=compress(unit,np.arange(len(k)))
            actual=unit.capacity[np.unique(unit.cell)].sum()
            assert abs(q.sum()-actual)<1.e-6
            items.append(SimpleNamespace(ii=keys,c=c,k=ik,capacity=q,f=field))
            report.append(dict(province=p,fuel=field,year=YEARS[t],accessible=actual,edges=int(mask.sum()),cross_edges=int(sum(mask&~inside))))
    return items,report
def fulfillment(items,plan):
    results={}
    for f,k in [('bio','af_bio'),('wst','wst')]:
        origins=[];caps=[];links=[];s=0
        for u in items:
            if u.f!=f:continue
            origins.append(u.c+s);caps.append(u.capacity);links.append(u.ii[u.k]);s+=len(u.capacity)
        h=np.maximum(0.,plan[k].to_numpy())
        v,e=maxflow(np.concatenate(origins),np.concatenate(links),np.concatenate(caps),h)
        assert e<2.e-5 and v<h.sum()+2.e-5
        results[f+'_delivered']=v;results[f+'_maxflow_error']=e
    return results
def case(key,fl,offers):
    d=PHY/key;raw=js(d/'evidence.json');assert raw['dataset']==CEN
    dest=CROSS/key
    if (dest/'tests.json').exists():
        cache=js(dest/'tests.json')
        assert cache['evidence']==sha(d/'evidence.json') and cache['source']==sha(__file__)
        return
    q=pd.read_csv(d/'coverage.csv').set_index(['year','fuel']);p=pd.read_csv(d/'bounds.csv').set_index('year')
    v=lineframes(raw['replay']);z=lineframes(raw['plan'])
    w=schedule(base)[0];series=[];flows=[]
    b0=v[0].accounted.sum()*w[0]
    with np.load(OUT/raw['replay']/'rated.npz') as arr:
        for t in range(1,8):
            assert v[t].index.equals(fl.index) and z[t].index.equals(fl.index)
            status=v[t].y.to_numpy()>.5
            assert np.array_equal(status,z[t].y.to_numpy()>.5)
            y=YEARS[t]
            for policy in ['domestic','open']:
                group,outline=grouped(offers,t,status,policy)
                cap=envelope(t,arr,base,v[t],group)
                served=fulfillment(group,z[t])
                signed=served['bio_delivered']+served['wst_delivered']
                row=dict(policy=policy,year=y,w=w[t],planned=p.loc[y,'planned'],actual=p.loc[y,'actual'],receivable=signed,
                    unique_reachable=sum(z0['accessible'] for z0 in outline),**cap,**served)
                if policy=='domestic':
                    for field in ['bio','wst']:
                        close(q.loc[y,field].deliverable,served[field+'_delivered'],.0004)
                        close(q.loc[y,field].active_coverage,sum(r['accessible'] for r in outline if r['fuel']==field),1.e-5)
                    for k in ['early','late','max_AF','max_bio','max_wst']:close(p.loc[y,k],cap[k],.003,k)
                else:
                    control=series[-1]
                    for k in ['receivable','max_AF','max_bio','max_wst','unique_reachable']:
                        assert row[k]+.002>=control[k],(key,t,k)
                    for k in ['early','late']:assert row[k]<=control[k]+.003
                series.append(row);flows.extend(dict(policy=policy,**f) for f in outline)
    data=pd.DataFrame(series);summ=[]
    for name,df in data.groupby('policy'):
        need=(b0+df.w@df.late+np.cumsum((df.early-df.late)*df.w)-base['budget'])/(1.-base['util_intensity'])
        val=np.maximum(0.,need)
        data.loc[df.index,'early_lower']=val
        row=dict(path=key,rule=name,parent=raw['base'],plan=raw['plan'],real=raw['replay'],y_r=raw['path_sha'],
                 through_2045=val.iloc[3]/1.e3,max_primal_dual_gap=df.max_lp_check.max())
        for k in ['planned','actual','unique_reachable','max_AF','max_given_production','receivable','bio_delivered','wst_delivered']:
            row[k]=df.w@df[k]/1.e3
        row['shortfall_bound']=max(0.,row['planned']-row['max_AF'])
        row['shortfall_bound_pct']=100.*row['shortfall_bound']/row['planned']
        row['unserved_pct']=100.*(1.-row['receivable']/row['planned'])
        if name=='domestic':
            close(row['through_2045'],raw['required_capture_to_2045'],.0001)
            close(row['max_AF'],raw['heat_bound'],.0001)
        summ.append(row)
        print(key,name,*(round(row[k],3) for k in ['receivable','max_AF','shortfall_bound_pct','through_2045']),flush=True)
    dest.mkdir(exist_ok=True)
    output(data,dest,'annual');output(flows,dest,'sources');output(summ,dest,'summary')
    dump(dest/'tests.json',dict(key=key,source=sha(__file__),evidence=sha(d/'evidence.json'),geometry=base['af_cells_sha256'],
                domain=base['net_sha'],checked=True))
def run(labels):
    CROSS.mkdir(exist_ok=True)
    fl,offers,tests=geo()
    if not (CROSS/'reconstruction.csv').exists():output(tests,CROSS,'reconstruction')
    for key in labels:case(key,fl,offers);gc.collect()
if __name__=='__main__':run(sys.argv[1:])
