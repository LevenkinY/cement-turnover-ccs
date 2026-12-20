"""Stronger outer MIP for the actual national annual planners without excluding any
feasible treatment fractions. Original core and audit are kept separate and unchanged."""
from matched_hull import strengthen_plan
from network import *
from relax import strengthen
from cases import joint,plan
from pack import task,cond,ready,done,room,launch_seed
import traceback
def model(tag,seed):
    a=Core(tag);assert not a.net and a.meta['mixture']==15
    q=js(R/seed/'audit.json')
    assert q['matrix']==tag and q['core_sha']==a.sha and q['pass_check'] and q['solution_sha']==sha(R/seed/'solution.npz')
    vec,_=unpack(a,seed)
    assert max(verify(a,vec,quiet=True)[0].values())<=1.e-6
    m=Problem(a.A,a.c.copy(),a.l.copy(),a.u.copy(),a.lo.copy(),a.up.copy(),a.int.copy())
    strengthen(a,m)
    C,u=strengthen_plan(a,vec)
    m.A=sp.vstack([m.A,C],format='csc')
    m.lo=np.r_[m.lo,np.full(len(u),-np.inf)];m.up=np.r_[m.up,u]
    assert np.array_equal(m.l,a.l) and np.array_equal(m.u,a.u) and np.array_equal(m.c,a.c)
    assert max(m.check(vec).values())<=2.e-6
    d=dict(matrix=tag,kind='strengthened_planner',lock=0,core_sha=a.sha,seed=seed,input=q['solution_sha'],original=len(a.lo),
           extra=len(m.lo)-len(a.lo),tight_plan=len(u),asset_choices=len(a.lockid))
    return a,m,vec,d
def synonyms(key):
    rule=key[0];k=key[1:];assert rule in ('N','Y')
    tag='uniform_add_'+k if rule=='N' else plan(k)
    return tag,joint(k)
def solve(key,name,limit):
    tag,real=synonyms(key)
    candidates={}
    for f in sorted(R.glob('*/audit.json')):
        d=js(f)
        if d.get('matrix')!=tag or not d['pass_check']:continue
        if not (f.parent/'solution.npz').exists():continue
        assert d['solution_sha']==sha(f.parent/'solution.npz')
        candidates[f.parent.name]=d['obj']
    anchor=min(candidates,key=candidates.get)
    a,m,vec,domain=model(tag,anchor)
    res,sol=copt(m,R/name,float(limit),.000965,vec,threads=6,tasks=2,mem=19300,
          extras=dict(RootCutRounds=3,HeurLevel=2,LpMethod=2,BarThreads=5),scope=domain)
    dump(R/name/'starting_set.json',dict(candidates=candidates,chosen=anchor,selection='lowest planning cost'))
    if sol is None:return
    assert abs(dot(a.c,sol)-res['ub'])<.01
    q=save(a,R/name,sol,**domain)
    assert q['pass_check']
    prior=packed_hash(np.rint(vec[a.lockid]).astype('<i8'));after=packed_hash(np.rint(sol[a.lockid]).astype('<i8'))
    assert (prior==after)==np.array_equal(np.rint(vec[a.lockid]),np.rint(sol[a.lockid]))
    record=dict(solution=q['solution_sha'],source=anchor,matrix=tag,real=real,initial=prior,actual=after,
             changed=prior!=after,path=a.locked(sol)['path_sha'])
    dump(R/name/'selected.json',record)
    print(name,res['ub'],res['lb'],res['gap'],record['changed'],flush=True)
def verify_completed(name):
    """Check an interrupted postprocessing record using the immutable accepted solution."""
    src=R/name;original=js(src/'summary.json');s=original['domain']
    assert s['kind']=='strengthened_planner' and original['status'] in [1,8]
    a,m,vec,d=model(s['matrix'],s['seed'])
    assert d==s and digest_problem(m)==original['problem_sha']
    sol,_=unpack(a,name)
    q=js(src/'audit.json')
    assert q['pass_check'] and q['solution_sha']==sha(src/'solution.npz')
    assert max(verify(a,sol,quiet=True)[0].values())<1.e-6 and abs(q['obj']-original['ub'])<.01
    first,second=[np.rint(x[a.lockid]) for x in [vec,sol]]
    signs=(np.signbit(first)!=np.signbit(second))
    converted=[x.astype('<i8') for x in (first,second)]
    previous,current=[packed_hash(v) for v in converted]
    assert np.array_equal(first,second)==(previous==current)
    assert (previous==current) and not np.any(signs&(first!=0.))
    key=name.removeprefix('freeT');_,recipient=synonyms(key)
    record=dict(solution=q['solution_sha'],source=s['seed'],matrix=a.tag,real=recipient,initial=previous,actual=current,
            changed=False,path=a.locked(sol)['path_sha'],checked_signed_zero=int(np.sum(signs)),
            postprocessing='signed zeros converted to exact integers, full arrays and source rechecked')
    assert np.array_equal(converted[0],converted[1])
    if (src/'selected.json').exists():assert js(src/'selected.json')['path']==record['path']
    else:dump(src/'selected.json',record)
    print('checked signed zeros',name,int(np.sum(signs)),record['path'][:12],flush=True)
def queue(items):
    deadline=time.monotonic()+10*3600
    for key in items:
        if time.monotonic()>deadline or (W/'STOP').exists():break
        try:
            tag,real=synonyms(key)
            k=key[1:];wait_for='held'+key[0]+'_'+k
            while time.monotonic()<deadline and not (W/'STOP').exists():
                if (W/'logs'/(wait_for+'.status')).exists():
                    if room(55):break
                else:
                    q=W/'logs'/(wait_for+'_rules.json')
                    if q.exists() and js(q)['identical']:break
                time.sleep(29)
            if time.monotonic()>deadline:break
            upper=[];lower=[]
            for p in R.glob('*/summary.json'):
                v=js(p);d=v.get('domain',{})
                if d.get('matrix')!=tag or d.get('kind')!='exact':continue
                if done(p.parent.name):upper.append(js(p.parent/'audit.json')['obj'])
                if d.get('lock')==0 and v.get('lb') and v['status'] in ([1,8] if v.get('solver')=='COPT' else [2,8,9,17]):lower.append(v['lb'])
            if upper and lower and 1.-max(lower)/min(upper)<=.001:
                print('previous precision sufficient',key,flush=True);continue
            n='freeT'+key
            limit=1510 if key in ('Nn','Nhi','Nx','Yhi') else 1000
            task(n,f'bin/plan_tight.py solve {key} {n} {limit}',limit+352)
            if not (R/n/'selected.json').exists():continue
            rerun=js(R/n/'selected.json')
            if rerun['changed']:cond(tag,n+'P',n,sec=320,eps=.00045,start=n)
        except Exception:traceback.print_exc()
    print('finite list ended',flush=True)
def evaluate_path(name,record):
    if not record['changed']:
        print(name,'shares original assets with',record['source'],flush=True);return
    tag=record['real'];path=record['path']
    for f in R.glob('*/audit.json'):
        z=js(f)
        if z.get('matrix')!=tag or z.get('path_sha')!=path or not z.get('pass_check') or not (f.parent/'summary.json').exists():continue
        v=js(f.parent/'summary.json')
        if v.get('domain',{}).get('kind')=='exact' and v.get('gap',1.)<.001:
            print(name,'shares certified replay',f.parent.name,flush=True);return
    warm=name+'init'
    if launch_seed(tag,name,warm,220):
        task(name+'Geo',f'bin/priced_flow.py {tag} {warm} {name}Geo 661 .00089',960)
        if done(name+'Geo') and js(R/(name+'Geo')/'envelope.json')['gap']<.001:return
    cond(tag,name+'G',name,sec=834,eps=.00095)
def run_replays(items):
    stop=time.monotonic()+15*3600;pending=set(items)
    while pending and time.monotonic()<stop and not (W/'STOP').exists():
        moved=False
        for k in sorted(pending):
            name='freeT'+k;file=R/name/'selected.json'
            if not file.exists():
                if (W/'logs'/(name+'.status')).exists():pending.remove(k)
                else:
                    for j in ['tightSupplement1','tightSupplement2','tightSupplement3']:
                        q=W/'logs'/(j+'.log')
                        if q.exists() and ('previous precision sufficient '+k+'\n') in q.read_text():pending.remove(k);break
                continue
            moved=True;pending.remove(k)
            try:evaluate_path(name,js(file))
            except Exception:traceback.print_exc()
        if not moved:time.sleep(55)
    print('remaining',sorted(pending),flush=True)
if __name__=='__main__':
    if sys.argv[1]=='solve':solve(*sys.argv[2:])
    elif sys.argv[1]=='recover':verify_completed(sys.argv[2])
    elif sys.argv[1]=='replay':run_replays(sys.argv[2:])
    else:queue(sys.argv[1:])
