"""Find a low-cost pooled allocation beating a verified upper limit on uniform delivery.
Hold the original pooled integer choices fixed. The objective is a witness, never
an unconditional policy cost or an altered quantity-price schedule."""
from assignment_dispatch import *
SOURCES={'Y_A':'deliver_N_A_outer','Y_N':'deliver_N_N_outer_repeat'}
def alternative(seed):
    comp=SOURCES[seed];f=R/comp;v=js(f/'delivery_bound.json')
    assert v['domain']['seed']=='N_'+seed[-1] and v['domain']['case']=='outer'
    assert v['upper_Mtce']==-v['lower']/1.e6 and sha(f/'pi.npy')==v['pi_sha']
    p,m,s=build(seed,'fixed')
    assert s['path_sha']==v['domain']['path_sha'] and s['matrix']=='check_Y'
    assert np.array_equal(m.c[:len(p.c)],np.zeros(len(p.c)))
    pos=s['fee_row']
    # Round the comparison ceiling to the next model heat unit (1 ktce).
    demand=math.floor(v['upper_Mtce']*1000.)+1.
    H=sp.csc_matrix((-m.c/1000.).reshape(1,-1))
    assert abs(m.up[pos]*1024.-s['fee'])<.0001
    m.A=sp.vstack([m.A[:pos],H,m.A[pos+1:]],format='csc')
    m.lo[pos]=demand;m.up[pos]=np.inf
    m.c=np.r_[p.c,np.zeros(len(m.c)-len(p.c))]
    s.update(case='threshold',neutral_bound=comp,proof=sha(f/'delivery_bound.json'),target_ktce=demand)
    del s['fee']
    return p,m,s
def search(seed,name,cross):
    p,m,s=alternative(seed);d=R/name;gc.collect()
    r,sol=copt(m,d,530,.001,threads=4,tasks=1,mem=11200,
             extras=dict(LpMethod=2,Crossover=int(cross),BarThreads=4,DualTol=1.e-7),scope=s)
    if r['status']!=1:return
    x=sol[:len(p.c)]
    e=verify(p,x,None,True)[0]
    assert max(e.values())<=1.e-6 and p.locked(x)['path_sha']==s['path_sha']
    total=dot(p.c,x)
    assert abs(total-r['ub'])<.01
    assigned=float((m.A[s['fee_row']]@sol)[0])/1000.
    assert assigned*1000.+.0001>=s['target_ktce']
    v=dict(cost=total,delivered=assigned,original_residuals=e,solution=r['inc_sha'],domain=s,
           planner_vector=packed_hash(x),auxiliary=True)
    dump(d/'delivery_witness.json',v)
    print('threshold',seed,assigned,total,flush=True)
if __name__=='__main__':
    if len(sys.argv)>1:search(*sys.argv[1:])
    else:
        for seed in SOURCES:
            job='deliver_'+seed+'_threshold'
            task(job,f'bin/assignment_target.py {seed} {job} 1',816,'deliveryLP')
            if not (R/job/'delivery_witness.json').exists():task(job+'_repeat',f'bin/assignment_target.py {seed} {job}_repeat 0',816,'deliveryLP')
