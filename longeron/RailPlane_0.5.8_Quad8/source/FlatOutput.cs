using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;

namespace Longeron {
partial class Job {
 // This is the result of both operations, BEFORE old cutting planes are
 // reintroduced. A shell or a split preview cannot establish its shape.
 void PublishFlat(Job job,RailPart part){
  G.Require(!stopRequested,"단차 처리 솔리드 저장 중지 요청");
  var expected=job.Scenes.Last();
  string staged=job.PathOf("flat.prt"),poly=job.PathOf("flat.poly");
  Solid.Write(job.PathOf("flat_expected.poly"),expected);
  job.InvokeNX("flat");
  G.Require(HasData(staged)&&HasData(poly)&&HashFile(staged)!=HashFile(part.Source),
   "단차 처리 PRT 재개방 결과가 없습니다.");
  var reopened=Solid.Read(poly);
  SolidProof.MatchBodies(expected,reopened);
  double before=job.Scenes[0].Sum(b=>b.Vol),planned=expected.Sum(b=>b.Vol),actual=reopened.Sum(b=>b.Vol);
  G.Require(Math.Abs(planned-actual)<=Math.Max(.001,planned*1e-6),"단차 처리 PRT 재개방 체적 불일치");
  int walls=0;
  if(job.Cfg.KeepWalls&&job.Audit.Ramps!=0){
   var proof=job.localWalls.Count>0?job.InspectLocal(reopened):SolidProof.Inspect(job.Start,job.Final,job.WidthStock??job.Scenes[0],reopened,job.Audit.Transitions,job.Audit.AddedVolume);
   File.WriteAllLines(job.PathOf("reopened_walls.csv"),proof,G.Utf);
   walls=proof.Count-1;
  }
  File.WriteAllLines(job.PathOf("reopened_flat.csv"),new[]{
   "nx_level_operations,reconstructed_spans,right_angle_walls,post_nx_mm3,planned_mm3,reopened_mm3,added_after_nx_mm3,solids",
   G.Csv(job.NxLevels,job.Audit.Merges,walls,before,planned,actual,job.Audit.AddedVolume+job.WidthAdded,reopened.Count)},G.Utf);
  G.Require(!stopRequested,"단차 처리 솔리드 저장 중지 요청");
  part.FlatPrt=MoveSolid(staged,part,"_flat.prt");
  part.FlatBodies=reopened;
  part.RightWalls=walls;
  part.MergedSteps=job.Audit.Merges+job.NxLevels;
  job.Log("단차 처리 솔리드 재개방 검사 통과 · 기준면 통합 "+part.MergedSteps+"곳 · 90° 경계 "+walls+"곳   "+part.FlatPrt);
 }
}
}
