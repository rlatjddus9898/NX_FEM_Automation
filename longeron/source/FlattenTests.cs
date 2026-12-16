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
 static void Bevels(Action<bool,string> check){
  var cfg=new Settings();var log=Record();
  var m=JoinedSample(false);
  m.W[0].Profile=new List<Span>{new Span(0,20,8,8),new Span(20,30,8,6,"LIGHT"),
   new Span(30,40,6,2,"POCKET"),new Span(40,55,2,8),new Span(55,100,8,8),
   new Span(100,110,8,4),new Span(110,120,4,8),new Span(120,200,8,8)};
  var input=Model.Detect(m.Build(),log.Log);
  var squared=input.Rectify(cfg,log);var filled=squared.Merge(cfg,log);
  var solid=filled.Build().Single();
  // At 60 mm constant width the missing cross-section areas are
  // 10+40+45 and 20+20 mm2. Neither valley has a horizontal floor.
  check(log.Ramps==0&&log.Merges==5&&G.Eq(Added(log),8100)&&G.Eq(log.AddedVolume,8100)&&
   G.Eq(solid.Vol-input.Vol,8100)&&G.Eq(solid.Vol,166400)&&
   solid.Faces.Count(f=>Math.Abs(f.N.Dot(filled.A))>G.E)==2,
   "compound and repeated V reliefs fill to the real land, with analytic added volume");
  var back=Model.Detect(new List<Solid>{solid},log.Log);
  check(G.Eq(back.Angle,120)&&back.W.All(w=>w.Profile.All(s=>s.Flat&&G.Eq(s.T,8)&&!s.Protected))&&
   squared.W[0].Profile.Count(s=>!s.Flat)==5,"re-read filled V solid without ramps, residual lightening labels or source edits");
  log=Record();var limited=squared.Merge(new Settings{StepLimit=4},log);
  check(G.Eq(log.AddedVolume,2400)&&log.Review==1&&limited.W[0].Profile.Count(s=>!s.Flat)==3&&
   G.Eq(limited.Build().Single().Vol-input.Vol,2400),"a depth cap retains the entire deep bevel and fills only the shallower V");
  foreach(var opt in new[]{new Settings{Square=false},new Settings{Replace=false},new Settings{Flatten=false,StepLimit=5}}){
   log=Record();var kept=input.Rectify(opt,log).Merge(opt,log);
   check(log.Merges==0&&G.Eq(kept.Build().Single().Vol,input.Vol)&&kept.W[0].Profile.Count(s=>!s.Flat)==5,
    "V relief respects "+(!opt.Square?"no-square":!opt.Replace?"no-merge":"preserve-lightening"));
  }
  foreach(bool direct in new[]{false,true}){
   m=JoinedSample(direct);
   if(direct)m.W[0].Widths=new List<Span>{new Span(0,50,40,50),new Span(50,200,50,60)};
   m.W[0].Profile=new List<Span>{new Span(0,10,3,8),new Span(10,40,8,8),
    new Span(40,60,7,4,"LIGHT_WEIGHTING"),new Span(60,100,3,3,"경량화"),new Span(100,120,5,7),
    new Span(120,155,8,8),new Span(155,180,4,4),new Span(180,200,4,8,"POCKET")};
   log=Record();input=Model.Detect(m.Build(),log.Log);
   filled=input.Rectify(cfg,log).Merge(cfg,log);solid=filled.Build().Single();
   check(log.Ramps==0&&log.Merges==6&&G.Eq(solid.Vol-input.Vol,log.AddedVolume)&&G.Eq(log.AddedVolume,Added(log))&&
    (direct||G.Eq(log.AddedVolume,27300))&&filled.W[0].Profile.Count==1&&G.Eq(filled.W[0].Profile[0].T,8)&&
    G.Eq(filled.W[0].W(50),input.W[0].W(50)),(direct?"tapered direct corner":"constant width")+
    " partial shoulders, a low land and both end transitions are leveled without shifting width knots");
  }
  foreach(var profile in new[]{
   new[]{new Span(0,200,8,4,"LIGHT")},
   new[]{new Span(0,50,8,8),new Span(50,70,8,10),new Span(70,90,10,8),new Span(90,200,8,8)},
   new[]{new Span(0,50,8,8),new Span(50,70,8,4),new Span(70,90,4,8,"LIGHT RIB"),new Span(90,200,8,8)},
   new[]{new Span(0,50,8,8,"CONTACT"),new Span(50,70,8,4),new Span(70,90,4,8),new Span(90,200,8,8)}}){
   m=JoinedSample(false);m.W[0].Profile=profile.ToList();
   log=Record();var kept=m.Rectify(cfg,log).Merge(cfg,log);
   check(log.Merges==0&&G.Eq(kept.Build().Single().Vol,m.Vol)&&kept.W[0].Profile.Count==profile.Length,
    "preserve unsupported taper, raised crown or protected bevel: "+string.Join("/",profile.Select(p=>G.F(p.T)+p.Tag)));
  }
 }
 public static void Run(Action<bool,string> check){
  Bevels(check);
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
