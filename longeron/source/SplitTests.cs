using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace Longeron {
static class SplitTests {
 public static void Run(Action<bool,string> check){
  var cfg=new Settings();var log=new Audit{Log=s=>{}};
  var m=Model.Fixture(120,true);
  double joint=m.Ribs.Single().X;
  m.W[0].Profile=new List<Span>{new Span(0,joint,4,4),new Span(joint,m.L,6,6,"CONTACT")};
  m.W[1].Profile=new List<Span>{new Span(0,152,5,5),new Span(152,m.L,5.5,5.5)};
  var cuts=m.Stations(cfg,log);
  check(cuts.SequenceEqual(new[]{0.0,152,270,joint,450,m.L})&&m.StationReason(joint).Contains("F1:step")&&
   m.StationReason(joint).Contains("R1:joint")&&m.StationReason(joint).Contains("protected")&&
   m.StationReason(270)=="F1:width"&&m.StationReason(152)=="F2:step",
   "combined step, protected, rib and width stations in a rotated frame");
  var solids=m.Build(cuts);
  check(solids.Count==2*(cuts.Count-1)+m.Ribs.Count&&Math.Abs(solids.Sum(s=>s.Vol)-m.Vol)<.001&&
   solids.Take(solids.Count-1).Select((s,i)=>new{End=s.Points.Max(q=>(q-m.O).Dot(m.A)),Index=i%(cuts.Count-1)+1})
    .All(pair=>G.Eq(pair.End,cuts[pair.Index])),"solid cuts are perpendicular to longitudinal axis and preserve volume");
  var shell=Shell.Create(m,cuts,cfg,log);
  var xs=shell.Plan.Keys.OrderBy(x=>x).ToList();
  check(cuts.All(x=>xs.Contains(x))&&shell.Plan.Values.Contains("mapped:strip")&&
   new[]{"F1","F2"}.All(region=>shell.Patches.Where(p=>p.Region==region).Select(p=>p.X).Distinct().OrderBy(x=>x)
    .SequenceEqual(xs.Take(xs.Count-1))),"all axial and rib-dependent extra stations shared by both flanges");
  check(shell.Patches.Where(p=>p.Region[0]=='F').All(p=>p.P.Length==4&&
   G.Eq((p.P[0]-m.O).Dot(m.A),p.X)&&G.Eq((p.P[3]-m.O).Dot(m.A),p.X)&&
   G.Eq((p.P[1]-p.P[2]).Dot(m.A),0))&&Mesh.Generate(shell,cfg,log).Good,
   "common plane intersections span the flange width and support a connected mapped mesh");
  var mid=Shell.Create(m,cuts,new Settings{Reference=1},log);
  check(mid.Plan.Values.Contains("reference:transition")&&cuts.All(x=>mid.Plan.ContainsKey(x)),
   "Mid transitions supplement all fixed split planes");
  var skip=new Settings{Split=false};
  check(Shell.Create(m,cuts,skip,log).Plan.Keys.OrderBy(x=>x).SequenceEqual(cuts),
   "disabling optional cuts keeps mandatory mating planes");
  var tapered=Model.Fixture(90);tapered.Ribs.Clear();
  foreach(var w in tapered.W)w.Profile=new List<Span>{new Span(0,tapered.L,4,4)};
  tapered.W[0].Widths=new List<Span>{new Span(0,tapered.L,20,80)};
  var coarse=new Settings{Size=30};
  var shaped=Shell.Create(tapered,tapered.Stations(coarse,log),coarse,log);
  check(shaped.Plan.Values.Contains("mapped:taper")&&shaped.Plan.Values.Contains("mapped:aspect")&&
   shaped.Patches.Where(p=>p.Region=="F1").All(p=>(p.P[1]-p.P[2]).Len<=1.5*(p.P[0]-p.P[3]).Len+G.E)&&
   Mesh.Generate(shaped,coarse,log).Good,"width taper and aspect determine extra common sections");
  var narrow=Shell.Blocks(new List<double>{0,.45},.12,new Settings{Size=.003,MinEdge=.1});
  check(narrow.Count==3&&narrow.Zip(narrow.Skip(1),(a,b)=>b-a).All(len=>len>=.1),"no optional cut creates a short edge");
  m.W[1].Profile[0].B=m.W[1].Profile[1].A=joint-.04;
  bool rejected=false;
  try{m.Stations(cfg,log);}catch(InvalidDataException){rejected=true;}
  check(rejected&&log.Warnings.Any(w=>w.Contains("R1:joint"))&&m.W[1].Profile[1].A==joint-.04,
   "mandatory sub-minimum step near rib stopped with a review message, not relocated");
 }
}
}
