"""Conservative column bounds for an original shipment embedded in a price relaxation.
At a fixed province, fuel and period the sum of actual tce-km cannot exceed
the sum of origin capacity times the farthest admissible distance. A group arc's
extra tce-km cannot exceed the corresponding individual origin sum.
No cost parameters, receiver options, or y,r choices are changed."""
from network import *
def boxes(a,m,extra=True,vector=None):
    first=len(a.c);last=first
    xlim=[];e=[];h=[];limit=[]
    if vector:
        z,flow=unpack(a,vector)
        assert max(verify(a,z,flow,True)[0].values())<=1.e-6
    for g in blocks(a):
        keep=open_mask(a,g);q=g.capacity
        assert len(q)<2_000_000 and len(keep)<2_000_000
        ha=a.byname[f'af_haul({g.j})']
        assert (g.km>=0.).all() and (q>=0.).all()
        dist=np.zeros(len(q));np.maximum.at(dist,g.cell,g.km)
        # Retain even closed-site arcs in this envelope.
        high=math.fsum(q*dist)*(1.+1.e-10)+1.e-6
        h.append(ha);limit.append(high)
        if vector:assert z[ha]<=high+.00001
        if not len(keep):continue
        c,k,cap,km,back=group(g,keep)
        cell=g.cell[keep];cost=g.km[keep]
        total=np.bincount(back,weights=q[cell],minlength=len(km))
        assert len(km)==len(c) and max(abs(total-cap[c]))<1.e-5
        stable=total*(1.+1.e-9)+1.e-7
        xlim.append(stable)
        if vector:
            x=flow[g.offset+keep]
            agg=np.bincount(back,weights=x,minlength=len(km))
            assert np.max(agg-stable)<.00001
        if extra:
            travel=cost-km[back];assert np.min(travel)>=0.
            partial=np.bincount(back,weights=q[cell]*travel,minlength=len(km))
            select=partial*a.c[ha]>.12
            e.append(partial[select]*(1.+1.e-9)+1.e-6)
            if vector:
                rem=np.bincount(back,weights=x*travel,minlength=len(km))
                assert max(rem[select]-e[-1],default=0.)<.0001
        last+=len(km)
    assert len(h)==420
    u=np.concatenate([np.concatenate(xlim),np.concatenate(e) if extra else np.zeros(0)])
    ix=np.r_[h,np.arange(first,first+len(u))]
    vals=np.r_[limit,u]
    assert len(np.unique(ix))==len(ix) and len(vals)==len(ix) and np.min(vals)>=0.
    before=m.u[ix].copy();new=np.minimum(before,vals)
    assert (new>=m.l[ix]).all() and np.all(np.isfinite(new))
    m.u[ix]=new
    return dict(first=first,after_flows=last,after_excess=first+len(u),before_open=int(np.isinf(before).sum()),
                reduced=int(sum(before>new)),checked=vector,upper=packed_hash(new),
                columns=packed_hash(ix),box_program=sha(__file__))
def check(name):
    from certify import evaluate
    from policy_sets import setup
    rec=js(R/name/'summary.json');s=rec['domain']
    prov=js(W/'cert'/('bounds_'+name+'.json'));assert prov['domain']==s and prov['source_pi_sha']==sha(R/name/'pi.npy')
    m,d=setup(s['spec'],s['source'],s.get('haul_cuts',False));assert s==d and digest_problem(m)==prov['model_mac']
    a=Core(s['physical']);note=boxes(a,m,s.get('haul_cuts',False),s['physical'])
    assert note['after_excess']==s['columns0']
    print('physical limits',note,flush=True)
    p=np.load(R/name/'pi.npy')
    q=evaluate(m,p,threshold=s['threshold'])
    c=next(t for t in prov['checked'] if t['tolerance']==10)
    print('gain',name,c['adopted']/1.e5,q['lower']/1.e5,rec['ub']/1.e5,flush=True)
if __name__=='__main__':check(sys.argv[1])
