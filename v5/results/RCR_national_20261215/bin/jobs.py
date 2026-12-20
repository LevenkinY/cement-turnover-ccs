"""Run a finite list of jobs on one machine. Only one full-resolution shipment solve at once.
Never infer success from an existing directory. Raw and verified status are separate.
"""
from pathlib import Path
import time,os,signal,json,sys,fcntl,subprocess,re,shlex,traceback
D=Path(__file__).resolve().parents[1];os.chdir(D);R=D/'results';L=D/'logs'
def js(p):return json.loads(p.read_text())
def stamp():return time.strftime('%Y-%m-%d %H:%M:%S')
def room(limit):
    try:
        info={s.split(':')[0]:s.split()[1] for s in Path('/proc/meminfo').read_text().splitlines()}
        return int(info['MemAvailable'])/1048576>limit
    except: return False
def task(name,cmd,timeout,resource='small',check=None):
    assert re.fullmatch(r'[A-Za-z0-9_-]+',name)
    dest=L/(name+'.log')
    if dest.exists():
        print('SKIP existing log',name,flush=True)
        return False
    if (D/'STOP').exists():raise SystemExit
    if check and not check():print('PRECONDITION NOT MET',name,flush=True);return False
    print('QUEUE',stamp(),resource,name,flush=True)
    f=(D/'work'/('rootlock' if resource=='full' else 'joblock_'+name)).open('a')
    try:
        fcntl.flock(f,fcntl.LOCK_EX)
        n=0
        while not room(54 if resource=='full' else 34):
            if (D/'STOP').exists() or n>=160:raise SystemExit('room')
            time.sleep(15);n+=1
        if (D/'STOP').exists():raise SystemExit
        print('RUN',stamp(),name,cmd,flush=True)
        now=time.monotonic()
        with dest.open("x") as output:
            q=subprocess.Popen([sys.executable,'-Bu']+shlex.split(cmd),stdout=output,stderr=subprocess.STDOUT,start_new_session=True)
            (L/(name+'.pid')).write_text(str(q.pid))
            try:rc=q.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                print('HARD LIMIT',name,flush=True)
                os.killpg(q.pid,signal.SIGINT)
                try:rc=q.wait(timeout=55)
                except subprocess.TimeoutExpired:
                    os.killpg(q.pid,signal.SIGTERM);rc=q.wait(timeout=25)
        info=dict(name=name,cmd=cmd,resource=resource,rc=rc,seconds=time.monotonic()-now,ended=stamp())
        (L/(name+'.status')).write_text(json.dumps(info,indent=2))
        print('END',info,flush=True)
        return rc==0
    finally:
        f.close()
def fitting(job):return (R/job/'asset.json').exists() or (R/job/'audit.json').exists() and js(R/job/'audit.json')['pass_check'] or job in ['B','A','N','C','route3']
def ready(job):return (D/'inputs'/job/'READY').exists() or job=='B'
def lp(case,prefix,sec=450):
    if not ready(case):return False
    task(prefix,f'bin/relax.py {case} {prefix} {sec}',sec+240)
    if (R/prefix/'pi.npy').exists() and not (R/prefix/'certificate.json').exists():
        task(prefix+'_cert',f'bin/certify.py {prefix}',270)
    return (R/prefix/'root.npz').exists()
def prop(src,name,secs=55,var=0):
    if not (R/src/'root.npz').exists():return False
    task(name,f'bin/assets.py {src} {name} {secs} {var}',secs+170)
    return fitting(name)
def cond(case,name,key,kind='exact',sec=620,eps=.00095,start='cold',thr=7):
    if not ready(case) or not fitting(key):return False
    full='net_sha' in js(D/'inputs'/case/'meta.json') if case!='B' else True
    task(name,f'bin/dispatch.py {case} {name} {key} {kind} {sec} {eps} {start} {thr}',sec+250,'full' if full and kind=='exact' else 'small')
    return fitting(name)
def free(case,name,seed,kind,sec,eps=.001):
    if not ready(case) or not fitting(seed):return False
    task(name,f'bin/trial.py free {case} {name} {seed} {kind} {sec} {eps}',sec+290)
    return fitting(name)
if __name__=='__main__':
    mode=sys.argv[1]
    if mode=='dispatch':
        for k in sys.argv[2:]:
            a=k.split(':');print(k,cond(a[0],a[1],a[2],sec=float(a[3]),eps=float(a[4])),flush=True)
    if mode=='base':
        for k in sys.argv[2:]:
            a=k.split(':');cap=60 if len(a)<3 else int(a[2])
            if lp(a[0],a[1]+'L',460): prop(a[1]+'L',a[1]+'A',cap)
    if mode=='plan':
        for k in sys.argv[2:]:
            a=k.split(':')
            if lp(a[0],a[1]+'L',360) and prop(a[1]+'L',a[1]+'A',42):
                cond(a[0],a[1]+'P',a[1]+'A',sec=340,eps=.00045)
