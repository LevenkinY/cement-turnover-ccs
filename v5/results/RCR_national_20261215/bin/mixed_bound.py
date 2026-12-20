"""Tighter homogeneous-kiln and minimum-CCS-entry inequalities; no change in economic assumptions.
These cuts refer only to the original central mixed-flue-gas integer problem.
No lower bound can be released without the external multiplier certificate."""
from separation import *
from mixed_hull import extend_mix
def link(a,m):
    assert a.tag=='B' and a.sha==js(F/'s1_ordered'/'meta.json')['core_sha']
    assert int(js(F/'s1_ordered'/'meta.json')['mixture'])==15
    extend_mix(a,m,None,level=1)
    idx=a.byname;loc={v:i for i,v in enumerate(a.rn)}
    rows=[];cols=[];vals=[];b=[]
    def le(entries):
        for col,val in entries:
            if val:
                rows.append(len(b));cols.append(col);vals.append(val)
        b.append(1.e-7)
    # For a binary bit h, mix_f = h f, f <= Ly. Hence mix_f <= Lh,
    # f - mix_f <= L(y-h) for each independent fuel. L counts every origin once at this site.
    for g in blocks(a):
        heat=np.bincount(g.kiln,weights=g.capacity[g.cell],minlength=len(g.kilns))
        for p,i in enumerate(g.kilns):
            if f'mix_bit({i}_{g.t}_0)' not in idx:continue
            y=idx[f'y({i}_{g.t})'];lim=float(heat[p])*(1.+1.e-10)+1.e-8
            bio=idx[f'af_bio({i}_{g.t})'];af=idx[f'af_supply({i}_{g.t})']
            suffix='bio' if g.fuel=='bio' else 'rdf'
            fuel=[(bio,1.)] if suffix=='bio' else [(af,1.),(bio,-1.)]
            for bit in range(4):
                digit=idx[f'mix_bit({i}_{g.t}_{bit})'];part=idx[f'mix_{suffix}({i}_{g.t}_{bit})']
                le([(part,1.),(digit,-lim)])
                le([*fuel,(part,-1.),(digit,lim),(y,-lim)])
    # If CCS changes from 0 to 1, new design must cover at least the design floor.
    # Old stock is zero when z_previous=0. With z_previous=1 the inequality is redundant.
    A=a.A.tocsr()
    for h,v in enumerate(a.names):
        if not v.startswith('z('):continue
        i,t=rowid(v)
        if not t:continue
        row=loc[f'c_u_ccs_design_lower({i}_{t})_'];col=idx[f'k_ccs({i}_{t})']
        assert A[row,col]==-1. and a.up[row]==0.
        minimum=float(A[row,h]);assert minimum>=0.
        pairs=[(h,minimum),(idx[f'ccs_new_design({i}_{t})'],-1.)]
        lag=f'z({i}_{t-1})'
        if lag in idx:pairs.append((idx[lag],-minimum))
        elif t>1:
            bound=loc[f'c_u_ccs_design_upper({i}_{t-1})_']
            assert A[bound].nnz==1 and A[bound,idx[f'k_ccs({i}_{t-1})']]==1. and a.up[bound]==0.
        le(pairs)
    C=sp.csc_matrix((vals,(rows,cols)),shape=(len(b),len(m.c)))
    m.A=sp.vstack([m.A,C],format='csc');m.lo=np.r_[m.lo,np.full(len(b),-np.inf)];m.up=np.r_[m.up,b]
    m.int[:]=False
def prepare_tight():
    a,m,v=build('central_Lplus','q')
    before=len(m.lo)
    link(a,m)
    v.update(extra_mixed=int(len(m.lo)-before),mix_mode='bit_and_minimum_v1')
    print('tightened',m.A.shape,m.A.nnz,v['extra_mixed'],flush=True)
    return a,m,v
def test_map(a,m,scope,keys):
    from dualcheck import embed
    records=[]
    for k in keys:
        q=embed(a,m,scope,k)
        print(k,q['errors'],q['obj'],flush=True);records.append(q)
    return records
def run(label,ttl):
    a,m,v=prepare_tight()
    checks=test_map(a,m,v,['exactCenter','A'])
    if label=='test':return
    r,z=copt(m,R/label,int(ttl),.001,threads=6,tasks=1,mem=21600,extras=dict(LpMethod=2,Crossover=0,BarThreads=6,DualTol=1.e-7),scope=v)
    dump(R/label/'mapped.json',checks)
    if r['status']==1:
        q=evaluate(m,np.load(R/label/'pi.npy'),threshold=1.61e9)
        q.update(domain=v,pi_sha=r['pi_sha'],model=r['problem_sha'],solver_lp=r['ub'])
        assert q['lower']<=r['ub']+500. and q['lower']<1.61e9
        np.savez_compressed(R/label/'root.npz',x=z[:len(a.c)])
        dump(R/label/'certificate.json',q)
        print('lower',q['lower'],flush=True)
if __name__=='__main__':run(*sys.argv[1:])
