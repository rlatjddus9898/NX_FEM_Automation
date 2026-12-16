using System;
using System.Linq;
using System.Collections.Generic;
namespace Longeron {
static class RectifyTests {
 static Audit Record(){return new Audit{Log=s=>{}};}
 static Model Example(){
  var m=Model.Fixture(120);
  m.L=200;m.Ribs.Clear();
  // Parallel miter and tip give a true constant 60 mm width through the thickness.
  Wing w=m.W[0];w.Tip=-w.M;
  w.Widths=new List<Span>{new Span(0,200,60,60)};
  w.Profile=new List<Span>{new Span(0,40,8,8),new Span(40,60,8,4,"LIGHT_WEIGHTING"),
    new Span(60,140,4,4,"POCKET"),new Span(140,160,4,8,"경량화"),new Span(160,200,8,8)};
  m.W[1].Widths=new List<Span>{new Span(0,200,44,44)};
  m.W[1].Profile=new List<Span>{new Span(0,200,8,8)};
  return m;
 }
 static bool LocalSolidVolumes(Model before,Model after,Audit audit){
  return audit.Transitions.All(t=>
   G.Eq(t.Before,before.Make(t.Wing,t.Start,t.End,"_old").Vol)&&
   G.Eq(t.After,after.Make(t.Wing,t.Start,t.End,"_new").Vol)&&G.Eq(t.Before,t.After));
 }
 static bool VerticalWalls(Model m,Audit audit){
  var bodies=m.Build();
  foreach(var t in audit.Transitions){
   var w=m.W[t.Wing];var axis=m.A*Math.Sign(t.Left-t.Right);
   var walls=bodies[t.Wing].Faces.Where(f=>G.Eq(f.N.Dot(axis),1)&&
     f.P.All(p=>G.Eq((p-m.O).Dot(m.A),t.X))).ToList();
   if(walls.Count!=1||!G.Eq(walls[0].N.Dot(w.N),0))return false;
   var thickness=walls[0].P.Select(p=>(p-m.O).Dot(w.N));
   if(!G.Eq(thickness.Min(),Math.Min(t.Left,t.Right))||!G.Eq(thickness.Max(),Math.Max(t.Left,t.Right)))return false;
  }
  return true;
 }
 public static void Run(Action<bool,string> check){
  var cfg=new Settings{Flatten=false,StepLimit=5};var log=Record();
  var input=Model.Detect(Example().Build(),s=>{});
  check(input.W[0].Profile.Count(s=>!s.Flat&&s.Protected)==2,"detect both named relief ramps in the solid");
  var square=input.Rectify(cfg,log);
  check(log.Transitions.Count==2&&G.Eq(log.Transitions[0].X,50)&&G.Eq(log.Transitions[1].X,150),
   "constant width 8/4/8 mm shoulders at 50 and 150 mm");
  var final=square.Merge(cfg,log);
  var p=final.W[0].Profile;
  check(log.Merges==0&&p.Count==3&&p.All(s=>s.Flat)&&G.Eq(p[0].T,8)&&G.Eq(p[1].T,4)&&G.Eq(p[2].T,8)&&
   G.Eq(p[1].A,50)&&G.Eq(p[1].B,150),"retain A, C and E heights and 100 mm relief floor after assembly processing");
  check(log.Transitions.All(t=>G.Eq(t.Before,7200))&&LocalSolidVolumes(input,final,log),
   "each 20 mm ramp keeps 7200 mm3 in the rebuilt solid");
  check(VerticalWalls(final,log)&&final.Build().All(s=>s.Faces.All(f=>
   G.Eq(f.N.Dot(final.A),0)||G.Eq(Math.Abs(f.N.Dot(final.A)),1))),"two outward 90 degree walls without an oblique transition face");
  var reread=Model.Detect(final.Build(),s=>{});
  check(G.Eq(reread.Angle,120)&&G.Eq(reread.W[1].At(100).T,8)&&G.Eq(reread.Vol,input.Vol),
   "solid preserves 120 degree section, opposite flange and original volume");
  var tapered=Example();
  tapered.W[0].Widths=new List<Span>{new Span(0,45,38,38),new Span(45,155,38,60),new Span(155,200,60,60)};
  tapered.W[0].Tip=0;
  var varying=Model.Detect(tapered.Build(),s=>{});
  log=Record();square=varying.Rectify(cfg,log);
  check(log.Transitions.Count==2&&log.Transitions.All(t=>Math.Abs(t.X-(t.Start+t.End)/2)>1e-3)&&
   LocalSolidVolumes(varying,square,log)&&VerticalWalls(square,log),"independent volume balance with miter and width changes inside each ramp");
  var shifted=Example();var wing=shifted.W[0];
  wing.RootOffset=8/Math.Sin(120*Math.PI/180);
  wing.M=-1/Math.Sqrt(3);wing.Tip=-wing.M;
  log=Record();shifted.Rectify(cfg,log);
  check(G.Eq(wing.AreaAt(80,4),4*(60+wing.RootOffset))&&log.Transitions.Count==2&&
   log.Transitions.All(t=>G.Eq(t.Before,120*(60+wing.RootOffset))&&G.Eq(t.Before,t.After)&&G.Eq(t.X,(t.Start+t.End)/2)),
   "offset flange root is included in the volume of each plateau and ramp");
  var repeated=Example();
  p=repeated.W[0].Profile;p.Clear();double previous=0;
  for(int k=0;k<4;k++){
   double start=18+42*k;
   p.Add(new Span(previous,start,8,8));p.Add(new Span(start,start+4,8,6.5));
   p.Add(new Span(start+4,start+8,6.5,6.5));p.Add(new Span(start+8,start+12,6.5,6.5));
   p.Add(new Span(start+12,start+16,6.5,8));previous=start+16;
  }
  p.Add(new Span(previous,180,8,8));p.Add(new Span(180,188,6.5,6.5,"ASM_STEP"));p.Add(new Span(188,200,8,8));
  var raw=Model.Detect(repeated.Build(),s=>{});
  log=Record();square=raw.Rectify(cfg,log);final=square.Merge(new Settings{Flatten=false,StepLimit=50},log);
  check(log.Transitions.Count==8&&VerticalWalls(final,log)&&LocalSolidVolumes(raw,final,log),
   "all eight unlabelled relief transitions retain local solid volume and vertical faces");
  check(log.Merges==1&&G.Eq(final.W[0].At(184).T,8)&&Enumerable.Range(0,4).All(k=>
   G.Eq(final.W[0].At(26+42*k).T,6.5)),"only the separate assembly seat fills despite a high merge threshold");
  var again=Record();
  check(G.Eq(final.Rectify(cfg,again).Merge(cfg,again).Vol,final.Vol)&&again.Merges==0&&again.Ramps==0,
   "repeated stages keep unlabelled relief floors");
  var saved=Model.Detect(final.Build(),s=>{});again=Record();
  check(Enumerable.Range(0,4).All(k=>saved.W[0].At(26+42*k).Protected&&!raw.W[0].At(26+42*k).Protected)&&
   G.Eq(saved.Merge(cfg,again).Vol,final.Vol)&&again.Merges==0,
   "rebuilt solid carries inferred relief protection into a new run without changing source roles");
  var locked=Example();
  locked.W[0].Profile[1].Tag="LIGHT THERMAL_CONTACT";
  locked.W[0].Profile[4].Tag="KEEP";
  log=Record();square=locked.Rectify(cfg,log);
  check(log.Transitions.Count==0&&square.W[0].Profile.Count(s=>!s.Flat)==2&&G.Eq(locked.Vol,square.Vol),
   "contact ramp and locked adjoining land take precedence over relief labels");
  var broken=Example();broken.W[0].Profile[1].T=7;
  log=Record();square=broken.Rectify(cfg,log);
  check(log.Transitions.Count==1&&G.Eq(log.Transitions[0].X,150)&&square.W[0].Profile.Any(s=>!s.Flat)&&log.Warnings.Count==1,
   "unmatched ramp endpoint remains intact and is reported separately");
  log=Record();square=input.Rectify(new Settings{Square=false},log);
  check(log.Transitions.Count==0&&G.Eq(input.Vol,square.Vol)&&square.W[0].Profile.Count(s=>!s.Flat)==2,
   "disabled rectification leaves relief slopes intact");
 }
}
}
