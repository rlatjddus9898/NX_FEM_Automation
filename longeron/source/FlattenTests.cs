using System;
using System.Collections.Generic;
using System.Linq;
namespace Longeron {
static class FlattenTests {
 static Audit Record(){return new Audit{Log=s=>{}};}
 static Model JoinedSample(bool direct){
  var m=Model.Fixture(120,true);m.L=200;m.Ribs.Clear();m.Joined=true;m.FusedCorner=direct;
  var f=m.W[0];var g=m.W[1];
  f.Widths=new List<Span>{new Span(0,200,60,60)};
  g.Widths=new List<Span>{new Span(0,200,44,44)};
  f.Profile=new List<Span>{new Span(0,40,8,8),new Span(40,60,8,4,"LIGHT"),
   new Span(60,140,4,4,"LIGHT_WEIGHTING"),new Span(140,160,4,8,"POCKET"),new Span(160,200,8,8)};
  g.Profile=new List<Span>{new Span(0,200,8,8)};
  if(direct){
   f.M=g.M=-1/Math.Sqrt(3);f.RootOffset=16/Math.Sqrt(3);
  }else{f.Tip=-f.M;g.Tip=-g.M;}
  return Model.Detect(m.Build(),s=>{});
 }
 static double Added(Audit audit){
  return audit.Events.Where(r=>r.StartsWith("\"replace\",",StringComparison.Ordinal)).Sum(r=>G.D(r.Split(',')[7]));
 }
 public static void Run(Action<bool,string> check){
  var cfg=new Settings();
  foreach(bool direct in new[]{false,true}){
   var before=JoinedSample(direct);var audit=Record();
   var square=before.Rectify(cfg,audit);var after=square.Merge(cfg,audit);
   var solid=after.Build().Single();var back=Model.Detect(new List<Solid>{solid},s=>{});
   string label=direct?"direct corner":"miter";
   check(before.FusedCorner==direct&&G.Eq(before.W[0].At(100).T,4)&&G.Eq(square.W[0].At(100).T,4)&&
    audit.Ramps==2&&audit.Merges==1&&G.Eq(back.Angle,120)&&
    back.W.All(w=>w.Profile.All(p=>p.Flat&&G.Eq(p.T,8)&&!p.Protected)),
    label+" 120 degree solid: fill named 8/4/8 relief without mutating source or squared solid");
   check(solid.Faces.Count(f=>Math.Abs(f.N.Dot(after.A))>G.E)==2&&
    G.Eq(solid.Vol-before.Vol,Added(audit))&&(direct||G.Eq(solid.Vol,166400)),
    label+" outer skin leaves only two end walls and accounts for added solid volume");
   var repeat=Record();var again=back.Rectify(cfg,repeat).Merge(cfg,repeat);
   check(repeat.Merges==0&&repeat.Ramps==0&&G.Eq(again.Build().Single().Vol,solid.Vol),label+" re-read is idempotent");
   check(G.Eq(square.Merge(new Settings{Replace=false},Record()).Vol,square.Vol)&&
    G.Eq(square.Merge(new Settings{Flatten=false,StepLimit=5},Record()).Vol,square.Vol)&&
    G.Eq(square.Merge(new Settings{StepLimit=3.99},Record()).Vol,square.Vol)&&
    G.Eq(square.Merge(new Settings{StepLimit=4},Record()).Vol,after.Vol),
    label+" merge off, preservation mode and explicit inclusive height limit");
  }
  var rail=Model.Fixture(120,true);
  rail.W[0].Profile=new List<Span>{new Span(0,20,2,2),new Span(20,40,6,6),new Span(40,50,9,9,"ASM_STEP"),
   new Span(50,70,9,4),new Span(70,120,4,4),new Span(120,140,4,9),new Span(140,180,9,9),
   new Span(180,180.5,2,2,"LIGHT_WEIGHTING"),new Span(180.5,200,9,9),new Span(200,340,3,3,"POCKET"),
   new Span(340,360,9,9),new Span(360,410,6,6,"ASM_STEP"),new Span(410,540,2,2)};
  rail.W[1].Profile=new List<Span>{new Span(0,200,4,4),new Span(200,300,5,5),new Span(300,540,3,3)};
  var log=Record();var input=Model.Detect(rail.Build(),log.Log);
  var flat=input.Rectify(cfg,log).Merge(cfg,log);var bodies=flat.Build();
  check(log.Merges==9&&flat.W.All(w=>w.Profile.Count==1&&!w.Profile[0].Protected)&&
   G.Eq(flat.W[0].Profile[0].T,9)&&G.Eq(flat.W[1].Profile[0].T,5)&&
   G.Eq(bodies.Sum(s=>s.Vol)-input.Vol,Added(log)),
   "both flanges level independently across repeated, unmarked, short, deep and terminal steps");
  check(bodies.Count==3&&flat.Ribs.Single().Body==input.Ribs.Single().Body&&
   G.Eq(flat.W[0].At(flat.Ribs[0].X).T,9)&&flat.W[0].Widths.Count==3&&
   flat.W[0].Widths.All(v=>G.Eq(v.T,input.W[0].W(v.A))&&G.Eq(v.U,input.W[0].W(v.B))),
   "outer fill crosses a rib footprint while retaining its solid and true width kinks");
  foreach(string tag in new[]{"LIGHT THERMAL_CONTACT","BOLT","KEEP","VERTICAL_FLANGE","STIFFENER"}){
   rail.W[0].Profile=new List<Span>{new Span(0,100,6,6),new Span(100,200,4,4,"LIGHT"),
    new Span(200,220,2,2,tag),new Span(220,320,4,4),new Span(320,540,9,9)};
   var w=rail.Merge(cfg,Record()).W[0];
   check(w.Profile.Count==3&&G.Eq(w.At(150).T,6)&&G.Eq(w.At(210).T,2)&&w.At(210).Tag==tag&&G.Eq(w.At(240).T,9),
    tag+" separates neighboring datum planes");
  }
  var taper=rail.W[0];taper.Tip=-taper.M-1;
  taper.Widths=new List<Span>{new Span(0,100,20,20),new Span(100,540,20,4)};
  taper.Profile=new List<Span>{new Span(0,100,8,8),new Span(100,540,2,2)};
  log=Record();
  check(G.Eq(rail.Merge(cfg,log).W[0].At(520).T,2)&&log.Review==1,"reject an extension that would invert a tapered tip");
 }
}
}
