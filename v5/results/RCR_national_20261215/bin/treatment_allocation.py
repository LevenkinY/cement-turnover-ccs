"""Value the option to align fuel use with flue-gas treatment on an unchanged roster.
Only annual linear equalities are added to Y. Every N point is a feasible witness.
Each model has a distinct cost bound that must never enter the original planner."""
from assignment_dispatch import read
from network import *
from jobs import task,room
MODES={'bio':('bio',),'rdf':('rdf',),'both':('bio','rdf')}
def features(p):
    ct=js(F/p.tag/'contract.json');assert p.tag=='check_Y' and ct['mode']=='annual'
    fy=[];site=[];labels=[];alpha={}
    for b,f in enumerate(('bio','rdf')):
        short='wst' if b else 'bio'
        for t in range(1,8):
            y=str(2025+5*t)
            national=1000.*p.meta['cement_demand_Mt'][y]*p.meta['clinker_ratio'][y]
            alpha[f,t]=ct['annual_target_ktce'][y][short]/national
            labels.append((f,t))
    cols=[];rows=[];data=[]
    for j,n in enumerate(p.names):
        u=n.split('(')[0]
        if u not in ('treated_bio','treated_rdf','treated_clinker'):continue
        i,s,t=n[n.index('(')+1:-1].split('_');t=int(t)
        if not t:continue
        assert s in ('dsa','eor')
        for f in ['bio','rdf']:
            if u=='treated_'+f:term=1.
            elif u=='treated_clinker':term=-alpha[f,t]
            else:continue
            cols.append(j);rows.append(labels.index((f,t)));data.append(term)
    mat=sp.csc_matrix((data,(rows,cols)),shape=(14,len(p.c)))
    assert min(np.diff(mat.tocsr().indptr))>0
    return mat,labels
def prepare(owner,mode):
    assert owner in ('A','N') and mode in MODES
    p,y,s,lk=read('Y_'+owner);n,q,d,held=read('N_'+owner)
    assert held==lk and p.meta['parent_sha']==n.meta['parent_sha']
    assert {**js(F/n.tag/'contract.json'),'mode':'annual'}==js(F/p.tag/'contract.json')
    assert set(n.names)==set(p.names)
    x=q[np.array([n.byname[k] for k in p.names])]
    assert abs(dot(p.c,x)-d['cost'])<.01 and max(verify(p,x,None,True)[0].values())<=1.e-6
    assert np.array_equal(np.rint(y[p.lockid]),np.rint(x[p.lockid]))
    mat,labels=features(p);idx=[j for j,(f,t) in enumerate(labels) if f in MODES[mode]]
    assert max(abs(mat@x))<1.e-6
    extra=mat[idx];m=Problem(sp.vstack([p.A,extra],format='csc'),p.c.copy(),p.l.copy(),p.u.copy(),
        np.r_[p.lo,np.zeros(len(idx))],np.r_[p.up,np.zeros(len(idx))],p.int.copy())
    assert max(m.check(x).values())<1.e-6
    description=dict(kind='treatment_placement',matrix=p.tag,core_sha=p.sha,allocation=mode,owner=owner,
        contract_sha=sha(F/p.tag/'contract.json'),witness=d['point'],witness_cost=d['cost'],before=s['point'],
        added=len(idx),rows=idx,**lk)
    print('intermediate control',owner,mode,len(idx),m.A.shape,flush=True)
    return p,m,x,mat,description
def run(owner,mode,key,seconds):
    p,m,w,P,d=prepare(owner,mode);gc.collect()
    raw,z=copt(m,R/key,int(seconds),.000135,w,threads=4,tasks=2,mem=13800,
            extras=dict(HeurLevel=2,RootCutRounds=2,LpMethod=2,BarThreads=4),scope=d)
    assert raw['ismip'] and raw['status'] in [1,8] and raw['lb'] and raw['lb']>0.
    options={'uniform':d['witness_cost']};report={}
    if z is not None:
        e=verify(p,z,None,True)[0]
        report=dict(errors=e,violation=m.check(z),schedule=(P@z).tolist())
        if max(max(e.values()),max(report['violation'].values()))<=1.e-6:
            assert p.locked(z)['path_sha']==d['path_sha']
            options['point']=dot(m.c,z)
    lower=raw['lb'];upper=min(options.values())
    assert lower<=upper+.1
    dump(R/key/'allocation.json',dict(bound=lower,feasible=upper,source=min(options,key=options.get),candidates=options,
         hash=raw['problem_sha'],result=sha(R/key/'summary.json'),observations=report))
    print('accepted stage',key,lower/1.e5,upper/1.e5,(1.-lower/upper)*100.,flush=True)
def queue(cells):
    stop=time.monotonic()+7.3*3600
    for spec in cells:
        owner,mode=spec.split(':')
        key='align_'+owner+'_'+mode
        while (not room(61) or os.getloadavg()[0]>25) and time.monotonic()<stop and not (W/'STOP').exists():time.sleep(48)
        if time.monotonic()>stop or (W/'STOP').exists():break
        task(key,f'bin/treatment_allocation.py solve {owner} {mode} {key} 815',1090,'shortPlanner')
if __name__=='__main__':
    if sys.argv[1]=='solve':run(*sys.argv[2:])
    else:queue(sys.argv[1:])
