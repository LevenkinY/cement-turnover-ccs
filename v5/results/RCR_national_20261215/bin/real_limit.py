"""Lower bound on heat actually used by a near-optimal free true-network solution.
No planner quantity equality enters this test. It can be compared with a simultaneous upper
bound over near-optimal Y or N host paths only if the two bounds are separated."""
from separation import *
def make(eps,upper_key='exactCenter',enhanced=False,prices=()):
    q=js(R/upper_key/'audit.json')
    assert q['matrix']=='B' and q['pass_check'] and q['solution_sha']==sha(R/upper_key/'solution.npz')
    u=float(q['obj'])
    if prices:
        assert not enhanced
        from source_prices import construct
        a,m,v=construct(prices)
    elif enhanced:
        from mixed_bound import prepare_tight
        from mixed_hull import extend_mix
        a,m,v=prepare_tight()
        initial=len(m.c)
        extend_mix(a,m,None,level=2)
        v.update(split_real_flows=len(m.c)-initial)
    else:a,m,v=build('central_Lplus','q')
    assert not v['lock'] and a.tag=='B'
    assert q['core_sha']==a.sha and q['net_sha']==sha(a.net)
    z,arc=unpack(a,upper_key)
    assert abs(dot(z,a.c)-u)<.01 and max(verify(a,z,arc,True)[0].values())<=1.e-6
    limit=math.ceil((u+1000.)/(1.-eps))
    row=sp.csc_matrix(m.c.reshape(1,-1)/1024.)
    m.A=sp.vstack([m.A,row],format='csc');m.lo=np.r_[m.lo,-np.inf];m.up=np.r_[m.up,limit/1024.]
    c=np.zeros(len(m.c))
    for j,k in enumerate(a.names):
        if k.startswith('af_supply('):
            i,t=rowid(k);assert 1<=t<=7
            c[j]=1000.*(2.5 if t==7 else 5.)
    m.c=c
    v=dict(matrix='B',kind='free_near_minimum_fuel',base=v,cutoff=limit,UB=u,reference=upper_key,vector_sha=q['solution_sha'],
           eps=eps,scale=1000.,observed=dot(c[:len(z)],z))
    return m,v
def run(name,e,limit,upper_key='exactCenter',setting='base'):
    assert setting in ('base','tight','priced')
    m,s=make(float(e),upper_key,setting=='tight',('mixTight',) if setting=='priced' else ());gc.collect()
    r,v=copt(m,R/name,int(limit),.001,threads=6,tasks=1,mem=21500,extras=dict(LpMethod=2,Crossover=int(setting=='priced'),BarThreads=6,DualTol=1.e-7),scope=s)
    if r['status']==1:
        q=evaluate(m,np.load(R/name/'pi.npy'))
        q.update(domain=s,pi_sha=r['pi_sha'],model=r['problem_sha'],solver_lp=r['ub'])
        assert q['lower']<=r['ub']+500.
        q['minimum_Mtce']=q['lower']/1.e6
        dump(R/name/'certificate.json',q)
        print('lower energy',q['minimum_Mtce'],flush=True)
def audit(name):
    s=js(R/name/'summary.json');q=js(R/name/'certificate.json')
    assert s['status']==1 and sha(R/name/'pi.npy')==s['pi_sha']==q['pi_sha'] and s['domain']==q['domain']
    m,v=make(s['domain']['eps'],s['domain']['reference'],'split_real_flows' in s['domain']['base'],
            tuple(o['source'] for o in s['domain']['base'].get('grouped_supports',[])))
    for k,val in v.items():
        if k!='observed':assert s['domain'][k]==val
    local=evaluate(m,np.load(R/name/'pi.npy'))
    assert abs(local['cert']-q['cert'])<2.
    obj=dict(domain=v,local=local,cloud=q,adopted=min(local['lower'],q['lower']),source_pi_sha=q['pi_sha'])
    obj['minimum_Mtce']=obj['adopted']/1.e6
    dump(W/'cert'/('bounds_'+name+'.json'),obj)
    print(name,obj['minimum_Mtce'],flush=True)
if __name__=='__main__':
    if sys.argv[1]=='check':audit(sys.argv[2])
    else:run(*sys.argv[1:])
