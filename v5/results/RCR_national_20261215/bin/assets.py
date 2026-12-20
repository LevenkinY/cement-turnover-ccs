"""Propose asset incumbents from each case's own relaxation. Heuristic objective is discarded.
Keep all physical turnover, production, cement balance and transportation equations in the proposal.
Use the model LP multipliers of omitted blocks, plus a proximity tie-break. Re-optimize all
technologies from scratch on the resulting trajectory; never pass proposal bounds to the planner."""
from relax import *
def seed(lp,name,sec=55,variant=0,strategy=None):
    run=js(R/lp/'summary.json');s=run['domain'];tag=s['matrix'];start=time.monotonic()
    assert not run['ismip'] and run['status']==1
    z=np.load(R/lp/'inc.npz')['x'];pi=np.load(R/lp/'pi.npy')
    if s['lock']:
        if s['through']==7:raise ValueError
        from dispatch import pathof
        a0=Core(tag);lock=pathof(a0,s.get('lock_source','A'));del a0
    else:lock=None
    if s.get('excess'):
        from separation import build
        a,m,scope=build(s['excess_at'],s['excess_mode'])
    elif s.get('disaggregation'):
        a=Core(tag)
        if lock is not None:scope=a.locked(lock,s['through'])
        m,_,_=unify(a,'lower',int(s['width']),disaggregate=True)
        strengthen(a,m)
    else:a,m,scope=prepare(tag,'lower',s['width'],lock,s.get('through',7))
    m.int=np.zeros(len(m.c),bool)
    assert digest_problem(m)==run['problem_sha']
    if s['lock']:assert scope['path_sha']==s['path_sha']
    ix=np.array([j for j,k in enumerate(a.names) if k.startswith(('y(','r(','u(','f_cement_eq(','close(','high_load_cost(','ONE_VAR_CONSTANT'))])
    rr=np.flatnonzero([k.startswith(('c_u_util_upper(','c_u_util_lower(','c_u_high_load_bounds(','c_u_seasonal_capacity(','c_u_ordered_exit_pace(','c_l_ordered_exit_pace(','c_e_recorded_unavailability(','c_u_operating_continuity(','c_u_same_site_renewal_requires_prior_operation(','c_e_same_site_renewal_eligibility(','c_u_at_most_one_same_site_renewal(','c_u_natural_retirement(','c_u_close_event(','c_u_close_prior_operation(','c_u_close_requires_shutdown(','c_e_cement_equivalent_balance(','c_e_ONE_VAR_CONSTANT')) for k in a.rn])
    if tag in ('external_operations_joint','external_operations_source'):
        add=np.flatnonzero([k.startswith('c_u_external_operating_capacity(') for k in a.rn])
        assert len(add)==30
        rr=np.sort(np.r_[rr,add])
    G=a.A[rr];A=G[:,ix];assert G.nnz==A.nnz
    l=a.l[ix];u=a.u[ix];ii=a.int[ix]
    selected=z[ix]
    margin=m.c[ix]-m.A[:,ix].T@pi
    c=margin+A.T@pi[rr]
    assert np.isfinite(c).all()
    # Prevent arbitrary moves along degenerate faces; original objective is always recomputed.
    # Perturbation weights only select MIP starts.
    use=np.clip(selected,0.,1.)
    keep=(np.abs(selected-np.rint(selected))<[.001,.02,.00001,.000001][variant])&ii
    if strategy=='reserve':keep[:]=False
    u[keep]=l[keep]=np.rint(selected[keep])
    c[ii]+=[.025,.06,.004,.1][variant]*(1-2*use[ii])*np.maximum(1.,np.abs(a.c[ix[ii]]))
    # Province-level capacity deviation from the LP is explicitly penalized in this projector.
    groups={};cap={};prov={}
    with (F/tag/'fleet.csv').open() as f:
        for r in csv.DictReader(f):
            i=int(r['plant_id']);cap[i]=float(r['capacity'])*.31;prov[i]=r['province']
    row=[];col=[];vals=[]
    for j,k in enumerate(ix):
        label=a.names[k]
        if not label.startswith('y('):continue
        i,t=rowid(label);g=(prov[i],t)
        row.append(groups.setdefault(g,len(groups)));col.append(j);vals.append(cap[i])
    C=sp.csr_matrix((vals,(row,col)),shape=(len(groups),len(ix)))
    target=C@selected
    penalty=np.zeros(len(target))
    for (p,t),k in groups.items():penalty[k]=[8.,25.,1.,50.][variant]*([5.]*7+[2.5])[t]/1.05**(5*t)
    # Costs and timing here are search hyperparameters only.
    G=sp.bmat([[A,None,None],[C,sp.eye(len(target)),-sp.eye(len(target))]],format='csc')
    lo=np.r_[a.lo[rr],target];up=np.r_[a.up[rr],target]
    x=Problem(G,np.r_[c,penalty,penalty],np.r_[l,np.zeros(2*len(target))],np.r_[u,np.full(2*len(target),np.inf)],lo,up,np.r_[ii,np.zeros(2*len(target),bool)])
    if strategy:
        from terminal_guidance import extend
        extend(a,x,ix,strategy)
    print('asset surrogate',x.A.shape,'binary',x.int.sum(),'free',sum((x.l<x.u)&x.int),'setup',time.monotonic()-start,flush=True)
    info,out=copt(x,R/name,sec,1.e-6,threads=3,tasks=2,mem=5500,extras=dict(AbsGap=25,HeurLevel=2,RootCutRounds=3),scope=dict(kind='primal_only',tag=tag,source=lp,variant=variant,core_sha=a.sha,search=strategy))
    if out is not None:
        q=np.zeros(len(a.c));q[ix]=out[:len(ix)]
        q[a.lockid]=np.rint(q[a.lockid])
        lk=a.locked(q)
        np.savez_compressed(R/name/'assets.npz',x=q)
        dump(R/name/'asset.json',dict(**lk,source=lp,sha=sha(R/name/'assets.npz'),core_sha=a.sha))
        print('assets ready',lk,flush=True)
if __name__=='__main__':seed(sys.argv[1],sys.argv[2],float(sys.argv[3]),int(sys.argv[4]) if len(sys.argv)>4 else 0,sys.argv[5] if len(sys.argv)>5 else None)
