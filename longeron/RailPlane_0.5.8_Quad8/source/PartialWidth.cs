using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
namespace Longeron {
partial class Job {
 public double WidthAdded;
 public List<Solid> WidthStock;

 // A true axial bevel is a connected run of faces rising between two
 // parallel, distinct longitudinal lands. Width shoulders and a fixed
 // 120 degree fold both have zero axial normal and cannot qualify.
 static bool HasAxialTransition(Solid s,V axis){
  var map=new Dictionary<Tuple<V,V>,Face>();
  foreach(var face in s.Faces)foreach(var edge in face.Edges())map[edge]=face;
  var seen=new HashSet<Face>();
  foreach(var seed in s.Faces){
   V n=seed.N;double rise=n.Dot(axis);
   V normal=n-axis*rise;
   if(Math.Abs(rise)<1e-8||normal.Len<1e-8||!seen.Add(seed))continue;
   normal=normal.Unit;
   var pending=new Queue<Face>();pending.Enqueue(seed);
   var heights=new List<double>();
   while(pending.Count!=0){
    var f=pending.Dequeue();
    foreach(var edge in f.Edges()){
     Face next;
     if(!map.TryGetValue(Tuple.Create(edge.Item2,edge.Item1),out next))continue;
     V d=next.N;
     if((d-normal).Len<G.E){
      double h=(edge.Item1-seed.P[0]).Dot(normal);
      if(heights.Any(t=>!G.Eq(t,h)))return true;
      heights.Add(h);continue;
     }
     double slope=d.Dot(axis);
     V projection=d-axis*slope;
     if(slope*rise>0&&projection.Len>1e-8&&(projection.Unit-normal).Len<G.E&&seen.Add(next))
      pending.Enqueue(next);
    }
   }
  }
  return false;
 }

 // Two sections strictly inside a vertex-free interval determine the
 // limiting profiles at both stations. A cyclic rotation of the loop is
 // harmless, but mismatched edge directions or a jump stop this path.
 static Solid RebuildWidths(Solid original,V axis,Func<V,double> x,List<double> knots){
  var body=new Solid(original.Name);
  V[] last=null;
  for(int i=1;i<knots.Count;i++){
   double l=knots[i-1],r=knots[i];
   if(r-l<4*G.E)return null;
   var a=EndSection.Simplify(StockSlice(original,axis,x,l+(r-l)*.25));
   var b=EndSection.Simplify(StockSlice(original,axis,x,l+(r-l)*.75));
   if(a==null||b==null||a.Count!=6||b.Count!=a.Count)return null;
   int n=a.Count;
   var indices=Enumerable.Range(0,n).ToList();
   var offsets=indices.Where(k=>indices.All(j=>{
    V left=a[(j+1)%n]-a[j],right=b[(j+k+1)%n]-b[(j+k)%n];
    return (left.Unit-right.Unit).Len<G.E;
   })).ToList();
   if(offsets.Count!=1)return null;
   int shift=offsets[0];
   V[] start=indices.Select(j=>a[j]*1.5-b[(j+shift)%n]*.5+axis*l).ToArray();
   V[] finish=indices.Select(j=>b[(j+shift)%n]*1.5-a[j]*.5+axis*r).ToArray();
   if(last==null)body.Faces.Add(new Face("END",start));
   else{
    int k=Array.FindIndex(last,p=>p.Near(start[0]));
    if(k<0||!indices.All(j=>start[j].Near(last[(k+j)%n])))return null;
    start=indices.Select(j=>last[(k+j)%n]).ToArray();
   }
   foreach(int j in indices){
    int e=(j+1)%n;
    var side=new Face("MERGED",start[j],start[e],finish[e],finish[j]);
    // Every extension must lie on a real plane measured in this interval.
    V normal=side.N;
    if(!original.Faces.Any(f=>Math.Abs(f.N.Dot(normal))>1-1e-9&&
       f.P.Min(x)<=l+G.E&&f.P.Max(x)>=r-G.E&&f.P.All(p=>Math.Abs((p-start[j]).Dot(normal))<G.E)))return null;
    body.Faces.Add(side);
   }
   last=finish;
  }
  if(last==null)return null;
  body.Faces.Add(new Face("END",last));body.Check();
  return body;
 }

 // Only the transverse shoulder is filled. Pass the surviving axial
 // profile to the regular volume-balanced wall solver and its CAD proof.
 internal Model PartialWidth(List<Solid> source){
  if(source.Count!=1||!Cfg.KeepWalls||!Cfg.Flatten||!Cfg.Replace||!Cfg.Square||
     Cfg.Stage<2||Cfg.StepLimit>0||Cfg.RectifiedOnly)return null;
  Solid s=source[0];
  if(s.Faces.Any(f=>new Span(0,1,0,0,f.Name).Locked))return null;
  var vertices=s.Points.Distinct().ToArray();
  foreach(var seed in s.Faces){
   V axis=-seed.N,origin=seed.P[0];
   Func<V,double> x=p=>(p-origin).Dot(axis);
   double len=vertices.Max(x);
   if(len<G.E||vertices.Min(x)<-G.E||seed.P.Any(p=>(p-origin).Len*2>len)||
      !s.Faces.Any(f=>f.P.All(q=>G.Eq(x(q),len)))||!HasAxialTransition(s,axis))continue;
   try{
    var candidate=RebuildWidths(s,axis,x,G.Dist(vertices.Select(x)));
    if(candidate==null)continue;
    var bodies=new List<Solid>{candidate};
    double add=candidate.Vol-s.Vol;
    if(add<Math.Max(.0001,s.Vol*1e-7))continue;
    var model=Model.Detect(bodies,_=>{},true);
    if(!model.Joined||model.Ribs.Count!=0||Math.Abs(model.A.Dot(axis))<1-1e-9)continue;
    var trial=new Audit{Log=_=>{}};
    var rectified=model.Rectify(Cfg,trial);
    if(trial.Ramps==0||rectified.W.Any(w=>w.Profile.Any(p=>!p.Flat)))continue;
    List<CutPlane> used;
    var cells=BodySplitter.Split(bodies,OriginalPlanes(source),out used);
    double covered=cells.Where(c=>BodySplitter.Inside(s,V.Avg(c.Points))).Sum(c=>c.Vol);
    if(Math.Abs(covered-s.Vol)>Math.Max(.0001,s.Vol*1e-7))continue;
    WidthStock=bodies;WidthAdded=add;Audit.Merges++;
    Audit.Events.Add(G.Csv("fill","width",0,len,"","","",add,"폭 단차 복원 · 축 방향 경사 유지"));
    if(Audit.Log!=null)Audit.Log("폭 단차 통합 · 추가 체적 "+G.F(add)+" mm³ · 축 경사 "+trial.Ramps+"곳 직각화 대상");
    return model;
   }catch(InvalidDataException){continue;}
  }
  return null;
 }
}
}
