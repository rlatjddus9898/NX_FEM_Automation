using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
namespace Longeron {
partial class Job {
 // A relief touching the hinge interrupts the measured inner planes. On
 // a recovered L sweep those planes are continuous again. For mitered
 // tips the normal thickness differs from the length of the tip edge.
 internal static Shell RecoveredSection(List<Solid> sweep,Settings cfg,Solid original){
  var plain=ConstantSection(sweep,cfg,original);
  if(plain!=null||sweep.Count!=1||sweep[0].Faces.Count!=8)return plain;
  Model m;
  try{m=Model.Detect(sweep,_=>{});}
  catch(InvalidDataException){return null;}
  if(!m.Joined||m.Ribs.Count!=0||m.W.Any(w=>w.Profile.Count!=1||!w.Profile[0].Flat||
     w.Widths.Count!=1||!w.Widths[0].Flat||w.Profile[0].T>.5*w.W(0)))return null;
  var audit=new Audit{Log=_=>{}};
  var cuts=m.Stations(cfg,audit);
  if(original!=null&&cfg.Split){
   var knots=original.Points.Select(p=>Math.Max(0,Math.Min(m.L,(p-m.O).Dot(m.A))));
   cuts=G.Dist(cuts.Concat(knots));
  }
  var sh=Shell.Create(m,cuts,cfg,audit);
  foreach(double x in cuts)if(x>G.E&&x<m.L-G.E&&sh.Plan.ContainsKey(x))sh.Plan[x]="edge";
  return sh;
 }
}
}
