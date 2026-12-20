"""Separate changes in the national amount from changes in where the common amount occurs.
The unmatched common quantity is a distance between two vectors. It is not a movement of physical
equipment. All cumulative quantities sum annual common-quantity shifts, never cross-year matching."""
from panel import *
from itertools import product
@lru_cache(maxsize=9)
def frames(name):
    m=identifier(name)
    p=pd.read_csv((F0 if m=='B' else F/m)/'fleet.csv').set_index('plant_id').sort_index()
    rows=pd.read_csv(OUT/name/'lines.csv.gz')
    d=rows[rows.year>2025].set_index(['year','plant_id']).sort_index()
    assert len(d)==len(p)*7
    ix=pd.MultiIndex.from_product([YEARS[1:],p.index],names=['year','plant_id'])
    assert d.index.equals(ix)
    assert (p.province.to_numpy()==d.province.values.reshape(7,-1)).all()
    v=lambda k:d[k].values.reshape(7,-1)
    cap=p.cap_ktpa.to_numpy()[None,:]/1000.
    dx={'operating_lines':v('y'),'capacity_Mtpa':cap*v('y'),'newly_renewed_Mtpa':cap*v('r'),
        'clinker_Mt':v('q')/1000.,'biomass_Mtce':v('af_bio')/1000.,'RDF_Mtce':v('wst')/1000.,
        'all_fuel_Mtce':(v('af_bio')+v('wst'))/1000.,'CCS_design_Mtpa':v('k_ccs')/1000.,
        'captured_Mt':(v('f_p_dsa')+v('f_p_eor'))/1000.,'credit_Mt':v('credit')/1000.}
    assert all(a.min()>=-1.e-6 for a in dx.values())
    return p,dx
def scale(p):
    groups=[]
    for fields in [['province','longitude','latitude'],['province']]:
        ids=p.groupby(fields,dropna=False).ngroup().to_numpy()
        assert ids.min()==0
        cells=sp.csr_matrix((np.ones(len(p)),(ids,np.arange(len(p)))),shape=(int(ids.max()+1),len(p)))
        groups.append(cells)
    return groups
def moves(name,first,second,contrast):
    p,a=frames(first);u,b=frames(second)
    assert p[['province','latitude','longitude','cap_ktpa']].equals(u[['province','latitude','longitude','cap_ktpa']])
    groups=scale(p);details=[];aggregate=[]
    w=cal(first).query('year>2025').w.values
    for k,x in a.items():
        y=b[k];lost=np.maximum(x-y,0).sum(axis=1);gain=np.maximum(y-x,0).sum(axis=1)
        diff=y.sum(axis=1)-x.sum(axis=1);overlap=np.minimum(x,y).sum(axis=1)
        d=x-y;common=np.minimum(x.sum(axis=1),y.sum(axis=1))
        minimum=(abs(d).sum(axis=1)-abs(diff))/2.
        close(minimum,np.minimum(lost,gain),.00001);close(overlap+minimum,common)
        byplace,byprovince=[(abs(g@d.T).sum(axis=0)-abs(diff))/2. for g in groups]
        assert min((minimum-byplace).min(),(byplace-byprovince).min(),byprovince.min())>=-1.e-6
        if contrast=='correction' and k in ('operating_lines','capacity_Mtpa','newly_renewed_Mtpa'):
            assert max(abs(d).ravel())<=1.e-7
        record=dict(series=name,comparison=contrast,point_1=first,point_2=second,metric=k)
        vals=dict(first=x.sum(axis=1),second=y.sum(axis=1),net_change=diff,reference_only=lost,additional=gain,
                overlap=overlap,common_total=common,unmatched_at_line=minimum,unmatched_at_site=byplace,
                unmatched_at_province=byprovince,same_coordinates=minimum-byplace,within_province_other_site=byplace-byprovince)
        for j,year in enumerate(YEARS[1:]):
            details.append(dict(**record,year=year,**{field:max(0.,v[j]) if field!='net_change' else v[j] for field,v in vals.items()},
                unmatched_pct=100.*minimum[j]/common[j] if common[j]>1.e-5 else None))
        if k in ('operating_lines','capacity_Mtpa','CCS_design_Mtpa'):continue
        weight=np.ones(len(w)) if k=='newly_renewed_Mtpa' else w
        whole={field:weight@v for field,v in vals.items()}
        aggregate.append(dict(**record,**whole,
            unmatched_share_pct=100.*whole['unmatched_at_line']/whole['common_total'] if whole['common_total']>1.e-5 else None,
            unmatched_across_provinces_pct=100.*whole['unmatched_at_province']/whole['unmatched_at_line'] if whole['unmatched_at_line']>1.e-5 else None))
    return details,aggregate
def provinces(row,profile):
    # Summarize physical flows by kiln province. Geo supply is always charged to the original source province.
    p,x=frames(row.anchor);_,y=frames(row.replay);_,z=frames(row.plan)
    assert np.array_equal(z['operating_lines'],y['operating_lines'])
    info=js(PHY/profile/'evidence.json')
    raw=pd.read_csv(PHY/profile/'origin_blocks.csv')
    assert len(raw)==420
    cols=['reference_coverage','active_coverage','gross_lost','gross_added','lost_by2030','lost_by2040','unserved','competition',
        'one_host_coverage','shared_coverage','reserved_lost','planned','actual','pool']
    tab=raw[cols].mul(raw.w/1000.,axis=0).groupby([raw.province,raw.fuel]).sum()
    w=cal(row.anchor).query('year>2025').w.values
    areas=[]
    for zone in sorted(p.province.unique()):
        select=(p.province.to_numpy()==zone)
        a=x['operating_lines'][-1,select];b=y['operating_lines'][-1,select]
        c=x['capacity_Mtpa'][-1,select];d=y['capacity_Mtpa'][-1,select]
        out=dict(series=row.series,province=zone,anchor=row.anchor,plan=row.plan,replay=row.replay,
             active_G1=int(a.sum()),active_G5=int(b.sum()),only_G1=int(sum(a>b)),only_G5=int(sum(b>a)),
             capacity_G1=c.sum(),capacity_G5=d.sum(),removed_Mtpa=np.maximum(c-d,0).sum(),added_Mtpa=np.maximum(d-c,0).sum())
        for fuel,prefix in [('bio','biomass'),('wst','RDF')]:
            out.update({prefix+'_'+field:tab.loc[(zone,fuel),field] for field in cols})
        for role,u in [('G1',x),('P',z),('G5',y)]:
            for k in ('clinker_Mt','all_fuel_Mtce','credit_Mt','captured_Mt'):
                out[role+'_'+k]=w@u[k][:,select].sum(axis=1)
            out[role+'_capture_through_2045']=w[:4]@u['captured_Mt'][:4,select].sum(axis=1)
            out[role+'_installed_2060_Mtpa']=u['CCS_design_Mtpa'][-1,select].sum()
        close(out['P_all_fuel_Mtce'],out['biomass_planned']+out['RDF_planned'])
        close(out['G5_all_fuel_Mtce'],out['biomass_actual']+out['RDF_actual'])
        out['coverage_net_loss']=sum(out[f+'_gross_lost']-out[f+'_gross_added'] for f in ['biomass','RDF'])
        out['physical_use_decline']=out['G1_all_fuel_Mtce']-out['G5_all_fuel_Mtce']
        out['short_vs_plan']=out['P_all_fuel_Mtce']-out['G5_all_fuel_Mtce']
        out['capture_change']=out['G5_captured_Mt']-out['P_captured_Mt']
        out['credit_change']=out['G5_credit_Mt']-out['P_credit_Mt']
        areas.append(out)
    tab=pd.DataFrame(areas)
    assert len(tab)==30
    close(tab.removed_Mtpa.sum(),row.y_first_Mtpa_2060)
    close(tab.added_Mtpa.sum(),row.y_second_Mtpa_2060)
    close(tab.physical_use_decline.sum(),total(row.anchor)['af_supply']-row.AF_G)
    close(tab.short_vs_plan.sum(),row.AF_reduction)
    close(tab.capture_change.sum(),row.capture_extra)
    close(tab.biomass_gross_lost.sum(),info['bio_gross_lost'])
    return areas
def all_series(folder):
    p=pd.read_csv(folder/'pairs.csv',keep_default_na=False)
    idx=pd.read_csv(folder/'source_index.csv',keep_default_na=False).set_index('series')
    details=[];agg=[];area=[]
    for c in p.itertuples(index=False):
        assert c.series in idx.index
        for contrast,a,b in [('correction',c.plan,c.replay),('from_frozen_reference',c.anchor,c.replay),
                             ('from_self_reference',c.ref_self_Usource,c.replay)]:
            d,g=moves(c.series,a,b,contrast);details+=d;agg+=g
        area+=provinces(c,idx.at[c.series,'verified_name'])
    output(details,folder,'location_by_year');output(agg,folder,'location_integrated');output(area,folder,'provincial_mechanism')
    print('comparisons',len(p),'annual decompositions',len(details),'provinces',len(area))
if __name__=='__main__':all_series(Path(sys.argv[1]))
