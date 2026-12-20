"""Read only paired host certificates. The original LP and safely bounded physical
image are separately reported. Native objective values never enter an economic interval."""
from engine import *
from functools import lru_cache
def target(name):return W/'cert'/'physical_bounds'/(name+'.json')
@lru_cache(None)
def read_qualified(name):
    f=target(name);d=js(f);origin=R/('box_'+name)/'bound.json';base=R/name
    rec=js(base/'summary.json');audit=js(W/'cert'/('bounds_'+name+'.json'))
    assert sha(origin)==d['cloud'] and d['source_record']==sha(base/'summary.json')
    peer=js(origin)
    assert rec['pi_sha']==d['pi']==peer['pi']==sha(base/'pi.npy')
    assert d['pi']==audit['source_pi_sha'] and rec['status']==1 and not rec['ismip']
    assert d['primary_model']==rec['problem_sha']==peer['before']==peer['primary_model']
    assert d['limits']==peer['limits'] and d['example']==peer['example'] and d['subject']==rec['domain']['kind']
    assert d['limits']['reduced']>=0 and d['limits']['after_excess']<=rec['cols']
    policy=d['subject']=='policy_set'
    assert d['case']==rec['domain']['physical' if policy else 'matrix']
    assert audit['model_mac' if policy else 'local_matrix']==d['before']
    answer={}
    for x,y in zip(d['profiles'],peer['profiles'],strict=True):
        for v in [x,y]:assert v['lower']==math.floor(v['cert'])-1000. and v['lower']<v['cutoff']
        assert abs(x['cert']-y['cert'])<3. and x['bp']==y['bp'] and x['adopted']==min(x['lower'],y['lower'])
        assert x['bp'] not in answer
        answer[x['bp']]=x['adopted']
    assert set(answer)==({0,5,10,15,20,25,50} if policy else {-1})
    assert answer[10 if policy else -1]<=rec['ub']+500.
    return answer
def final(name,value,bp=-1):
    if not target(name).exists():return value
    return max(value,read_qualified(name)[bp])
def report(folder):
    from ledger import output
    rows=[]
    for f in sorted((W/'cert'/'physical_bounds').glob('*.json')):
        x=js(f);key=x['name'];q=js(W/'cert'/('bounds_'+key+'.json'));s=js(R/key/'summary.json')
        if 'checked' in q:ref={z['tolerance']:z['adopted'] for z in q['checked']}
        else:ref={-1:q['adopted']}
        vals=read_qualified(key)
        for bp,v in vals.items():
            raw=ref[bp];observed=bp in (-1,10)
            rows.append(dict(job=key,matrix=x['case'],method=x['subject'],basis_points=bp if bp>=0 else None,
                 reported_LP=s['ub']/1.e5 if observed else None,first_checked_lower=raw/1.e5,physical_lower=v/1.e5,
                 adopted=max(raw,v)/1.e5,improvement=max(0.,v-raw)/1.e5,finite_columns=x['limits']['reduced'],
                 original_sha=x['primary_model'],dual=x['pi'],cloud_receipt=x['cloud'],mac_receipt=sha(f),
                 example=x['limits']['checked'],physical_example_sha=x['example']))
    if rows:output(rows,folder,'physical_bound_audit')
    print('confirmed physical bounds',len(rows),'models',len(set(z['job'] for z in rows)))
if __name__=='__main__':report(Path(sys.argv[1]))
