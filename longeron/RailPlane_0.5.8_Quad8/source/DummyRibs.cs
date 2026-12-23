using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
namespace Longeron {
// Reconstruct transverse material at its measured stations. All auxiliary
// planar calculations use the original beam frame, including on rotated parts.
internal sealed partial class DummyBeam {
 sealed class Plate {
  public CrossPatch Face,Other;
  public string Reason="";
  public bool Relaxed,Wrap,EndPlate,Flattened;
  public readonly List<CrossPatch> Levels=new List<CrossPatch>();
  public CrossPatch Shape;
  public double Lo,Hi,Measured; public int Samples,Votes; public bool Gauged;
  public string Skip="";
  public int[] Support;
  public V[] Start,End,Tool;
  public double Thickness { get{return Hi-Lo;} }
 }
 readonly List<Plate> plates=new List<Plate>();
 double SkinVolume;
 static double MaxProjection(V[] points,V dir){
  double extent=double.NegativeInfinity;
  foreach(V p in points)extent=Math.Max(extent,p.Dot(dir));
  return extent;
 }
 static double Breadth(V[] ring){
  double width=double.PositiveInfinity;
  // Minimum projected width in the directions of the actual edges.
  for(int i=0;i<ring.Length;i+=Math.Max(1,ring.Length/120)){
   V d=ring[(i+1)%ring.Length]-ring[i];
   if(d.Len<G.E)continue;
   V n=Left(d).Unit;
   width=Math.Min(width,MaxProjection(ring,n)+MaxProjection(ring,-n));
  }
  return width;
 }
 static bool Similar(CrossPatch a,CrossPatch b){
  if(Math.Abs(a.Area-b.Area)>.20*Math.Max(a.Area,b.Area))return false;
  double tol=Math.Max(.02,.07*Math.Sqrt(a.Area));
  for(int i=0;i<16;i++){
   double angle=Math.PI*i/8;
   V v=new V(Math.Cos(angle),Math.Sin(angle),0);
   if(Math.Abs(MaxProjection(a.Ring,v)-MaxProjection(b.Ring,v))>tol)return false;
  }
  return true;
 }
 bool broad;
 List<CrossPatch> interior;
 void FindRibs(){
  SkinVolume=scan.Volume;
  interior=InteriorFaces();
  scan.InteriorPlanes=interior.Count;
  scan.RecoveredRibs=0;
  if(broad)LocateEnclosingPlates();
  PairFaces();
  if(broad)ExtendPlateDatums();
  if(scan.Separate)SeparatePlates();
  var active=plates.Where(p=>p.Skip=="").ToArray();
  if(active.Length==0)return;
  double typical=Median(cuts.Select(c=>c.Filled));
  double extra=active.Sum(p=>(p.Wrap?Math.Max(0,p.Shape.Area-typical):p.Shape.Area)*p.Thickness);
  if(active.Any(p=>p.Wrap)){
   // Exclude the plates from the gauge target. Machined steps on a large
   // cap can remove more volume than an entire thin beam flange.
   SkinVolume=typical*scan.Length;
  }else if(extra<scan.Volume*.65)SkinVolume-=extra;
  var main=cuts.Where(c=>!active.Any(r=>c.T*scan.Length>=r.Lo-G.E&&c.T*scan.Length<=r.Hi+G.E)).ToList();
  // A thin plate may lie entirely between cuts. Use the mesh face pair,
  // never a sampled station number, for the two actual end locations.
  if(main.Count>=5&&main.Last().T-main.First().T>.5&&main.Count<cuts.Count){
   cuts.Clear();cuts.AddRange(main);lines.Clear();total=0;
   foreach(Cut cut in cuts)foreach(Edge e in cut.Boundary){lines.Add(e);total+=e.L;}
  }
 }
 sealed class RimLine {
  public V A,B,N;
  public double H;
  public int Side=-1;
  public RimLine(V a,V b){A=a;B=b;N=Left(b-a).Unit;H=N.Dot(a);}
 }
 // Recover straight lands across a fillet. Short facets disappear at
 // intersections of the original tangent lines, not by shortening the rib.
 List<RimLine> RimEdges(V[] ring,bool extend){
  double longest=0;
  for(int i=0;i<ring.Length;i++)longest=Math.Max(longest,(ring[i]-ring[(i+1)%ring.Length]).Len);
  var panel=new List<RimLine>();
  for(int i=0;i<ring.Length;i++){
   V p=ring[i],q=ring[(i+1)%ring.Length];
   if((q-p).Len<(scan.Rough?G.E:longest*(extend?.005:.027)))continue;
   var e=new RimLine(p,q);
   if(panel.Count>0&&panel.Last().N.Dot(e.N)>.999999)panel.Last().B=q;
   else panel.Add(e);
  }
  if(panel.Count>2&&panel[0].N.Dot(panel.Last().N)>.999999)panel.RemoveAt(panel.Count-1);
  return panel;
 }
 static bool OnEdge(V p,V a,V b,double tol){
  V d=b-a;double q=(p-a).Dot(d.Unit);
  return q>=-tol&&q<=d.Len+tol&&Math.Abs(d.Unit.Cross(p-a).Z)<tol;
 }
 static bool StrictlyInside(V p,V[] ring,double tol){
  for(int i=0;i<ring.Length;i++)if(OnEdge(p,ring[i],ring[(i+1)%ring.Length],tol))return false;
  return Enclosed(p,ring);
 }
 void MatchSide(RimLine edge,V[] baseLoop,double contactTol,bool extend){
  double gap=contactTol,sign=Math.Sign(Area(baseLoop));
  for(int j=0;j<baseLoop.Length;j++){
   V a=baseLoop[j],b=baseLoop[(j+1)%baseLoop.Length],d=(b-a).Unit;
   V normal=Left(d)*(-sign);
   if(normal.Dot(edge.N)<(extend?(scan.Rough?.85:.978):.99985))continue;
   double h=normal.Dot(a);
   double dist=Math.Max(Math.Abs(normal.Dot(edge.A)-h),Math.Abs(normal.Dot(edge.B)-h));
   double x=(edge.A-a).Dot(d),y=(edge.B-a).Dot(d);
   if(dist>=gap||Math.Max(x,y)<G.E||Math.Min(x,y)>(b-a).Len-G.E)continue;
   if(!extend&&(Math.Min(x,y)<-contactTol||Math.Max(x,y)>(b-a).Len+contactTol))continue;
   gap=dist;edge.Side=j;edge.N=normal;edge.H=h;
  }
 }
 V[] Profile(List<RimLine> edges,V[] beam,V[] other,double overlap){
  int n=edges.Count;var poly=new V[n];var heights=new double[n];
  for(int i=0;i<n;i++){
   RimLine e=edges[i];
   heights[i]=e.Side<0?e.H:Math.Min(beam[e.Side].Dot(e.N),other[e.Side].Dot(e.N))-overlap;
  }
  for(int i=0;i<n;i++){
   int prev=(i+n-1)%n;V m=edges[prev].N,v=edges[i].N;
   G.Require(Math.Abs(m.Cross(v).Z)>.005,"판 외곽의 평행선 또는 미세 분할");
   poly[i]=Intersection(m,heights[prev],v,heights[i]);
   if(overlap==0)foreach(V p in beam)if((p-poly[i]).Len<Math.Max(.0003,scale*5e-6)){poly[i]=p;break;}
  }
  G.Require(Area(poly)>G.E,"보강판 윤곽 방향 또는 면적 오류");
  PlanarLoops.Read("RIB",new Face("RIB",poly).Edges().ToList(),new Snap());
  return poly;
 }
 void CheckRim(Plate rib,V[] ring,V[] beam,bool extend){
  double tol=G.E*2;
  if(!scan.Rough)G.Require(extend?Area(ring)<4*rib.Shape.Area&&Area(ring)>.20*rib.Shape.Area:Math.Abs(Area(ring)-rib.Shape.Area)<rib.Shape.Area*.28,"복원 윤곽과 원본 판의 외곽 차이 과다");
  for(int i=0;i<ring.Length;i++){
   int support=rib.Support[i];
   V p=ring[i],q=ring[(i+1)%ring.Length];
   if(support>=0){
    V a=beam[support],b=beam[(support+1)%beam.Length];
    G.Require(OnEdge(p,a,b,tol)&&OnEdge(q,a,b,tol),"접합부가 본체 폭을 벗어남");
   }else{
    G.Require(!StrictlyInside((p+q)*.5,beam,tol)&&!StrictlyInside(p,beam,tol),"판이 주단면 내부로 들어감");
    for(int j=0;j<beam.Length;j++){
     V a=beam[j],b=beam[(j+1)%beam.Length];
     if(OnEdge(p,a,b,tol)||OnEdge(q,a,b,tol))continue;
     G.Require((q-p).Cross(a-p).Z*(q-p).Cross(b-p).Z>=0||
               (b-a).Cross(p-a).Z*(b-a).Cross(q-a).Z>=0,"보강판과 본체가 교차함");
    }
   }
  }
 }
 void FitRib(Plate rib,bool extend,V[] ring){
  var edges=RimEdges(ring,extend);
  G.Require(edges.Count>=3&&(scan.Rough||edges.Count<=(extend?64:24)),"판 외곽을 단순 직선으로 복원할 수 없음");
  V[] a=best.At(rib.Lo/scan.Length),b=best.At(rib.Hi/scan.Length);
  V[] mid=best.At((rib.Lo+rib.Hi)/2/scan.Length);
  double gap=extend?Math.Max(.1,scan.Rough?Math.Max(.15*scale,Breadth(ring)):Math.Min(.15*scale,.60*Breadth(ring))):Math.Max(.02,Math.Min(.045*scale,.15*Breadth(ring)));
  foreach(var e in edges){
   MatchSide(e,mid,gap,extend);
   // For a flush full-width flange the free plate edges must be exactly
   // coplanar with the beam sides. Snap the supporting LINE before forming
   // either loop, so NX Unite cannot leave a microscopic ledge at the foot.
   if(e.Side>=0)continue;
   double tol=Math.Max(.0003,scale*5e-6);
   for(int j=0;j<mid.Length;j++){
    V n=Left(mid[(j+1)%mid.Length]-mid[j]).Unit;
    if(n.Dot(e.N)<0)n=-n;
    if(n.Dot(e.N)<.999999||Math.Abs((b[j]-a[j]).Dot(n))>G.E)continue;
    double h=mid[j].Dot(n);
    if(Math.Abs(e.A.Dot(n)-h)>tol||Math.Abs(e.B.Dot(n)-h)>tol)continue;
    e.N=n;e.H=h;break;
   }
  }
  rib.Support=edges.Select(e=>e.Side).ToArray();
  G.Require(rib.Support.Any(i=>i>=0),"주단면에서 맞닿은 면을 찾지 못함");
  rib.Start=Profile(edges,a,a,0);rib.End=Profile(edges,b,b,0);
  if(extend&&SplitContact(rib,a,b)){
   CheckRim(rib,rib.Start,a,true);CheckRim(rib,rib.End,b,true);
   return;
  }
  CheckRim(rib,rib.Start,a,extend);CheckRim(rib,rib.End,b,extend);
  // Give NX Unite a positive intersection at the feet. Only the portion
  // hidden inside the main beam changes. The visible outline stays fixed.
  double overlap=Math.Min(.009,scale*.0001);
  rib.Tool=Profile(edges,a,b,overlap);
  for(int i=0;i<rib.Tool.Length;i++){
   V q=rib.Tool[i];
   if((q-rib.Start[i]).Len>G.E&&!Enclosed(q,a)&&!OnBoundary(q,a)||
      (q-rib.End[i]).Len>G.E&&!Enclosed(q,b)&&!OnBoundary(q,b)){
    rib.Tool=Profile(edges,a,b,0);break;
   }
  }
 }
 static bool OnBoundary(V point,V[] polygon){
  for(int i=0;i<polygon.Length;i++)
   if(OnEdge(point,polygon[i],polygon[(i+1)%polygon.Length],G.E*2))return true;
  return false;
 }
 sealed class Foot {
  public Plate Plate;
  public int Edge;
  public V Point(double x,bool next){
   int index=(Edge+(next?1:0))%Plate.Start.Length;
   return Plate.Start[index]+(Plate.End[index]-Plate.Start[index])*((x-Plate.Lo)/Plate.Thickness);
  }
 }
 V BeamPoint(int side,double x,bool before=false){
  if(scan.Deck)return DeckAt(x,before)[side];
  return best.Start[side]+(best.End[side]-best.Start[side])*(x/scan.Length);
 }
 // Subtract each attached strip from the affected beam side before
 // adding the rib. No coincident internal contact faces are exported.
 void PanelSide(Solid body,int index,List<Foot> feet,Plate[] wraps){
  int next=(index+1)%best.Start.Length;
  var levels=G.Dist(new[]{0.0,scan.Length}.Concat(breaks).Concat(wraps.SelectMany(r=>new[]{r.Lo,r.Hi})).Concat(feet.SelectMany(f=>new[]{f.Plate.Lo,f.Plate.Hi})));
  V along=(best.Start[next]-best.Start[index]).Unit;
  for(int k=1;k<levels.Count;k++){
   double lo=levels[k-1],hi=levels[k],mid=(lo+hi)*.5;
   if(wraps.Any(f=>mid>f.Lo&&mid<f.Hi))continue;
   V p=BeamPoint(index,lo),q=BeamPoint(index,hi,true);
   Action<V,V> strip=(u,v)=>{
    double x=along.Dot(u-p),y=along.Dot(v-q);
    G.Require(Math.Min(x,y)>-G.E,"수직 보강판 접합 영역이 서로 겹칩니다.");
    if(Math.Max(x,y)>G.E){
     V[] pts=new[]{World(p,lo/scan.Length),World(u,lo/scan.Length),World(v,hi/scan.Length),World(q,hi/scan.Length)};
     string key=wraps.Length>0&&feet.Count>0?"PLATE_SIDE_"+index+"_"+wraps.Count(r=>r.Hi<=mid):"SIDE_"+(index+1);
     body.Faces.Add(new Face(key,pts.Where((pt,i)=>!pt.Near(pts[(i+3)%4])).ToArray()));
    }
   };
   foreach(var foot in feet.Where(f=>mid>f.Plate.Lo&&mid<f.Plate.Hi)
           .OrderBy(f=>Math.Min(along.Dot(f.Point(mid,false)),along.Dot(f.Point(mid,true))))){
    bool reverse=along.Dot(foot.Point(mid,false)-foot.Point(mid,true))>0;
    strip(foot.Point(lo,reverse),foot.Point(hi,reverse));
    p=foot.Point(lo,!reverse);q=foot.Point(hi,!reverse);
   }
   strip(BeamPoint(next,lo),BeamPoint(next,hi,true));
  }
 }
 Solid Assemble(Solid baseBody,List<Plate> accepted){
  var result=new Solid("DUMMY");
  var wraps=accepted.Where(r=>r.Wrap).ToArray();
  for(int i=0;i<2;i++){
   bool first=i==0;
   if(wraps.Any(r=>first?r.Lo==0:r.Hi==scan.Length))continue;
   Face cap=baseBody.Faces[i];
   string label=accepted.Any(r=>first?r.Lo==0:r.Hi==scan.Length)?"PLATE_END_"+i:cap.Name;
   result.Faces.Add(new Face(label,cap.P.ToArray()));
  }
  var footprints=best.Start.Select(q=>new List<Foot>()).ToArray();
  int number=0;double expected=baseBody.Vol;
  foreach(Plate plate in accepted){
   number++;
   double t0=plate.Lo/scan.Length,t1=plate.Hi/scan.Length;
   V[] a=plate.Start.Select(p=>World(p,t0)).ToArray(),b=plate.End.Select(p=>World(p,t1)).ToArray();
   if(plate.Wrap){
    AddPlateFace(result,"PLATE_"+number+"_A",plate.Start,plate.Lo);
    AddPlateFace(result,"PLATE_"+number+"_B",plate.End,plate.Hi);
    if(scan.Deck)expected-=Integral(plate.Lo,plate.Hi);
    else expected-=plate.Thickness*(Math.Abs(Area(best.At(t0)))+4*Math.Abs(Area(best.At((t0+t1)*.5)))+Math.Abs(Area(best.At(t1))))/6;
   }else{
    result.Faces.Add(new Face(plate.Lo==0?"PLATE_END_0":"RIB_"+number+"_A",a));
    result.Faces.Add(new Face(plate.Hi==scan.Length?"PLATE_END_1":"RIB_"+number+"_B",b));
   }
   for(int i=0;i<a.Length;i++){
    int j=(i+1)%a.Length,side=plate.Support[i];
    if(side<0)result.Faces.Add(new Face("WEB_"+number+"_"+i,a[i],a[j],b[j],b[i]));
    else footprints[side].Add(new Foot{Plate=plate,Edge=i});
   }
   V[] mid=plate.Start.Zip(plate.End,(u,v)=>(u+v)*.5).ToArray();
   expected+=plate.Thickness*(Area(plate.Start)+4*Area(mid)+Area(plate.End))/6;
  }
  for(int i=0;i<footprints.Length;i++)PanelSide(result,i,footprints[i],wraps);
  if(scan.Deck)Shoulders(result,wraps);
  var snap=new Snap();
  foreach(var f in result.Faces)f.P=f.P.Select(snap.Point).ToList();
  result.Conform();result.Check();
  G.Require(Math.Abs(result.Vol-expected)<Math.Max(.001,expected*1e-6),"수직 보강판 결합 후 체적 불일치");
  return result;
 }
 Solid WithRibs(Solid body,string dir,Action<string> log,bool keep){
  scan.RibCount=0;
  List<Plate> accepted;
  Solid result=CombineRibs(body,keep,out accepted);
  if(keep&&!scan.Separate&&scan.Additional.Count>0)result=TryExtras(body,result,accepted,log);
  scan.EndPlates=accepted.Count(r=>r.EndPlate);
  scan.FlatPlates=accepted.Count(r=>r.Flattened);
  scan.WrapPlates=accepted.Count(r=>r.Wrap);
  WriteDiagnostics(dir,keep,log);
  if(keep){
   foreach(var r in accepted){
    double target=r.EndPlate?scan.EndGauge:scan.MiddleGauge;
    G.Require(target<=0||Math.Abs(r.Thickness-target)<G.E,"수직판 지정 두께 불일치");
   }
   if(scan.EndGauge>0&&!accepted.Any(r=>r.EndPlate))log("주의 · 두께를 지정한 끝판이 검출되지 않았습니다.");
   if(scan.MiddleGauge>0&&!accepted.Any(r=>!r.EndPlate))log("주의 · 두께를 지정한 중간판이 검출되지 않았습니다.");
  }
  if(accepted.Count==0)return body;
  // In native recovery overlap the stock and each enclosing end plate,
  // keeping the stock end inside the plate to avoid a coplanar outer seam.
  // The full length profile stays available for comparison and STEP checks.
  if(accepted.Any(r=>r.Wrap&&r.EndPlate)){
   double start=0,finish=1;
   foreach(var r in accepted.Where(o=>o.Wrap&&o.EndPlate)){
    if(r.Lo==0)start=.5*r.Hi/scan.Length;
    if(r.Hi==scan.Length)finish=.5*(1+r.Lo/scan.Length);
   }
   G.Require(start<finish,"끝판 사이의 본체 길이가 유효하지 않습니다.");
   WriteProfile(Path.Combine(dir,"native_profile.csv"),"native",start,finish);
  }
  using(var file=new StreamWriter(Path.Combine(dir,"ribs.dat"),false,new System.Text.UTF8Encoding(false))){
   foreach(var r in accepted){
    file.WriteLine("R|"+(scan.A*r.Thickness)+"|"+String.Join("|",r.Tool.Select(q=>World(q,r.Lo/scan.Length).ToString())));
    log("수직 보강판 유지 · 위치 "+r.Lo.ToString("0.###",G.CI)+" mm · 두께 "+r.Thickness.ToString("0.###",G.CI)+" mm");
   }
  }
  scan.RibCount=accepted.Count;
  log("본체와 수직 보강판 "+accepted.Count+"개 결합 · 단일 폐합 솔리드 · 평면 "+Step.FaceCount(result)+"개");
  return result;
 }
}
}
