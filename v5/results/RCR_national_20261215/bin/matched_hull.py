"""For N the fuel proportions in every selected gas digit are pinned by a known linear map.
For Y only the two minimum-output perspective inequalities apply. No integer point is removed."""
from path_limits import *
def strengthen_plan(p,vector=None):
    source=js(F/p.tag/'contract.json');uniform=source['mode']=='per_clinker'
    assert p.meta['mixture']==15 and p.meta.get('min_utilization',.3)==.30
    with (F/p.tag/'fleet.csv').open() as f:cap={int(v['plant_id']):float(v['cap_ktpa']) for v in csv.DictReader(f)}
    rows=[];cols=[];values=[];upper=[]
    def le(pairs):
        for k,v in pairs:
            if v:
                rows.append(len(upper));cols.append(k);values.append(v)
        upper.append(1.e-6)
    def match(v):le(v);le([(j,-c) for j,c in v])
    alpha={}
    for t in range(1,8):
        y=str(2025+5*t);k=1000.*p.meta['cement_demand_Mt'][y]*p.meta['clinker_ratio'][y]
        for f0,side in [('bio','bio'),('rdf','wst')]:alpha[t,f0]=source['annual_target_ktce'][y][side]/k
    index=p.byname
    for j,key in enumerate(p.names):
        if key.startswith('mix_output('):
            i,t,b=rowid(key);u=index[f'u({i}_{t})'];y=index[f'y({i}_{t})'];h=index[f'mix_bit({i}_{t}_{b})']
            c=cap[i];minimum=.3*c
            le([(j,-1.),(h,minimum)])
            le([(j,1.),(u,-c),(y,minimum),(h,-minimum)])
            if uniform:
                for f0 in ('bio','rdf'):
                    f=index[f'mix_{f0}({i}_{t}_{b})']
                    match([(j,alpha[t,f0]),(f,-1.)])
        if uniform and key.startswith('treated_clinker('):
            i,s,t=key[key.index('(')+1:-1].split('_')
            for f0 in ('bio','rdf'):
                f=index[f'treated_{f0}({i}_{s}_{t})']
                match([(j,alpha[int(t),f0]),(f,-1.)])
    C=sp.csc_matrix((values,(rows,cols)),shape=(len(upper),len(p.c)))
    if vector is not None:assert (C@vector).max(initial=0.)<1.e-6
    return C,np.array(upper)
def challenge(a,sample):
    if sample in ('Y_A','N_N'):return issued(sample)[2]
    q=js(R/sample/'audit.json')
    assert q['matrix']==a.tag and q['core_sha']==a.sha and q['pass_check'] and q['solution_sha']==sha(R/sample/'solution.npz')
    x,_=unpack(a,sample)
    assert max(verify(a,x,None,True)[0].values())<1.e-6 and abs(dot(x,a.c)-q['obj'])<.01
    return x
def assemble(rule,target,anchor):
    m,s=create(rule,target);info,p,x=issued(rule)
    C,h=strengthen_plan(p,x)
    q=challenge(p,anchor);assert (C@q).max(initial=0.)<1.e-6
    upper=info['obj'] if anchor==rule else js(R/anchor/'audit.json')['obj']
    assert abs(upper-dot(p.c,q))<.01
    old=s['limit'];cap=math.ceil((upper+1000.)/(1-s['epsilon']))
    keys=np.flatnonzero(m.up==old/1024.)
    matching=[j for j in keys if np.array_equal(m.A[j,:len(p.c)].toarray()[0]*1024.,p.c)]
    assert len(matching)==1
    limit=int(matching[0]);m.up[limit]=cap/1024.
    start=len(m.up)
    m.A=sp.vstack([m.A,sp.hstack([C,sp.csc_matrix((len(h),len(m.c)-len(p.c)))])],format='csc')
    m.lo=np.r_[m.lo,np.full(len(h),-np.inf)];m.up=np.r_[m.up,h]
    s.update(kind='tight_planner_set',old_cap=old,limit=cap,plan_UB=upper,cap_row=limit,reference=anchor,
             added=len(h),original_rows=start)
    print('tight',anchor,upper,m.A.shape,m.A.nnz,flush=True)
    return m,s
def compute(m,s,pi):
    raw=evaluate(m,pi)
    final=raw['lower'];wider={}
    if s['target']!='prescriptions':
        end=s['original_rows']
        for j in range(end-7,end):
            assert m.lo[j]==m.up[j]
            if pi[j]<0.:m.lo[j]=-np.inf;m.up[j]+=.001
            else:m.up[j]=np.inf;m.lo[j]-=.001
        wider=evaluate(m,pi);final=min(final,wider['lower'])
    if s['target'] in ('heat','prescriptions'):val=-final/s['scale']/1000.
    else:val=(final/s['scale']+s['initial']-s['budget'])/1000.
    return dict(raw=raw,wider=wider,lower=final,value=val)
def solve(rule,target,anchor,label):
    m,s=assemble(rule,target,anchor)
    r,v=copt(m,R/label,1620,.001,threads=5,tasks=1,mem=17700,extras=dict(LpMethod=2,Crossover=0,BarThreads=5,DualTol=1.e-7),scope=s)
    if r['status']==1:
        c=compute(m,s,np.load(R/label/'pi.npy'))
        assert c['lower']<r['ub']+100.
        c.update(domain=s,pi_sha=r['pi_sha'],model=r['problem_sha'])
        dump(R/label/'certificate.json',c);print('tight set',label,c['value'],flush=True)
def again(name):
    r=js(R/name/'summary.json');c=js(R/name/'certificate.json');s=c['domain']
    assert r['domain']==s and sha(R/name/'pi.npy')==r['pi_sha']==c['pi_sha'] and r['status']==1 and not r['ismip']
    m,t=assemble(s['planner'],s['target'],s['reference'])
    for k,v in t.items():
        if k not in ('profile_residual','profile_obj'):assert s[k]==v
    assert digest_problem(m)==c['model']==r['problem_sha']
    probe=compute(m,t,np.load(R/name/'pi.npy'));assert abs(probe['lower']-c['lower'])<3.
    adopted=min(probe['lower'],c['lower'])
    note=dict(domain=s,model=c['model'],source_pi_sha=c['pi_sha'],adopted=adopted,local=probe,
              raw_cloud=c['lower'],balance=national_clinker_error())
    dump(W/'cert'/('bounds_'+name+'.json'),note)
    print('reproduced',name,adopted,flush=True)
def batch(order):
    from jobs import room,task
    import traceback
    stop=time.monotonic()+9*3600
    for el in order:
        key,target,who=el.split(':');rule={'Y':'Y_A','N':'N_N'}[key];label='hull'+key+'_'+target
        while not room(49) and time.monotonic()<stop:time.sleep(35)
        if time.monotonic()>stop or (W/'STOP').exists():break
        try:task(label,f'bin/matched_hull.py solve {rule} {target} {who} {label}',1930)
        except Exception:traceback.print_exc()
if __name__=='__main__':
    if sys.argv[1]=='solve':solve(*sys.argv[2:])
    elif sys.argv[1]=='check':again(sys.argv[2])
    else:batch(sys.argv[1:])
