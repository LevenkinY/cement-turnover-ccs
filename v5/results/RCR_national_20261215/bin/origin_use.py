"""Identify delivered energy associated with origin cells reachable by only one fleet.
Allow arbitrary reassignment to the already verified receiver loads. Capacity covers
bound each component independently of an arbitrary chosen shipment realization."""
from panel import *
from physics import maxflow
from scipy.sparse.csgraph import maximum_flow,breadth_first_order
from collections import OrderedDict
from functools import lru_cache
ROOT0=W/'origin_use'
def cover(g,active,need,c,k,cap,bucket,proof=False):
    # Each positive origin belongs to one group. Group capacity is an upper bound
    # even when several original-cell arcs have the same destination.
    live=active[bucket[g.cell]]
    useful=live & (need[g.kiln]>0.)
    arr=np.flatnonzero(active[c] & (need[k]>0.))
    if not len(arr):
        assert not np.any(useful)
        return 0.,0.,'no edges',0
    a,b=c[arr],k[arr]
    ids,r=np.unique(a,return_inverse=True);cust,s=np.unique(b,return_inverse=True)
    r=r.ravel();s=s.ravel()
    weights=cap[ids];d=need[cust];u=len(ids);v=len(cust)
    unit=1.e8/max(1.,math.fsum(weights)+math.fsum(d))
    q=np.ceil(unit*weights).astype('int64');e=np.ceil(unit*d).astype('int64')
    infinite=int(q.sum()+e.sum())+1
    assert 0<infinite<500000000
    row=np.r_[np.full(u,u+v),r,np.arange(v)+u]
    col=np.r_[np.arange(u),s+u,np.full(v,u+v+1)]
    data=np.r_[q,np.full(len(r),infinite,dtype='int64'),e]
    graph=sp.csr_matrix((data,(row,col)),shape=(u+v+2,u+v+2))
    assert graph.nnz==len(data)
    y=maximum_flow(graph,u+v,u+v+1,method='dinic');res=graph-y.flow;res.eliminate_zeros()
    assert np.min(res.data,initial=0.)>=0
    path=breadth_first_order(res,u+v,directed=True,return_predecessors=False)
    reached=np.zeros(u+v+2,dtype=bool);reached[path]=True
    assert reached[u+v] and not reached[u+v+1]
    left=~reached[:u];right=reached[u:u+v]
    assert np.all(left[r]|right[s])
    assert int(q[left].sum()+e[right].sum())==y.flow_value
    source=np.zeros(len(cap),bool);source[ids[left]]=True
    sink=np.zeros(len(need),bool);sink[cust[right]]=True
    # Recheck all ORIGINAL arcs, with no use of the integer capacities.
    chosen=source[bucket]
    assert np.all(chosen[g.cell[useful]]|sink[g.kiln[useful]])
    price=math.fsum(g.capacity[chosen])+math.fsum(need[sink])
    assert abs(price-math.fsum(cap[ids[left]])-math.fsum(d[right]))<1.e-6
    diff=0.
    if proof:
        mask=active[bucket[g.cell]]
        real,rc=maxflow(g.cell[mask],g.kiln[mask],g.capacity,need)
        diff=price-real
        assert -1.e-5<=diff<=(u+v)/unit+.0005,(g.j,diff,unit,len(arr))
    return price+1.e-6,diff,packed_hash(np.r_[chosen,sink]),len(arr)
def select(folder):
    prior=pd.read_csv(folder/'gross_access_comparison.csv',keep_default_na=False)
    ref=list(prior.reference.unique())
    assert set(ref)=={'B','C','seedCenter','adjacentClean'}
    chosen=pd.read_csv(folder/'pairs.csv',keep_default_na=False).query("series=='Y'").iloc[0]
    ref=list(dict.fromkeys(ref+[chosen.ref_self_Usource,chosen.upper_source]))
    tests=list(prior.replay.unique())
    assert {'A','N'}<=set(tests) and len(set(pathr(i) for i in tests))==len(tests)
    return prior,ref,tests
def signatures(keys):
    s={k:{f:information(k)[f] for f in ['core_sha','net_sha','path_sha','x_digest','arc_digest']} for k in keys}
    assert len(set(q['net_sha'] for q in s.values()))==1 and len(set(q['core_sha'] for q in s.values()))==1
    return dict(method=sha(__file__),principle=sha(W/'docs/origin_consumption.md'),endpoints=s)
def build(root,refs,tests,stamp):
    root.mkdir(parents=True,exist_ok=True)
    points=list(dict.fromkeys(refs+tests));a=Core('B')
    states={};matrix={}
    for n in points:
        x,v=readpoint(a,n);chk=stamp['endpoints'][n]
        assert packed_hash(x)==chk['x_digest'] and packed_hash(v)==chk['arc_digest']
        assert np.isfinite(v).all() and v.min(initial=0.)>=-1.e-6
        states[n]=x;matrix[n]=v
    rows=[];independent=0
    for g in blocks(a):
        assert g.fuel in ('bio','wst')
        p=g.p;y=2025+g.t*5;weights=2.5 if g.t==7 else 5.
        keys=[a.byname[f'y({i}_{g.t})'] for i in g.kilns]
        bio=[a.byname[f'af_bio({i}_{g.t})'] for i in g.kilns]
        fuel=[a.byname[f'af_supply({i}_{g.t})'] for i in g.kilns]
        # Group solely by the full candidate receiver set. Each cell is on a single
        # side of every comparison; this invariant is rechecked at the raw level.
        keep=np.arange(len(g.km))
        if len(keep):
            c,k,_,_,back=group(g,keep);bucket=np.full(len(g.capacity),-1,int)
            bucket[g.cell]=c[back]
            assert np.array_equal(bucket[g.cell],c[back])
            bucket[bucket<0]=max(c)+1
        else:c=np.zeros(0,int);k=c.copy();bucket=np.zeros(len(g.capacity),int)
        cap=np.bincount(bucket,weights=g.capacity)
        parts={}
        for n in points:
            x=states[n];allowed=x[keys]>.5
            q=x[bio] if g.fuel=='bio' else x[fuel]-x[bio]
            delivered=matrix[n][g.offset:g.offset+len(g.km)]
            per_cell=np.bincount(g.cell,weights=delivered,minlength=len(g.capacity))
            available=np.bincount(c[allowed[k]],minlength=len(cap))>0
            original=np.bincount(g.cell[allowed[g.kiln]],minlength=len(g.capacity))>0
            assert np.array_equal(available[bucket],original)
            assert max(abs(np.bincount(g.kiln,weights=delivered,minlength=len(q))-q),default=0.)<=1.e-6
            assert max(per_cell-g.capacity,default=0.)<=1.e-6 and max(abs(per_cell[~original]),default=0.)<1.e-6
            loads=np.maximum(q,0.)*allowed
            assert abs(loads.sum()-delivered.sum())<.0001
            parts[n]=(available,loads,per_cell)
        cache={}
        for left in refs:
            for right in tests:
                l,ld,lf=parts[left];r,rd,rf=parts[right];s=l&r
                record=dict(reference=left,replay=right,province=p,fuel=g.fuel,year=y,w=weights,network=g.j,
                      available_left=cap[l&~r].sum(),available_right=cap[r&~l].sum(),shared=cap[s].sum())
                independent_check=left=='B' and right in ('A','N')
                for name,unique,burn,arc,label in [(left,l&~r,ld,lf,'left'),(right,r&~l,rd,rf,'right')]:
                    def calc(mask):
                        t=(name,mask.tobytes(),independent_check)
                        if t not in cache:cache[t]=cover(g,mask,burn,c,k,cap,bucket,independent_check)
                        return cache[t]
                    D=math.fsum(burn);observed=math.fsum(arc[unique[bucket]])
                    if D<1.e-9:low,high=0.,D;id1=id2='none';testerr=0.
                    elif not unique.any():low=high=0.;id1=id2='shared only';testerr=0.
                    elif not s.any():low=high=D;id1=id2='single side';testerr=0.
                    else:
                        private,ea,id1,_=calc(unique);common,eb,id2,_=calc(s)
                        low=max(0.,D-common-.0002);high=min(D,private+.0002)
                        testerr=max(abs(ea),abs(eb))
                        if independent_check:independent+=2
                    assert low<=observed+.00025 and observed<=high+.00025,(left,right,g.j,label,low,observed,high)
                    record.update({label+'_total':D,label+'_unique':observed,label+'_low':low,label+'_high':high,
                          label+'_common':math.fsum(arc[s[bucket]]),label+'_cover_unique':id1,label+'_cover_common':id2,
                          label+'_LP_error':testerr})
                rows.append(record)
        if g.j%30==29:print('checked',g.j+1,len(rows),flush=True)
    z=pd.DataFrame(rows);assert len(z)==420*len(tests)*len(refs)
    output(z,root,'cells')
    dump(root/'audit.json',dict(stamp=stamp,sha=sha(root/'cells.csv'),n=len(z),checks=independent))
def report(folder):
    prior,refs,tests=select(folder)
    stamp=signatures(list(dict.fromkeys(refs+tests)))
    code=hashlib.sha256(json.dumps(stamp,sort_keys=True).encode()).hexdigest()[:16]
    root=ROOT0/code
    if not (root/'audit.json').exists():build(root,refs,tests,stamp)
    receipt=js(root/'audit.json')
    assert receipt['stamp']==stamp and receipt['sha']==sha(root/'cells.csv')
    z=pd.read_csv(root/'cells.csv',keep_default_na=False)
    assert len(z)==receipt['n']==420*len(tests)*len(refs)
    cols=[c0 for c0 in z.columns if not c0.endswith(('error','unique_hash','common_hash')) and c0 not in ('province','network','w','year','reference','replay','fuel') and '_cover_' not in c0]
    z['difference']=z.left_total-z.right_total
    z['net_unique']=z.left_unique-z.right_unique
    z['change_common']=z.left_common-z.right_common
    z['net_unique_L']=z.left_low-z.right_high
    z['net_unique_U']=z.left_high-z.right_low
    z['change_common_L']=z.difference-z.net_unique_U
    z['change_common_U']=z.difference-z.net_unique_L
    cols+=['difference','net_unique','change_common','net_unique_L','net_unique_U','change_common_L','change_common_U']
    assert max(abs(z.difference-z.net_unique-z.change_common))<.00025
    labels=['reference','replay','fuel']
    years=z.groupby(labels+['year'],as_index=False)[cols].sum()
    years[cols]=years[cols]/1000.
    z[cols]=z[cols].multiply(z.w/1000.,axis=0)
    totals=z.groupby(labels,as_index=False)[cols].sum()
    pairs=totals.merge(prior,on=labels,how='inner',validate='1:1')
    assert len(pairs)==len(prior)
    close(pairs.gross_loss,pairs.available_left,.00001)
    close(pairs.additional,pairs.available_right,.00001)
    close(pairs.left_unique+pairs.left_common,pairs.left_total,.0001)
    close(pairs.right_unique+pairs.right_common,pairs.right_total,.0001)
    ref_values={k:total(k) for k in set(refs+tests)}
    for v in totals.itertuples():
        fuel='af_bio' if v.fuel=='bio' else 'wst'
        assert abs(v.left_total-ref_values[v.reference][fuel])<.0001 and abs(v.right_total-ref_values[v.replay][fuel])<.0001
    pairs['minimum_from_early_loss_cells']=(pairs.left_low-(pairs.gross_loss-pairs.early_exit)).clip(lower=0.)
    pairs['early_loss_minimum_fraction']=pairs.minimum_from_early_loss_cells/pairs.left_high
    output(totals,folder,'access_use');output(years,folder,'access_use_annual')
    output(pairs[labels+['minimum_from_early_loss_cells','early_loss_minimum_fraction','left_low','left_high','early_exit','gross_loss']],folder,'access_use_early')
    dump(folder/'access_use_audit.json',dict(record=code,networks=len(z),cross_checks=receipt['checks'],original=receipt['sha'],
              references=refs,replays=tests,maximum_independent_difference=max(z.left_LP_error.max(),z.right_LP_error.max())))
    print('source-accounting',len(totals),'network-pairs',len(z),'independent maxima',receipt['checks'],flush=True)
if __name__=='__main__':report(Path(sys.argv[1]))
