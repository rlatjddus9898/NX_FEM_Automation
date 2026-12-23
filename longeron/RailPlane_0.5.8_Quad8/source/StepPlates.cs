using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace Longeron {
partial class Step {
 // Geometry checks and preview use simple polygons. Export a transverse
 // plate with a single outer wire and a hole for each beam intersection.
 internal static int FaceCount(Solid body){return ExportFaces(body,false).Count();}

 static IEnumerable<Face[]> ExportFaces(Solid body,bool sheets){
  var groups=new Dictionary<string,List<List<Face>>>();
  var membership=new Dictionary<Face,List<Face>>();
  if(!sheets&&body.Name=="DUMMY")foreach(var f in body.Faces){
   if(!f.Name.StartsWith("PLATE_",StringComparison.Ordinal)&&!f.Name.StartsWith("DECK_",StringComparison.Ordinal))continue;
   List<List<Face>> byPlane;
   if(!groups.TryGetValue(f.Name,out byPlane))groups.Add(f.Name,byPlane=new List<List<Face>>());
   var pieces=byPlane.FirstOrDefault(g=>SamePlane(g[0],f));
   if(pieces==null)byPlane.Add(pieces=new List<Face>());
   pieces.Add(f);membership[f]=pieces;
  }
  foreach(var f in body.Faces){
   List<Face> pieces;
   if(!membership.TryGetValue(f,out pieces)||pieces.Count==1){yield return new[]{f};continue;}
   if(f!=pieces[0])continue;
   Face[] loops=PlateLoops(pieces);
   if(loops!=null)yield return loops;
   else foreach(Face tile in pieces)yield return new[]{tile};
  }
 }
 static bool SamePlane(Face reference,Face tile){
  V n=reference.N,o=reference.P[0];
  return n.Dot(tile.N)>.99999999&&tile.P.All(p=>Math.Abs((p-o).Dot(n))<G.E);
 }
 static Face[] PlateLoops(List<Face> pieces){
  // Solid.Conform has already split partial contacts into matching edges.
  // Keep every point on the exposed perimeter for the adjoining side wall.
  var directed=new Dictionary<string,Tuple<V,V>>();
  foreach(Face tile in pieces)foreach(var e in tile.Edges()){
   string key=e.Item1.Key+"/"+e.Item2.Key;
   if(directed.ContainsKey(key))return null;
   directed.Add(key,e);
  }
  var next=new Dictionary<string,V>();
  var ends=new HashSet<string>();
  var rim=new List<Tuple<V,V>>();
  foreach(var e in directed.Values){
   string a=e.Item1.Key,b=e.Item2.Key;
   if(directed.ContainsKey(b+"/"+a))continue;
   if(next.ContainsKey(a)||!ends.Add(b))return null;
   next.Add(a,e.Item2);rim.Add(e);
  }
  var first=pieces[0];
  V normal=first.N;
  var used=new HashSet<string>();
  var loops=new List<Face>();
  foreach(var e in rim){
   if(used.Contains(e.Item1.Key))continue;
   V at=e.Item1;
   var ring=new List<V>();
   do{
    if(!used.Add(at.Key))return null;
    ring.Add(at);
    if(!next.TryGetValue(at.Key,out at))return null;
   }while(at.Key!=e.Item1.Key);
   if(ring.Count<3)return null;
   var loop=new Face(first.Name,ring.ToArray());
   if(loop.Area<=1e-8)return null;
   loops.Add(loop);
  }
  // A second outer wire denotes a separate region. Do not treat it as
  // a cutout. Validate the remaining contours before writing any STEP IDs.
  if(loops.Count(l=>l.A.Dot(normal)>0)!=1)return null;
  double area=pieces.Sum(p=>p.Area);
  try{
   var check=PlanarLoops.Read(first.Name,rim,new Snap());
   if(Math.Abs(check.Sum(f=>f.Area)-area)>Math.Max(G.E,area*1e-7))return null;
  }catch(InvalidDataException){return null;}
  return loops.OrderByDescending(l=>l.A.Dot(normal)).ToArray();
 }
}
}
