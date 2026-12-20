"""Admit one aggregate domain-wide proof, never a per-kiln solver objective."""
from engine import *
import shutil
JOB='siteTree2'
PARENT='LPsecondStandard'
LOCAL=W/'cert/site_trees'/JOB
CHECK=LOCAL/'verified.json'
EXP=W/'cert/price_examples'
def release(dest=None):
    raw=R/JOB;f=raw/'verified.json';a=js(f);b=js(CHECK)
    s=js(R/PARENT/'summary.json');q=js(W/'cert/coefficient_replay'/(PARENT+'.json'))
    test=js(EXP/'result.json')
    assert test['tests']==160 and test['enumerated']==20480 and test['all_passed']
    assert sha(EXP/'enumeration.csv')==test['samples'] and test['branches']>0
    for p,h in test['code'].items():assert sha(W/'bin'/p)==h
    assert all(v==test['code'][p] for p,v in a['code'].items()) and a['code']==b['code']
    assert b['source']==sha(f)
    assert q['verified'] and q['cloud']==s['problem_sha']==a['raw']['local_problem']
    assert q['mac']==b['raw']['local_problem']
    assert s['domain']['matrix']=='B' and not s['domain']['lock'] and s['status']==1 and not s['ismip']
    assert s['domain']['core_sha']==js(B/'proof.json')['core'] and s['domain']['net_sha']==sha(old/'routes.npz')
    assert s['pi_sha']==sha(R/PARENT/'pi.npy')
    assert a['source_table']==b['source_table']==sha(R/'siteTrial/screen.csv')
    for field in ('site_rows','site_columns','n_sites','source_hash','multipliers','cutoff','common_rows','common_columns'):
        assert a['raw'][field]==b['raw'][field]
    rows=[]
    for item,loc,platform in [(a,raw,'Linux'),(b,LOCAL,'Mac')]:
        p=item['raw'];check=p['original_check']
        assert p['source']==PARENT and p['multipliers']==s['pi_sha'] and p['source_hash']==s['problem_sha']
        assert p['n_sites']==1545 and p['cutoff']>check['obj']>=item['total']
        assert p['source_domain']==s['domain'] and item['common_constant']==p['constants'][8]
        assert check['solution']=='balancedClean' and abs(check['obj']-js(W/'cert/unpartitioned_balancedClean.json')['obj'])<.01
        assert item['log_hash']==sha(loc/'blocks.csv')
        with (loc/'blocks.csv').open() as src:z=list(csv.DictReader(src))
        assert len(z)==len({r['site'] for r in z})==1545
        assert sum(int(r['columns']) for r in z)+p['common_columns']==s['cols']
        assert sum(int(r['rows']) for r in z)+p['common_rows']==s['rows']
        assert sum(int(r['binary']) for r in z)==58888
        a1=a2=item['common_constant'];branches=0;attempted=0;nodes=0
        for r in z:
            start=float(r['floor_before']);after=float(r['floor_after'])
            assert start<=after
            if r['tree_hash']:
                assert sha(raw/(r['site']+'.npz'))==r['tree_hash']
                assert int(r['nodes'])==2*int(r['branches'])+1
                attempted+=1;branches+=int(r['branches']);nodes+=int(r['nodes'])
            else:assert not int(r['nodes']) and not int(r['branches']) and start==after
            a1=math.nextafter(a1+start,-math.inf)
            a2=math.nextafter(a2+after,-math.inf)
        assert (attempted,branches,nodes)==(item['attempted'],item['branches'],item['nodes'])
        assert abs(p['constants'][5]-a1)<2. and a1==item['baseline'] and a2==item['total']
        assert math.floor(a2)-1000==item['lower']
        rows.append(dict(host=platform,starting_LP=PARENT,matrix=p['local_problem'],proof=sha(loc/'verified.json'),
             priced_constant_kCNY=item['common_constant'],shared_rows=p['common_rows'],shared_cols=p['common_columns'],
             sites=p['n_sites'],sites_with_checks=attempted,branches=branches,nodes=nodes,leaves=attempted+branches,
             base_kCNY=a1,verified_sum_kCNY=a2,lower_kCNY=item['lower'],margin_kCNY=1000,
             seconds=item['elapsed'],network=s['domain']['net_sha'],core=s['domain']['core_sha'],
             total_rows=s['rows'],total_columns=s['cols'],coupling_prices=s['pi_sha'],ledger=item['log_hash']))
    assert b['adopted']==min(a['lower'],b['lower']) and b['adopted']>0 and abs(a['total']-b['total'])<10.
    if dest is not None:
        dest=Path(dest)
        with (dest/'site_certificate.csv').open('x') as f0:
            out=csv.DictWriter(f0,fieldnames=list(rows[0]));out.writeheader();out.writerows(rows)
        for lab,src in [('Linux',raw),('Mac',LOCAL)]:shutil.copyfile(src/'blocks.csv',dest/('site_price_'+lab+'.csv'))
        shutil.copyfile(EXP/'enumeration.csv',dest/'site_toy_trials.csv')
    return b['adopted']
if __name__=='__main__':print('certified national lower kCNY',release(sys.argv[1] if len(sys.argv)>1 else None))
