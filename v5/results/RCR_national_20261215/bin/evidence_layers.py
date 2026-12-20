"""Link physical network diagnostics to the actual verified schedules in a specific evidence snapshot.
Re-use only identical full-precision input and output vectors, never merely a matching site path."""
from physics import *
from rescue import run as rescue,RESCUE
from panel import Evidence
from functools import lru_cache
import re
@lru_cache(maxsize=None)
def signature(label):
    q=information(label)
    return (q['core_sha'],q['x_digest'],q.get('net_sha'),q.get('arc_digest'))
def identifiers(jobs):
    return tuple(signature(k) for k in jobs)
def raw_inputs(rec):return rec['base'],rec['plan'],rec['replay']
def index():
    bank={}
    for path in sorted(PHY.glob('*/evidence.json')):
        rec=js(path)
        if not rec.get('fixed_shares') or path.parent.name!=rec['key']:continue
        tokens=identifiers(raw_inputs(rec))
        bank.setdefault(tokens,path.parent.name)
    return bank
def verify(folder,labels=()):
    folder=Path(folder);bank=index()
    pairs=pd.read_csv(folder/'pairs.csv',keep_default_na=False)
    outputs=[];mapdata=[];ledger=[];annual=[];allocation=[];failed=[]
    for r in pairs.itertuples(index=False):
        if labels and r.series not in labels:continue
        jobs=r.anchor,r.plan,r.replay;combo=identifiers(jobs)
        slug=re.sub(r'[^a-zA-Z0-9_]','_',r.series)
        key=bank.get(combo,'path_'+slug+'_'+hashlib.sha256(repr(combo).encode()).hexdigest()[:14])
        info=PHY/key/'evidence.json'
        try:
            if not info.exists():
                process([':'.join((key,*jobs))])
                bank[combo]=key
            raw=js(info)
            assert raw['path_sha']==r.plan_path and identifiers(raw_inputs(raw))==combo
            close([raw['planned'],raw['actual']],[r.AF_P,r.AF_G],.0001,'fuel total')
            close([raw['plan_capture_to_2045'],raw['real_capture_to_2045']],[r.capture2045_P,r.capture2045_G],.0001)
            rescue(key)
            nested=js(RESCUE/key/'profile.json')
            assert nested['evidence']==sha(info)
            close(nested['unmatched_max'],raw['heat_bound'],.0001)
            direct=raw['planned']-raw['delivery_deficit']
            close(direct,nested['exact_schedules'])
            delta=raw['heat_bound']-raw['actual']
            bound_pct=max(0.,100*(1.-raw['heat_bound']/raw['planned']))
            spot=dict(series=r.series,certificate=key,prepared_for=r.plan_path,source=sha(info),plan=r.plan,replay=r.replay,
                 direct_deliverable_Mtce=direct,unserved_pct=raw['delivery_deficit']/raw['planned']*100.,
                 unrecoverable_pct=bound_pct,nominal_upper_slack=delta,thermal_saturation_pct=100*raw['actual']/raw['heat_bound'],
                 stranded_2030_pct=(100*raw['bio_lost_by2030']/raw['bio_gross_lost'] if raw['bio_gross_lost']>1.e-6 else None),
                 stranded_2040_pct=(100*raw['bio_lost_by2040']/raw['bio_gross_lost'] if raw['bio_gross_lost']>1.e-6 else None))
            outputs.append(dict(**spot,**{k:v for k,v in raw.items() if k not in ['key','plan','replay','code','network','path_sha']}))
            mapdata.append(dict(series=r.series,base=r.anchor,plan=r.plan,real=r.replay,
                        verified_name=key,diagnostic_sha=sha(info),reassignment_sha=sha(RESCUE/key/'profile.json')))
            ledger.append(dict(series=r.series,**{k:v for k,v in nested.items() if k not in ['series','code','evidence','plan','replay']}))
            bounds=pd.read_csv(PHY/key/'bounds.csv')
            for n in ['required_capture_to','real_capture_to','plan_capture_to','max_AF','max_bio','max_wst','early','late']:
                assert bounds[n].notna().all()
            annual.append(bounds.assign(series=r.series))
            allocation.append(pd.read_csv(PHY/key/'coverage.csv').assign(series=r.series))
            print('verified chain',r.series,key,flush=True)
        except (SystemExit,Exception):
            traceback.print_exc();failed.append((r.series,key))
    for name,tab in [('source_index',mapdata),('physics',outputs),('permitted_reassignment',ledger)]:
        output(tab,folder,name)
    if annual:
        output(pd.concat(annual),folder,'annual_limits_kt')
        output(pd.concat(allocation),folder,'delivery_by_fuel_ktce')
    print('chains',len(outputs),'failed',failed,flush=True)
    if failed:raise SystemExit(1)
if __name__=='__main__':verify(Path(sys.argv[1]),sys.argv[2:])
