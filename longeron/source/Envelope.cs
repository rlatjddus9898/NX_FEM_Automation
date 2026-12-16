using System;
using System.Collections.Generic;
using System.Linq;
using System.IO;
namespace Longeron {
partial class Job {
 // A blind pocket or a step across only part of a flange does not have a
 // single thickness function t(x). Recover a straight, thin-walled sweep
 // only if BOTH end sections agree and all original material fits inside.
 internal static Solid RecoverSection(List<Solid> source,Settings cfg){
  if(source.Count!=1||!cfg.Flatten||!cfg.Replace||!cfg.Square||cfg.StepLimit>0||cfg.RectifiedOnly)return null;
  var s=source[0];
  if(s.Faces.Any(f=>new Span(0,1,0,0,f.Name).Locked))return null;
  var vertices=s.Points.Distinct().ToArray();
  foreach(var seed in s.Faces){
   V axis=-seed.N,origin=seed.P[0];
   Func<V,double> x=q=>(q-origin).Dot(axis);
   double len=vertices.Max(x);
   if(len<G.E||vertices.Min(x)<-G.E||seed.P.Any(p=>(p-origin).Len*2>len))continue;
   var first=s.Faces.Where(f=>f.P.All(q=>G.Eq(x(q),0))).ToList();
   if(first.Count==0||first[0]!=seed)continue;
   var end=EndSection.Join(first,-axis);
   var opposite=EndSection.Join(s.Faces.Where(f=>f.P.All(q=>G.Eq(x(q),len))).ToList(),axis);
   if(end==null||opposite==null||end.P.Any(p=>(p-origin).Len*2>len))continue;
   var a=EndSection.Simplify(end);var b=EndSection.Simplify(opposite);
   V sweep=axis*len;
   if(a==null||b==null||a.Count!=b.Count||a.Count<4||a.Count>48)continue;
   int j=b.FindIndex(p=>p.Near(a[0]+sweep));
   if(j<0||!Enumerable.Range(0,a.Count).All(i=>b[(j+a.Count-i)%a.Count].Near(a[i]+sweep)))continue;
   var candidate=new Solid(s.Name);
   candidate.Faces.Add(new Face(end.Name,a.ToArray()));
   candidate.Faces.Add(new Face(opposite.Name,a.Select(p=>p+sweep).ToArray()));
   foreach(var e in candidate.Faces[0].Edges())
    candidate.Faces.Add(new Face("MERGED",e.Item1,e.Item2,e.Item2+sweep,e.Item1+sweep));
   candidate.Check();
   if(candidate.Vol-s.Vol<Math.Max(.0001,s.Vol*1e-7))continue;
   var section=RecoveredSection(new List<Solid>{candidate},cfg,null);
   if(section==null)continue;
   var walls=section.Patches.GroupBy(p=>p.Region).Select(g=>g.First()).ToList();
   // The free edges must still reach their original widths over the
   // whole length. A narrowing rail is not a thickness depression.
   bool supported=true;
   foreach(var side in candidate.Faces.Skip(2)){
    if(walls.Any(w=>Math.Abs(w.Normal.Dot(side.N))>1-1e-9&&
       side.Area>1.5*w.T*len))continue;
    double reached=0;
    foreach(var face in s.Faces.Where(f=>side.N.Dot(f.N)>1-1e-9&&
      f.P.All(q=>Math.Abs((q-side.P[0]).Dot(side.N))<G.E)).OrderBy(f=>f.P.Min(x))){
     if(face.P.Min(x)>reached+G.E)break;
     reached=Math.Max(reached,face.P.Max(x));
    }
    if(reached<len-G.E){supported=false;break;}
   }
   if(!supported)continue;
   // Partition the candidate at every measured plane. Each convex cell
   // lies wholly in the input material or wholly in the added volume.
   // Reject an end sweep that would remove ribs, protrusions or a taper.
   List<CutPlane> used;
   var cells=BodySplitter.Split(new List<Solid>{candidate},OriginalPlanes(source),out used);
   double covered=cells.Where(c=>BodySplitter.Inside(s,V.Avg(c.Points))).Sum(c=>c.Vol);
   if(Math.Abs(covered-s.Vol)<=Math.Max(.0001,s.Vol*1e-7))return candidate;
  }
  return null;
 }
}
}
