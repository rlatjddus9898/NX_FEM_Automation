using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
namespace Longeron {
static class Tests {
 static int checks;
 static void Is(bool v,string n){if(!v)throw new Exception(n);checks++;Console.WriteLine("ok "+checks+" "+n);}
 static void Main(){
  Action<string> quiet=s=>{};
  var audit=new Audit{Log=quiet};
  var cfg=new Settings();Directory.CreateDirectory("tests");
  foreach(int deg in new[]{90,120,103,135,75})foreach(bool rotate in new[]{false,true}){
   string label=deg+" deg "+(rotate?"rotated":"axis aligned");
   var m=Model.Fixture(deg,rotate);var bodies=m.Build();var path="tests/t.poly";Solid.Write(path,bodies);
   m=Model.Detect(Solid.Read(path),quiet);
   Is(G.Eq(m.Angle,deg)&&G.Eq(m.L,540)&&m.Ribs.Count==1,label+" angle, length, rib");
   audit=new Audit{Log=quiet};var sq=m.Rectify(cfg,audit);
   Is(Math.Abs(sq.Vol-m.Vol)<.001&&audit.Ramps==4,label+" four ramps, volume");
   var r=sq.Merge(cfg,audit);Is(audit.Merges==1&&audit.Review==1&&r.Vol>m.Vol&&r.W.Sum(w=>w.Profile.Count(p=>p.Tag=="LIGHT"))==2,label+" selective step merge");
   var xs=r.Stations(cfg,audit);Is(xs.Count==13&&r.Build(xs).Count==25,label+" split");
   foreach(int mode in new[]{0,1,2}){
    var sc=new Settings{Reference=mode};var sh=Shell.Create(r,xs,sc,audit);var mesh=Mesh.Generate(sh,sc,audit);
    Is(mesh.Good&&mesh.Components==1&&mesh.Joined>0&&mesh.Q.All(q=>q.N.Distinct().Count()==4&&q.T>0),label+" ref "+mode+" all QUAD");
   }
  }
  var sample=Model.Detect(Model.Fixture(90).Build(),quiet);
  var profile=sample.Rectify(cfg,audit);
  var merge=profile.Merge(cfg,audit);
  var low=profile.Merge(new Settings{StepLimit=1},audit);
  Is(Math.Abs(low.Vol-profile.Vol)<.0001,"maximum step limit applied");
  Is(Math.Abs(profile.Merge(new Settings{Replace=false},audit).Vol-profile.Vol)<.0001,"merge disabled");
  Is(sample.Rectify(new Settings{Square=false},audit).W[0].Profile.Count(x=>!x.Flat)==4,"rectify disabled");
  Is(Math.Abs(sample.Rectify(new Settings{Position=1},audit).Vol-sample.Vol)>.01,"midpoint differs from volume method");
  var c=merge.Stations(cfg,audit);var shell=Shell.Create(merge,c,cfg,audit);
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
  foreach(var badCfg in new[]{new Settings{Input="sample.step",CleanupMode=Settings.Cleaned},new Settings{Input="part.prt",Hole=0,Blend=0,Engraving=0},
        new Settings{Input="part.prt",Hole=double.NaN},new Settings{Input="file.prt",CleanupMode=Settings.Preview,Fem=true},new Settings{Input="demo120",CleanupMode=Settings.Only}}){
   rejected=false;try{badCfg.Validate();}catch(InvalidDataException){rejected=true;}
   Is(rejected,"reject invalid 3.7 mode or limits");
  }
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
