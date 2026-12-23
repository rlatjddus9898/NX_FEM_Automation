using System;
using System.Collections.Generic;
using System.Linq;
namespace Longeron {
internal sealed partial class DummyScan {
 public double EndGauge,MiddleGauge;
 V[] localMesh;
 // Rasterize original faces along the rail. Each pixel is an independent
 // line through the solid. Pair consecutive intersections, never a gap.
 public List<double[]> GaugeSamples(V[] rim,double lo,double hi){
  var samples=new List<double[]>();
  if(faces==null||faces.Count==0)return samples;
  const int n=21;
  double u=rim.Min(q=>q.X),v=rim.Min(q=>q.Y);
  double dx=(rim.Max(q=>q.X)-u)/n,dy=(rim.Max(q=>q.Y)-v)/n;
  if(dx<G.E||dy<G.E)return samples;
  u+=.473*dx;v+=.517*dy;
  var grid=new List<double>[n*n];
  if(localMesh==null)localMesh=Vertices.Select(p=>p-O).Select(p=>new V(p.Dot(U),p.Dot(W),p.Dot(A))).ToArray();
  foreach(var t in faces){
   V a=localMesh[t.I],b=localMesh[t.J],c=localMesh[t.K];
   double det=(b.X-a.X)*(c.Y-a.Y)-(b.Y-a.Y)*(c.X-a.X);
   if(Math.Abs(det)<1e-12)continue;
   int i0=(int)Math.Max(0,Math.Ceiling((Math.Min(a.X,Math.Min(b.X,c.X))-u)/dx));
   int i1=(int)Math.Min(n-1,Math.Floor((Math.Max(a.X,Math.Max(b.X,c.X))-u)/dx));
   if(i0>i1)continue;
   int j0=(int)Math.Max(0,Math.Ceiling((Math.Min(a.Y,Math.Min(b.Y,c.Y))-v)/dy));
   int j1=(int)Math.Min(n-1,Math.Floor((Math.Max(a.Y,Math.Max(b.Y,c.Y))-v)/dy));
   for(int j=j0;j<=j1;j++)for(int i=i0;i<=i1;i++){
    double x=u+i*dx-a.X,y=v+j*dy-a.Y;
    double r=(x*(c.Y-a.Y)-y*(c.X-a.X))/det,s=((b.X-a.X)*y-(b.Y-a.Y)*x)/det;
    if(r< -1e-9||s< -1e-9||r+s>1+1e-9)continue;
    int k=j*n+i;
    if(grid[k]==null)grid[k]=new List<double>();
    grid[k].Add(a.Z+r*(b.Z-a.Z)+s*(c.Z-a.Z));
   }
  }
  for(int k=0;k<grid.Length;k++){
   var line=grid[k];if(line==null)continue;
   double x=u+(k%n)*dx,y=v+(k/n)*dy;
   bool inside=false;
   for(int i=0;i<rim.Length;i++){
    V a=rim[i],b=rim[(i+1)%rim.Length];
    if((a.Y>y)!=(b.Y>y)&&x<a.X+(y-a.Y)*(b.X-a.X)/(b.Y-a.Y))inside=!inside;
   }
   if(!inside)continue;
   line.Sort();
   for(int i=line.Count-1;i>0;i--)if(line[i]-line[i-1]<G.E)line.RemoveAt(i);
   if(line.Count%2!=0)continue;
   double[] vote=null;
   for(int i=0;i<line.Count;i+=2){
    double a=line[i],b=line[i+1];
    if(a<lo-.03||b>hi+.03||b-a<.01||b<=lo||a>=hi)continue;
    if(vote!=null){vote=null;break;}
    vote=new[]{a,b};
   }
   if(vote!=null)samples.Add(vote);
  }
  return samples;
 }
}
internal sealed partial class DummyBeam {
 void SetPlateGauge(Plate p){
  if(p.Gauged||p.Skip!="")return;
  p.Gauged=true;
  bool bottom=p.Lo==0,top=p.Hi==scan.Length;
  double lo=p.Face.X,hi=p.Other.X;
  var rays=scan.GaugeSamples(p.Shape.Ring,lo,hi);
  p.Samples=rays.Count;
  double gauge=p.Thickness,center=(lo+hi)/2;
  if(rays.Count>=8){
   var group=rays.GroupBy(s=>new{A=Math.Round(s[0],2),B=Math.Round(s[1],2)}).OrderByDescending(g=>g.Count()).First();
   p.Votes=group.Count();
   if(p.Votes*2>p.Samples){
    double a=Median(group.Select(s=>s[0])),b=Median(group.Select(s=>s[1]));
    p.Measured=b-a;
    if(p.Measured<gauge-.03){
     gauge=p.Measured;center=(a+b)/2;
     Broaden(p,"원본 관통 구간 다수결 · 외곽 돌출부 제외");
    }
   }
  }
  double manual=bottom||top?scan.EndGauge:scan.MiddleGauge;
  if(manual>0){gauge=manual;Broaden(p,"두께 직접 지정 "+G.F(manual)+" mm");}
  if(manual==0&&Math.Abs(gauge-p.Thickness)<=G.E)return;
  double start=bottom?0:top?scan.Length-gauge:center-gauge/2;
  double end=top?scan.Length:start+gauge;
  G.Require(start>=0&&end<=scan.Length&&end>start&&gauge<scan.Length,"수직판 두께가 부품 범위를 벗어납니다.");
  p.Lo=start;p.Hi=end;
 }
}
}
