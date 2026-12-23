using System;
using System.Collections.Generic;
using System.Linq;
using System.IO;
namespace Longeron {
partial class DummyBeam {
 // Recover the long sides common to both broad faces. Short arcs and
 // recess walls do not define the plate perimeter. Use the side wall
 // vertices between the two planes to recover the chamfer allowance.
 void RestorePlate(Plate r){
  if(Math.Min(r.Face.Ring.Length,r.Other.Ring.Length)<20)return;
  var front=RimEdges(r.Face.Ring,false);
  var rear=RimEdges(r.Other.Ring,false);
  var sides=new List<RimLine>();
  double tol=Math.Max(RimTol,.002);
  foreach(var e in front){
   if(!rear.Any(f=>f.N.Dot(e.N)>.999999&&Math.Abs(e.H-f.H)<tol))continue;
   if(sides.Any(f=>f.N.Dot(e.N)>.999999&&Math.Abs(e.H-f.H)<tol))continue;
   sides.Add(e);
  }
  if(sides.Count<3||sides.Count>32)return;
  var pts=scan.Vertices.Where(p=>{double x=(p-scan.O).Dot(scan.A);return x>r.Lo+tol&&x<r.Hi-tol;}).Select(Local).ToList();
  foreach(var e in sides){
   V t=(e.B-e.A).Unit;
   double ext=0;
   foreach(var p in pts){
    double d=(e.A-p).Dot(e.N);
    if(d<=ext||d>Math.Min(3,r.Thickness*.35))continue;
    if((p-e.A).Dot(t)>=-tol&&(p-e.B).Dot(t)<=tol)ext=d;
   }
   e.H-=ext;
  }
  try{
   var shape=Profile(sides,new V[0],new V[0],0);
   var a=Area(shape);
   if(a<.8*r.Shape.Area||a>1.12*r.Shape.Area||!Covers(shape,best.At(r.Lo/scan.Length))||!Covers(shape,best.At(r.Hi/scan.Length)))return;
   if(shape.Any(p=>Gap(p,r.Shape.Ring)>scale*.10))return;
   r.Shape=new CrossPatch{X=r.Lo,Sign=-1,Area=a,Ring=shape};
  }catch(InvalidDataException){return;}
 }
 bool balance;
 bool HasRelief(V n,Span outside,double gauge){
  // Look for shallower inner lands at several stations, not just an
  // isolated hole or one transverse flange.
  int count=0;
  foreach(var cut in cuts){
   double bottom=-outside.At(cut.T);
   if(cut.Boundary.Any(e=>Math.Abs(e.N.Cross(n).Z)<.002&&e.L>gauge&&
       e.P.Dot(n)>bottom+.12*gauge&&e.P.Dot(n)<bottom+.9*gauge))count++;
  }
  return count>=Math.Max(3,cuts.Count*.10);
 }
 Solid Core(){
  if(scan.Deck)return DeckCore();
  V[] a=best.Start.Select(q=>World(q,0)).ToArray(),b=best.End.Select(q=>World(q,1)).ToArray();
  var result=new Solid("DUMMY");
  result.Faces.Add(new Face("END_A",a));result.Faces.Add(new Face("END_B",b));
  for(int i=0;i<a.Length;i++){
   int j=(i+1)%a.Length;
   result.Faces.Add(new Face("SIDE_"+(i+1),a[i],a[j],b[j],b[i]));
  }
  result.Check();
  G.Require(Math.Abs(result.Vol-best.MeanArea()*scan.Length)<result.Vol*1e-6,"단면 적분과 폐합 체적 불일치");
  return result;
 }
 double TrialVolume(double f,bool keep){
  best.Factor=f;best.Start=best.Shape(0,f);best.End=best.Shape(1,f);
  G.Require(best.Start!=null&&best.End!=null,"내측 기준면 교차 실패");
  var body=Core();
  var test=new List<Plate>();
  if(keep)foreach(var r in plates.Where(p=>p.Skip=="")){
   // Do not mutate any decisions or contact data for the published shape.
   var copy=new Plate{Lo=r.Lo,Hi=r.Hi,Face=r.Face,Other=r.Other,Shape=r.Shape,Wrap=r.Wrap,EndPlate=r.EndPlate};
   Recover(copy);test.Add(copy);
  }
  return test.Count==0?body.Vol:Assemble(body,test).Vol;
 }
 void BalanceSection(bool keep,Action<string> log){
  if(best.T1<=0)return;
  double f=1;
  bool enabled=balance&&broad&&best.Relief;
  if(enabled){
   try{
    double a=1,va=TrialVolume(a,keep),target=scan.Volume;
    if(va>target*1.001){
     double b=1;
     // Rebuild contacts as the two inner lands move. Use the measured
     // volume of the whole union, including the hidden overlaps.
     for(int i=0;i<9&&Math.Abs(va-target)>target*1e-7;i++){
      double next=i==0?Math.Max(.30,target/va):b;
      double vol=TrialVolume(next,keep);
      if(Math.Abs(vol-target)<target*1e-7){f=next;break;}
      G.Require(Math.Abs(vol-va)>1e-6,"목표 체적 범위 초과");
      b=next+(target-vol)*(next-a)/(vol-va);
      G.Require(b>=.25&&b<=1,"목표 두께 범위 초과");
      a=next;va=vol;
     }
     if(f==1)throw new InvalidDataException("두께 수렴 실패");
    }
   }catch(InvalidDataException ex){log("체적 보정 보류 · 기본 두께 유지 · "+ex.Message);f=1;}
  }else if(balance)return;
  best.Factor=f;best.Start=best.Shape(0,f);best.End=best.Shape(1,f);
  scan.Adjustment=" · "+(f<1?"등가":"기본")+" 두께 "+(f*best.T1).ToString("0.###",G.CI)+" / "+(f*best.T2).ToString("0.###",G.CI)+" mm";
  log("본체"+scan.Adjustment);
 }
}
}
