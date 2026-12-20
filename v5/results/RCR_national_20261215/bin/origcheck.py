"""Recompute incumbent cost and feasibility on the full unpartitioned S1 MPS, independently of grouping.
Invoke on Mac with the project venv. Never use a solver's candidate value or compressed objective as a bound."""
from network import *
def main(jobs):
    start=time.monotonic()
    orig=W.parent/'neutral_B_20261214/current_S1/s1.mps.gz'
    fingerprint=sha(orig,True)
    assert fingerprint==js(B/'proof.json')['reconstructed_original_sha256']=='9655826c59bba431f9fcf8ffa26d3ed425bf6a40c02a36fa64ddcab61892aff8'
    print('verified national source',fingerprint,flush=True)
    a=Core('B')
    assert len(a.c)==616782 and scale(a)==4877807
    by=a.byname;key=a.sha;ns=sha(a.net)
    candidates={}
    for n in jobs:
        q=js(R/n/'audit.json')
        assert q['matrix']=='B' and q['core_sha']==key and q['net_sha']==ns and q['pass_check']
        assert q['solution_sha']==sha(R/n/'solution.npz')
        candidates[n]=q
    del a;gc.collect()
    h=hp.Highs();h.setOptionValue('output_flag',False)
    assert h.readModel(str(orig))==hp.HighsStatus.kOk
    lp=h.getLp();del h
    assert lp.offset_==0. and lp.sense_==hp.ObjSense.kMinimize and lp.a_matrix_.format_==hp.MatrixFormat.kColwise
    n,m=lp.num_col_,lp.num_row_
    names=lp.col_names_;c=np.asarray(lp.col_cost_);l=np.asarray(lp.col_lower_);u=np.asarray(lp.col_upper_)
    lo=np.asarray(lp.row_lower_);up=np.asarray(lp.row_upper_)
    integer=np.array([i!=hp.HighsVarType.kContinuous for i in lp.integrality_])
    d=lp.a_matrix_;M=sp.csc_matrix((d.value_,d.index_,d.start_),shape=(m,n))
    del d,lp;gc.collect()
    assert (n,m,integer.sum(),M.nnz)==(5494589,1696686,58888,16869968)
    pos=np.full(n,-1,np.int32);core=len(by)
    for j,label in enumerate(names):
        if label.startswith('routes_x('):
            k=int(label[9:-1]);assert label==f'routes_x({k})' and 0<=k<n-core
            k+=core
        else:k=by[label]
        assert pos[k]==-1
        pos[k]=j
    assert (pos>=0).all()
    del names,by;gc.collect()
    print('unpartitioned original loaded',rss(),time.monotonic()-start,flush=True)
    for j,q in candidates.items():
        z=np.empty(n)
        with np.load(R/j/'solution.npz') as f:z[pos[:core]]=f['x'];z[pos[core:]]=f['arc']
        r=errors(M,z,lo,up,l,u,integer)
        cost=math.fsum((c*z)[np.flatnonzero(c)])
        report=dict(case=j,solution_sha=q['solution_sha'],mps_sha=fingerprint,core_sha=key,net_sha=ns,
                    cols=n,rows=m,nnz=M.nnz,binaries=int(integer.sum()),obj=cost,prior=q['obj'],errors=r,
                    passed=bool(max(r.values())<=1.e-6 and abs(cost-q['obj'])<.01),peak_GB=rss(),seconds=time.monotonic()-start)
        dest=W/'cert'/('unpartitioned_'+j+'.json')
        if dest.exists():
            old=js(dest)
            for k in ('mps_sha','solution_sha','passed','obj'):assert old[k]==report[k]
        else:dump(dest,report)
        print(j,report,flush=True)
        assert report['passed']
if __name__=='__main__':main(sys.argv[1:])
