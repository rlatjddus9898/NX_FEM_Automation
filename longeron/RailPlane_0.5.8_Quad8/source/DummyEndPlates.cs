using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
namespace Longeron {
internal sealed partial class DummyBeam {
 // A transverse plate may completely surround the rail. On the inner
 // side of an end plate the stock is an internal loop, not a rim edge.
 readonly HashSet<CrossPatch> reserved=new HashSet<CrossPatch>();
 List<CrossPatch> observed;
 double typicalSection;
 double RimTol { get{return Math.Max(.0004,scale*8e-6);} }
 static bool Within(V p,V[] outline,double tol){
  return Enclosed(p,outline)||Gap(p,outline)<=tol;
 }
 bool Covers(V[] outline,IEnumerable<V> points){
  double tol=RimTol;
  return points.All(p=>Within(p,outline,tol));
 }
 // Collapse the short intermediate faces of an axial pad or recess into
 // the two measured main faces. Do not let the end of a second plate enter this
 // interval. The extra face must belong to the same projected footprint.
 void LevelPlate(Plate r,V[] footprint){
  double start=r.Lo,end=r.Hi;
  const double step=5.0;
  foreach(var p in observed){
   if(p==r.Face||p==r.Other||reserved.Contains(p))continue;
   bool front=p.Sign<0;
   double x=p.X;
   if(Math.Abs(x-(front?start:end))>step+RimTol||x<start-step-RimTol||x>end+step+RimTol)continue;
   if(front?x>=end-G.E:x<=start+G.E)continue;
   if(p.Area>.90*r.Shape.Area||!Covers(footprint,p.Ring))continue;
   // Bore shoulders alone do not extend the outside of a plate.
   bool outside=front?x<start-G.E:x>end+G.E;
   if(outside&&observed.Any(o=>o!=r.Face&&o!=r.Other&&o.Sign!=p.Sign&&
         (front?o.X>x+G.E&&o.X<start-G.E:o.X<x-G.E&&o.X>end+G.E)&&Overlap(o,p)))continue;
   if(outside&&plates.Any(o=>o!=r&&o.Skip==""&&o.Hi>Math.Min(x,start)+G.E&&o.Lo<Math.Max(x,end)-G.E))continue;
   // Keep the measured plate gauge. At a terminal boss, translate the
   // plate to the deck contact station instead of adding the boss height.
   if(outside&&front&&x==0&&end!=scan.Length&&r.Hi==end){
    r.Lo=0;r.Hi=end-start;
   }else if(outside&&!front&&x==scan.Length&&start!=0&&r.Lo==start){
    r.Hi=scan.Length;r.Lo=scan.Length-(end-start);
   }
   r.Levels.Add(p);reserved.Add(p);r.Flattened=true;
  }
  if(r.Flattened)Broaden(r,r.Lo==start&&r.Hi==end?"국부 단차 제거 · 주 평면 간 두께 유지":"끝단 접촉 위치 정렬 · 주 평면 간 두께 유지");
  G.Require(Math.Abs(r.Thickness-(r.Other.X-r.Face.X))<=G.E,"수직판 두께가 원본 기준면 간격과 다릅니다.");
 }
 static V[] Perimeter(V[] points){
  // Take the convex exterior only on an enclosing plate. A hollow angle
  // or a partial gusset must retain its actual concave outline.
  return SimpleOutline(points.Distinct(new XY()).ToArray());
 }
 void LocateEnclosingPlates(){
  observed=(scan.LoosePatches.Count>0?scan.LoosePatches:scan.Patches)
    .OrderBy(p=>p.X).ThenByDescending(p=>p.Area).ToList();
  typicalSection=datum==null?Median(cuts.Select(c=>c.Filled)):Math.Abs(Area(datum));
  V[] beam=Perimeter(datum??cuts.OrderBy(c=>Math.Abs(c.Filled-typicalSection)).First().Points);
  double span=Math.Abs(Area(beam));
  var rims=new Dictionary<CrossPatch,V[]>();
  foreach(var p in observed){
   if(p.Area<=typicalSection*1.03)continue;
   var outline=Perimeter(p.Ring);
   if(outline.Length<3||Area(outline)<span*.99||!Covers(outline,beam))continue;
   rims.Add(p,outline);
  }
  foreach(var a in observed){
   if(a.Sign>=0||reserved.Contains(a)||!rims.ContainsKey(a))continue;
   foreach(var b in observed){
    if(b.X<=a.X+10*G.E||b.Sign<=0||reserved.Contains(b)||!rims.ContainsKey(b))continue;
    if(b.X-a.X>scan.Length*.35)break;
    if(!Overlap(a,b))continue;
    V[] shape=Perimeter(rims[a].Concat(rims[b]).ToArray());
    double area=Area(shape);
    if(area>1.8*Math.Max(a.Area,b.Area)||area<1.03*typicalSection)continue;
    var r=new Plate{Face=a,Other=b,Lo=a.X,Hi=b.X,Wrap=true,
      Shape=new CrossPatch{X=a.X,Sign=-1,Area=area,Ring=shape}};
    if(plates.Any(p=>p.Hi>r.Lo+G.E&&p.Lo<r.Hi-G.E))continue;
    reserved.Add(a);reserved.Add(b);
    Broaden(r,"본체 단면을 감싸는 수직판 외곽 복원");
    plates.Add(r);
    LevelPlate(r,shape);
    // Prevent a nested shoulder from acting as an independent rib.
    foreach(var p in interior)if(p.X>=r.Lo-G.E&&p.X<=r.Hi+G.E&&Covers(shape,p.Ring))reserved.Add(p);
    break;
   }
  }
 }
 void FindPartialEnd(bool first){
  double station=first?0:scan.Length;
  if(plates.Any(p=>p.Skip==""&&(first?p.Lo==0:p.Hi==scan.Length)))return;
  foreach(var cap in observed.Where(p=>p.X==station&&p.Sign==(first?-1:1))){
   if((!scan.Rough&&cap.Area<typicalSection*1.04)||reserved.Contains(cap))continue;
   if(scan.Deck&&Covers(best.At(first?0:1),cap.Ring))continue;
   var hull=Perimeter(cap.Ring);
   var adjacent=interior.Where(p=>!reserved.Contains(p)&&p.Sign==-cap.Sign&&
     (scan.Rough||Math.Abs(p.X-station)<Math.Min(scan.Length*.20,scale)&&p.Area<cap.Area*.99))
    .OrderBy(p=>Math.Abs(p.X-station)).ThenByDescending(p=>p.Area);
   foreach(var inner in adjacent){
    double t=Math.Abs(inner.X-station);
    if(Shallow(inner,t)||!Covers(hull,inner.Ring))continue;
    if(!scan.Rough&&Math.Abs(cap.Area-typicalSection-inner.Area)>.35*(typicalSection+inner.Area))continue;
    var r=new Plate{Face=first?cap:inner,Other=first?inner:cap,
       Shape=inner,Lo=Math.Min(inner.X,station),Hi=Math.Max(inner.X,station)};
    plates.Add(r);reserved.Add(cap);reserved.Add(inner);break;
   }
  }
 }
 void ExtendPlateDatums(){
  foreach(var r in plates){reserved.Add(r.Face);reserved.Add(r.Other);}
  FindPartialEnd(true);FindPartialEnd(false);
  foreach(var r in plates){
   if(r.Skip!="")continue;
   if(!r.Wrap){
    V[] hull=Perimeter(r.Shape.Ring);
    LevelPlate(r,hull);
    // A step on the rim must not become a notch on the side wall.
    if(r.Levels.Count>0&&Area(hull)>r.Shape.Area*1.001&&Area(hull)<r.Shape.Area*1.30)
     r.Shape=new CrossPatch{X=r.Shape.X,Sign=r.Shape.Sign,Area=Area(hull),Ring=hull};
   }
   r.EndPlate=r.Lo==0||r.Hi==scan.Length;
   if(r.EndPlate)Broaden(r,"길이축 끝판 유지");
  }
  plates.Sort((p,q)=>p.Lo.CompareTo(q.Lo));
 }
 void FitEnclosing(Plate r){
  V[] outline=r.Shape.Ring;
  G.Require(outline.Length>=3&&(scan.Rough||outline.Length<=64),"수직판 외곽을 단순화할 수 없음");
  // For a nominally flush edge, snap the full line instead of introducing
  // a ledge smaller than the tessellation resolution.
  V[] a=best.At(r.Lo/scan.Length),b=best.At(r.Hi/scan.Length);
  var sides=RimEdges(outline,true);
  bool snap=false;
  foreach(var edge in sides){
   for(int i=0;i<a.Length;i++){
    int j=(i+1)%a.Length;
    V n=Left(a[j]-a[i]).Unit;
    if(n.Dot(edge.N)<0)n=-n;
    if(n.Dot(edge.N)<.9999999||Math.Abs(n.Dot(b[i]-a[i]))>G.E)continue;
    double h=n.Dot(a[i]);
    if(Math.Abs(n.Dot(edge.A)-h)>RimTol||Math.Abs(n.Dot(edge.B)-h)>RimTol)continue;
    edge.N=n;edge.H=h;snap=true;break;
   }
  }
  if(snap)outline=Profile(sides,a,a,0);
  G.Require(Covers(outline,a)&&Covers(outline,b),"두 단면을 모두 감싸지 못하는 판");
  r.Start=r.End=r.Tool=outline;
  r.Support=Enumerable.Repeat(-1,outline.Length).ToArray();
 }
 void AddPlateFace(Solid result,string label,V[] outline,double x){
  double t=x/scan.Length;
  Func<V,V> point=p=>World(p,t);
  if(x==0||x==scan.Length){
   result.Faces.Add(new Face(label,outline.Select(point).ToArray()));
   return;
  }
  V[] stock=best.At(t);
  // Partition the region outside the stock into planar strips. Choose a
  // direction separating all vertices, including on a 120-degree fold.
  var vertices=outline.Concat(stock).ToArray();
  V axis=new V();double bestGap=-1;
  for(int k=0;k<32;k++){
   double theta=Math.PI*(k+.5)/32;
   V n=new V(Math.Cos(theta),Math.Sin(theta),0);
   double[] positions=vertices.Select(v=>v.Dot(n)).OrderBy(v=>v).ToArray();
   double gap=double.PositiveInfinity;
   for(int i=1;i<positions.Length;i++)if(positions[i]-positions[i-1]>G.E)gap=Math.Min(gap,positions[i]-positions[i-1]);
   if(gap>bestGap){axis=n;bestGap=gap;}
  }
  V across=Left(axis);
  var edges=new Face(label,outline).Edges().Concat(new Face(label,stock).Edges()).ToArray();
  var levels=G.Dist(vertices.Select(q=>q.Dot(axis)));
  Func<Tuple<V,V>,double,V> at=(e,s)=>{
   double u=e.Item1.Dot(axis),v=e.Item2.Dot(axis);
   if(Math.Abs(u-s)<G.E)return e.Item1;
   if(Math.Abs(v-s)<G.E)return e.Item2;
   return e.Item1+(e.Item2-e.Item1)*((s-u)/(v-u));
  };
  double covered=0;
  for(int j=1;j<levels.Count;j++){
   double l=levels[j-1],h=levels[j],m=(l+h)*.5;
   var active=edges.Where(e=>(e.Item1.Dot(axis)<m)!=(e.Item2.Dot(axis)<m))
    .OrderBy(e=>at(e,m).Dot(across)).ToArray();
   G.Require(active.Length%2==0,"수직판과 본체 절단 경계 불일치");
   for(int k=0;k<active.Length;k+=2){
    var lo=active[k];var hi=active[k+1];
    if(at(lo,m).Near(at(hi,m)))continue;
    var ring=new[]{at(lo,l),at(lo,h),at(hi,h),at(hi,l)};
    var pts=ring.Where((v,i)=>!v.Near(ring[(i+3)%4])).Select(point).ToArray();
    G.Require(pts.Length>=3,"수직판 접합부의 미세 경계");
    var face=new Face(label,pts);covered+=face.Area;result.Faces.Add(face);
   }
  }
  double target=Area(outline)-Math.Abs(Area(stock));
  G.Require(Math.Abs(target-covered)<Math.Max(G.E,target*1e-6),"수직판의 노출 면적 불일치");
 }
}
}
