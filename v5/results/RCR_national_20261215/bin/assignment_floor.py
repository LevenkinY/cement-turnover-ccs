"""Lower envelope on the deliverability of the uniform plan across all inexpensive
dispatches for fixed y,r. Every true plan admits an exact binary min-cut. McCormick
bounds on that cut relax the problem. All variables of the search are continuous."""
from assignment_dispatch import *
def construct(seed):
    p,outer,s=build(seed,'outer')
    assert seed in ('N_N','N_A') and s['matrix']=='check_N'
    n=len(p.c);d=s['fee_row']+1;nf=s['flows']
    bottom=outer.A[d:,:n].tocsr()
    j=int(np.flatnonzero(np.diff(bottom.indptr))[0]);k=bottom.shape[0]-j
    pressure=-bottom[j:,:].tocsr()
    assert np.array_equal(outer.up[d+j:],np.zeros(k))
    net=outer.A[d:,n:].tocsc()
    assert np.all(np.diff(net.indptr)==2) and np.all(net.data==1.)
    entries=net.indices.reshape(nf,2);left=entries[:,0];right=entries[:,1]-j
    assert left.min()>=0 and left.max()<j and right.min()>=0 and right.max()<k
    weight=-outer.c[n:];wl=np.zeros(j);wh=np.zeros(k)
    wl[left]=weight;wh[right]=weight
    assert np.array_equal(wl[left],weight) and np.array_equal(wh[right],weight)
    capacities=outer.up[d:d+j]
    money=outer.A[:d,:n]
    lo=np.zeros(k);up=np.zeros(k)
    ix={v:i for i,v in enumerate(p.rn)};native=p.A.tocsr()
    for irow in range(k):
        sl=slice(pressure.indptr[irow],pressure.indptr[irow+1])
        labels={p.names[h]:v for h,v in zip(pressure.indices[sl],pressure.data[sl])}
        i,t=rowid(next(iter(labels)));side='rdf' if len(labels)==2 else 'bio'
        usr=f'u({i}_{t})';act=f'y({i}_{t})'
        assert p.l[p.byname[act]]==p.u[p.byname[act]]==1.
        def row(name):
            h=ix[name+f'({i}_{t})_']
            assert p.up[h]==0.
            if name.startswith('c_e'):assert p.lo[h]==0.
            r=native.getrow(h)
            return {p.names[c]:v for c,v in zip(r.indices,r.data)}
        assert row('c_u_util_upper')=={usr:1.,act:-1.}
        assert row('c_u_util_lower')=={usr:-1.,act:.3}
        arg=row('c_e_af_match_'+side)
        q=-arg.pop(usr,0.)
        assert arg==labels and q>=0.
        up[irow]=q+1.e-8;lo[irow]=max(0.,.3*q-1.e-8)
    # a_g + b_i >= 1 on every arc. w_i >= l_i b_i and
    # w_i >= demand_i - u_i (1 - b_i). Both conditions hold for each binary cut.
    A=sp.csc_matrix((np.ones(nf),(np.arange(nf),left)),shape=(nf,j))
    H=sp.csc_matrix((np.ones(nf),(np.arange(nf),right)),shape=(nf,k))
    C=sp.bmat([[money,None,None,None],[None,A,H,None],[None,None,sp.diags(lo),-sp.eye(k)],
               [pressure,None,sp.diags(up),-sp.eye(k)]],format='csc')
    C.eliminate_zeros()
    fees=np.maximum(0.,np.nextafter(capacities*wl,-np.inf))
    prob=Problem(C,np.r_[np.zeros(n),fees,np.zeros(k),wh],np.r_[outer.l[:n],np.zeros(j+2*k)],
         np.r_[outer.u[:n],np.ones(j+k),up],np.r_[outer.lo[:d],np.ones(nf),np.full(2*k,-np.inf)],
         np.r_[outer.up[:d],np.full(nf,np.inf),np.zeros(k),up],np.zeros(C.shape[1],bool))
    s.update(case='floor',cut_nodes=j+k,recipients=k,original_low=packed_hash(lo),original_high=packed_hash(up))
    print('minimum cut dispatch',C.shape,nf,j,k,flush=True)
    return p,prob,s
def run(seed,job,cross):
    p,m,s=construct(seed);d=R/job;gc.collect()
    r,z=copt(m,d,743,.001,threads=4,tasks=1,mem=12510,
        extras=dict(LpMethod=2,Crossover=int(cross),BarThreads=4,FeasTol=1.e-8,DualTol=1.e-8),scope=s)
    if r['status']==1:
        item=evaluate(m,np.load(d/'pi.npy'))
        assert item['lower']<=r['ub']+100.
        item.update(domain=s,model=r['problem_sha'],floor_Mtce=item['lower']/1.e6,pi_sha=r['pi_sha'])
        dump(d/'delivery_bound.json',item);print('coverage floor',item['floor_Mtce'],flush=True)
def batch():
    for seed in SEEDS[2:]:
        job='deliver_'+seed+'_floor'
        task(job,f'bin/assignment_floor.py solve {seed} {job} 0',981,'deliveryCutLP')
        if (R/job/'summary.json').exists() and js(R/job/'summary.json')['status']!=1:
            task(job+'_repeat',f'bin/assignment_floor.py solve {seed} {job}_repeat 1',1080,'deliveryCutLP')
if __name__=='__main__':
    if len(sys.argv)>1:run(*sys.argv[2:])
    else:batch()
