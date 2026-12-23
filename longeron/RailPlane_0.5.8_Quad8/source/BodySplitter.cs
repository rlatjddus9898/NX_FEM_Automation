using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
namespace Longeron {
sealed class CutPlane {
 public V Point,Normal;
 public string Reason;
 public int Cuts;
 public CutPlane(V point,V normal,string reason){
  Point=point;Normal=normal.Unit;Reason=reason;
 }
 public double Distance(V p){return (p-Point).Dot(Normal);}
}
static class BodySplitter {
 // Plane coincidence must hold across the entire part, not just at one vertex.
 static CutPlane Register(List<CutPlane> planes,CutPlane p,V center,double radius,V[] vertices){
  double atCenter=p.Distance(center);
  G.Require(!double.IsNaN(atCenter)&&!double.IsInfinity(atCenter),"잘못된 분할 평면");
  foreach(var q in planes){
   double sign=q.Normal.Dot(p.Normal)<0?-1:1;
   double offset=Math.Abs(q.Distance(center)-sign*atCenter);
   if(offset>=G.E)continue;
   // The bounding sphere overestimates angular drift on slender rails.
   // The difference of signed distances is affine: checking the actual
   // vertices certifies coincidence over every point of every source body.
   if((q.Normal-p.Normal*sign).Len*radius+offset>=G.E&&
      vertices.Any(v=>Math.Abs(q.Distance(v)-sign*p.Distance(v))>=G.E))continue;
   q.Reason+="+"+p.Reason;
   return q;
  }
  planes.Add(p);return p;
 }
 public static List<Solid> Split(List<Solid> solids,IEnumerable<CutPlane> extra,out List<CutPlane> used){
  G.Require(solids!=null&&solids.Count>0,"분할할 솔리드가 없습니다.");
  var sources=new List<Solid>();
  foreach(var original in solids){
   var s=new Solid(original.Name);
   foreach(var f in original.Faces)s.Faces.Add(new Face(f.Name,f.P.ToArray()));
   s.Check();sources.Add(s);
  }
  used=new List<CutPlane>();
  V[] vertices=sources.SelectMany(s=>s.Points).Distinct().ToArray();
  V center=V.Avg(vertices);
  double radius=vertices.Max(p=>(p-center).Len);
  var own=new List<HashSet<CutPlane>>();
  foreach(var s in sources){
   var here=new HashSet<CutPlane>();own.Add(here);
   int index=0;
   foreach(var f in s.Faces){
    var p=new CutPlane(f.P[0],f.N,"face:"+own.Count+"/"+(++index));
    here.Add(Register(used,p,center,radius,vertices));
   }
  }
  if(extra!=null)foreach(var p in extra)Register(used,new CutPlane(p.Point,p.Normal,p.Reason),center,radius,vertices);
  var result=new List<Solid>();
  var snap=new Snap();
  for(int i=0;i<sources.Count;i++)result.AddRange(Partition(sources[i],own[i],used,snap));
  // A single plane can coincide with another within one flange and diverge
  // in the next. Count across all solids before rejecting a missed cut.
  foreach(var p in used)if(p.Cuts==0&&sources.Any(s=>Half(s,p)==0))
   throw new InvalidDataException("재료를 관통하지만 공차 내에서 분할되지 않은 평면 "+p.Reason);
  G.Require(result.Count==solids.Count+used.Sum(p=>p.Cuts),"분할된 솔리드 개수 오류");
  return result;
 }

 // Keep only the ancestry of a split. A cut counts when material survives
 // on BOTH branches. Partitions made entirely in the void do not count.
 sealed class Branch {
  public Branch Parent;
  public CutPlane Plane;
  public bool Seen;
  public void Count(){
   for(var b=this;b!=null;b=b.Parent){
    if(b.Seen){b.Plane.Cuts++;return;}
    b.Seen=true;
   }
  }
 }
 sealed class Cell {
  public Solid Body;
  public Branch Parent;
  readonly V center,extent;
  public Cell(Solid body,Branch parent){
   Body=body;Parent=parent;
   V lo=body.Faces[0].P[0],hi=lo;
   foreach(var f in body.Faces)foreach(V q in f.P){
    lo.X=Math.Min(lo.X,q.X);lo.Y=Math.Min(lo.Y,q.Y);lo.Z=Math.Min(lo.Z,q.Z);
    hi.X=Math.Max(hi.X,q.X);hi.Y=Math.Max(hi.Y,q.Y);hi.Z=Math.Max(hi.Z,q.Z);
   }
   extent=(hi-lo)*.5;center=lo+extent;
  }
  public bool Crosses(CutPlane p){
   // Most source and station planes miss a small final piece. A projected
   // bounding box can only exclude cuts. Test the exact vertices on overlap.
   V n=p.Normal;
   double radius=Math.Abs(n.X)*extent.X+Math.Abs(n.Y)*extent.Y+Math.Abs(n.Z)*extent.Z;
   return Math.Abs(p.Distance(center))<=radius+G.E&&Half(Body,p)==0;
  }
 }
 static int Side(double d){return d>G.E?1:d< -G.E?-1:0;}
 // Zero means the plane crosses the interior, +/-1 identifies a retained halfspace.
 static int Half(Solid s,CutPlane p){
  int side=0;
  foreach(var f in s.Faces)foreach(V q in f.P){
   int h=Side(p.Distance(q));if(h==0)continue;
   if(h*side<0)return 0;
   side=h;
  }
  if(side==0)throw new InvalidDataException(s.Name+" • 공차보다 얇은 분할 영역 "+p.Reason);
  return side;
 }

 static List<Solid> Partition(Solid source,HashSet<CutPlane> own,List<CutPlane> planes,Snap snap){
  var local=new List<CutPlane>();
  var other=new List<CutPlane>();
  Solid seed=Box(source);
  foreach(var p in planes){
   int h=Half(source,p);
   if(h==0){(own.Contains(p)?local:other).Add(p);continue;}
   if(!own.Contains(p)||Half(seed,p)!=0)continue;
   Solid minus,plus;Bisect(seed,p,snap,out minus,out plus);
   seed=h<0?minus:plus;
  }
  if(local.Count==0&&other.Count==0)return new List<Solid>{source};

  // After all source face planes have been inserted no cell can straddle
  // the shell. This works for concave outlines, ribs and multiple disjoint
  // cut loops without inventing edges between unrelated cap polygons.
  var cells=new List<Cell>{new Cell(seed,null)};
  Divide(cells,local,snap,true);
  cells.RemoveAll(c=>!Inside(source,V.Avg(c.Body.Points)));
  G.Require(cells.Count>0,source.Name+" • 분할 결과에 솔리드가 없습니다.");
  foreach(var c in cells)if(c.Parent!=null)c.Parent.Count();
  // Once the exterior has been removed, every successful bisection is
  // material on both sides. Historical relief planes must be real cuts.
  Divide(cells,other,snap,false);
  var result=new List<Solid>();
  foreach(var cell in cells){
   Solid body=cell.Body;
   body.Name=source.Name+"_SPLIT_"+(result.Count+1);
   G.Require(!body.Faces.Any(f=>f.Name==Padding),body.Name+" • 외부 영역이 남았습니다.");
   body.Check();
   foreach(var p in planes)if(cell.Crosses(p))throw new InvalidDataException(body.Name+" • 미분할 평면 "+p.Reason);
   result.Add(body);
  }
  double v=source.Vol;
  G.Require(Math.Abs(result.Sum(s=>s.Vol)-v)<=Math.Max(1e-4,v*1e-7),source.Name+" • 분할 전후 체적 불일치");
  return result;
 }

 static void Divide(List<Cell> cells,List<CutPlane> planes,Snap snap,bool classify){
  foreach(var p in planes){
   int count=cells.Count;
   for(int i=0;i<count;i++){
    var c=cells[i];
    if(!c.Crosses(p))continue;
    Solid minus,plus;Bisect(c.Body,p,snap,out minus,out plus);
    var b=classify?new Branch{Parent=c.Parent,Plane=p}:null;
    if(!classify)p.Cuts++;
    cells[i]=new Cell(minus,b);cells.Add(new Cell(plus,b));
   }
  }
 }

 // Clip each convex face once, sharing the exact intersection vertices.
 // Angular order around the cap centroid gives one convex, planar loop.
 static void Bisect(Solid s,CutPlane p,Snap snap,out Solid minus,out Solid plus){
  minus=new Solid(s.Name);plus=new Solid(s.Name);
  var cap=new HashSet<V>();
  foreach(var f in s.Faces){
   var lo=new List<V>();var hi=new List<V>();
   for(int i=0;i<f.P.Count;i++){
    V a=f.P[i],b=f.P[(i+1)%f.P.Count];
    double da=p.Distance(a),db=p.Distance(b);
    int sa=Side(da),sb=Side(db);
    if(sa<=0)lo.Add(a);
    if(sa>=0)hi.Add(a);
    if(sa==0)cap.Add(a);
    if(sa*sb>=0)continue;
    V q=snap.Point(a+(b-a)*(da/(da-db)));
    lo.Add(q);hi.Add(q);cap.Add(q);
   }
   if(lo.Count>=3)minus.Faces.Add(new Face(f.Name,lo.ToArray()));
   if(hi.Count>=3)plus.Faces.Add(new Face(f.Name,hi.ToArray()));
  }
  G.Require(cap.Count>=3,s.Name+" • 분할 경계 오류 "+p.Reason);
  V center=V.Avg(cap),u=p.Normal.Cross(Math.Abs(p.Normal.X)<.8?new V(1,0,0):new V(0,1,0)).Unit,v=p.Normal.Cross(u);
  var outline=cap.OrderBy(q=>Math.Atan2((q-center).Dot(v),(q-center).Dot(u))).ToArray();
  minus.Add("SPLIT",p.Normal,outline);plus.Add("SPLIT",-p.Normal,outline);
 }

 // Generalized winding number via oriented triangle solid angles. A signed
 // fan also represents concave source faces, with overlapping wedges cancelling.
 internal static bool Inside(Solid s,V q){
  double angle=0;
  foreach(var f in s.Faces){
   V a=f.P[0]-q,b=f.P[1]-q;
   for(int i=2;i<f.P.Count;i++){
    V c=f.P[i]-q;
    angle+=2*Math.Atan2(a.Dot(b.Cross(c)),a.Len*b.Len*c.Len+a.Dot(b)*c.Len+b.Dot(c)*a.Len+c.Dot(a)*b.Len);
    b=c;
   }
  }
  return Math.Abs(angle)>2*Math.PI;
 }

 const string Padding="__BOUNDING_BOX__";
 static Solid Box(Solid s){
  double x=s.Points.Min(p=>p.X)-1,y=s.Points.Min(p=>p.Y)-1,z=s.Points.Min(p=>p.Z)-1;
  V o=new V(x,y,z),a=new V(s.Points.Max(p=>p.X)-x+1,0,0),
    b=new V(0,s.Points.Max(p=>p.Y)-y+1,0),c=new V(0,0,s.Points.Max(p=>p.Z)-z+1);
  var box=new Solid(s.Name);
  box.Add(Padding,-a,o,o+b,o+b+c,o+c);
  box.Add(Padding,a,o+a,o+a+b,o+a+b+c,o+a+c);
  box.Add(Padding,-b,o,o+a,o+a+c,o+c);
  box.Add(Padding,b,o+b,o+b+a,o+b+a+c,o+b+c);
  box.Add(Padding,-c,o,o+a,o+a+b,o+b);
  box.Add(Padding,c,o+c,o+c+a,o+c+a+b,o+c+b);
  return box;
 }
}
}
