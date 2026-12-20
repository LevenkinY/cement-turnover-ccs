"""Paired, capacity-neutral exchange of national operation and renewal schedules.
The four treatments are hypothetical whole-trajectory diagnostics. No load is transferred."""
from panel import *
SPEC=W/'docs/whole_trajectory_exchange.md'
OLD=W/'checkpoints/h'
EVIDENCE=W/'design_checks'/'exchanges'
def samples(folder=OLD):
    exposure=pd.read_csv(folder/'eligible_exposure.csv')
    d=exposure.query('year==2030').set_index('plant_id')
    g=pd.read_csv(folder/'first_exit_rows.csv')
    for label,name,n,amount in [('BAage','age',13,17.422),('BA','node',36,47.399)]:
        q=g[g.label==label].sort_values(['year','province','real_id','pool_id']).copy()
        x=d.loc[q.real_id];y=d.loc[q.pool_id]
        assert (x.province.values==y.province.values).all() and (x.capacity.values==y.capacity.values).all()
        assert (x.documented_by>2060).all() and (y.documented_by>2060).all()
        assert q.overlap_previous.all() and (abs(q.vintage_real-q.vintage_pool)<=(0 if label=='BAage' else 5)).all()
        same=lambda e:np.searchsorted(YEARS[1:],e,side='right')
        q=q[same(x.expiry.values)==same(y.expiry.values)].copy()
        assert len(q)==n and len(set(q.real_id)|set(q.pool_id))==2*n
        assert abs(q.rated_tpd.sum()*.00031-amount)<1.e-6
        q.insert(0,'group',name)
        yield name,q[['group','year','province','real_id','pool_id','rated_tpd','vintage_real','vintage_pool','can_renew']]
def stamp(group,owner):return 'swap'+group.capitalize()+owner
def swapped(a,orig,owner,group,q):
    x=np.zeros(len(a.c));x[a.lockid]=np.rint(orig[a.lockid])
    assert lockkey(a,x)['path_sha']==pathr(owner)
    source=x.copy()
    for row in q.itertuples():
        left,right=row.real_id,row.pool_id
        for n in ('y','r'):
            for t,yr in enumerate(YEARS):
                k=f'{n}({left}_{t})';j=f'{n}({right}_{t})'
                if (k not in a.byname) or (j not in a.byname):
                    assert n=='y' and t==0 and k not in a.byname and j not in a.byname
                    continue
                u,v=a.byname[k],a.byname[j]
                if yr<row.year:assert x[u]==x[v],(owner,n,yr,left,right)
                if yr==row.year and n=='y':
                    assert x[u]==int(owner=='B') and x[v]==1-x[u]
                if t>0:x[u],x[v]=x[v],x[u]
    signature=lockkey(a,x)
    changed=[a.names[j] for j in a.lockid if x[j]!=source[j]]
    assert 0<len(changed) and signature['path_sha']!=pathr(owner)
    assert np.all(x[a.lockid]<=a.u[a.lockid]) and np.all(x[a.lockid]>=a.l[a.lockid])
    # Every original pure-portfolio row must be preserved, including bans and renewal windows.
    mask=np.ones(len(a.c),bool);mask[a.lockid]=False
    rows=np.flatnonzero(a.A[:,mask].getnnz(axis=1)==0)
    vals=a.A[rows]@x
    err=float(max((vals-a.up[rows]).max(),(a.lo[rows]-vals).max(),0.))
    assert err<=1.e-6
    fleet=pd.read_csv(F0/'fleet.csv').set_index('plant_id')
    changes=[]
    for t,yr in enumerate(YEARS[1:],1):
        for n in ['y','r']:
            cols=np.array([a.byname[f'{n}({i}_{t})'] for i in fleet.index])
            delta=x[cols]-source[cols]
            assert not delta.sum()
            assert (pd.Series(delta,index=fleet.index).groupby(fleet.province).sum()==0.).all()
            assert (fleet.cap_ktpa*delta).groupby(fleet.province).sum().abs().max()<1.e-6
            changes.append(dict(group=group,source=owner,year=yr,indicator=n,symmetric_count=int(abs(delta).sum()),
                  one_sided_Mtpa=float(fleet.cap_ktpa@abs(delta)/2000.),source_Mtpa=float(fleet.cap_ktpa@source[cols]/1000.),
                  after_Mtpa=float(fleet.cap_ktpa@x[cols]/1000.),provincial_net_zero=True))
    rec=dict(**signature,pairs=len(q),source=owner,source_y_r=pathr(owner),selection=group,changed=len(changed),
             input=sha(OLD/'first_exit_rows.csv'),core_sha=a.sha,exposure=sha(OLD/'eligible_exposure.csv'),spec=sha(SPEC),
             pure_asset_rows=len(rows),error=err)
    return x,rec,changes
def issue():
    a=Core('B');allpairs=[];changes=[];receipts=[]
    EVIDENCE.mkdir(exist_ok=True)
    for group,pairs in samples():
        allpairs.append(pairs)
        for owner in ('B','A'):
            k=stamp(group,owner);d=R/k
            initial,_=readpoint(a,owner)
            value,rec,diff=swapped(a,initial,owner,group,pairs)
            changes+=diff
            if not d.exists():
                d.mkdir()
                np.savez_compressed(d/'assets.npz',x=value)
                dump(d/'run.json',dict(domain=dict(tag='B',kind='diagnostic_exchange',source=owner)))
            assert np.array_equal(np.load(d/'assets.npz')['x'],value)
            rec.update(sha=sha(d/'assets.npz'))
            if (d/'asset.json').exists():assert js(d/'asset.json')==rec
            else:dump(d/'asset.json',rec)
            receipts.append(dict(label=k,**rec))
            print(k,rec['changed'],rec['path_sha'][:14],rec['error'])
    output(pd.concat(allpairs),EVIDENCE,'exchange_selection')
    output(changes,EVIDENCE,'exchange_capacity')
    output(receipts,EVIDENCE,'exchange_receipts')
def analyse(folder,strict=False):
    evidence=Evidence(folder);raw=[];contrasts=[];status=[]
    for group,q in samples(folder):
        fixed=pd.read_csv(EVIDENCE/'exchange_selection.csv').query('group==@group')
        assert fixed.reset_index(drop=True).equals(q.reset_index(drop=True))
        for base in ('B','A'):
            key=stamp(group,base);s=js(R/key/'asset.json')
            assert s['sha']==sha(R/key/'assets.npz') and s['source_y_r']==pathr(base) and sha(SPEC)==s['spec']
            comparisons={}
            for label,domain in [('G','B'),('Y','check_Y'),('N','check_N')]:
                z=[]
                for mode,mask in [('before',pathr(base)),('after',s['path_sha'])]:
                    rows=evidence.points[(evidence.points.matrix==domain)&(evidence.points.path_sha==mask)]
                    if not len(rows):break
                    c=evidence.expense(domain,rows.iloc[0].job)
                    if not c or not evidence.conditional_run(domain,mask):break
                    d=total(c.hi);z.append((c,d))
                    raw.append(dict(group=group,base=base,domain=label,stage=mode,point=c.hi,lower_source=c.lo,
                         cost_L=c.L,cost_U=c.U,gap_pct=c.gap,path=c.path_sha,
                         **{k:d[k] for k in ('af_supply','af_bio','wst','credit','physical','q','capture_by2045')}))
                status.append(dict(group=group,base=base,domain=label,complete=len(z)==2))
                if len(z)!=2:continue
                (a,u),(b,v)=z
                close(u['q'],v['q'],1.e-5)
                comparisons[label]=(b.L-a.U,b.U-a.L,b.U-a.U)
                if label!='G':close([v['af_bio'],v['wst']],[u['af_bio'],u['wst']],1.e-5)
            if len(comparisons)!=3:continue
            for k in ['Y','N']:
                l1,h1,q1=comparisons['G'];l2,h2,q2=comparisons[k]
                lo=l1-h2;hi=h1-l2
                contrasts.append(dict(group=group,base=base,n=len(q),one_side_Mtpa=q.rated_tpd.sum()*.00031,planner=k,
                    dG_L=l1,dG_U=h1,dG_point=q1,dP_L=l2,dP_U=h2,dP_point=q2,difference_L=lo,difference_U=hi,
                    difference_point=q1-q2,sign='positive' if lo>0. else 'negative' if hi<0 else 'unresolved'))
    if strict:assert len(raw)==24 and len(contrasts)==8 and all(x['complete'] for x in status)
    output(status,folder,'exchange_status')
    if raw:output(raw,folder,'exchange_points')
    if contrasts:output(contrasts,folder,'exchange_intervals')
    print('matched treatments:',len(contrasts),'of 8')
if __name__=='__main__':
    if sys.argv[1]=='issue':issue()
    else:analyse(Path(sys.argv[1]),'strict' in sys.argv[2:])
