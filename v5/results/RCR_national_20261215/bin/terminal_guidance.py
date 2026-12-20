"""Construct search proposals using a feasibility reserve at the terminal node.
No surrogate score, feasibility claim, or bound enters the original optimization or paper.
The fixed input history is honored by the parent variables. The subsequent seed and dispatch
are independently verified in the unmodified recipient, including real arc prices."""
from network import *
def extend(a,m,ix,strategy):
    assert a.tag=='historic_gas_joint'
    selected={a.names[k]:j for j,k in enumerate(ix)}
    p=[rowid(n)[0] for n in selected if n.startswith('u(') and n.endswith('_7)')]
    idx={i:j for j,i in enumerate(p)};n=len(p)
    y=np.array([selected[f'y({i}_7)'] for i in p])
    v=np.array([selected[f'u({i}_7)'] for i in p])
    cols=len(m.c);where={name:k for k,name in enumerate(a.rn)}
    def coeff(name):return np.asarray(a.A[[where[f'{name}({i}_7)_'] for i in p],ix[v]]).ravel()
    gross=-coeff('c_e_fuel_emission')-coeff('c_e_process_emission')
    heat=-coeff('c_u_af_technical_actual')
    ids=[];origin=[];fuel=[];caps=[];offset=0
    for g in blocks(a):
        if g.t!=7:continue
        ok=np.array([m.u[y[idx[i]]]>.5 for i in g.kilns])[g.kiln]
        keep=np.flatnonzero(ok)
        if not len(keep):continue
        c,k,q,d,back=group(g,keep);q=q/(1.+1.e-12)
        ids.append(np.array([idx[i] for i in g.kilns])[k]);caps.append(q)
        origin.append(c+offset);fuel.append(np.full(len(k),g.fuel=='bio'));offset+=len(q)
    j=np.concatenate(ids);c=np.concatenate(origin);bio=np.concatenate(fuel);Q=np.concatenate(caps);na=len(j)
    h=np.arange(na)
    active=sp.csc_matrix((-Q[c],(h,y[j])),shape=(na,cols))
    O=sp.csc_matrix((np.ones(na),(j,h)),shape=(n,na))
    L=sp.csc_matrix((-heat,(np.arange(n),v)),shape=(n,cols))
    U=sp.csc_matrix((np.ones(na),(c,h)),shape=(len(Q),na))
    can=np.array([f'treated_clinker({i}_dsa_7)' in a.byname for i in p])
    eta=.90*can.astype(float);s=a.meta['util_intensity'];e=1.-eta*(1.-s)
    benefit=bio*(e[j]*2.6604+eta[j]*(1.-s)*3.223836)+(~bio)*((e[j]-s*eta[j])*1.3302)
    em=np.zeros(cols+na)
    em[v]=e*gross;em[cols:]=-benefit
    cov=sp.bmat([[m.A,None],[None,U],[L,O],[active,sp.eye(na)]],format='csc')
    m.A=sp.vstack([cov,sp.csc_matrix(em.reshape(1,-1))],format='csc')
    m.lo=np.r_[m.lo,np.full(len(Q)+n+na+1,-np.inf)]
    m.up=np.r_[m.up,Q,np.zeros(n+na),a.meta['terminal']]
    m.l=np.r_[m.l,np.zeros(na)];m.u=np.r_[m.u,Q[c]]
    m.int=np.r_[m.int,np.zeros(na,bool)]
    # Search scaling only. Purpose is to locate a feasible trajectory, whose costs will be re-solved.
    slope={'thermal':2000.,'reserve':12000.,'floor':0.}[strategy]
    m.c=np.r_[m.c,np.zeros(na)]+slope*em
    print('guided portfolio',strategy,'term',n,na,flush=True)
