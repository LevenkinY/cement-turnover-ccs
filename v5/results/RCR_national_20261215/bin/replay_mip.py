"""Second assembly of eligible MIP lower-bound domains.
Check numerical domains independently of the primal ledger. No bound from a repair or a local
neighbourhood is admitted. For the priced outer model the sole cross-CPU allowance is the
recorded reduction of Q dot lambda in its final block rows; the replaced digest must match."""
from dualcheck import *
from priced_flow import tangents
from mixed_hull import extend_mix
from types import SimpleNamespace
import traceback,fcntl
area=W/'cert'/'mip_domains'
def billtag(name):return R/('rhsPriced_'+name)
def emit(name):
    d=R/name
    price=d/'multipliers.npz'
    s=js(d/'summary.json')
    if not (d/'envelope.json').exists() or (billtag(name)/'rhs.json').exists():return
    src=js(d/'envelope.json');assert src['support_sha']==sha(price)
    tag=s['domain']['matrix'];net=old/'routes.npz' if tag=='B' else F/tag/'net.npz'
    assert sha(net)==s['domain']['network']
    charge=[]
    with np.load(price) as basis,np.load(net) as f:
        for j in range(420):
            q=basis[f'{j}_0'];cap=f[f'D{j}_capacity']
            assert len(cap)==len(q) and min(q,default=0.)>=0.
            charge.append(float(cap@q)*(1.+2.e-12)+1.e-8)
    root=billtag(name);root.mkdir(exist_ok=True)
    dump(root/'rhs.json',dict(name=name,network=sha(net),price=sha(price),rhs=charge,problem=s['problem_sha']))
    print(name,'support',len(charge),flush=True)
def projected(name,a,x,d,s):
    p=R/name;z=s['domain']
    price=p/'multipliers.npz';envelope=js(p/'envelope.json')
    assert sha(price)==envelope['support_sha'] and z['network']==sha(a.net)
    seed=z['source'];xt,arc=unpack(a,seed)
    assert max(verify(a,xt,arc,True)[0].values())<=1.e-6
    assert a.locked(xt)['path_sha']==z['path_sha']
    with np.load(price) as f:
        dual={j:tuple(f[f'{j}_{i}'] for i in [0,1]) for j in range(420)}
    meta=billtag(name)/'rhs.json'
    notes=[]
    for g in blocks(a):
        if not len(open_mask(a,g)):continue
        notes.append(g.j)
        if dual[g.j][0].max(initial=0.)>1.e-5:notes.append(None)
    m,_,_=unify(a,'lower')
    tangents(a,m,xt,dual,int(z.get('profile',0)))
    end=len(m.lo)
    if int(z.get('profile',0))>=2:extend_mix(a,m,level=2 if int(z['profile'])>=3 else 1)
    assert s['lb']==envelope['lower'] and s['problem_sha']==envelope['matrix']
    if digest_problem(m)!=s['problem_sha']:
        q=js(meta)
        assert q['price']==sha(price) and q['network']==z['network'] and q['problem']==s['problem_sha']
        target=np.array([q['rhs'][i] if i is not None else 1.e-8 for i in notes])
        own=m.up[end-len(notes):end];diff=abs(own-target)
        mx=diff.max(initial=0.);rel=(diff/(1.+abs(target))).max(initial=0.)
        assert mx<1.e-7 and rel<1.e-12,(mx,rel)
        d.update(haul_difference=int(sum(diff>0.)),abs_error=mx,rel_error=rel,comparison_sha=sha(meta))
        own[:]=target
    return m
def verify_one(name):
    area.mkdir(exist_ok=True,parents=True)
    p=R/name;f=p/'summary.json';s=js(f);z=s['domain'];dest=area/(name+'.json')
    if 'kind' not in z and z.get('mode') in ('exact','lower'):
        z=dict(z,kind=z['mode'])
    if dest.exists():
        item=js(dest);assert item['passed'] and item['record']==sha(f)
        return
    tag=z['matrix'];a=Core(tag)
    assert z['core_sha']==a.sha and z['kind'] in ('exact','lower','priced_projection','strengthened_planner')
    assert s['ismip'] and (s['status'] in ([1,8] if s['solver']=='COPT' else [2,8,9,17]))
    rec=dict(job=name,matrix=tag,record=sha(f),core=a.sha,network=sha(a.net) if a.net else None,
             bound=s.get('lb'),kind=z['kind'],solver=s['solver'],fixed=z['lock'],path=z.get('path_sha'))
    x=None
    if z['lock']:
        if (p/'solution.npz').exists() and (p/'audit.json').exists():
            assert sha(p/'solution.npz')==js(p/'audit.json')['solution_sha']
            x=np.load(p/'solution.npz')['x']
        else:x=pathof(a,z.get('lock_source',z.get('source','A')))
        check=a.locked(x,z['through'])
        assert all(z[k]==v for k,v in check.items()),(name,check,z)
    if s['solver']=='Gurobi':
        if z['lock']:
            assert z['kind']=='exact' and 1<=z['through']<=7 and z['network']==sha(a.net)
            orig=p/'exact.mps.gz'
            assert sha(orig,True)==s['problem_sha']
            # Rebuild the active-only MPS with y and r fixed, retaining every eligible cell.
            import tempfile
            from checkreal import build as original
            with tempfile.TemporaryDirectory(dir=W/'work') as d:
                if z['through']==7:scope,kept,px,n=original(tag,name,z['source'],Path(d))
                else:
                    from checkstage import build as stage
                    scope,kept,px,n=stage(tag,name,z['source'],Path(d),z['through'])
                assert scope==z and px==s['routing_index'] and n+len(kept)==s['cols']
                assert sha(Path(d)/'exact.mps')==s['problem_sha']
            rec.update(case='re-emitted exact physical MPS',rebuilt=s['problem_sha'])
        else:
            assert not a.net and not z['lock'] and z['kind']=='exact'
            assert (len(a.c),len(a.lo),a.A.nnz,int(a.int.sum()))==(s['cols'],s['rows'],s['coefficients'],s['binaries'])
            rec.update(case='native planner MPS',rebuilt=a.sha)
    elif s['solver']=='COPT':
        if z['kind']=='strengthened_planner':
            from plan_tight import model
            assert not z['lock'] and not a.net
            base,m,w,domain=model(tag,z['seed'])
            assert z==domain and base.sha==a.sha and np.array_equal(a.c,m.c)
            assert np.array_equal(a.int,m.int) and np.array_equal(a.l,m.l) and np.array_equal(a.u,m.u)
            assert not (m.A[:len(a.lo)]-a.A).nnz
        elif z['kind']=='priced_projection':
            m=projected(name,a,x,rec,s)
        elif a.net:
            m,_,_=unify(a,z['kind'])
        else:
            m=a;assert z['kind']=='exact'
        reconstructed=digest_problem(m)
        if reconstructed!=s['problem_sha'] and z['lock'] and z.get('source') and z['kind']=='exact':
            # Some optimizer outputs replace a locked -0.0 by +0.0. Reconstruct
            # the original signs from the *input* lock vector, never by guessing.
            source=pathof(a,z['source'])
            pos=np.asarray([k for k in a.lockid if rowid(a.names[k])[1]<=z['through']])
            orig=np.rint(source[pos]);out=np.rint(x[pos])
            assert len(pos)==z['lock'] and np.array_equal(orig,out)
            assert abs(source[pos]-orig).max()<1.e-6
            assert np.array_equal(m.l[pos],out) and np.array_equal(m.u[pos],out)
            signed=(np.signbit(orig)!=np.signbit(out))
            assert signed.any() and (orig[signed]==0.).all() and (out[signed]==0.).all()
            rec.update(lock_source=z['source'],signed_zeros=int(signed.sum()),from_result=reconstructed,
                       input_zero_indices=packed_hash(pos[signed]))
            m.l[pos]=orig;m.u[pos]=orig
            reconstructed=digest_problem(m)
            print('input zero check',name,rec['signed_zeros'],flush=True)
        assert reconstructed==s['problem_sha'],(name,reconstructed,s['problem_sha'])
        assert (len(m.c),len(m.lo),m.A.nnz,int(m.int.sum()))==(s['cols'],s['rows'],s['coefficients'],s['binaries'])
        rec.update(case='all arrays',rebuilt=reconstructed)
    else:raise ValueError(s['solver'])
    dump(dest,dict(**rec,passed=True,checker=sha(__file__)))
    print('verified',name,rec['case'],rec.get('abs_error',0.),flush=True)
def relevant():
    from runledger import eligibility
    good=[]
    for f in sorted(R.glob('*/summary.json')):
        k=f.parent.name;q=js(f)
        if not q.get('ismip') or not q.get('domain'):continue
        label,lb=eligibility(k,q)
        if lb is not None:good.append(k)
    return good
def many(mode,keys):
    if not keys:
        if mode=='emit':keys=[f.parent.name for f in sorted(R.glob('*/envelope.json')) if (f.parent/'multipliers.npz').exists()]
        else:keys=relevant()
    errors=[]
    for name in keys:
        if (W/'PAUSE_MIP_REPLAY').exists():break
        try:
            if mode=='emit':emit(name)
            elif mode=='check':
                with (W/'work/mac_audit.lock').open('a') as handle:
                    fcntl.flock(handle,fcntl.LOCK_EX)
                    verify_one(name)
            else:raise ValueError(mode)
        except Exception:
            traceback.print_exc();errors.append(name)
        gc.collect()
    print('considered',len(keys),'errors',errors,flush=True)
    if errors:raise SystemExit(1)
if __name__=='__main__':many(sys.argv[1],sys.argv[2:])
