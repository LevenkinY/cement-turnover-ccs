// Directed outward bounds for the double coefficients in the emitted LP.
// Build without fast-math and with contraction disabled. No optimizer library.
#include <cmath>
#include <algorithm>
#include <limits>
#include <vector>
using std::min;
using std::max;
const double inf=std::numeric_limits<double>::infinity();
inline double lo(double x){return std::nextafter(x,-inf);}
inline double hi(double x){return std::nextafter(x,inf);}
inline double mullo(double a,double b){return (a==0. || b==0.) ? 0. : lo(a*b);}
inline double mulhi(double a,double b){return (a==0. || b==0.) ? 0. : hi(a*b);}

extern "C" int certify(int nr,int nc,const int *ptr,const int *ind,const double *a,
 const char *sense,const double *b,const double *c,double c0,double *l,double *u,
 const double *pi,double ceiling,double *out){
 if(!std::numeric_limits<double>::is_iec559) return -1;
 for(int j=0;j<nc;j++){if(l[j]<-1.e90)l[j]=-inf;if(u[j]>1.e90)u[j]=inf;}
 // Include objective cutoff only for bound propagation. A verified
 // incumbent below this ceiling guarantees it contains an optimum.
 for(int it=0;it<14;it++){
  int changes=0;
  for(int i=0;i<=nr;i++){
   const bool cost=i==nr;
   const int begin=cost?0:ptr[i],end=cost?nc:ptr[i+1];
   for(int sign:{1,-1}){
    if(sign<0 && (cost||sense[i]=='<'))continue;
    if(!cost && sign>0 && sense[i]=='>')continue;
    const double right=cost?hi(ceiling-c0):sign*b[i];
    double total=0; int missing=0;
    for(int k=begin;k<end;k++){
     int j=cost?k:ind[k]; double v=sign*(cost?c[k]:a[k]);
     if(v==0.)continue;
     double w=v>0?l[j]:u[j];
     if(!std::isfinite(w)){if(++missing>1)break;continue;}
     total=lo(total+mullo(w,v));
    }
    if(missing>1)continue;
    // Each column occurs at most once in a row. Updating the upper
    // (lower) bound does not change the lower (upper) bound used above.
    for(int k=begin;k<end;k++){
     int j=cost?k:ind[k];double v=sign*(cost?c[k]:a[k]);
     if(v==0.)continue;
     double w=v>0?l[j]:u[j];
     if(missing && std::isfinite(w))continue;
     double other=missing?total:lo(total-mullo(w,v));
     double q=hi(right-other)/v;
     if(v>0 && hi(q)<u[j]){u[j]=hi(q);changes++;}
     if(v<0 && lo(q)>l[j]){l[j]=lo(q);changes++;}
     if(!(l[j]<=u[j]))return -2;
    }
   }
  }
  out[0]=it+1;
  if(!changes)break;
 }
 std::vector<double> low(c,c+nc),high(c,c+nc);
 double base=c0; int clipped=0;
 for(int i=0;i<nr;i++){
  if(!std::isfinite(pi[i]))return -3;
  double p=pi[i];
  if((sense[i]=='<' && p>0) || (sense[i]=='>' && p<0)){p=0.;clipped++;}
  if(p==0.)continue;
  base=lo(base+mullo(p,b[i]));
  for(int k=ptr[i];k<ptr[i+1];k++){
   int j=ind[k];
   low[j]=lo(low[j]-mulhi(p,a[k]));
   high[j]=hi(high[j]-mullo(p,a[k]));
  }
 }
 double correction=0,negative=0;int unbounded=0;
 for(int j=0;j<nc;j++){
  double t=min(min(mullo(l[j],low[j]),mullo(u[j],low[j])),
               min(mullo(l[j],high[j]),mullo(u[j],high[j])));
  if(!std::isfinite(t)){unbounded++;continue;}
  correction=lo(correction+t); if(t<0.)negative=lo(negative+t);
 }
 out[1]=clipped;out[2]=base;out[3]=correction;out[4]=negative;out[5]=lo(base+correction);
 return unbounded;
}
