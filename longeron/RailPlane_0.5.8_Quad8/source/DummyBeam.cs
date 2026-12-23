using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
namespace Longeron {
// Fit one set of generators to all section rims. A generator's offset is
// affine in axial position, so even a changing width gives a planar face.
// All 2D coordinates below are relative to the frame of the original part.
internal sealed partial class DummyScan { public int RibCount,InteriorPlanes,RecoveredRibs,EndPlates,FlatPlates,WrapPlates; public bool Separate,Taper; public string Adjustment=""; }
internal sealed partial class DummyBeam {
 readonly DummyScan scan;
 readonly List<Cut> cuts=new List<Cut>();
 readonly List<Edge> lines=new List<Edge>();
 readonly List<V> cloud=new List<V>();
 double scale,total;
 sealed class Cut {
  public double T,Filled;
  public V[] Points;
  public List<Edge> Boundary=new List<Edge>();
 }
 struct Edge {
  public V P,D,N;
  public double L;
  public Edge(V a,V b){
   D=b-a;P=a+D*.5;L=D.Len;N=Left(D)*(1/L);
  }
 }
 sealed class XY:IEqualityComparer<V> {
  public bool Equals(V p,V q){return p.X==q.X&&p.Y==q.Y;}
  public int GetHashCode(V p){unchecked{return p.X.GetHashCode()*397^p.Y.GetHashCode();}}
 }
 static V Left(V p){return new V(-p.Y,p.X,0);}
 V Local(V p){p-=scan.O;return new V(p.Dot(scan.U),p.Dot(scan.W),0);}
 V World(V p,double t){return scan.O+scan.A*(t*scan.Length)+scan.U*p.X+scan.W*p.Y;}
 DummyBeam(DummyScan data){scan=data;}
 static bool Enclosed(V a,V[] ring){
  bool inside=false;
  for(int i=0,j=ring.Length-1;i<ring.Length;j=i++){
   V p=ring[i]-a,q=ring[j]-a;
   if((p.Y>0)!=(q.Y>0)&&G.Mix(p.X,q.X,p.Y/(p.Y-q.Y))>0)inside=!inside;
  }
  return inside;
 }
 static double Area(V[] p){
  double area=0;
  for(int i=1;i+1<p.Length;i++)area+=(p[i]-p[0]).Cross(p[i+1]-p[0]).Z;
  return area*.5;
 }
 // Exact vertex pairing is possible because the slicer always visits a
 // mesh edge from its lower to its higher axial coordinate. Only retry
 // with tolerance if a tessellator produced a small seam.
 List<V[]> Rims(List<Tuple<V,V>> raw,bool snap,out int inner){
  var links=new Dictionary<V,List<V>>(new XY());
  var join=snap?new Snap():null;
  inner=0;
  foreach(var s in raw){
   V a=Local(s.Item1),b=Local(s.Item2);
   if(snap){a=join.Point(a);b=join.Point(b);}
   if((a-b).Len<=1e-11)continue;
   if(!links.ContainsKey(a))links.Add(a,new List<V>(2));
   if(!links.ContainsKey(b))links.Add(b,new List<V>(2));
   if(snap&&links[a].Contains(b))continue;
   links[a].Add(b);links[b].Add(a);
  }
  if(links.Values.Any(v=>v.Count!=2))return new List<V[]>();
  var loops=new List<V[]>();
  var visited=new HashSet<V>(new XY());
  foreach(var start in links.Keys){
   if(!visited.Add(start))continue;
   V prev=start,at=links[start][0];
   var path=new List<V>{start};
   while(visited.Add(at)){
    path.Add(at);
    var nb=links[at];V next=nb[0].Equals(prev)?nb[1]:nb[0];prev=at;at=next;
   }
   if(!at.Equals(start))return new List<V[]>();
   V[] points=path.ToArray();
   double area=Area(points);
   if(Math.Abs(area)<1e-9)continue;
   if(area<0)Array.Reverse(points);
   loops.Add(points);
  }
  var outer=new List<V[]>();
  foreach(var loop in loops.OrderByDescending(Area)){
   if(outer.Any(o=>Enclosed(loop[0],o)))inner++;
   else outer.Add(loop); // a through cut can leave multiple outer islands
  }
  return outer;
 }
 void Slice(string dir,Action<string> log){
  cloud.AddRange(scan.Vertices.Select(Local));
  scale=Math.Max(cloud.Max(p=>p.X)-cloud.Min(p=>p.X),cloud.Max(p=>p.Y)-cloud.Min(p=>p.Y));
  using(var info=new StreamWriter(Path.Combine(dir,"sections.csv"),false,G.Utf))
  using(var rim=new StreamWriter(Path.Combine(dir,"outlines.csv"),false,G.Utf)){
   info.WriteLine("station,x_mm,segments,outer_loops,inner_loops_ignored,filled_area_mm2,status");
   rim.WriteLine("station,x_mm,outer_loop,vertex,u_mm,w_mm");
   for(int k=0;k<scan.Sections.Count;k++){
    int inner;var raw=scan.Sections[k];double x=scan.Stations[k];
    var rings=Rims(raw,false,out inner);
    string flag="closed";
    if(rings.Count==0&&raw.Count>0){rings=Rims(raw,true,out inner);flag="seam";}
    info.WriteLine(G.Csv(k+1,x,raw.Count,rings.Count,inner,rings.Sum(Area),rings.Count==0?"skipped":flag));
    if(rings.Count==0)continue;
    var cut=new Cut{T=x/scan.Length,Filled=rings.Sum(Area),Points=rings.SelectMany(r=>r).ToArray()};
    int id=0;
    foreach(var r in rings){
     id++;
     for(int i=0;i<r.Length;i++){
      V p=r[i];
      rim.WriteLine(G.Csv(k+1,x,id,i+1,p.X,p.Y));
      Edge e=new Edge(p,r[(i+1)%r.Length]);
      if(e.L>1e-8){cut.Boundary.Add(e);lines.Add(e);total+=e.L;}
     }
    }
    cuts.Add(cut);
   }
  }
  log("폐합 외곽 추출 "+cuts.Count+" / "+scan.Sections.Count+"개 단면 · 내부 루프 제외");
  G.Require(cuts.Count>=3&&cuts.Last().T-cuts.First().T>.5&&total>G.E,"연속된 보를 재구성할 폐합 단면이 부족합니다. sections.csv 확인");
 }
 static double Median(IEnumerable<double> xs){
  var a=xs.OrderBy(x=>x).ToArray();return (a[(a.Length-1)/2]+a[a.Length/2])*.5;
 }
 // Offsets are measured at both ends of the part.
 struct Span {
  public double Start,End;
  public Span(double a,double b){Start=a;End=b;}
  public double At(double t){return G.Mix(Start,End,t);}
 }
 readonly Dictionary<V,Span> supports=new Dictionary<V,Span>(new XY());
 Span Support(V n){
  Span result;
  if(supports.TryGetValue(n,out result))return result;
  double high=cloud.Max(p=>p.Dot(n));
  result=new Span(high,high);
  var ys=cuts.Select(c=>c.Points.Max(p=>p.Dot(n))).ToArray();
  if(plates.Any(r=>r.Wrap&&r.Skip==""))result=new Span(ys.Max(),ys.Max());
  var slopes=new List<double>();
  for(int i=0;i<cuts.Count;i++)for(int j=0;j<i;j++){
   double d=cuts[i].T-cuts[j].T;
   if(d>.25)slopes.Add((ys[i]-ys[j])/d);
  }
  double slope=Median(slopes),tol=Math.Max(.002,scale*.0005);
  // A local web or a mounting boss must not become the longitudinal
  // envelope of the entire beam, even if it is between regular cuts.
  if(!plates.Any(r=>r.Wrap&&r.Skip=="")&&scan.Patches.Count>0&&Math.Abs(slope)<=2*tol){
   double typical=Median(ys);
   if(high>typical+tol&&ys.Count(y=>Math.Abs(y-typical)<tol)>=ys.Length*.62)
    result=new Span(typical,typical);
  }
  if(Math.Abs(slope)>tol*2){
   double start=Median(ys.Select((y,i)=>y-cuts[i].T*slope));
   // Suppress isolated steps, holes and end chamfers. A true taper must
   // be persistent and reach the measured end of the external envelope.
   int count=ys.Where((y,i)=>Math.Abs(y-start-cuts[i].T*slope)<tol).Count();
   if(count>=.72*cuts.Count&&plates.Any(r=>r.Wrap))result=new Span(start,start+slope);
   else if(count>=.72*cuts.Count&&Math.Abs(high-Math.Max(start,start+slope))<Math.Max(tol*3,.06*Math.Abs(slope))){
    // A taper may be clipped at the very end by a short parallel land.
    // Keep the measured maximum and extrapolate only the smaller end.
    result=slope>0?new Span(start,high):new Span(high,start+slope);
   }
  }
  supports.Add(n,result);return result;
 }
 sealed class Direction {
  public double Weight;
  public V Sum;
 }
 List<V> Normals(){
  const int bins=360;
  var histogram=new Dictionary<int,Direction>();
  foreach(var e in lines){
   int id=((int)Math.Round(Math.Atan2(e.N.Y,e.N.X)*bins/Math.PI)+bins)%bins;
   Direction d;
   if(!histogram.TryGetValue(id,out d))histogram.Add(id,d=new Direction());
   d.Sum+=e.N*(d.Sum.Dot(e.N)<0?-e.L:e.L);d.Weight+=e.L;
  }
  var normals=new List<V>();
  foreach(Direction d in histogram.Values.OrderByDescending(v=>v.Weight)){
   if(d.Weight<total*.025&&normals.Count>0)break;
   V n=d.Sum.Unit;
   if(normals.Any(v=>Math.Abs(n.Dot(v))>.999))continue;
   if(Math.Abs(n.X)<.00005)n=new V(0,1,0);
   if(Math.Abs(n.Y)<.00005)n=new V(1,0,0);
   normals.Add(n);
   if(normals.Count==5)break;
  }
  return normals;
 }
 // For an open section find the return land parallel to the outer
 // generator. A rounded edge or a short pocket floor has little support.
 double Gauge(V n){
  double lo=-Support(-n).At(.5),width=Support(n).At(.5)-lo;
  double tol=Math.Max(scale*.0004,.002),outer=0;
  var bands=new Dictionary<int,double[]>();
  foreach(Edge e in lines){
   if(Math.Abs(e.N.Cross(n).Z)>.003)continue;
   double h=e.P.Dot(n)-lo;
   if(h<tol*2){outer+=e.L;continue;}
   if(h>=width*.49)continue;
   int k=(int)Math.Round(h/tol);
   double[] band;
   if(!bands.TryGetValue(k,out band))bands.Add(k,band=new double[2]);
   band[0]+=e.L;band[1]+=e.L*h;
  }
  if(outer<total*.012||bands.Count==0)return 0;
  var b=bands.Values.OrderByDescending(v=>v[0]).First();
  return b[0]<total*.014?0:b[1]/b[0];
 }
 static V Intersection(V n,double a,V m,double b){
  return new V(a*m.Y-b*n.Y,b*n.X-a*m.X,0)*(1/n.Cross(m).Z);
 }
 sealed class Fit {
  public string Name;
  public V[] Start,End;
  public double Cost;public Func<double,double,V[]> Shape; public double T1,T2;public bool Relief;
  public bool Variable;public double Factor=1;
  public V[] At(double t){
   if(Variable)return Shape(t,Factor);
   V[] p=new V[Start.Length];
   for(int i=0;i<p.Length;i++)p[i]=Start[i]+(End[i]-Start[i])*t;
   return p;
  }
  public double MeanArea(){return Math.Abs((Area(Start)+4*Area(At(.5))+Area(End))/6);}
 }
 Fit best;
 static double Gap(V p,V[] ring){
  double d=double.PositiveInfinity;
  for(int i=0;i<ring.Length;i++){
   V a=ring[i],v=ring[(i+1)%ring.Length]-a,w=p-a;
   V r=w-v*Math.Max(0,Math.Min(1,v.Dot(w)/v.Dot(v)));
   d=Math.Min(d,r.Dot(r));
  }
  return Math.Sqrt(d);
 }
 // Fit the perimeter, with a bounded penalty for local reliefs. Use
 // volume as a secondary discriminator between plausible cross sections.
 void Offer(string name,Func<double,double,V[]> shape,bool adjust){
  var fit=new Fit{Name=name,Start=shape(0,1),End=shape(1,1)};
  if(fit.Start==null||fit.End==null||Area(fit.Start)*Area(fit.End)<=0)return;
  double target=SkinVolume/scan.Length;
  for(int j=0;j<fit.Start.Length;j++){
   int k=(j+1)%fit.Start.Length;
   V a=fit.Start[j]-fit.Start[k],b=fit.End[j]-fit.End[k];
   if(Math.Min(a.Len,b.Len)<scale*1e-5||a.Dot(b)<=0||Math.Abs(a.Unit.Cross(b.Unit).Z)>1e-7)return;
  }
  try{
   foreach(var section in new[]{fit.Start,fit.At(.5),fit.End})
    PlanarLoops.Read(name,new Face(name,section).Edges().ToList(),new Snap());
  }catch(InvalidDataException){return;}
  double limit=scale*.09,error=0;
  foreach(var c in cuts){
   var rim=fit.At(c.T);
   foreach(Edge e in c.Boundary){
    int samples=Math.Min(12,1+(int)(e.L*16/scale));
    for(int k=0;k<samples;k++)
     error+=Math.Min(limit,Gap(e.P+e.D*((k+.5)/samples-.5),rim))*e.L/samples;
   }
  }
  fit.Cost=error/(limit*total)+.30*Math.Min(3,Math.Abs(Math.Log(fit.MeanArea()/target)))+.003*fit.Start.Length;
  if(best!=null&&best.Cost<=fit.Cost)return;
  fit.Shape=shape;
  if(balance&&adjust&&fit.MeanArea()>target*1.005){
   // Move only inside lands. Preserve every outside generator, both
   // lengths and the flange angle. Never thin a wall by more than 15%.
   double l=.85,h=1;
   for(int i=0;i<32;i++){
    double f=(l+h)*.5;
    fit.Start=shape(0,f);fit.End=shape(1,f);
    if(fit.MeanArea()>target)h=f;else l=f;
   }
  }
  best=fit;
 }
 void Block(V u){
  V w=Left(u);
  Span right=Support(u),top=Support(w),left=Support(-u),low=Support(-w);
  Func<double,double,V[]> shape=(t,f)=>{
   double a=-left.At(t),b=right.At(t),c=-low.At(t),d=top.At(t);
   double dx=(b-a)*f,dy=(d-c)*f;
   if(f==0)return new[]{u*a+w*c,u*b+w*c,u*b+w*d,u*a+w*d};
   return new[]{u*(a+dx)+w*c,u*(b-dx)+w*c,u*b+w*(c+dy),u*b+w*(d-dy),
    u*(b-dx)+w*d,u*(a+dx)+w*d,u*a+w*(d-dy),u*a+w*(c+dy)};
  };
  Offer("사각",(t,f)=>shape(t,0),false);
  // Two similar ends permit a planar octagon with the same four
  // extremes. Cutting the four corners is effective for a curved stock.
  double ratio=SkinVolume/(scan.Length*Math.Abs(Area(shape(.5,0))));
  double clip=Math.Min(.36,Math.Max(.12,Math.Sqrt(Math.Max(0,1-ratio)*.5)));
  Offer("팔각",(t,f)=>shape(t,clip),false);
 }
 void Angle(V n,V m,double tn,double tm){
  if(tn<=0||tm<=0||Math.Abs(n.Dot(m))>.96)return;
  V u=(m-n*m.Dot(n)).Unit,w=(n-m*n.Dot(m)).Unit;
  Span low=Support(-n),left=Support(-m),tip=Support(u),end=Support(w);
  var old=best;
  Offer("꺾임",(t,f)=>{
   double a=-low.At(t),b=-left.At(t),h=a+tn*f,k=b+tm*f;
   V center=Intersection(n,h,m,k);
   if(center.Dot(u)+G.E>=tip.At(t)||center.Dot(w)+G.E>=end.At(t))return null;
   return new[]{Intersection(n,a,m,b),Intersection(n,a,u,tip.At(t)),Intersection(n,h,u,tip.At(t)),
                center,Intersection(m,k,w,end.At(t)),Intersection(m,b,w,end.At(t))};
  },true);
  if(old!=best){
   best.T1=tn;best.T2=tm;
   best.Relief=HasRelief(n,low,tn)||HasRelief(m,left,tm);
  }
 }
 void Channel(V n,double baseT){
  if(baseT<=0)return;
  V m=Left(n);double l=Gauge(m),r=Gauge(-m);
  if(l<=0||r<=0)return;
  Span top=Support(n),low=Support(-n),left=Support(-m),right=Support(m);
  Offer("채널",(t,f)=>{
   double a=-low.At(t),b=top.At(t),c=-left.At(t),d=right.At(t);
   double h=a+f*baseT,j=c+f*l,k=d-f*r;
   if(h>=b||j>=k)return null;
   return new[]{n*a+m*c,n*a+m*d,n*b+m*d,n*b+m*k,n*h+m*k,n*h+m*j,n*b+m*j,n*b+m*c};
  },true);
 }
 Solid Loft(string dir,Action<string> log,bool keepRibs){
  List<V> normals=Normals();
  var signed=new List<V>();
  var gauges=new List<double>();
  foreach(V n in normals){
   Block(n);
   foreach(V v in new[]{n,-n}){
    double g=Gauge(v);Channel(v,g);
    for(int i=0;i<signed.Count;i++)Angle(v,signed[i],g,gauges[i]);
    signed.Add(v);gauges.Add(g);
   }
  }
  G.Require(best!=null,"유효한 외곽 단면을 맞출 수 없습니다.");
  BalanceSection(keepRibs,log);
  var result=Core();
  bool taper=best.Start.Where((p,i)=>!p.Near(best.End[i])).Any();scan.Taper=taper;
  string method=best.Name+" 단면 "+(taper?"선형 로프트":"스윕");
  log(method+" · 폐합 솔리드 1개 · 평면 "+result.Faces.Count+"개");
  WriteProfile(Path.Combine(dir,"profile.csv"),method,0,1);
  if(scan.Separate)SaveParts(dir,result,log);
  return WithRibs(result,dir,log,keepRibs);
 }
 void WriteProfile(string path,string method,double start,double finish){
  using(var output=new StreamWriter(path,false,G.Utf)){
   output.WriteLine("method,end,vertex,x_mm,u_mm,w_mm,world_x_mm,world_y_mm,world_z_mm");
   for(int j=0;j<2;j++){
    double t=j==0?start:finish;
    var section=best.At(t);
    for(int i=0;i<section.Length;i++){
     V q=section[i],p=World(q,t);
     output.WriteLine(G.Csv(method,j,i+1,scan.Length*t,q.X,q.Y,p.X,p.Y,p.Z));
    }
   }
  }
 }
 public static Solid Create(DummyScan data,string dir,Action<string> log,bool keepRibs=true,bool relaxRibs=true,bool balance=true){
  var builder=new DummyBeam(data);builder.balance=balance;builder.broad=relaxRibs;builder.Slice(dir,log);builder.FindRibs();
  if(data.Separate)builder.SavePanels(dir,log);
  return builder.Loft(dir,log,keepRibs);
 }
}
}
