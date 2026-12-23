using System;
using System.Collections.Generic;

namespace Longeron {
internal sealed partial class DummyScan {
 // The broad neighbourhood includes the blend or hole wall next to a
 // candidate. A single tangent facet must not represent an entire cylinder.
 static readonly double NeighbourCos=Math.Cos(22*Math.PI/180);
 static readonly double PlateCos=Math.Cos(15*Math.PI/180);
 static readonly double NormalCos=Math.Cos(1.5*Math.PI/180);
 static V RingCenter(CrossPatch p){
  V c=new V(),o=p.Ring[0];
  for(int j=2;j<p.Ring.Length;j++){
   V a=p.Ring[j-1]-o,b=p.Ring[j]-o;
   c+=(a+b)*a.Cross(b).Z;
  }
  return o+c*(1/(6*p.Area));
 }
 bool Fits(Triangle t,V normal,V anchor,double gap){
  return t.N.Dot(normal)>=(Rough?.995:NormalCos)&&
   Math.Abs((Vertices[t.I]-anchor).Dot(normal))<=gap&&
   Math.Abs((Vertices[t.J]-anchor).Dot(normal))<=gap&&
   Math.Abs((Vertices[t.K]-anchor).Dot(normal))<=gap;
 }
 static bool NarrowTangent(CrossPatch patch){
  double span=0;
  foreach(V p in patch.Ring)span=Math.Max(span,(p-patch.Ring[0]).Len);
  return patch.Area<span*.35;
 }
 bool[] PlanarFaces(double gap,CrossPatch[] original,HashSet<CrossPatch> replaced){
  var groups=new CrossGraph(faces.Count);
  var examined=new HashSet<CrossPatch>();
  for(int i=0;i<faces.Count;i++){
   Triangle t=faces[i];double d=t.N.Dot(A);
   if(Math.Abs(d)>=(Rough?.5:NeighbourCos))groups.Add(i,t,d>0);
  }
  var kept=new bool[faces.Count];
  for(int root=0;root<faces.Count;root++){
   if(!groups.IsRoot(root))continue;
   int i=root,large=root;
   double area=0;
   V n=new V(),p=new V();
   bool exact=true;
   do{
    Triangle t=faces[i];
    if(original[i]==null)exact=false;
    if(t.Area>faces[large].Area)large=i;
    n+=t.N*t.Area;p+=(Vertices[t.I]+Vertices[t.J]+Vertices[t.K])*(t.Area/3);
    area+=t.Area;
    i=groups.Next[i];
   }while(i!=root);
   if(exact)continue;
   // Try the mean plane, and also a facet untouched by a neighbouring
   // curved strip. The best-supported plane wins, by area, not facet count.
   double support=0;V normal=new V(),anchor=new V();
   for(int pass=0;pass<2;pass++){
    V d=pass==0?n*(1/n.Len):faces[large].N;
    // The angular comparison is based on normals from float32 positions.
    if(Math.Abs(d.Dot(A))+1e-6<(Rough?.5:PlateCos))continue;
    V o=pass==0?p*(1/area):Vertices[faces[large].I];
    double score=0;
    do{
     if(Fits(faces[i],d,o,gap))score+=faces[i].Area;
     i=groups.Next[i];
    }while(i!=root);
    if(score>support){support=score;normal=d;anchor=o;}
    if(support>=area*(1-1e-10))break;
   }
   if(support<=(Rough?0:area*.5)){
    // Retain exact planes in a mixed neighbourhood except for thin
    // tangents that are only a small part of a continuously turning wall.
    do{
     var part=original[i];
     if(part!=null&&part.Area<area*.2&&examined.Add(part)&&!Rough&&NarrowTangent(part))replaced.Add(part);
     i=groups.Next[i];
    }while(i!=root);
    continue;
   }
   double flat=0;
   do{
    if(original[i]!=null&&Fits(faces[i],normal,anchor,gap))flat+=faces[i].Area;
    i=groups.Next[i];
   }while(i!=root);
   // Keep a well-defined plane when only its adjoining fillet would grow.
   if(flat>=support*.95)continue;
   do{
    kept[i]=Fits(faces[i],normal,anchor,gap);
    i=groups.Next[i];
   }while(i!=root);
  }
  return kept;
 }
 void CollectLoose(double[] x,double tol,CrossPatch[] original){
  double gap=Math.Max(tol*3,Math.Max(.002,Math.Min(.04,Length*.000025)));
  var replaced=new HashSet<CrossPatch>();
  bool[] selected=PlanarFaces(gap,original,replaced);
  CrossGraph graph=null;
  for(int i=0;i<faces.Count;i++)if(selected[i]){
   if(graph==null)graph=new CrossGraph(faces.Count);
   graph.Add(i,faces[i],faces[i].N.Dot(A)>0);
  }
  var links=new Dictionary<int,int>();
  for(int i=0;graph!=null&&i<faces.Count;i++){
   if(!graph.IsRoot(i))continue;
   if(links.Count>256)links=new Dictionary<int,int>();else links.Clear();
   var patch=ExtractPatch(graph,i,x,tol,links,true);
   if(patch==null)continue;
   int k=i;
   bool duplicate=false;
   do{
    var part=original[k];
    if(part!=null&&part.Area>=patch.Area*.995){duplicate=true;break;}
    k=graph.Next[k];
   }while(k!=i);
   if(duplicate)continue;
   do{
    if(original[k]!=null)replaced.Add(original[k]);
    k=graph.Next[k];
   }while(k!=i);
   if(patch.X<=tol)patch.X=0;
   else if(patch.X>=Length-tol)patch.X=Length;
   LoosePatches.Add(patch);
  }
  foreach(var p in Patches)if(!replaced.Contains(p))LoosePatches.Add(p);
  LoosePatches.Sort((a,b)=>a.X.CompareTo(b.X));
 }
}
}
