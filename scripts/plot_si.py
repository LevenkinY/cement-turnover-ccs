"""Render Figures S1 to S13 from the companion tables."""
from pathlib import Path
import argparse,math
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import ticker, colors, patches
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle, Patch, FancyArrowPatch, Polygon, Circle
from matplotlib.collections import PolyCollection
from matplotlib import rcParams
from matplotlib.text import Text
from matplotlib.colors import to_rgb, to_rgba
from matplotlib.transforms import Bbox

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--data', type=Path, required=True, help='Path to the data/ directory of Supplementary Data 1')
parser.add_argument('--output',type=Path,default=ROOT/'output')
parser.add_argument('--only',nargs='+')
parser.add_argument('--preview',action='store_true',help='Generate light PNG proofs only')
parser.add_argument('--dpi',type=int,default=600)
args=parser.parse_args()
DEST=args.output
rcParams.update({
    'font.family':'sans-serif','font.sans-serif':['DejaVu Sans','Arial','Helvetica'],'font.size':7.6,'font.weight':'normal',
    'axes.spines.top':False,'axes.spines.right':False,'axes.linewidth':.55,
    'axes.unicode_minus':True,'axes.labelpad':3.5,'axes.labelsize':7.6,
    'axes.labelcolor':'#192935','text.color':'#192935','axes.edgecolor':'#51626D',
    'xtick.color':'#344650','ytick.color':'#344650','xtick.labelsize':7.05,'ytick.labelsize':7.05,
    'xtick.major.width':.55,'ytick.major.width':.55,'xtick.major.size':2.4,'ytick.major.size':2.4,
    'xtick.major.pad':2.0,'ytick.major.pad':2.0,'legend.frameon':False,
    'legend.fontsize':7.1,'legend.handlelength':1.7,'legend.labelspacing':.4,
    'legend.handletextpad':.5,'legend.columnspacing':1.3,'legend.borderaxespad':0,
    'figure.facecolor':'white','axes.facecolor':'white','axes.axisbelow':True,
    'grid.color':'#DBE3E6','grid.linewidth':.48,'hatch.linewidth':.35,'lines.solid_capstyle':'round',
    'image.composite_image':False,'pdf.fonttype':42,'svg.fonttype':'none','ps.fonttype':42,
    'mathtext.fontset':'dejavusans','savefig.facecolor':'white','path.simplify':False
})
# Blue is spatial reference, ochre the pooled plan, vermilion its implementation.
# Violet identifies proportional planning when displayed separately.
INK='#1B303D'; SUB='#4D6572'; PALE='#EBF0F2'; MID='#97AAB4'; GREY='#607887'
BLUE='#14668C'; BLUE2='#5597B4'; BLUE0='#CEE6F1'; RED='#BC4827'; RUST='#D26939'
ORAN='#E68E3B'; OCHRE='#A16613'; ORAN0='#FCE2BD'; PURP='#6B5194'; LILAC='#CCC1E0'
TEAL='#007D72'; TEAL2='#57AA9C'; TEAL0='#D4EFE9'; DARK='#143E55'; CLAY='#BD5A43'
FNT=7.3
MM=25.4
YEARS=np.arange(2025,2061,5)
FUT=YEARS[1:]
def read(n):
    return pd.read_csv(args.data/(n+'.csv'),keep_default_na=False,na_values=[''])
def panel(f,x,y,w,h):
    return f.add_axes([x/f.wmm,1-(y+h)/f.hmm,w/f.wmm,h/f.hmm])
width_mm=180
def fig(h,w=width_mm):
    f=plt.figure(figsize=(w/MM,h/MM),dpi=300)
    f.wmm=w; f.hmm=h
    return f
def tx(f,x,y,s,sz=FNT,c=INK,wt='normal',align='left',**kw):
    return f.text(x/f.wmm,1-y/f.hmm,s,fontsize=sz,color=c,weight=wt,ha=align,va='center',**kw)
def letter(f,x,y,s):
    tx(f,x,y,s,10,INK,'bold')
def head(f,x,y,l,s):
    letter(f,x,y,l)
    tx(f,x+6.,y+.2,s,8.15,INK,'bold')
def grid(ax,d='y'):
    ax.grid(True,axis=d,lw=.5,color='#DFE5E7')
def line(ax,x,y,c=BLUE,mark='o',ls='-',lw=1.4,ms=4.3,openmark=False,**kw):
    return ax.plot(x,y,color=c,marker=mark,lw=lw,ms=ms,ls=ls,mfc='white' if openmark else c,mec=c if openmark else 'white',mew=.85 if openmark else .55,**kw)[0]
def lkey(c,mark='o',ls='-',openmark=False):
    return Line2D([0],[0],marker=mark,color=c,ls=ls,lw=1.4,ms=4.5,
                  markerfacecolor='white' if openmark else c,markeredgewidth=.75 if openmark else .45,markeredgecolor=c if openmark else 'white')
def pkey(c,hatch=None,ec=None):
    return Patch(facecolor=c,edgecolor=ec or c,lw=.45,hatch=hatch)
def legend(f,items,x,y,cols=None,fs=7.1,**kw):
    return f.legend([i[0] for i in items],[i[1] for i in items],ncol=cols or len(items),loc='center',
               bbox_to_anchor=(x/f.wmm,1-y/f.hmm),fontsize=fs,borderpad=.1,**kw)
def xyears(ax,start=2025,step=5):
    xx=np.arange(start,2061,step)
    ax.set_xticks(xx,labels=[str(t) for t in xx])
    ax.set_xlim(start-1.0,2061.)
def zero(ax,which='x',x=0):
    (ax.axvline if which=='x' else ax.axhline)(x,c='#748995',lw=.65,zorder=1)
def rng(ax,y,l,u,c=BLUE,lw=1.8,cap=4,marker='|',**kw):
    Y=np.atleast_1d(y);L=np.atleast_1d(l);U=np.atleast_1d(u)
    assert np.all(L<=U+1.e-9)
    ax.hlines(Y,L,U,color=c,lw=lw,zorder=3,**kw)
    for x in [L,U]:ax.plot(x,Y,marker,c=c,ms=cap,mew=.95,zorder=4,ls='none')
def axis_dots(ax):
    ax.tick_params(axis='y',length=0,pad=4)
    ax.spines['left'].set_visible(False)
    grid(ax,'x')
def manuscript_labels(f, i):
    ax=f.axes
    m={'Spatial B, 2030':'REF, 2030','Portfolio A, 2030':'POOL, 2030','Spatial B':'REF','Portfolio A':'POOL','Portfolio N':'PROP','Pooled':'POOL','Proportional':'PROP','B output assignment (ktce/year)':'ΔAF at REF output (ktce/year)','A output assignment (ktce/year)':'ΔAF at POOL output (ktce/year)','B − A (Mtce)':'REF − POOL-Imp (Mtce)','Implementation − plan (Mt CO₂)':'POOL-Imp − POOL (Mt CO₂)','B only':'REF only','A only':'POOL only','Slower':'REF-Slow','Deeper':'REF-Deep','Transfer A':'Transfer POOL','A minus B':'POOL − REF','A minus E':'POOL − E','Central, pooled':'POOL','Central, proportional':'PROP','Central pooled interval':'POOL interval','Slower contraction':'REF-Slow demand','Deeper contraction':'REF-Deep demand','Slower, relative budget':'REF-Slow, own budget','Deeper, relative budget':'REF-Deep, own budget','Slower, no exit cap':'REF-Slow, no exit cap','Deeper, no exit cap':'REF-Deep, no exit cap','Plan A':'POOL','Plan N':'PROP','Implement A':'POOL-Imp','Implement N':'PROP-Imp'}
    if i==2:m['Central']='REF'
    if i==3:
     for x in ['13','36']:
      m[x+' from A']=x+' from POOL';m[x+' from B']=x+' from REF'
    if i==5:
     m.update({'B vs A':'REF vs POOL','B vs N':'REF vs PROP','E vs A':'E vs POOL','E vs N':'E vs PROP','B':'REF','A':'POOL-Imp','Nominal supply':'Supply','Year-end fleet':'2025 fleet'})
    if i==6:
     m.update({'A   Pooled':'POOL / POOL','A   Proportional':'POOL / PROP','N   Pooled':'PROP / POOL','N   Proportional':'PROP / PROP','Pooled A':'POOL / POOL','Pooled N':'PROP / POOL','Province caps':'P-POOL vs POOL','Local access':'T vs P-POOL','Both steps':'T vs POOL','One pooled plan under stress':'One POOL plan under stress'})
    if i==7:
     m.update({'B, at limit':'REF, full','B, slack':'REF, slack','A, at limit':'POOL-Imp, full','A, slack':'POOL-Imp, slack','One pooled plan under stress':'One POOL plan under stress'})
    if i==8:
     m.update({'A minus B (billion CNY)':'POOL-Imp − REF-Imp (billion CNY)','A, credit':'POOL, credit','A, none':'POOL, none','N, credit':'PROP, credit','N, none':'PROP, none','Y0, none':'New POOL','N0, none':'New PROP'})
    if i==9:m.update({'A':'POOL','N':'PROP'})
    if i==11:m.update({'Slower contraction':'REF-Slow demand','Deeper contraction':'REF-Deep demand'})
    for a in ax:
     for axis in [a.xaxis,a.yaxis]:
      labels=[v.get_text() for v in axis.get_ticklabels()]
      if any(v in m for v in labels):axis.set_ticklabels([m.get(v,v) for v in labels])
    for x in f.findobj(Text):
     x.set_color('#000000')
     if x.get_text() in m:x.set_text(m[x.get_text()])
    f.canvas.draw()

def save(f,name):
    # The dimensions, including the margins, are fixed at publication size.
    f.canvas.draw()
    manuscript_labels(f, int(name[8:]))
    rr=f.canvas.get_renderer()
    for t in f.findobj(Text):
        if not t.get_visible() or not t.get_text().strip(): continue
        box=t.get_window_extent(rr)
        if box.width>0 and (box.x0<-.1 or box.y0<-.1 or box.x1>f.bbox.xmax+.1 or box.y1>f.bbox.ymax+.1):
            raise ValueError((name,'text outside figure',t.get_text(),box,f.bbox.bounds))
        if t.get_fontsize()<6: raise ValueError((name,'small type',t.get_text()))
    png=DEST/('Preview' if args.preview else 'PNG')
    png.mkdir(parents=True,exist_ok=True)
    export_dpi = args.dpi if not args.preview else 168
    if not args.preview and export_dpi<300:raise ValueError('Use at least 300 dpi')
    f.savefig(png/(name+'.png'),dpi=export_dpi,metadata={'Software':'Matplotlib'})
    print(name,flush=True)
    plt.close(f)

def striped(ax,n,freq=2,c='#F2F5F6'):
    for i in range(0,n,freq):
        ax.axhspan(i-.5,i+.5,fc=c,ec='none',zorder=-5)
def forestrow(ax,y,labels=None,fs=7.15):
    axis_dots(ax);ax.set(ylim=(-.55,len(y)-.45),yticks=y)
    ax.set_yticklabels(list(labels) if labels is not None else [],fontsize=fs)
    striped(ax,len(y))
def figureS1():
    f=fig(169)
    dat=read('capacity_check').sort_values('design_Mtpa',ascending=False)
    y=np.arange(len(dat))[::-1]
    head(f,1,3.2,'a','Clinker capacity by source')
    head(f,96,3.2,'b','Capacity above the external screen')
    a=panel(f,26,16,63,138);b=panel(f,101,16,73,138)
    forestrow(a,y,dat.province);forestrow(b,y)
    legend(f,[(lkey(GREY,'o','none',True),'GCCT, July 2026'),(lkey(BLUE,'s','none'),'Year-end register, 2025')],46,10,fs=6.9,handlelength=.85)
    legend(f,[(pkey(BLUE),'Spatial B, 2030'),(pkey(RED),'Portfolio A, 2030')],137,10)
    for yy,o,e in zip(y,dat.operating_Mtpa,dat.design_Mtpa):a.plot([o,e],[yy+.12,yy-.12],color=MID,lw=1.05)
    a.plot(dat.design_Mtpa,y-.12,'s',ms=3.85,color=BLUE)
    a.plot(dat.operating_Mtpa,y+.12,'o',ms=4.3,color=GREY,mec=GREY,mew=.87,mfc='white')
    end=math.ceil(max(dat.design_Mtpa.max(),dat.operating_Mtpa.max())/25)*25
    a.set(xlim=(-4,end+1),xticks=np.arange(0,end+1,25),xlabel='Capacity (Mt clinker/year)')
    b.barh(y+.154,dat.B_excess_Mtpa,height=.29,color=BLUE)
    b.barh(y-.154,dat.A_excess_Mtpa,height=.29,color=RED)
    b.set(xlim=(0,math.ceil(max(dat.B_excess_Mtpa.max(),dat.A_excess_Mtpa.max()))),xlabel='Excess (Mt clinker/year)')
    save(f,'Figure_S1')

def figureS2():
    f=fig(128)
    z=read('demand')
    for l,r,lab,t in [(1,3,'a','Cement demand'),(91,3,'b','Physical capture'),(1,64,'c','Operating lines'),(91,64,'d','Capacity utilization')]:
        head(f,l,r,lab,t)
    keys=[('hi',OCHRE,'s','Slower'),('base',BLUE,'o','Central'),('lo',TEAL,'^','Deeper')]
    legend(f,[(lkey(c,m),lab) for k,c,m,lab in keys],90,10.2)
    a=panel(f,15.2,16,69.3,38.8);b=panel(f,105.5,16,70.4,38.8)
    c=panel(f,15.2,78.5,69.3,39.5);d=panel(f,105.5,78.5,70.4,39.5)
    for ax in [a,b,c,d]:grid(ax);xyears(ax);ax.tick_params(axis='x',labelsize=6.75)
    for k,col,mark,lab in keys:
        q=z[z.case==k]
        assert len(q)==8
        line(a,q.year,q.cement_Mt,col,mark)
        line(b,q.year,q.physical,col,mark)
        for key,ls,op in [(k,'-',False),('x'+('' if k=='base' else k),'--',True)]:
            t=z[z.case==key]
            line(c,t.year,t.y,col,mark,ls,1.15,4.,op)
            line(d,t.year,t.utilization*100,col,mark,ls,1.15,4.,op)
    a.set(ylabel='Cement (Mt/year)',ylim=(600,1800),yticks=np.arange(600,1801,300))
    b.set(ylabel='Physical capture (Mt CO₂/year)',ylim=(-15,515),yticks=np.arange(0,501,100))
    c.set(ylabel='Kiln lines',ylim=(0,1650),yticks=[0,400,800,1200,1600])
    d.set(ylabel='Output / capacity (%)',ylim=(50,102),yticks=np.arange(50,101,10))
    legend(f,[(lkey(GREY),'With net exit limit'),(lkey(GREY,'o','--',True),'Without net exit limit')],90,71.1)
    save(f,'Figure_S2')

def figureS3():
    f=fig(146)
    z=read('retention').query('year==2060')
    x1=panel(f,27.5,15.8,56.5,37);x2=panel(f,115,15.8,60,37)
    for l,r,lab,t in [(1,3,'a','Retention by daily capacity'),(91,3,'b','Retention by commissioning year'),(1,73,'c','Heat available at first divergence'),(91,73,'d','Cost of exchanging complete histories')]:
        head(f,l,r,lab,t)
    legend(f,[(lkey(BLUE,'o','none'),'Spatial B'),(lkey(RED,'s','none',True),'Portfolio A')],90,9.6)
    for ax,k,bands in [(x1,'size_tpd',['<2500','2500–3199','3200–3999','4000–4999','≥5000']),(x2,'commission_cohort',['≤1999','2000–04','2005–09','2010–14','2015–19','2020–25'])]:
        q=z[z.stratified_by==k].set_index('band').loc[bands]
        y=np.arange(len(q))[::-1]
        labels=[f'{b}  ({int(n)})' for b,n in zip(q.index,q.eligible)]
        forestrow(ax,y,labels,fs=6.85)
        # Use a hollow outer square so both portfolios remain visible at equal values.
        ax.hlines(y,100*q.share_retained_B,100*q.share_retained_A,color=MID,lw=1.0)
        ax.plot(100*q.share_retained_B,y,'o',ms=3.9,color=BLUE,mew=0)
        ax.plot(100*q.share_retained_A,y,'s',ms=5.6,mfc='none',mew=.95,mec=RED)
        ax.set(xlabel='Eligible lines retained (%)',xlim=(-3,77),xticks=[0,15,30,45,60,75])
    c=panel(f,14.8,88,67,42);grid(c,'both');zero(c);zero(c,'y')
    pairs=read('first_divergence')
    for code,color,mark in [('BA',BLUE,'o'),('BAage',RED,'s')]:
        v=pairs[pairs.label==code]
        c.scatter(v.G_delta_joint_heat,v.P_delta_joint_heat,s=18 if code=='BA' else 33,marker=mark,fc=color if code=='BA' else 'none',ec='white' if code=='BA' else RED,lw=.55 if code=='BA' else .9,zorder=4)
    c.set(xlim=(-10,70),ylim=(-13,90),xlabel='B output assignment (ktce/year)',ylabel='A output assignment (ktce/year)',xticks=[0,20,40,60])
    legend(f,[(lkey(BLUE,'o','none'),'Within five years'),(lkey(RED,'s','none',True),'Exact year')],46,80.9)
    d=panel(f,109,88,66,42)
    keys=['13 from A','13 from B','36 from A','36 from B']
    forestrow(d,np.arange(4)[::-1],keys)
    zero(d);ex=read('exchange')
    for j,(g,port) in enumerate([('age','A'),('age','B'),('node','A'),('node','B')]):
        q=ex[(ex.group==g)&(ex.base==port)].set_index('planner')
        for y,k,side,col in [(3-j+.23,'Y','dG',BLUE),(3-j,'Y','dP',OCHRE),(3-j-.23,'N','dP',PURP)]:
            rng(d,y,q.at[k,side+'_L_bn'],q.at[k,side+'_U_bn'],col,1.6,3.8)
    d.set(xlabel='Cost change (billion CNY)',xticks=[-6,-4,-2,0,2,4,6],xlim=(-7,6))
    legend(f,[(pkey(BLUE),'Spatial'),(pkey(OCHRE),'Pooled'),(pkey(PURP),'Proportional')],136.2,80.9,fs=6.85,handlelength=1.15)
    save(f,'Figure_S3')

def figureS4():
    f=fig(177)
    d=read('provinces')
    assert np.isclose(d.physical_use_decline.sum(),read('cases').iloc[0].planned_Mtce-read('cases').iloc[0].realized_Mtce)
    for x,lb,t in [(1,'a','Exclusive capacity in 2060'),(69,'b','Alternative fuel'),(126,'c','Physical capture')]:
        head(f,x,3.1,lb,t)
    a=panel(f,26,17,38.9,145);b=panel(f,72,17,46,145);c=panel(f,129,17,46,145)
    ys=np.arange(len(d))[::-1]
    for ax in [a,b,c]:forestrow(ax,ys,d.province if ax==a else None,fs=7.15)
    a.barh(ys,-d.removed_Mtpa,color=BLUE,height=.64)
    a.barh(ys,d.added_Mtpa,color=RED,height=.64)
    zero(a);a.set(xlim=(-18,18),xticks=[-16,-8,0,8,16],xticklabels=['16','8','0','8','16'],xlabel='Mt clinker/year')
    b.hlines(ys,d.physical_use_decline,d.coverage_net_loss,color=MID,lw=1.15)
    b.plot(d.coverage_net_loss,ys,'s',color=BLUE,ms=4.1)
    b.plot(d.physical_use_decline,ys,'o',color=TEAL,ms=4.1,mfc='white',mew=.95)
    b.set(xlim=(-1,21),xticks=[0,5,10,15,20],xlabel='B − A (Mtce)')
    c.barh(ys,d.capture_change,height=.64,color=np.where(d.capture_change>0,RED,BLUE))
    zero(c)
    c.set(xlim=(-9,90),xticks=[0,20,40,60,80],xlabel='Implementation − plan (Mt CO₂)')
    legend(f,[(pkey(BLUE),'B only'),(pkey(RED),'A only')],42,10.4,handlelength=1.25)
    legend(f,[(lkey(BLUE,'s','none'),'Reachable'),(lkey(TEAL,'o','none',True),'Used')],94.1,10.4,handlelength=1)
    legend(f,[(pkey(RED),'Increase'),(pkey(BLUE),'Decrease')],150.6,10.4,handlelength=1.1)
    save(f,'Figure_S4')

def figureS5():
    f=fig(134)
    for l,r,lab,t in [(1,3,'a','Reachable biomass'),(91,3,'b','Output from renewed lines'),(1,66.5,'c','Biomass requiring a renewed host'),(91,66.5,'d','Last receivers of biomass sources')]:head(f,l,r,lab,t)
    z=read('coverage').query("fuel=='bio'")
    r=read('renewal').query("class_of_site=='renewed'")
    v=read('access_loss').query("fuel=='bio' and replay in ['A','N'] and reference in ['B','E']")
    a=panel(f,14,16,69.5,39.8);b=panel(f,107,16,68.5,39.8)
    c=panel(f,14,82,69.5,39.8);d=panel(f,111,82,64.5,39.8)
    for ax in [a,b,c]:grid(ax);xyears(ax,2030)
    q=z[z.key=='B']
    line(a,q.year,q.pool,GREY,None,'--',1.05)
    line(a,q.year,q.reachable_with_base,MID,'D',':',1.25,3.8)
    h=r[r.key=='B']
    b.fill_between(h.year,0,h.renewed_output_floor,color='#DFE7EB')
    for key,col,mark in [('B',BLUE,'o'),('Implement A',RED,'s')]:
        p=z[z.key==key]
        t=r[r.key==key]
        line(a,p.year,p.reachable,col,mark)
        line(b,t.year,t.annual_clinker_Mt,col,mark,'-' if key=='B' else '--')
        line(c,p.year,100*p.share_of_actual_with_no_old_host,col,mark,'-' if key=='B' else '--',openmark=key!='B')
    a.set(ylabel='Biomass (Mtce/year)',ylim=(0,62),yticks=[0,15,30,45,60])
    b.set(ylabel='Clinker (Mt/year)',ylim=(-16,550),yticks=[0,125,250,375,500])
    c.set(ylabel='Share of biomass used (%)',ylim=(-5,100),yticks=[0,25,50,75,100])
    legend(f,[(lkey(GREY,None,'--'),'Nominal supply'),(lkey(MID,'D',':'),'Year-end fleet'),(lkey(BLUE),'B'),(lkey(RED,'s'),'A')],46.5,9.8,fs=6.65,columnspacing=.95,handlelength=1.4)
    legend(f,[(pkey('#DFE7EB'),'Output floor'),(lkey(BLUE),'B'),(lkey(RED,'s','--'),'A')],140.3,9.8)
    legend(f,[(lkey(BLUE),'B'),(lkey(RED,'s','--',True),'A')],46.5,74.5)
    v=v.sort_values(['reference','replay'])
    y=np.arange(len(v))[::-1]
    axis_dots(d);left=0
    for m,cc in [(v.early_exit_through_2040,BLUE),(v.early_exit-v.early_exit_through_2040,BLUE2),(v.gross_loss-v.early_exit,'#CBD5DC')]:
        d.barh(y,m,left=left,height=.65,color=cc,ec='white',lw=.4)
        left=left+m
    assert np.allclose(left,v.gross_loss)
    labels=[('B' if t.reference=='B' else 'E')+' vs '+t.replay for t in v.itertuples()]
    d.set(yticks=y,yticklabels=labels,ylim=(-.6,3.6),xlim=(0,200),xticks=[0,50,100,150,200],xlabel='Gross coverage loss (Mtce)')
    legend(f,[(pkey(BLUE),'Early by 2040'),(pkey(BLUE2),'Early after 2040'),(pkey('#CBD5DC'),'Other')],135.8,74.5,handlelength=1.1,fs=6.9)
    save(f,'Figure_S5')


def figureS6():
    f=fig(136)
    for l,r,lab,t in [(1,3,'a','Choice of fuel schedule'),(91,3,'b','Planning cost of restoring geography'),(1,70,'c','Biogenic capture and fuel placement'),(91,70,'d','Cost of restricting fuel placement')]:
        head(f,l,r,lab,t)
    a=panel(f,25.2,16.3,58.5,39);b=panel(f,114,16.3,60.9,39)
    c=panel(f,25.2,84.6,58.5,38.5);d=panel(f,114,84.6,60.9,38.5)
    q=read('alternative_dispatch').query("case=='fixed'").set_index('assignment').loc[['Y_A','N_A','Y_N','N_N']]
    limits=read('assignment_bounds').query('basis_points==10').set_index('path')
    y=np.arange(4)[::-1]; forestrow(a,y,['A   Pooled','A   Proportional','N   Pooled','N   Proportional'],fs=6.7)
    a.hlines(y,q.primary_deliverable,q.trial_deliverable,lw=1.2,color=MID)
    a.plot(q.primary_deliverable,y,'o',mfc='white',mec=GREY,ms=4.6)
    a.plot(q.trial_deliverable,y,'s',color=TEAL,ms=4.1)
    a.plot([limits.at[i.path,i.rule+'_upper'] for i in q.itertuples()],y,'|',ms=9,mew=1.2,color=PURP)
    a.set(xlim=(200,450),xticks=np.arange(200,451,50),xlabel='Deliverable fuel (Mtce)')
    legend(f,[(lkey(GREY,'o','none',True),'Original'),(lkey(TEAL,'s','none'),'Alternative'),(Line2D([],[],marker='|',color=PURP,ms=7,mew=1.3,ls='none'),'Upper bound')],46,9.9,fs=6.9,handlelength=1)
    t=read('spatial_steps').query("first in ['Y','P'] and second in ['P','T']")
    assert list(zip(t['first'],t['second']))==[('Y','P'),('P','T'),('Y','T')]
    forestrow(b,[2,1,0],['Province caps','Local access','Both steps'])
    for i,co in enumerate([GREY,BLUE,INK]):rng(b,2-i,t.delta_L_bn.iloc[i],t.delta_U_bn.iloc[i],co,2.1,5.8)
    b.set(xlabel='Additional cost (billion CNY)',xlim=(-.8,26),xticks=np.arange(0,26,5))
    legend(f,[(pkey(GREY),'First'),(pkey(BLUE),'Second'),(pkey(INK),'Total')],137.5,9.9,fs=7.05)
    t=read('fuel_alignment').pivot(index='point',columns='fuel',values='alignment_Mt').loc[['Y_A','Y_N','A','N']]
    forestrow(c,y,['Pooled A','Pooled N','Implement A','Implement N'])
    c.barh(y+.16,t.bio,color=TEAL,height=.3)
    c.barh(y-.16,t.rdf,color=PURP,height=.3)
    zero(c)
    c.set(xlim=(-17,36),xticks=[-10,0,10,20,30],xlabel='Change from proportional (Mt CO₂)')
    legend(f,[(pkey(TEAL),'Biomass'),(pkey(PURP),'RDF')],46.2,77.3)
    t=read('placement').query("first=='Y' and unit=='CNY billion'")
    forestrow(d,y,['Biomass','RDF','Both fuels','Proportional'])
    for off,o,clr in [(.16,'A',RED),(-.16,'N',PURP)]:
        fr=t[t.owner==o].set_index('second').loc[['bio','rdf','both','N']]
        rng(d,y+off,fr.L,fr.U,clr,1.9,5.3)
    d.set(xlim=(0,4.6),xticks=np.arange(0,5),xlabel='Additional cost (billion CNY)')
    legend(f,[(pkey(RED),'Portfolio A'),(pkey(PURP),'Portfolio N')],136,77.3)
    save(f,'Figure_S6')

def figureS7():
    f=fig(137)
    for l,r,lab,t in [(1,3,'a','Utility emissions at fixed capture'),(91,3,'b','Annual saline injection limits'),(1,67,'c','One pooled plan under stress'),(91,67,'d','All low-cost plans under stress')]:head(f,l,r,lab,t)
    a=panel(f,14.2,16.7,69.4,40);b=panel(f,106.5,16.7,68.3,40)
    c=panel(f,14.2,82.5,69.4,40);d=panel(f,106.5,82.5,68.3,40)
    z=read('energy').query("job=='Implement A' and year>=2045")
    y=np.arange(4)
    for off,typ,col in [(-.25,'clean_electric',TEAL),(0,'clean_gas',BLUE),(.25,'historic_gas',RED)]:
        a.bar(y+off,z[typ],width=.232,color=col)
    a.set(ylim=(0,120),yticks=[0,30,60,90,120],xticks=y,xticklabels=z.year,ylabel='Emissions (Mt CO₂/year)')
    legend(f,[(pkey(TEAL),'Electric'),(pkey(BLUE),'Gas, low'),(pkey(RED),'Gas, historical')],46,10,fs=6.8,handlelength=1.1)
    p=read('injection').query("year>=2045 and kind=='dsa'")
    for sh,tag,clr,tint in [(-.19,'B',BLUE,BLUE0),(.19,'Implement A',RED,'#F6C8AD')]:
        q=p[p.key==tag]
        b.bar(y+sh,q.sinks,width=.347,color=tint)
        b.bar(y+sh,q.at_limit,width=.347,color=clr)
    b.set(ylim=(0,280),yticks=[0,70,140,210,280],xticks=y,xticklabels=z.year,ylabel='Used saline sinks')
    legend(f,[(pkey(BLUE),'B, at limit'),(pkey(BLUE0),'B, slack'),(pkey(RED),'A, at limit'),(pkey('#F6C8AD'),'A, slack')],136.6,10,fs=6.5,handlelength=.95,columnspacing=.9)
    for ax in [a,b,c,d]:grid(ax)
    p=read('utility_path').query("plan=='Selected'")
    t=read('utility_windows')
    for ax in [c,d]:
        ax.axhline(p.upper_limit_Mt.iloc[0],color=INK,lw=.9,ls='--')
        ax.set(ylabel='2060 emissions (Mt CO₂/year)',xlabel='Last committed year',ylim=(68,108),yticks=[70,80,90,100])
    line(c,p.through,p.optimistic_lower_Mt,RED,'o')
    v=read('utility_feasible').query("plan=='Selected'")
    c.plot(v.through,v.achieved_2060,marker='D',ls='none',c=TEAL,ms=4.2,mec='white',mew=.45)
    xyears(c,2030);xyears(d,2040)
    for k,col,ma,ls in [('Y',RED,'o','-'),('N',PURP,'s','--')]:
        q=t[t.rule==k]
        line(d,q.through,q.outer_minimum_Mt,col,ma,ls,1.25,4.2,k=='N')
    legend(f,[(lkey(RED),'Lower bound'),(lkey(TEAL,'D','none'),'Feasible'),(lkey(INK,None,'--'),'Cap')],46,74.4,fs=6.95)
    legend(f,[(lkey(RED),'Pooled'),(lkey(PURP,'s','--',True),'Proportional'),(lkey(INK,None,'--'),'Cap')],137.4,74.4,fs=6.95)
    save(f,'Figure_S7')

def figureS8():
    f=fig(126)
    head(f,1,3,'a','Eligible biomass credit')
    head(f,91,3,'b','Cost difference with the original portfolios')
    a=panel(f,24.5,15.7,59,35.3);b=panel(f,112.7,15.7,63.2,35.3)
    z=read('annual')
    y=np.arange(4)[::-1]
    forestrow(a,y,['Plan A','Implement A','Plan N','Implement N'])
    for yy,job in zip(y,['Plan A','Implement A','Plan N','Implement N']):
        p=z[z.job==job]
        cred=p.credit@p.w
        surplus=(-p.accounted).clip(lower=0)@p.w
        a.barh(yy,cred-surplus,color=TEAL,height=.62)
        a.barh(yy,surplus,left=cred-surplus,color='#87CABB',height=.62)
    a.set(xlim=(0,740),xticks=[0,175,350,525,700],xlabel='Cumulative credit (Mt CO₂)')
    legend(f,[(pkey(TEAL),'Within year'),(pkey('#87CABB'),'Negative balance')],45.5,9.5,fs=7)
    p=read('fixed_portfolios').set_index('key').loc[['w','n','yr15','noTV']]
    v=read('cases').iloc[0]
    forestrow(b,np.arange(5)[::-1],['Central','70% budget','No credit','15 years','No residual value'])
    rng(b,4,v.vs_ref_locked_L_bn,v.vs_ref_locked_U_bn,RED,lw=2.3,cap=5.6)
    rng(b,np.arange(4)[::-1],p.A_minus_B_L_bn,p.A_minus_B_U_bn,BLUE,lw=2.25,cap=5.6)
    b.set(xlim=(0,37),xticks=[0,10,20,30],xlabel='A minus B (billion CNY)')
    legend(f,[(pkey(RED),'Reference settings'),(pkey(BLUE),'Changed setting')],135,9.5,fs=6.9,handlelength=1.05)
    head(f,1,66,'c','Alternative fuel at similar cost')
    head(f,91,66,'d','Biomass at similar cost')
    for ix,(x,fu) in enumerate([(23,'af'),(114.5,'bio')]):
        ax=panel(f,x,79.8,60.5,35)
        t=read('flexibility').query('fuel==@fu').sort_values('sequence')
        yy=np.arange(6)[::-1];forestrow(ax,yy,['A, credit','A, none','N, credit','N, none','Y0, none','N0, none'])
        rng(ax,yy,t.range_lower,t.range_upper,'#AFBFC7',1.15,4.4)
        for y0,q in zip(yy,t.itertuples()):
            ax.hlines(y0,q.witness_lower,q.witness_upper,color=TEAL if q.treatment=='Credit' else PURP,lw=3.6,zorder=5)
            ax.plot(q.economic_heat,y0,'D',color=INK,ms=3.8,mec='white',mew=.5,zorder=7)
        ax.set(xlim=(150,460),xticks=[150,225,300,375,450],xlabel='Cumulative use (Mtce)')
    legend(f,[(lkey(MID,None),'Outer limits'),(pkey(TEAL),'Feasible, credit'),(pkey(PURP),'Feasible, no credit'),(lkey(INK,'D','none'),'Selected dispatch')],90,73.2,fs=7.15)
    save(f,'Figure_S8')

def figureS9():
    f=fig(146)
    head(f,1,3.2,'a','Eligibility under both rules');head(f,91,3.2,'b','Implementation cost')
    a=panel(f,14,15.2,70,44.5);b=panel(f,106,15.2,69.5,44.5)
    z=read('eligibility')
    order=['A','N','I','K','Y1','Y2','N1','N2']
    ys=np.arange(8)[::-1]
    forestrow(a,ys,order);forestrow(b,ys,order)
    a.axvline(.10,color=INK,ls=(0,(3,2)),lw=.85)
    for k,co,mark,sh in [('Y',RED,'o',.155),('N',PURP,'s',-.155)]:
        p=z[z.rule==k].set_index('portfolio').loc[order]
        for y,v in zip(ys,p.itertuples()):a.plot(v.gap_pct,y+sh,ls='none',marker=mark,ms=4.4,mew=.95,mec=co,mfc=co if v.decision=='exists' else 'white')
    a.set(xlim=(.049,.126),xticks=[.05,.075,.1,.125],xlabel='Planning gap upper bound (%)')
    rng(b,ys,p.G_L_bn,p.G_U_bn,BLUE,2.15,5.6)
    b.set(xlim=(1632,1638),xticks=np.arange(1632,1639,1),xlabel='Conditional cost (billion CNY)')
    b.ticklabel_format(axis='x',useOffset=False,style='plain')
    legend(f,[(lkey(RED,'o','none'),'Pooled'),(lkey(PURP,'s','none'),'Proportional'),(lkey(INK,None,'--'),'0.10% limit')],45.5,9.3,fs=6.9)
    head(f,1,76.3,'c','Capacity differing between portfolios')
    head(f,91,76.3,'d','Difference in feasible fuel use')
    c=panel(f,14,90,70,42);d=panel(f,106,90,70,42)
    p=read('set_physical').query('plan_bp==10')
    for ax in [c,d]:
        grid(ax)
        ax.set(xlim=(-.015,.515),xticks=np.arange(0,.51,.1),xlabel='Spatial cost tolerance (%)')
        ax.axvline(.1,lw=.75,color=GREY,ls=(0,(2,2)))
    zero(d,'y')
    for k,co,mark,ls in [('Y',RED,'o','-'),('N',PURP,'s','--')]:
        q=p[p.rule==k]
        line(c,q.real_bp/100,q.mean_capacity_floor,co,mark,ls,openmark=k=='N')
        line(d,q.real_bp/100,q.signed_heat_gap,co,mark,ls,openmark=k=='N')
    legend(f,[(lkey(RED),'Pooled'),(lkey(PURP,'s','--',True),'Proportional')],89,83.8)
    c.set(ylabel='Lower bound (Mt clinker/year)',ylim=(-3,67),yticks=np.arange(0,61,15))
    d.set(ylabel='Signed lower bound (Mtce)',ylim=(-28,22),yticks=np.arange(-20,21,10))
    save(f,'Figure_S9')


def figureS10():
    f=fig(116)
    z=read('market')
    lab=['Central','29 markets','Alternative regional weights','Ten-year regional split','Frozen 2030 weights','Historical inflow weights','Road tariff 0.30','Road tariff 0.50','No inland waterways']
    y=np.arange(len(lab))[::-1]
    head(f,1,3.4,'a','Commitment loss by market representation')
    head(f,109,3.4,'b','Transfer minus reselection')
    a=panel(f,43,18,57.5,80);b=panel(f,114.5,18,60.5,80)
    forestrow(a,y,lab,7.1);forestrow(b,y)
    legend(f,[(pkey(BLUE),'Reselect'),(pkey(RED),'Transfer A')],70,10.3)
    for col,sh,key in [(BLUE,.16,'new'),(RED,-.16,'transfer')]:
        rng(a,y+sh,z[key+'_loss_L'],z[key+'_loss_U'],col,2.0,4.8)
    assert (z[['new_loss_L','new_loss_U','transfer_loss_L','transfer_loss_U']]>0).all().all()
    a.set_xscale('log')
    a.set(xlim=(30,800),xticks=[30,50,100,200,400,800],xlabel='Loss (billion CNY, log scale)')
    a.set_xticklabels(['30','50','100','200','400','800'])
    a.xaxis.set_minor_locator(ticker.NullLocator())
    # A symmetric log axis preserves sign and includes the extreme historical-share stress without a broken axis.
    b.set_xscale('symlog',linthresh=5,linscale=.9)
    zero(b)
    for iy,r in zip(y,z.itertuples()):
        k=RED if r.transfer_minus_new_L>0 else BLUE if r.transfer_minus_new_U<0 else GREY
        rng(b,iy,r.transfer_minus_new_L,r.transfer_minus_new_U,k,lw=2,cap=5.2)
    b.set(xlim=(-5.5,850),xticks=[-5,0,5,20,100,700],xticklabels=['−5','0','5','20','100','700'],xlabel='Difference (billion CNY, symlog)')
    legend(f,[(pkey(RED),'Higher'),(pkey(BLUE),'Lower'),(pkey(GREY),'Includes zero')],143.5,10.3,fs=6.8,handlelength=1.1,columnspacing=.9)
    save(f,'Figure_S10')

def figureS11():
    f=fig(119)
    head(f,1,3.2,'a','Earlier decisions in alternative environments')
    head(f,98,3.2,'b','Savings from revising later decisions')
    z=read('early_stress')
    p=read('early_demand')
    labs=['Central','Slower contraction','Deeper contraction','No biomass credit','70% budget','Biomass share halved','Half the RDF supply','Biomass radius 75 km','Faster CCS cost decline','Slower CCS cost decline','Gas heat, low-carbon power']
    y=np.arange(len(labs))[::-1]
    a=panel(f,41,17,50.5,87);forestrow(a,y,labs,7.2)
    zero(a)
    for k,col,off in [('B',BLUE,.16),('E',TEAL,-.16)]:
        q=p[(p['first']==k)&(p.through==2030)].set_index('matrix').loc[['Central','Slower','Deeper']]
        t=z[z.benchmark==k].set_index('key').loc[['n','w','bhalf','rhalf','b75','ccfast','ccslow','cg']]
        rng(a,y+off,np.r_[q.signed_change_L_bn,t.signed_L_bn],np.r_[q.signed_change_U_bn,t.signed_U_bn],col,lw=1.45,cap=3.6)
    a.set(xlim=(-23,52),xticks=[-20,0,20,40],xlabel='Cost difference (billion CNY)')
    legend(f,[(pkey(BLUE),'A minus B'),(pkey(TEAL),'A minus E')],59,10.2)
    b=panel(f,113,17,61.7,87)
    vals=read('commitments')
    yp=np.arange(7)[::-1]
    forestrow(b,yp,[str(y) for y in FUT])
    for k,col,off in [('A',RED,.13),('N',PURP,-.13)]:
        zz=vals[vals.prior==k]
        rng(b,yp+off,zz.recovery_L_bn,zz.recovery_U_bn,col,lw=2.25,cap=5.8)
    b.set(xlim=(-1.2,43),xticks=np.arange(0,41,10),xlabel='Savings (billion CNY)',ylabel='Last committed year')
    legend(f,[(pkey(RED),'Portfolio A'),(pkey(PURP),'Portfolio N')],142,10.2)
    save(f,'Figure_S11')

def sensitivity(index):
    f=fig(181)
    rows=read('cases')
    if index==12:
        d=rows.iloc[:28].copy()
    else:
        d=pd.concat([rows.iloc[:2],rows.iloc[28:]],ignore_index=True)
    display = {
        'National pool': 'POOL',
        'Output-proportional': 'PROP',
        'Slower contraction': 'REF-Slow demand',
        'Deeper contraction': 'REF-Deep demand',
        'Slower, relative budget': 'REF-Slow, own 60% budget',
        'Deeper, relative budget': 'REF-Deep, own 60% budget',
        'Slower blending': 'Clinker ratio to 0.59',
        'Wider budget': 'Budget of 70%',
        'No exit cap': 'No net exit limit',
        'Minimum load 10%': 'Minimum utilization 10%',
        'Minimum load 40%': 'Minimum utilization 40%',
        'Seasonal limits to 2035': 'Calendar through 2035',
        'Broader renewal eligibility': 'Late renewal at 3,000 t/day',
        'No high-load premium': 'No high-load cost',
        'No AF inheritance': 'No equipment inheritance',
        'External stock ceiling': 'External stock limits in 2030',
        'Radii 75 and 30 km': 'Radii 75 km and 30 km',
        'Biomass share halved': 'Biomass sector share 25%',
        'Alternative RDF map': 'Alternate RDF distribution',
        'Disputed line excluded': 'Uncertain line excluded',
        'RDF map and roster': 'Alternate RDF and exclusion',
        'Total AF ceiling 50%': 'Combined heat limit 50%',
        'Biomass ceiling 30%': 'Biomass heat limit 30%',
        'Higher AF capital cost': 'Fuel capital cost 790.48',
        'Escalating coal price': 'Rising coal price',
        'No biomass credit': 'No biomass storage credit',
        'CCS commitment 10 yr': 'CCS service 10 years',
        'CCS commitment 15 yr': 'CCS service 15 years',
        'No terminal value': 'No terminal service value',
        'Slower CCS cost decline': 'Slow capture cost decline',
        'Faster CCS cost decline': 'Fast capture cost decline',
        'Storage and haul learning': 'Transport and storage learning',
        'Finer capture fractions': '30 treatment increments',
        'Smaller storage menu': 'Original storage menu',
        'Injection cap 26.6 Mt/yr': 'Injection limit 26.6 Mt/year',
        'Clean electric heat': 'Low-carbon electric heat',
        'Clean power and gas heat': 'Low-carbon power, gas heat',
        'Historical grid and gas': 'Historical grid, gas heat',
        'Alternative demand shares': 'Alternative projected shares',
        'Longer regional split': 'Ten-year regional split',
        'Fixed regional shares': 'Frozen 2030 shares',
        'Road tariff 0.30': 'Road rate 0.30',
        'Road tariff 0.50': 'Road rate 0.50',
        'Slower, no exit cap': 'REF-Slow, no exit limit',
        'Deeper, no exit cap': 'REF-Deep, no exit limit',
        'Wider budget, no credit': '70% budget, no credit',
    }
    labels=d.short_EN.replace(display)
    for x,letter0,s in [(1,'a','Commitment loss'),(85,'b','Fuel shortfall'),(131,'c','Capture through 2045')]:
        head(f,x,3.25,letter0,s)
    a=panel(f,44.5,19,35.5,147.7)
    b=panel(f,87.5,19,34,147.7)
    c=panel(f,132.6,19,43,147.7)
    yy=np.arange(len(d))[::-1]
    for ax in [a,b,c]:
        forestrow(ax,yy,labels if ax==a else None,fs=6.98)
        ax.axhspan(yy[1]-.5,yy[0]+.5,fc='#DCEBF1',ec='none',zorder=-2)
    a.axvspan(rows.iloc[0].loss_L_bn,rows.iloc[0].loss_U_bn,color='#BCD7E2',alpha=.72,lw=0)
    for yi,v in zip(yy,d.itertuples()):
        if v.timing=='infeasible':
            for ax in [a,b,c]:
                ax.axhspan(yi-.46,yi+.46,fc='#FAEEE8',ec='none')
                ax.text(.5,yi,'Infeasible',ha='center',va='center',fontsize=6.5,weight='bold',color=RED,transform=ax.get_yaxis_transform())
            continue
        rng(a,yi,v.loss_L_bn,v.loss_U_bn,DARK,lw=1.7,cap=4.5)
        b.hlines(yi,v.unrecoverable_pct,v.after_loss_pct,color=GREY,lw=.9)
        b.plot(v.unrecoverable_pct,yi,'o',ms=5,mec=GREY,mew=.82,mfc='white')
        b.plot(v.after_loss_pct,yi,'o',ms=2.6,color=TEAL)
        col,ma={'increase':(RED,'o'),'unresolved':(GREY,'D'),'both zero feasible':(BLUE,'s')}[v.timing]
        c.hlines(yi,0,v.early_change_Mt,color=col,alpha=.65,lw=.78)
        c.plot(v.early_change_Mt,yi,marker=ma,mec=col,mfc=col if v.timing!='unresolved' else 'white',ls='none',ms=3.65,mew=.8)
    a.set(xlim=(0,104),xticks=[0,25,50,75,100],xlabel='Billion CNY')
    b.set(xlim=(-1.5,31),xticks=[0,10,20,30],xlabel='Share of plan (%)')
    c.set(xlim=(-22,555),xticks=[0,125,250,375,500],xlabel='Change (Mt CO₂)')
    legend(f,[(pkey('#BCD7E2'),'Central pooled interval')],56.5,11.5,fs=6.65,handlelength=1.15)
    legend(f,[(lkey(GREY,'o','none',True),'Floor'),(lkey(TEAL,'o','none'),'Selected')],104,11.5,fs=6.65,handlelength=.75,columnspacing=.85)
    legend(f,[(lkey(RED,'o','none'),'Higher'),(lkey(GREY,'D','none',True),'Open'),(lkey(BLUE,'s','none'),'Zero')],153.2,11.5,fs=6.6,handlelength=.8,columnspacing=.8)
    save(f,'Figure_S'+str(index))

def figureS12():sensitivity(12)
def figureS13():sensitivity(13)



if __name__=='__main__':
    jobs={'Figure_S'+str(i):globals()['figureS'+str(i)] for i in range(1,14)}
    for name in args.only or jobs:
        if name not in jobs: raise SystemExit('Unknown figure '+name)
        jobs[name]()
