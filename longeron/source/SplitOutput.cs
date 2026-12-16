using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
namespace Longeron {
partial class Job {
 // Retain axial boundaries from before filling, without recreating the
 // deleted inclined faces or the old thickness levels inside the flange.
 void SplitRail(Action publish){
  var axial=G.Dist(Scenes.Take(3).SelectMany(list=>list).SelectMany(b=>b.Points)
   .Select(p=>(p-Final.O).Dot(Final.A)).Concat(Final.Ribs.Select(r=>r.X)).Concat(Audit.Transitions.Select(t=>t.X)));
  SplitSolids(Scenes[2],axial.Select(x=>new CutPlane(Final.O+Final.A*x,Final.A,
    Final.Ribs.Any(r=>G.Eq(r.X,x))?"joint":Audit.Transitions.Any(t=>G.Eq(t.X,x))?"rectified":"edge")),publish);
 }
 void SplitSolids(List<Solid> source,IEnumerable<CutPlane> additional,Action publish){
  Phase=Stages[3];
  if(!Cfg.Split){Export(3,source);return;}
  var extra=additional.ToList();
  List<CutPlane> planes;
  var output=BodySplitter.Split(source,extra,out planes);
  Export(3,output);
  File.WriteAllLines(PathOf("split_planes.csv"),new[]{"plane_origin_x_mm,plane_origin_y_mm,plane_origin_z_mm,nx,ny,nz,reason,cuts"}
    .Concat(planes.Select(p=>G.Csv(p.Point.X,p.Point.Y,p.Point.Z,p.Normal.X,p.Normal.Y,p.Normal.Z,p.Reason,p.Cuts))),G.Utf);
  if(extra.Count!=0){
   V o=Final!=null?Final.O:extra[0].Point;
   File.WriteAllLines(PathOf("stations.csv"),new[]{"station_mm,plane_origin_x_mm,plane_origin_y_mm,plane_origin_z_mm,nx,ny,nz,reason"}
    .Concat(extra.Select(p=>G.Csv((p.Point-o).Dot(p.Normal),p.Point.X,p.Point.Y,p.Point.Z,p.Normal.X,p.Normal.Y,p.Normal.Z,p.Reason))),G.Utf);
  }
  Log("전체 분할 평면 "+planes.Count+"개 중 절단 "+planes.Count(p=>p.Cuts>0)+"개 · 바디 "+source.Count+" → "+output.Count+"개");
  if(publish!=null)publish();
 }
 void PublishSplit(Job job,RailPart part){
  G.Require(!stopRequested,"분할 솔리드 저장 중지 요청");
  string staged=job.PathOf("split.prt"),poly=job.PathOf("split.poly");
  job.InvokeNX("split");
  G.Require(HasData(staged)&&HasData(poly)&&HashFile(staged)!=HashFile(part.Source),"재개방한 분할 PRT 또는 경계 정보가 없습니다.");
  var expected=job.Scenes.Last();
  var reopened=Solid.Read(poly);
  SolidProof.MatchBodies(expected,reopened);
  double volume=expected.Sum(b=>b.Vol),actual=reopened.Sum(b=>b.Vol);
  G.Require(Math.Abs(volume-actual)<=Math.Max(.001,volume*1e-6),"분할 PRT 재개방 체적 불일치");
  File.WriteAllLines(job.PathOf("reopened_split.csv"),new[]{"planned_bodies,reopened_bodies,planned_mm3,reopened_mm3",
    G.Csv(expected.Count,reopened.Count,volume,actual)},G.Utf);
  G.Require(!stopRequested,"분할 솔리드 저장 중지 요청");
  part.SplitPrt=MoveSolid(staged,part,"_split.prt");
  part.SplitBodies=reopened;
  job.Log("분할 바디 재개방 검사 통과 · "+reopened.Count+"개   "+part.SplitPrt);
 }
 string MoveSolid(string staged,RailPart part,string ending){
  string stem=Path.GetFileNameWithoutExtension(part.Master);
  for(int n=1;;n++){
   string path=Path.Combine(OutputDir,stem+(n==1?"":"_"+n.ToString(G.CI))+ending);
   if(File.Exists(path)||Directory.Exists(path))continue;
   File.Move(staged,path);return path;
  }
 }
}
}
