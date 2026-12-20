"""Price proposal for a terminal-capacity metric with a nearly zero LP objective.
The auxiliary equality is removed when checking each reported lower bound.
Only a fresh dual evaluation on the independent portfolios can be evidence.
"""
from asset_distance import *
from distance_pricing import proposal
def generate(parent,mode):
    orig=js(R/parent/'run.json')
    m,d=build_distance('Y','end')
    assert d==orig['domain'] and parent=='distance_end_Y'
    n=d['comparisons'];cut=len(m.up)-2*n-2;cols=len(m.c)-n
    first=m.A[cut:cut+n,:cols];second=m.A[cut+n:cut+2*n,:cols]
    assert n==1545 and (first+second).nnz==0 and first.nnz==2*n
    assert (m.A[cut:cut+n,cols:]+sp.eye(n)).nnz==0
    assert (m.A[cut+n:cut+2*n,cols:]+sp.eye(n)).nnz==0
    assert mode in ('real','plan')
    keep,relax=((-1,-2) if mode=='real' else (-2,-1))
    cost=m.A[relax,:cols].toarray().ravel()*1024.
    assert m.A[relax,cols:].nnz==m.A[keep,cols:].nnz==0
    assert not m.c[:cols].any() and (m.c[cols:]>0.).all()
    B0=sp.vstack([m.A[:cut,:cols],first,m.A[keep,:cols]],format='csc')
    q=Problem(B0,cost,m.l[:cols].copy(),m.u[:cols].copy(),np.r_[m.lo[:cut],np.zeros(n),-np.inf],
           np.r_[m.up[:cut],np.zeros(n),m.up[keep]],np.zeros(cols,bool))
    info=dict(kind='terminal_distance_prices',matrix='check_Y',input=parent,target=orig['problem_sha'],mode=mode,
        core_sha=d['core_sha'],equality_rows=n,offset=cut,remaining=keep,replaced=relax,source=d)
    return m,q,info
def transfer(m,proposal_pi,scope):
    n=scope['equality_rows'];t=scope['offset']
    assert len(proposal_pi)==t+n+1 and np.isfinite(proposal_pi).all()
    # k scales the signed equality prices so the two original inequality
    # prices cannot overvalue any capacity column. Weak duality is rechecked.
    link=proposal_pi[t:t+n];weights=m.c[-n:]
    rate=np.max(abs(link)/weights);assert rate>0.
    k=(1.-1.e-9)/rate
    p=np.zeros(len(m.up));p[:t]=k*proposal_pi[:t]
    p[t:t+n]=np.minimum(0.,k*link)
    p[t+n:t+2*n]=np.minimum(0.,-k*link)
    p[scope['remaining']]=min(k*proposal_pi[-1],0.)
    p[scope['replaced']]=-1024.*k
    assert np.min(weights+p[t:t+n]+p[t+n:t+2*n])>=0 and np.isfinite(p).all()
    return p,float(k)
def solve(job,mode):
    m,q,i=generate('distance_end_Y',mode)
    assert i['target']==digest_problem(m)
    s,pi=proposal(q,R/job,i)
    if pi is None:return
    p,ratio=transfer(m,pi,i);d=i['source']
    v=profile(m,p,d,10)
    assert v['amount']<=d['observed']+.001
    np.save(R/job/'original_pi.npy',p)
    v.update(domain=d,hash=s['problem_sha'],target=i['target'],price=s['pi_sha'],independent_pricing=True,
        source_status=s['status'],source_check=sha(R/job/'summary.json'),transfer_ratio=ratio,
        original_price=sha(R/job/'original_pi.npy'),signed_support=packed_hash(p))
    dump(R/job/'separation.json',v)
    print('terminal price bound',job,ratio,v['amount'],flush=True)
def verify(job):
    folder=R/job;file=folder/'separation.json';z=js(file);s=js(folder/'summary.json');d=z['domain']
    f=DEST/(job+'.json')
    assert s['solver']=='COPT' and s['prices_only'] and not s['accepted_primal'] and not s['ismip']
    assert s['status'] in (1,5,7) and s['status']==z['source_status'] and s['solutions']==1
    assert s['problem_sha']==z['hash'] and z['source_check']==sha(folder/'summary.json')
    assert s['pi_sha']==z['price']==sha(folder/'pi.npy') and z['original_price']==sha(folder/'original_pi.npy')
    if f.exists():assert js(f)['source']==sha(file);return
    m,q,meta=generate(s['domain']['input'],s['domain']['mode'])
    assert s['domain']==meta and d==meta['source'] and meta['target']==z['target']
    check0=identity(m,z['target']);check1=identity(q,z['hash'])
    p,k=transfer(m,np.load(folder/'pi.npy'),meta)
    assert k==z['transfer_ratio'] and packed_hash(p)==z['signed_support']
    assert np.array_equal(p,np.load(folder/'original_pi.npy'))
    for j,u in [(d['real_point'],'GU'),(d['plan_point'],'PU')]:
        v=js(W/'measurements'/j/'checks.json')
        assert v['pass_check'] and abs(v['obj']-d[u])<.01
    assert js(W/'cert'/('unpartitioned_'+ORIGINAL+'.json'))['passed']
    values=[]
    for bp in STEPS:
        cost=profile(m,p,d,bp)
        if bp==10:
            assert abs(cost['cert']-z['cert'])<3.
            cost['amount']=min(cost['amount'],z['amount'])
        values.append(cost)
    assert max(np.diff([c['amount'] for c in values]))<.00001
    DEST.mkdir(exist_ok=True,parents=True)
    dump(f,dict(name=job,source=sha(file),domain=d,model=check1,original_matrix=check0,
         mapped_dual=z['original_price'],factor=k,points=values))
    print(job,'terminal price recovery',values[2]['amount'],flush=True)
if __name__=='__main__':
    if sys.argv[1]=='solve':solve(*sys.argv[2:])
    elif sys.argv[1]=='batch':
        for mode in sys.argv[2:]:
            if not room(60) or (W/'STOP').exists():break
            label='distance_end_Y_'+mode+'Price'
            task(label,f'bin/terminal_prices.py solve {label} {mode}',5600,'terminalLP')
