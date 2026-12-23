using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;

namespace Longeron {
// Check the actual closed surfaces. Neither face order nor the subdivision
// of planar faces and collinear edges is stable across the NX STEP importer.
static class SolidProof {
 const double Tol=G.E;
 static bool Close(double a,double b){return Math.Abs(a-b)<=Math.Max(.001,Math.Abs(a)*1e-6);}
 sealed class PlaneGroup {
  public V P,N;
  public List<Tuple<V,V>> Edges=new List<Tuple<V,V>>();
  public bool Fits(Face f){
   return (N-f.N).Len<Tol&&f.P.All(p=>Math.Abs((p-P).Dot(N))<Tol);
  }
  public void Add(Face f,int sign){
   foreach(var e in f.Edges())Edges.Add(sign>0?e:Tuple.Create(e.Item2,e.Item1));
  }
  // Each oriented segment of the expected outline must cancel against
  // the read-back outline. Edges between coplanar pieces cancel in pairs.
  public bool Balanced(){
   while(Edges.Count!=0){
    V origin=Edges[0].Item1,axis=(Edges[0].Item2-origin).Unit;
    var ends=new List<Tuple<double,int>>();
    for(int i=Edges.Count-1;i>=0;i--){
     V a=Edges[i].Item1-origin,b=Edges[i].Item2-origin;
     if(a.Cross(axis).Len>Tol||b.Cross(axis).Len>Tol)continue;
     ends.Add(Tuple.Create(a.Dot(axis),1));ends.Add(Tuple.Create(b.Dot(axis),-1));
     Edges.RemoveAt(i);
    }
    if(ends.Count==0)return false;
    int level=0;double last=0;
    foreach(var p in ends.OrderBy(e=>e.Item1)){
     if(level!=0&&p.Item1-last>Tol)return false;
     level+=p.Item2;last=p.Item1;
    }
   }
   return true;
  }
 }
 static bool SameBody(Solid expected,Solid actual){
  if(!Close(expected.Vol,actual.Vol))return false;
  var groups=new List<PlaneGroup>();
  foreach(var f in expected.Faces){
   var g=groups.FirstOrDefault(item=>item.Fits(f));
   if(g==null){g=new PlaneGroup{N=f.N,P=f.P[0]};groups.Add(g);}
   g.Add(f,1);
  }
  foreach(var f in actual.Faces){
   var g=groups.FirstOrDefault(item=>item.Fits(f));
   if(g==null)return false;
   g.Add(f,-1);
  }
  return groups.All(g=>g.Balanced());
 }
 public static void MatchBodies(List<Solid> expected,List<Solid> actual){
  G.Require(expected.Count>0&&actual.Count==expected.Count,"재개방한 PRT의 솔리드 수 불일치");
  // NX can reorder hundreds of pieces on import. Index by a projected
  // extremum that is invariant to face subdivisions and repeated vertices.
  V direction=new V(1,Math.Sqrt(2),Math.Sqrt(3)).Unit;
  Func<Solid,long> key=b=>(long)Math.Floor(b.Points.Min(p=>p.Dot(direction))/(4*Tol));
  var buckets=actual.GroupBy(key).ToDictionary(g=>g.Key,g=>g.ToList());
  foreach(var b in expected){
   long k=key(b);bool matched=false;
   for(long j=k-1;j<=k+1;j++){
    List<Solid> bucket;
    if(!buckets.TryGetValue(j,out bucket))continue;
    int index=bucket.FindIndex(r=>SameBody(b,r));
    if(index<0)continue;
    bucket.RemoveAt(index);matched=true;break;
   }
   G.Require(matched,"재개방한 솔리드의 면 위치, 경계 또는 체적 불일치 • "+b.Name);
  }
 }
 // Integrate the signed tetrahedra after clipping each oriented face triangle
 // to the positive half-space. The clipping cap has zero volume contribution
 // because the tetrahedron origin lies on the cutting plane.
 internal static double Beyond(IEnumerable<Solid> bodies,V origin,V axis){
  double sum=0;
  foreach(var body in bodies)foreach(var face in body.Faces){
   var points=face.P;
   for(int i=2;i<points.Count;i++){
    V prev=points[i]-origin,first=new V(),last=new V();
    double hp=prev.Dot(axis);int n=0;
    for(int k=0;k<3;k++){
     V v=points[k==0?0:i+k-2]-origin;
     double h=v.Dot(axis);
     bool crossing=(hp>0)!=(h>0);
     if(crossing||h>0){
      for(int j=crossing?0:1;j<=(h>0?1:0);j++){
       V p=j==0?prev+(v-prev)*(hp/(hp-h)):v;
       if(n==0)first=p;
       if(n>=2)sum+=first.Dot(last.Cross(p));
       last=p;n++;
      }
     }
     prev=v;hp=h;
    }
   }
  }
  return sum/6;
 }
 internal static bool OnFace(Face face,V p,V normal){
  if((face.N-normal).Len>Tol||Math.Abs((face.P[0]-p).Dot(normal))>Tol)return false;
  double turn=0;
  foreach(var e in face.Edges()){
   V a=e.Item1-p,b=e.Item2-p;
   if(a.Len<Tol||b.Len<Tol||a.Dot(b)<=0&&a.Cross(b).Len<=Tol*(b-a).Len)return true;
   turn+=Math.Atan2(a.Cross(b).Dot(normal),a.Dot(b));
  }
  return Math.Abs(turn)>Math.PI;
 }
 static double Segment(Wing w,double l,double r){
  double value=0;
  foreach(var p in w.Profile){
   double a=Math.Max(l,p.A),b=Math.Min(r,p.B);
   if(b>a)value+=w.Integrate(a,b,p.H);
  }
  return value;
 }
 public static List<string> Inspect(Model input,Model squared,List<Solid> before,List<Solid> after,List<RectifiedTransition> transitions,double added=0){
  G.Require(Close(before.Sum(b=>b.Vol)+added,after.Sum(b=>b.Vol)),"직각화 전후 솔리드 체적 불일치");
  var faces=after.SelectMany(b=>b.Faces).ToList();
  var normals=new List<V>();
  foreach(var wing in input.W){
   var f=faces.FirstOrDefault(p=>(p.N+wing.N).Len<Tol&&Math.Abs((p.P[0]-input.O).Dot(wing.N))<Tol);
   G.Require(f!=null,"기존 플랜지 내측 평면을 확인할 수 없습니다.");normals.Add(f.N);
  }
  double angle=180-G.Angle(normals[0],normals[1]);
  G.Require(Math.Abs(input.Angle-angle)<.001,"직각화 후 플랜지 단면각 불일치");
  var rows=new List<string>{"flange,start_mm,end_mm,wall_mm,t_left_mm,t_right_mm,wall_angle_deg,flange_angle_deg,transition_before_mm3,transition_after_mm3,slab_before_mm3,slab_after_mm3,other_flange_change_mm3,volume_error_mm3"};
  foreach(var t in transitions){
   int i=t.Wing;
   var wing=input.W[i];
   V normal=input.A*(t.Left>t.Right?1:-1);
   string at="F"+(i+1)+" x="+G.F(t.X)+" mm";
   Func<double,double,V> probe=(x,depth)=>{
    double otherT=squared.W[1-i].At(x).H(x);
    double mid=wing.W(x)+wing.Tip*depth-.5*input.OuterWidth(i,x,depth,otherT);
    return input.Point(x,i,mid,depth);
   };
   V center=probe(t.X,(t.Left+t.Right)*.5);
   Face wall=faces.FirstOrDefault(f=>OnFace(f,center,normal));
   G.Require(wall!=null,"직각 단차의 수직면 없음 • "+at);
   double wallAngle=G.Angle(wall.N,wing.N);
   G.Require(Math.Abs(90-wallAngle)<.001,"단차 수직도 오류 • "+at);
   // Check both extensions in the former ramp, not the old remote lands.
   foreach(bool left in new[]{true,false}){
    double x=(t.X+(left?t.Start:t.End))*.5;
    V point=probe(x,left?t.Left:t.Right);
    G.Require(faces.Any(f=>OnFace(f,point,wing.N)),"두께 평면 연장 실패 • "+at);
   }
   V a=input.O+input.A*t.Start,b=input.O+input.A*t.End;
   double v0=Beyond(before,a,input.A)-Beyond(before,b,input.A);
   double v1=Beyond(after,a,input.A)-Beyond(after,b,input.A);
   // A different transition may overlap this interval on the other flange.
   double other=Segment(squared.W[1-i],t.Start,t.End)-Segment(input.W[1-i],t.Start,t.End);
   double err=v1-v0-other;
   G.Require(Close(t.Before,t.After)&&Close(t.Before,t.Before+err),"직각화 구간별 솔리드 체적 오류 • "+at+" ΔV="+G.F(err)+" mm³");
   rows.Add(G.Csv("F"+(i+1),t.Start,t.End,t.X,t.Left,t.Right,wallAngle,angle,t.Before,t.After,v0,v1,other,err));
  }
  return rows;
 }
}
}
