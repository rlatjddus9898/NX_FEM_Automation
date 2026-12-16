using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
namespace Longeron {
static class EndSection {
 // A planar end may have been partitioned at the fold. Cancel only true,
 // reversed internal edge pairs and require a single intact outer loop.
 internal static Face Join(List<Face> pieces,V normal){
  if(pieces.Count==0||pieces.Any(f=>f.N.Dot(normal)<1-1e-9))return null;
  if(pieces.Count==1)return pieces[0];
  var perimeter=new HashSet<Tuple<V,V>>();
  foreach(var e in pieces.SelectMany(f=>f.Edges()))
   if(!perimeter.Remove(Tuple.Create(e.Item2,e.Item1))&&!perimeter.Add(e))return null;
  List<Face> loops;
  try{loops=PlanarLoops.Read(pieces[0].Name,perimeter.ToList(),new Snap());}
  catch(InvalidDataException){return null;}
  if(loops.Count!=1||Math.Abs(loops[0].Area-pieces.Sum(f=>f.Area))>Math.Max(G.E,loops[0].Area*1e-7))return null;
  return loops[0].Orient(normal);
 }

 // Keep the original winding. A profile may start at any corner and may
 // have redundant points from longitudinal face boundaries.
 static void Clean(List<V> p){
  for(int k=0;p.Count>=3&&k<p.Count;){
   V a=p[(k+p.Count-1)%p.Count],b=p[k],c=p[(k+1)%p.Count];
   V u=b-a,v=c-b;
   if(a.Near(b)||c.Near(b)||(u.Dot(v)>0&&u.Cross(v).Len<G.E*(c-a).Len)){
    p.RemoveAt(k);k=0;
   }else k++;
  }
 }
 static bool Valid(Face face){
  if(face.P.Count<3||!(face.Area>1e-8))return false;
  try{return PlanarLoops.Read("",face.Edges().ToList(),new Snap()).Count==1;}
  catch(InvalidDataException){return false;}
 }
 // The parallel return must back both sides of the jog. Without that
 // evidence the offset may instead be a corner, flange or reinforcement.
 static bool Backed(List<V> p,V a,V b,V c,V d,V along,V outward){
  double m=(b-a).Dot(along)*.5,n=((c-a)+(d-a)).Dot(along)*.5;
  int count=0;
  for(int j=0;j<p.Count;j++){
   V x=p[j],y=p[(j+1)%p.Count],v=y-x;
   if(v.Unit.Dot(along)>-1+1e-9)continue;
   if((y-a).Dot(along)>m+G.E||(x-a).Dot(along)<n-G.E)continue;
   double one=(a-x).Dot(outward),two=(d-x).Dot(outward);
   if(Math.Min(one,two)>G.E&&Math.Max(one,two)<=.5*v.Len+G.E)count++;
  }
  return count==1;
 }
 // Intersect an adjacent edge line with the extended outer land in the
 // section plane. Never reverse an edge when trimming a stepped chain.
 static bool Trim(V fixedEnd,V moving,V land,V outward,out V point){
  V u=(moving-fixedEnd).Unit;
  point=moving;
  double h=(land-moving).Dot(outward),s=u.Dot(outward);
  if(Math.Abs(h)<G.E)return true;
  if(Math.Abs(s)<1e-6)return false;
  point=moving+u*(h/s);
  return (point-fixedEnd).Dot(u)>=-G.E;
 }
 internal static List<V> Simplify(Face end){
  if(end==null||end.P==null||end.P.Count<3)return null;
  var p=new List<V>(end.P);
  if(p[0].Near(p[p.Count-1]))p.RemoveAt(p.Count-1);
  if(!Valid(new Face("",p.ToArray())))return null;
  V normal=end.N;
  Clean(p);
  if(p.Count<3)return null;
  if(new Span(0,1,1,1,end.Name).Locked)return p;
  for(int i=0;p.Count>=6&&i<p.Count;){
   int n=p.Count;
   V a=p[i],b=p[(i+1)%n],c=p[(i+2)%n],d=p[(i+3)%n];
   V u=(b-a).Unit,outward=u.Cross(normal);
   double rise=(c-b).Dot(outward);
   if(u.Dot((d-c).Unit)<1-1e-9||Math.Abs(rise)<=G.E||
      (c-b).Dot(u)<-G.E||!Backed(p,a,b,c,d,u,outward)){i++;continue;}
   V land=rise>0?c:b,start,finish;
   if(!Trim(p[(i+n-1)%n],a,land,outward,out start)||
      !Trim(p[(i+4)%n],d,land,outward,out finish)||(finish-start).Dot(u)<=G.E){i++;continue;}
   var next=new List<V>{start,finish};
   for(int k=4;k<n;k++)next.Add(p[(i+k)%n]);
   Clean(next);
   var face=new Face("",next.ToArray());
   if(!Valid(face)||face.A.Dot(normal)<=new Face("",p.ToArray()).Area){i++;continue;}
   p=next;i=0;
  }
  return p;
 }
}
}
