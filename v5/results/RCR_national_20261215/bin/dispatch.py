"""Exact conditional re-dispatch, or candidate generation. Fixed paths contain y and r only."""
from network import *
def pathof(a,source):
    if source in ('B','A','N','C','route3'):
        orig=Core('B')
        x,_=unpack(orig,source)
        data=orig.byname
    elif (R/source/'asset.json').exists():
        m=js(R/source/'asset.json');inputname=js(R/source/'run.json')['domain']['tag']
        assert sha(R/source/'assets.npz')==m['sha']
        x=np.load(R/source/'assets.npz')['x']
        if a.tag==inputname:data=a.byname
        else:data=Core(inputname).byname
    else:
        p=R/source
        m=js(p/'audit.json')
        assert m['pass_check'] and sha(p/'solution.npz')==m['solution_sha']
        x=np.load(p/'solution.npz')['x']
        if a.tag==m['matrix']:data=a.byname
        else:data=Core(m['matrix']).byname
    z=np.zeros(len(a.c))
    assert sum(k.startswith(('y(','r(')) for k in data)==len(a.lockid)
    for j in a.lockid:z[j]=x[data[a.names[j]]]
    return z
def run(tag,name,src,mode,sec,eps,start=None,through=7,settings=None):
    a=Core(tag);x=pathof(a,src)
    lk=a.locked(x,through)
    if start in (None,'-','cold') and through==7:
        # Reuse only a complete feasible vector on this matrix with the same commitment.
        matches=[]
        for f in R.glob('*/audit.json'):
            r=js(f)
            if (r.get('pass_check') and r['matrix']==tag and r.get('path_sha')==lk['path_sha']
                and r.get('core_sha')==a.sha and f.parent.name!=name
                and r['solution_sha']==sha(f.parent/'solution.npz')):
                matches.append((r['obj'],f.parent.name))
        if matches:start=min(matches)[1]
    info=dict(matrix=tag,core_sha=a.sha,kind=mode,source=src,seed=start,**lk)
    warm=None;arc=None
    if start not in (None,'-','cold'):
        warm,arc=unpack(a,start);assert max(verify(a,warm,arc)[0].values())<=1.e-6
    if a.net:
        m,w,keys=unify(a,mode,plan=None if warm is None else (warm,arc))
    else:
        assert mode=='exact'
        m=a;w=warm;keys=None
    print('path',info,flush=True)
    if w is not None:print('input',m.check(w),dot(m.c,w),flush=True)
    opts=dict(RootCutRounds=2,HeurLevel=2,LpMethod=2,BarThreads=4)
    if settings:opts.update(settings)
    fine=a.net and mode=='exact'
    summary,sol=copt(m,R/name,sec,eps,w,threads=4,tasks=1 if fine else 2,mem=32000 if fine else 15000,extras=opts,scope=info)
    if sol is not None and mode=='exact':
        if a.net:u,v=lift(a,sol,keys)
        else:u,v=sol,None
        save(a,R/name,u,v,**info)
if __name__=='__main__':
    tag,name,src,mode,sec,eps=sys.argv[1:7]
    run(tag,name,src,mode,float(sec),float(eps),sys.argv[7] if len(sys.argv)>7 else None,int(sys.argv[8]) if len(sys.argv)>8 else 7)
