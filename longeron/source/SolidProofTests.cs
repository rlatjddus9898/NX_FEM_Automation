using System;
using System.Linq;
using System.Collections.Generic;
using System.IO;
namespace Longeron {
static class SolidProofTests {
 static bool Reject(Action action){
  try{action();return false;}catch(InvalidDataException){return true;}
 }
 public static void Run(Action<bool,string> check){
  var m=Model.Fixture(120,true);
  var audit=new Audit{Log=s=>{}};
  var original=m.Build();
  var sq=m.Rectify(new Settings(),audit);
  var solids=sq.Build();
  var rows=SolidProof.Inspect(m,sq,original,solids,audit.Transitions);
  check(rows.Count==5&&rows.Skip(1).All(s=>Math.Abs(G.D(Job.Fields37(s).Last()))<1e-5),"four independent solid slab checks after rotation");
  check(Reject(()=>SolidProof.Inspect(m,sq,original,original,audit.Transitions)),"reject original inclined surfaces at the requested wall positions");
  var single=solids[0];
  var changed=new Solid("reordered");
  changed.Faces.AddRange(single.Faces.Select(f=>new Face(f.Name,f.P.ToArray())).Reverse());
  var f0=changed.Faces.First(f=>f.P.Count==4&&f.Name=="INNER");
  changed.Faces.Remove(f0);
  changed.Faces.Add(new Face("",f0.P[0],f0.P[1],f0.P[2]));
  changed.Faces.Add(new Face("",f0.P[2],f0.P[3],f0.P[0]));
  changed.Check();
  var opened=solids.Skip(1).Concat(new[]{changed}).ToList();
  SolidProof.MatchBodies(solids,opened);
  check(true,"read-back accepts new face ordering and coplanar subdivision");
  foreach(var f in changed.Faces)f.P=f.P.Select(p=>p+m.A*.1).ToList();
  check(Reject(()=>SolidProof.MatchBodies(solids,opened)),"equal-volume misplaced solid rejected");
  check(Reject(()=>SolidProof.MatchBodies(solids,solids.Take(2).ToList())),"missing transverse rib rejected");
  // The two ramps share part of their length. The neighboring flange's local
  // change must be removed before judging either individual volume balance.
  m.W[1].Profile=new List<Span>{new Span(0,51,6,6),new Span(51,63,6,4),new Span(63,540,4,4)};
  audit=new Audit{Log=s=>{}};sq=m.Rectify(new Settings(),audit);
  rows=SolidProof.Inspect(m,sq,m.Build(),sq.Build(),audit.Transitions);
  check(rows.Count==6&&rows.Skip(1).Any(s=>Math.Abs(G.D(Job.Fields37(s)[12]))>.01),"overlapping opposite-wing ramps balanced independently");
 }
}
}
