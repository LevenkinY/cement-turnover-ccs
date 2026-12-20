"""Reported pairs for the main controls and all declared sensitivity cases.
Original Chinese units are retained in the intermediate ledger. A second set of columns
in billions of CNY is supplied for the paper. A proven infeasibility has no monetary loss."""
from effects import *
HEADINGS=['需求与预算','产能调整','资源覆盖与热替代','燃料费用','捕集与封存','供能边界','水泥市场','交叉检验']
def read(folder,name):return pd.read_csv(folder/(name+'.csv'),keep_default_na=False)
def base_inputs():
    d=pd.read_csv(W/'docs/control_definitions.tsv',sep='\t').set_index('key')
    assert list(d.index)==KEYS
    definitions=[('S4Y','主对照','National pool','全国共享池','年度分燃料同量同价，允许跨窑集中'),
        ('S4N','主对照','Output-proportional','按实际熟料均配','与全国池使用同一 B 量价，逐年逐线每吨熟料分得相同的两类燃料热量')]
    for (_,line),heading in zip(GROUPS,HEADINGS):
        for k in line.split():definitions.append((k,heading,d.loc[k,'图例'],d.loc[k,'中文名称'],d.loc[k,'识别问题']))
    return definitions
def board(folder,strict=False):
    pairs=read(folder,'pairs').set_index('series')
    selected=read(folder,'sensitivity').set_index('key')
    limits=read(folder,'physics').set_index('series')
    changes=read(folder,'capture_changes').set_index(['series','contrast'])
    cost=read(folder,'cost_changes').set_index(['series','contrast'])
    endpoints=read(folder,'summary_by_point').set_index('job')
    s=read(folder,'infeasible')
    untreated=read(folder,'pending_replays')
    selected_schedule={k:row.series for k,row in selected.iterrows()}
    selected_schedule.update(S4Y='Y',S4N='N')
    result=[];regret=[];costrows=[];anchor=[];exposed=[]
    incumbent=pairs.loc['Y'];ev=Evidence(folder)
    for i,(key,group,label,cn,motive) in enumerate(base_inputs()):
        mid=key in ('S4Y','S4N');real='B' if mid else joint(key)
        tag=('check_Y' if key=='S4Y' else 'check_N') if mid else plan(key)
        p=ev.expense(tag);g=ev.expense(real)
        main='B' if mid else joint(key)
        head=dict(ordinal=i,key=key,group=group,short_EN=label,description=cn,design=motive,physical=real,planner=tag)
        if g and main in ev.points.index:
            f=information(main)
            head.update(anchor=main,S1_lower=g.lo,S1_upper=g.hi,L1=g.L,U1=g.U,gap1_pct=g.gap,anchor_value=f['obj']/1.e5,
                        actual_anchor_gap_pct=delta(f['obj']/1.e5,g.L),anchor_excess_over_best=f['obj']/1.e5-g.U)
            mv=movement(main,g.hi,key)
            ex=dict(key=key,anchor=main,best=g.hi,fixed_ref=f['obj']/1.e5,current_best=g.U,
               reference_above_best_pct=100.*(f['obj']/1.e5-g.U)/g.U,full_gap_pct=g.gap,
               reference_gap_pct=delta(f['obj']/1.e5,g.L),terminal_symmetric_difference=mv[-1]['y_xor'])
            ta=pd.read_csv(OUT/main/'AF.csv').set_index(['year','fuel'])
            tb=pd.read_csv(OUT/g.hi/'AF.csv').set_index(['year','fuel'])
            assert ta.index.equals(tb.index) and len(ta)==14
            for field in ('ktce','price','actual_km'):
                den=ta[field].where(ta[field].abs()>1.e-6)
                ex[field+'_max_abs_pct']=100.*(tb[field]/den-1.).abs().max()
            ex['quantity_change_Mtce']=total(g.hi)['af_supply']-total(main)['af_supply']
            anchor.append(ex)
            for idx,v in ta.iterrows():
                year,fuel=idx;q=tb.loc[idx]
                exposed.append(dict(key=key,anchor=main,best=g.hi,year=year,fuel=fuel,
                    issued_ktce=v.ktce,best_ktce=q.ktce,issued_price=v.price,best_price=q.price,
                    issued_mean_km=v.actual_km,best_mean_km=q.actual_km,issued_bill_kCNY=v.bill_kCNY,best_bill_kCNY=q.bill_kCNY))
        if p:head.update(planner_best=p.hi,planner_lower=p.lo,L4=p.L,U4=p.U,free_plan_gap_pct=p.gap)
        if key in selected_schedule:
            series=selected_schedule[key]
            row=pairs.loc[series]
            assert row.planner==tag and row.real==real and row.anchor==main
            assert p and g and abs(row.global_U-g.U)<1.e-6
            if not mid:
                options=pairs[pairs.planner==tag]
                assert abs(options.plan_U.min()-row.plan_U)<1.e-6
                # A frozen-reference reverse solve or a preparatory start cannot displace an
                # actual planner. Any cheaper unpaired free candidate is an outstanding issue.
                for late in untreated[untreated.planner==tag].itertuples():
                    if strict:raise AssertionError(('pending',tag,late.source,late.why))
            phy=limits.loc[series];cc=changes.loc[series,'correction']
            assert phy.plan==row.plan and phy.replay==row.replay
            assert phy.prepared_for==row.plan_path==pathr(row.replay)
            ca=cost.loc[series,'paired_vector'];cp=cost.loc[series,'correction'];cr=cost.loc[series,'fixed_assets']
            close([cp.net,ca.net],[row.correction_point,row.regret_point],.00001)
            close(total(main)['af_supply'],row.AF_P,.0001)
            close([row.bio_P,row.rdf_P],[total(main)['af_bio'],total(main)['wst']],.0001)
            assert row.regret_L>=0. and row.regret_U+.00001>=row.regret_L
            assert row.AF_G<=phy.heat_bound+1.e-5
            assert phy.required_capture_to_2045<=row.capture2045_G+.001
            z=dict(head,status='verified',series=series,plan=row.plan,replay=row.replay,
                 chosen_plan_U=row.plan_U,chosen_plan_gap_pct=row.plan_global_gap_pct,fixed_plan_gap_pct=row.plan_fixed_gap_pct,
                 fixed_plan_L=row.plan_L,L5=row.replay_L,U5=row.replay_U,gap5_pct=row.gap5_pct,
                 lower5_source=row.replay_bound,loss_L=row.regret_L,loss_U=row.regret_U,width=row.regret_U-row.regret_L,
                 loss_L_bn=row.regret_L/10.,loss_U_bn=row.regret_U/10.,loss_L_pct=row.regret_low_pct,loss_U_pct=row.regret_high_pct,
                 loss_L_CNY_per_t=row.regret_low_CNY_per_t,loss_U_CNY_per_t=row.regret_high_CNY_per_t,
                 correction_L=row.correction_L,correction_U=row.correction_U,correction_incumbents=row.correction_point,
                 vs_ref_locked_L=row.fixed_G_L,vs_ref_locked_U=row.fixed_G_U,vs_ref_candidates=row.regret_point,
                 ref_lock_gap_pct=row.ref_self_gap_pct,ref_self_solution=row.ref_self_Usource,
                 active_reference=row.first_lines_2060,active_chosen=row.second_lines_2060,removed=row.y_first_2060,
                 gained=row.y_second_2060,symmetric_count=row.y_xor_2060,capacity_ref_Mtpa=row.first_Mtpa_2060,
                 capacity_removed_Mtpa=row.y_first_Mtpa_2060,capacity_added_Mtpa=row.y_second_Mtpa_2060,
                 displaced_pct=100.*row.displaced_share_first_capacity_2060,symmetric_pct=100.*row.xor_share_first_capacity_2060,
                 planned_Mtce=row.AF_P,delivered_as_planned_Mtce=phy.direct_deliverable_Mtce,undelivered_pct=phy.unserved_pct,
                 heat_bound_Mtce=phy.heat_bound,unrecoverable_pct=phy.unrecoverable_pct,realized_Mtce=row.AF_G,
                 after_loss_Mtce=row.AF_reduction,after_loss_pct=row.AF_short_pct,
                 distance_from_max_Mtce=phy.nominal_upper_slack,actual_over_frozen_Mtce=phy.excess_over_frozen,
                 bio_decline_Mtce=row.bio_P-row.bio_G,RDF_decline_Mtce=row.rdf_P-row.rdf_G,
                 credit_decline_Mt=row.credit_reduction,extra_physical_capture_Mt=row.capture_extra,
                 planned_early_Mt=row.capture2045_P,required_early_Mt=phy.required_capture_to_2045,
                 replay_early_Mt=row.capture2045_G,early_change_Mt=row.capture2045_G-row.capture2045_P,
                 required_advance_Mt=phy.required_capture_to_2045-row.capture2045_P,plan_50Mt=row.first_mass_P,
                 replay_50Mt=row.first_mass_G,terminal_slack_Mt=row.terminal_slack_G,budget_slack_Mt=row.budget_slack_G,
                 gross_before_capture_change_Mt=cc.gross_change,additional_fossil_capture_Mt=cc.fossil_capture_change,
                 bio_capture_change_Mt=cc.bio_capture_change,rdf_bio_capture_change_Mt=cc.rdf_biogenic_change,
                 plant_duty_change=cc.variable_OM_total,plant_volume_effect=cc.variable_OM_volume,
                 plant_time_effect=cc.variable_OM_timing,plant_scale_effect=cc.variable_OM_scale,
                 freight_delta_plan=cp.product_transport,freight_delta_asset=cr.product_transport,freight_delta_reference=ca.product_transport,
                 chosen_y_r=row.plan_path,reference_y_r=row.source_path)
            if mid:
                if series=='Y':L=U=0.
                else:L=row.replay_L-incumbent.replay_U;U=row.replay_U-incumbent.replay_L
            else:L=row.regret_L-incumbent.regret_U;U=row.regret_U-incumbent.regret_L
            z.update(loss_change_L=L,loss_change_U=U,
                     versus_Y=('reference' if series=='Y' else 'larger' if L>1.e-6 else 'smaller' if U< -1.e-6 else 'unresolved'))
            regret.append(dict(key=key,series=series,each_positive=row.regret_L>1.e-5,dL=L,dU=U,
                    separated=z['versus_Y'],fuel_lower_shortfall=phy.unrecoverable_pct,
                    early_change=z['early_change_Mt'],strict_advance_for_this_plan=z['required_advance_Mt']>.001,
                    planner_in_010=row.plan_global_gap_pct<=.1,replay_in_010=row.gap5_pct<=.1))
            for title,rec in [('correction',cp),('versus_reference_assets',cr),('versus_frozen_vector',ca)]:
                costrows.append(dict(key=key,series=series,contrast=title,**rec.to_dict()))
        elif key=='hg' and len(s):
            q=s.loc[s.plan_U.idxmin()];assert q.planner==tag and q.physical==real and q.shortfall_lower>0.
            assert q.proof_path==p.path_sha
            z=dict(head,status='certified infeasible',plan=q.job,chosen_plan_U=q.plan_U,
                chosen_plan_gap_pct=q.plan_global_gap_pct,planned_Mtce=q.plan_AF,chosen_y_r=q.proof_path,
                best_case_terminal_L=q.true_given_plan_L,terminal_cap=q.terminal_limit,strict_excess_L=q.shortfall_lower)
        else:
            if strict:raise ValueError(('missing',key))
            z=dict(head,status='pending')
        result.append(z)
    data=pd.DataFrame(result)
    assert len(data)==2+len(KEYS) and data.key.is_unique
    if strict:
        assert data.status.value_counts().to_dict()=={'verified':1+len(KEYS),'certified infeasible':1}
        bad=data.status!='verified'
        assert data.loc[bad,['loss_L','loss_U','gap5_pct','U5','realized_Mtce']].isna().all().all()
        assert all(read(folder,f).empty for f in ['pending_replays','pending_sensitivity','pending_checks'])
    for k,q in [('review_cases',data),('interval_differences',regret),('paired_cost_components',costrows),
                ('frozen_anchor_checks',anchor),('frozen_price_quantity',exposed)]:output(q,folder,k)
    b=data[data.status=='verified'];print('paired',len(b),'outside',data.status.value_counts().to_dict(),
        'loss sign',sum(b.loss_L>0.),'actual shortfall',sum(b.after_loss_pct>0.),'above ceiling',sum(b.unrecoverable_pct>0.),flush=True)
if __name__=='__main__':board(Path(sys.argv[1]),'strict' in sys.argv[2:])
