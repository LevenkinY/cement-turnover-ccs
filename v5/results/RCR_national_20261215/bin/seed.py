"""Warm start constructor, conditional on a proposed y/r path. All bounds in this file
are for auxiliary subproblems except exact fixed-path LP relaxations. All returned points
go through a full MPS+arc audit before a free or fixed MIP can use them."""
from network import *
from dispatch import pathof
from recourse import reroute,price
from collections import defaultdict
def cap_dict(a):
    with (F/a.tag/'fleet.csv').open() as f:return {int(r['plant_id']):float(r['capacity'])*.31 for r in csv.DictReader(f)}
def lpseed(a,name,source,kind):
    if a.net:m,_,_=unify(a,kind)
    else:m=Problem(a.A,a.c,a.l,a.u,a.lo,a.up,a.int.copy())
    ints=m.int.copy();m.int=np.zeros(len(m.c),bool)
    if not (R/(name+'_lp')/'summary.json').exists():
        info,z=copt(m,R/(name+'_lp'),300,.001,threads=6,tasks=1,mem=14000,extras=dict(LpMethod=2,Crossover=0,BarThreads=6,DualTol=1e-7),
        scope=dict(matrix=a.tag,core_sha=a.sha,source=source,kind='seedLP_'+kind))
        assert info['status']==1
    else:
        prev=js(R/(name+'_lp')/'summary.json')
        assert prev['problem_sha']==digest_problem(m) and prev['status']==1
        z=np.load(R/(name+'_lp')/'inc.npz')['x']
    m.int=ints
    return m,z
def build(a,m,z,mode):
    by=a.byname;cap=cap_dict(a);periods=a.meta.get('mixture',15)
    fixed={};link=[];groups=defaultdict(list)
    for j in np.flatnonzero(a.int):
        n=a.names[j]
        if n.startswith('send_eor('):fixed[j]=round(z[j])
        if n.startswith('z('):
            i,t=rowid(n)
            if not t or a.u[by[f'y({i}_{t})']]<.5:
                fixed[j]=0;continue
            q=z[by[f'u({i}_{t})']]*cap[i]
            tr=sum(z[by[k]] for k in (f'treated_clinker({i}_dsa_{t})',f'treated_clinker({i}_eor_{t})') if k in by)
            frac=min(1.,max(0.,tr/max(q,1e-6)))
            groups[t].append((i,j,frac,q,z[j]))
    if mode=='direct':
        # Round fractional utilization levels only for an LP proposal.
        # Earlier planned installations persist until the host exits.
        on=set();fracbits={}
        for t in sorted(groups):
            for i,j,v,q,status in groups[t]:
                yes=(i in on or v>.01)
                if yes:on.add(i)
                fixed[j]=int(yes)
                fracbits[i,t]=max(1,math.ceil(v*periods+1e-4)) if yes and v<.85 else (periods if yes else 0)
    else:
        for t,rows in sorted(groups.items()):
            for i,j,v,q,status in rows:
                if v>.999 or status>.9999 and v>.90:fixed[j]=1
                if v<.00001 and abs(status)<.001 and mode!='open':fixed[j]=0
    for j in np.flatnonzero(a.int):
        k=a.names[j]
        if not k.startswith('mix_bit('):continue
        i,t,b=rowid(k);g=by.get(f'z({i}_{t})')
        if g is None:fixed[j]=0;continue
        if mode=='direct':
            fixed[j]=int((fracbits.get((i,t),0)>>b)&1)
        elif g in fixed:
            fixed[j]=int(fixed[g] and (periods>>b)&1)
        elif (periods>>b)&1:link.append((j,g))
        else:fixed[j]=0
    l=m.l.copy();u=m.u.copy()
    for j,v in fixed.items():
        assert l[j]-1.e-6<=v<=u[j]+1.e-6
        l[j]=u[j]=v
    intmask=m.int&(l!=u)
    obj=m.c
    q=Problem(m.A,obj,l,u,m.lo,m.up,intmask)
    if link:
        n=len(link);x,y=np.array(link).T
        L=sp.csr_matrix((np.r_[np.ones(n),-np.ones(n)],(np.tile(np.arange(n),2),np.r_[x,y])),shape=(n,len(m.c)))
        q.A=sp.vstack([m.A,L],format='csc');q.lo=np.r_[q.lo,np.zeros(n)];q.up=np.r_[q.up,np.zeros(n)]
    print('seed',mode,'link',len(link),'fixed',len(fixed),'binaries',int(intmask.sum()),'uncertain',[(t,len(rr),sum(.01<x[2]<.99 for x in rr)) for t,rr in groups.items()],flush=True)
    return q
def seed(tag,source,name,mode='round',sec=180,kind='mean'):
    a=Core(tag);p=pathof(a,source);lk=a.locked(p)
    m,z=lpseed(a,name,source,kind)
    q=build(a,m,z,mode)
    # Fixing a binary at 0 or 1 turns it into a continuous singleton.
    # For this reduced LP or MIP, delete all such singletons.
    ix=np.flatnonzero(q.l!=q.u);base=np.where(q.l==q.u,q.l,0.)
    sm,const=q.sub(base,ix)
    details=dict(matrix=tag,core_sha=a.sha,kind='candidate_only',source=source,mode=mode,group=kind,constant=const,**lk)
    settings=dict(LpMethod=2,BarThreads=4,Crossover=1,HeurLevel=2,RootCutRounds=1)
    info,sol=copt(sm,R/name,sec,.0002,threads=4,tasks=2,mem=13000,extras=settings,scope=details)
    if sol is None:return
    base[ix]=sol;x=base[:len(a.c)]
    assert max(abs(x[a.lockid]-p[a.lockid]))<=1.e-7
    v=None
    if a.net:
        x,v,rows=reroute(a,x)
        with (R/name/'route.csv').open('w') as f:
            w=csv.writer(f);w.writerow('block province fuel t ktce previous_haul actual_haul max_error dual_gap'.split());w.writerows(rows)
    record=save(a,R/name,x,v,**details)
    print(record,flush=True)
if __name__=='__main__':seed(*sys.argv[1:5],float(sys.argv[5]) if len(sys.argv)>5 else 180)
