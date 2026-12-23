using System;
using System.Linq;
using System.IO;
using System.Collections.Generic;
namespace Longeron {
internal sealed partial class DummyScan {
 internal sealed class Land {
  public V N;public double H,Area,Cover,Slope;
  public List<double> Axial=new List<double>();
  public List<V> Rim=new List<V>();
  public List<Tuple<double,double>> Hits=new List<Tuple<double,double>>();
  public double Score{get{return Area*Cover;}}
  public string Use="";
 }
 internal List<Land> Planes=new List<Land>();
 // Pool separated patches on the same infinite plane. Measure the union of
 // their axial intervals so a row of pads cannot vote like a continuous wall.
 void GatherPlanes(){
  double eps=Math.Max(.015,Length*1e-5);
  var sorted=faces.Where(t=>Math.Abs(t.N.Dot(A))<.35).OrderByDescending(t=>t.Area);
  var buckets=new Dictionary<int,List<Land>>();
  foreach(var t in sorted){
   V n=new V(t.N.Dot(U),t.N.Dot(W),0).Unit*(reversed?-1:1);
   V p=Vertices[t.I]-O,q=Vertices[t.J]-O,r=Vertices[t.K]-O;
   double slope=-t.N.Dot(A)/Math.Sqrt(1-Math.Pow(t.N.Dot(A),2))*(reversed?-1:1);
   if(Math.Abs(slope)<.0001)slope=0;
   V normal=U*n.X+W*n.Y-A*slope;
   double h=normal.Dot((p+q+r)*(1.0/3));
   int key=(int)Math.Round(h/eps);
   Land plane=null;List<Land> group;
   for(int j=key-1;j<=key+1&&plane==null;j++){
    if(!buckets.TryGetValue(j,out group))continue;
    foreach(var l in group){
     if(n.Dot(l.N)<.9999995)continue;
     var axis=U*l.N.X+W*l.N.Y-A*l.Slope;
     if(Math.Abs(axis.Dot(p)-l.H)<=eps&&Math.Abs(axis.Dot(q)-l.H)<=eps&&Math.Abs(axis.Dot(r)-l.H)<=eps){plane=l;break;}
    }
   }
   if(plane==null){
    plane=new Land{N=n,H=h,Slope=slope};Planes.Add(plane);
    if(!buckets.TryGetValue(key,out group))buckets[key]=group=new List<Land>();
    group.Add(plane);
   }
   plane.Area+=t.Area;
   var x=p.Dot(A);var y=q.Dot(A);var z=r.Dot(A);
   plane.Axial.Add(x);plane.Axial.Add(y);plane.Axial.Add(z);
   plane.Hits.Add(Tuple.Create(Math.Min(x,Math.Min(y,z)),Math.Max(x,Math.Max(y,z))));
   foreach(var point in new[]{p,q,r})plane.Rim.Add(new V(point.Dot(U),point.Dot(W),0));
  }
  foreach(var l in Planes){
   double end=0;
   foreach(var hit in l.Hits.OrderBy(k=>k.Item1)){
    l.Cover+=Math.Max(0,hit.Item2-Math.Max(end,hit.Item1))/Length;
    end=Math.Max(end,hit.Item2);
   }
   l.Hits.Clear();
  }
  Planes=Planes.OrderByDescending(l=>l.Score).ToList();
 }
}
internal sealed partial class DummyBeam {
 V[] datum;
 sealed class Wall {
  public DummyScan.Land Outer,Inner;
  public V Axis,Along;
  public double Low,High;public Func<double,double> Tip;
  public double Gauge{get{return High-Low;}}
  public void Orient(V toward){
   if(Outer.N.Dot(toward)>0){var tmp=Inner;Inner=Outer;Outer=tmp;}
   Axis=-Outer.N;Low=-Outer.H;High=Inner.H;
  }
  public void Mark(string name){Outer.Use=name+"_outer";Inner.Use=name+"_inner";}
 }
 Func<double,double> TipAt(V dir,Wall wall){
  double edge=Math.Max(MaxProjection(wall.Outer.Rim.ToArray(),dir),MaxProjection(wall.Inner.Rim.ToArray(),dir));
  var cap=scan.Planes.Where(l=>l.Cover>.25&&l.N.Dot(dir)>.99999&&Math.Abs(Math.Max(l.H,l.H+l.Slope*scan.Length)-edge)<wall.Gauge&&
   l.Rim.Any(p=>p.Dot(wall.Axis)>=wall.Low-RimTol&&p.Dot(wall.Axis)<=wall.High+RimTol))
   .OrderByDescending(l=>l.Score).FirstOrDefault();
  if(cap==null)return t=>edge;
  cap.Use="edge";
  return t=>cap.Slope==0?cap.H:Math.Min(edge,cap.H+cap.Slope*scan.Length*t);
 }
 void BuildPlanes(string dir){
  var planes=scan.Planes.Where(l=>l.Slope==0&&l.Cover>.12).Take(96).ToArray();
  var pairs=new List<Wall>();
  foreach(var a in planes){
   if(pairs.Any(w=>Math.Abs(w.Axis.Dot(a.N))>.99999))continue;
   var b=planes.FirstOrDefault(l=>l.N.Dot(a.N)<-.99999&&l.H+a.H>RimTol);
   if(b==null)continue;
   var wall=new Wall{Outer=a,Inner=b};wall.Orient(-a.N);pairs.Add(wall);
  }
  using(var csv=new StreamWriter(Path.Combine(dir,"planes.csv"),false,G.Utf)){
   csv.WriteLine("role,normal_u,normal_w,local_offset_mm,area_mm2,coverage,axial_slope");
   try{
    G.Require(pairs.Count>0,"서로 마주보는 길이 방향 평면이 없습니다. planes.csv 확인");
    var x=pairs[0];
    var y=pairs.Skip(1).FirstOrDefault(w=>Math.Abs(w.Axis.Dot(x.Axis))<.999&&
       Math.Max(w.Outer.Area,w.Inner.Area)>w.Gauge*scan.Length);
    if(y==null){
     V u=Left(x.Axis);var hi=TipAt(u,x);var lo=TipAt(-u,x);
     G.Require(Math.Min(hi(0)+lo(0),hi(1)+lo(1))>RimTol,"판 폭을 구할 수 없습니다.");
     var n=x.Axis;
     best=new Fit{Name="직선 판",Shape=(t,f)=>new[]{n*x.Low-u*lo(t),n*x.High-u*lo(t),n*x.High+u*hi(t),n*x.Low+u*hi(t)}};
     x.Mark("A");
    }else{
     V corner=Intersection(x.Axis,(x.Low+x.High)*.5,y.Axis,(y.Low+y.High)*.5);
     foreach(var w in new[]{x,y}){
      var d=Left(w.Axis);
      if((V.Avg(w.Outer.Rim)-corner).Dot(d)<0)d=-d;
      w.Along=d;
     }
     x.Orient(y.Along);y.Orient(x.Along);
     x.Tip=TipAt(x.Along,x);y.Tip=TipAt(y.Along,y);
     x.Mark("A");y.Mark("B");
     TraceDeck(x,y,dir);
     best=new Fit{Name="평면 교차",T1=x.Gauge,T2=y.Gauge,Relief=true,Shape=(t,f)=>{
      double h=x.Low+x.Gauge*f,k=y.Low+y.Gauge*f;
      var elbow=Intersection(x.Axis,h,y.Axis,k);
      if(elbow.Dot(x.Along)>=x.Tip(t)||elbow.Dot(y.Along)>=y.Tip(t))return null;
      var pts=new[]{Intersection(x.Axis,x.Low,y.Axis,y.Low),Intersection(x.Axis,x.Low,x.Along,x.Tip(t)),
       Intersection(x.Axis,h,x.Along,x.Tip(t)),elbow,Intersection(y.Axis,k,y.Along,y.Tip(t)),Intersection(y.Axis,y.Low,y.Along,y.Tip(t))};
      if(Area(pts)<0)Array.Reverse(pts,1,pts.Length-1);
      return pts;
     }};
    }
    best.Variable=scan.Deck;
    datum=best.Shape(.5,1);
    G.Require(datum!=null&&Area(datum)>G.E,"기준 평면의 교차로 유효한 외곽을 만들 수 없습니다.");
    best.Start=best.Shape(0,1);best.End=best.Shape(1,1);
    G.Require(best.Start!=null&&best.End!=null,"끝면과 기준 평면 교차 실패");
    scan.Taper=best.Start.Where((p,i)=>!p.Near(best.End[i])).Any();
   }finally{
    foreach(var l in scan.Planes)csv.WriteLine(G.Csv(l.Use,l.N.X,l.N.Y,l.H,l.Area,l.Cover,l.Slope));
   }
  }
 }
 public static Solid FromPlanes(DummyScan data,string dir,Action<string> log,bool keep,bool relax,bool adjust){
  var builder=new DummyBeam(data){balance=adjust,broad=relax};
  return builder.MakePlaneBody(dir,log,keep);
 }
 Solid MakePlaneBody(string dir,Action<string> log,bool keep){
  var projected=scan.Vertices.Select(Local).ToArray();
  scale=Math.Max(projected.Max(p=>p.X)-projected.Min(p=>p.X),projected.Max(p=>p.Y)-projected.Min(p=>p.Y));
  BuildPlanes(dir);
  log("기준 평면 직접 교차 · "+best.Name+" · 단면 스테이션 미사용");
  interior=InteriorFaces();scan.InteriorPlanes=interior.Count;
  if(keep){
   if(broad)LocateEnclosingPlates();
   PairFaces();
   if(broad)ExtendPlateDatums();
   if(scan.Separate)SeparatePlates();
  }
  if(scan.Deck){
   log("양 끝 체결부 및 중간 폭 보존 · "+breaks.Count+"개 위치 · widths.csv");
   plates.RemoveAll(p=>IsWidthWall(p));
  }
  foreach(var p in plates)SetPlateGauge(p);
  if(scan.Separate)SavePanels(dir,log);
  BalanceSection(keep,log);
  var result=Core();
  WriteProfile(Path.Combine(dir,"profile.csv"),best.Name,0,1);
  if(scan.Separate)SaveParts(dir,result,log);
  return WithRibs(result,dir,log,keep);
 }
}
}
