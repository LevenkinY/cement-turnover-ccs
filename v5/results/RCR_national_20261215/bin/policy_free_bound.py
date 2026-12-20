"""Strengthen the true-network lower bound for five pre-specified noncentral policy
and demand tests while keeping all assets free. No coefficients change between replicates."""
from separation import *
from jobs import task,room
from mixed_hull import extend_mix
from cases import joint
CHANGES=('x','n','w','hi','lo')
def strengthened(src):
    from policy_sets import verify_load
    assert src[:-4] in CHANGES and src.endswith('Gate')
    a,m,s=build(src,'q')
    assert a.tag==joint(src[:-4]) and s['lock']==0 and s['matrix']==a.tag
    verify_load(a);base=len(m.lo)
    extend_mix(a,m,None,level=1)
    s.update(mix_gate_v1=True,extra_mixed=len(m.lo)-base)
    assert not m.int.any() and s['extra_mixed']>0
    return a,m,s
def solve(k,label,cross):
    from dualcheck import embed
    a,m,s=strengthened(k+'Gate')
    probes=[joint(k),k+'Hi']
    records=[embed(a,m,s,x) for x in probes]
    if label=='test':
        print('gate',k,records,flush=True);return
    gc.collect()
    res,z=copt(m,R/label,1550,.001,threads=6,tasks=1,mem=22200,
            extras=dict(LpMethod=2,Crossover=int(cross),BarThreads=6,DualTol=1.e-7),scope=s)
    dump(R/label/'mapped.json',records)
    if cross:
        initial=js(R/label.removesuffix('Cross')/'run.json')
        assert initial['problem_sha']==res['problem_sha']
    if res['status']==1:
        q=evaluate(m,np.load(R/label/'pi.npy'))
        q.update(domain=s,pi_sha=res['pi_sha'],model=res['problem_sha'],solver_lp=res['ub'])
        assert q['lower']<=res['ub']+500. and all(r['obj']>=q['lower'] for r in records)
        np.savez_compressed(R/label/'root.npz',x=z[:len(a.c)])
        dump(R/label/'certificate.json',q);print('admissible free lower',k,q['lower'],flush=True)
def loop(items):
    end=time.monotonic()+8.5*3600
    for k in items:
        assert k in CHANGES
        while not room(61) and time.monotonic()<end and not (W/'STOP').exists():time.sleep(68)
        if time.monotonic()>end or (W/'STOP').exists():return
        name='gatePrice_'+k
        for suffix,cross in [('',0),('Cross',1)]:
            t=name+suffix
            task(t,f'bin/policy_free_bound.py solve {k} {t} {cross}',1980,'freeCostLP')
            if (R/t/'certificate.json').exists() or not (R/t/'run.json').exists():break
if __name__=='__main__':
    if sys.argv[1:] and sys.argv[1]=='solve':solve(*sys.argv[2:])
    else:loop(sys.argv[1:] or CHANGES)
