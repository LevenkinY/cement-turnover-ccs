"""Finite national batches. Primary dispatch in original domains, optional auxiliary starts.
Existing records are immutable. Failed candidates never supply a lower bound.
"""
from jobs import *
from cases import *
def done(k):return (R/k/'audit.json').exists() and js(R/k/'audit.json')['pass_check']
def certified(k):return (R/k/'certificate.json').exists()
def launch_seed(case,key,name,limit=155):
    if fitting(key):
        task(name,f'bin/seed.py {case} {key} {name} round {limit}',limit+300)
    return done(name)
def best(candidates):
    v=[x for x in candidates if done(x)]
    if not v:return None
    return min(v,key=lambda x:js(R/x/'audit.json')['obj'])
def freeze(k,srcs=None):
    case=joint(k);lk=lpname(k)
    if done(case):return True
    cand=srcs or list(basejobs(k))
    if not best(cand) or not certified(lk):return False
    task(k+'_reference',f"bin/reference.py {case} {lk} {','.join(cand)}",340)
    return done(case)
def solvejoint(k):
    tag=joint(k);lk=lpname(k);sites=propname(k)
    assert ready(tag)
    if not certified(lk):
        if not lp(tag,lk,520):return False
    if not fitting(sites) and not prop(lk,sites,52):return False
    if not done(k+'s'):launch_seed(tag,sites,k+'s',145)
    if not done(k+'1'):
        cond(tag,k+'1',sites,sec=665,eps=.00098)
    if not best(basejobs(k)):
        if prop(lk,k+'AltA',72,2):
            launch_seed(tag,k+'AltA',k+'Alt',240)
            cond(tag,k+'AltF',k+'AltA',sec=820,eps=.00098)
    return freeze(k)
def offer(k):
    tag=joint(k)
    f=tag
    if not done(f):return False
    name=k+'_national'
    if not (R/name/'summary.json').exists():free(tag,name,f,'lower',600,.004)
    if (R/name/'summary.json').exists() and js(R/name/'summary.json')['solutions']:
        task(name+'_check',f'bin/recourse.py {tag} {name} {k}Fu',260)
    return done(k+'Fu')
def planstep(k):
    tag=plan(k);prefix=k+'y'
    if not ready(tag):return False
    if not lp(tag,prefix+'L',330) or not prop(prefix+'L',prefix+'A',38):return False
    launch_seed(tag,prefix+'A',prefix+'s',105)
    cond(tag,prefix+'P',prefix+'A',sec=300,eps=.00055)
    return bool(best([prefix+'P',prefix+'s']))
def freeplan(k):
    tag=plan(k);prefix=k+'y'
    warm=best([prefix+'P',prefix+'s'])
    if not warm:return False
    free(tag,prefix+'F',warm,'exact',540,.001)
    return done(prefix+'F')
def replay(k):
    tag=joint(k);p=plan(k);prefix=k+'y'
    src=best([prefix+'P',prefix+'s',prefix+'F'])
    if not src:return False
    score=js(R/src/'audit.json')
    if not score.get('lock',0):
        cond(p,prefix+'post',src,sec=180,eps=.00055,start=src)
        src=best([prefix+'post',src])
    if not done(fixed(k)):
        launch_seed(tag,src,k+'pre5',135)
        cond(tag,fixed(k),src,sec=680,eps=.00097)
    return done(fixed(k))
def main():
    modes={'joint':solvejoint,'freeze':freeze,'free':offer,'plan':planstep,'freeplan':freeplan,'replay':replay,
           'seed':lambda k:launch_seed(joint(k),propname(k),k+'s',160),
           'root':lambda k:lp(joint(k),lpname(k),470) and prop(lpname(k),propname(k),58),
           'presolve':lambda k:launch_seed(joint(k),anchor(k),k+'pre5',135)}
    for key in sys.argv[2:]:
        if (D/'STOP').exists():break
        try:
            f=modes[sys.argv[1]]
            ok=f(key);print(stamp(),sys.argv[1],key,ok,flush=True)
        except Exception:traceback.print_exc()
if __name__=='__main__':main()
