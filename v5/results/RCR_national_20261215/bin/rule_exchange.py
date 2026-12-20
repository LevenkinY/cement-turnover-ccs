"""New rule, same preselected portfolio, same immutable matched annual reference."""
from pack import *
from network import Core,sha,dump,unpack,verify,save,np
from dispatch import pathof
PINS={
 'n':('gnY','zn_npost'),'hi':('gHi','zn_hiF'),'hg':('gGas','zn_hgF'),'x':('gExit','zn_xF'),
 'w':('gwY','zn_wF'),'lo':('gZlo','zn_loF'),'ab30':('ab30yF','zn_ab30F')}
def cross(key,side):
    y0,n0=PINS[key];y=plan(key);n='uniform_add_'+key
    assert js(R/y0/'audit.json')['matrix']==y and js(R/n0/'audit.json')['matrix']==n
    ct=js(D/'inputs'/n/'contract.json')
    assert ct['mode']=='per_clinker' and {**ct,'mode':'annual'}==js(D/'inputs'/y/'contract.json')
    assert ct['s1_result_sha256']==js(R/joint(key)/'reference.json')['solution']
    target,owner,comp=(y,n0,y0) if side=='Y' else (n,y0,n0)
    name='held'+side+'_'+key;link=Core(target)
    who=pathof(link,owner);portfolio=link.locked(who)
    old=pathof(link,comp)
    indices=np.array(link.lockid)
    same=np.array_equal(np.rint(who[indices]),np.rint(old[indices]))
    dump(L/(name+'_rules.json'),dict(parent=joint(key),matrix=target,first=y0,second=n0,from_plan=owner,identical=same,**portfolio))
    if same:return 'same y,r'
    warm='cold'
    if side=='Y':
        # Annual totals and the prices of both species are already respected.
        i=Core(n);q=js(R/owner/'audit.json');x,_=unpack(i,owner)
        assert q['solution_sha']==sha(R/owner/'solution.npz')
        val=np.array([x[i.byname[v]] for v in link.names])
        assert max(verify(link,val,quiet=True)[0].values())<1.e-6
        warm='map_rule_'+key;d=R/warm
        if not d.exists():
            d.mkdir()
            rec=save(link,d,val,matrix=target,kind='mapped_start',source=owner,**portfolio)
            assert rec['pass_check'] and abs(rec['obj']-q['obj'])<.1
        del i,x
    del link
    if cond(target,name,owner,sec=549,eps=.00041,start=warm):return 'conditional'
    if side=='N' and launch_seed(target,owner,name+'Start',265):
        if cond(target,name+'Retry',owner,sec=593,eps=.0005,start=name+'Start'):return 'seeded'
    return 'check failure'
def run(role,order):
    for k in order:
        if (D/'STOP').exists():break
        try:print(stamp(),role,k,cross(k,role),flush=True)
        except Exception:traceback.print_exc()
if __name__=='__main__':run(sys.argv[1],sys.argv[2:] or list(PINS))
