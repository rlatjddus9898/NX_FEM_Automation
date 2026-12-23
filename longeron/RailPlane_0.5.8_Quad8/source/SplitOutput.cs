using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
namespace Longeron {
partial class Job {
 readonly List<CutPlane> levelPlanes=new List<CutPlane>();
 int NxLevels;
 // The NX cleanup journal records the supporting planes of successful
 // fills before those faces disappear from the subsequent planar scan.
 void ReadNxLevels(string detail){
  string path=detail+".levels";
  if(!File.Exists(path))return;
  var seen=new HashSet<string>();
  foreach(var line in File.ReadLines(path)){
   var a=line.Split('|');int edit;long tag;
   G.Require(a.Length==4,"NX 단차 절단면 기록 형식 오류");
   G.Require(int.TryParse(a[0],out edit)&&edit>0&&edit>=NxLevels&&edit<=NxLevels+1,"NX 단차 번호 오류");
   G.Require(long.TryParse(a[1],out tag)&&tag>0,"NX 단차 면 태그 오류");
   string id="nxlevel:"+edit+"/"+tag;
   G.Require(seen.Add(id),"NX 단차 면 중복");
   levelPlanes.Add(new CutPlane(V.From(a[2]),V.From(a[3]),id));
   NxLevels=edit;
  }
  if(NxLevels>0){
   File.Copy(path,PathOf("nx.levels"));
   Log("NX 단차 채움 "+NxLevels+"곳 · 제거된 절단 기준면 "+levelPlanes.Count+"개 유지");
  }
 }
 // Extend all original support planes through the filled material, including
 // removed ramps and floors. Only the internal partitions follow old heights.
 static IEnumerable<CutPlane> OriginalPlanes(List<Solid> originals){
  for(int i=0;i<originals.Count;i++){
   var faces=originals[i].Faces;
   var seen=new HashSet<int>();
   for(int j=0;j<faces.Count;j++){
    var face=faces[j];
    int id=face.SourceId>0?face.SourceId:j+1;
    if(seen.Add(id))yield return new CutPlane(face.P[0],face.N,"original:"+(i+1)+"/"+id);
   }
  }
 }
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
  var original=OriginalPlanes(Scenes[0]).ToList();
  var output=BodySplitter.Split(source,original.Concat(levelPlanes).Concat(extra),out planes);
  var ids=new Dictionary<string,int>();
  for(int i=0;i<planes.Count;i++)
   foreach(var reason in planes[i].Reason.Split('+'))
    if(reason.StartsWith("original:",StringComparison.Ordinal))ids.Add(reason,i);
  G.Require(ids.Count==original.Count,"원본 분할 기준면 누락");
  File.WriteAllLines(PathOf("original_faces.csv"),new[]{"source_face,plane_id,origin_x,origin_y,origin_z,nx,ny,nz,cuts"}
    .Concat(original.Select(p=>G.Csv(p.Reason,ids[p.Reason]+1,p.Point.X,p.Point.Y,p.Point.Z,p.Normal.X,p.Normal.Y,p.Normal.Z,planes[ids[p.Reason]].Cuts))),G.Utf);
  Log("원본 평면 "+original.Count+"개 전부 반영 · 중복 제외 "+ids.Values.Distinct().Count()+"개");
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
  part.MergedSteps=job.Audit.Merges+job.NxLevels;
  part.OriginalFaces=OriginalPlanes(job.Scenes[0]).Count();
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
