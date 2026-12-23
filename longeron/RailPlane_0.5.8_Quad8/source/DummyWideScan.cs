using System;
using System.Collections.Generic;
using System.Linq;
using System.IO;

namespace Longeron {
internal sealed partial class DummyBeam {
 // The original path remains available for side-by-side runs. The extended
 // scan also returns nearly transverse planar regions with an axial offset
 // evaluated at the face centre.
 List<CrossPatch> InteriorFaces(){
  var visible=broad&&scan.LoosePatches.Count>0?scan.LoosePatches:scan.Patches;
  return visible.Where(f=>f.X>G.E&&f.X<scan.Length-G.E)
   .OrderBy(f=>f.X).ThenByDescending(f=>f.Area).ToList();
 }
 bool Overlap(CrossPatch a,CrossPatch b){
  if(!scan.Rough&&Math.Min(a.Area,b.Area)<.10*Math.Max(a.Area,b.Area))return false;
  // Opposite outlines can differ considerably with a counterbore, bevel
  // or different blends on the two roots. Compare overlapping spans.
  for(int k=0;k<4;k++){
   V n=new V(Math.Cos(k*Math.PI/4),Math.Sin(k*Math.PI/4),0);
   double l=-MaxProjection(a.Ring,-n),r=MaxProjection(a.Ring,n);
   double u=-MaxProjection(b.Ring,-n),v=MaxProjection(b.Ring,n);
   if(Math.Min(r,v)-Math.Max(l,u)<(scan.Rough?0:.30)*Math.Min(r-l,v-u))return false;
  }
  return true;
 }
 bool Shallow(CrossPatch p,double thickness){
  // Leave a true thin plate, even a narrow one. Suppress engraved marks
  // and shallow pads only if their projected width is also small in mm.
  if(scan.Rough)return false;
  double w=Breadth(p.Ring);
  return w<.45||(w<=5.0&&w<.55*thickness);
 }
 void PairFaces(){
  var used=new HashSet<CrossPatch>(reserved);
  double limit=Math.Min(scan.Length*.18,scale);
  var exact=new HashSet<CrossPatch>(scan.Patches);
  for(int i=0;i<interior.Count;i++){
   CrossPatch a=interior[i];
   if(used.Contains(a)||a.Sign>=0||(!broad&&a.Area<=scale*scale*.0002))continue;
   CrossPatch mate=null;
   double bestScore=double.PositiveInfinity;
   bool match=false;
   for(int j=i+1;j<interior.Count;j++){
    CrossPatch b=interior[j];double t=b.X-a.X;
    if(!scan.Rough&&t>(broad?scan.Length*.35:limit))break;
    if(t<G.E*10||b.Sign<=0||used.Contains(b))continue;
    bool same=t<=limit&&Math.Min(a.Area,b.Area)>scale*scale*.0002&&Similar(a,b);
    if(!same&&(!broad||!Overlap(a,b)))continue;
    // Prefer a closer complete end over an internal shoulder. Stop at
    // the first strict match as in 3.3 unless there is an earlier plate.
    double score=t*(1+1.8*Math.Abs(a.Area-b.Area)/Math.Max(a.Area,b.Area));
    if(score<bestScore){mate=b;match=same;bestScore=score;}
    if(same)break;
   }
   if(mate==null)continue;
   used.Add(mate);
   var rib=new Plate{Face=a,Other=mate,Shape=a,Lo=a.X,Hi=mate.X};
   plates.Add(rib);
   if(broad&&mate.Area>1.005*a.Area)rib.Shape=mate;
   double width=Breadth(a.Ring);
   bool small=width<1.12*rib.Thickness||width<.04*scale||a.Area<scale*scale*.004;
   if(!broad){
    if(small)rib.Skip="얕은 단차 또는 판 두께에 비해 작은 돌출부";
    continue;
   }
   if(small&&Shallow(rib.Shape,rib.Thickness)){
    rib.Skip="얕은 단차 또는 각인";continue;
   }
   if(small)Broaden(rib,"높이·두께 비율 제한 해제");
   if(!match)Broaden(rib,"양쪽 윤곽 차이 허용");
   if(!exact.Contains(a)||!exact.Contains(mate))Broaden(rib,"수직면 각도·평면 오차 허용");
  }
 }
 static void Broaden(Plate rib,string reason){
  rib.Relaxed=true;
  if(rib.Reason!="")rib.Reason+=" · ";
  rib.Reason+=reason;
 }
 // The contact segment can be shorter than the plate. Leave the exposed
 // parts of the underside on each side and remove just the common region.
 bool SplitContact(Plate rib,V[] left,V[] right){
  var start=new List<V>();var end=new List<V>();var sides=new List<int>();
  int n=rib.Start.Length;
  bool split=false;
  for(int i=0;i<n;i++){
   int j=(i+1)%n,k=rib.Support[i];
   V p=rib.Start[i],q=rib.Start[j],r=rib.End[i],s=rib.End[j];
   start.Add(p);end.Add(r);
   if(k<0){sides.Add(k);continue;}
   int m=(k+1)%left.Length;
   bool back=(q-p).Dot(left[m]-left[k])<0;
   V a=left[back?m:k],b=left[back?k:m];
   V c=right[back?m:k],d=right[back?k:m];
   V dir=(b-a).Unit;
   double tol=2*G.E;
   G.Require((q-a).Dot(dir)>tol&&(b-p).Dot(dir)>tol,"판과 보의 접합 길이 부족");
   if((a-p).Dot(dir)>tol){
    split=true;sides.Add(-1);start.Add(a);end.Add(c);
    G.Require((c-r).Dot(dir)>tol,"돌출부 접합 시작의 폭 변화");
   }
   sides.Add(k);
   if((q-b).Dot(dir)>tol){
    split=true;sides.Add(-1);start.Add(b);end.Add(d);
    G.Require((s-d).Dot(dir)>tol,"돌출부 접합 끝의 폭 변화");
   }
  }
  if(!split)return false;
  // A complete constant profile meets the beam face to face in NX. Do
  // not extend the free ends of an overhanging flange into empty space.
  G.Require(rib.Start.Zip(rib.End,(p,q)=>p.Near(q)).All(v=>v),"폭이 변하는 본체의 돌출 접합부");
  rib.Tool=rib.Start;
  rib.Start=start.ToArray();rib.End=end.ToArray();rib.Support=sides.ToArray();
  return true;
 }
 // Remove short fillet segments and local cutouts only on a second attempt.
 static V[] SimpleOutline(V[] ring){
  var sorted=ring.OrderBy(p=>p.X).ThenBy(p=>p.Y).ToArray();
  var hull=new List<V>();
  for(int pass=0;pass<2;pass++){
   int begin=hull.Count;
   foreach(V p in sorted){
    while(hull.Count>=begin+2){
     V v=hull[hull.Count-2],u=hull.Last();
     if((u-v).Cross(p-u).Z>0)break;
     hull.RemoveAt(hull.Count-1);
    }
    hull.Add(p);
   }
   hull.RemoveAt(hull.Count-1);
   Array.Reverse(sorted);
  }
  if(hull.Count<3)return ring;
  double threshold=Math.Sqrt(Math.Abs(Area(ring)))*.007;
  while(hull.Count>3){
   int bestIndex=-1;double dist=double.MaxValue;
   for(int k=0;k<hull.Count;k++){
    V a=hull[(k+hull.Count-1)%hull.Count],b=hull[(k+1)%hull.Count];
    double gap=Math.Abs((b-a).Unit.Cross(hull[k]-a).Z);
    if(gap<dist){dist=gap;bestIndex=k;}
   }
   if(dist>threshold&&hull.Count<=20)break;
   hull.RemoveAt(bestIndex);
  }
  return hull.ToArray();
 }
 void Recover(Plate rib){
  if(rib.Wrap){RestorePlate(rib);FitEnclosing(rib);return;}
  var shape=rib.Shape;
  try {FitRib(rib,false,shape.Ring);return;}
  catch(InvalidDataException){if(!broad)throw;}
  try {
   FitRib(rib,true,shape.Ring);
   Broaden(rib,"접합 연장 및 노출부 복원");return;
  }catch(InvalidDataException){}
  try{
   FitRib(rib,true,SimpleOutline(shape.Ring));
   Broaden(rib,"외곽 단순화 및 접합 연장");
  }catch(InvalidDataException){
   var opposite=shape==rib.Face?rib.Other:rib.Face;
   if(opposite==null)throw;
   rib.Shape=opposite;
   FitRib(rib,true,SimpleOutline(opposite.Ring));
   Broaden(rib,"반대쪽 외곽 기준 복원");
  }
 }
 Solid CombineRibs(Solid body,bool keep,out List<Plate> accepted){
  accepted=new List<Plate>();
  if(!keep)return body;
  foreach(var r in plates.Where(f=>f.Skip=="")){
   try{if(!scan.Separate||r.Tool==null)Recover(r);accepted.Add(r);}
   catch(InvalidDataException e){r.Skip=e.Message;}
  }
  if(accepted.Count==0)return body;
  try{return Assemble(body,accepted);}
  catch(InvalidDataException){if(!broad)throw;}
  // A conflicting optional candidate must not invalidate unrelated ribs.
  // Rebuild only on error, giving the strongest original contacts priority.
  var all=accepted.OrderBy(r=>r.Relaxed).ThenByDescending(r=>r.Shape.Area).ToArray();
  accepted.Clear();
  var result=body;
  foreach(var r in all){
   accepted.Add(r);
   try{result=Assemble(body,accepted);}
   catch(InvalidDataException e){accepted.Remove(r);r.Skip="결합 제외 · "+e.Message;}
  }
  return result;
 }
 void WriteDiagnostics(string dir,bool keep,Action<string> log){
  var found=new Dictionary<CrossPatch,Plate>();
  using(var csv=new StreamWriter(Path.Combine(dir,"transverse.csv"),false,G.Utf)){
   csv.WriteLine("status,start_mm,end_mm,thickness_mm,area_mm2,reason,mode,back_area_mm2,enclosing,end_plate,leveled,merged_levels,front_original_mm,back_original_mm,measured_thickness_mm,thickness_delta_mm,samples,votes,ray_gauge_mm");
   foreach(var r in plates){
    foreach(var level in r.Levels)found[level]=r;
    found[r.Face]=r;if(r.Other!=null)found[r.Other]=r;
    string decision=!keep?"보강판 유지 꺼짐":r.Skip!=""?r.Skip:r.Relaxed?r.Reason:"본체 접합";
    if(keep&&r.Skip=="")scan.RecoveredRibs+=r.Relaxed?1:0;
    csv.WriteLine(G.Csv(!keep?"disabled":r.Skip!=""?"skipped":"kept",r.Lo,r.Hi,r.Thickness,r.Face.Area,
       decision,r.Relaxed?"relaxed":"standard",r.Other==null?0:r.Other.Area,r.Wrap,r.EndPlate,r.Flattened,r.Levels.Count,r.Face.X,r.Other.X,r.Other.X-r.Face.X,r.Thickness-(r.Other.X-r.Face.X),r.Samples,r.Votes,r.Measured));
    if(keep&&(r.Skip!=""||r.Relaxed))log("수직면 "+G.F(Math.Round(r.Lo,3))+" mm · "+(r.Skip!=""?"제외":"유지")+" · "+decision);
   }
  }
  using(var csv=new StreamWriter(Path.Combine(dir,"vertical_faces.csv"),false,G.Utf)){
   csv.WriteLine("x_mm,normal_sign,area_mm2,breadth_mm,vertices,outcome,detail");
   foreach(var f in interior){
    Plate r;
    bool paired=found.TryGetValue(f,out r);
    string status=!keep?"disabled":!paired?"unpaired":r.Skip!=""?"skipped":r.Relaxed?"relaxed":"kept";
    csv.WriteLine(G.Csv(f.X,f.Sign,f.Area,Breadth(f.Ring),f.Ring.Length,status,
      !paired?"맞은편 돌출 단면 미확인":r.Skip!=""?r.Skip:r.Reason));
   }
  }
  try{RibReport(dir,keep,interior);}
  catch(Exception ex){log("수직면 비교 보고서 작성 실패 · "+ex.Message);}
 }
}
}
