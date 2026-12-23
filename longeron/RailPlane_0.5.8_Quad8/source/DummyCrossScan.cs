using System;
using System.Collections.Generic;

namespace Longeron {
// A connected transverse face from the original mesh. X is in mm along
// the beam. Ring and gross Area describe its filled exterior in U,W.
internal sealed class CrossPatch {
 public double X,Area;
 public int Sign;
 public V[] Ring;
}
internal sealed partial class DummyScan {
 public readonly List<CrossPatch> Patches=new List<CrossPatch>();
 public readonly List<CrossPatch> Additional=new List<CrossPatch>();
 public readonly List<CrossPatch> LoosePatches=new List<CrossPatch>();

 // Keep a circular list of triangles per disjoint set. Matching opposite
 // half-edges joins the sets and removes the interior edge. A vertex-only
 // contact never joins two transverse plates, even at the same station.
 struct Half:IEquatable<Half> {
  readonly int a,b;
  public Half(int i,int j,bool front){a=front?i:~i;b=j;}
  public bool Equals(Half edge){return edge.a==a&&edge.b==b;}
  public override bool Equals(object obj){return obj is Half&&Equals((Half)obj);}
  public override int GetHashCode(){unchecked{return (a*1000003)^b;}}
 }
 sealed class CrossGraph {
  readonly int[] parent;
  public readonly int[] Next;
  readonly Dictionary<Half,int> border=new Dictionary<Half,int>();
  public CrossGraph(int count){parent=new int[count];Next=new int[count];}
  public bool IsRoot(int i){return parent[i]<0;}
  int Root(int i){
   while(parent[i]>=0){
    if(parent[parent[i]]>=0)parent[i]=parent[parent[i]];
    i=parent[i];
   }
   return i;
  }
  void Pair(int i,int a,int b,bool front){
   int j;
   var opposite=new Half(b,a,front);
   if(!border.TryGetValue(opposite,out j)){
    border[new Half(a,b,front)]=i;
    return;
   }
   border.Remove(opposite);
   i=Root(i);j=Root(j);
   if(i==j)return;
   if(parent[i]>parent[j]){int k=i;i=j;j=k;}
   parent[i]+=parent[j];parent[j]=i;
   int tmp=Next[i];Next[i]=Next[j];Next[j]=tmp;
  }
  public void Add(int i,Triangle t,bool front){
   parent[i]=-1;Next[i]=i;
   Pair(i,t.I,t.J,front);Pair(i,t.J,t.K,front);Pair(i,t.K,t.I,front);
  }
  public bool Rim(Dictionary<int,int> links,int i,int a,int b,bool front){
   int owner;
   if(!border.TryGetValue(new Half(a,b,front),out owner)||owner!=i)return true;
   // Orient every face in +A for tracing. Inner loops then have negative area.
   if(!front){int c=a;a=b;b=c;}
   if(links.ContainsKey(a))return false;
   links.Add(a,b);return true;
  }
 }

 void CrossSections(double[] x){
  // Imported coordinates are usually float32 in assembly space. Use the
  // original magnitude for roundoff, even when the beam is far from zero.
  double tol=Math.Max(2*G.E,Math.Max(maxCoord*3e-7,Length*5e-7));
  var original=new CrossPatch[faces.Count];
  CollectStrict(x,tol,original);
  if(Rough){
   CollectLoose(x,tol,original);
   Additional.AddRange(LoosePatches);
   LoosePatches.Clear();
   Rough=false;
  }
  CollectLoose(x,tol,original);
 }
 void CollectStrict(double[] x,double tol,CrossPatch[] original){
  CrossGraph graph=null;
  for(int i=0;i<faces.Count;i++){
   Triangle t=faces[i];
   double a=x[t.I],b=x[t.J],c=x[t.K],d=t.N.Dot(A);
   if(Math.Abs(d)<.995||Math.Max(a,Math.Max(b,c))-Math.Min(a,Math.Min(b,c))>tol)continue;
   if(graph==null)graph=new CrossGraph(faces.Count);
   graph.Add(i,t,d>0);
  }
  if(graph==null)return;
  var links=new Dictionary<int,int>();
  for(int i=0;i<faces.Count;i++){
   if(!graph.IsRoot(i))continue;
   // Dictionary.Clear traverses the entire bucket array on .NET Framework.
   // Do not pay for a large cap again on every following small patch.
   if(links.Count>256)links=new Dictionary<int,int>();else links.Clear();
   CrossPatch patch=ExtractPatch(graph,i,x,tol,links);
   if(patch==null)continue;
   Patches.Add(patch);
   int index=i;
   do{original[index]=patch;index=graph.Next[index];}while(index!=i);
  }
  Patches.Sort((a,b)=>a.X.CompareTo(b.X));
  // Align separate islands on a common plane without merging their rings.
  for(int i=0;i<Patches.Count;){
   double sum=0,area=0;int j=i;
   while(j<Patches.Count&&Patches[j].X-Patches[i].X<=tol){
    sum+=Patches[j].Area*Patches[j].X;area+=Patches[j++].Area;
   }
   double at=sum/area;
   if(at<=tol)at=0;else if(Length-at<=tol)at=Length;
   while(i<j)Patches[i++].X=at;
  }
 }
 CrossPatch ExtractPatch(CrossGraph graph,int root,double[] x,double tol,Dictionary<int,int> links,bool loose=false){
  bool front=faces[root].N.Dot(A)>0;
  double low=Length,high=0,area=0,sum=0;
  V center=new V(),normal=new V();
  int i=root;
  do{
   Triangle t=faces[i];
   double a=x[t.I],b=x[t.J],c=x[t.K];
   low=Math.Min(low,Math.Min(a,Math.Min(b,c)));high=Math.Max(high,Math.Max(a,Math.Max(b,c)));
   if(!loose&&high-low>tol)return null; // reject a chain of slightly tilted facets
   double w=t.Area*Math.Abs(t.N.Dot(A));
   area+=w;sum+=w*(a+b+c)/3;
   if(loose){
    center+=(Vertices[t.I]+Vertices[t.J]+Vertices[t.K])*(w/3);
    normal+=t.N*t.Area;
   }
   if(!graph.Rim(links,i,t.I,t.J,front)||!graph.Rim(links,i,t.J,t.K,front)||
      !graph.Rim(links,i,t.K,t.I,front))return null;
   i=graph.Next[i];
  }while(i!=root);
  if(links.Count<3)return null;
  var visited=new HashSet<int>();
  CrossPatch patch=null;
  foreach(int start in links.Keys){
   if(visited.Contains(start))continue;
   var ring=new List<V>();
   int v=start;
   do{
    if(!visited.Add(v))return null;
    V p=Vertices[v]-O;
    ring.Add(new V(p.Dot(U),p.Dot(W),0));
    if(!links.TryGetValue(v,out v))return null;
   }while(v!=start);
   CleanRing(ring,tol);
   double gross=0;
   for(int k=2;k<ring.Count;k++)gross+=(ring[k-1]-ring[0]).Cross(ring[k]-ring[0]).Z*.5;
   if(gross<=tol*tol)continue;
   if(patch!=null)return null; // a single manifold component has one exterior
   patch=new CrossPatch{X=sum/area,Area=gross,Sign=front!=reversed?1:-1,Ring=ring.ToArray()};
   if(loose&&high-low>tol){
    // Evaluate the plane at the centre of the FILLED outline. The
    // presence of a bore on just one side should not bias the thickness.
    V p=RingCenter(patch),q=center*(1/area)-O;
    patch.X=(q-U*p.X-W*p.Y).Dot(normal)/A.Dot(normal);
   }
  }
  return patch;
 }
 static bool Redundant(V a,V b,V c,double tol){
  V u=b-a,v=c-b;
  return u.Len<=tol||v.Len<=tol||
         (u.Dot(v)>=0&&Math.Abs(u.Cross(v).Z)<=tol*(c-a).Len);
 }
 static void CleanRing(List<V> p,double tol){
  int n=0;
  for(int k=0;k<p.Count;k++){
   V c=p[k];
   while(n>=2&&Redundant(p[n-2],p[n-1],c,tol))n--;
   p[n++]=c;
  }
  int first=0;
  while(n-first>=3){
   if(Redundant(p[n-2],p[n-1],p[first],tol))n--;
   else if(Redundant(p[n-1],p[first],p[first+1],tol))first++;
   else break;
  }
  p.RemoveRange(n,p.Count-n);
  p.RemoveRange(0,first);
 }
}
}
