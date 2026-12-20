"""Line-by-line proof of the two monetary models used for fixed-roster
credit comparisons. Nothing is written into any model or input file."""
from engine import *
from itertools import zip_longest
def stream(tag,enabled,info):
    src=F/tag/'core.mps.gz'
    eqs=set();lines=set();typed=set();support=hashlib.sha256();filtered=hashlib.sha256()
    count=0
    with gzip.open(src,'rb') as f:
        for row in f:
            count+=1
            if b'BOUND co2_net(' in row:
                values=row.split();k=values[2].decode()
                assert values[0]==(b'FR' if enabled else b'LO') and values[1]==b'BOUND'
                assert values[3:]==([] if enabled else [b'0'])
                assert k not in lines;lines.add(k);continue
            if b'treated_bio(' in row and b'_dsa_' in row and row.lstrip().startswith(b'treated_bio('):
                col,name,amt=row.split()
                if col.startswith(b'treated_bio('):
                    i,s,t=col.decode().split('(')[1].rstrip(')').split('_')
                    assert s=='dsa'
                    if name==b'total_cost':typed.add((i,t))
                    if name.startswith(b'c_e_net_emission('):
                        assert enabled and name.decode()==f'c_e_net_emission({i}_{t})_'
                        assert (i,t) not in eqs and abs(float(amt)-.9*3.223836)<1.e-12
                        eqs.add((i,t));continue
            if b'co2_net(' in row or b'treated_' in row:
                support.update(row)
            filtered.update(row)
            yield row
    assert len(lines)==1545*8 and len(typed)>0
    assert eqs==typed if enabled else not eqs
    info.update(lines=count,co2_net_bounds=len(lines),eligible=len(typed),credited_entries=len(eqs),net_bounds='free' if enabled else 'nonnegative',
              treated_columns=hashlib.sha256(json.dumps(sorted(typed)).encode()).hexdigest(),normalized=filtered.hexdigest(),
              common_stream=support.hexdigest(),raw=sha(src,True))
def main():
    a=js(F/'s1_ordered/meta.json');b=js(F/'no_credit_joint/meta.json');link=js(W/'cert/network_identity.json')
    assert link['verified'] and link['matrix']==a['core_sha']==js(B/'proof.json')['core']
    assert a['net_sha']==b['net_sha']==link['current'] and a['credit'] and not b['credit']
    assert all(a[k]==b[k] for k in ('terminal','budget','fleet','years','periods','mixture','theta','ordered_exit','calendar','clinker_ratio','cement_demand_Mt'))
    on={};off={};n=0
    for x,y in zip_longest(stream('B',True,on),stream('no_credit_joint',False,off)):
        assert x==y,(n,x,y)
        n+=1
    assert on['raw']==a['core_sha'] and off['raw']==b['core_sha']
    assert all(on[t]==off[t] for t in ['normalized','common_stream','eligible','co2_net_bounds','treated_columns'])
    assert on['lines']==off['lines']+on['credited_entries'] and n==off['lines']-off['co2_net_bounds']
    dst=W/'cert/credit_isolation.json'
    record=dict(passed=True,matched_rows=n,registered_transport=link['digest'],enabled=on,disabled=off,program=sha(__file__))
    if dst.exists():assert js(dst)==record
    else:dump(dst,record)
    print('on/off credit',n,on['credited_entries'],on['co2_net_bounds'],on['normalized'],flush=True)
if __name__=='__main__':main()
