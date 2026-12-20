"""Use the primary v5 exporter on a pre-registered parent. The only treatment difference to
the parent's Y is the existing per_clinker switch. Stored tariffs and dataset hashes must match."""
from pathlib import Path
from unittest.mock import patch
import runpy,json,os,sys,hashlib
from cases import joint,plan
ROOT=Path(__file__).resolve().parents[1];F=ROOT/'inputs'
TESTS=('w','n','x','hi','lo','ab30','hg')
def marker(k):return 'uniform_add_'+k
def compile_one(k):
    import technical
    from run_rcr_revision import Case
    from src_v5.provenance import sha256
    assert k in TESTS
    tag=marker(k);raw=plan(k)
    registry=technical.cases()
    args=registry[raw];assert args.fuel_reference==joint(k)
    opt=args.options;assert opt[-2:]==('--rcr-match-mode','annual')
    registry[tag]=Case(opt[:-1]+('per_clinker',),fuel_reference=args.fuel_reference)
    underlying=technical.manifest
    def load(spec):return underlying(raw if spec==tag else spec)
    # Match every applied single-factor extension to the corresponding Y builder.
    control=technical.controls
    def accept(spec):return control(raw if spec==tag else spec)
    d=F/tag
    if not (d/'meta.json').exists():
        sys.argv=['export_v5.py',tag]
        with patch.object(technical,'cases',lambda:registry),patch.object(technical,'manifest',load),patch.object(technical,'controls',accept):
            runpy.run_path(str(ROOT/'bin/export_v5.py'),run_name='__main__')
    def js(p):return json.loads(p.read_text())
    s=js(d/'meta.json');b=js(F/raw/'meta.json')
    assert s['case']==s['tag']==tag and s['options'][:-1]==b['options'][:-1]
    assert s['options'][-1]=='per_clinker' and s['parent_sha']==b['parent_sha']
    assert s['core_sha']!=b['core_sha'] and s.get('arcs') is None
    for key in ['fr','review_base_sha256','turnover_anchor_sha256','biomass_ceiling','credit','theta','periods',
                'calendar','ccs_min_years','util_intensity','ordered_exit','coal','min_utilization','access','parent',
                'eligible','pools','years','budget','terminal','provincial_demand','cement_demand_Mt','clinker_ratio']:
        left=s.get(key);right=b.get(key)
        if key=='min_utilization':
            # Pre-stamp Y matrices have no min_utilization metadata. The full symbolic
            # comparison below enforces equality of all 10,815 native lower-bound rows.
            assert left==b.get(key,.30)
        elif key=='fr':
            assert left['future_physical_haul']==right['future_physical_haul']==False
            for f in ['reference_road_km_future','future_price_ratio','tonnes_per_tce','rate_CNY_per_t_km']:
                assert left[f]==right[f]
        else:assert left==right,key
    c=js(d/'contract.json');q=js(F/raw/'contract.json');assert c['mode']=='per_clinker' and q['mode']=='annual'
    assert {**c,'mode':'annual'}==q
    from neutral_matrix import verify_pair
    verify_pair(raw,tag)
    (d/'neutral_proof.json').write_text(json.dumps(dict(control=raw,physical=joint(k),parent=s['parent_sha'],
        only_switch='per_clinker',wrapper=sha256(Path(__file__)),source=sha256(ROOT/'bin/export_v5.py'),planner=s['core_sha'],
        counterpart=b['core_sha'],quantity_price_identical=True,registry=sha256(ROOT/'docs/neutral_replications.md')),indent=2))
    print('verified',k,tag,flush=True)
if __name__=='__main__':compile_one(sys.argv[1])
