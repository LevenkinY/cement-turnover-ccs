"""Full structural Y-to-N equivalence, including 21,630 newly expressed linear rows.
Check both prices and quantities from the physical parent. No implicit reliance on a schema default."""
from engine import *
def verify_pair(y,n):
    a=Core(y);b=Core(n);p=js(F/y/'contract.json');q=js(F/n/'contract.json')
    assert not a.net and not b.net and p['mode']=='annual' and q['mode']=='per_clinker'
    assert {**q,'mode':'annual'}==p
    assert set(a.names)==set(b.names) and len(a.names)==len(b.names)
    columns=np.array([b.byname[k] for k in a.names])
    for k in ('c','l','u','int'):assert np.array_equal(getattr(a,k),getattr(b,k)[columns]),k
    def core(r):return not r.startswith(('c_e_af_match_bio(','c_e_af_match_rdf('))
    ra={r:i for i,r in enumerate(a.rn) if core(r)};rb={r:i for i,r in enumerate(b.rn) if core(r)}
    assert ra.keys()==rb.keys()
    left=np.array(list(ra.values()),int);right=np.array([rb[k] for k in ra],int)
    assert np.array_equal(a.lo[left],b.lo[right]) and np.array_equal(a.up[left],b.up[right])
    mat=a.A[left,:]-b.A[right,:][:,columns]
    assert not mat.nnz,(mat.nnz,max(abs(mat.data),default=0.))
    assert len(a.lo)-len(ra)==14 and len(b.lo)-len(rb)==21630
    with (F/y/'fleet.csv').open() as f:cap={int(v['plant_id']):float(v['cap_ktpa']) for v in csv.DictReader(f)}
    assert len(cap)==1545
    m=b.meta;err=0.;maxc=0.
    for model,uniform in [(a,False),(b,True)]:
        data=model.A.tocsr()
        for row,label in enumerate(model.rn):
            if core(label):continue
            fuel='bio' if '_bio(' in label else 'wst';coords=rowid(label);t=coords[-1]
            yr=str(2025+5*t);assert 1<=t<=7 and len(coords)==(2 if uniform else 1)
            quantity=q['annual_target_ktce'][yr][fuel]
            target=0. if uniform else quantity
            err=max(err,abs(model.up[row]-target),abs(model.lo[row]-target))
            denom=1000.*m['cement_demand_Mt'][yr]*m['clinker_ratio'][yr]
            expected={}
            for i in ([coords[0]] if uniform else cap):
                expected[model.byname[f'af_bio({i}_{t})']]=1. if fuel=='bio' else -1.
                if fuel=='wst':expected[model.byname[f'af_supply({i}_{t})']]=1.
                if uniform and quantity:expected[model.byname[f'u({i}_{t})']]=-quantity*cap[i]/denom
            group=slice(data.indptr[row],data.indptr[row+1]);index=data.indices[group];v=data.data[group]
            assert set(index)==set(expected),(label,len(expected),len(index))
            maxc=max(maxc,max(abs(w-expected[i]) for i,w in zip(index,v)))
    assert err<1.e-6 and maxc<1.e-7,(err,maxc)
    result=dict(Y=y,N=n,source=p['s1_result_sha256'],core_Y=a.sha,core_N=b.sha,all_other_rows=len(ra),columns=len(a.c),
                shared_nonzeros=int(a.A[left].nnz),Y_matches=14,N_matches=21630,max_rhs_error=err,max_coef_error=maxc,
                source_program=sha(__file__),passed=True)
    print('Y/N matrix equality',result,flush=True)
    out=W/'cert'/('equivalent_'+n+'.json')
    if out.exists():assert js(out)==result
    else:dump(out,result)
if __name__=='__main__':
    for spec in sys.argv[1:]:verify_pair(*spec.split(':'));gc.collect()
