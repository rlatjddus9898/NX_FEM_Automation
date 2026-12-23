using System;
using System.Linq;
using System.IO;
using System.Collections.Generic;
namespace Longeron {
partial class DummyScan {public bool Deck;}
partial class DummyBeam {
 readonly List<double> breaks=new List<double>();
 bool fromLeft;

 // Each point stores axial distance and projected free-edge coordinate.
 // Use both skins so a recessed pocket in just one skin cannot move the edge.
 List<V> EdgeSamples(Wall w){
  int n=1000;double step=scan.Length/n;
  var h=Enumerable.Repeat(double.NegativeInfinity,n).ToArray();
  var ends=new List<double>();
  var edges=new List<Tuple<double,double,double,double>>();
  foreach(var skin in new[]{w.Outer,w.Inner}){
   for(int i=0;i<skin.Rim.Count;i++){
    int j=i%3==2?i-2:i+1;
    double a=skin.Axial[i],b=skin.Axial[j],u=skin.Rim[i].Dot(w.Along),v=skin.Rim[j].Dot(w.Along);
    if(b<=a+G.E)continue;
    ends.Add(a);ends.Add(b);edges.Add(Tuple.Create(a,b,u,v));
    int low=Math.Max(0,(int)Math.Ceiling(a/step-.5)),high=Math.Min(n-1,(int)Math.Floor(b/step-.5));
    for(int k=low;k<=high;k++){
     double z=(k+.5)*step;
     h[k]=Math.Max(h[k],u+(v-u)*(z-a)/(b-a));
    }
   }
  }
  var valid=h.Where(v=>!double.IsInfinity(v)).ToArray();
  if(valid.Length<.65*n)return null;
  // Missing strips are usually a rib root. Bridge them only between observed lands.
  int prev=-1;
  for(int i=0;i<n;i++)if(!double.IsInfinity(h[i])){
   for(int k=prev+1;k<i;k++)h[k]=prev<0?h[i]:h[prev]+(h[i]-h[prev])*(k-prev)/(i-prev);
   prev=i;
  }
  for(int i=prev+1;i<n;i++)h[i]=h[prev];
  // Fill repeated local inward cuts from the highest continuous edge on
  // either side of the central region. A broad U has one low region.
  var filtered=new double[n];
  for(int i=0;i<n;i++)filtered[i]=Median(h.Skip(Math.Max(0,i-2)).Take(5));
  for(int i=n/2-1;i>=0;i--)filtered[i]=Math.Max(filtered[i],filtered[i+1]);
  for(int i=n/2+1;i<n;i++)filtered[i]=Math.Max(filtered[i],filtered[i-1]);
  h=filtered;
  double lowEnd=Median(h.Take(25)),highEnd=Median(h.Skip(n-25)),middle=h.Skip(n/4).Take(n/2).OrderBy(v=>v).ElementAt(n*9/20);
  double tol=Math.Max(.1,scale*.001);
  if(Math.Min(lowEnd,highEnd)-middle<2*tol)return null;
  var trace=new List<V>{new V(0,lowEnd,0)};
  // Smooth small axial interruptions, keeping vertical shoulders as paired limits.
  for(int i=0;i<n;i++){
   double v=h[i];
   if(i<2)v=lowEnd;
   if(i>=n-2)v=highEnd;
   trace.Add(new V((i+.5)*step,v,0));
  }
  trace.Add(new V(scan.Length,highEnd,0));
  var chain=new List<V>();
  Simplify(trace,0,trace.Count-1,tol,chain);
  chain.Add(trace.Last());
  if(chain.Count<4||chain.Count>100)return null;
  // Intersect fitted neighbouring lines to recover a sharp change of slope.
  var result=new List<V>{chain[0]};
  for(int i=1;i<chain.Count-1;i++){
   V p=chain[i-1],q=chain[i],r=chain[i+1];
   double a=(q.Y-p.Y)/(q.X-p.X),b=(r.Y-q.Y)/(r.X-q.X);
   double x=q.X,y=q.Y;
   if(Math.Abs(a)>5||Math.Abs(b)>5){
    x=Math.Abs(a)>5?(p.X+q.X)/2:(q.X+r.X)/2;
   }else{
    var candidates=ends.Where(e=>Math.Abs(e-q.X)<=step*1.1).OrderBy(e=>Math.Abs(e-q.X));
    if(candidates.Any())x=candidates.First();
    y+=Math.Abs(a)<Math.Abs(b)?a*(x-q.X):b*(x-q.X);
   }
   if(x<result.Last().X-G.E||x>=scan.Length-G.E)return null;
   result.Add(new V(x,y,0));
  }
  result.Add(chain.Last());
  // Snap to the actual exposed edge, not to the centre of a sampling bin.
  var exact=new List<V>();
  for(int k=0;k<result.Count;k++){
   double x=result[k].X;
   if(k>0&&Math.Abs(x-result[k-1].X)<RimTol)continue;
   double left=double.NegativeInfinity,right=double.NegativeInfinity;
   foreach(var e in edges){
    if(e.Item1>x+RimTol||e.Item2<x-RimTol)continue;
    double v=e.Item3+(e.Item4-e.Item3)*Math.Max(0,Math.Min(1,(x-e.Item1)/(e.Item2-e.Item1)));
    if(e.Item1<x-RimTol)left=Math.Max(left,v);
    if(e.Item2>x+RimTol)right=Math.Max(right,v);
   }
   double wanted=result[k].Y;
   if(k>0&&k+1<result.Count&&Math.Abs(left-right)>tol&&
      !double.IsInfinity(left)&&!double.IsInfinity(right)&&
      Math.Min(Math.Abs(left-wanted),Math.Abs(right-wanted))<2*step){
    exact.Add(new V(x,left,0));exact.Add(new V(x,right,0));
   }else{
    double v=Math.Max(left,right);
    exact.Add(new V(x,Math.Abs(v-wanted)<step*2?v:wanted,0));
   }
  }
  var clean=new List<V>();
  Simplify(exact,0,exact.Count-1,.01,clean);clean.Add(exact.Last());
  return clean;
 }
 static void Simplify(List<V> points,int i,int j,double tol,List<V> output){
  var d=(points[j]-points[i]).Unit;int index=-1;double best=tol;
  for(int k=i+1;k<j;k++){
   double gap=Math.Abs(d.Cross(points[k]-points[i]).Z);
   if(gap>best){index=k;best=gap;}
  }
  if(index<0||output.Count>100){output.Add(points[i]);return;}
  Simplify(points,i,index,tol,output);Simplify(points,index,j,tol,output);
 }
 double EdgeValue(List<V> knots,double x){
  for(int i=1;i<knots.Count;i++){
   var p=knots[i-1];var q=knots[i];
   if(q.X-p.X<G.E)continue;
   if(x<q.X-G.E||fromLeft&&x<=q.X+G.E)
    return p.Y+(q.Y-p.Y)*Math.Max(0,Math.Min(1,(x-p.X)/(q.X-p.X)));
  }
  return knots.Last().Y;
 }
 void TraceDeck(Wall a,Wall b,string dir){

  foreach(var w in new[]{a,b}){
   var chain=EdgeSamples(w);
   if(chain==null)continue;
   foreach(var p in chain){
    var close=breaks.Where(z=>Math.Abs(z-p.X)<RimTol).ToArray();
    if(close.Length==0)breaks.Add(p.X);
   }
   for(int i=0;i<chain.Count;i++)chain[i]=new V(breaks.OrderBy(z=>Math.Abs(z-chain[i].X)).First(),chain[i].Y,0);
   w.Tip=t=>EdgeValue(chain,t*scan.Length);
  }
  if(breaks.Count==0)return;
  breaks.Sort();scan.Deck=true;
  V root=Intersection(a.Axis,a.High,b.Axis,b.High);
  using(var f=new StreamWriter(Path.Combine(dir,"widths.csv"),false,G.Utf)){
   f.WriteLine("station_mm,limit,wing_A_mm,wing_B_mm");
   foreach(var z in breaks)foreach(bool before in new[]{true,false}){
    if(before&&z==0||!before&&z==scan.Length)continue;
    fromLeft=before;
    f.WriteLine(G.Csv(z,before?"-":"+",a.Tip(z/scan.Length)-root.Dot(a.Along),b.Tip(z/scan.Length)-root.Dot(b.Along)));
   }
  }
  fromLeft=false;
 }
 V[] DeckAt(double x,bool before){
  fromLeft=before;
  try{return best.Shape(x/scan.Length,best.Factor);}finally{fromLeft=false;}
 }
 double Integral(double low,double high){
  double volume=0;
  var xs=G.Dist(breaks.Where(x=>x>low&&x<high).Concat(new[]{low,high}));
  for(int i=1;i<xs.Count;i++){
   double a=xs[i-1],b=xs[i];
   volume+=(b-a)*(Area(DeckAt(a,false))+Area(DeckAt(b,true)))*.5;
  }
  return volume;
 }
 bool IsWidthWall(Plate p){
  if(p.Wrap)return false;
  double t=(p.Lo+p.Hi)*.5;
  return new[]{p.Face,p.Other}.All(side=>side.Ring.All(q=>Within(q,DeckAt(t,false),RimTol)));
 }
 void Shoulders(Solid s,Plate[] wraps){
  foreach(var z in breaks.Skip(1).Take(breaks.Count-2)){
   if(wraps.Any(p=>z>=p.Lo&&z<=p.Hi))continue;
   var a=DeckAt(z,true);var b=DeckAt(z,false);
   for(int i=0;i<a.Length;i++){
    int k=(i+1)%a.Length;
    if(a[i].Near(b[i])||a[k].Near(b[k])||Math.Abs((a[k]-a[i]).Cross(b[i]-a[i]).Z)<G.E)continue;
    double t=z/scan.Length;
    s.Faces.Add(new Face("SHOULDER_"+i,World(a[i],t),World(a[k],t),World(b[k],t),World(b[i],t)));
   }
  }
 }
 Solid DeckCore(){
  var s=new Solid("DUMMY");
  s.Faces.Add(new Face("END_A",best.Start.Select(p=>World(p,0)).ToArray()));
  s.Faces.Add(new Face("END_B",best.End.Select(p=>World(p,1)).ToArray()));
  for(int k=1;k<breaks.Count;k++){
   double lo=breaks[k-1],hi=breaks[k];
   var a=DeckAt(lo,false);var b=DeckAt(hi,true);
   G.Require(a!=null&&b!=null,"체결부 폭이 플랜지 안쪽 교차선에 도달했습니다.");
   for(int i=0;i<a.Length;i++){
    int j=(i+1)%a.Length;
    s.Faces.Add(new Face("DECK_"+i,World(a[i],lo/scan.Length),World(a[j],lo/scan.Length),World(b[j],hi/scan.Length),World(b[i],hi/scan.Length)));
   }
  }
  Shoulders(s,new Plate[0]);s.Conform();s.Check();
  G.Require(Math.Abs(s.Vol-Integral(0,scan.Length))<s.Vol*1e-6,"체결부 단면 적분 체적 오류");
  return s;
 }
}
}
