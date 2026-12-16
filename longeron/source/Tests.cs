using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
namespace Longeron {
static class Tests {
 static int checks;
 static void Is(bool v,string n){if(!v)throw new Exception(n);checks++;Console.WriteLine("ok "+checks+" "+n);}
 static void ProfileTests(){
  Action<string> quiet=s=>{};var cfg=new Settings{Flatten=false,StepLimit=5};var log=new Audit{Log=quiet};
  var rail=Model.Fixture(120,true);
  rail.W[0].Widths=new List<Span>{new Span(0,150,60,60),new Span(150,270,60,60),
    new Span(270,315,60,62.5),new Span(315,450,62.5,70),new Span(450,540,70,70)};
  // Two bevel facets with different slopes, an unmarked deep pocket, a
  // width change within the return bevel and a third level under a rib.
  rail.W[0].Profile=new List<Span>{new Span(0,245,8,8),new Span(245,249,8,6),
    new Span(249,251,6,1),new Span(251,268,1,1),new Span(268,272,1,4),
    new Span(272,315,4,4),new Span(315,540,8,8)};
  rail.W[1].Profile=new List<Span>{new Span(0,540,6,6)};
  var detected=Model.Detect(rail.Build(),quiet);
  var square=detected.Rectify(cfg,log);
  Is(log.Ramps==2&&G.Eq(square.Vol,detected.Vol)&&square.W.All(w=>w.Profile.All(s=>s.Flat&&!s.Protected)),
     "compound bevel volume, no inferred LIGHT");
  var flat=square.Merge(cfg,log);
  bool nearCorner=false;
  try{flat.Stations(cfg,log);}catch(InvalidDataException){nearCorner=true;}
  Is(nearCorner,"near-coincident thickness break and width corner prevent a sliver");
  var cuts=flat.Stations(new Settings{MinEdge=.005},log);
  Is(G.Eq(cfg.StepLimit,5)&&log.Merges==0&&log.Review>0&&G.Eq(flat.Vol,square.Vol),
     "default 5 mm preserves deep and rib-adjacent steps");
  var originalX=cuts.Select(x=>(flat.O+flat.A*x-rail.O).Dot(rail.A)).OrderBy(x=>x).ToList();
  Is(new[]{0,270,294,315,450,540}.All(x=>originalX.Any(v=>G.Eq(v,x)))&&G.Eq(flat.Build(cuts).Sum(s=>s.Vol),flat.Vol),
     "width corners, end faces, protected steps and rib station remain");
  Is(rail.W[0].Widths.Count==5&&G.Eq(rail.W[0].Profile[3].T,1)&&detected.W[0].Profile.Any(s=>!s.Flat),
     "source profiles and width records intact");
  var repeat=new Audit{Log=quiet};
  Is(G.Eq(flat.Merge(cfg,repeat).Vol,flat.Vol)&&repeat.Merges==0,"second merge is idempotent");

  var raised=Model.Fixture(90);raised.Ribs.Clear();
  raised.W[1].Profile=new List<Span>{new Span(0,540,6,6)};
  raised.W[0].Profile=new List<Span>{new Span(0,100,5,5),new Span(100,106,8,8),
    new Span(106,230,5,5),new Span(230,236,5,7),new Span(236,240,7,5),new Span(240,540,5,5)};
  var raisedStart=Model.Detect(raised.Build(),quiet);
  var protectedLog=new Audit{Log=quiet};
  var retained=raisedStart.Rectify(cfg,protectedLog).Merge(cfg,protectedLog);
  Is(G.Eq(retained.Vol,raisedStart.Vol)&&G.Eq(retained.W[0].At(103).T,8)&&protectedLog.Review>0,
     "uncertain raised pad and nonparallel crown never trimmed inward");
  Is(protectedLog.KeptSteps.Any(t=>G.Eq(t.Item2,100)&&G.Eq(t.Item3,106)),"review pin identifies raised pad itself");
  raised.W[0].Profile=new List<Span>{new Span(0,100,8,8),new Span(100,112,3,3,"ASM_STEP"),
    new Span(112,125,6,6,"ASSY_STEP"),new Span(125,540,8,8)};
  var chain=Model.Detect(raised.Build(),quiet);var chainLog=new Audit{Log=quiet};
  var filled=chain.Merge(cfg,chainLog);
  Is(chainLog.Merges==2&&filled.W[0].Profile.Count==1&&G.Eq(filled.W[0].At(105).T,8)&&filled.Vol>chain.Vol,
     "consecutive assembly steps at 5 mm inclusive reach the outermost parallel plane");
  Is(G.Eq(filled.Build().Sum(s=>s.Vol),filled.Vol)&&filled.W[1].Profile.Count==1&&G.Eq(filled.W[1].At(105).T,6),
     "closed extended and trimmed sides without changing the other flange");
  Is(G.Eq(chain.Merge(new Settings{Flatten=false,StepLimit=4},log).Vol,chain.Vol)&&G.Eq(chain.Merge(new Settings{Flatten=false,StepLimit=0},log).Vol,chain.Vol),
     "zero and lowered limit preserve the chain, no cumulative replacement");
  raised.W[0].Profile[1].T=raised.W[0].Profile[1].U=2;
  Is(G.Eq(raised.Merge(cfg,log).Vol,raised.Vol)&&G.Eq(raised.Merge(new Settings{Flatten=false,StepLimit=6},log).Vol,filled.Vol),
     "custom height permits explicit 6 mm drop only when requested");
  raised.W[0].Profile=new List<Span>{new Span(0,100,6,6),new Span(100,110,5,5),
   new Span(110,120,4,4),new Span(120,250,6,6),new Span(250,445,4,4),new Span(445,540,6,6)};
  var unknown=new Audit{Log=quiet};
  var geometric=Model.Detect(raised.Build(),quiet).Merge(cfg,unknown);
  Is(G.Eq(geometric.W[0].At(105).T,6)&&G.Eq(geometric.W[0].At(112).T,6)&&G.Eq(geometric.W[0].At(320).T,4),
    "local shallow untagged steps merged, broad lightweight reduction preserved");
  Is(unknown.Review==1&&unknown.KeptSteps.Any(t=>t.Item1==0&&G.Eq(t.Item2,250)&&G.Eq(t.Item3,445))&&unknown.Warnings.Any(),
    "uncertain area reported with exact flange and retained interval");
  var nearRib=Model.Fixture(90);
  nearRib.W[0].Profile=new List<Span>{new Span(0,289,6,6),new Span(289,300,5,5,"ASM_STEP"),new Span(300,540,6,6)};
  Is(G.Eq(nearRib.Merge(cfg,log).W[0].At(294).T,5),"protect transverse rib attachment despite assembly tag");
  var marked=nearRib.Build();
  marked[0].Faces.First(f=>f.Name=="INNER"&&f.P.Any(v=>G.Eq(v.X,289))&&f.P.Any(v=>G.Eq(v.X,300))).Name="THERMAL_CONTACT";
  var contact=Model.Detect(marked,quiet);contact.Ribs.Clear();
  Is(contact.W[0].Contact&&contact.W[0].At(294).Locked&&G.Eq(contact.Merge(cfg,log).W[0].At(294).T,5),
    "inner thermal face protects the outer matching step even without a rib");
  Is(new[]{"LIGHT_WEIGHTING","WEIGHT_RELIEF","RIB","STIFFENER","VERTICAL_FLANGE","BOLT","FASTENER","INTERFACE","THERMAL","조립용 단차 체결","ASM_STEP LIGHT"}.All(Span.IsProtected),
     "weight relief, structural and interface metadata take precedence over assembly hints");
  raised.W[0].Profile=new List<Span>{new Span(0,50,6,6),new Span(50,70,2,2,"KEEP"),
    new Span(70,90,6,6),new Span(90,100,4,4,"THERMAL_CONTACT"),new Span(100,540,6,6)};
  var kept=Model.Detect(raised.Build(),quiet).Rectify(cfg,log).Merge(cfg,log);
  Is(G.Eq(kept.Vol,raised.Vol)&&kept.W[0].Profile.Count(p=>p.Protected)==2&&
     G.Eq(kept.W[0].At(60).T,2)&&G.Eq(kept.W[0].At(95).T,4),"explicit keep/contact protected");
  var taper=new Span(0,540,5,7);
  raised.W[0].Profile=new List<Span>{taper};
  var sloped=Model.Detect(raised.Build(),quiet).Rectify(cfg,log).Merge(cfg,log);
  Is(G.Eq(sloped.Vol,raised.Vol)&&sloped.W[0].Profile.Any(s=>!s.Flat),"free taper preserved");

  // All horizontal edges are short relative to transverse edges. Extra
  // steps and redundant width records must not create more split stations.
  foreach(int n in new[]{12,48,96}){
   var dense=Model.Fixture(90,true);dense.Ribs.Clear();
   foreach(var w in dense.W){
    w.Profile.Clear();w.Widths.Clear();
    for(int j=0;j<n;j++){
     double a=dense.L*j/n,b=dense.L*(j+1)/n,t=j%3==1?5:6;
     w.Profile.Add(new Span(a,b,t,t,t==5?"ASM_STEP":""));w.Widths.Add(new Span(a,b,60,60));
    }
   }
   var ready=Model.Detect(dense.Build(),quiet).Rectify(cfg,log).Merge(cfg,log);
   Is(ready.Stations(cfg,log).Count==2&&ready.W.All(w=>w.Widths.Count==1&&w.Profile.Count==1),
      n+" subdivisions per flange collapse to two ends");
   var panels=Shell.Create(ready,ready.Stations(cfg,log),cfg,log);
   Is(panels.Patches.Count==10,n+" step records yield the same five quad blocks on each flange");
   Is(dense.Merge(cfg,log).Stations(cfg,log).Count==2&&dense.W.All(w=>w.Widths.Count==n),
      n+" width records are copied before simplification");
  }
 }
 static bool SamePatch(Patch a,Patch b){
  return a.Region==b.Region&&a.Inner==b.Inner&&G.Eq(a.X,b.X)&&G.Eq(a.T,b.T)&&G.Eq(a.U,b.U)&&
   a.Normal.Near(b.Normal)&&a.P.Zip(b.P,(p,q)=>p.Near(q)).All(v=>v);
 }
 static bool CompleteMates(Shell shell,Mesh mesh){
  var grids=mesh.Q.GroupBy(q=>q.PatchId).ToDictionary(g=>g.Key,g=>new HashSet<int>(g.SelectMany(q=>q.N)));
  var groups=new Dictionary<string,HashSet<int>>();
  foreach(var row in mesh.Mates){
   var a=row.Split('|');var ids=a[4].Split(' ').Select(int.Parse).ToArray();
   if(ids.Length<2||ids.Distinct().Count()!=ids.Length)return false;
   var key=string.Join(",",ids.OrderBy(x=>x));
   if(!groups.ContainsKey(key))groups[key]=new HashSet<int>();
   for(int k=0;k<4;k+=2){
    int f=int.Parse(a[k]),edge=int.Parse(a[k+1]);var patch=shell.Patches[f-1];
    groups[key].Add(f);
    V first=patch.P[edge],last=patch.P[(edge+1)%4];
    if(ids.Length!=patch.Seeds[edge%2]+1||!grids[f].IsSupersetOf(ids))return false;
    bool reverse=!first.Near(mesh.Nodes[ids[0]-1]);
    for(int j=0;j<ids.Length;j++){
     double u=j/(double)(ids.Length-1);
     var v=mesh.Nodes[ids[reverse?ids.Length-1-j:j]-1];
     if(!v.Near(first*(1-u)+last*u))return false;
    }
   }
  }
  // At a rib both pieces of a flange and the rib share the same GRID chain.
  return groups.Values.Any(g=>g.Count==3&&g.Any(id=>shell.Patches[id-1].Region=="R1"));
 }
 static void MapTests(Shell shell,Settings cfg,Audit audit){
  var sheets=shell.Geometry();
  Is(sheets.Count==shell.Patches.Count&&sheets.All(s=>s.Faces.Count==1&&s.Faces[0].P.Count==4),
     "each split patch is a separate four-sided sheet");
  string path=Path.Combine("tests","shell.map");
  shell.Write(path);var saved=Shell.Read(path);
  Is(saved.Patches.Count==shell.Patches.Count&&saved.Patches.Zip(shell.Patches,SamePatch).All(v=>v),
     "saved and reloaded split geometry, thickness, orientation and offsets");
  var mesh=Mesh.Generate(saved,cfg,audit);
  Is(mesh.Good&&mesh.Mates.Count>0&&CompleteMates(saved,mesh),"matching GRID chains on entire edges, including three-way rib");
  var fields=File.ReadLines(path).First().Split('|');fields[2]="0";
  File.WriteAllText(path,string.Join("|",fields),G.Utf);
  bool invalid=false;try{Shell.Read(path);}catch(InvalidDataException){invalid=true;}
  Is(invalid,"reject zero-thickness saved patch");
  var pin=new Shell();
  foreach(int j in new[]{0,1})pin.Patches.Add(new Patch{Region="F"+(j+1),Normal=new V(0,0,1),T=1,U=1,
   P=new[]{new V(j,j,0),new V(j+1,j,0),new V(j+1,j+1,0),new V(j,j+1,0)}});
  var disconnected=Mesh.Generate(pin,cfg,audit);
  Is(!disconnected.Good&&disconnected.Components==2&&disconnected.Mates.Count==0&&disconnected.Duplicates==1,
     "point contact alone does not create a joint");
  pin.Patches.Add(pin.Patches.First());
  invalid=false;try{Mesh.Generate(pin,cfg,audit);}catch(InvalidDataException){invalid=true;}
  Is(invalid,"reject duplicate split faces");
 }
 static void PrismaticTests(){
  var cfg=new Settings{Flatten=false,StepLimit=5};var audit=new Audit{Log=s=>{}};
  foreach(bool channel in new[]{false,true}){
   V[] profile=channel
     ?new[]{new V(0,0,0),new V(0,50,0),new V(0,50,20),new V(0,47,20),
            new V(0,47,3),new V(0,3,3),new V(0,3,20),new V(0,0,20)}
     :new[]{new V(0,0,0),new V(0,50,0),new V(0,50,3),new V(0,0,3)};
   var rail=new Solid(channel?"channel":"strip");var sweep=new V(400,0,0);
   rail.Add("A",-sweep,profile);rail.Add("B",sweep,profile.Select(x=>x+sweep).ToArray());
   for(int j=0;j<profile.Length;j++){
    V a=profile[j],b=profile[(j+1)%profile.Length];
    rail.Add("Wall",(b-a).Cross(sweep),a,b,b+sweep,a+sweep);
   }
   rail.Check();var shell=Job.ConstantSection(new List<Solid>{rail},cfg);
   Is(shell!=null&&shell.Patches.Select(p=>p.Region).Distinct().Count()==(channel?3:1)&&
      shell.Patches.GroupBy(p=>p.Region).All(g=>g.Count()>1&&g.All(p=>G.Eq(p.T,3))),
      rail.Name+" preserves wall count when split into shorter patches");
   var mesh=Mesh.Generate(shell,cfg,audit);
   Is(mesh.Good&&mesh.Mates.Count>0&&mesh.Q.Select(q=>q.PatchId).Distinct().Count()==shell.Patches.Count,
      rail.Name+" joined across all split faces");
  }
 }
 static void SelectionTests(Job stage){
  string root=stage.PathOf("Frame_assy.prt"),top=stage.PathOf("top_rail_b.prt"),other=stage.PathOf("sub/top_rail_b.prt");
  string rail=stage.PathOf("st_longeron.prt"),baseframe=stage.PathOf("baseframe.prt");
  Directory.CreateDirectory(Path.GetDirectoryName(other));
  foreach(var path in new[]{root,top,other,rail,baseframe})File.WriteAllText(path,"sample");
  Func<string,int,string,RailPart> item=(path,parent,state)=>new RailPart{Master=path,Parent=parent,OriginalStatus=state};
  var entries=new[]{item(root,0,"하위 부품만 처리"),item(top,1,"미리보기"),item(baseframe,1,"미리보기"),
   item(rail,1,"미리보기"),item(top,1,"중복"),item(other,3,"미리보기"),item("missing.prt",3,"참조 미해결"),
   item(stage.PathOf("old_i.prt"),1,"미리보기"),item(root,3,"순환 참조")};
  Func<string,ComparePart> preview=path=>new ComparePart{Preview=true,Source=path,Before=new ReviewScene{MeshFile=path+".a"}};
  var assets=new[]{preview(other),preview(rail),preview(top)};
  var list=ComponentChoice.FromReport(root,true,entries,assets);
  Is(list.Count==6&&!list.Any(c=>c.Chosen)&&list.Count(c=>c.Available)==4,"no implicit selection, duplicate or parent");
  Is(list[0].Preview==assets[2]&&list[3].Preview==assets[0],"preview matches exact path, not basename");
  Is(list[1].Preview==null&&list[1].Available&&list[2].Preview==assets[1],"missing mesh does not shift following previews");
  Is(!list[4].Available&&!list[5].Available,"missing and already idealized references unavailable");
  bool blocked=false;try{ComponentChoice.Selected(list);}catch(InvalidDataException){blocked=true;}
  Is(blocked,"empty checklist blocked before NX");
  list[0].Chosen=list[2].Chosen=list[4].Chosen=true;
  Is(ComponentChoice.Selected(list).SequenceEqual(new[]{top,rail}),"checklist filters only eligible full paths");
  File.AppendAllText(rail,"modified");blocked=false;
  try{ComponentChoice.Selected(list);}catch(InvalidDataException){blocked=true;}
  Is(blocked,"modified part requires refresh");
  var single=ComponentChoice.FromReport(top,false,new[]{item(top,0,"미리보기")},assets);
  Is(ComponentChoice.Selected(single).Single()==top,"standalone part selected directly");
 }
 static void Main(){
  ProfileTests();PrismaticTests();SplitTests.Run(Is);ShellTests.Run(Is);
  RectifyTests.Run(Is);SolidProofTests.Run(Is);RecognitionTests.Run(Is);FlattenTests.Run(Is);BodySplitterTests.Run(Is);LoopTests.Run(Is);RecoveryTests.Run(Is);CornerTests.Run(Is);
  Action<string> quiet=s=>{};
  var audit=new Audit{Log=quiet};
  var cfg=new Settings{Flatten=false,StepLimit=5};Directory.CreateDirectory("tests");
  foreach(int deg in new[]{90,120,103,135,75})foreach(bool rotate in new[]{false,true}){
   string label=deg+" deg "+(rotate?"rotated":"axis aligned");
   var fixture=Model.Fixture(deg,rotate);var bodies=fixture.Build();var path="tests/t.poly";Solid.Write(path,bodies);
   var m=Model.Detect(Solid.Read(path),quiet);
   Is(G.Eq(m.Angle,deg)&&G.Eq(m.L,540)&&m.Ribs.Count==1,label+" angle, length, rib");
   audit=new Audit{Log=quiet};var sq=m.Rectify(cfg,audit);
   Is(Math.Abs(sq.Vol-m.Vol)<.001&&audit.Ramps==4,label+" four ramps, volume");
   var r=sq.Merge(cfg,audit);Is(audit.Merges==2&&audit.Review==0&&r.Vol>m.Vol&&r.W.Sum(w=>w.Profile.Count(p=>p.Tag=="LIGHT"))==2,label+" tagged and untagged steps removed, LIGHT kept");
   var xs=r.Stations(cfg,audit);var originalX=xs.Select(x=>(r.O+r.A*x-fixture.O).Dot(fixture.A));
   Is(xs.Count==11&&r.Build(xs).Count==21&&!originalX.Any(x=>new[]{230,258,475,499}.Any(v=>G.Eq(v,x))),label+" no residual step cuts");
   foreach(int mode in new[]{0,1,2}){
    var sc=new Settings{Reference=mode};var sh=Shell.Create(r,xs,sc,audit);var mesh=Mesh.Generate(sh,sc,audit);
    Is(mesh.Good&&mesh.Components==1&&mesh.Joined>0&&mesh.Mates.Count>0&&mesh.Q.All(q=>q.N.Distinct().Count()==4&&q.T>0),label+" ref "+mode+" all QUAD");
   }
  }
  var sample=Model.Detect(Model.Fixture(90).Build(),quiet);
  var profile=sample.Rectify(cfg,audit);
  var merge=profile.Merge(cfg,audit);
  var low=profile.Merge(new Settings{Flatten=false,StepLimit=1},audit);
  Is(Math.Abs(low.Vol-profile.Vol)<.0001,"maximum step limit applied");
  Is(Math.Abs(profile.Merge(new Settings{Replace=false},audit).Vol-profile.Vol)<.0001,"merge disabled");
  Is(sample.Rectify(new Settings{Square=false},audit).W[0].Profile.Count(x=>!x.Flat)==4,"rectify disabled");
  Is(Math.Abs(sample.Rectify(new Settings{Position=1},audit).Vol-sample.Vol)>.01,"midpoint differs from volume method");
  var c=merge.Stations(cfg,audit);var shell=Shell.Create(merge,c,cfg,audit);
  MapTests(shell,cfg,audit);
  var bad=Mesh.Generate(shell,new Settings{Mating=false},audit);Is(!bad.Good&&bad.Components==3&&bad.Duplicates>0,"disabled ties create a rejected, disconnected mesh");
  var skew=Mesh.Generate(shell,new Settings{Skew=.05},audit);Is(!skew.Good&&skew.Failed>0,"strict threshold rejects elements");
  var tri=Model.Detect(Model.Fixture(90,false,true).Build(),quiet).Rectify(cfg,audit).Merge(cfg,audit);
  var ts=Shell.Create(tri,tri.Stations(cfg,audit),cfg,audit);
  var tm=Mesh.Generate(ts,new Settings{Skew=85,Jac=.05},audit);
  Is(tm.Components==1&&tm.Orphans==0&&ts.Patches.Count(p=>p.Region=="R1")==3,"triangular rib quad subdivision");
  var m2=Model.Fixture(90);m2.Ribs.Clear();foreach(var w in m2.W)w.Profile=new List<Span>{new Span(0,m2.L,4,4)};
  var aa=Model.Detect(m2.Build(),quiet);Is(Shell.Create(aa,aa.Stations(cfg,audit),new Settings{Reference=2},audit).Mid.All(t=>t),"uniform unrestrained Auto reference");
  var faulty=Model.Fixture(90).Build()[0];faulty.Faces.RemoveAt(0);bool rejected=false;
  try{faulty.Check();}catch(InvalidDataException){rejected=true;}Is(rejected,"reject open solid");
  var stage=new Job();stage.Execute(new Settings{Output="tests",Stage=2});
  Is(File.Exists(stage.PathOf("03_replaced.step"))&&!File.Exists(stage.PathOf("04_split.step")),"staged run stops after replace");
  var failure=new Job();try{failure.Execute(new Settings{Output="tests",Runner="",Prt=true});}catch(InvalidDataException){}
  Is(failure.Failed&&File.Exists(failure.PathOf("failure.log"))&&File.Exists(failure.PathOf("06_longeron.bdf"))&&!File.Exists(failure.PathOf("06_longeron.fem")),"missing NX logged, verified outputs retained");
  var p37=new Settings{Input="part.PRT"};
  Is(p37.Python&&p37.Promote&&p37.Hole==25&&p37.Blend==25&&p37.Engraving==.6,"3.7 PRT promote defaults");
  Is(p37.ReferenceDir==Environment.CurrentDirectory,"relative PRT uses its own parent");
  Is(p37.NxStepMm==10&&p37.StepLimit==0,"NX LEVEL enabled; downstream unlimited by default");
  Is(new Settings{Input="x.prt",StepPolicy=0}.NxStepMm==5,"legacy level threshold retained");
  var unlimited=new Settings{Input="x.prt",StepPolicy=2,CurvedOuter=true};
  Is(unlimited.NxUnbounded&&unlimited.NxStepMm>0&&unlimited.NxStepText.Contains("높이 제한 없음"),"no native count or automatic height limit");
  unlimited.StepLimit=7;
  Is(!unlimited.NxUnbounded&&unlimited.NxStepMm==7,"manual height overrides automatic unlimited");
  Is(new Settings{Input="x.prt",StepLimit=3.5}.NxStepMm==3.5,"positive user cap reaches NX");
  Is(new Settings{Input="x.prt",Replace=false}.NxStepMm==0&&new Settings{Input="x.prt",Flatten=false}.NxStepMm==0&&
   new Settings{Input="x.prt",RectifiedOnly=true}.NxStepMm==0&&new Settings{Input="x.prt",Catalog=true}.NxStepMm==0,
   "disabled, preserve, rectify and read-only modes never prefill");
  var stepsOnly=new Settings{Input="x.prt",Hole=0,Blend=0,Engraving=0};stepsOnly.Validate();
  Is(stepsOnly.NxStepMm>0,"standalone planar step cleanup is allowed");
  p37.Input=Path.Combine("tests","입력 부품.prt");
  Is(p37.ReferenceDir==Path.GetFullPath("tests"),"new PRT refreshes search folder");
  var nested=p37.ForPart("work/source.poly","work",Path.GetFullPath("tests/sub"));
  Is(nested.ReferenceDir==p37.ReferenceDir&&nested.ComponentDir==Path.GetFullPath("tests/sub"),"pair keeps input and nested component folders");
  Is(new Settings{Input="tests/part.step"}.ReferenceDir==p37.ReferenceDir,"STEP uses input folder");
  Is(new Settings().ReferenceDir==""&&new Settings{Input="work/source.poly"}.ReferenceDir=="","demo and standalone poly have no CAD references");
  Is(new Settings{Input="model.stp"}.Python&&new Settings{Input="model.STEP"}.Python,"STEP/STP dispatch");
  Is(!new Settings().Python&&!new Settings{Input="flat.poly"}.Python,"NX independent demo/POLY");
  Is(!new Settings{Input="ready.prt",CleanupMode=Settings.Cleaned}.Python,"bypass for precleaned PRT");
  Is(new Settings{CleanupMode=Settings.Only}.StopAfterCleanup&&new Settings{CleanupMode=Settings.Preview}.StopAfterCleanup,"3.7 standalone modes");
  foreach(var badCfg in new[]{new Settings{Input="sample.step",CleanupMode=Settings.Cleaned},new Settings{Input="part.prt",Hole=0,Blend=0,Engraving=0,Replace=false},
        new Settings{Input="part.prt",Hole=double.NaN},new Settings{Input="file.prt",CleanupMode=Settings.Preview,Fem=true},new Settings{Input="demo120",CleanupMode=Settings.Only}}){
   rejected=false;try{badCfg.Validate();}catch(InvalidDataException){rejected=true;}
   Is(rejected,"reject invalid 3.7 mode or limits");
  }
  SelectionTests(stage);
  string index=stage.PathOf("review.nxcmp");
  File.WriteAllLines(index,new[]{"NXCM1\t0","1\tworking\t1\t2\t0\t1\twing\tmsg\tsrc","1\tok\t1\t2\t0\t11\twing\tmsg\tsrc","END\tok"});
  File.WriteAllBytes(stage.PathOf("00000001.a"),new byte[36]);File.WriteAllBytes(stage.PathOf("00000001.b"),new byte[36]);
  var views=ReviewScene.List(index).ToList();
  Is(views.Count==2&&views[0].Changes.EndsWith(".c")&&views[1].Changes==null,"review reads only final before+after assets");
  File.WriteAllText(index,"invalid");
  Is(!ReviewScene.List(index).Any(),"invalid review header");
  string prefix=stage.PathOf("00000001");
  File.WriteAllText(index,"NXCM1\t0\n1\tworking\t1\t2\t0\t9\twing\tmsg\tsrc",G.Utf);
  var live=new CompareBook(index);
  Is(live.Read()==null&&live.Rows.Count==0,"ignore uncommitted live row");
  File.AppendAllText(index,"\n",G.Utf);
  var pending=live.Read();
  Is(pending.Draft&&pending.Before.Changes==prefix+".d"&&pending.After==null,"draft uses .d and no result");
  Is(live.Read()==null&&CompareBook.Final(index).Count==0,"idle read and draft exclusion");
  File.AppendAllText(index,"1\tok\t1\t2\t0\t11\twing\tmsg\tsrc\nEND\tok\n",G.Utf);
  var settled=live.Read();
  Is(!settled.Draft&&settled.After.MeshFile==prefix+".b"&&settled.Before.Changes==prefix+".c"&&live.Rows.Count==1,"replace draft with final pair");
  File.WriteAllText(index,"NXCM1\t1\n1\tpreview\t0\t0\t0\t3\twing\tmsg\tsrc\n",G.Utf);
  Is(CompareBook.Final(index).Single().After==null,"preview never exposes a result");
  File.WriteAllText(index,"NXCM1\t0\n1\tunchanged\t0\t0\t0\t5\twing\tmsg\tsrc\n",G.Utf);
  var same=CompareBook.Final(index).Single();
  Is(same.Same&&same.After.MeshFile==same.Before.MeshFile,"explicit same geometry flag");
  File.WriteAllText(index,"NXCM1\t0\n1\terror\t0\t0\t0\t3\twing\tmsg\tsrc\n",G.Utf);
  Is(CompareBook.Final(index).Single().After==null,"failed output never shown");
  Is(!ComparePart.Matches(Path.GetFullPath("a/rail.prt"),Path.GetFullPath("b/rail.prt")),"do not match same basename");
  Is(ComparePart.Matches(Path.GetFullPath("a/rail.prt"),Path.GetFullPath("A/RAIL.PRT")),"Windows path comparison");
  Console.WriteLine("PASS: "+checks+" checks");
 }
}
}
