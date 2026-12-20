"""Direct late staged investment experiment using the same physical network writer.
All y,r strictly after the stated date are free, as are dispatch and all mitigation
investments in all periods. No future arc is deleted. An early arc is removed only
when its recipient is already committed to closure in that same period."""
from ledger import *
from dispatch import pathof
import fcntl,psutil
from src_v5.model.af_matching import MatchingModel,Network
def build(tag,name,src,d,through):
    through=int(through)
    assert tag=='B' and 1<=through<7
    a=Core(tag);assert a.net
    x=pathof(a,src);lk=a.locked(x,through)
    lock={a.names[j]:round(x[j]) for j in a.lockid if rowid(a.names[j])[1]<=through}
    temp=d/'base.mps';cnt=0
    with gzip.open(F/tag/'core.mps.gz','rb') as f,temp.open('wb') as out:
        for r in f:
            if r.startswith((b' BV BOUND y(',b' BV BOUND r(')):
                n=r.split()[2].decode()
                if n in lock:
                    r=f' FX BOUND {n} {lock[n]}\n'.encode();cnt+=1
            out.write(r)
    assert cnt==len(lock)
    nets=[];starts=[];keys=[];off=0
    for g in blocks(a):
        j=open_mask(a,g);keys.append(g.offset+j)
        if g.t>through:assert len(j)==len(g.cell)
        nets.append(Network((g.p,g.fuel,g.t),g.kilns,None,g.capacity,g.cell[j],g.kiln[j],g.km[j],off))
        starts.append(g.pos);off+=len(j)
    idx=np.concatenate(keys)
    MatchingModel._write_network(SimpleNamespace(cell_networks=nets),temp,d/'exact.mps',starts)
    temp.unlink()
    assert len(idx)==off
    label=dict(matrix=tag,core_sha=a.sha,network=sha(a.net),kind='exact',source=src,**lk)
    return label,idx,packed_hash(idx),len(a.c)
def gp_mip(tag,src,warm,name,sec,gap,choice,through):
    import gurobipy as gp
    tic=time.monotonic()
    d=R/name;d.mkdir()
    through=int(through)
    scope,idx,flat,n=build(tag,name,src,d,through)
    f=d/'exact.mps';gc.collect()
    initial=None
    a=Core(tag)
    names=a.names
    if warm!='cold':
        assert identifier(warm)==tag
        x,v=readpoint(a,warm);lk=a.locked(x,through)
        assert lk['path_sha']==scope['path_sha'] and max(verify(a,x,v,True)[0].values())<=1.e-6
        initial=dot(a.c,x);y=np.r_[x,v[idx]];del x,v
    del a;gc.collect()
    meta=dict(label=name,solver='Gurobi',version='.'.join(map(str,gp.gurobi.version())),domain=scope,
              warm_source=warm,warm_obj=initial,start_vectors=int(initial is not None),ismip=True,
              driver_sha=sha(__file__),problem_sha=sha(f),routing_index=flat,started_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()))
    with gp.Env(empty=True) as env:
        env.setParam('OutputFlag',0);env.start()
        m=gp.read(str(f),env=env)
        assert m.NumVars==n+len(idx) and m.ObjCon==0 and m.ModelSense==1
        stored=m.getAttr('VarName')
        assert names==stored[:n] and stored[n]=='routes_x(0)' and stored[-1]==f'routes_x({len(idx)-1})'
        del stored,names
        if initial is not None:m.setAttr('Start',m.getVars(),y.tolist());del y
        gc.collect()
        params=dict(TimeLimit=float(sec),Threads=2,MIPGap=float(gap),SoftMemLimit=6.6,Method=2,BarOrder=0,NodeMethod=1,
                    Heuristics=.18,MIPFocus=1,IntFeasTol=1.e-7,FeasibilityTol=1.e-7,NodefileStart=.25,DisplayInterval=15,Seed=int(choice))
        for k,u in params.items():m.setParam(k,u)
        m.setParam('NodefileDir',str(d));m.setParam('LogFile',str(d/'solver.log'));m.setParam('LogToConsole',0);m.setParam('OutputFlag',1)
        meta.update(cols=m.NumVars,rows=m.NumConstrs,binaries=m.NumBinVars,coefficients=m.NumNZs,params=params,setup_s=time.monotonic()-tic)
        dump(d/'run.json',meta)
        log=(d/'progress.csv').open('w',buffering=1);w=csv.writer(log)
        w.writerow(['seconds','event','nodes','upper','lower','peak_GB','available_GB'])
        C=gp.GRB.Callback;proc=psutil.Process();last=-20;first=None;accepted=None;interrupt=None
        start_sw=psutil.swap_memory().used
        def cb(m,where):
            nonlocal last,first,accepted,interrupt
            get=m.cbGet
            if where==C.MESSAGE:
                notice=get(C.MSG_STRING)
                if 'Loaded user MIP start' in notice:accepted=get(C.RUNTIME)
            if where not in (C.MIPSOL,C.MIP,C.BARRIER,C.PRESOLVE,C.SIMPLEX):return
            s=get(C.RUNTIME);sol=where==C.MIPSOL
            if not sol and s-last<8:return
            if sol and first is None:first=s
            room=psutil.virtual_memory().available/1.e9
            if where in (C.MIP,C.MIPSOL):
                w.writerow([s,'MIPSOL' if sol else 'MIP',get(C.MIPSOL_NODCNT if sol else C.MIP_NODCNT),
                    finite(get(C.MIPSOL_OBJ if sol else C.MIP_OBJBST)),finite(get(C.MIPSOL_OBJBND if sol else C.MIP_OBJBND)),rss(),room])
            else:w.writerow([s,'initialization','','','',rss(),room])
            last=s
            if (d/'STOP').exists():interrupt='stop file';m.terminate()
            elif (room<.6 and psutil.swap_memory().used>start_sw+2.e9) or proc.memory_info().rss>9.5e9:
                interrupt='memory';m.terminate()
        st=time.monotonic();m.optimize(cb);log.close()
        meta.update(status=m.Status,seconds=m.Runtime,wall_s=time.monotonic()-st,nodes=m.NodeCount,solutions=m.SolCount,
                  mem_MB=m.MaxMemUsed*1000,rss_GB=rss(),candidate_s=first,warm_accepted_s=accepted,interruption=interrupt)
        if m.Status not in (3,4,5):meta.update(lb=finite(m.ObjBound))
        z=None
        if m.SolCount:
            meta.update(ub=m.ObjVal,gap=m.MIPGap)
            z=np.asarray(m.getAttr('X'))
        m.dispose()
    if z is not None:
        a=Core(tag);x,v=lift(a,z,idx)
        assert a.locked(x,through)['path_sha']==scope['path_sha']
        assert abs(dot(x,a.c)-meta['ub'])<.01
        q=save(a,d,x,v,**scope)
        if not q['pass_check']:np.savez_compressed(d/'rejected.npz',x=x,arc=v)
        meta.update(check=q['residuals'])
    dump(d/'summary.json',meta)
    print(name,'status',meta['status'],'t',meta['seconds'],'LB',meta.get('lb'),'UB',meta.get('ub'),'gap',meta.get('gap'),flush=True)
    with open(f,'rb') as r,gzip.open(d/'exact.mps.gz','wb',compresslevel=2) as compressed:shutil.copyfileobj(r,compressed,2**20)
    if sha(d/'exact.mps.gz',True)==meta['problem_sha']:f.unlink()
if __name__=='__main__':
    with (W/'work/mac_root.lock').open('a') as guard:
        fcntl.flock(guard,fcntl.LOCK_EX)
        gp_mip(*sys.argv[1:])
