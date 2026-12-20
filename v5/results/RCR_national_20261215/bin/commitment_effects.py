"""Regret of a fixed prefix and signed comparison to a prefix from another planning rule.
Re-use any admissible same-domain evidence, and never deduct two unrelated national bounds."""
from panel import *
def analyze(folder):
    b=Evidence(folder)
    s=b.points
    families=[]
    refs=['B','exactCenter']+[p[1] for p in endpoint_alts()[:1]]
    for tag,owners,years in [('B',['A','N'],[2030,2035,2040,2045,2050,2055,2060]),('B',refs,[2030]),
                (joint('hi'),['A',*refs],[2030]),(joint('lo'),['A',*refs],[2030])]:
        for owner in owners:
            for y in years:families.append((tag,owner,y))
    catalogue=[];matrix={};missing=[]
    for tag,owner,y in families:
        t=(y-2025)//5;lock='lock_'+str(y);base=b.expense(tag)
        selection=s[s.matrix==tag]
        planned=s.loc[owner]
        same=selection[selection[lock]==planned[lock]]
        if not len(same):
            missing.append((tag,owner,y));continue
        optimum=b.expense(tag,same.obj_kCNY.idxmin(),t)
        v=optimum
        comp=[f'lock_{2025+5*j}' for j in range(1,t+1)]
        assert s.loc[v.hi,comp].to_list()==s.loc[owner,comp].to_list()
        q=cal(v.hi);z=cal(owner)
        assert np.all(q.y.values[:t+1]==z.y.values[:t+1]) and np.all(q.r.values[:t+1]==z.r.values[:t+1])
        assert max(abs(q.capacity.values[:t+1]-z.capacity.values[:t+1]))<1.e-5
        full=b.expense('B',owner) if tag=='B' else None
        entry=dict(matrix=tag,prior=owner,until=y,periods=t,asset_hash=planned[lock],same_domain_points=len(same),
                   L=v.L,U=v.U,L_source=v.lo,U_source=v.hi,gap_pct=v.gap,lower_scope=v.bound_kind,
                   regret_L=max(0.,v.L-base.U),regret_U=v.U-base.L,
                   recovery_L=max(0.,full.L-v.U) if full else None,recovery_U=(full.U-v.L if t<7 else 0.) if full else None,
                   global_L=base.L,global_U=base.U,operating_2030=int(q.y.iloc[1]),capacity_2030=q.capacity.iloc[1],
                   utilization_2030=q.utilization.iloc[1],production_2030=q.q.iloc[1],AF_2030=q.af_supply.iloc[1],
                   AF_future=total(v.hi)['af_supply'],emission_2060=q.accounted.iloc[-1],AF_2060=q.af_supply.iloc[-1],
                   physical_capture_by_2045=total(v.hi)['capture_by2045'])
        if tag=='B' and owner in ['A','N'] and t<7 and v.hi==owner:missing.append((tag,owner,y,'only full-point match'))
        catalogue.append(entry);matrix[tag,owner,y]=v
    contrasts=[];timing=[]
    for (tag,owner,y),f in matrix.items():
        for other in [*refs,'N']:
            if owner!='A' or (tag,other,y) not in matrix:continue
            h=matrix[tag,other,y]
            a=movement(other,'A','effect')
            assert a[(y-2030)//5]['year']==y
            d=a[(y-2030)//5]
            same=s.loc[owner,'lock_'+str(y)]==s.loc[other,'lock_'+str(y)]
            L,U=(0.,0.) if same else (f.L-h.U,f.U-h.L)
            contrasts.append(dict(matrix=tag,first=other,second='A',through=y,same_commitment=same,
                        signed_change_L=L,signed_change_U=U,ordered='A higher' if L>0. else ('A lower' if U<0 else 'unresolved' if not same else 'same'),
                        incumbent_shift=f.U-h.U,first_U=h.hi,first_L=h.lo,second_U=f.hi,second_L=f.lo,
                        both_operating=d['y_common'],only_first=d['y_first'],only_A=d['y_second'],
                        net_capacity_Mtpa=d['y_net_Mtpa'],unmatched_capacity_Mtpa=d['y_xor_Mtpa']))
        for later in (2035,2040,2045,2050,2055,2060):
            if later<=y or (tag,owner,later) not in matrix:continue
            h=matrix[tag,owner,later]
            assert h.U+.0001>=f.U and h.L+.0001>=f.L
            timing.append(dict(matrix=tag,prior=owner,early=y,late=later,increment_L=max(0.,h.L-f.U),increment_U=h.U-f.L,
                        lower_separated=h.L>f.U,early_L=f.lo,early_U=f.hi,late_L=h.lo,late_U=h.hi))
    output(catalogue,folder,'prefix_domains');output(contrasts,folder,'prefix_comparisons');output(timing,folder,'prefix_increments')
    print('prefixes',len(catalogue),'contrasts',len(contrasts),'pending',missing,flush=True)
    if contrasts:print(pd.DataFrame(contrasts).iloc[:,:8].round(3).to_string(index=False))
if __name__=='__main__':analyze(Path(sys.argv[1]))
