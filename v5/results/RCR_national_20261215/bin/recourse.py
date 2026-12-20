"""Independent full row and arc postsolve, original-domain audit and reference quantities."""
from network import *
from collections import defaultdict
def reroute(a,x,previous=None,dual_store=None):
    """Solve each cell assignment at fixed kiln, period and fuel consumption. No fixing changes the quantities."""
    tic=time.monotonic();flow=np.zeros(scale(a));old=x.copy();new=x.copy();rows=[];signed=a.A[a.ports]@x
    for g in blocks(a):
        b=signed[g.pos:g.haul];target=np.maximum(0.,b)
        assert b.min(initial=0)>-1e-6
        usable=(target[g.kiln]>1e-9)&(g.capacity[g.cell]>0)
        idx=np.flatnonzero(usable)
        v=flow[g.offset:g.offset+len(g.km)];gap=0.
        lam=np.zeros(len(g.capacity));mu=np.zeros(len(g.kilns))
        if len(idx):
            sites,k=np.unique(g.kiln[idx],return_inverse=True);cells,c=np.unique(g.cell[idx],return_inverse=True)
            j=np.arange(len(idx));ones=np.ones(len(idx))
            S=sp.csc_matrix((ones,(c.ravel(),j)),shape=(len(cells),len(idx)))
            K=sp.csc_matrix((ones,(k.ravel(),j)),shape=(len(sites),len(idx)))
            opt=None
            # Some mapped RDF cells contain <1e-9 ktce. Re-express the RHS in
            # tce and disable presolve if a presolve reduction fails. The physical
            # rows, final tolerance and objective units are always the originals.
            for factor,pre,tol in [(1.,True,1.e-8),(1000.,False,1.e-7),(1.,False,1.e-8),(1.,False,1.e-7),(1.,True,8.e-7)]:
                lp=linprog(g.km[idx],A_ub=S,b_ub=g.capacity[cells]*factor,A_eq=K,b_eq=target[sites]*factor,method='highs-ds',options=dict(presolve=pre,primal_feasibility_tolerance=tol,dual_feasibility_tolerance=1e-8))
                if lp.success:
                    v[idx]=lp.x/factor
                    lam[cells]=np.maximum(0.,-lp.ineqlin.marginals)
                    mu[sites]=lp.eqlin.marginals
                    # For every candidate arc require mu_i - lambda_c <= d_ci.
                    violation=np.zeros(len(mu))
                    np.maximum.at(violation,g.kiln,mu[g.kiln]-lam[g.cell]-g.km)
                    mu-=violation
                    gap=abs(v@g.km+lam@g.capacity-mu@target)
                    if gap>=.02:continue
                    opt=lp
                    break
            if opt is None:raise ValueError((g.p,g.fuel,g.t,lp.message))
        if dual_store is not None:dual_store[g.j]=(lam,mu)
        residual=max(abs(np.bincount(g.kiln,weights=v,minlength=len(b))-b).max(initial=0.),(np.bincount(g.cell,weights=v,minlength=len(g.capacity))-g.capacity).max(initial=0.),-v.min(initial=0.))
        assert residual<1.e-6,(g.p,g.t,g.fuel,residual)
        j=a.byname[f'af_haul({g.j})'];new[j]=v@g.km
        rows.append((g.j,g.p,g.fuel,g.t,b.sum(),old[j],new[j],residual,gap))
    print('reroute',time.monotonic()-tic,dot(a.c,new-old),flush=True)
    return new,flow,rows
def price(a,d,x,arc):
    """Match using the equivalent of the production annual pricing ledger, cross-checking each arc."""
    aud=js(d/'audit.json')
    assert aud['pass_check'] and aud.get('lock',0)==0 and a.net and not a.meta.get('parent')
    meta=a.meta
    if a.tag=='B':
        meta=dict(meta,fr=meta['af_freight_accounting'],coal={str(y):895. for y in range(2025,2061,5)},periods={str(y):2.5 if y==2060 else 5. for y in range(2030,2061,5)})
    fr=meta['fr'];ct=dict(s1_result_sha256=aud['solution_sha'],mode='annual',target_ktce={},annual_target_ktce={},mean_road_km={},delivered_CNY_per_tce={},zero_reference={})
    groups=defaultdict(list)
    for g in blocks(a):
        f=g.fuel;t=g.t;y=str(2025+t*5)
        z=arc[g.offset:g.offset+len(g.km)]
        mass=fr['tonnes_per_tce'][f];rate=fr['rate_CNY_per_t_km'][f]
        ref=fr['reference_road_km_future'][f];base=meta['coal'][y]*fr['future_price_ratio'][f]
        cost=z@(base+mass*rate*(g.km-ref))
        groups[y,f].append((z.sum(),(z@g.km)*mass,cost))
    nums=defaultdict(list)
    for j,name in enumerate(a.names):
        if name.startswith(('af_supply(','af_bio(')):
            _,t=rowid(name)
            if t:nums[str(2025+t*5),name.split('(')[0]].append(float(x[j]))
    rows=[]
    for y in map(str,range(2030,2061,5)):
        b=math.fsum(nums[y,'af_bio']);af=math.fsum(nums[y,'af_supply'])
        for f,q in [('bio',b),('wst',af-b)]:
            packets=groups[y,f];assert len(packets)==30
            qty,haul,bill=map(math.fsum,zip(*packets))
            assert abs(q-qty)<=1e-4 and q>=-1.e-8,(q,qty)
            mass=fr['tonnes_per_tce'][f];rate=fr['rate_CNY_per_t_km'][f]
            ref=fr['reference_road_km_future'][f];base=meta['coal'][y]*fr['future_price_ratio'][f]
            unit=base/mass-rate*ref
            zero=q<=1e-8
            if zero:assert abs(haul)<1.e-5 and abs(bill)<1.e-4
            km=ref if zero else haul/q/mass
            p=base if zero else unit*mass+rate*km*mass
            assert abs(p*q-bill)<max(1.e-4,1.e-9*abs(bill)),(y,f,p*q,bill,q,qty)
            q=0. if zero else q
            for k,v in [('annual_target_ktce',q),('mean_road_km',km),('delivered_CNY_per_tce',p),('zero_reference',zero)]:
                ct[k].setdefault(y,{})[f]=v
            rows.append((y,f,q,km,p,haul,bill))
    for f in ('bio','wst'):
        ct['target_ktce'][f]=math.fsum(q[f]*meta['periods'][yr] for yr,q in ct['annual_target_ktce'].items())
    with (d/'tariffs.csv').open('w') as f:
        w=csv.writer(f);w.writerow('year fuel ktce km price kt_km bill_kCNY'.split());w.writerows(rows)
    dump(d/'contract.json',ct)
    return ct
def load_candidate(a,source):
    src=R/source;r=js(src/'summary.json')
    s=r['domain']
    assert s['core_sha']==a.sha and r['solutions'] and sha(src/'inc.npz')==r['inc_sha']
    x=np.load(src/'inc.npz')['x'][:len(a.c)]
    if a.net and s.get('kind')=='exact':
        if s.get('lock',0):
            z=a.locked(x,s['through'])
            assert z['path_sha']==s['path_sha']
        ids=np.concatenate([g.offset+open_mask(a,g) for g in blocks(a)])
        sol=np.load(src/'inc.npz')['x'];y,v=lift(a,sol,ids)
        return x,v
    return x,None
def recover(tag,source,dest,route=True):
    d=R/dest;d.mkdir()
    a=Core(tag);x,v=load_candidate(a,source)
    if a.net and route:
        x,v,rows=reroute(a,x,v)
        with (d/'route.csv').open('w') as file:
            w=csv.writer(file);w.writerow('block province fuel t ktce previous_haul actual_haul max_error dual_gap'.split());w.writerows(rows)
    assert not a.net or v is not None
    # Verify as a new free-domain feasible point. The source may have been restricted.
    a=Core(tag)
    q=save(a,d,x,v,matrix=tag,source=source,kind='full_domain_primal',lock=0)
    assert q['pass_check']
    if a.net and not a.meta.get('parent'):price(a,d,x,v)
    print('recovered',dest,q,flush=True)
if __name__=='__main__':recover(*sys.argv[1:4],route='asis' not in sys.argv[4:])
