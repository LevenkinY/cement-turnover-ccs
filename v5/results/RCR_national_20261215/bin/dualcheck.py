"""Independent certificate replay from archived MPS, network, and COPT multipliers.
For the strengthened central models also map primal flows into the relaxation.
Run with rounding-safe work/round_down.so freshly compiled on this host."""
from separation import *
from dispatch import pathof
def reconstruct(r,src):
    s=r['domain'];tag=s['matrix']
    if s.get('mix_gate_v1'):
        from policy_free_bound import strengthened
        a,m,scope=strengthened(s['excess_at'])
        assert scope==s
    elif s.get('full_kernel_fixed'):
        from early_refine import locked_stage
        a,m,scope=locked_stage(s['lock_source'],[t['source'] for t in s['grouped_supports']])
        assert s==scope
    elif s.get('grouped_supports'):
        from source_prices import construct
        a,m,scope=construct([p['source'] for p in s['grouped_supports']])
        assert s==scope
    elif s.get('mix_mode'):
        from mixed_bound import prepare_tight
        a,m,scope=prepare_tight()
        assert s==scope
    elif s.get('excess'):
        a,m,scope=build(s['excess_at'],s['excess_mode'])
        assert scope==s
    elif s.get('disaggregation'):
        a=Core(tag)
        if s['lock']:
            lk=a.locked(pathof(a,s['lock_source']),s['through'])
            assert all(lk[k]==s[k] for k in lk)
        m,_,_=unify(a,'lower',int(s['width']),disaggregate=True)
        strengthen(a,m)
        assert s['net_sha']==sha(a.net) and s['core_sha']==a.sha
    else:
        lock=load_lock(tag,src) if s.get('lock') else None
        a,m,scope=prepare(tag,s['kind'],s['width'],lock,s.get('through',7),s['extra'])
        assert scope==s
    m.int=np.zeros(len(m.c),bool)
    return a,m
def embed(a,m,s,name):
    x,v=unpack(a,name)
    assert max(verify(a,x,v,True)[0].values())<=1.e-6
    if not a.net:z=x
    else:
        flows=[];excess=[]
        for g in blocks(a):
            j=open_mask(a,g)
            if not len(j):continue
            c,k,cap,km,back=group(g,j,int(s.get('width',0)))
            val=v[g.offset+j]
            f=np.bincount(back,weights=val,minlength=len(km))
            flows.append(f)
            if s.get('excess'):
                diff=g.km[j]-km[back]
                quality=np.bincount(back,weights=g.capacity[g.cell[j]]*diff)
                mode=s['excess_mode'];h=a.byname[f'af_haul({g.j})']
                assert mode in ('q','plus','mid')
                keep=quality*a.c[h]>{'q':.12,'plus':1.e-6,'mid':.5}[mode]
                excess.append(np.bincount(back,weights=val*diff)[keep])
        z=np.concatenate([x]+flows+excess)
    assert len(z)==len(m.c)
    c=m.check(z);obj=dot(m.c,z)
    assert abs(obj-dot(a.c,x))<1.e-3 and max(c.values())<2.e-5
    return dict(solution=name,errors=c,obj=obj)
def test(key,src='A',mapped=()):
    out=R/key
    r=js(out/'summary.json');q=js(out/'certificate.json');s=r['domain']
    assert r['status']==1 and not r['ismip'] and s==q['domain'] and s['kind']=='lower'
    assert sha(out/'pi.npy')==r['pi_sha']==q['pi_sha']
    a,m=reconstruct(r,src);actual=digest_problem(m)
    if actual!=r['problem_sha']:
        print('different machine coefficient hash',actual,r['problem_sha'],flush=True)
    assert q['model']==r['problem_sha']
    lim=circulation(a,m)
    assert lim==q.get('cycle_free')
    cap=q['cutoff']
    assert cap==5.e9 or (s.get('mix_mode')=='bit_and_minimum_v1' and cap==1.61e9)
    cert=evaluate(m,np.load(out/'pi.npy'),threshold=cap)
    mapped=[embed(a,m,s,job) for job in mapped]
    assert abs(cert['lower']-q['lower'])<=3. and abs(cert['cert']-q['cert'])<2.
    rec=dict(solver_matrix=r['problem_sha'],local_matrix=actual,source=key,source_pi_sha=r['pi_sha'],
        domain=s,host=sys.platform,**cert,cloud_lower=q['lower'],adopted=min(q['lower'],cert['lower']),mapped=mapped)
    dest=W/'cert'/('bounds_'+key+'.json')
    if dest.exists():
        old=js(dest)
        assert old['adopted']==rec['adopted'] and old['domain']==s and old['source_pi_sha']==rec['source_pi_sha']
        if len(rec['mapped'])>len(old['mapped']):dump(W/'cert'/('bounds_'+key+'_more.json'),rec)
    else:dump(dest,rec)
    print(key,'PASSED',rec['adopted'],len(mapped),'same hash',actual==r['problem_sha'],flush=True)
if __name__=='__main__':
    for z in sys.argv[1:]:
        arg=z.split(':')
        test(arg[0],arg[1] if len(arg)>1 else 'A',arg[2:])
        gc.collect()
