using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
namespace Longeron {
internal sealed partial class DummyBeam {
 // Keep the continuous beam and already joined plates as a fixed datum.
 // A hollow or countersink inside the unmachined stock adds no material.
 bool Protrudes(CrossPatch face){
  double t=face.X/scan.Length;
  var stock=best.Shape==null?best.At(t):best.Shape(t,1);
  return !Covers(stock,face.Ring);
 }
 Solid TryExtras(Solid body,Solid result,List<Plate> accepted,Action<string> log){
  scan.Rough=true;
  int count=accepted.Count;
  var first=plates.ToList();
  reserved.Clear();
  foreach(var r in accepted){
   reserved.Add(r.Face);reserved.Add(r.Other);
   foreach(var p in r.Levels)reserved.Add(p);
  }
  // The two scans may describe the same physical plane with distinct objects.
  foreach(var f in scan.Additional){
   if(observed.Any(p=>p.Sign==f.Sign&&Math.Abs(p.X-f.X)<=RimTol&&
        (p==f||Covers(p.Ring,f.Ring))))continue;
   observed.Add(f);
  }
  observed=observed.OrderBy(p=>p.X).ThenByDescending(p=>p.Area).ToList();
  interior=observed.Where(p=>p.X>G.E&&p.X<scan.Length-G.E).ToList();
  scan.InteriorPlanes=interior.Count;
  var all=interior;
  interior=all.Where(f=>!reserved.Contains(f)&&Protrudes(f)&&
    !accepted.Any(r=>f.X>=r.Lo-RimTol&&f.X<=r.Hi+RimTol&&Covers(r.Shape.Ring,f.Ring))).ToList();
  plates.Clear();
  // Try complete measured pairs before matching newly exposed facets.
  foreach(var r in first.Where(p=>p.Skip!=""&&!p.Wrap&&interior.Contains(p.Face)&&interior.Contains(p.Other))){
   plates.Add(new Plate{Face=r.Face,Other=r.Other,Shape=r.Shape,Lo=r.Lo,Hi=r.Hi});
   reserved.Add(r.Face);reserved.Add(r.Other);
  }
  if(!accepted.Any(p=>p.Lo==0))FindPartialEnd(true);
  if(!accepted.Any(p=>p.Hi==scan.Length))FindPartialEnd(false);
  PairFaces();
  var extra=plates.OrderByDescending(p=>p.Shape.Area).ToArray();
  plates.Clear();plates.AddRange(first);
  interior=all;
  foreach(var r in extra){
   plates.RemoveAll(p=>p.Skip!=""&&p.Face==r.Face&&p.Other==r.Other);
   plates.Add(r);
   r.EndPlate=r.Lo==0||r.Hi==scan.Length;
   SetPlateGauge(r);
   Broaden(r,"매우 러프 · 돌출 외곽 추가 결합");
   try{
    // An enclosing rim has no single supporting edge. Use its two
    // projected outlines together even if one is partly machined away.
    var rim=Perimeter(r.Face.Ring.Concat(r.Other.Ring).ToArray());
    if(!r.EndPlate&&rim.Length>=3&&Covers(rim,best.At(r.Lo/scan.Length))&&
       Covers(rim,best.At(r.Hi/scan.Length))){
     r.Wrap=true;
     r.Shape=new CrossPatch{Ring=rim,Area=Area(rim),Sign=-1,X=r.Lo};
     FitEnclosing(r);
    }else Recover(r);
    var trial=Assemble(body,accepted.Concat(new[]{r}).ToList());
    result=trial;accepted.Add(r);
   }catch(InvalidDataException ex){r.Skip="추가 결합 제외 · "+ex.Message;}
  }
  plates.Sort((p,q)=>p.Lo.CompareTo(q.Lo));
  log("매우 러프 · 추가 시도 "+extra.Length+"개 · 결합 "+(accepted.Count-count)+"개");
  scan.Rough=false;
  return result;
 }
}
}
