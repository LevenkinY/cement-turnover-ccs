"""Sparse MPS and COPT driver. Unit kCNY. All numeric domains are recorded before optimization."""
from pathlib import Path
import numpy as np, scipy.sparse as sp,highspy as hp
import os,sys,json,csv,gzip,hashlib,time,math,resource,gc,re,threading,signal
W=Path(__file__).resolve().parents[1]
F=W/'inputs';R=W/'results';B=F/'B'
old=Path(os.getenv('OLD',str(W.parent/'S1_cloud_20261213/S1')))
if not __debug__:raise RuntimeError
def js(f):return json.loads(Path(f).read_text())
def dump(path,content):
    path=Path(path);p=path.with_suffix(path.suffix+'.tmp')
    p.write_text(json.dumps(content,allow_nan=False,indent=2,ensure_ascii=False,default=lambda a:a.item() if isinstance(a,np.generic) else str(a)))
    p.replace(path)
def sha(p,compressed=False):
    h=hashlib.sha256()
    with (gzip.open if compressed else open)(p,'rb') as f:
        for a in iter(lambda:f.read(2**20),b''):h.update(a)
    return h.hexdigest()
def packed_hash(a):return hashlib.sha256(np.ascontiguousarray(a).view(np.uint8)).hexdigest()
def rowid(s):return tuple(map(int,s[s.index('(')+1:s.rindex(')')].split('_')))
def rss():return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*(1 if sys.platform=='darwin' else 1024)/1e9
def finite(x):return float(x) if math.isfinite(x) and abs(x)<1e19 else None
def dot(a,b):return float(a@b)
def errors(A,z,lo,up,l,u,integer):
    r=A@z
    assert np.isfinite(r).all() and np.isfinite(z).all()
    return dict(row=float(max((r-up).max(initial=0.),(lo-r).max(initial=0.))),
                bounds=float(max((l-z).max(initial=0.),(z-u).max(initial=0.))),
                integer=float(abs(z[integer]-np.rint(z[integer])).max(initial=0.)))
def digest_problem(a):
    h=hashlib.sha256()
    for v in [a.c,a.l,a.u,a.int,a.lo,a.up,a.A.indptr,a.A.indices,a.A.data]:
        h.update(np.ascontiguousarray(v).view(np.uint8))
    return h.hexdigest()
class Problem:
    def __init__(s,A,c,l,u,lo,up,integers):
        s.A=sp.csc_matrix(A);s.c=c;s.l=l;s.u=u;s.lo=lo;s.up=up;s.int=integers
    def check(s,z):return errors(s.A,z,s.lo,s.up,s.l,s.u,s.int)
    def sub(s,vec,ix):
        """Exact reduction to chosen columns with the remaining values at vec."""
        assert len(ix)==len(np.unique(ix))
        x=vec.copy();x[ix]=0.
        A=s.A[:,ix];rows=np.unique(A.indices)
        drift=s.A@x
        outside=np.ones(len(s.lo),dtype=bool);outside[rows]=False
        assert max((s.lo-drift)[outside].max(initial=0),(drift-s.up)[outside].max(initial=0))<1.e-5
        return Problem(A[rows],s.c[ix],s.l[ix],s.u[ix],s.lo[rows]-drift[rows],s.up[rows]-drift[rows],s.int[ix]),dot(s.c,x)
class Core(Problem):
    def __init__(s,tag,mode=None):
        s.tag=tag;root=F/tag
        if tag=='B':
            s.meta=js(root/'bundle.json')
            if mode=='Y':
                f=root/'Y.mps.gz';s.sha=js(root/'S4_meta.json')['matrix_sha256'];s.net=None
            else:
                f=root/'core.mps.gz';s.sha=js(root/'proof.json')['core'];s.net=old/'routes.npz'
                assert sha(s.net)==js(root/'proof.json')['routes']
        else:
            s.meta=js(root/'meta.json');f=root/'core.mps.gz';s.sha=s.meta['core_sha']
            s.net=root/'net.npz' if 'net_sha' in s.meta else None
            if s.net:assert sha(s.net)==s.meta['net_sha']
        assert sha(f,True)==s.sha
        h=hp.Highs();h.setOptionValue('output_flag',False)
        assert h.readModel(str(f))==hp.HighsStatus.kOk
        lp=h.getLp();del h
        assert lp.offset_==0 and lp.sense_==hp.ObjSense.kMinimize
        s.names=lp.col_names_;s.rn=lp.row_names_;m=lp.a_matrix_
        assert len(s.names)==len(set(s.names)) and m.format_==hp.MatrixFormat.kColwise
        s.byname={k:j for j,k in enumerate(s.names)}
        integ=np.array([i!=hp.HighsVarType.kContinuous for i in lp.integrality_])
        A=sp.csc_matrix((m.value_,m.index_,m.start_),shape=(lp.num_row_,lp.num_col_))
        super().__init__(A,np.asarray(lp.col_cost_),np.asarray(lp.col_lower_),np.asarray(lp.col_upper_),np.asarray(lp.row_lower_),np.asarray(lp.row_upper_),integ)
        assert np.all(s.l[integ]>=0) and np.all(s.u[integ]<=1)
        s.lockid=np.array([j for j,n in enumerate(s.names) if n.startswith(('y(','r('))])
        assert s.int[s.lockid].all()
        s.ports=np.flatnonzero([r.startswith('c_e_af_port(') for r in s.rn])
        assert all(s.rn[j]==f'c_e_af_port({i})_' and s.lo[j]==0 and s.up[j]==0 for i,j in enumerate(s.ports))
        assert bool(s.net)==bool(len(s.ports))
        del m,lp;gc.collect()
    def locked(s,x,through=7):
        j=np.array([k for k in s.lockid if rowid(s.names[k])[1]<=through])
        assert max(abs(x[j]-x[j].round()))<=1e-5
        assert np.all(s.l[j]<=x[j].round()) and np.all(s.u[j]>=x[j].round())
        s.l[j]=s.u[j]=np.rint(x[j])
        return dict(lock=len(j),through=through,path_sha=hashlib.sha256(json.dumps({s.names[k]:round(x[k]) for k in j},sort_keys=True).encode()).hexdigest())
    def readstart(s,p,strict=True):
        f=gzip.open if str(p).endswith('.gz') else open
        with f(p,'rt') as h:
            z=np.full(len(s.c),np.nan)
            for line in h:
                if line.startswith('routes_x('):break
                if line.startswith('#'):continue
                k,v=line.split()
                if k in s.byname:z[s.byname[k]]=float(v)
        if strict:assert np.isfinite(z).all()
        return z
def copt(a,out,sec,gap,z0=None,threads=4,tasks=2,mem=26000,extras=None,start_indices=None,scope=None):
    import coptpy as cp
    t0=time.monotonic()
    out=Path(out);out.mkdir(parents=True,exist_ok=False)
    params=dict(Threads=threads,MipTasks=tasks,MemLimit=mem,TimeLimit=sec,RelGap=gap,IntTol=1e-7,FeasTol=1e-7)
    params.update(extras or {})
    n=len(a.c)
    assert a.A.shape==(len(a.lo),n)
    typ=np.full(n,'C');typ[a.int]='B'
    info=dict(label=out.name,domain=scope,cols=n,rows=len(a.lo),coefficients=a.A.nnz,binaries=int(a.int.sum()),params=params,
        problem_sha=digest_problem(a),start_vectors=int(z0 is not None),solver='COPT',version='.'.join(str(getattr(cp.COPT,'VERSION_'+v)) for v in ('MAJOR','MINOR','TECHNICAL')))
    env=cp.Envr();m=env.createModel('cement')
    m.setLogFile(str(out/'solver.log'))
    for key,val in params.items():m.setParam(key,val)
    m.loadMatrix(a.c,a.A,np.maximum(a.lo,-cp.COPT.INFINITY),np.minimum(a.up,cp.COPT.INFINITY),np.maximum(a.l,-cp.COPT.INFINITY),np.minimum(a.u,cp.COPT.INFINITY),typ)
    assert (m.cols,m.rows,m.bins,m.elems)==(n,len(a.lo),int(a.int.sum()),a.A.nnz),(m.cols,m.rows,m.bins,m.elems,a.A.nnz,a.int.sum())
    if z0 is not None:
        v=m.getVars()
        if start_indices is None:
            info['warm_check']=a.check(z0)
            assert max(info['warm_check'].values())<=1e-5,info['warm_check']
            info['warm_obj']=dot(a.c,z0)
            m.setMipStart(v,z0.tolist())
        else:
            j=np.array(start_indices,int)
            assert np.isfinite(z0[j]).all()
            info['partial']=len(j)
            m.setMipStart([v[k] for k in j],z0[j].tolist())
        m.loadMipStart();del v
    info.update(setup_s=time.monotonic()-t0,driver_sha=sha(__file__),started_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()))
    dump(out/'run.json',info)
    start=time.monotonic();log=open(out/'progress.csv','w',buffering=1)
    w=csv.writer(log);w.writerow(['seconds','event','upper','lower','rss_peak_GB'])
    class CB(cp.CallbackBase):
        def __init__(self):
            super().__init__();self.last=-100;self.best=1e99;self.error=None;self.first=None
        def callback(self):
            try:
                elapsed=time.monotonic()-start
                if (out/'STOP').exists():self.interrupt()
                event=self.where()
                if event!=cp.COPT.CBCONTEXT_INCUMBENT and elapsed-self.last<10:return
                self.last=elapsed
                u=finite(self.getInfo(cp.COPT.CbInfo.BestObj));lo=finite(self.getInfo(cp.COPT.CbInfo.BestBnd))
                if event==cp.COPT.CBCONTEXT_INCUMBENT:
                    if self.first is None:self.first=elapsed
                w.writerow([elapsed,event,u,lo,rss()])
            except Exception as exc:
                if self.error is None:self.error=str(exc);print('callback issue',repr(exc),flush=True)
    cb=CB()
    if a.int.any():m.setCallback(cb,cp.COPT.CBCONTEXT_INCUMBENT|cp.COPT.CBCONTEXT_MIPNODE|cp.COPT.CBCONTEXT_MIPRELAX)
    # Time the native solver messages separately. A loaded start does not always
    # emit an INCUMBENT event, and its acceptance may precede the first callback.
    tick=open(out/'timeline.csv','w',buffering=1)
    tw=csv.writer(tick);tw.writerow(['seconds','peak_GB','event'])
    class Timing(cp.LogCallback):
        def __init__(self):super().__init__();self.accepted=None;self.error=None
        def Display(self,line):
            try:
                elapsed=time.monotonic()-start
                if 'Initial MIP solution' in line and 'was accepted' in line and self.accepted is None:self.accepted=elapsed
                tw.writerow([elapsed,rss(),line])
            except Exception as exc:self.error=str(exc)
    tm=Timing();m.setLogCallback(tm)
    start=time.monotonic()
    m.solve();log.close();tick.close()
    info.update(warm_accepted_s=tm.accepted,log_callback_error=tm.error)
    ism=bool(m.ismip)
    info.update(status=int(m.status),nodes=float(m.nodecnt),seconds=float(m.solvingtime),mem_MB=float(m.mempeak),wall_s=time.monotonic()-start,
        candidate_s=cb.first,callback_error=cb.error,lb=finite(m.bestbnd) if ism else None,solutions=int(bool(m.hasmipsol if ism else m.haslpsol)),ismip=ism)
    z=None
    if info['solutions']:
        z=np.asarray(m.getValues());assert np.isfinite(z).all() and len(z)==n
        info.update(ub=dot(a.c,z),check=a.check(z),solver_obj=finite(m.objval),gap=finite(m.bestgap) if ism else 0.)
        if not ism and m.status==cp.COPT.OPTIMAL:info['lb']=info['ub']
        np.savez_compressed(out/'inc.npz',x=z)
        info['inc_sha']=sha(out/'inc.npz')
        if not ism and m.status==cp.COPT.OPTIMAL:
            pi=np.asarray(m.getInfo(cp.COPT.Info.Dual,m.getConstrs()))
            np.save(out/'pi.npy',pi)
            info.update(pi_sha=sha(out/'pi.npy'),lp_iters=int(m.barrieriter))
    info['rss_GB']=rss()
    dump(out/'summary.json',info)
    print('DONE',info,flush=True)
    m.dispose();env.close();gc.collect()
    return info,z
if __name__=='__main__':
    tag,name=sys.argv[1:3]
    a=Core(tag)
    assert not a.net
    z=a.readstart(old/'best/s1.sol')
    print('MPS and B',a.check(z),dot(a.c,z),flush=True)
    copt(a,R/name,int(sys.argv[3]),.00095,z,threads=6,tasks=3,mem=34000,extras=dict(RootCutRounds=4,HeurLevel=2),scope=dict(matrix=tag,core_sha=a.sha,lock=0))
