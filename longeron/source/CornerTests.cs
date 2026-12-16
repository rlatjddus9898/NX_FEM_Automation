using System;
using System.Collections.Generic;
using System.Linq;
namespace Longeron {
static class CornerTests {
 // A ramp on the INNER face reaches a 120 degree hinge and the other
 // flange continues along its original plane. Both tips are oblique.
 static Solid Inner(bool splitEnds){
  var rail=new Solid("fold");
  double c=1/Math.Sqrt(3);
  Func<double,double,V[]> profile=(x,h)=>new[]{new V(x,c*h,-h),new V(x,60-c*h,-h),
    new V(x,60-8*c,-8),new V(x,-8*c,-8),new V(x,-22-8*c,22/c-8),new V(x,-22,22/c)};
  Action<V[]> cap=p=>{
   if(!splitEnds){rail.Faces.Add(new Face("",p));return;}
   rail.Faces.Add(new Face("",p[0],p[1],p[2],p[3]));
   rail.Faces.Add(new Face("",p[3],p[4],p[5],p[0]));
  };
  var points=profile(0,0);cap(points);
  double[] xPos={0,40,60,140,160,200},depth={0,0,3,3,0,0};
  for(int j=1;j<xPos.Length;j++){
   var next=profile(xPos[j],depth[j]);
   for(int k=0;k<points.Length;k++){
    int b=(k+1)%points.Length;
    rail.Faces.Add(new Face(k==0&&j==3?"LIGHT_WEIGHTING":"",points[k],points[b],next[b],next[k]));
   }
   points=next;
  }
  cap(points);rail.Check();
  return rail;
 }
 public static void Run(Action<bool,string> check){
  var cfg=new Settings();
  foreach(bool seams in new[]{false,true}){
   var source=Inner(seams);double v=source.Vol;
   var input=new List<Solid>{source};
   var recovered=Job.RecoverSection(input,cfg);
   check(recovered!=null&&G.Eq(recovered.Vol,166400)&&v<recovered.Vol&&G.Eq(source.Vol,v),
     "inner-side ramp to 120 degree fold recovers original miter and exact stock volume, end seams "+seams);
   var solids=new List<Solid>{recovered};
   var m=Model.Detect(solids,_=>{});
   check(G.Eq(m.Angle,120)&&m.W.All(w=>G.Eq(w.At(100).T,8)),
     "both measured normal thicknesses survive oblique tips, end seams "+seams);
   var sh=Job.RecoveredSection(solids,cfg,source);
   var mesh=Mesh.Generate(sh,cfg,new Audit{Log=_=>{}});
   check(sh.Plan.Keys.Any(x=>G.Eq(x,60))&&sh.Plan.Keys.Any(x=>G.Eq(x,140))&&
         sh.Patches.All(p=>p.Inner)&&mesh.Good&&mesh.Components==1&&mesh.Mates.Count>0,
     "recovered inner shell retains source stations and shared hinge, end seams "+seams);
   check(Job.RecoverSection(input,new Settings{Flatten=false})==null&&
         Job.RecoverSection(input,new Settings{StepLimit=1})==null,
     "preservation mode and positive depth limits block unlimited corner fill, end seams "+seams);
   source.Faces[0].Name="THERMAL_CONTACT";
   check(Job.RecoverSection(input,cfg)==null,"protected end prevents implied corner replacement, end seams "+seams);
  }
 }
}
}
