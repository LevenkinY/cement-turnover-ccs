"""Verify all 420 original flow blocks against the v5 re-export. The original archive
also contains an older approximate E layer. Only raw D and year keys are compared."""
from engine import *
def identity():
    first=old/'routes.npz';second=F/'s1_ordered'/'net.npz'
    base=js(F/'s1_ordered'/'meta.json');prev=js(B/'proof.json')
    assert sha(first)==prev['routes'] and sha(second)==base['net_sha'] and base['core_sha']==prev['core']
    expected={f'D{j}_{a}' for j in range(420) for a in ('km','kiln','offset','kilns','cell','capacity')}
    expected.update('key'+str(j) for j in range(420))
    h=hashlib.sha256();n=0
    with np.load(first,allow_pickle=False) as x,np.load(second,allow_pickle=False) as z:
        assert set(x.files)&set(z.files)==expected and len(expected)==2940
        for k in sorted(expected):
            a=x[k];b=z[k]
            assert a.dtype==b.dtype and np.array_equal(a,b) and a.tobytes()==b.tobytes(),k
            h.update(k.encode('utf8')+b'\0'+str(a.dtype).encode('utf8')+str(a.shape).encode('utf8')+b'\0'+a.tobytes())
            if k.endswith('_km'):n+=len(a)
        assert n==base['arcs']==prev['arcs']
        assert len(x.files)-len(expected)==420*4
        assert set(z.files)-expected=={f'D{j}_origins' for j in range(420)}
        assert all(k.startswith('E') for k in set(x.files)-expected)
    return dict(verified=True,common=len(expected),markets=420,arcs=n,digest=h.hexdigest(),
                earlier=prev['routes'],current=base['net_sha'],matrix=prev['core'])
if __name__=='__main__':
    info=identity()
    print(info)
    if 'record' in sys.argv:
        dest=W/'cert'/'network_identity.json'
        if dest.exists():assert js(dest)==info
        else:dump(dest,info)
