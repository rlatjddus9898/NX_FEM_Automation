using System;
using System.Collections.Generic;
using System.Linq;

namespace Longeron {
partial class Model {
 // Keep both legs of a one-piece CAD section connected. Separate input
 // bodies continue down the individual flange path.
 public bool Joined,FusedCorner;
 readonly HashSet<Rib> attached=new HashSet<Rib>();
 double RootY(int i,double t,double otherT){
  return -W[i].M*t-(FusedCorner?otherT/W[0].D.Cross(W[1].D).Len:0);
 }
 public double OuterWidth(int i,double x,double t,double otherT){
  return W[i].W(x)+W[i].Tip*t-RootY(i,t,otherT);
 }

 // Ordered outline at a particular side of a station: inner tip, outer tip,
 // outer root of F1, outer root of F2, its two tips, then any rib in the corner.
 V[] Outline(double x,Span[] profile,Rib rib){
  V o=O+A*x;
  var p=new V[9];
  for(int i=0;i<2;i++){
   var w=W[i];double t=profile[i].H(x),other=profile[1-i].H(x),width=w.W(x);
   G.Require(OuterWidth(i,x,t,other)>G.E,"플랜지 외측 폭 오류 @ "+G.F(x));
   p[i==0?0:5]=Point(x,i,width,0);
   p[i==0?1:4]=Point(x,i,width+w.Tip*t,t);
   p[i==0?2:3]=Point(x,i,RootY(i,t,other),t);
  }
  if(rib==null)p[6]=p[7]=p[8]=o;
  else{
   G.Require(rib.Y<=W[0].W(x)+G.E&&rib.Z<=W[1].W(x)+G.E,"보강재 범위가 플랜지 폭을 벗어납니다.");
   p[6]=o+W[1].D*rib.Z;
   p[7]=rib.Tri?p[6]:p[6]+W[0].D*rib.Y;
   p[8]=o+W[0].D*rib.Y;
  }
  return p;
 }
 static void AddBoundary(Solid body,string role,Snap snap,params V[] outline){
  var loop=new List<V>();
  foreach(V point in outline){
   var v=snap.Point(point);
   if(loop.Count==0||!loop.Last().Near(v))loop.Add(v);
  }
  if(loop.Count>1&&loop[0].Near(loop.Last()))loop.RemoveAt(loop.Count-1);
  // Coincident outside roots and absent rib legs have no intervening face.
  if(loop.Count>=3)body.Faces.Add(new Face(role??"",loop.ToArray()));
 }
 Solid MakeJoined(double start,double end,int index){
  var body=new Solid("L_S"+index);
  var ribs=Ribs.Where(r=>attached.Contains(r)).ToArray();
  var all=W.SelectMany(w=>w.Profile.Concat(w.Widths)).Select(s=>s.A)
   .Concat(ribs.SelectMany(r=>new[]{r.X-r.T*.5,r.X+r.T*.5}));
  var cuts=G.Dist(all.Where(x=>x>start+G.E&&x<end-G.E).Concat(new[]{start,end}));
  if(!FusedCorner){
   // The exposed part of a miter switches sides wherever the two outer
   // roots coincide. Split there to avoid a self-intersecting quadrilateral.
   var extra=new List<double>();
   for(int j=1;j<cuts.Count;j++){
    double l=cuts[j-1],r=cuts[j];
    var p=W.Select(w=>w.At((l+r)*.5)).ToArray();
    Func<double,double> delta=x=>p[0].H(x)*Math.Sqrt(1+W[0].M*W[0].M)-p[1].H(x)*Math.Sqrt(1+W[1].M*W[1].M);
    double a=delta(l),b=delta(r);
    if(a*b<0&&Math.Abs(a)>G.E&&Math.Abs(b)>G.E)extra.Add(G.Mix(l,r,a/(a-b)));
   }
   cuts=G.Dist(cuts.Concat(extra));
  }
  var snap=new Snap();
  V[] previous=null;
  for(int j=1;j<cuts.Count;j++){
   double l=cuts[j-1],r=cuts[j],mid=(l+r)*.5;
   var spans=W.Select(w=>w.At(mid)).ToArray();
   var rib=ribs.FirstOrDefault(q=>Math.Abs(q.X-mid)<q.T*.5);
   V[] left=Outline(l,spans,rib),right=Outline(r,spans,rib);
   if(previous==null)AddBoundary(body,"END",snap,left);
   else{
    // At a height jump connect the old and new lands in this plane.
    if(!previous[1].Near(left[1]))AddBoundary(body,"END",snap,previous[1],previous[2],left[2],left[1]);
    if(!previous[4].Near(left[4]))AddBoundary(body,"END",snap,previous[4],previous[3],left[3],left[4]);
    if(!previous[6].Near(left[6])){
     V o=O+A*l;
     var web=rib==null?previous:left;
     AddBoundary(body,"RIB",snap,o,web[6],web[7],web[8]);
    }
   }
   var labels=new[]{"TIP",spans[0].SolidTag,"MITER",spans[1].SolidTag,"TIP","INNER","WEB","WEB","INNER"};
   for(int k=0;k<left.Length;k++){
    int next=(k+1)%left.Length;
    AddBoundary(body,labels[k],snap,left[k],left[next],right[next],right[k]);
   }
   previous=right;
  }
  AddBoundary(body,"END",snap,previous);
  body.Conform();body.Check();
  return body;
 }
}
}
