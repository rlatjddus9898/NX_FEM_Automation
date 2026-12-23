using System;
using System.Collections.Generic;
using System.Linq;
using System.IO;
namespace Longeron {
partial class Job {
 // Cut strictly between two consecutive vertex stations. An individual
 // side can be concave, so pair all crossings in order along its cut line.
 // Return the section translated back to the first end of the rail.
 static Face StockSlice(Solid s,V axis,Func<V,double> x,double at){
  var edges=new List<Tuple<V,V>>();var snap=new Snap();
  foreach(var f in s.Faces){
   var hits=new List<V>();
   foreach(var e in f.Edges()){
    double a=x(e.Item1)-at,b=x(e.Item2)-at;
    if(Math.Abs(a)<G.E||Math.Abs(b)<G.E)return null;
    if((a<0)==(b<0))continue;
    V p=e.Item1+(e.Item2-e.Item1)*(a/(a-b))-axis*at;
    hits.Add(snap.Point(p));
   }
   if(hits.Count==0)continue;
   if(hits.Count%2!=0)return null;
   V along=axis.Cross(f.N);
   hits=hits.OrderBy(p=>p.Dot(along)).ToList();
   for(int i=0;i<hits.Count;i+=2)edges.Add(Tuple.Create(hits[i],hits[i+1]));
  }
  try{
   var loops=PlanarLoops.Read("SECTION",edges,snap);
   return loops.Count==1?loops[0].Orient(-axis):null;
  }catch(InvalidDataException){return null;}
 }

 // One or both ends can be in a weight-relief pocket. Try the wider
 // measured lands first, then inspect the interior for an intact section.
 static IEnumerable<Face> StockSections(Solid s,Face end,Face other,V axis,double len,Func<V,double> x,double[] stations){
  var opposite=new Face(other.Name,other.P.Select(p=>p-axis*len).ToArray()).Orient(-axis);
  foreach(var cap in new[]{end,opposite}.OrderByDescending(f=>f.Area))yield return cap;
  foreach(int i in Enumerable.Range(1,stations.Length-1).OrderByDescending(k=>stations[k]-stations[k-1])){
   if(stations[i]-stations[i-1]<=2*G.E)continue;
   var slice=StockSlice(s,axis,x,(stations[i]+stations[i-1])*.5);
   if(slice!=null)yield return slice;
  }
 }

 static bool StockSupported(Solid s,Solid candidate,Shell section,double len,Func<V,double> x){
  var walls=section.Patches.GroupBy(p=>p.Region).Select(g=>g.First()).ToList();
  foreach(var side in candidate.Faces.Skip(2)){
   V n=side.N,o=side.P[0];
   var wall=walls.FirstOrDefault(w=>Math.Abs(w.Normal.Dot(n))>1-1e-9&&side.Area>1.5*w.T*len);
   // Never use a section of a free taper as the new datum. The face
   // has to exist on the measured part, over this side of the section.
   V u=(side.P[1]-o).Unit;
   double width=side.Area/len;
   var support=s.Faces.Where(f=>n.Dot(f.N)>1-1e-9&&
     f.P.All(q=>Math.Abs((q-o).Dot(n))<G.E)&&
     f.P.Max(q=>(q-o).Dot(u))>G.E&&f.P.Min(q=>(q-o).Dot(u))<width-G.E)
     .OrderBy(f=>f.P.Min(x));
   // The narrow tips must be supported throughout. Never fill a change
   // in flange width. Interior lands thinner axially than the wall itself
   // may be transverse ribs, and are not a sufficient datum on their own.
   double from=0,reached=0;bool found=false;
   foreach(var face in support){
    double a=face.P.Min(x),b=face.P.Max(x);
    if(a>reached+G.E){
     if(wall==null)break;
     from=a;
    }
    reached=Math.Max(reached,b);
    if((wall==null&&reached>=len-G.E)||(wall!=null&&
      (from<G.E||reached>=len-G.E||reached-from>=wall.T-G.E))){found=true;break;}
   }
   if(!found)return false;
  }
  return true;
 }

 // A partial-width relief cannot be represented by a single thickness
 // function t(x). Restore a sweep only after proving that it contains
 // the entire original solid and that its lands and tips are supported.
 internal static Solid RecoverSection(List<Solid> source,Settings cfg){
  if(source.Count!=1||!cfg.Flatten||!cfg.Replace||!cfg.Square||cfg.StepLimit>0||cfg.RectifiedOnly)return null;
  var s=source[0];
  if(s.Faces.Any(f=>new Span(0,1,0,0,f.Name).Locked))return null;
  var vertices=s.Points.Distinct().ToArray();
  var triedAxes=new List<V>();
  foreach(var seed in s.Faces){
   V axis=-seed.N,origin=seed.P[0];
   if(triedAxes.Any(n=>Math.Abs(axis.Dot(n))>1-1e-12))continue;
   Func<V,double> x=q=>(q-origin).Dot(axis);
   double len=vertices.Max(x);
   if(len<G.E||vertices.Min(x)<-G.E||seed.P.Any(p=>(p-origin).Len*2>len))continue;
   var first=s.Faces.Where(f=>f.P.All(q=>G.Eq(x(q),0))).ToList();
   if(first.Count==0||first[0]!=seed)continue;
   var end=EndSection.Join(first,-axis);
   var opposite=EndSection.Join(s.Faces.Where(f=>f.P.All(q=>G.Eq(x(q),len))).ToList(),axis);
   if(end==null||opposite==null||end.P.Any(p=>(p-origin).Len*2>len))continue;
   triedAxes.Add(axis);
   if(cfg.KeepWalls&&HasAxialTransition(s,axis))return null;
   V sweep=axis*len;
   var tried=new List<List<V>>();
   var stations=G.Dist(vertices.Select(x)).ToArray();
   foreach(var profile in StockSections(s,end,opposite,axis,len,x,stations)){
    var a=EndSection.Simplify(profile);
    if(a==null||a.Count<4||a.Count>48||a.Count%2!=0)continue;
    if(tried.Any(b=>b.Count==a.Count&&a.All(p=>b.Any(q=>p.Near(q)))))continue;
    tried.Add(a);
    var candidate=new Solid(s.Name);
    candidate.Faces.Add(new Face(end.Name,a.ToArray()));
    candidate.Faces.Add(new Face(opposite.Name,a.Select(p=>p+sweep).ToArray()));
    foreach(var e in candidate.Faces[0].Edges())
     candidate.Faces.Add(new Face("MERGED",e.Item1,e.Item2,e.Item2+sweep,e.Item1+sweep));
    candidate.Check();
    if(candidate.Vol-s.Vol<Math.Max(.0001,s.Vol*1e-7))continue;
    var section=RecoveredSection(new List<Solid>{candidate},cfg,null);
    if(section==null||!StockSupported(s,candidate,section,len,x))continue;
    // Partition at every measured plane. The convex cells are wholly
    // inside or outside the source. A raised pad or rib outside the
    // sweep must prevent its use even if the net volume is larger.
    List<CutPlane> used;
    var cells=BodySplitter.Split(new List<Solid>{candidate},OriginalPlanes(source),out used);
    double covered=cells.Where(c=>BodySplitter.Inside(s,V.Avg(c.Points))).Sum(c=>c.Vol);
    if(Math.Abs(covered-s.Vol)<=Math.Max(.0001,s.Vol*1e-7))return candidate;
   }
  }
  return null;
 }
}
}
