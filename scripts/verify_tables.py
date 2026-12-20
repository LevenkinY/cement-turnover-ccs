"""Validate the distributed aggregates, using only Python's standard library.

Run from any directory with Python 3.10 or later. This is an arithmetic
and integrity check, not a re-solve of a proprietary plant inventory.
"""
from pathlib import Path
from collections import Counter, defaultdict
from functools import lru_cache
import csv
import hashlib
import math
import sys

import argparse
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('bundle',type=Path,help='Extracted Supplementary Data 1 root')
ROOT = parser.parse_args().bundle.resolve()
DATA = ROOT / 'data'
TOL = 2e-5
tests = Counter()
residuals = defaultdict(float)
WHERE = 'integrity'

def check(ok, detail):
    tests[WHERE] += 1
    if not ok:
        raise ValueError(f'{WHERE}: {detail}')

def close(x, y, detail='', tol=TOL):
    diff = abs(x-y)
    residuals[WHERE] = max(diff, residuals[WHERE])
    check(math.isclose(x,y,abs_tol=tol,rel_tol=1e-9), f'{detail} | {x} vs {y}')

def records(file):
    with file.open('r', encoding='utf-8-sig', newline='') as stream:
        rd=csv.DictReader(stream)
        if not rd.fieldnames or len(set(rd.fieldnames)) != len(rd.fieldnames):
            raise ValueError(file.name+' header')
        return list(rd)

def asvalue(s):
    if s in ('True','False'):
        return s=='True'
    if s=='':
        return None
    try:
        x=float(s)
        if not math.isfinite(x):
            raise ValueError(f'Non-finite field: {s}')
        return x
    except ValueError:
        if s.lower() in ('nan','inf','-inf','infinity'):
            raise
        return s

@lru_cache(None)
def rows(name):
    return [{k:asvalue(v) for k,v in r.items()} for r in records(DATA/(name+'.csv'))]

def by(name, **kw):
    return [r for r in rows(name) if all(r[k]==v for k,v in kw.items())]

def one(name, **kw):
    q=by(name,**kw)
    check(len(q)==1, f'unique row in {name} at {kw}')
    return q[0]

def total(r,key):
    return math.fsum(v[key] for v in r)

def amount(r,key,last=2060,first=2030):
    return math.fsum(v['w']*v[key] for v in r if first<=v['year']<=last)

def gap(L,U):
    return 100*(U-L)/U

def arithmetic():
    global WHERE
    code_files=ROOT/'SHA256SUMS.txt'
    if code_files.exists():
        for line in code_files.read_text(encoding='utf-8').splitlines():
            h,rel=line.split('  ',1)
            path=(ROOT/rel).resolve()
            check(path.is_relative_to(ROOT) and path.is_file(),'manifest '+rel)
            check(hashlib.sha256(path.read_bytes()).hexdigest()==h,'content '+rel)
    cat=records(ROOT/'catalogue.csv')
    check(len(cat)==len({p.name for p in DATA.glob('*.csv')}) and
          {r['file'] for r in cat}=={p.name for p in DATA.glob('*.csv')},'catalogue')
    columns=set()
    for row in cat:
        f=DATA/row['file']
        check(hashlib.sha256(f.read_bytes()).hexdigest()==row['sha256'],f.name)
        q=rows(f.stem)
        check(len(q)==int(row['rows']) and len(q)>0 and None not in q[0],f.name+' length')
        columns.update((f.name,c) for c in q[0])
    dd=ROOT/'data_dictionary.csv'
    if dd.exists():
        fields=records(dd)
        check({(r['file'],r['column']) for r in fields}==columns and len(fields)==len(columns),'dictionary coverage')
    print(f"Inventory: {len(cat)} CSV files, {sum(int(r['rows']) for r in cat):,} records and {len(columns):,} documented fields")
    WHERE='calibration'
    v=rows('tiers')
    close(total(v,'lines'),1545)
    cap=total(v,'capacity_Mtpa')
    output=total(v,'output_Mt')
    close(total(rows('initial_output'),'clinker_Mt'),output)
    close(sum(r['heat_kgce_per_t']*r['capacity_Mtpa'] for r in v)/cap,105)
    close(sum(r['heat_kgce_per_t']*r['output_Mt'] for r in v)/output,104.9026650653)
    for item in v:
        close(item['fuel_t_per_t'],2.6604*item['heat_kgce_per_t']/1000)
    close(100*output/cap,61.29,tol=.005)
    close(100*output/cap*310/365,52.05,tol=.005)
    close(total(rows('capacity_check'),'design_Mtpa'),1774.88578)
    close(total(rows('capacity_check'),'operating_Mtpa'),1637.1)
    for key in ('B','A','H'):
        for item in rows('capacity_check'):
            close(max(item[key+'_2030_Mtpa']-item['operating_Mtpa'],0),item[key+'_excess_Mtpa'])
    path=rows('pathways')
    base=one('annual',job='B',year=2025)
    close(base['tsr'],.05)
    close(base['q'],output)
    close(base['capacity'],cap)
    close(total(path,'weights_yr'),35)
    for x in path:
        yr=x['year']
        close(x['reference_Mt'],x['central_cement_Mt']*.647826*.799423679,tol=.0001)
        close(x['discounted_weights_yr'],x['weights_yr']*1.05**(2025-yr))
        reg=by('regional_inputs',year=yr)
        check(len(reg)==31,'regional rows')
        close(total(reg,'cement_weight'),1)
        close(total(reg,'cement_market_Mt'),x['central_cement_Mt'])
        f=one('fuel_inputs',year=yr)
        close(total(reg,'biomass_Mtce'),f['biomass_pool'])
        close(total(reg,'RDF_Mtce'),f['RDF_pool'])
        close(.55+.15*f['RDF_maturity'],f['RDF_access'])
    supply=rows('fuel_basis')
    check(len(supply)==30,'kiln provinces')
    close(100*.5*total(supply,'Wang_S5_EJ')/total(supply,'Wang_S4_EJ'),5.5)
    compare=100*.5*total(supply,'Wang_S5_EJ')*1000/(total(supply,'agri_2020_PJ')+total(supply,'forestry_2020_PJ'))
    close(compare,5.736090467)
    for item in supply:
        ag=item['agriculture_Mt']*14.378437994763293
        wf=ag/(ag+19.5*item['forestry_Mt'])
        close(wf,item['agri_weight'])
        for cat in ('agri','forestry'):
            v0=item[cat+'_2020_PJ'];v1=item[cat+'_2050_PJ']
            close(item[cat+'_growth'],round(v1/v0,6) if v0>0 else 1.969710)
        growth=wf*item['agri_growth']+(1-wf)*item['forestry_growth']
        for t in rows('fuel_inputs'):
            yr=t['year']
            step=min(1.,(yr-2020)/30.) if yr>2025 else 0.
            expected=.5*item['Wang_S5_EJ']*1000/29.3076*t['biomass_maturity']*(1+step*(growth-1))
            waste=max(0,item['waste_collected_Mt']-item['waste_incinerated_Mt'])*.12*t['RDF_access']
            observed=one('regional_inputs',province=item['province'],year=yr)
            close(expected,observed['biomass_Mtce'])
            close(waste,observed['RDF_Mtce'])
    budget=.60*sum(x['weights_yr']*x['reference_Mt'] for x in path)
    cap60=.10*one('pathways',year=2025)['reference_Mt']
    close(budget,12214.8427668)
    close(cap60,87.67834429459)
    print(f'2025 clinker {output:.3f} Mt, direct emissions {base["accounted"]:.3f} Mt CO2. Budget {budget/1000:.6f} Gt CO2, terminal cap {cap60:.6f} Mt/year.')
    WHERE='annual balances'
    allcases=rows('cases')
    check(len(allcases)==55 and len({r['key'] for r in allcases})==55,'two principal rules plus 53 changes')
    annual=defaultdict(list)
    for x in rows('scenario_years'):
        k=x['key']
        annual[k,x['role']].append(x)
        close(x['q'],x['cement_Mt']*x['clinker_ratio'],k)
        close(x['utilization'],x['q']/x['capacity'],k)
        close(x['tsr'],x['af_supply']/x['heat'],k)
        close(x['heat']-x['af_bio']-.5*x['wst'],x['co2_fuel']/2.6604,k)
        close(x['af_supply'],x['af_bio']+x['wst'],k)
        close(x['physical'],x['f_p_dsa']+x['f_p_eor'],k)
        close(x['physical'],x['captured']+x['bio_captured']+x['rdf_captured'],k)
        close(x['co2_total'],x['co2_process']+x['co2_fuel'],k)
        close(x['co2_net'],x['co2_total']-x['captured']+.1*x['fossil_eor']-x['credit'],k)
        close(x['accounted'],x['co2_net']+x['utility'],k)
        if k in ['n','wn']:
            close(x['credit'],0)
        check(x['credit']<=x['bio_captured']+TOL and x['physical']<=x['k_ccs']+TOL,k+' capture capacity')
        close(x['w'],2.5 if x['year'] in [2025,2060] else 5)
        close(x['pv'],x['w']*1.05**(2025-x['year']))
        check(x['y']>=x['z'] and x['tsr']<=.600001 and x['accounted']<1e4,k+' active count and heat')
    for (k,role),v in annual.items():
        check([d['year'] for d in v]==list(range(2025,2061,5)),(k,role,'years'))
        check(v[-1]['accounted']<=cap60+TOL,(k,role,'terminal'))
        bc={'w':budget*7/6,'wn':budget*7/6,'relhi':15024.367,'rello':10694.667}.get(k,budget)
        check(amount(v,'accounted',first=2025)<=bc+.001,(k,role,'budget'))
    WHERE='comparisons'
    flag=Counter()
    for r in allcases:
        k=r['key']
        fuel=annual[k,'Fuel reference']
        p=annual[k,'Plan']
        q=annual[k,'Implementation']
        close(gap(r['L1_bn'],r['U1_bn']),r['gap1_pct'],k)
        close(gap(r['L4_bn'],r['chosen_plan_U_bn']),r['chosen_plan_gap_pct'],k)
        for f,x in zip(fuel,p):
            for key in ('q','af_bio','wst'):
                close(f[key],x[key],(k,key),tol=.00015)
        close(amount(p,'af_supply'),r['planned_Mtce'],k)
        flag[r['timing']]+=1
        if k=='hg':
            check(not q and r['status']=='certified infeasible' and r['loss_L_bn'] is None and r['loss_U_bn'] is None,'hg masked')
            continue
        check(len(q)==8 and r['status']=='verified',k)
        for before,after in zip(p,q):
            for s in ('y','r','capacity','q'):
                close(before[s],after[s],(k,s))
        close(gap(r['L5_bn'],r['U5_bn']),r['gap5_pct'],k)
        for side,ix,iy in [('L','L5_bn','U1_bn'),('U','U5_bn','L1_bn')]:
            val=r[ix]-r[iy]
            close(val,r['loss_'+side+'_bn'],k)
            close(100*val/r[iy],r['loss_'+side+'_pct'],k)
            close(1000*val/amount(q,'q'),r['loss_'+side+'_CNY_per_t'],k)
        close(r['L5_bn']-r['chosen_plan_U_bn'],r['correction_L_bn'],k)
        close(r['U5_bn']-r['fixed_plan_L_bn'],r['correction_U_bn'],k)
        close(r['removed']+r['gained'],r['symmetric_count'],k)
        close(fuel[-1]['y']-r['removed']+r['gained'],q[-1]['y'],k)
        close(100*r['capacity_removed_Mtpa']/r['capacity_ref_Mtpa'],r['displaced_pct'])
        close(100*(r['capacity_added_Mtpa']+r['capacity_removed_Mtpa'])/r['capacity_ref_Mtpa'],r['symmetric_pct'])
        close(r['realized_Mtce'],amount(q,'af_supply'),k)
        close(r['after_loss_pct'],100*(1-r['realized_Mtce']/r['planned_Mtce']),k)
        close(r['undelivered_pct'],100*(1-r['delivered_as_planned_Mtce']/r['planned_Mtce']),k)
        check(r['realized_Mtce']<=r['heat_bound_Mtce']+.0001,k+' joint heat bound')
        check(r['loss_L_bn']>0 and r['after_loss_pct']>0,k+' selected portfolio')
        for col,tag,sgn in [('physical','extra_physical_capture_Mt',1),('co2_total','gross_before_capture_change_Mt',1),
                            ('af_bio','bio_decline_Mtce',-1),('wst','RDF_decline_Mtce',-1),
                            ('credit','credit_decline_Mt',-1),('captured','additional_fossil_capture_Mt',1)]:
            close(sgn*(amount(q,col)-amount(p,col)),r[tag],(k,tag))
        close(amount(p,'physical',2045),r['planned_early_Mt'])
        close(amount(q,'physical',2045),r['replay_early_Mt'])
        close(r['replay_early_Mt']-r['planned_early_Mt'],r['early_change_Mt'])
        lim=one('timing',key=k,basis_points=10)
        close(lim['increment_lower'],r['increment_lower'])
        status='increase' if lim['required'] else 'both zero feasible' if lim['zero_witness'] else 'unresolved'
        check(status==r['timing'],k+' timing')
    check(flag==Counter({'increase':44,'unresolved':6,'both zero feasible':4,'infeasible':1}),flag)
    ref=one('cases',key='S4Y')
    print('Timing through 2045 at 0.10%:',dict(flag))
    print(f"Spatial gap {ref['gap1_pct']:.6f}%, pooled commitment loss before outward rounding {ref['loss_L_bn']:.6f} to {ref['loss_U_bn']:.6f} billion CNY")
    WHERE='aggregate reconciliation'
    for st in rows('stages'):
        close(st['gap_pct'],gap(st['L_bn'],st['U_bn']))
        close(st['assigned_gap_pct'],gap(st['L_bn'],st['assigned_cost_bn']))
    for c in rows('contracts'):
        r=one('annual',job=c['contract'],year=c['year'])
        key='af_bio' if c['fuel']=='biomass' else 'wst'
        close(c['use_ktce'],1000*r[key])
        close(c['kgce_per_t_clinker'],c['use_ktce']/r['q'])
        close(c['bill_thousand_CNY'],c['delivered_CNY_per_tce']*c['use_ktce'])
        close(c['period_years']*r[key],c['cumulative_quantity_Mtce'])
    for c in rows('coal'):
        close(c['coal_bill_bn']+c['AF_bill_bn'],c['full_fuel_bn'])
        close(c['full_fuel_bn']-c['objective_increment_bn'],c['add_back_bn'])
        close(c['add_back_bn'],c['add_back_verified_bn'])
        close(c['required_Mt']*(1-c['efficiency'])*c['mean_heat_tce_per_t']*c['coal_rate']*c['pv']/1000,c['add_back_bn'])
    for r in rows('cost_ledgers'):
        close(r['base_raw_bn'],r['constant_bn']+r['observed_2025_trade_bn'])
        flows='capacity_operation renewal_gross renewal_residual early_exit high_load dispatch_fuel product_transport AF_capital AF_handling AF_delivered_purchase avoided_coal capture_capital capture_residual capture_reconnect capture_fixed_OM capture_variable_OM DSA_shipping_storage EOR_shipping_storage'.split()
        close(math.fsum(r[k+'_bn'] for k in flows),r['sum_bn'])
        close(r['sum_bn']+r['base_raw_bn'],r['recomputed_bn'])
    for port,comp in set((r['portfolio'],r['comparator']) for r in rows('cost_components')):
        vv=by('cost_components',portfolio=port,comparator=comp)
        close(total(vv,'delta_bn'),vv[0]['total_delta_bn'])
        close(total(vv,'delta_bn'),one('cost_ledgers',job='Implement '+port)['recomputed_bn']-one('cost_ledgers',job=comp)['recomputed_bn'])
    for cc in rows('carbon_change'):
        close(cc['biomass_displacement']+cc['rdf_displacement']+cc['no_AF_gross_change'],cc['gross_change'])
        close(cc['gross_change']+cc['credit_decline'],cc['fossil_capture_change'])
        close(cc['fossil_capture_change']+cc['bio_capture_change']+cc['rdf_biogenic_change'],cc['physical_change'])
        close(cc['early_physical']+cc['late_physical'],cc['physical_change'])
        close(sum(cc['variable_OM_'+s+'_bn'] for s in ('volume','timing','scale')),cc['variable_OM_total_bn'])
    for r in rows('cost_denominators'):
        close(100*r['loss_L_bn']/r['spatial_U_bn'],r['relative_L_pct'])
        close(100*r['loss_U_bn']/r['spatial_L_bn'],r['relative_U_pct'])
    for r in rows('assignment'):
        close(sum(r[t] for t in ['competition_Mtce','standalone_shortfall_Mtce','delivered_Max_Mtce']),r['planned_Mtce'])
    for r in rows('reassignment'):
        close(r['exact_schedules']+r['reassignment_within_province'],r['same_province_prescriptions'])
        close(r['same_province_prescriptions']+r['change_province_of_burn'],r['same_national_prescriptions'])
        close(r['same_national_prescriptions']+r['move_production'],r['annual_caps_free_production'])
        close(r['annual_caps_free_production']+r['release_annual_caps'],r['unmatched_max'])
        check(r['real_use']<=r['unmatched_max']+.00015,'physical delivery')
    for r in rows('market'):
        for lower,upper in [('new','new_loss'),('transfer','transfer_loss')]:
            close(r[lower+'_cost_L']-r['minimum_system_U'],r[upper+'_L'])
            close(r[lower+'_cost_U']-r['minimum_system_L'],r[upper+'_U'])
        if r['key']!='S4Y':
            close(r['transfer_cost_L']-r['new_cost_U'],r['transfer_minus_new_L'])
            close(r['transfer_cost_U']-r['new_cost_L'],r['transfer_minus_new_U'])
    WHERE='geography'
    geo=rows('provinces')
    for k,v in [('only_G1','removed'),('only_G5','gained'),('removed_Mtpa','capacity_removed_Mtpa'),('added_Mtpa','capacity_added_Mtpa'),
                ('short_vs_plan','bio_decline_Mtce'),('capture_change','extra_physical_capture_Mt'),('P_all_fuel_Mtce','planned_Mtce'),('G5_all_fuel_Mtce','realized_Mtce')]:
        close(total(geo,k),ref[v]+(ref['RDF_decline_Mtce'] if k=='short_vs_plan' else 0),k)
    for k in ('national_grid','yunnan_grid'):
        grid=rows(k)
        place=geo if k=='national_grid' else by('provinces',province='Yunnan')
        for x in grid:
            close(x['B_only']-x['A_only'],x['balance'])
            check(x['B_only']+x['A_only']+x['shared']<=x['supply']+TOL,'grid exclusivity')
        for p in ('A','B'):
            close((total(grid,p+'_only')+total(grid,'shared'))/1000,total(place,'bio_coverage_2060_'+p),k)
    close(total(rows('national_grid'),'cumulative_diff')/1000,one('access_loss',reference='B',replay='A',fuel='bio')['net_loss'])
    for r in rows('origins')+rows('origin_years'):
        close(r['left_unique']+r['left_common'],r['left_total'])
        close(r['right_unique']+r['right_common'],r['right_total'])
        close(r['net_unique']+r['change_common'],r['difference'])
        check(r['net_unique_L']-TOL<=r['net_unique']<=r['net_unique_U']+TOL,'source bounds')
    for r in rows('geography'):
        close(r['lines_1']+r['lines_2']-2*r['shared_2060'],r['different_2060'])
        for k in ['output','capture']:
            close(r[k+'_line_pct'],100*r[k+'_line_Mt']/r['common_'+k+'_Mt'])
            check(r[k+'_province_Mt']<=r[k+'_line_Mt']+TOL,'aggregation')
        if r['second_minus_first_L_bn'] is not None:
            close(r['second_minus_first_L_bn'],r['cost2_L_bn']-r['cost1_U_bn'])
            close(r['second_minus_first_U_bn'],r['cost2_U_bn']-r['cost1_L_bn'])
    for q in rows('portfolios'):
        close(q['cap_only_l']+q['cap_only_r'],q['cap_xor'])
        close(q['lines_l']+q['lines_r']-2*q['shared'],q['count_xor'])
        check(q['cap_after_province_net']<=q['cap_after_site_net']+TOL<=q['cap_xor']+2*TOL,'netting')
    for r in rows('coverage'):
        close(r['renewed_only']+r['reachable_without_renewed'],r['reachable'])
        close(r['reachable_with_base']-r['lost_since_base'],r['reachable'])
        check(r['observed']<=r['reachable']+TOL,'source coverage')
    for r in rows('turnover'):
        close(r['reported_close_count'],r['prior_base_removals']+r['post_base_exits'])
        close(r['net_reduction_Mtpa'],r['beginning_Mtpa']-r['operating_Mtpa'])
        close(r['output_Mt']/r['operating_Mtpa'],r['weighted_load'])
    for r in rows('common_lines'):
        close(r['shared_Mtpa']/r['union_Mtpa'],r['jaccard'])
        close(r['union_count']-r['shared_count'],r['partial_count'])
    for label,n,both,other in [('BA',51,36,1),('BAage',13,9,None)]:
        vv=by('first_divergence',label=label)
        check(len(vv)==n,label)
        check(sum(min(d['G_delta_joint_heat'],d['P_delta_joint_heat'])>1e-5 for d in vv)==both,'paired comparison')
        if other is not None:
            check(sum(max(d['G_delta_joint_heat'],d['P_delta_joint_heat']) < -1e-5 for d in vv)==other,'paired comparison')
    WHERE='utilities and storage'
    for d in rows('energy'):
        m=d['physical_Mt']
        close(m*3.78,d['heat_PJ'])
        close(m*.535/3.6,d['electric_TWh'])
        close(d['heat_PJ']*.96/.9,d['gas_PJ'])
        close(d['heat_PJ']*.96/(3.6*.95),d['electric_steam_TWh'])
        close(.1*(d['electric_TWh']+d['electric_steam_TWh']),d['clean_electric'])
        for fld,i in [('clean_gas',.10),('historic_gas',.5306)]:
            close(d['gas_PJ']*.0561+i*d['electric_TWh'],d[fld])
        close((.076*d['product_road_Mtkm']+.020*d['product_water_Mtkm'])/1000,d['product_footprint_MtCO2e'])
    for r in rows('utilities'):
        close(r['physical']*r['intensity_t_per_t'],r['utility_total'])
        close(r['scope_total']-budget,r['cumulative_excess_Mt'])
        close(r['terminal']-cap60,r['terminal_excess_Mt'])
    for r in rows('utility_path'):
        close(r['optimistic_lower_Mt']-cap60,r['excess_lower_Mt'])
        check(r['excludes_replay']==(r['optimistic_lower_Mt']>cap60),'terminal lower bound')
        close(r['direct_LP_Mt'],r['grouped_LP_Mt'])
    for r in rows('utility_exclusion'):
        check(r['physical_minimum_Mt']>cap60,'exclusion across plans')
        close(r['physical_minimum_Mt']-cap60,r['minimum_excess_Mt'])
    for r in rows('utility_threshold'):
        close((r['impossible_at_or_above']-.0561*3.78*.96/.9)*3.6/.535,r['grid_exclusion_kg_kWh'])
        check(r['terminal_floor_at_exclusion']>cap60>r['achieved_2060'],'feasibility bracket')
    for r in rows('storage'):
        if r['total_active_hosts']:
            close(r['existing_bn']-r['full_optimum_bn'],r['difference_bn'])
            close(r['existing_haul_bn']+r['existing_storage_bn'],r['existing_bn'])
            an=by('injection',key=r['key'],kind=r['kind'])
            close(total(an,'at_limit'),r['annual_cap_hits'])
            check(r['max_stock_util']<=1+TOL,'cumulative use')
    WHERE='robustness'
    for c in rows('set_loss'):
        close(c['signed_bn'],c['implement_L_bn']-c['geographic_U_bn'])
        close(c['regret_L_bn'],max(0,c['signed_bn']))
    for c in rows('set_physical'):
        close(c['signed_heat_gap'],c['minimum_free_heat']-c['maximum_restored_heat'])
    for r in rows('commitments'):
        close(r['regret_L_bn'],max(0,r['L_bn']-r['global_U_bn']))
        close(r['regret_U_bn'],r['U_bn']-r['global_L_bn'])
    for k in ('A','N'):
        p=sorted(by('commitments',prior=k),key=lambda i:i['until'])
        check(all(i['L_bn']<=j['L_bn']+TOL and i['U_bn']<=j['U_bn']+TOL for i,j in zip(p,p[1:])),k+' nesting')
    e=Counter(r['portfolio'] for r in rows('eligibility') if r['decision']=='exists')
    check(len(e)==8 and sum(v==2 for v in e.values())==7,'joint support')
    for r in rows('flexibility'):
        check(r['range_lower']-TOL<=r['witness_lower']<=r['witness_upper']<=r['range_upper']+TOL,'dispatch interval')
    for r in rows('timing'):
        check(r['required']==(r['increment_lower']>.001),'strict increase')
    print('Successful checks:',dict(tests))
    print('PASS. These checks test exported values and identities, not solver optimality, sampling error or future plant behavior.')

if __name__=='__main__':
    arithmetic()
