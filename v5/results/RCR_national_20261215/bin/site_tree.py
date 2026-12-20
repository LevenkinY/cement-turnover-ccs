"""Verified lower bound with disjoint integer branching within kiln blocks.
Only outward weak-duality arithmetic, price vectors and binary partitions are replayed.
The diagnostic MIP and the LP statuses used to find prices have no evidential weight."""
from site_pricing import *
import heapq,fcntl
LARGE=1.e16
DATA=R/'siteTrial'/'screen.csv'
CODE=('round_down.cpp','site_pricing.cpp','site_pricing.py','site_tree.py')
def flooradd(x,y):
    assert math.isfinite(x) and math.isfinite(y)
    return math.nextafter(x+y,-math.inf)
class Tiny:
    def __init__(self,m):
        self.m=m
        self.G=G=m.A.tocsr();G.sum_duplicates();G.sort_indices()
        lo=np.isfinite(m.lo);up=np.isfinite(m.up)
        assert np.all(lo|up) and np.all(m.lo[lo&up]==m.up[lo&up])
        self.sense=np.where(lo&up,'=',np.where(lo,'>','<')).astype('S1')
        self.b=np.where(lo,m.lo,m.up)
        self.core=ct.CDLL(str(W/'work/site_pricing.so')).certify
        self.core.argtypes=[ct.c_int,ct.c_int]+[ct.c_void_p]*6+[ct.c_double]+[ct.c_void_p]*3+[ct.c_double,ct.c_void_p]
        self.core.restype=ct.c_int
        self.data=[G.indptr,G.indices,G.data,self.sense,self.b,m.c]
        assert G.indptr.dtype==G.indices.dtype==np.int32 and all(v.flags['C_CONTIGUOUS'] for v in self.data)
        assert np.isfinite(m.l).all() and np.isfinite(m.u).all()
        assert min(m.l[m.int])>=0. and max(m.u[m.int])<=1.
    def prices(self,fix,p):
        low=self.m.l.copy();upper=self.m.u.copy()
        assert p.dtype==np.float64 and p.flags['C_CONTIGUOUS'] and len(p)==len(self.b) and np.isfinite(p).all()
        for j,bit in fix:
            assert self.m.int[j] and bit in (0,1)
            if bit<low[j] or bit>upper[j]:return LARGE
            low[j]=upper[j]=bit
        out=np.zeros(6)
        rc=self.core(*self.G.shape,*(pointer(z) for z in self.data),ct.c_double(0.),pointer(low),pointer(upper),pointer(p),ct.c_double(LARGE),pointer(out))
        if rc==-2:return LARGE
        assert rc==0 and math.isfinite(out[5])
        return min(out[5],LARGE)
def grow(node,seed,limit,seconds):
    m=node.m
    h=solver(m,False);h.setOptionValue('presolve','off');h.setOptionValue('solver','simplex')
    h.setOptionValue('time_limit',1.)
    low0=node.prices([],seed);assert low0<LARGE
    before={};order=[];pis=[];active=[];start=time.monotonic()
    def add(fix,parent):
        now=dict(fix)
        for j in set(before)|set(now):
            if before.get(j)==now.get(j):continue
            low=now.get(j,m.l[j]);high=now.get(j,m.u[j])
            assert low<=high
            assert h.changeColBounds(j,low,high)==hp.HighsStatus.kOk
        before.clear();before.update(now)
        h.run();status=h.getModelStatus();pi=seed;nextbit=-1
        if status==hp.HighsModelStatus.kOptimal:
            s=h.getSolution();pi=np.asarray(s.row_dual)
            vals=np.array(s.col_value)
            score=np.where(m.int,abs(vals-np.rint(vals)),0.)
            if fix:score[list(now.keys())]=0.
            if score.max()>1.e-6:nextbit=int(np.argmax(score))
        elif status==hp.HighsModelStatus.kInfeasible:
            try:
                rc,ok,ray=h.getDualRay()
                if ok and np.isfinite(ray).all():pi=np.asarray(ray)*1.e10
            except Exception:pass
        if not np.isfinite(pi).all():pi=seed
        score=max(parent,node.prices(fix,pi))
        if status==hp.HighsModelStatus.kOptimal and score>h.getObjectiveValue()+.1:
            # Keep the unchanged parent bound for this numerical inconsistency.
            pi=np.zeros_like(pi);score=max(parent,node.prices(fix,pi));nextbit=-1
        idx=len(order);order.append([-1,-1,-1]);pis.append(pi.copy())
        heapq.heappush(active,(score,idx,nextbit,fix))
        return idx
    add([],low0)
    while len(order)+2<=limit and time.monotonic()-start<seconds and active:
        low,idx,col,fix=active[0]
        if col<0:break
        heapq.heappop(active)
        assert all(j!=col for j,v in fix) and m.int[col]
        left=add(fix+[(col,0)],low);right=add(fix+[(col,1)],low)
        order[idx]=[col,left,right]
    return np.array(order,np.int32),np.array(pis),active[0][0],time.monotonic()-start
def replay(node,begin,order,pi):
    assert len(order)==len(pi) and order.shape[1]==3 and order.dtype==np.int32
    assert pi.shape==(len(order),len(node.b)) and pi.dtype==np.float64
    used=set();values=[];cuts=0
    def check(idx,fix,parent):
        nonlocal cuts
        assert idx not in used and 0<=idx<len(order)
        used.add(idx)
        val=max(parent,node.prices(fix,pi[idx]))
        j,left,right=order[idx]
        if j<0:
            assert j==left==right==-1
            values.append(val)
            return
        assert j<len(node.m.c) and node.m.int[j] and all(p!=j for p,_ in fix)
        cuts+=1
        check(int(left),fix+[(j,0)],val);check(int(right),fix+[(j,1)],val)
    check(0,[],begin)
    assert len(used)==len(order)==2*cuts+1 and len(values)==1+cuts
    assert min(values)<LARGE
    return min(values),cuts
def work(label,submit,limit,seconds):
    loc=R/label
    if submit:
        loc.mkdir(exist_ok=False);dest=loc
    else:
        dest=W/'cert'/'site_trees'/label;dest.mkdir(parents=True,exist_ok=False)
    t=time.monotonic();blocks0=Blocks()
    ref=blocks0.metadata
    s0=ref['constants'][8]
    source=sha(DATA)
    if submit:
        with DATA.open() as f:
            pilot=list(csv.DictReader(f))
        assert len(pilot)==494 and all(s['admitted']=='False' for s in pilot)
        cases={int(s['site']) for s in pilot if max(float(s['estimated_lb']),float(s['selected']))-float(s['estimated_lp'])>10.}
    else:
        origin=js(loc/'verified.json')
        assert origin['source_table']==source and origin['raw']['multipliers']==ref['multipliers']
        assert origin['log_hash']==sha(loc/'blocks.csv') and origin['code']=={p:sha(W/'bin'/p) for p in CODE}
        assert all(origin['raw'][p]==ref[p] for p in ['source_hash','site_rows','site_columns','n_sites','common_columns','common_rows','cutoff'])
        with (loc/'blocks.csv').open() as f:rows={int(q['site']):q for q in csv.DictReader(f)}
        assert sorted(rows)==blocks0.ix
        cases={k for k,w in rows.items() if w['tree_hash']}
        assert len(cases)==origin['attempted']
    integral=s0;previous=s0;nodes=0;branches=0;improved=0
    with (dest/'blocks.csv').open('x',buffering=1) as f:
        w=csv.writer(f);w.writerow(['site','columns','rows','binary','floor_before','floor_after','tree_hash','nodes','branches','seconds'])
        for i,site in enumerate(blocks0.ix):
            m,b,_=blocks0.one(site);node=Tiny(m);val=node.prices([],b)
            assert val<LARGE
            adopted=val;sec=0.;cuts=0;n=0;digest=''
            if site in cases:
                p=loc/(str(site)+'.npz')
                if submit:
                    order,pi,estimate,sec=grow(node,b,limit,seconds)
                    np.savez_compressed(p,order=order,prices=pi,cols=blocks0.c[site],rows=blocks0.r[site])
                digest=sha(p)
                if not submit:assert digest==rows[site]['tree_hash']
                with np.load(p,allow_pickle=False) as data:
                    order=data['order'];pi=data['prices']
                    assert np.array_equal(data['cols'],blocks0.c[site]) and np.array_equal(data['rows'],blocks0.r[site])
                adopted,cuts=replay(node,val,order,pi);n=len(order)
                if submit:assert abs(adopted-estimate)<.01
                if adopted>val+.1:improved+=1
            assert adopted>=val
            previous=flooradd(previous,val);integral=flooradd(integral,adopted)
            w.writerow([site,len(m.c),len(m.up),m.int.sum(),val,adopted,digest,n,cuts,sec])
            nodes+=n;branches+=cuts
            if not submit:
                assert int(rows[site]['nodes'])==n and int(rows[site]['branches'])==cuts
                assert abs(adopted-float(rows[site]['floor_after']))<2.
            if i%100==99:print('covered',i+1,'gain',round((integral-previous)/1.e5,5),'nodes',nodes,flush=True)
    previous0=ref['constants'][5]
    assert abs(previous-previous0)<75. and integral<CAP and integral<=ref['original_check']['obj']+.01
    certified=math.floor(integral)-1000.
    result=dict(raw=ref,total=integral,baseline=previous,lower=certified,elapsed=time.monotonic()-t,common_constant=s0,
          source_table=source,attempted=len(cases),improved=improved,nodes=nodes,branches=branches,
          log_hash=sha(dest/'blocks.csv'),code={p:sha(W/'bin'/p) for p in CODE},
          solver_scope='price generation only',proof='outward dual replay on every binary leaf')
    if not submit:
        assert abs(origin['total']-integral)<10 and origin['nodes']==nodes and origin['branches']==branches
        result.update(adopted=min(certified,origin['lower']),source=sha(loc/'verified.json'))
    dump(dest/'verified.json',result)
    print('all rows priced and all sites covered',certified/1.e5,integral-previous,flush=True)
if __name__=='__main__':
    if sys.argv[1]=='search':work(sys.argv[2],True,int(sys.argv[3]),float(sys.argv[4]))
    elif sys.argv[1]=='check':
        with (W/'work/mac_audit.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX);work(sys.argv[2],False,None,None)
