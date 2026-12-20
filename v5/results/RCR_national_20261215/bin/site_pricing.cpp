// Reuse the same outward arithmetic and bound propagation as the national audit.
// All rows with row_id == 0 are priced. A positive id denotes a local constraint.
#include "round_down.cpp"
extern "C" int price_owned(int nr,int nc,const int* ptr,const int* ind,const double* a,
 const char* sense,const double* b,const double* c,double* l,double* u,const double* pi,
 double cap,const int* row_id,const int* col_id,double* price,double* stats){
 int rc=certify(nr,nc,ptr,ind,a,sense,b,c,0.,l,u,pi,cap,stats);
 if(rc!=0)return rc;
 std::vector<double> high(c,c+nc);
 std::copy(c,c+nc,price);
 double fixed=0.,err=0.;
 for(int i=0;i<nr;i++){
  if(row_id[i]){
   for(int k=ptr[i];k<ptr[i+1];k++)if(col_id[ind[k]]!=row_id[i])return -10;
   continue;
  }
  auto w=pi[i];
  if((w>0. && sense[i]=='<')||(w<0. && sense[i]=='>'))w=0.;
  if(w==0.)continue;
  fixed=lo(fixed+mullo(w,b[i]));
  for(int k=ptr[i];k<ptr[i+1];k++){
   auto j=ind[k];
   price[j]=lo(price[j]-mulhi(w,a[k]));
   high[j]=hi(high[j]-mullo(w,a[k]));
  }
 }
 for(int j=0;j<nc;j++){
  if(!(std::isfinite(l[j])&&std::isfinite(u[j])&&price[j]<=high[j]))return -11;
  // For x<0 use a lower correction on the interval error in the linear term.
  if(l[j]<0)err=lo(err+mullo(hi(high[j]-price[j]),l[j]));
  if(!col_id[j])fixed=lo(fixed+min(mullo(l[j],price[j]),mullo(u[j],price[j])));
 }
 stats[6]=fixed;stats[7]=err;stats[8]=lo(err+fixed);
 return std::isfinite(stats[8])?0:-12;
}
