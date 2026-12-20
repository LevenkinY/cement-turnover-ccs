"""Compose independently compiled provincial channels; never renormalize covered mass."""
import csv
import json
import shutil
from pathlib import Path
from src_v5.provenance import sha256

GEOMETRY = 'grid5km_75_50'
BASE = 'grid5km_150_50'
SHORT = 'grid5km_75_30'


def compose(root):
    def read(label, geometry):
        return json.loads((root/f'af_{label}_{geometry}.json').read_text())
    def save(path, value):
        path.write_text(json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)+'\n')
    def combine(a, b):
        if a.keys() != b.keys() or not all(k.endswith(('bio','wst')) for k in a):
            raise ValueError("Inconsistent provincial fuel keys")
        return {k: (a if k.endswith('bio') else b)[k] for k in a}
    maps = []
    for suffix in (SHORT, BASE):
        price = read('freight', suffix)
        src = root/f'af_release_groups_{suffix}.json'
        if price['release_group_sha256'] != sha256(src) or price['source_basis']!='province_all':
            raise ValueError(f'Unpaired source/freight data in {suffix}')
        maps.append(price)
    near, full = maps
    for key in ('annual_km','reference_km','road_factor','own_band_basis','unlocated_annual_ids'):
        if near[key] != full[key]:
            raise ValueError(f'Historical anchor mismatch for {key}')
    new = root/f'af_release_groups_{GEOMETRY}.json'
    save(new, combine(read('release_groups', SHORT), read('release_groups', BASE)))
    price = dict(full, geometry=GEOMETRY, release_group_sha256=sha256(new))
    for key in ('own_km','own_band_km','unlocated_own_ids','group_km'):
        price[key] = combine(near[key],full[key])
    save(root/f'af_freight_{GEOMETRY}.json',price)
    cov = root/'af_provincial_coverage.json'
    a = json.loads(cov.read_text())
    a[GEOMETRY] = combine(a[SHORT],a[BASE])
    save(cov,a)
    def rows(suffix):
        with (root/f'af_access_eoy_{suffix}.csv').open(encoding='utf-8-sig') as f:
            return list(csv.DictReader(f))
    short, base = rows(SHORT),rows(BASE)
    with (root/f'af_access_eoy_{GEOMETRY}.csv').open('w',newline='') as out:
        w=csv.DictWriter(out,fieldnames=list(base[0]),lineterminator='\n')
        w.writeheader()
        for x,y in zip(short,base,strict=True):
            if any(x[k]!=y[k] for k in ('plant_id','province','year_end_production_candidate')):
                raise ValueError('Roster mismatch')
            w.writerow(dict(y,bio_share=x['bio_share']))


def create(parent, name):
    for suffix in ('','_exclude_1606'):
        src = parent/('20261203_w5_spatial'+suffix)
        dst = parent/(name+suffix)
        shutil.copytree(src,dst,ignore=shutil.ignore_patterns('validation'))
        conf = dst/'af_delivery_settings.json'
        settings = json.loads(conf.read_text())
        settings.update(future_geometry=GEOMETRY,release_site_exception=False,release_first_period_fraction=.80)
        settings.pop('release_roster_sha256',None)
        conf.write_text(json.dumps(settings,indent=2)+'\n')
        if suffix:
            variant=dst/'rcr_variant.json'
            v=json.loads(variant.read_text())
            v['shared_budget_reference']=name
            variant.write_text(json.dumps(v,indent=2)+'\n')
        compose(dst)
        (dst/'README.md').write_text('# '+dst.name+'\n\n2025 保持原年度校准。2030 起使用省内 5 km 的 75/50 km 图，统一首期 80%，以后全额，不设厂内通道。\n\n推导见 [参数说明](../../../parameters/parameter_af75_20261204.md)。先对主名录、再对配对名录依次运行 build_af_grid5、build_af_freight 和 validate_final_inputs。\n')
        print('Built',dst)


if __name__=='__main__':
    from src_v5.fleet_inputs import LOCAL75_FLEET_NAME
    create(Path(__file__).resolve().parents[2]/'data/fleet_revisions',LOCAL75_FLEET_NAME)
