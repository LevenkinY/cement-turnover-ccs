"""Universal tests over a relaxed superset of the near-optimal national planner paths.
Only the documented mathematical bounds are used. LP solutions are not interpreted as schedules.
The paid price clock includes 2025, as in the original planner. Future physical totals exclude 2025.
"""
from coupled_bound import issued
from certify import *
def create(rule,kind,eps=.001):
    assert kind in ('prescriptions','heat','early','advance')
    point,p,plan=issued(rule);assert rule in ('Y_A','N_N')
    lim=math.ceil((point['obj']+1000.)/(1.-eps));anchor='A' if rule=='Y_A' else 'N'
    u=Problem(p.A,p.c,p.l.copy(),p.u.copy(),p.lo,p.up,p.int.copy());strengthen(p,u)
    assert max(u.check(plan).values())<1.e-5 and lim>dot(p.c,plan)
    a=Core('B');real,v=unpack(a,anchor);e,_=verify(a,real,v,True)
    assert max(e.values())<=1.e-6
    assert all(abs(real[j]-plan[p.byname[a.names[j]]])<1.e-6 for j in a.lockid)
    m=js(F/'s1_ordered'/'meta.json')
    assert a.sha==m['core_sha'] and m['credit'] and m['util_intensity']==0. and m['mixture']==15
    assert p.meta['parent_sha']==js(B/'contract.json')['s1_result_sha256']
    w=np.array([m['periods'][str(y)] for y in range(2025,2061,5)])
    with (F/'s1_ordered'/'fleet.csv').open() as f:
        cap={int(q['plant_id']):float(q['cap_ktpa']) for q in csv.DictReader(f)}
    b0=math.fsum(real[j] for j,k in enumerate(a.names) if k.startswith('co2_net(') and k.endswith('_0)'))*w[0]
    xy=[(i,t) for t in range(1,8) for i in sorted(cap)]
    n=len(xy);h=len(p.c);mapp={v:j for j,v in enumerate(xy)};uid=np.array([a.byname[f'u({i}_{t})'] for i,t in xy])
    yid=np.array([p.byname[f'y({i}_{t})'] for i,t in xy]);period=np.array([t for i,t in xy]);cap_i=np.array([cap[i] for i,t in xy])
    loc={n:j for j,n in enumerate(a.rn)}
    def coef(k,read):
        rows=np.array([loc[f'{k}({i}_{t})_'] for i,t in xy])
        if read=='u':return np.asarray(a.A[rows,uid]).ravel()
        dest=np.array([a.byname[f'{read}({i}_{t})'] for i,t in xy])
        return np.asarray(a.A[rows,dest]).ravel()
    gross=-coef('c_e_process_emission','u')-coef('c_e_fuel_emission','u')
    thermal=-coef('c_u_af_technical_actual','u')
    assert (np.array_equal(coef('c_e_fuel_emission','af_supply'),np.full(n,1.3302)) and
            np.array_equal(coef('c_e_fuel_emission','af_bio'),np.full(n,1.3302)))
    assert np.array_equal(coef('c_u_util_lower','y'),np.full(n,.3))
    assert np.array_equal(coef('c_u_util_upper','y'),np.full(n,-1.))
    assert (gross>0).all() and (thermal>0).all()
    # Group only origins with the same set of receivers; no kilometre prices enter the energy upper envelope.
    src=[];caps=[];fuel=[];dest=[];warm=[];offset=0
    for g in blocks(a):
        keep=open_mask(a,g)
        if not len(keep):continue
        c,k,q,d,back=group(g,keep)
        src.append(c+offset);caps.append(q);offset+=len(q)
        fuel.append(np.full(len(k),g.fuel=='bio',bool))
        dest.append(np.array([mapp[int(i),g.t] for i in g.kilns])[k])
        warm.append(np.bincount(back,weights=v[g.offset+keep],minlength=len(k)))
    src=np.concatenate(src);caps=np.concatenate(caps);bio=np.concatenate(fuel);j=np.concatenate(dest)
    ub=caps[src];f=len(src)
    qP=sp.csc_matrix(u.c.reshape(1,-1)/1024.)
    u.A=sp.vstack([u.A,qP],format='csc');u.lo=np.r_[u.lo,-np.inf];u.up=np.r_[u.up,lim/1024.]
    rows=np.arange(f)
    A=sp.csc_matrix((np.ones(f),(src,rows)),shape=(len(caps),f))
    O=sp.csc_matrix((np.ones(f),(j,rows)),shape=(n,f))
    gate=sp.csc_matrix((-ub,(rows,yid[j])),shape=(f,h))
    I=sp.eye(f,format='csc');scale=1000. if kind in ('prescriptions','heat') else 100.
    obj=np.zeros(h);times=w[period]
    if kind=='prescriptions':
        # Both channels have to respect each individual prescription. Production is already in the planner block.
        az=np.array([p.byname[f'af_bio({i}_{t})'] for i,t in xy])
        sz=np.array([p.byname[f'af_supply({i}_{t})'] for i,t in xy])
        zid=np.arange(n)
        U=sp.csc_matrix((-np.ones(n),(zid,az)),shape=(n,h))
        S=sp.csc_matrix((-np.ones(n),(zid,sz)),shape=(n,h))
        gb=sp.csc_matrix((np.ones(sum(bio)),(j[bio],rows[bio])),shape=(n,f))
        total=sp.bmat([[u.A,None],[None,A],[gate,I],[U,gb],[S-U,O-gb]],format='csc')
        c=np.r_[obj,-times[j]*scale];l=np.r_[p.l,np.zeros(f)];up=np.r_[p.u,ub]
        ll=np.r_[u.lo,np.full(len(caps)+f+2*n,-np.inf)];uu=np.r_[u.up,caps,np.zeros(f+2*n)]
        candidate=np.r_[plan,np.zeros(f)]
    else:
        Y=sp.csc_matrix((np.ones(n),(np.arange(n),yid)),shape=(n,h))
        H=sp.diags(-thermal);L=sp.eye(n)
        EQ=sp.csc_matrix((cap_i,(period-1,np.arange(n))),shape=(7,n))
        qty=np.array([1000.*m['cement_demand_Mt'][str(yr)]*m['clinker_ratio'][str(yr)] for yr in range(2030,2061,5)])
        total=sp.bmat([[u.A,None,None],[None,None,A],[gate,None,I],[None,H,O],[-Y,L,None],[.3*Y,-L,None],[None,EQ,None]],format='csc')
        ll=np.r_[u.lo,np.full(len(caps)+f+3*n,-np.inf),qty];uu=np.r_[u.up,caps,np.zeros(f+3*n),qty]
        l=np.r_[p.l,np.zeros(n+f)];up=np.r_[p.u,np.ones(n),ub]
        if kind=='heat':
            c=np.r_[obj,np.zeros(n),-times[j]*scale]
        else:
            # In early periods E >= F - P. Later E >= 0.1 F - 0.9 phi_bio B.
            fac=np.where(period<=4,1.,.1)
            gain=fac[j]*np.where(bio,2.6604,1.3302)+np.where(bio&(period[j]>4),.9*3.223836,0.)
            if kind=='advance':
                for s,key in enumerate(p.names):
                    if key.startswith(('f_p_dsa(','f_p_eor(')):
                        t=rowid(key)[-1]
                        if 0<t<=4:obj[s]=-w[t]
            c=np.r_[obj,fac*times*gross,-times[j]*gain]*scale
        candidate=np.r_[plan,real[uid],np.concatenate(warm)]
    m0=Problem(total,c,l,up,ll,uu,np.zeros(len(c),bool))
    ck=m0.check(candidate);assert max(ck.values())<=2.e-5,(kind,ck)
    meta=dict(kind='universal_physical',planner=rule,matrix=p.tag,core_sha=p.sha,physical_core=a.sha,
              physical_net=sha(a.net),target=kind,epsilon=eps,limit=lim,scale=scale,plan_UB=point['obj'],
              budget=m['budget'],initial=b0,profile_obj=dot(c,candidate),profile_residual=ck,source=point['vector_sha'])
    print('physical envelope',m0.A.shape,m0.A.nnz,meta,flush=True)
    return m0,meta
def certify_limit(m,d,s):
    q=evaluate(m,np.load(d/'pi.npy'));v=s['domain']
    q.update(domain=v,pi_sha=s['pi_sha'],model=s['problem_sha'],solver_lp=s['ub'])
    assert q['lower']<=s['ub']+500.
    if v['target'] in ('heat','prescriptions'):
        q['upper_Mtce']=-q['lower']/v['scale']/1000.
        q['shortfall_Mtce']=sum(js(B/'contract.json')['target_ktce'].values())/1000.-q['upper_Mtce']
    else:
        q['lower_Mt']=(q['lower']/v['scale']+v['initial']-v['budget'])/1000.
    return q
def run(rule,kind,name,limit=1300):
    m,d=create(rule,kind);gc.collect()
    r,z=copt(m,R/name,float(limit),.001,threads=6,tasks=1,mem=18500,extras=dict(LpMethod=2,Crossover=0,BarThreads=6,DualTol=1.e-7),scope=d)
    if r['status']==1:
        q=certify_limit(m,R/name,r);dump(R/name/'certificate.json',q);print('bound',q,flush=True)
def national_clinker_error():
    # A national mass balance is implied by summing all province balances.
    # Bound rounding due to converting the stored coefficients back to clinker.
    a=Core('B');data=js(F/'s1_ordered/meta.json')
    norm={}
    with (F/'s1_ordered'/'fleet.csv').open() as f:
        cap={int(q['plant_id']):float(q['cap_ktpa']) for q in csv.DictReader(f)}
    for t in range(1,8):
        year=str(2025+5*t);ratio=data['clinker_ratio'][year]
        indices=[i for i,z in enumerate(a.rn) if z.startswith('c_e_cement_equivalent_balance(') and z.endswith('_'+str(t)+')_')]
        assert len(indices)==31 and np.array_equal(a.lo[indices],a.up[indices])
        r=np.asarray(a.A[indices].sum(axis=0)).ravel()
        err=abs(np.longdouble(ratio)*sum(a.up[indices].astype(np.longdouble))-np.longdouble(1000.*data['cement_demand_Mt'][year]*ratio))
        for i,c in cap.items():
            j=a.byname[f'u({i}_{t})'];err+=abs(np.longdouble(c)-np.longdouble(ratio)*np.longdouble(r[j]))
            r[j]=0.
        assert np.max(abs(r))==0 and err<1.e-5
        norm[year]=float(err)
    return norm
def verify_limit(name):
    d=R/name;r=js(d/'summary.json');v=r['domain'];q=js(d/'certificate.json')
    assert r['pi_sha']==q['pi_sha']==sha(d/'pi.npy') and r['status']==1
    m,meta=create(v['planner'],v['target'])
    for k in v:
        if k not in ('profile_obj','profile_residual'):assert v[k]==meta[k]
    p=certify_limit(m,d,r);assert abs(p['cert']-q['cert'])<2.
    check=dict(domain=v,source_pi_sha=r['pi_sha'],adopted=min(q['lower'],p['lower']),local=p,cloud=q,local_fingerprint=digest_problem(m))
    if v['target']!='prescriptions':
        # Evaluate in an outer system with a separate 0.001 kt outward pad on each
        # national equality. Drop the opposite side, consistent with the dual sign.
        pi=np.load(d/'pi.npy')
        for j in range(len(m.up)-7,len(m.up)):
            assert m.lo[j]==m.up[j]
            if pi[j]<0.:m.lo[j]=-np.inf;m.up[j]+=.001
            else:m.up[j]=np.inf;m.lo[j]-=.001
        alt=evaluate(m,pi)
        check.update(padded_problem=alt,adopted=min(alt['lower'],check['adopted']))
        del m;gc.collect()
        check.update(material_balance_max_kt=national_clinker_error())
    if v['target'] in ('heat','prescriptions'):
        check['upper_Mtce']=-check['adopted']/v['scale']/1000.
        check['shortfall_Mtce']=sum(js(B/'contract.json')['target_ktce'].values())/1000.-check['upper_Mtce']
    else:check['lower_Mt']=(check['adopted']/v['scale']+v['initial']-v['budget'])/1000.
    dump(W/'cert'/('bounds_'+name+'.json'),check)
    print(name,check['adopted'],p.get('shortfall_Mtce'),p.get('lower_Mt'),flush=True)
if __name__=='__main__':
    if sys.argv[1]=='check':
        for k in sys.argv[2:]:verify_limit(k);gc.collect()
    elif sys.argv[1]=='test':create(*sys.argv[2:4])
    else:run(*sys.argv[1:])
