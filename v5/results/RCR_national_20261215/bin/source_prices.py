"""Cell-price supports for each identical-receiver group at an existing national relaxation.
The raw tariffs are distances, not objective coefficients. Their choice cannot remove integer points.
The grouping, perspectives and geometry are reconstructed before applying any cuts."""
from mixed_bound import *
def supports(a,m,v,source):
    dataset=R/('study_haul_'+source);s=js(dataset/'details.json');entry=js(R/source/'summary.json')
    assert s['net']==sha(a.net)==v['net_sha'] and s['source']==source
    assert s['source_hash']==entry['inc_sha']==sha(R/source/'inc.npz') and s['prices']==sha(dataset/'prices.npz')
    assert v['matrix']=='B' and v['disaggregation'] and not v['lock'] and v['excess_mode']=='q'
    assert entry['cols']==len(m.c) and entry['domain']['core_sha']==a.sha
    prices=np.load(dataset/'prices.npz')
    current=np.load(R/source/'inc.npz')['x']
    ncol=len(a.c);initial=ncol;offset=len(m.c)-v['excess']['variables'];ctr=offset
    pr=[];pc=[];pv=[];rhs=[];beg=0;contributing=0
    for g in blocks(a):
        keep=open_mask(a,g)
        if not len(keep):continue
        group_ids,k,amounts,km,back=group(g,keep)
        n=len(k);x=np.arange(n)+initial;initial+=n
        h=a.byname[f'af_haul({g.j})'];distance=g.km[keep]
        cell=g.cell[keep];Q=g.capacity[ cell ]
        marginal=distance-km[back]
        extra=np.bincount(back,weights=marginal*Q,minlength=n)
        assert marginal.min(initial=0.)>=0. and a.c[h]>0
        retained=extra*a.c[h]>.12
        e=np.full(n,-1,dtype=np.int64)
        e[retained]=np.arange(ctr,ctr+retained.sum());ctr+=retained.sum()
        if 'mu_'+str(g.j) not in prices:continue
        mu=np.maximum(km,np.clip(prices['mu_'+str(g.j)],0.,1000.))
        lam=np.clip(prices['lambda_'+str(g.j)],0.,1000.)
        assert np.isfinite(mu).all() and np.isfinite(lam).all()
        assert mu.shape==km.shape and lam.shape==g.capacity.shape
        # Each physical source has one group membership. A zero-degree source does not contribute.
        ids=np.full(len(lam),-1,dtype=int)
        ids[cell]=group_ids[back]
        assert np.array_equal(ids[cell],group_ids[back])
        active=ids>=0
        local=lam[active]*g.capacity[active]
        r=np.bincount(ids[active],weights=local,minlength=len(amounts))
        r=r*(1.+1.e-11)+1.e-8
        penalty=np.bincount(back,weights=Q*np.maximum(0.,mu[back]-distance-lam[cell]),minlength=n)
        assert np.isfinite(penalty).all()
        penalty+=np.where(retained,0.,extra)
        penalty=penalty*(1.+1.e-11)+1.e-9
        gain=np.maximum(mu-km-1.e-9,0.)
        sites=np.array([a.byname[f'y({i}_{g.t})'] for i in g.kilns])[k]
        gap=np.bincount(group_ids,weights=gain*current[x]-penalty*current[sites]-
                    np.where(retained,current[np.maximum(0,e)],0.),minlength=len(amounts))-r
        # Keep all supports where sharing makes one of the multipliers positive,
        # plus violated single-receiver supports. The small test flags affect strength only.
        choose=((np.bincount(group_ids,weights=gain,minlength=len(amounts))>1.e-7)&((gap>1.e-6)|(r>1.e-7)))
        if not choose.any():continue
        contributing+=float(np.maximum(gap,0.).sum()*a.c[h])
        members=choose[group_ids];gid=np.cumsum(choose)[group_ids]-1+beg
        for idx,take,co in [(x,members&(gain>0.),gain),(sites,members,-penalty),(e,members&retained,-np.ones(n))]:
            pr.append(gid[take]);pc.append(idx[take]);pv.append(co[take])
        rhs.append(r[choose]);beg+=int(choose.sum())
    assert initial==offset and ctr==len(m.c)
    C=sp.csc_matrix((np.concatenate(pv),(np.concatenate(pr),np.concatenate(pc))),shape=(beg,len(m.c)))
    q=np.concatenate(rhs)
    assert np.all(q>0.) and len(q)==beg
    m.A=sp.vstack([m.A,C],format='csc')
    m.lo=np.r_[m.lo,np.full(beg,-np.inf)];m.up=np.r_[m.up,q]
    print('prices',source,beg,C.nnz,'diagnostic only',contributing/1.e5,flush=True)
    return dict(source=source,rows=beg,nonzeros=C.nnz,reference=s['source_hash'],prices=s['prices'])
def construct(sources):
    a,m,v=prepare_tight()
    seq=[supports(a,m,v,key) for key in sources]
    v.update(grouped_supports=seq,added_group_rows=sum(t['rows'] for t in seq))
    return a,m,v
def solve(name,limit,sources):
    a,m,v=construct(sources)
    checks=test_map(a,m,v,['adjacentClean','B','A','N'])
    if name=='test':
        print('self-test',digest_problem(m),flush=True);return
    r,t=copt(m,R/name,int(limit),.001,threads=6,tasks=1,mem=24500,
        extras=dict(LpMethod=2,Crossover=0,BarThreads=6,DualTol=1.e-7),scope=v)
    dump(R/name/'mapped.json',checks)
    if r['status']==1:
        z=evaluate(m,np.load(R/name/'pi.npy'),threshold=1.61e9)
        z.update(domain=v,pi_sha=r['pi_sha'],model=r['problem_sha'],solver_lp=r['ub'])
        assert z['lower']<=r['ub']+500. and z['lower']<1.61e9
        np.savez_compressed(R/name/'root.npz',x=t[:len(a.c)])
        dump(R/name/'certificate.json',z)
        print('grouped shipping certificate',name,z['lower'],flush=True)
if __name__=='__main__':solve(sys.argv[1],sys.argv[2],sys.argv[3:])
