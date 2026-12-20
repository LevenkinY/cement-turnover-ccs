"""Can an equally cheap plan assign more of the planned heat to reachable kilns?
Auxiliary objective only. No charge, eligibility, cap or asset changes enter S1, S4 or S5."""
from matched_hull import strengthen_plan
from certify import *
from jobs import task,room
from decimal import Decimal,ROUND_CEILING,ROUND_FLOOR

SEEDS=('Y_A','Y_N','N_N','N_A')
MODES=('cost','nation','fixed','outer')
def ceiling(d,mode):
    if mode=='cost':return math.floor(d['cost']-1.)
    if mode=='matched':return d['cost']
    if mode=='outer':return int(((Decimal(str(d['cost']))+1000)/Decimal('.999')).to_integral_value(rounding=ROUND_CEILING))
    key='global_lower' if mode=='nation' else 'conditional_lower'
    return int(((Decimal(str(d[key]))-1000)/Decimal('.999')).to_integral_value(rounding=ROUND_FLOOR))
def read(seed):
    assert seed in SEEDS
    folder=F/'ties';q=js(folder/(seed+'.json'))
    f=folder/(seed+'.npz');assert sha(f)==q['point']
    p=Core(q['matrix']);assert p.tag=='check_'+seed[0] and p.sha==q['core']
    x=np.load(f)['x']
    assert max(verify(p,x,None,True)[0].values())<=1.e-6 and abs(dot(x,p.c)-q['cost'])<.01
    key=p.locked(x);assert key['path_sha']==q['asset']
    return p,x,q,key
def build(seed,mode):
    assert mode in (*MODES,'matched')
    p,x,q,locked=read(seed)
    fee=ceiling(q,mode)
    a=Core('B');real,v=unpack(a,seed[-1]);assert max(verify(a,real,v,True)[0].values())<=1.e-6
    realpaths=a.locked(real)
    assert realpaths==locked
    src=[];dst=[];units=[];tot=[];index=[];other=[];bio=[];j=0;k=0
    for g in blocks(a):
        take=open_mask(a,g)
        if not len(take):continue
        cells,lines,heat,km,reverse=group(g,take)
        src.append(cells+j);tot.append(heat);j+=len(heat)
        dest,inv=np.unique(np.asarray(g.kilns)[lines],return_inverse=True)
        dst.append(inv.ravel()+k);k+=len(dest)
        units.append(np.full(len(lines),2.5 if g.t==7 else 5.))
        index.extend(p.byname[f'af_bio({i}_{g.t})'] for i in dest)
        other.extend(p.byname[f'af_supply({i}_{g.t})'] for i in dest)
        bio.extend([g.fuel=='bio']*len(dest))
    src,dst,caps,weight=map(np.concatenate,(src,dst,tot,units))
    bio=np.asarray(bio);index=np.asarray(index);other=np.asarray(other)
    n=len(p.c);nf=len(src);assert k==len(index)
    # The original Y/N model has no assigned origin. These supplemental flows count
    # the deliverable portion at each specified receiver. The cost remains that of the plan.
    bounds=sp.csc_matrix((np.r_[np.where(bio,-1.,1.),-np.ones((~bio).sum())],
             (np.r_[np.arange(k),np.flatnonzero(~bio)],np.r_[index,other[~bio]])),shape=(k,n))
    assert np.max(bounds@x)<1.e-5
    ships=sp.csc_matrix((np.ones(nf),(src,np.arange(nf))),shape=(j,nf))
    uses=sp.csc_matrix((np.ones(nf),(dst,np.arange(nf))),shape=(k,nf))
    if mode=='outer':
        z=Problem(p.A,p.c.copy(),p.l.copy(),p.u.copy(),p.lo.copy(),p.up.copy(),p.int.copy())
        strengthen(p,z,'nohaul')
        cuts,hi=strengthen_plan(p,x)
        assert max(z.check(x).values())<=2.e-6
        z.A=sp.vstack([z.A,cuts],format='csc')
        z.lo=np.r_[z.lo,np.full(len(hi),-np.inf)];z.up=np.r_[z.up,hi]
    else:
        z=p
        z.l[z.int]=z.u[z.int]=np.rint(x[z.int])
    fee_row=len(z.lo)
    C=sp.bmat([[z.A,None],[sp.csc_matrix(p.c.reshape(1,-1)/1024.),None],[None,ships],[bounds,uses]],format='csc')
    m=Problem(C,np.r_[np.zeros(n),-weight*1000.],np.r_[z.l,np.zeros(nf)],np.r_[z.u,caps[src]],
              np.r_[z.lo,np.full(1+j+k,-np.inf)],np.r_[z.up,fee/1024.,caps,np.zeros(k)],np.zeros(n+nf,bool))
    scope=dict(kind='delivery_alternative',matrix=p.tag,core_sha=p.sha,case=mode,seed=seed,proposal=q,
               true_haul=sha(a.net),fee=fee,fee_row=fee_row,original=n,flows=nf,locked_all_integer=mode!='outer',**locked)
    print('dispatch',seed,mode,C.shape,fee,flush=True)
    return p,m,scope
def solve(seed,mode,name,limit,cross='1'):
    p,m,s=build(seed,mode);d=R/name;gc.collect()
    r,sol=copt(m,d,int(limit),.0001,threads=4,tasks=1,mem=11520,
               extras=dict(LpMethod=2,Crossover=int(cross),BarThreads=4,FeasTol=1.e-8,DualTol=1.e-8),scope=s)
    if r['status']!=1:return
    if mode=='outer':
        item=evaluate(m,np.load(d/'pi.npy'))
        assert item['lower']<=r['ub']+100.
        item.update(domain=s,model=r['problem_sha'],upper_Mtce=-item['lower']/1.e6,pi_sha=r['pi_sha'])
        dump(d/'delivery_bound.json',item);print('delivery ceiling',item['upper_Mtce'],flush=True)
    else:
        x=sol[:len(p.c)]
        e=verify(p,x,None,True)[0];cost=dot(p.c,x)
        assert max(e.values())<=1.e-6 and cost<=s['fee']+.01
        assert p.locked(x)['path_sha']==s['path_sha']
        item=dict(cost=cost,delivered=-r['ub']/1.e6,original_residuals=e,solution=r['inc_sha'],domain=s,
                  planner_vector=packed_hash(x),auxiliary=True)
        dump(d/'delivery_witness.json',item);print('actual witness',cost,item['delivered'],flush=True)
def queue(seeds):
    deadline=time.monotonic()+5.*3600
    for mode in ('cost','outer','fixed','nation'):
        for seed in seeds:
            assert seed in SEEDS
            if mode=='nation' and seed=='N_A':continue
            while not room(54) and time.monotonic()<deadline:time.sleep(45)
            if time.monotonic()>deadline or (W/'STOP').exists():return
            name='deliver_'+seed+'_'+mode
            sec=580 if mode=='outer' else 340
            task(name,f'bin/assignment_dispatch.py solve {seed} {mode} {name} {sec}',sec+225,'deliveryLP')
            if not (R/name/'summary.json').exists():continue
            q=js(R/name/'summary.json')
            if q['status'] not in [1,2]:
                task(name+'_repeat',f'bin/assignment_dispatch.py solve {seed} {mode} {name}_repeat 655 0',925,'deliveryLP')
if __name__=='__main__':
    if sys.argv[1]=='solve':solve(*sys.argv[2:])
    else:queue(sys.argv[1:])
