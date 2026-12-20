"""Freeze an exact reference at full original precision. Never import a restricted lower bound."""
from recourse import *
def extract(tag,lp,ids,dest=None,scope='free',cut=7):
    d=R/(dest or tag)
    assert not d.exists()
    a=Core(tag);q=js(R/lp/'certificate.json')
    assert q['domain']['matrix']==tag and q['domain']['core_sha']==a.sha and q['domain']['lock']==0
    assert abs(q['lower']-(math.floor(q['cert'])-1000))<1e-5
    candidates={}
    for key in ids:
        f=R/key/'audit.json'
        if not f.exists():continue
        row=js(f)
        if not row['pass_check']:continue
        assert row['matrix']==tag and row['core_sha']==a.sha and row['net_sha']==sha(a.net) and sha(f.parent/'solution.npz')==row['solution_sha']
        x,v=unpack(a,key)
        err,_=verify(a,x,v)
        assert max(err.values())<=1e-6 and abs(a.c@x-row['obj'])<.01
        candidates[key]=row['obj']
    assert candidates,ids
    key=min(candidates,key=candidates.get);x,v=unpack(a,key)
    d.mkdir()
    try:
        new,arc,rows=reroute(a,x,v)
        with (d/'route.csv').open('w') as f:
            w=csv.writer(f);w.writerow('block province fuel t ktce previous_haul actual_haul max_error dual_gap'.split());w.writerows(rows)
        if dot(a.c,new)<=candidates[key]+.01 and max(verify(a,new,arc,True)[0].values())<=1e-6:x,v=new,arc
    except (ValueError,AssertionError) as e:
        (d/'reroute_error.txt').write_text(str(e)+'\nOriginal vector retained and reverified.\n')
    r=save(a,d,x,v,source=key,candidates=candidates,kind='verified_free_incumbent',lock=0,matrix=tag,lower=q['lower'],lower_source=lp)
    assert r['pass_check'] and r['obj']>q['lower']>0.
    ct=price(a,d,x,v)
    pack=dict(tag=tag,chosen=key,scope='original free S1',upper=r['obj'],lower=q['lower'],gap=1-q['lower']/r['obj'],sources=ids,bound=lp,core=a.sha,network=r['net_sha'],solution=r['solution_sha'],contract=sha(d/'contract.json'))
    print(pack,flush=True)
    dump(d/'reference.json',pack)
if __name__=='__main__':extract(sys.argv[1],sys.argv[2],sys.argv[3].split(','),sys.argv[4] if len(sys.argv)>4 else None)
