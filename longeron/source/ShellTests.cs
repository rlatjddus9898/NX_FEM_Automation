using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
namespace Longeron {
static class ShellTests {
 static Model Straight(){
  var model=Model.Fixture(90);model.Ribs.Clear();
  foreach(var wing in model.W)wing.Profile=new List<Span>{new Span(0,model.L,4,4)};
  return model;
 }
 public static void Run(Action<bool,string> check){
  var audit=new Audit{Log=s=>{}};
  var cfg=new Settings();
  var mixed=Straight();
  mixed.W[0].Profile[0].Tag="THERMAL_CONTACT";
  var cuts=mixed.Stations(cfg,audit);
  var inner=Shell.Create(mixed,cuts,cfg,audit);
  var mesh=Mesh.Generate(inner,cfg,audit);
  check(!inner.Mid.Any(x=>x)&&mesh.Good&&mesh.Q.All(q=>G.Eq(q.Offset,q.T*.5)),"default Inner offsets every element to local thickness centre");
  cfg.Reference=2;
  var chosen=Shell.Create(mixed,cuts,cfg,audit);
  mesh=Mesh.Generate(chosen,cfg,audit);
  check(!chosen.Mid[0]&&chosen.Mid[1]&&mesh.Good&&mesh.Q.All(q=>G.Eq(q.Offset,q.Region=="F1"?q.T*.5:0)),
   "Auto independently fits thermal interface and free flange");
  string path=Path.Combine("tests","mixed.map");
  Directory.CreateDirectory("tests");chosen.Write(path);
  var restored=Shell.Read(path);
  check(restored.Mid.SequenceEqual(chosen.Mid)&&Mesh.Generate(restored,cfg,audit).Good,"reopen mixed reference and remesh");
  var sample=Model.Fixture(120,true);
  var rail=sample.Rectify(cfg,audit).Merge(cfg,audit);
  cuts=rail.Stations(cfg,audit);
  chosen=Shell.Create(rail,cuts,cfg,audit);
  check(!chosen.Mid.Any(x=>x)&&chosen.Patches.Any(p=>p.Region=="R1"&&G.Eq(p.T,4)),
   "Auto preserves both rotated rib interfaces and rib thickness");
  cfg.Reference=1;
  var shifted=Shell.Create(rail,cuts,cfg,audit);
  var rib=rail.Ribs[0];
  var root=rail.O+rail.A*rib.X;
  mesh=Mesh.Generate(shifted,cfg,audit);
  var ribPts=shifted.Patches.Where(p=>p.Region=="R1").SelectMany(p=>p.P).ToArray();
  check(mesh.Good&&mesh.Q.All(q=>q.Offset==0)&&ribPts.All(p=>Math.Abs((p-root).Dot(rail.A))<G.E)&&
   Enumerable.Range(0,2).All(i=>ribPts.Any(p=>G.Eq((p-root).Dot(rail.W[i].D),i==0?rib.Y:rib.Z)&&
      G.Eq((p-root).Dot(rail.W[i].N),rail.W[i].At(rib.X).H(rib.X)*.5))),
   "Mid extends rib to both intersecting planes without moving transverse attachment");
  var taper=Straight();
  taper.W[0].Profile=new List<Span>{new Span(0,80,4,6),new Span(80,180,6,6),new Span(180,260,3,3),new Span(260,540,6,6)};
  cuts=taper.Stations(cfg,audit);
  var bridge=Shell.Create(taper,cuts,cfg,audit);
  mesh=Mesh.Generate(bridge,cfg,audit);
  check(mesh.Good&&mesh.Q.Any(q=>q.Region=="F1"&&q.T>4&&q.T<6)&&mesh.Q.Any(q=>q.Region=="F1"&&G.Eq(q.T,3)),
   "taper and discrete thickness map to distinct QUAD properties");
  foreach(double x in new double[]{180,260}){
   var left=bridge.Patches.Single(p=>p.Region=="F1"&&G.Eq(p.P[1].X,x));
   var right=bridge.Patches.Single(p=>p.Region=="F1"&&G.Eq(p.P[0].X,x));
   check(left.P[1].Near(right.P[0])&&left.P[2].Near(right.P[3])&&!G.Eq(left.U,right.T),
    "Mid common edge across local thickness jump at "+x);
  }
  var narrow=Straight();
  narrow.W[0].Profile=new List<Span>{new Span(0,100,4,4),new Span(100,100.23,3.9,3.9),new Span(100.23,540,4,4)};
  bridge=Shell.Create(narrow,narrow.Stations(cfg,audit),cfg,audit);
  check(bridge.Patches.All(p=>p.Face().Edges().All(e=>(e.Item1-e.Item2).Len>=cfg.MinEdge-G.E)),
   "narrow Mid connector avoids additional short edges");
  var pair=Model.Fixture(90,false,true).Rectify(cfg,audit).Merge(cfg,audit);
  pair.Ribs.Add(new Rib{X=120,T=4,Y=27,Z=11,Tri=false});
  cfg.Reference=0;
  var both=Shell.Create(pair,pair.Stations(cfg,audit),cfg,audit);
  mesh=Mesh.Generate(both,new Settings{Skew=86,Jac=.05,Aspect=10},audit);
  var ts=both.Patches.Where(p=>p.Region=="R1").ToArray();
  check(mesh.Components==1&&mesh.Duplicates==0&&mesh.Orphans==0&&ts.Length>3&&G.Eq(ts.Sum(p=>p.Face().Area),.5*40*32),
   "triangular rib propagates another web's width cuts and preserves area");
 }
}
}
