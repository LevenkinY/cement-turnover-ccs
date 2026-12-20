"""Strict outer bounds on alternative dispatches with the same fixed national y,r.
The physical objective replaces the money objective only after adding a monetary outer cutoff."""
from certify import *
from priced_flow import tangents
from mixed_hull import extend_mix
def setup(key,test,eps=.001):
    assert test in ('minAF','maxAF','min2045','max2045','minBio','maxBio',
                    'minCredit','maxCredit','minPhysical','maxPhysical','minFossil','maxFossil')
    if key in ('A','N'):
        tag='B';point=B/(key+'.npz');q=js(B/(key+'_audit.json'))
        assert q['pass_check']
        upper=q['ub_kCNY']
    else:
        q=js(R/key/'audit.json');tag=q['matrix'];point=R/key/'solution.npz'
        assert q['pass_check'] and sha(point)==q['solution_sha']
        upper=q['obj']
    a=Core(tag);x,arc=unpack(a,key)
    assert abs(dot(a.c,x)-upper)<.01 and max(verify(a,x,arc,True)[0].values())<=1.e-6
    locked=a.locked(x)
    if a.net:
        m,z,_=unify(a,'lower',plan=(x,arc))
        dual={g.j:(np.zeros(len(g.capacity)),np.zeros(len(g.kilns))) for g in blocks(a)}
        more=tangents(a,m,x,dual,0)
        z=np.r_[z,more]
        extend_mix(a,m,z,level=1)
        assert max(m.check(z).values())<1.e-5
    else:
        m=Problem(a.A,a.c.copy(),a.l.copy(),a.u.copy(),a.lo.copy(),a.up.copy(),a.int.copy())
        z=x.copy()
    strengthen(a,m,'nohaul')
    assert max(m.check(z).values())<1.e-5 and abs(dot(m.c,z)-upper)<.01
    cutoff=math.ceil((upper+1000.)/(1.-eps))
    row=sp.csc_matrix(m.c.reshape(1,-1)/1024)
    m.A=sp.vstack([m.A,row],format='csc');m.lo=np.r_[m.lo,-np.inf];m.up=np.r_[m.up,cutoff/1024]
    sign=1. if test.startswith('min') else -1.;field=test[3:]
    aim=np.zeros(len(m.c));scale=1000.
    if field in ('Credit','Physical','Fossil'):
        assert tag in ('B','check_Y','check_N')
        meta=js(F/'s1_ordered'/'meta.json') if tag=='B' else a.meta
        assert meta['credit'] and meta['mixture']==15 and meta['util_intensity']==0.
    for j,v in enumerate(a.names):
        if field=='2045' and v.startswith(('f_p_eor(','f_p_dsa(')):
            t=rowid(v)[-1]
            if 0<t<=4:aim[j]=5.
        elif field in ('Bio','AF') and v.startswith('af_supply(' if field=='AF' else 'af_bio('):
            t=rowid(v)[-1];assert 1<=t<=7
            aim[j]=2.5 if t==7 else 5.
        elif field=='Credit' and v.startswith('treated_bio(') and '_dsa_' in v:
            t=int(v.rsplit('_',1)[1][:-1])
            assert 0<=t<=7
            if t:aim[j]=(.9*3.223836)*(2.5 if t==7 else 5.)
        elif ((field=='Physical' and v.startswith(('f_p_dsa(','f_p_eor('))) or
              (field=='Fossil' and v.startswith('captured('))):
            t=rowid(v)[-1];assert 0<=t<=7
            if t:aim[j]=2.5 if t==7 else 5.
    assert np.any(aim>0.)
    m.c=aim*scale*sign;m.int[:]=False
    observed=round(dot(aim,z)/1000.,6)
    domain=dict(kind='fixed_dispatch_set',matrix=tag,reference=key,test=test,epsilon=eps,sign=sign,
          upper=upper,cost_cap=cutoff,scale=scale,value_in_input=observed,vector=sha(point),
          core_sha=a.sha,net_sha=sha(a.net) if a.net else None,**locked)
    print(test,tag,key,observed,cutoff,m.A.shape,flush=True)
    return m,domain
def solve(key,test,name,limit):
    m,d=setup(key,test);gc.collect()
    res,z=copt(m,R/name,float(limit),.001,threads=4,tasks=1,mem=15600,extras=dict(LpMethod=2,Crossover=0,BarThreads=4,DualTol=1.e-7),scope=d)
    if res['status']==1:
        cert=evaluate(m,np.load(R/name/'pi.npy'))
        assert cert['lower']<=res['ub']+100.
        value=cert['lower']/d['scale']/1000.*d['sign']
        assert d['sign']*(d['value_in_input']-value)>=-.00001
        cert.update(pi_sha=res['pi_sha'],domain=d,model=res['problem_sha'],solver_lp=res['ub'],physical=value)
        dump(R/name/'certificate.json',cert)
        print('verified',test,name,value,flush=True)
def replay(name):
    d=R/name;r=js(d/'summary.json');c=js(d/'certificate.json')
    assert not r['ismip'] and r['status']==1 and sha(d/'pi.npy')==r['pi_sha']==c['pi_sha']
    v=r['domain'];assert v==c['domain'] and v['kind']=='fixed_dispatch_set'
    m,z=setup(v['reference'],v['test'],v['epsilon'])
    assert z==v and digest_problem(m)==c['model']==r['problem_sha']
    if c.get('cycle_free'):
        from market_certificate import finite_market
        assert finite_market(m,v)==c['cycle_free'] and digest_problem(m)==c['adjusted_matrix']
    probe=evaluate(m,np.load(d/'pi.npy'))
    assert abs(probe['cert']-c['cert'])<2.
    adopted=min(probe['lower'],c['lower'])
    bound=adopted/v['scale']/1000.*v['sign']
    record=dict(domain=v,source_pi_sha=c['pi_sha'],model=c['model'],host=sys.platform,local=probe,
                cloud=c['lower'],adopted=adopted,value=bound)
    dump(W/'cert'/('bounds_'+name+'.json'),record)
    print(name,bound,flush=True)
def queue(items):
    from jobs import task,room
    import traceback
    end=time.monotonic()+11*3600
    for x in items:
        parts=x.split(':');key=parts[0]
        for test in parts[1:]:
            name='range_'+key+'_'+test
            while not room(47) and time.monotonic()<end:time.sleep(47)
            if time.monotonic()>=end or (W/'STOP').exists():return
            try:task(name,f'bin/dispatch_limits.py solve {key} {test} {name} 975',1320)
            except Exception:traceback.print_exc()
if __name__=='__main__':
    if sys.argv[1]=='solve':solve(*sys.argv[2:])
    elif sys.argv[1]=='check':replay(sys.argv[2])
    else:queue(sys.argv[1:])
