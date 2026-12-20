"""Redundant shipment/premixed-gas inequalities for the original national integer problem.
For every grouped origin g and receiver i split X_gi into treated and untreated parts.
A physical integer point admits Z_gi = alpha_i X_gi, where alpha_i is the shared treatment
fraction of that kiln. Bounds for the two parts are Q_g alpha_i and Q_g(y_i-alpha_i).
Only the associated convex relaxations are imposed. The asset path is not further restricted."""
from network import *
def extend_mix(a,m,start=None,level=2):
    base=len(m.c);n=int(a.meta.get('mixture',15));digits=n.bit_length()
    floor=float(a.meta.get('min_utilization',.3))
    with (F/a.tag/'fleet.csv').open() as f:cap={int(v['plant_id']):float(v['capacity'])*.31 for v in csv.DictReader(f)}
    lin=lambda i,t,b,k:f'{k}({i}_{t}_{b})'
    def coord(s):return a.byname[s]
    G=[];D=[];agg={};r0=[];r1=[];r2=[];r3=[]
    # Valid minimum thermal throughput for every selected bit and its complement.
    for j in a.lockid:
        name=a.names[j]
        if not name.startswith('y('):continue
        i,t=rowid(name)
        if t==0 or a.u[j]<.5 or lin(i,t,0,'mix_bit') not in a.byname:continue
        agg[i,t]=len(agg)
        for bit in range(digits):
            b=coord(lin(i,t,bit,'mix_bit'));q=coord(lin(i,t,bit,'mix_output'));u=coord(f'u({i}_{t})')
            r0.append([q,b,u,j,cap[i]])
            r1.append([agg[i,t],b,(1<<bit)/n])
        r2.append(j)
    q,b,u,site,c=np.array(r0).T;q,b,u,site=[z.astype(int) for z in (q,b,u,site)];marg=floor*c
    row=np.arange(len(b));i,col,data=np.array(r1).T
    P=sp.csr_matrix((data,(i.astype(int),col.astype(int))),shape=(len(agg),base))
    y=np.asarray(r2,int)
    def add(indices,values,n):
        return sp.csc_matrix((np.concatenate(values),(np.tile(np.arange(n),len(indices)),np.concatenate(indices))),shape=(n,base))
    positive=add([q,b],[-np.ones(len(b)),marg],len(b))
    complementary=add([q,b,u,site],[np.ones(len(b)),-marg,-c,marg],len(b))
    G.extend([positive,complementary]);D.extend([np.full(len(b),1.e-8)]*2)
    keys=[];off=len(a.c);pair_i=[];T=[];coef=[];idx=[];ki=[];num=0
    for g in blocks(a):
        keep=open_mask(a,g)
        if not len(keep):continue
        cells,k,amount,km,back=group(g,keep)
        ixs=np.full(len(g.kilns),-1)
        for pos,kid in enumerate(g.kilns):
            if (kid,g.t) not in agg:continue
            sk='bio' if g.fuel=='bio' else 'rdf'
            treated=[coord(label) for label in [f'treated_{sk}({kid}_{typ}_{g.t})' for typ in ['dsa','eor']] if label in a.byname]
            assert len(treated)>0
            ixs[pos]=num;pair_i.append(agg[kid,g.t])
            T.extend((num,cid) for cid in treated);num+=1
        selected=ixs[k]>=0
        idx.append(off+np.flatnonzero(selected));ki.append(ixs[k[selected]].astype(int));coef.append(amount[cells[selected]])
        off+=len(cells)
    assert off<=base
    ix=np.concatenate(idx);k=np.concatenate(ki);Q=np.concatenate(coef);count=len(ix);ix2=np.array(pair_i);r,c0=np.asarray(T,int).T
    TT=sp.csc_matrix((np.ones(len(r)),(r,c0)),shape=(num,base))
    ap=P[ix2];gate=y[ix2]
    if level==1:
        Lim=np.bincount(k,weights=Q,minlength=num)
        CI=sp.csc_matrix((Lim,(np.arange(num),gate)),shape=(num,base))
        raw=sp.csc_matrix((np.ones(count),(k,ix)),shape=(num,base))
        G.extend([TT-ap.multiply(Lim[:,None]),raw-TT+ap.multiply(Lim[:,None])-CI])
        D.extend([np.full(num,1.e-8)]*2)
        A=sp.vstack(G,format='csc')
        m.A=sp.vstack([m.A,A],format='csc')
        m.lo=np.r_[m.lo,np.full(A.shape[0],-np.inf)];m.up=np.r_[m.up,np.concatenate(D)]
        return start
    QF=ap[k].multiply(Q[:,None]);rr=np.arange(count)
    X=sp.csc_matrix((np.ones(count),(rr,ix)),shape=(count,base))
    Gate=sp.csc_matrix((Q,(rr,gate[k])),shape=(count,base))
    E=sp.eye(count,format='csc');bundle=sp.csc_matrix((np.ones(count),(k,rr)),shape=(num,count))
    left=sp.vstack([*G,-QF,X+QF-Gate,-X,TT,-TT],format='csc')
    right=sp.vstack([sp.csr_matrix((2*len(b),count)),E,-E,E,-bundle,bundle],format='csc')
    assert left.shape[0]==right.shape[0]
    m.A=sp.vstack([sp.hstack([m.A,sp.csr_matrix((len(m.lo),count))]),sp.hstack([left,right])],format='csc')
    m.lo=np.r_[m.lo,np.full(left.shape[0],-np.inf)]
    m.up=np.r_[m.up,np.concatenate(D),np.full(3*count,1.e-9),np.full(2*num,1.e-8)]
    m.c=np.r_[m.c,np.zeros(count)];m.l=np.r_[m.l,np.zeros(count)];m.u=np.r_[m.u,np.full(count,np.inf)]
    m.int=np.r_[m.int,np.zeros(count,bool)]
    print('mixture split',len(agg),count,2*num,m.A.shape,m.A.nnz,flush=True)
    if start is None:return
    mix=np.asarray(ap@start)[k]
    return np.r_[start,mix*start[ix]]
if __name__=='__main__':
    from priced_flow import run
    run(*sys.argv[1:])
