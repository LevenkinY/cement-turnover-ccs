"""Export current v5 native core and exact shipment block, or an audited paired national planner.
Run once per case in a fresh process using the project venv. No source files modified."""
import os,sys,json,hashlib,math,shutil,gzip,contextlib,tempfile,time
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd
D=Path(__file__).resolve().parents[1];root=D.parents[2];inputs=D/'inputs'
sys.path[:0]=[str(root/'v5/scenarios'),str(root/'v5/model')]
from run_rcr_revision import WORKING,matrix,case_inputs,validate_fleet_manifest
from src_v5.provenance import sha256
if not __debug__:raise RuntimeError
case=sys.argv[1];tag=sys.argv[2] if len(sys.argv)>2 else case
from technical import cases as experimental_cases,controls,manifest,impose
options=experimental_cases()
from cases import joint as joint_name,plan as plan_name
from run_rcr_revision import Case
options['bridge_free_ordered']=Case(tuple('bridge' if u=='national' else u for u in options['matched_s4_free_ordered'].options),fuel_reference='s1_ordered')
for key,speed in [('ccslow','slow'),('ccfast','fast')]:
    added=options['s1_ordered'].options+('--ccs-decline',speed)
    options[joint_name(key)]=Case(added)
    options[plan_name(key)]=Case(('--rcr-af-allocation','national')+added+('--rcr-match-mode','annual'),fuel_reference=joint_name(key))
for key,origin in [('xhi','s2_slow_ordered'),('xlo','s3_deep_ordered'),('wn','wide_budget_joint')]:
    original=options[origin].options
    assert original.count('--rcr-ordered-exit')==1
    added=tuple(x for x in original if x!='--rcr-ordered-exit') if key!='wn' else original+('--no-biomass-dsa-credit',)
    options[joint_name(key)]=Case(added)
    options[plan_name(key)]=Case(('--rcr-af-allocation','national')+added+('--rcr-match-mode','annual'),fuel_reference=joint_name(key))
cc=options[case];fleet,env=case_inputs(cc)
assert not cc.source and not cc.near_reference
os.environ['CEMENT_FLEET_REVISION_DIR']=str(fleet)
from src_v5 import main as app,rcr_settings
from src_v5.model.af_matching import MatchingModel
validate_fleet_manifest(fleet)
out=inputs/tag
out.mkdir(); tic=time.monotonic()
def read(p):return json.loads(p.read_text())
def dump(p,data):p.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False,default=lambda x:x.item() if isinstance(x,np.generic) else str(x)))
def gz(src,dest):
    with src.open('rb') as a,dest.open('wb') as w,gzip.GzipFile(fileobj=w,mode='wb',compresslevel=2,mtime=0) as z:shutil.copyfileobj(a,z,2**20)
snapshot=manifest(case)
snapshot['export_script']=sha256(Path(__file__))
def saveblock(model,core,filename,starts):
    shutil.copy2(core,filename)
    arr={};mapping={};offset=0
    for j,(net,pos) in enumerate(zip(model.cell_networks,starts)):
        assert net.offset==offset and len(net.km)==len(net.cell)==len(net.kiln)
        offset+=len(net.cell)
        for field in ('kiln','km','offset','kilns','capacity','cell','origins'):
            arr[f'D{j}_{field}']=np.asarray(getattr(net,field))
        arr[f'key{j}']=np.array([str(x) for x in net.key])
        mapping[str(j)]=int(pos)
    assert len(starts)==len(model.cell_networks)==420
    np.savez_compressed(out/'net.npz',**arr)
    snapshot.update(arcs=offset,nets=len(starts),port_start=mapping,net_sha=sha256(out/'net.npz'))
def get_contract(path,data,cfg,mode):
    # A native S1 solver vector has its own full row, flow and cost certificate.
    # No rounded data enter the contract. Enforce common real-model fingerprints.
    c=read(Path(path))
    if anchor:
        assert cc.fuel_reference=='s1_ordered' and Path(path).resolve()==(D/'anchors'/anchor/'contract.json').resolve()
        base=read(inputs/'B'/'bundle.json')
        iq=read(Path(path).parent/'certificate.json')
        assert iq['source']==c['s1_result_sha256'] and iq['contract']==sha256(Path(path))
        assert iq['original']==base['mps_sha256'] and iq['input_core']==read(inputs/'s1_ordered/meta.json')['core_sha']
        snapshot.update(reference_variant=anchor,reference_proof=sha256(Path(path).parent/'certificate.json'))
    elif cc.fuel_reference=='s1_ordered':
        assert (inputs/'B'/'contract.json').resolve()==Path(path).resolve()
        base=read(inputs/'B'/'bundle.json')
        assert c['s1_result_sha256']=='170eb2c077c4516657f408d336d63a093eb6a6c82ec61cd7d839486386cb0948'
        assert base['mps_sha256']=='9655826c59bba431f9fcf8ffa26d3ed425bf6a40c02a36fa64ddcab61892aff8'
        assert sha256(D.parent/'S1_cloud_20261213/S1/best/s1.sol')==c['s1_result_sha256']
    else:
        base=read(inputs/cc.fuel_reference/'meta.json')
        assert base['case']==cc.fuel_reference
        assert base.get('overlay')==snapshot.get('overlay')
        for k,v in manifest(case).items():assert base[k]==v
        cert=read(Path(path).parent/'audit.json')
        assert cert['pass_check'] and cert['solution_sha']==c['s1_result_sha256']
        assert base['core_sha']==cert['core_sha'] and base['net_sha']==cert['net_sha'] and not cert.get('lock',0)
    for key in ['scenario_settings_sha256','review_base_sha256','turnover_anchor_sha256','model_code_sha256','af_cells_sha256']:
        assert data[key]==base[key],(key,data[key],base[key])
    for k in ['annual_target_ktce','mean_road_km','delivered_CNY_per_tce','zero_reference']:
        c[k]={int(y):dd for y,dd in c[k].items()}
    c['mode']=mode
    assert set(c['annual_target_ktce'])==set(cfg.T_LIST[1:])
    for f in ('bio','wst'):
        assert abs(math.fsum(cfg.PERIOD_WEIGHTS[y]*q[f] for y,q in c['annual_target_ktce'].items())-c['target_ktce'][f])<1e-6
    dump(out/'contract.json',c)
    snapshot.update(parent=cc.fuel_reference,parent_sha=c['s1_result_sha256'])
    return c
class Export(app.V4Model):
    def build(self):
        m=super().build()
        impose(self,m,snapshot)
        assert self.provincial_market and self.data['af_release_policy']=='cell_match_v1'
        fr=self.fuel_freight
        if fr.match:
            for y in self.years[1:]:
                for f in ('bio','wst'):
                    km=fr.match['mean_road_km'][y][f]
                    q=fr.match['annual_target_ktce'][y][f]
                    p=self.config.COAL_PRICE_SCHEDULE[y]*fr.metadata['future_price_ratio'][f]+fr.rate[f]*fr.mass[f]*(km-fr.reference_future[f])
                    assert math.isclose(p,fr.match['delivered_CNY_per_tce'][y][f],abs_tol=1e-6)
                    assert q>=0 and math.isfinite(q)
        with tempfile.TemporaryDirectory(dir=out) as td:
            file=Path(td)/'core.mps'
            m.write(str(file),io_options={'symbolic_solver_labels':True})
            snapshot['core_sha']=sha256(file)
            gz(file,out/'core.mps.gz')
        cfg=self.config
        zones=self.provincial_market
        if snapshot.get('overlay') in ('m29','road','r30','r50'):
            rr=[]
            for (i,j,t),cost in zones.cost.items():
                svc=zones.route[i,j,t]
                rr.append([i,j,t,zones.names[i],zones.names[j],svc.route_id,svc.cargo,svc.mode,cost,
                           int((i,j,t) not in zones._inactive),svc.road_km,svc.water_km])
            pd.DataFrame(rr,columns='origin_id destination_id t origin destination route_id cargo mode unit_price active road_km water_km'.split()).to_csv(out/'routes_effective.csv',index=False)
            snapshot['routes_effective_sha']=sha256(out/'routes_effective.csv')
        snapshot.update(case=case,tag=tag,options=list(cc.options),fleet=fleet.name,
            **{k:self.data[k] for k in ['scenario_settings_sha256','review_base_sha256','turnover_anchor_sha256','model_code_sha256','model_input_sha256','af_cells_sha256','review_settings']},
            manifest_sha=sha256(fleet/'validation/final_input_manifest.csv'),
            years=self.years,budget=self._cumulative_target,terminal=self._terminal_2060_cap,util_intensity=self.capture_utility_intensity,
            credit=self.biomass_dsa_credit,calendar=self.data.get('_rcr_calendar'),ordered_exit=self.data.get('ordered_exit'),
            clinker_ratio=self.clinker_ratio_path,cement_demand_Mt=self.demand_path,fr=fr.metadata,
            coal=cfg.COAL_PRICE_SCHEDULE,af_capex=cfg.AF_INVESTMENT_CNY_PER_TCE,af_opex=cfg.AF_OM_CNY_PER_TCE,
            min_load=cfg.CCS_MIN_CAPTURE_LOAD,ccs_min_years=cfg.CCS_MIN_OPERATING_YEARS,discount=cfg.DISCOUNT_RATE,
            min_utilization=cfg.MIN_OPERATING_UTILIZATION,terminal_value_mode=cfg.TERMINAL_VALUE_MODE,
            ccs_price_path=cfg.CCS_COST_DECLINE_CASE,capture_multiplier=cfg.CCS_COST_DECLINE_SCENARIOS[cfg.CCS_COST_DECLINE_CASE],
            access=self.data.get('_af_plant_access_mode'),periods=self.period_weight,theta=[self.technical_tsr_at(t) for t in self.T],
            eligible=sorted(self.data['af_eoy_eligible_ids']),inherit=self.inherit_af_design,mixture=self.mixed_capture_intervals,
            dsa_count=len(self.ps_dsa),eor_count=len(self.ps_eor),
            eor_retention=cfg.CCS_PARAMS.get('eor_retention_fraction',.9),
            pools={str(y):{f:{p:float(self.data['af_alloc_'+f].get((p,y),0)) for p in self.P} for f in ('bio','wst')} for y in self.years},
            province_codes=self.provincial_market.names,
            provincial_demand={str(y):{p:float(self.provincial_market.demand[c,t]) for c,p in self.provincial_market.names.items()} for t,y in enumerate(self.years)},
            elapsed=time.monotonic()-tic)
        pl=self.data['plants'];cols=[k for k in ['plant_id','province','capacity','longitude','latitude','commission_year'] if k in pl]
        pl[cols].assign(cap_ktpa=pl.plant_id.map(self.cap),base_u=pl.plant_id.map(self.baseyear_utilization),base_af=pl.plant_id.map(self.baseyear_af_supply),expiry=pl.plant_id.map(self.expiry_year)).to_csv(out/'fleet.csv',index=False)
        return m
args=['src_v5.main','-s','S1_baseline','--build-only',*cc.options]
anchor=os.environ.get('RCR_ANCHOR')
if anchor:assert anchor.isalnum() and cc.fuel_reference=='s1_ordered' and tag.startswith('alt_'+anchor+'_')
if cc.fuel_reference:
    path=(inputs/'B/contract.json' if cc.fuel_reference=='s1_ordered' else D/'results'/cc.fuel_reference/'contract.json')
    if anchor:path=D/'anchors'/anchor/'contract.json'
    reissue=os.environ.get('RCR_REISSUE')
    if reissue:
        assert reissue.isalnum() and not anchor and case==plan_name(reissue)
        assert cc.fuel_reference==joint_name(reissue) and tag=='pricecheck_'+reissue
        d0=D/'anchors/recheck'/reissue
        record=read(d0/'receipt.json')
        assert record['template']==case and record['physical']==cc.fuel_reference
        assert record['selection']==sha256(d0.parent/'selection.csv')
        path=d0/'contract.json'
        assert sha256(path)==record['contract'] and sha256(d0/'audit.json')==record['check']
        assert sha256(D/'results'/record['improved']/'solution.npz')==record['parent']
        snapshot.update(renewed_contract=record,renewal_receipt=sha256(d0/'receipt.json'))
    args+=['--rcr-match-s1',str(path)]
with controls(case),patch.object(app,'V4Model',Export),patch.object(MatchingModel,'_write_network',saveblock),patch.object(rcr_settings,'s1_fuel_match',get_contract),patch.object(sys,'argv',args):
    app.main()
assert snapshot['core_sha']
dump(out/'meta.json',snapshot)
print('EXPORTED',case,snapshot['core_sha'],snapshot.get('arcs'),snapshot['elapsed'])
