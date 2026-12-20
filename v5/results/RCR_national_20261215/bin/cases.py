"""Scenario identifiers link native v5 S1 and S4 inputs to a unique job prefix."""
from pathlib import Path
import json
names={'w':'wide_budget','n':'no_credit','x':'no_exit_limit','hi':'s2_slow_ordered','lo':'s3_deep_ordered',
       'rad':'short_radius','ce':'clean_electric','cg':'clean_gas','hg':'historic_gas',
       'yr10':'ccs_10','stat':'static_w5','bhalf':'bio_competition','rhalf':'rdf_competition',
       'inv':'af_high','coal':'coal_rising','initial':'no_inheritance','eq':'price_parity','tech':'af_ceiling',
       'learn':'ts_learning','old':'compact_graph','mix':'mixed30','drop':'coverage','rdf':'wastegrid','rd':'wastegrid_coverage',
       'yr15':'ccs_15','tilt':'base_tilt','late':'late_renewal','cal35':'calendar35','hload':'no_load_penalty',
       'r30':'road030','r50':'road050','m29':'market29','road':'mainland_road','b75':'bio75','r30km':'rdf30'}
names.update(lihigh='demand_li_high',bth10='pmsfd_ten',flat='share2030',relhi='relative_slow',
    rello='relative_deep',blend='slow_blending',u10='floor10',u40='floor40',noTV='no_terminal')
names.update(ccslow='capture_slow',ccfast='capture_fast')
names.update(gem='external_operations',pms='historic_share')
names.update(ab30='biomass_heat30',well26='lower_injection')
names.update(xhi='unpaced_slow',xlo='unpaced_deep',wn='wide_without_credit')
def joint(code):return names[code]+('' if code in ('hi','lo') else '_joint')
def plan(code):return names[code]+'_source'
def lpname(code):return code+'lp' if code in ('w','n','x') else code+'L'
def propname(code):return 'a'+code if code in ('w','n','x') else code+'A'
def basejobs(code):return (code+'1',code+'s',code+'Fu',code+'Hi',code+'Alt',code+'AltF')
def anchor(code):return code+'yP'
def fixed(code):return code+'5'
central={'A':('B','A'),'P':('province_y_ordered','p1'),'S':('strict_y_ordered','s1'),
         'C':('matched_s4_cumulative_ordered','c1'),'U':('matched_s4_free_ordered','u1'),'T':('bridge_ordered','bridge0')}
