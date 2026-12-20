"""Mac-side read-only full model verification and extraction of physical/economic accounts.
Only raw compatible solutions enter this module. It does not compute or select lower bounds.
Units are kt, ktce, annual ktpa and kCNY unless otherwise stated. Temperatures are not model outputs."""
from network import *
from collections import defaultdict,Counter
import pandas as pd
from types import SimpleNamespace
import tempfile,shutil,traceback
ROOT=W.parents[2]; DATA=ROOT/'v5/data'; OUT=W/'measurements'
sys.path.insert(0,str(ROOT/'v5/model'))
from src_v5.results.utilities import utility_intensity,HEAT_GJ_PER_T,POWER_KWH_PER_T,GAS_INPUT_GJ_PER_T,ELECTRIC_STEAM_KWH_PER_T
from src_v5.model.provincial_cement_market import ProvincialCementMarket
CEN='s1_ordered';F0=F/CEN
PR=W.parent/'S45_pilot_20261213';ST=W.parent/'S45_stability_20261214';NE=W.parent/'neutral_B_20261214'
IN=W.parent/'independent_N_B_20261214';IY=W.parent/'independent_Y_B_20261214'
ARCHIVE={'Y_A':('check_Y',PR/'selfMain'),'Y_B':('check_Y',PR/'reverse'),'N_N':('check_N',NE/'Nself'),
         'Y_I':('check_Y',ST/'I1'),'Y_K':('check_Y',ST/'K2'),'Y_J':('check_Y',IY/'Yself'),'N_Nc':('check_N',IN/'Yself'),
         'N_A':('check_N',NE/'A_on_N'),'Y_N':('check_Y',NE/'N_on_Y'),
         'G_I':('B',ST/'V1'),'G_K':('B',ST/'V2'),'G_J':('B',IY/'Vindependent'),'G_Nc':('B',IN/'Vindependent')}
DIRECT=('B','C','route3','A','N')
YEARS=np.arange(2025,2061,5)
VALUE={'y':'capacity_retention','r':'renewal_net','close':'early_retirement','u':'heat_dispatch','high_load_cost':'high_load',
       'f_cement_eq':'product_trade','af_add':'AF_investment','af_bio':'AF_bio_premium','af_supply':'AF_operation_and_procurement',
       'af_haul':'AF_trucking','k_ccs':'capture_fixed_OM','ccs_new_design':'capture_investment','ccs_remaining_service':'capture_terminal',
       'ccs_reconnected':'capture_reconnection','captured':'capture_variable_fossil','treated_bio':'capture_variable_bio',
       'treated_rdf':'capture_variable_RDFbio','f_p_dsa':'DSA_transport_storage','f_p_eor':'EOR_transport_storage_net',
       'ONE_VAR_CONSTANT':'fixed_constant'}
def identifier(name):
    if name in DIRECT:return 'B'
    if name in ARCHIVE:return ARCHIVE[name][0]
    return js(R/name/'audit.json')['matrix']
def physical_metadata(a):
    f=F0 if a.tag=='B' else F/a.tag
    m=js(f/'meta.json')
    assert m['core_sha']==a.sha
    return m,f
def readpoint(a,name):
    if name in DIRECT:
        x,v=unpack(a,name)
        if name in ('A','N'):
            s=js(B/(name+'_audit.json'));assert s['pass_check'] and abs(s['ub_kCNY']-dot(x,a.c))<.01
        else:
            vals=js(B/'adopted.json')['upper_candidates_kCNY'];assert abs(vals[name]-dot(x,a.c))<.01
        return x,v
    if name in ARCHIVE:
        tag,folder=ARCHIVE[name];q=js(folder/'summary.json')
        x=a.readstart(folder/'result.sol')
        assert abs(q['ub']-dot(x,a.c))<.01
        v=None
        if a.net:
            hist=js(folder/'audit.json')
            assert hist['pass_check'] and sha(folder/'result.sol')==hist['sol_sha256'] and sha(folder/'sol.npy')==hist['flow_sha256']
            keys=np.load(folder/'ids.npy')
            assert len(np.unique(keys))==len(keys)
            v=np.zeros(scale(a));v[keys]=np.load(folder/'sol.npy')[len(x):]
        return x,v
    src=R/name;q=js(src/'audit.json')
    assert q['matrix']==a.tag and q['core_sha']==a.sha and q['net_sha']==(sha(a.net) if a.net else None)
    assert q['pass_check'] and q['solution_sha']==sha(src/'solution.npz')
    x,v=unpack(a,name)
    assert abs(q['obj']-dot(a.c,x))<.01
    if q.get('lock',0):
        t=q['through'];lk=lockkey(a,x,t)
        assert lk['path_sha']==q['path_sha'] and lk['lock']==q['lock']
    return x,v
def lockkey(a,x,through=7):
    z={a.names[k]:round(x[k]) for k in a.lockid if rowid(a.names[k])[1]<=through}
    return dict(through=through,lock=len(z),path_sha=hashlib.sha256(json.dumps(z,sort_keys=True).encode()).hexdigest())
def output(table,d,key):
    if not isinstance(table,pd.DataFrame):table=pd.DataFrame(table)
    table.to_csv(d/(key+'.csv'),index=False)
def first_bad(x):
    return float(np.max(np.abs(np.asarray(x)),initial=0.))
def close(u,v,eps=1.e-5,what='quantity'):
    err=first_bad(np.asarray(u)-np.asarray(v))
    assert err<=eps,(what,err,eps)
    return err
def schedule(m):
    ys=m['years']
    assert list(ys)==YEARS.tolist()
    w=np.array([m['periods'][str(y)] for y in ys],float)
    assert np.array_equal(w,[2.5,5,5,5,5,5,5,2.5])
    return w,w/(1.+m['discount'])**(YEARS-2025)
def market(m,folder):
    # Reconstruct the lowest delivered service independently of the MPS export.
    raw=pd.read_csv(DATA/'provincial_cement_market/routes.csv')
    mode=m.get('overlay');bth={'北京','天津','河北'}
    mapping={p:int(i) for i,p in m['province_codes'].items()}
    ss={};w,pv=schedule(m)
    for u in raw.sort_values('route_id').itertuples(index=False):
        i=mapping[u.origin];j=mapping[u.destination]
        for t,year in enumerate(YEARS):
            if t and mode=='road' and u.mode=='water':continue
            fee=u.unit_cost_cny_per_physical_t
            if t and mode in ('r30','r50'):fee+=(-.10 if mode=='r30' else .10)*u.road_km
            internal=bool(t and mode=='m29' and u.origin in bth and u.destination in bth)
            if internal:fee=0.
            k=m['clinker_ratio'][str(year)] if u.cargo=='clinker' else 1.
            if (i,j,t) in ss and fee*k>=ss[i,j,t][0]:continue
            ss[i,j,t]=(fee*k,u,k,internal)
    if 'routes_effective_sha' in m:
        p=folder/'routes_effective.csv';assert sha(p)==m['routes_effective_sha']
        check=pd.read_csv(p)
        assert len(ss)==check.active.sum()
        for r in check.itertuples(index=False):
            ij=r.origin_id,r.destination_id,r.t
            if r.active:
                fee,u,k,inter=ss[ij]
                assert math.isclose(r.unit_price,fee,abs_tol=1.e-7)
                if u.route_id!=r.route_id:
                    assert inter or math.isclose(r.unit_price,fee,abs_tol=1.e-8)
                    u=next(v for v in raw.itertuples(index=False) if v.route_id==r.route_id)
                    k=m['clinker_ratio'][str(YEARS[r.t])] if u.cargo=='clinker' else 1.
                    ss[ij]=(fee,u,k,inter)
            else:assert ij not in ss
    return ss
class Extractor:
    def __init__(self,a):
        self.a=a;m,folder=physical_metadata(a);self.m=m;self.folder=folder
        self.w,self.pv=schedule(m);self.market=market(m,folder)
        self.fleet=fl=pd.read_csv(folder/'fleet.csv').set_index('plant_id').sort_index()
        assert not fl.index.has_duplicates
        self.id=fl.index.to_numpy();self.cap=fl.cap_ktpa.to_numpy()
        close(self.cap,.31*fl.capacity)
        self.byi=ii={i:j for j,i in enumerate(self.id)}
        self.N=N=len(ii);self.prov=fl.province.to_numpy()
        self.rc=rc={n:j for j,n in enumerate(a.rn)}
        self.block={};self.annual={};self.origin=[];self.eor=[];self.marketpos=[]
        self.cost=defaultdict(list);self.price=defaultdict(list)
        self.effective=defaultdict(dict);self.sinkcols=defaultdict(list)
        self.routes=[]
        st=defaultdict(list)
        for j,name in enumerate(a.names):
            n,_,l=name.partition('(')
            if n=='ONE_VAR_CONSTANT':
                self.cost[n,0].append(j);continue
            if n in ('send_eor','slack') or n.startswith('mix_'):continue
            ids=l[:-1].split('_')
            if n=='af_haul':
                t=int(ids[0])%7+1
                self.origin.append((j,int(ids[0])))
            elif n=='ccs_remaining_service':t=7
            else:
                t=int(ids[-1])
                if n=='f_cement_eq':
                    i,k=map(int,ids[:-1]);self.marketpos.append((j,i,k,t))
                elif n in ('f_p_dsa','f_p_eor'):
                    i,k=map(int,ids[:-1]);target=n[4:]
                    self.sinkcols[target,k,t].append(j)
                    self.routes.append((j,target,i,k,t))
                    st[n].append((j,t*N+ii[i]))
                else:
                    if n.startswith('treated_'):n1=n+'_'+ids[1]
                    else:n1=n
                    st[n1].append((j,t*N+ii[int(ids[0])]))
            if a.c[j]!=0:
                assert n in VALUE,n
                self.cost[n,t].append(j)
        for k,L in st.items():self.block[k]=np.asarray(L,int).T
        for k,L in self.cost.items():self.cost[k]=np.array(L,int)
        assert all(abs(a.c[j])==0 or n in VALUE for j,n in enumerate(z.split('(')[0] for z in a.names))
        self.anchorrow=np.array([rc[f'c_u_af_technical_actual({i}_0)_'] for i in self.id])
        self.loss=np.zeros(N,int)
        for r in a.rn:
            if r.startswith('c_e_recorded_unavailability('):
                i,t=rowid(r);self.loss[ii[i]]=min(t,self.loss[ii[i]] or 8)
        self.kin=np.zeros((8,N));self.gross=np.zeros_like(self.kin);self.thermal=np.zeros_like(self.kin)
        self.holders=np.zeros_like(self.kin,dtype=bool)
        # Extract rated thermal and pre-fuel emission coefficients from native rows.
        for t in range(1,8):
            col=np.array([a.byname[f'u({i}_{t})'] for i in self.id])
            def rowval(k):
                r=np.array([rc[f'{k}({i}_{t})_'] for i in self.id])
                return np.asarray(a.A[r,col]).ravel()
            self.thermal[t]=-rowval('c_u_af_technical_actual')
            self.gross[t]=-rowval('c_e_fuel_emission')-rowval('c_e_process_emission')
            self.kin[t]=self.thermal[t]/m['theta'][t]
            self.holders[t]=np.array([f'z({i}_{t})' in a.byname for i in self.id])
        assert np.all(self.thermal[1:]>0.) and np.all(self.gross[1:]>0.)
        self._knobs()
    def _knobs(self):
        a=self.a
        self.sinks={};self.limit={};self.slack=[]
        for j,r in enumerate(a.rn):
            if r.startswith(('c_u_dsa_rate_cap(','c_u_eor_rate_cap(')):
                k,t=rowid(r);self.sinks[r[4:7],k,t]=a.up[j]
            if r.startswith(('c_u_dsa_cumulative_cap(','c_u_eor_cumulative_cap(')):
                k=rowid(r)[0];self.limit[r[4:7],k]=a.up[j]
            if r.startswith(('c_u_ordered_exit_pace(','c_l_ordered_exit_pace(','c_u_seasonal_capacity(','c_u_af_expansion_cap(',
                             'c_u_cumulative_budget_', 'c_u_terminal_emission_cap_')):
                self.slack.append(j)
        self.matrix=a.A[self.slack]
        self.route_index=np.array([e[0] for e in self.routes])
        if self.a.net:
            self.origin_t={g.j:g.t for g in blocks(a)}
            assert all(self.origin_t[k]==k%7+1 for j,k in self.origin)
    def controls(self,x,d):
        a=self.a
        rows=[]
        for j,v in zip(self.slack,self.matrix@x):
            l=a.lo[j];u=a.up[j];s=min(v-l,u-v)
            assert s>=-1.e-6
            rows.append(dict(constraint=a.rn[j],activity=v,lower=finite(l),upper=finite(u),slack=s,binding=int(s<1.e-5)))
        output(rows,d,'controls')
    def arr(self,x):
        m=self.m;fl=self.fleet;N=self.N
        v=defaultdict(lambda:np.zeros((8,N)))
        for k,(ix,slots) in self.block.items():v[k]=np.bincount(slots,weights=x[ix],minlength=8*N).reshape((8,N))
        for k in ('r','z','y','close'):
            close(v[k],v[k].round(),1.e-6,k);v[k]=v[k].round()
        v['y'][0]=1.;v['u'][0]=fl.base_u;v['af_supply'][0]=fl.base_af;v['k_af'][0]=fl.base_af
        v['q']=self.cap*v['u']
        v['heat']=self.kin*v['u']
        v['heat'][0]=(self.a.up[self.anchorrow]+fl.base_af.to_numpy())/m['theta'][0]
        v['af_bio'][0]=(2.6604*v['heat'][0]-v['co2_fuel'][0])/1.3302-fl.base_af.to_numpy()
        v['wst']=v['af_supply']-v['af_bio']
        assert np.min(v['wst'])>=-1.e-6 and np.min(v['af_bio'])>=-1.e-6
        close(v['co2_fuel'],2.6604*v['heat']-1.3302*(v['af_supply']+v['af_bio']),1.e-5,'fuel')
        if 'biomass_ceiling' in m:
            assert m['biomass_ceiling']==.30
            assert (v['af_bio'][1:]-.30*v['heat'][1:]).max()<1.e-5
        close(v['co2_fuel']+v['co2_process'],v['co2_total'])
        close(v['co2_total'][1:]+1.3302*(v['af_supply']+v['af_bio'])[1:],(self.gross*v['u'])[1:],1.e-5,'CO2 gross')
        close(v['close'][1:],v['y'][:-1]-v['y'][1:])
        for k in ['treated_bio','treated_rdf','treated_clinker']:
            v[k]=v[k+'_dsa']+v[k+'_eor']
        v['physical']=v['f_p_dsa']+v['f_p_eor']
        v['bio_captured']=.9*3.223836*v['treated_bio']
        v['rdf_captured']=.9*1.3302*v['treated_rdf']
        v['bio_dsa']=.9*3.223836*v['treated_bio_dsa']
        v['rdf_dsa']=.9*1.3302*v['treated_rdf_dsa']
        v['fossil_eor']=v['f_p_eor']-.9*(3.223836*v['treated_bio_eor']+1.3302*v['treated_rdf_eor'])
        v['credit']=v['bio_dsa']*float(m['credit'])
        v['utility']=v['physical']*m['util_intensity']
        v['accounted']=v['co2_net']+v['utility']
        close(v['physical'],v['captured']+v['bio_captured']+v['rdf_captured'],1.e-5,'physical')
        close(v['co2_total']-v['captured']+(1.-m['eor_retention'])*v['fossil_eor']-v['credit'],v['co2_net'],1.e-5,'net')
        assert abs(m['util_intensity']-utility_intensity(m['review_settings']['capture_utility_case']))<1.e-8
        assert np.min(v['fossil_eor'])>=-1.e-5
        assert np.max(v['af_supply']-np.array(m['theta'])[:,None]*v['heat'])<1.e-6
        # The treated fraction of the mixed stream must match the same line's heat inputs.
        frac=np.divide(v['treated_clinker'],v['q'],out=np.zeros_like(v['q']),where=v['q']>1.e-7)
        close(v['treated_bio'],frac*v['af_bio'],5.e-5,'bio mixture')
        close(v['treated_rdf'],frac*v['wst'],5.e-5,'RDF mixture')
        close(frac*m['mixture'],np.rint(frac*m['mixture']),1.e-4,'mixed fraction')
        used=v['accounted'].sum(axis=1)
        assert self.w@used<=m['budget']+.001 and used[-1]<=m['terminal']+.001
        for t,y in enumerate(YEARS):
            close(v['q'][t].sum(),1000*m['clinker_ratio'][str(y)]*m['cement_demand_Mt'][str(y)],1.e-4,'material')
        return v
    def accounts(self,x,v,d):
        a=self.a;m=self.m
        costs=np.zeros((8,len(VALUE)))
        for (kind,t),ix in self.cost.items():costs[t,list(VALUE).index(kind)]=dot(a.c[ix],x[ix])*1.e-5
        close(costs.sum(),dot(a.c,x)*1.e-5,1.e-7,'cost')
        table=pd.DataFrame(costs,columns=list(VALUE.values()))
        table.insert(0,'year',YEARS)
        table['total']=costs.sum(axis=1)
        output(table,d,'cost_100M')
        return table
    def line_table(self,v,d):
        fl=self.fleet
        retired=np.where(v['close']>.5,1,0)
        recorded=retired*(self.loss[None,:]==np.arange(8)[:,None])
        past=(np.cumsum(v['r'],axis=0)-v['r']>.5)
        rem=retired-recorded
        later=rem*past
        prior=rem*(~past)
        expired=prior*(YEARS[:,None]>fl.expiry.values[None,:])
        boundary=prior*(YEARS[:,None]==fl.expiry.values[None,:])
        early=prior-expired-boundary
        assert (recorded+later+expired+boundary+early==retired).all()
        v.update(exit_recorded=recorded,exit_after_renewal=later,exit_expired=expired,exit_at_life=boundary,exit_early=early)
        v['AF_limit']=np.asarray(self.m['theta'])[:,None]*v['heat']
        v['capacity']=v['y']*self.cap
        v['capacity_renewed']=v['r']*self.cap
        v['capacity_closed']=v['close']*self.cap
        cols=['y','r','close','u','q','heat','af_bio','wst','k_af','af_add','z','k_ccs','ccs_new_design','ccs_reconnected',
              'f_p_dsa','f_p_eor','captured','bio_captured','rdf_captured','bio_dsa','rdf_dsa','credit','fossil_eor',
              'co2_process','co2_fuel','co2_total','co2_net','utility','accounted','treated_clinker','treated_bio','treated_rdf',
              'exit_recorded','exit_after_renewal','exit_expired','exit_at_life','exit_early']
        stats={k:v[k].ravel() for k in cols}
        df=pd.DataFrame(dict(plant_id=np.tile(self.id,8),province=np.tile(self.prov,8),year=np.repeat(YEARS,self.N),**stats))
        df.to_csv(d/'lines.csv.gz',index=False,compression=dict(method='gzip',compresslevel=2,mtime=0))
        prov=df.assign(capacity=np.tile(self.cap,8)*df.y,closure_ktpa=np.tile(self.cap,8)*df.close,
                       renewal_ktpa=np.tile(self.cap,8)*df.r).groupby(['province','year'],sort=True,as_index=False).sum(numeric_only=True)
        output(prov.drop(columns=['plant_id','u']),d,'provinces')
        # Include rated coefficients for independent physical relaxations without reloading the MPS.
        np.savez_compressed(d/'rated.npz',ids=self.id,capacity=self.cap,heat=self.kin,gross=self.gross,thermal=self.thermal,eligible=self.holders)
    def national(self,v,d):
        rates=['capacity','capacity_renewed','capacity_closed','q','heat','af_supply','af_bio','wst','af_add','k_af','k_ccs',
               'physical','f_p_dsa','f_p_eor','bio_captured','rdf_captured','credit','bio_dsa','rdf_dsa','fossil_eor','captured',
               'co2_process','co2_fuel','co2_total','co2_net','utility','accounted','ccs_new_design','ccs_reconnected',
               'treated_bio','treated_rdf','treated_clinker','AF_limit']
        counts=['y','r','close','z','exit_recorded','exit_after_renewal','exit_expired','exit_at_life','exit_early']
        q=pd.DataFrame(dict(year=YEARS,w=self.w,pv=self.pv,**{k:v[k].sum(axis=1).astype(int) for k in counts},**{k:v[k].sum(axis=1)/1000 for k in rates}))
        for k in counts[4:]:q[k+'_Mtpa']=(v[k]@self.cap)/1000
        q['cement_Mt']=[self.m['cement_demand_Mt'][str(y)] for y in YEARS]
        q['clinker_ratio']=[self.m['clinker_ratio'][str(y)] for y in YEARS]
        q['tsr']=q.af_supply/q.heat
        q['utilization']=q.q/q.capacity
        q['credit_potential']=q.bio_dsa
        q['new_capture_sites']=np.r_[0,np.sum(np.diff(v['z'],axis=0)>.5,axis=1)]
        q['ccs_hosts_lost']=np.r_[0,np.sum(np.diff(v['z'],axis=0)<-.5,axis=1)]
        q['CCS_min_load']=np.sum((v['z']>.5)&(abs(v['physical']-self.m['min_load']*v['k_ccs'])<1.e-5),axis=1)
        q['floor']=np.sum((v['y']>.5)&(abs(v['u']-self.m.get('min_utilization',.3))<1.e-6),axis=1)
        q['ceiling']=np.sum(v['u']>=1.-1.e-6,axis=1)
        q['above85']=np.sum(v['u']>.850001,axis=1)
        q['AF_receivers']=np.sum(v['af_supply']>1.e-5,axis=1)
        q['bio_receivers']=np.sum(v['af_bio']>1.e-5,axis=1)
        q['rdf_receivers']=np.sum(v['wst']>1.e-5,axis=1)
        q['dual_receivers']=np.sum((v['af_bio']>1.e-5)&(v['wst']>1.e-5),axis=1)
        q['heat_limit_count']=np.sum((v['af_supply']>1.e-5)&(abs(v['af_supply']-v['AF_limit'])<1.e-5),axis=1)
        q['AF_equipment_full']=np.sum((v['af_supply']>1.e-5)&(abs(v['af_supply']-v['k_af'])<1.e-5),axis=1)
        q['purchased_coal_Mtce']=q.heat-q.af_supply
        q['direct_fossil_stored']=q.captured-(1.-self.m['eor_retention'])*q.fossil_eor
        q['no_AF_gross']=q.co2_total+2.6604*q.af_bio+1.3302*q.wst
        q['AF_direct_reduction']=q.no_AF_gross-q.co2_total
        q['bio_product_Mt']=self.m['fr']['tonnes_per_tce']['bio']*q.af_bio
        q['rdf_product_Mt']=self.m['fr']['tonnes_per_tce']['wst']*q.wst
        q['ccs_heat_PJ']=q.physical*HEAT_GJ_PER_T
        q['ccs_power_TWh']=q.physical*POWER_KWH_PER_T/1000
        q['gas_input_PJ']=q.physical*GAS_INPUT_GJ_PER_T
        q['electric_steam_TWh']=q.physical*ELECTRIC_STEAM_KWH_PER_T/1000
        for k in ['clean_electric','clean_gas','historic_gas']:q[k+'_Mt']=q.physical*utility_intensity(k)
        output(q,d,'annual')
        return q
    def trades(self,x,v,ctab,d):
        m=self.m;row=[];deltas=defaultdict(float)
        for j,i,k,t in self.marketpos:
            a=x[j];y=YEARS[t];p=m['province_codes'][str(i)];dest=m['province_codes'][str(k)]
            if (i,k,t) not in self.market:
                assert self.a.u[j]==0. and abs(a)<1.e-6
                continue
            fee,r,coef,internal=self.market[i,k,t]
            close(fee*self.pv[t],self.a.c[j],1.e-6,'tariff')
            deltas[t,p]-=a;deltas[t,dest]+=a
            if a<=1.e-8:continue
            amt=a*coef/1000;road=0. if internal else amt*r.road_km;water=0. if internal else amt*r.water_km
            row.append(dict(year=y,origin=p,destination=dest,route=r.route_id,mode=r.mode,cargo=r.cargo,internal=int(internal),
                        cement_eq_Mt=a/1000,physical_Mt=amt if not internal else np.nan,road_Mtkm=road,water_Mtkm=water,
                        footprint_MtCO2e=(.076*road+.020*water)/1000,road_diesel_MtCO2=.12008*road/1000,
                        unit_fee=fee,PV_100M=fee*a*self.pv[t]/1.e5))
        output(row,d,'trade')
        close(sum(r['PV_100M'] for r in row),ctab.product_trade.sum(),1.e-5,'product bill')
        err=0.
        for t,y in enumerate(YEARS):
            for p,qty in m['provincial_demand'][str(y)].items():
                val=v['q'][t,self.prov==p].sum()/m['clinker_ratio'][str(y)]+deltas[t,p]-qty
                err=max(err,abs(val))
        assert err<1.e-5,err
        return err
    def fuel(self,x,v,arc,q,ctab,d):
        m=self.m;fr=m['fr'];match=self.folder/'contract.json';has=match.exists()
        if has:ct=js(match)
        geo=defaultdict(list);raw=[]
        if self.a.net:
            for g in blocks(self.a):
                fl=arc[g.offset:g.offset+len(g.km)]
                km=fl@g.km;y=YEARS[g.t]
                close(km,x[self.a.byname[f'af_haul({g.j})']],1.e-6,'haul')
                geo[y,g.fuel].append((fl.sum(),km))
                raw.append(dict(year=y,province=g.p,fuel=g.fuel,ktce=fl.sum(),ktce_km=km,cap_total=g.capacity.sum(),
                                active_arcs=np.sum(fl>1.e-7),max_km=g.km[fl>1.e-7].max(initial=0.)))
            output(raw,d,'resource_flows')
        rows=[];check=0.
        for t,yr in enumerate(YEARS[1:],1):
            y=str(yr);net=0.
            for f,burn in [('bio',v['af_bio'][t]),('wst',v['wst'][t])]:
                total=burn.sum();km=masskm=None
                ref=fr['reference_road_km_future'][f];mass=fr['tonnes_per_tce'][f]
                rate=fr['rate_CNY_per_t_km'][f];coal=m['coal'][y]
                if self.a.net:
                    qty,haul=map(math.fsum,zip(*geo[yr,f]))
                    close(total,qty,1.e-4,'flow mass')
                    masskm=haul*mass;km=haul/total if total>1.e-7 else ref
                if has:
                    p=ct['delivered_CNY_per_tce'][y][f];target=ct['annual_target_ktce'][y][f]
                    if ct['mode'] in ('annual','per_clinker'):check=max(check,abs(total-target))
                    if ct['mode']=='per_clinker':
                        close(burn,v['q'][t]*target/v['q'][t].sum(),2.e-6,'uniform')
                else:
                    p=coal*fr['future_price_ratio'][f]+mass*rate*(km-ref)
                    target=None
                net+=(p-coal+m['af_opex'])*total*self.pv[t]/1.e5
                rows.append(dict(year=yr,fuel=f,ktce=total,contract_ktce=target,price=p,actual_km=km,physical_kt=total*mass,
                    physical_ktkm=masskm,footprint_MtCO2e=masskm*.076/1.e6 if masskm is not None else None,
                    bill_kCNY=p*total,expected_100M=(p-coal+m['af_opex'])*total*self.pv[t]/1.e5))
            actual=ctab.loc[t,['AF_operation_and_procurement','AF_bio_premium','AF_trucking']].sum()
            close(net,actual,2.e-5,'AF purchase, displacement, O&M and trucking')
        assert check<1.e-4,check
        if has and ct['mode'] in ('cumulative','annual','per_clinker'):
            for f in ('bio','wst'):
                close(sum(i['ktce']*self.w[(i['year']-2025)//5] for i in rows if i['fuel']==f),ct['target_ktce'][f],3.e-4,'contract total')
        output(rows,d,'AF')
        return check
    def sinks_table(self,x,v,d):
        used=[];summ=[];sums=defaultdict(float);active=defaultdict(set)
        for l in np.flatnonzero(x[self.route_index]>1.e-8):
            j,f,i,k,t=self.routes[l];fl=x[j];sums[f,k,t]+=fl;active[f,k,t].add(i)
            used.append(dict(source=i,sink=k,kind=f,year=YEARS[t],physical_kt=fl,pv_100M=fl*self.a.c[j]/1.e5))
        output(pd.DataFrame(used,columns='source sink kind year physical_kt pv_100M'.split()),d,'storage')
        for f,k in sorted(set((f,k) for f,k,t in sums)):
            total=sum(self.w[t]*sums[f,k,t] for t in range(8));limit=self.limit.get((f,k))
            if limit is not None:assert total<=limit+.001
            for t,y in enumerate(YEARS):
                qty=sums[f,k,t];cap=self.sinks.get((f,k,t))
                if qty<=1.e-8:continue
                if cap is not None:assert qty<=cap+.001
                summ.append(dict(kind=f,sink=k,year=y,hosts=len(active[f,k,t]),physical_kt=qty,rate_limit_kt=cap,
                      rate_util=qty/cap if cap else None,cumulative_kt=total,stock_limit_kt=limit,
                      stock_util=total/limit if limit else None))
        output(summ,d,'sinks')
    def extract(self,name,d):
        a=self.a;x,arc=readpoint(a,name)
        e,_=verify(a,x,arc,quiet=True)
        assert max(e.values())<=1.e-6,(name,e)
        v=self.arr(x)
        self.controls(x,d);self.line_table(v,d)
        q=self.national(v,d);ct=self.accounts(x,v,d)
        err=self.trades(x,v,ct,d)
        ferr=self.fuel(x,v,arc,q,ct,d)
        self.sinks_table(x,v,d)
        b=self.m['budget']/1000;e0=self.m['terminal']/1000
        ans=dict(name=name,matrix=a.tag,core_sha=a.sha,net_sha=sha(a.net) if a.net else None,**lockkey(a,x),
            x_digest=packed_hash(x),arc_digest=packed_hash(arc) if arc is not None else None,
            commitment={str(YEARS[t]):lockkey(a,x,t)['path_sha'] for t in range(1,8)},
            obj=dot(a.c,x),max_errors=e,market_error_kt=err,fuel_error_ktce=ferr,accounted_Mt=self.w@q.accounted,
            budget_Mt=b,terminal_Mt=e0,unused_budget_Mt=b-self.w@q.accounted,unused_terminal_Mt=e0-q.accounted.iloc[-1],
            source_code=sha(__file__),pass_check=True)
        dump(d/'checks.json',ans)
        print(name,a.tag,'VERIFIED',round(ans['obj']/1.e5,3),round(ans['unused_budget_Mt'],4),flush=True)
def process(jobs,stop_on_error=False):
    OUT.mkdir(exist_ok=True)
    groups=defaultdict(list);failed=[]
    for n in jobs:
        if (OUT/n/'checks.json').exists():continue
        groups[identifier(n)].append(n)
    for tag,names in groups.items():
        a=Core(tag)
        ext=Extractor(a)
        for n in names:
            try:
                with tempfile.TemporaryDirectory(dir=OUT) as tmp:
                    stage=Path(tmp)/n;stage.mkdir()
                    ext.extract(n,stage)
                    assert not (OUT/n).exists()
                    stage.rename(OUT/n)
            except Exception:
                print('FAILED',n,tag,flush=True);traceback.print_exc()
                failed.append(n)
                if stop_on_error:raise
        del ext,a;gc.collect()
    print('FAILED_JOBS',failed,flush=True)
    if failed:raise SystemExit(1)
if __name__=='__main__':process(sys.argv[1:],bool(os.getenv('STRICT_ONCE')))
