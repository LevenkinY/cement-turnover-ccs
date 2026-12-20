"""Split an already-audited *national* relaxation after pricing all coupling rows.
Pilot mixed integer costs below are diagnostics only. No local gap enters the national interval."""
from dualcheck import reconstruct,embed
from physical_boxes import boxes
from network import *
from certify import ct
from collections import Counter
S='LPsecondStandard'
CAP=1610000000.
def classify(a,m,c):
    n=len(a.c);ids=np.zeros(len(m.c),np.int32)
    for j,t in enumerate(a.names):
        if t.startswith(('slack(','af_haul(','f_cement_eq(','ONE_VAR_CONSTANT')):continue
        ids[j]=int(t.split('(',1)[1].split('_',1)[0].rstrip(')'))
    assert sum(ids[:n]>0)==n-8-420-1112-1
    assert np.min(ids[np.flatnonzero(a.int)])>0 and a.int.sum()==58888
    recipients=[];extra=[]
    for g in blocks(a):
        ix=open_mask(a,g)
        if not len(ix):continue
        org,k,Q,km,back=group(g,ix)
        who=np.asarray(g.kilns,dtype=np.int32)[k]
        qty=np.bincount(back,weights=g.capacity[g.cell[ix]]*(g.km[ix]-km[back]),minlength=len(km))
        haul=a.byname[f'af_haul({g.j})']
        recipients.append(who);extra.append(who[qty*a.c[haul]>.12])
    assert n+sum(map(len,recipients))==c['after_flows']
    assert len(ids)==c['after_excess']
    ids[n:]=np.concatenate(recipients+extra)
    assert ids[n:].min()>0
    return ids
def group_index(ids):
    order=np.argsort(ids,kind='stable')
    accum=np.r_[0,np.cumsum(np.bincount(ids))]
    return {k:order[accum[k]:accum[k+1]] for k in np.unique(ids) if k>0}
def pointer(v):return ct.c_void_p(v.ctypes.data)
def raw_price(G,sense,b,m,pi,row,col):
    work=ct.CDLL(str(W/'work/site_pricing.so'))
    l,u=m.l.copy(),m.u.copy();price=m.c.copy();out=np.zeros(9)
    vals=[G.indptr,G.indices,G.data,sense,b,m.c,l,u,pi]
    assert G.indices.dtype==G.indptr.dtype==row.dtype==col.dtype==np.int32
    assert all(v.flags['C_CONTIGUOUS'] for v in vals+[row,col])
    assert all(v.dtype==np.float64 for v in (G.data,b,m.c,l,u,pi))
    rc=work.price_owned(*G.shape,*[pointer(q) for q in vals],ct.c_double(CAP),pointer(row),pointer(col),pointer(price),pointer(out))
    print('decomposition status',rc,out,flush=True)
    assert rc==0 and np.all(l<=u) and out[5]<CAP
    return l,u,price,out
class Blocks:
    def __init__(self):
        t0=time.monotonic();r=js(R/S/'summary.json');s=r['domain']
        assert r['status']==1 and not r['ismip'] and s['matrix']=='B' and not s['lock']
        assert r['pi_sha']==sha(R/S/'pi.npy') and r['inc_sha']==sha(R/S/'inc.npz')
        a,m=reconstruct(r,None)
        sha0=digest_problem(m)
        if sha0!=r['problem_sha']:
            q=js(W/'cert/coefficient_replay'/(S+'.json'))
            assert q['mac']==sha0 and q['cloud']==r['problem_sha'] and q['verified']
        assert s['core_sha']==a.sha and sha(a.net)==s['net_sha']
        audit=embed(a,m,s,'balancedClean');assert audit['obj']<CAP
        box=boxes(a,m,True,'balancedClean')
        pi=np.load(R/S/'pi.npy')
        col=classify(a,m,box)
        G=m.A.tocsr();G.sum_duplicates();G.sort_indices()
        nz=G.indptr[:-1];nonempty=np.flatnonzero(np.diff(G.indptr)>0)
        values=col[G.indices];mask=nz[nonempty]
        x=np.minimum.reduceat(values,mask);y=np.maximum.reduceat(values,mask)
        row=np.zeros(len(m.lo),np.int32);row[nonempty]=np.where(x==y,x,0)
        assert row.max()==col.max() and np.count_nonzero(row)>500000
        lo=np.isfinite(m.lo);up=np.isfinite(m.up)
        assert np.all(lo|up) and np.all(m.lo[lo&up]==m.up[lo&up])
        sense=np.where(lo&up,'=',np.where(lo,'>','<')).astype('S1')
        b=np.where(lo,m.lo,m.up)
        self.l,self.u,self.prices,self.audit=raw_price(G,sense,b,m,pi,row,col)
        self.v=np.load(R/S/'inc.npz')['x']
        self.r=group_index(row);self.c=group_index(col)
        self.ix=sorted(self.c);assert set(self.c)==set(self.r) and len(self.ix)==1545
        self.integer=np.r_[a.int,np.zeros(len(m.c)-len(a.int),bool)]
        self.G=G;self.mlo=m.lo;self.mup=m.up;self.pi=pi
        self.metadata=dict(source=S,source_domain=s,source_hash=r['problem_sha'],local_problem=sha0,
          lower=packed_hash(self.l),upper=packed_hash(self.u),prices=packed_hash(self.prices),
          site_rows=packed_hash(row),site_columns=packed_hash(col),multipliers=r['pi_sha'],conservative_boxes=box,
          constants=self.audit.tolist(),n_sites=len(self.ix),common_rows=int(sum(row==0)),
          common_columns=int(sum(col==0)),cutoff=CAP,original_check=audit)
        print('assembled',len(self.ix),'sites',len(m.c),'columns',int(sum(row==0)),'coupling rows',time.monotonic()-t0,flush=True)
    def one(self,i):
        r,c=self.r[i],self.c[i];a=self.G[r]
        direct=np.searchsorted(c,a.indices)
        assert np.array_equal(c[direct],a.indices)
        M=sp.csr_matrix((a.data,direct.astype(np.int32),a.indptr),shape=(len(r),len(c)))
        return Problem(M,self.prices[c],self.l[c],self.u[c],self.mlo[r],self.mup[r],self.integer[c]),self.pi[r],self.v[c]
def solver(m,mip):
    h=hp.Highs()
    for k,v in [('output_flag',False),('threads',1),('random_seed',31),('time_limit',.38 if mip else 5.),
                ('mip_rel_gap',1.e-8),('mip_feasibility_tolerance',1.e-8),('primal_feasibility_tolerance',1.e-8)]:
        assert h.setOptionValue(k,v)==hp.HighsStatus.kOk
    lp=hp.HighsLp();lp.num_col_=len(m.c);lp.num_row_=len(m.lo)
    lp.col_cost_=m.c;lp.col_lower_=m.l;lp.col_upper_=m.u;lp.row_lower_=m.lo;lp.row_upper_=m.up
    lp.a_matrix_.format_=hp.MatrixFormat.kColwise
    lp.a_matrix_.start_=m.A.indptr;lp.a_matrix_.index_=m.A.indices;lp.a_matrix_.value_=m.A.data
    if mip:lp.integrality_=[hp.HighsVarType.kInteger if v else hp.HighsVarType.kContinuous for v in m.int]
    assert h.passModel(lp) in (hp.HighsStatus.kOk,hp.HighsStatus.kWarning)
    return h
def probe(folder,sub):
    folder.mkdir(exist_ok=False)
    blocks0=Blocks();dump(folder/'setup.json',blocks0.metadata)
    tasks=[];skip=0
    for k in blocks0.ix:
        js0=blocks0.c[k];use=blocks0.integer[js0];n=blocks0.v[js0][use]
        frac=abs(n-n.round())
        if frac.max()<=.000001:skip+=1;continue
        tasks.append((k,float(frac.sum()),int((frac>.0001).sum())))
    print('fractional',len(tasks),'integral',skip,flush=True)
    np.random.default_rng(7981).shuffle(tasks)
    if sub>0:tasks=tasks[:sub]
    with (folder/'screen.csv').open('x',buffering=1) as f:
        out=csv.writer(f);out.writerow(['site','fraction','bits','columns','local_rows','estimated_lp','estimated_lb','selected','nodes','seconds','status','admitted'])
        found=[]
        for i,(k,t,v) in enumerate(tasks):
            a,pi,z=blocks0.one(k)
            h=solver(a,True);h.run();info=h.getInfo();status=str(h.getModelStatus()).split('.')[-1]
            lower=float(info.mip_dual_bound);rough=dot(a.c,z);upper=float(info.objective_function_value)
            out.writerow([k,t,v,len(z),len(a.lo),rough,lower,upper,info.mip_node_count,h.getRunTime(),status,False])
            if math.isfinite(lower):found.append(max(0.,lower-rough))
            if i<4 or i%25==24:print('sample',i+1,'candidate gain',sum(found)/1.e5,status,flush=True)
if __name__=='__main__':probe(R/sys.argv[1],int(sys.argv[2]))
