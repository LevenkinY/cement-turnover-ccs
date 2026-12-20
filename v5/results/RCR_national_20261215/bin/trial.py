"""COPT incumbent generation. No bound produced by binary restriction is valid for the free MIP."""
from relax import *
def project_binary(a,x,mode,anchor=None):
    """Keep common LP statuses. Concentrate attempts on ambiguous binary choices."""
    I=[];J=[];V=[];H=[]
    n=len(a.c)
    fixed={};paired=0
    for j in np.flatnonzero(a.int):
        k=a.names[j];typ=k.split('(')[0]
        r=round(x[j]);fr=abs(x[j]-r)
        if typ in ('y','r'):
            if anchor is not None:fixed[j]=round(anchor[j])
            elif fr<=(.0001 if mode in ('round','loose','gate') else .005):fixed[j]=r
        if typ=='z':
            if fr<(.0001 if mode in ('loose','freez') else .003) and mode!='freez' and anchor is None:fixed[j]=r
        if typ=='send_eor' and mode!='loose':fixed[j]=0
    for j in np.flatnonzero(a.int):
        k=a.names[j]
        if not k.startswith('mix_bit('):continue
        i,t,b=rowid(k);gate=a.byname.get(f'z({i}_{t})')
        if gate is None:fixed[j]=0;continue
        if mode=='loose':
            if max(abs(x[j]-round(x[j])),abs(x[gate]-round(x[gate])))<.0001 and anchor is None:fixed[j]=round(x[j])
            continue
        if gate in fixed:fixed[j]=fixed[gate]
        else:
            I.extend([paired]*2);J.extend([j,gate]);V.extend([1.,-1.]);paired+=1
    assert all(0<=v<=1 for v in fixed.values())
    for j,v in fixed.items():
        assert a.l[j]-1.e-6<=v<=a.u[j]+1.e-6
        a.l[j]=a.u[j]=v
    if paired:
        rows=sp.csc_matrix((V,(I,J)),shape=(paired,n))
        a.A=sp.vstack([a.A,rows],format='csc')
        a.lo=np.r_[a.lo,np.zeros(paired)];a.up=np.r_[a.up,np.zeros(paired)]
    return dict(fixed=len(fixed),full_bits=paired)
def candidate(tag,name,src,mode,sec,threads=3):
    a=Core(tag);meta=js(R/src/'run.json')
    assert meta['domain']['core_sha']==a.sha
    val=np.load(R/src/'root.npz')['x']
    assert len(val)==len(a.c) and np.isfinite(val).all()
    lock={}
    if meta['domain'].get('lock'):
        cand=meta['domain']
        if cand['through']<7:
            ref=unpack(a,'A')[0]
            lock=a.locked(ref,cand['through'])
            assert lock['path_sha']==cand['path_sha']
        else:raise ValueError('use the replay solver')
    info=project_binary(a,val,mode)
    info.update(lock)
    if a.net:m,_,_=unify(a,'lower')
    else:m=a
    print('restricted',info,flush=True)
    return copt(m,R/name,sec,.00015,threads=threads,tasks=2,mem=16000,extras=dict(HeurLevel=3,SubMipHeurLevel=3,RootCutRounds=2,LpMethod=2,BarThreads=threads),scope=dict(matrix=tag,core_sha=a.sha,kind='candidate_only',source=src,mode=mode,**info))
def free(tag,name,seed,sec,kind='lower',gap=.001,threads=4,stage=0,pathsource='A'):
    a=Core(tag);z=None;v=None
    lock={}
    if stage:
        from dispatch import pathof
        ref=pathof(a,pathsource)
        lock=a.locked(ref,stage)
        lock['lock_source']=pathsource
    if seed not in ('cold','-'):
        z,v=unpack(a,seed)
        e,_=verify(a,z,v);assert max(e.values())<=1e-6
    m=a
    if a.net:
        m,z,ix=unify(a,kind,plan=None if z is None else (z,v))
    label=dict(matrix=tag,core_sha=a.sha,kind=kind if a.net else 'exact',seed=seed,lock=0)
    label.update(lock)
    if z is not None:print('input',m.check(z),dot(m.c,z),flush=True)
    info,x=copt(m,R/name,sec,gap,z,threads=threads,tasks=2,mem=24500,extras=dict(HeurLevel=2,RootCutRounds=4,LpMethod=2,BarThreads=threads),scope=label)
    if x is None:return
    if not a.net:save(a,R/name,x,**label)
    elif kind=='exact':
        u,w=lift(a,x,ix);save(a,R/name,u,w,**label)
if __name__=='__main__':
    typ,tag,name,seed,mode,sec=sys.argv[1:7]
    if typ=='candidate':candidate(tag,name,seed,mode,float(sec))
    elif typ=='free':free(tag,name,seed,float(sec),mode,float(sys.argv[7]) if len(sys.argv)>7 else .001)
    elif typ=='stage':free(tag,name,seed,float(sec),mode,.003,stage=int(sys.argv[7]),pathsource=sys.argv[8] if len(sys.argv)>8 else 'A')
    else:raise ValueError(typ)
