using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
namespace Longeron {
static class RecognitionTests {
 // Build an actual single BRep from measured outer-plane intersections,
 // independent of the rail reconstruction routines. Split the down-ramp
 // into triangular facets and the up-ramp along its width.
 internal static Solid JoinedInput(bool partial,bool locked){
  double sin=Math.Sqrt(3)*.5;
  Func<double,double,V[]> outline=(x,t)=>{
   var points=new List<V>{new V(x,0,0),new V(x,60,0)};
   if(partial){
    points.Add(new V(x,60,-t+1));points.Add(new V(x,23,-t+1));points.Add(new V(x,23,-t));
   }else points.Add(new V(x,60,-t));
   points.Add(new V(x,(t*.5-8)/sin,-t));
   points.Add(new V(x,-22-8*sin,44*sin-4));points.Add(new V(x,-22,44*sin));
   return points.ToArray();
  };
  double[] xs={0,40,60,140,160,200},ts={8,8,4,4,8,8};
  var solid=new Solid("direct");
  V[] a=outline(xs[0],ts[0]);
  solid.Faces.Add(new Face("",a));
  for(int j=1;j<xs.Length;j++){
   var b=outline(xs[j],ts[j]);
   for(int k=0;k<a.Length;k++){
    int next=(k+1)%a.Length;
    var quad=new[]{a[k],a[next],b[next],b[k]};
    if(!partial&&k==2&&j==2){
     V center=V.Avg(quad);
     for(int l=0;l<4;l++)solid.Faces.Add(new Face(l==0?"LIGHT_WEIGHTING":"",quad[l],quad[(l+1)%4],center));
    }else if(!partial&&k==2&&j==4){
     V u=(a[k]+a[next])*.5,v=(b[k]+b[next])*.5;
     solid.Faces.Add(new Face("POCKET",a[k],u,v,b[k]));
     solid.Faces.Add(new Face(locked?"THERMAL_CONTACT":"",u,a[next],b[next],v));
    }else solid.Faces.Add(new Face("",quad));
   }
   a=b;
  }
  solid.Faces.Add(new Face("",a));
  solid.Conform();solid.Check();
  return solid;
 }
 public static void Run(Action<bool,string> check){
  var cfg=new Settings{Flatten=false,StepLimit=5};var log=new Audit{Log=s=>{}};
  var source=JoinedInput(false,false);
  var m=Model.Detect(new List<Solid>{source},s=>{});
  check(m.Joined&&m.FusedCorner&&G.Eq(m.Angle,120)&&G.Eq(m.Vol,source.Vol)&&G.Eq(m.Vol,147511.474383228),
    "connected 120 degree L recognized from the true outside corner");
  var result=m.Rectify(cfg,log).Merge(cfg,log);
  var bodies=result.Build();var one=bodies.Single();
  check(log.Ramps==2&&log.Merges==0&&log.Transitions.All(t=>G.Eq(t.Before,t.After)&&
        one.Faces.Any(f=>G.Eq(Math.Abs(f.N.Dot(result.A)),1)&&f.P.All(v=>G.Eq(v.X,t.X))))&&
        G.Eq(one.Vol,source.Vol),"fan and widthwise face subdivisions yield two full-width solid walls");
  var reopened=Model.Detect(bodies,s=>{});
  check(reopened.Joined&&reopened.FusedCorner&&G.Eq(reopened.Angle,120)&&
        reopened.W.All(w=>w.Profile.All(p=>p.Flat))&&reopened.W.Any(w=>G.Eq(w.At(100).T,4)&&w.At(100).Protected),
        "connected solid readback retains its four millimetre relief and angle");
  var split=result.Build(result.Stations(cfg,log));
  check(split.Count==3&&G.Eq(split.Sum(s=>s.Vol),source.Vol),"split of a fused section retains a connected L in each interval");
  var protectedPart=Model.Detect(new List<Solid>{JoinedInput(false,true)},s=>{});
  var audit=new Audit{Log=s=>{}};
  protectedPart.Rectify(cfg,audit);
  check(audit.Ramps==1&&audit.Transitions[0].X<60,"partial thermal label protects the complete affected ramp");
  bool stopped=false;
  try{Model.Detect(new List<Solid>{JoinedInput(true,false)},s=>{});}
  catch(InvalidDataException){stopped=true;}
  check(stopped,"partial-width relief must not be extrapolated to a full-width step");
  var miter=Model.Fixture(120,true);miter.Joined=true;miter.Ribs.Clear();
  miter.W[1].Profile=new List<Span>{new Span(0,540,6,6)};
  miter.W[0].Profile=new List<Span>{new Span(0,245,6,6),new Span(245,300,6,4),new Span(300,405,4,4),
   new Span(405,460,4,6),new Span(460,540,6,6)};
  var original=miter.Build();
  var measured=Model.Detect(original,s=>{});
  audit=new Audit{Log=s=>{}};
  var square=measured.Rectify(cfg,audit);
  check(measured.Joined&&!measured.FusedCorner&&audit.Ramps==2&&G.Eq(original.Single().Vol,square.Build().Single().Vol)&&
    audit.Transitions.All(t=>G.Eq(t.Before,t.After)),"rotated miter on one solid with two width changes inside the ramps");
 }
}
}
