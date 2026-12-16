using System;
using System.Collections.Generic;
using System.Linq;
namespace Longeron {
static class RecoveryTests {
 public static void Run(Action<bool,string> check){
  var s=RecognitionTests.JoinedInput(true,false);
  var raw=new List<Solid>{s};
  var cfg=new Settings();
  var filled=Job.RecoverSection(raw,cfg);
  check(filled!=null&&filled.Vol>s.Vol&&filled.Faces.Count==8,
   "variable thickness across width: both ends certify full-height L sweep");
  var rail=Model.Detect(new List<Solid>{filled},_=>{});
  check(G.Eq(rail.Angle,120)&&rail.W.All(w=>w.Profile.All(p=>G.Eq(p.T,8)&&G.Eq(p.U,8))),
    "partial-width relief is filled to 8 mm and the 120 degree corner survives");
  check(Job.RecoverSection(raw,new Settings{Flatten=false})==null&&Job.RecoverSection(raw,new Settings{Replace=false})==null
     &&Job.RecoverSection(raw,new Settings{StepLimit=1})==null,"end sweep respects disabled or limited recovery");
  s.Faces[3].Name="THERMAL_CONTACT";
  check(Job.RecoverSection(raw,cfg)==null,"marked contact excludes inferred material");
  s.Faces[3].Name="";
  // A protrusion outside the end section must prevent a material-removing sweep.
  foreach(var face in s.Faces)face.P=face.P.Select(p=>G.Eq(p.Y,60)&&(G.Eq(p.X,60)||G.Eq(p.X,140))?
   new V(p.X,61,p.Z):p).ToList();
  s.Check();
  check(Job.RecoverSection(raw,cfg)==null,"width bulge outside the end sweep is retained");
 }
}
}
