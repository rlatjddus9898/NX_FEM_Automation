using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
namespace Longeron {
// The original journal and its intermediate CAD files remain immutable.
// A FEM run reads the published idealized parts directly.
internal class RailPart {
 public bool Dummy;
 public ReviewScene DummyPreview;
 public int Id,Parent,First,Nodes,Quads,MergedSteps,OriginalFaces;
 public Model Orientation;
 public string ReferenceSummary="";
 public List<Tuple<int,double,double,string>> KeptSteps=new List<Tuple<int,double,double,string>>();
 public List<Solid> Idealized;
 internal string Fingerprint;
 public string Master,Name,OriginalStatus,Source,Detail,Info,Reason="",Outcome="",Note="",Work,Prt,Fem,Rectified,SplitPrt;
 // These are per occurrence. Name also contains aliases for legacy CAD matching.
 public string DisplayName="",InstanceName="",ReferencePath="";
 public bool Suppressed;
 public List<Solid> SplitBodies,FlatBodies;
 public string FlatPrt;
 public int RightWalls;
 public bool Error,Ready;
 public bool Partial{get{return OriginalStatus=="일부 처리"||OriginalStatus=="부분 처리"||string.Equals(OriginalStatus,"partial",StringComparison.OrdinalIgnoreCase);}}
 public string ComponentDir{get{return Path.IsPathRooted(Master)?Path.GetDirectoryName(Master):"";}}
 public bool Named{get{return Regex.IsMatch(Name+" "+Path.GetFileName(Master??"")+" "+Path.GetFileName(Source??""),"rail|longeron|longern",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant);}}
 public override string ToString(){return Dummy?"더미   ·   "+Path.GetFileName(FlatPrt):Fem==null?"PRT   ·   "+Path.GetFileName(Prt):"QUAD   ·   "+Path.GetFileName(Fem);}
 public Mesh Display(){
  var mesh=new Mesh{Components=1};
  foreach(var line in File.ReadLines(Path.Combine(Work,"nx_mesh.txt"))){
   var f=line.Split('|');
   if(f[0]=="N")mesh.Nodes.Add(new V(G.D(f[2]),G.D(f[3]),G.D(f[4])));
   if(f[0]=="Q"){
    G.Require(f.Length==10,"QUAD 면 번호 또는 노드 목록 오류");
    mesh.Q.Add(new Quad{Id=int.Parse(f[1]),Region="F1",T=G.D(f[3]),Offset=G.D(f[4]),Good=true,
     N=f.Skip(5).Take(4).Select(int.Parse).ToArray(),PatchId=int.Parse(f[9])});
   }
  }
  foreach(string line in File.ReadLines(Path.Combine(Work,"quality.csv")).Skip(1)){
   var f=Job.Fields37(line);
   mesh.Q[int.Parse(f[0])-1].Region=f[1];
  }
  G.Require(mesh.Nodes.Count==Nodes&&mesh.Q.Count==Quads&&mesh.Q.All(q=>q.N.Length==4&&q.N.All(i=>i>0&&i<=Nodes)),"메시 표시 데이터 불일치");
  return mesh;
 }
}
partial class Job {
 public List<RailPart> Parts=new List<RailPart>();
 public bool AssemblyFinished,CatalogAssembly;
 public int Completed{get{return Parts.Count(p=>p.Ready);}}
 public int Errors{get{return Parts.Count(p=>p.Error);}}
 internal static string[] Fields37(string line){
  // Original 3.7 safe_cell strips newlines. CSV fields can contain commas and escaped quotes.
  var cells=new List<string>();var b=new StringBuilder();bool quote=false;
  for(int i=0;i<line.Length;i++){
   char c=line[i];
   if(c=='"'){
    if(quote&&i+1<line.Length&&line[i+1]=='"'){b.Append(c);i++;}
    else quote=!quote;
   }else if(c==','&&!quote){cells.Add(b.ToString());b.Clear();}else b.Append(c);
  }
  G.Require(!quote,"3.7 CSV 따옴표 오류");cells.Add(b.ToString());return cells.ToArray();
 }
 internal static List<RailPart> ReadAssembly(string path){
  var rows=new List<RailPart>();int n=0;
  var ids=new Dictionary<int,RailPart>();
  foreach(string line in File.ReadLines(path,Encoding.UTF8)){
   if(line.Length==0)continue;
   var a=Fields37(line);
   G.Require(a.Length==17,"3.7 부품 목록 열 개수 오류");
   if(n++==0){G.Require(a[0]=="번호"&&a[8]=="원본 경로"&&a[9]=="상태"&&a[14]=="출력 PRT"&&a[15]=="상세 CSV","3.7 summary.csv 형식 불일치");continue;}
   int id=int.Parse(a[0],G.CI);
   G.Require(id>0&&!ids.ContainsKey(id),"3.7 부품 번호 오류");
   var p=new RailPart{Id=id,Parent=a[1]==""?0:int.Parse(a[1],G.CI),First=a[10]==""?0:int.Parse(a[10],G.CI),
    DisplayName=OccurrenceText(a[4]),InstanceName=OccurrenceText(a[5]),ReferencePath=OccurrenceText(a[6]),Suppressed=a[7]=="억제",
    Master=a[8]!=""?a[8]:a[6],Name=a[4]+" "+a[5]+" "+a[6].Split('\\','/').Last(),OriginalStatus=a[9],Source=a[14],Detail=a[15],Info=a[16]};
   ids.Add(id,p);rows.Add(p);
  }
  foreach(var p in rows)if(p.First>0&&ids.ContainsKey(p.First)&&p.OriginalStatus=="중복")ids[p.First].Name+=" "+p.Name;
  // Summary rows are written in completion order. The journal assigns IDs
  // while walking GetChildren, before it resolves duplicates and missing files.
  return rows.OrderBy(p=>p.Id).ToList();
 }
 static string OccurrenceText(string value){
  // Reverse safe_cell's spreadsheet prefix only for the in-memory tree.
  if(value.StartsWith("'",StringComparison.Ordinal)){
   string unescaped=value.Substring(1),text=unescaped.TrimStart();
   if(text.Length>0&&"=+-@".IndexOf(text[0])>=0)return unescaped;
  }
  return value;
 }
 static bool HasData(string path){return File.Exists(path)&&new FileInfo(path).Length>0;}
 static double? Volume37(string path){
  double? volume=null;
  foreach(var line in File.ReadLines(path,Encoding.UTF8)){
   if(!line.StartsWith("최종,",StringComparison.Ordinal)&&!line.StartsWith("재열기 확인,",StringComparison.Ordinal))continue;
   var m=Regex.Match(line,@"체적\s+([0-9]+(?:\.[0-9]+)?)\s*mm³");
   if(m.Success)volume=G.D(m.Groups[1].Value);
  }
  return volume;
 }
 static void Mark(RailPart p,string status,string note,bool error=false){
  p.Outcome=status;p.Note=note??"";p.Error=error;
 }
 void ReadCatalog(Result37 result){
  Phase="부품 목록 읽기";
  G.Require(InOutput(result.report)&&HasData(result.report)&&result.report.EndsWith(".csv",StringComparison.OrdinalIgnoreCase),
            "부품 목록을 읽지 못했습니다. "+result.message);
  CatalogAssembly=string.Equals(Path.GetFileName(result.report),"summary.csv",StringComparison.OrdinalIgnoreCase);
  if(CatalogAssembly){
   Parts=ReadAssembly(result.report);
   G.Require(Parts.Any(p=>p.Parent==0&&ComparePart.Matches(Cfg.Input,p.Master)),"등록한 조립품과 부품 목록의 원본이 다릅니다.");
  }else{
   G.Require(result.status=="preview","입력 파일을 읽지 못했습니다. "+result.message);
   Parts.Add(new RailPart{Id=1,Master=Cfg.Input,Name=Path.GetFileName(Cfg.Input),OriginalStatus="미리보기",Detail=result.report,Info=result.message});
  }
  foreach(var p in Parts){
   bool error=p.OriginalStatus=="실패"||p.OriginalStatus=="참조 미해결"||p.OriginalStatus=="미실행";
   Mark(p,p.OriginalStatus,p.Info,error);
  }
  int count=Parts.Count(p=>(!CatalogAssembly||p.Parent!=0)&&p.OriginalStatus=="미리보기");
  Failed=result.status=="error";
  Status="부품 목록   ·   "+count+"개"+(Errors>0?"   /   읽기 오류 "+Errors+"건":"");
  Log(Status);
 }
 void ShowStepResult(RailPart part){
  if(!InOutput(part.Detail)||!File.Exists(part.Detail))return;
  string label=Path.GetFileName(part.Master);
  try{
   string summary="",firstUndo="",classification="";
   foreach(string line in File.ReadLines(part.Detail,Encoding.UTF8)){
    if(!line.StartsWith("모따기")&&!line.StartsWith("최종 평행면 제외")&&!line.StartsWith("단차")&&!line.StartsWith("면 속성")&&
       !line.StartsWith("기준면 통합")&&!line.StartsWith("공통 평면 확인"))continue;
    string[] cells=Fields37(line);
    if(cells.Length!=10)continue;
    if(cells[0]=="단차 결과"){summary=cells[9];Log(label+" · "+summary);}
    if(cells[0]=="단차 순서"||cells[0]=="단차 판정 보류"||cells[0]=="모따기 결과"||cells[0]=="최종 평행면 제외")Log(label+" · "+cells[0]+" · "+cells[9]);
    if(cells[0]=="단차 기준면 선택"||cells[0]=="단차 피처 경고"||cells[0]=="단차 재검사"||cells[0]=="단차 기준면 추가"||cells[0]=="단차 보류 사유")
     Log(label+" · "+cells[0]+" · "+cells[9]);
    if(cells[0]=="기준면 통합"||cells[0]=="공통 평면 확인")Log(label+" · "+cells[9]);
    if(cells[0]=="단차 실행 취소"&&firstUndo=="")firstUndo=cells[9];
    if(cells[0]=="단차 분류"&&classification=="")classification=cells[9];
    if(cells[0]=="면 속성 확인 불가")Log(label+" · "+cells[9]);
   }
   if(!Cfg.FlangeReplace){Log(label+" · Replace Face 옵션 꺼짐");return;}
   if(summary==""){
    if(!part.Error&&HasData(part.Source))Log(label+" · 단차 검사 기록 없음 · 상세 CSV 확인");
    return;
   }
   if(!HasData(part.Source))summary="저장 안 됨 · 임시 편집 · "+summary;
   if(!HasData(part.Source))Log(label+" · "+summary);
   if(firstUndo!="")Log("  첫 실행 취소 · "+firstUndo);
   if(classification!=""&&summary.Contains("단차 후보 0면"))Log("  "+classification);
   if(!(part.Info??"").Contains("단차 후보 "))part.Info=summary+" · "+part.Info;
  }catch(Exception ex){Log(label+" · 단차 기록 표시 실패 · "+ex.Message);}
 }
 void RunAssembly(Result37 result){
  Phase="3.7 부품 목록 읽기";
  G.Require(InOutput(result.report)&&HasData(result.report),"3.7 실행 내역 없음 • "+result.message);
  bool assembly=string.Equals(Path.GetFileName(result.report),"summary.csv",StringComparison.OrdinalIgnoreCase);
  bool selected=Cfg.Targets!=null;
  G.Require(!selected||assembly,"선택 부품별 처리 목록이 없습니다. "+result.message);
  if(assembly)Parts=ReadAssembly(result.report);
  else{
   G.Require(result.status=="ok"||result.status=="unchanged"||result.status=="partial","3.7 • "+result.message);
   Parts.Add(new RailPart{Id=1,Master=Cfg.Input,Name=Path.GetFileName(Cfg.Input),OriginalStatus=result.status=="partial"?"일부 처리":"완료",Source=result.output,Detail=result.report,Info=result.message});
  }
  G.Require(Parts.Count>0,"3.7 부품 목록이 비어 있습니다.");
  if(selected){
   // A checked part may itself be an assembly. Its children are never implicit targets.
   var pending=new HashSet<string>(Cfg.Targets,StringComparer.OrdinalIgnoreCase);
   foreach(var p in Parts)
    G.Require(p.Parent==0&&Path.IsPathRooted(p.Master)&&pending.Remove(Path.GetFullPath(p.Master)),
              "선택한 부품과 처리 목록이 다릅니다. "+p.Master);
   G.Require(pending.Count==0,"선택한 부품의 처리 기록이 누락되었습니다. "+String.Join(", ",pending));
  }
  foreach(var part in Parts)ShowStepResult(part);
  var sources=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
  var queue=new List<RailPart>();
  foreach(var p in Parts){
   if(p.OriginalStatus=="중복"||p.OriginalStatus=="순환 참조"){Mark(p,p.OriginalStatus,"최초 번호 "+p.First);continue;}
   if(p.OriginalStatus=="제외"||p.OriginalStatus=="하위 부품만 처리"||p.OriginalStatus=="솔리드 없음"){Mark(p,p.OriginalStatus,p.Info);continue;}
   if(!p.Partial&&p.OriginalStatus!="완료"&&p.OriginalStatus!="변경 없이 복사"){Mark(p,p.OriginalStatus,p.Info,true);continue;}
   if(assembly&&!selected&&p.Parent==0){Mark(p,"루트 조립품","하위 부품별 결과 사용");continue;}
   try{
    G.Require(InOutput(p.Source)&&HasData(p.Source)&&p.Source.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase),"3.7 결과 PRT가 없거나 실행 폴더 밖입니다.");
    G.Require(InOutput(p.Detail)&&HasData(p.Detail)&&p.Detail.EndsWith(".csv",StringComparison.OrdinalIgnoreCase),"3.7 상세 CSV 없음");
    if(!sources.Add(Path.GetFullPath(p.Master))){Mark(p,"중복","동일 원본의 결과 재사용");continue;}
    PrepareWork(p);
    if(p.Partial)Log("일부 처리 PRT 포함 · "+Path.GetFileName(p.Master)+" · 정리 보고서 확인");
    Mark(p,"대기",p.Info);queue.Add(p);
   }catch(Exception ex){Mark(p,"입력 오류",ex.Message,true);}
  }
  foreach(var p in queue){
   try{
    if(queue.Count(other=>String.Equals(Path.GetFileNameWithoutExtension(other.Master),Path.GetFileNameWithoutExtension(p.Master),StringComparison.OrdinalIgnoreCase))!=1)
      throw new IOException("서로 다른 경로에 같은 부품명이 있어 저장하지 않았습니다. "+p.Master);
    p.Prt=PublishPair(p);p.Ready=true;
   }catch(Exception ex){Mark(p,"저장 실패",ex.Message,true);Log("저장 실패 · "+ex.Message);continue;}
   Mark(p,p.Partial?"일부 정리":p.OriginalStatus,p.Info);
   Log(p.Outcome+" · "+p.Prt);
  }
  AssemblyFinished=true;
  Failed=Completed==0||Errors!=0||stopRequested||result.status=="error"||result.status=="stopped";
  Status=(Failed?"정리 결과 확인":result.status=="partial"||queue.Any(p=>p.Partial)?"일부 정리":"이상화 완료")+" · I_PRT "+Completed+"건 / 오류 "+Errors+"건";
  Log(Status);

 }
 void PrepareWork(RailPart p){
  p.Work=PathOf(Path.Combine("work",p.Id.ToString("D5",G.CI)));
  Directory.CreateDirectory(p.Work);
 }
 void RunFem(string[] inputs){
  var queue=new List<RailPart>();
  foreach(string file in inputs){
   var p=new RailPart{Id=Parts.Count+1,Master=file,Source=file,Name=Path.GetFileName(file),OriginalStatus="이상화 PRT",Reason="FEM 생성"};
   Parts.Add(p);
   try{
    G.Require(HasData(file),"이상화 PRT를 찾을 수 없습니다.");
    p.Fingerprint=HashFile(file);p.Prt=file;
    PrepareWork(p);Mark(p,"대기","");queue.Add(p);
   }catch(Exception ex){Mark(p,"입력 오류",ex.Message,true);}
  }
  RunParts(queue,"ok");
 }
 void RunParts(List<RailPart> queue,string priorStatus){
  string unit=Cfg.RectifiedOnly?"직각화 솔리드":Cfg.SolidOnly?"분할 솔리드":Cfg.CleanupMode==Settings.Chain?"PRT":Cfg.CleanupMode==Settings.Batch?"PRT + FEM":"FEM";
  string scanProblem=null;
  Status="형상 분석 중";WaitingForIdealizer=true;
  try{
   WriteAssembly();
   if(queue.Count>0&&!stopRequested&&priorStatus!="stopped"){
    File.WriteAllLines(PathOf("scan.txt"),queue.Select(p=>p.Id+"|"+p.Source+"|"+p.ComponentDir+
     (Cfg.CleanupMode!=Settings.FemOnly&&Cfg.Promote&&p.Master.EndsWith(".prt",StringComparison.OrdinalIgnoreCase)?"|"+p.Master:"")),G.Utf);
    Log(queue.Count+"개 고유 부품 형상 확인");
    try{InvokeNX("scan");}
    catch(Exception ex){priorStatus="error";scanProblem=ex.Message;Log("NX 경계 추출 중단 • "+scanProblem);}
   }
   int pos=0;
   foreach(var part in queue){
    pos++;
    if(stopRequested||priorStatus=="stopped"){Mark(part,"미실행","중지 요청",true);continue;}
    Log("["+pos+"/"+queue.Count+"]   "+Path.GetFileName(part.Source));
    try{
     if(scanProblem!=null&&!File.Exists(Path.Combine(part.Work,"extract.ok"))&&!File.Exists(Path.Combine(part.Work,"extract.error")))
      Mark(part,"추출 실패",scanProblem,true);
     else ProcessRail(part);
     if(part.Partial&&part.Ready)part.Note+=" · 1차 일부 처리 · "+part.Info;
    }
    catch(Exception ex){
     Mark(part,"실패",ex.Message,true);
     File.WriteAllText(Path.Combine(part.Work,"failure.log"),ex.ToString(),G.Utf);
    }
    Log(part.Outcome+"   /   "+part.Reason+"   /   "+part.Note);
    Status=pos+" / "+queue.Count+"   ·   "+unit+" "+Completed+"건 저장";
    WriteAssembly();
   }
   Failed=Completed==0||Errors!=0||stopRequested||priorStatus=="error"||priorStatus=="stopped"||
          (priorStatus=="partial"&&!queue.Any(p=>p.Partial&&p.Ready));
   int review=Parts.Count(p=>p.Outcome.Contains("검토"));
   Status=(stopRequested||priorStatus=="stopped"?"중지":Completed==0?"완료 결과 없음":Failed?"일부 완료":"완료")+"   ·   "+unit+" "+Completed+"건   /   검토 "+review+"건   /   오류 "+Errors+"건";
   AssemblyFinished=true;
   WriteAssembly();Log(Status+"   /   "+OutputDir);
  }finally{WaitingForIdealizer=false;}
 }
 void ProcessRail(RailPart p){
  string poly=Path.Combine(p.Work,"source.poly");
  string err=Path.Combine(p.Work,"extract.error");
  bool femOnly=Cfg.CleanupMode==Settings.FemOnly,selected=Cfg.Targets!=null||(!femOnly&&Parts.Count==1&&p.Parent==0);
  string map=Path.Combine(p.Work,"shell.map");
  var job=new Job{Dir=p.Work,Cfg=Cfg.ForPart(poly,p.Work,p.ComponentDir),Update=Update};
  job.Audit.Log=job.Log;
  if(!femOnly){job.ReadNxLevels(p.Detail);p.MergedSteps=job.NxLevels;}
  if(!File.Exists(Path.Combine(p.Work,"extract.ok"))||(!HasData(poly)&&!(femOnly&&File.Exists(map)))){
   string text=File.Exists(err)?File.ReadAllText(err):"NX 형상 추출 실패 • nx_runner.log 확인";
   if(selected)p.Reason="직접 선택";
   else if(p.Named&&!femOnly)p.Reason="이름 보완";
   bool curved=!femOnly&&(text.Contains("Non-planar")||text.Contains("Nonlinear"));
   if(curved&&(selected||p.Named)&&Cfg.CleanupMode==Settings.Chain&&!Cfg.Fem&&!Cfg.RectifiedOnly&&!stopRequested){
    string reason="잔여 곡면 · 원본에서 더미 재구성";
    Log(reason+" · "+text);
    var cfg=Cfg.ForPart(p.Master,p.Work,p.ComponentDir);
    cfg.Dummy=true;
    var retry=new Job{Dir=p.Work,Cfg=cfg,Update=Update};
    var result=new DummyResult{Part=p};
    p.Dummy=true;
    try{
     ProcessDummy(retry,result);
     p.Reason=reason;
     p.Note="더미 전환 · 분할 및 FEM 미실행 · "+p.Note;
     p.Outcome="더미 "+p.Outcome;
    }catch(Exception ex){
     throw new InvalidDataException(text+" · 더미 재시도 실패 · "+Phase+" · "+ex.Message,ex);
    }
    return;
   }
   if(curved)text="NX 단차 채움 "+p.MergedSteps+"곳 · 잔여 곡면 또는 곡선으로 평면 분할 불가 · 보고서의 1차 정리 PRT 확인 · "+text;
   if(curved&&!selected&&!p.Named)Mark(p,"형상 검토",text);
   else Mark(p,"추출 실패",text,true);
   return;
  }
  p.KeptSteps=job.Audit.KeptSteps;
  if(p.Partial)job.Audit.Warn("NX 1차 일부 처리 · 저장된 부품을 검증 후 계속합니다. "+p.Info);
  if(HasData(job.PathOf("role.warning")))job.Audit.Warn(File.ReadAllText(job.PathOf("role.warning"),Encoding.UTF8));
  File.WriteAllText(job.PathOf("settings.json"),new JavaScriptSerializer().Serialize(job.Cfg),G.Utf);
  if(femOnly){
   // Stored split sheets are authoritative. Never re-run the idealizer on an _i.prt.
   double? volume=null;
   if(File.Exists(map)){
    job.Shell=Shell.Read(map);p.Reason="PRT에 저장된 분할 면";
    if(File.Exists(poly))volume=Solid.Read(poly).Sum(x=>x.Vol);
   }else{
    var original=Solid.Read(poly);
    volume=original.Sum(x=>x.Vol);
    p.Reason="구버전 PRT · FEM에서만 면 분할";job.Audit.Warn(p.Reason);
    try{p.Orientation=Model.Detect(original,job.Log);}
    catch(InvalidDataException){job.Shell=ConstantSection(original,job.Cfg);}
    if(p.Orientation!=null)job.Shell=Shell.Create(p.Orientation,p.Orientation.Stations(job.Cfg,job.Audit),job.Cfg,job.Audit);
    G.Require(job.Shell!=null,"지원하지 않는 구버전 단면입니다. 설계 PRT로 이상화를 먼저 실행하세요.");
    job.Shell.Write(map);
   }
   p.ReferenceSummary=job.ReferenceText();
   p.Idealized=job.Shell.Geometry();
   GenerateFem(job,p,volume);
   return;
  }
  List<Solid> source;
  try{source=Solid.Read(poly);}catch(InvalidDataException ex){Mark(p,"경계 검토",ex.Message,selected||p.Named);return;}
  double? cleanVolume=Volume37(p.Detail);
  if(cleanVolume.HasValue)G.Require(Math.Abs(source.Sum(o=>o.Vol)-cleanVolume.Value)<=Math.Max(.001,cleanVolume.Value*.0001),"3.7 정리 후 체적과 추출 체적 불일치");
  else job.Audit.Warn("3.7 체적 정보 없음 • 솔리드 경계와 재구성 체적만 비교");
  Model m=null;string rejected="";
  try{m=Model.Detect(source,job.Log,job.Cfg.Flatten&&job.Cfg.Replace&&!Cfg.RectifiedOnly);}catch(InvalidDataException ex){rejected=ex.Message;m=job.PartialWidth(source);}
  if(m!=null){
   double width=m.W.Max(w=>w.Widths.Max(t=>Math.Max(t.T,t.U)));
   bool longSection=m.L>=2*width;
   if(!selected&&!longSection&&!p.Named){Mark(p,"비대상","짧은 단면 • 길이가 최대 폭의 2배 미만");return;}
   p.Reason=(selected?"직접 선택":longSection?"형상 우선":"이름 보완")+" · "+m.Angle.ToString("0.###",G.CI)+"° · "+m.L.ToString("0.###",G.CI)+" mm";
   job.Start=job.Final=m;
   p.Orientation=m;
   job.Export(0,source);
   job.Compute(job.Cfg,()=>PublishRectified(job,p),()=>PublishSplit(job,p),()=>PublishFlat(job,p));
  }else{
   if(!selected&&!p.Named){Mark(p,"비대상 · 확인 가능",rejected);return;}
   p.Reason=selected?"직접 선택":"이름 보완 · rail / longeron";
   var local=job.DirectWalls(source);
   if(local!=null){
    job.Export(0,source);
    job.ExportLocal(local,()=>PublishRectified(job,p),()=>PublishFlat(job,p),()=>PublishSplit(job,p));
    if(!Cfg.SolidOnly){Mark(p,"솔리드 저장 · 셸 검토",job.Status,true);return;}
   }else if(Cfg.RectifiedOnly){Mark(p,"형상 검토","두께 전이부 인식 실패 • "+rejected,true);return;}
   else if(!job.Prismatic(source,()=>PublishSplit(job,p),()=>PublishFlat(job,p))){
    if(Cfg.Split&&(selected||p.Named)){
     job.Audit.Warn("단면 미인식 · 단차 변경 없이 기존 평면으로 분할 • "+rejected);
     job.Export(0,source);
     if(job.NxLevels>0){job.Export(2,source);PublishFlat(job,p);}
     job.SplitSolids(source,new CutPlane[0],()=>PublishSplit(job,p));
    }
    if(!Cfg.SolidOnly||!HasData(p.SplitPrt)){
     Mark(p,"형상 검토",(HasData(p.SplitPrt)?"바디만 분할 · ":"")+"지원 단면 확인 실패 • "+rejected,true);return;
    }
   }
  }
  if(Cfg.SolidOnly){
   G.Require(HasData(Cfg.RectifiedOnly?p.Rectified:p.SplitPrt),"솔리드 PRT 재개방 검증 기록이 없습니다.");
   p.Ready=true;
   Mark(p,job.Audit.Warnings.Count>0?"저장 · 검토":"저장",Cfg.RectifiedOnly?"직각화 솔리드 · 수직면 "+job.Audit.Ramps+"곳":
    "단차 통합 "+p.MergedSteps+"곳 · 분할 바디 "+p.SplitBodies.Count+"개"+(job.Start==null&&job.Shell==null?(job.localWalls.Count>0?" · 국부 직각벽 "+job.localWalls.Count+"곳":" · 단면 미인식으로 단차 유지"):""));
   return;
  }
  G.Require(job.Shell!=null&&job.Mesh==null&&!job.Failed,"이상화한 분할 면 생성 실패");
  if(stopRequested){Mark(p,"미실행","중지 요청",true);return;}
  p.Idealized=job.Shell.Geometry();
  p.ReferenceSummary=job.ReferenceText();
  job.Shell.Write(map);
  string staged=job.PathOf("idealized.prt");
  job.InvokeNX("publish");
  G.Require(HasData(staged)&&HashFile(staged)!=HashFile(p.Source),"분할 면이 반영된 PRT를 확인할 수 없습니다.");
  if(stopRequested){Mark(p,"미실행","중지 요청",true);return;}
  string cad=AvailablePath(p.Source,false);
  File.Move(staged,cad);
  p.Prt=cad;
  job.Log("이상화 PRT 저장   "+cad);
  if(Cfg.CleanupMode==Settings.Batch){
   p.Fingerprint=HashFile(cad);
   job.Cfg.Stage=5;
   try{
    job.Shell=Shell.Read(map);
    GenerateFem(job,p,job.Final==null?source.Sum(x=>x.Vol)+job.Audit.AddedVolume:job.Final.Vol);
   }catch{
    // Quarantine only an altered PRT that this batch just created. Never move a user input.
    if(File.Exists(cad)&&HashFile(cad)!=p.Fingerprint){
     File.Move(cad,job.PathOf("modified.prt.incomplete"));p.Prt=null;
    }
    throw;
   }
  }else{
   p.Ready=true;
   Mark(p,job.Audit.Warnings.Count>0||p.KeptSteps.Count>0?"저장 · 검토":"저장","단차 통합 "+p.MergedSteps+"곳 · 직각벽 "+p.RightWalls+"곳 · "+(p.SplitBodies==null?"":"분할 바디 "+p.SplitBodies.Count+"개 · ")+"분할 면 "+job.Shell.Patches.Count+"개 · "+p.ReferenceSummary+(p.KeptSteps.Count>0?" · 보존 "+p.KeptSteps.Count+"곳":""));
  }
 }
 void PublishRectified(Job job,RailPart part){
  G.Require(!stopRequested,"직각화 저장 중지 요청");
  string staged=job.PathOf("rectified.prt"),poly=job.PathOf("rectified.poly");
  job.InvokeNX("rectify");
  G.Require(HasData(staged)&&HasData(poly)&&HashFile(staged)!=HashFile(part.Source),
    "재개방한 직각화 솔리드 또는 경계 정보가 없습니다.");
  var reopened=Solid.Read(poly);
  SolidProof.MatchBodies(job.Scenes[1],reopened);
  var records=job.localWalls.Count>0?job.InspectLocal(reopened):SolidProof.Inspect(job.Start,job.Squared,job.WidthStock??job.Scenes[0],reopened,job.Audit.Transitions);
  File.WriteAllLines(job.PathOf("reopened_solid.csv"),records,G.Utf);
  G.Require(!stopRequested,"직각화 저장 중지 요청");
  part.Rectified=MoveSolid(staged,part,"_rectified.prt");
  job.Log("직각화 솔리드 재개방 검사 통과 · 수직면 "+job.Audit.Ramps+"곳   "+part.Rectified);
 }
 string AvailablePath(string input,bool fem){
  string name=Path.GetFileNameWithoutExtension(input);
  string stem=fem?name:name.Substring(0,name.Length-2);
  for(int i=1;;i++){
   string suffix=i==1?"":"_"+i.ToString(G.CI);
   string candidate=Path.Combine(OutputDir,stem+suffix+(fem?".fem":"_i.prt"));
   if(File.Exists(candidate)||Directory.Exists(candidate))continue;
   string pair=Path.ChangeExtension(candidate,".fem");
   if(!fem&&(File.Exists(pair)||Directory.Exists(pair)))continue;
   return candidate;
  }
 }
 void GenerateFem(Job job,RailPart p,double? volume){
  G.Require(!stopRequested,"중지 요청");
  G.Require(HashFile(p.Prt)==p.Fingerprint,"읽는 중에 PRT가 변경되었습니다. 다시 실행하세요.");
  job.Mesh=Mesh.Generate(job.Shell,job.Cfg,job.Audit);
  Deck.Save(job.Dir,job.Mesh,job.Cfg);
  p.Nodes=job.Mesh.Nodes.Count;p.Quads=job.Mesh.Q.Count;
  double shellVolume=job.Mesh.Q.Sum(q=>q.T*q.Area);
  bool validVolume=!volume.HasValue||(volume.Value>0&&Math.Abs(G.Pct(volume.Value,shellVolume))<=job.Cfg.ShellTol+G.E);
  bool passed=job.Mesh.Good&&p.Nodes>0&&p.Quads>0&&validVolume;
  File.WriteAllText(job.PathOf("fem.html"),"<!doctype html><html lang='ko'><meta charset='utf-8'><title>FEM 검사</title><h1>"+H(Path.GetFileName(p.Prt))+"</h1><p>메시 검사 "+(passed?"통과":"실패")+" · "+p.Nodes+" 노드 · "+p.Quads+" QUAD · 접합 "+job.Mesh.Joined+"곳 · 미접합 "+job.Mesh.Unpaired+"곳</p><p>솔리드 체적 "+VText(volume)+" · 셸 등가 체적 "+VText(shellVolume)+"</p><a href='quality.csv'>요소 품질</a> · <a href='interfaces.csv'>접합 내역</a></html>",G.Utf);
  G.Require(passed,"QUAD 품질, 접합 또는 셸 등가 체적 검사 미통과 • 부품 보고서 확인");
  G.Require(!stopRequested,"중지 요청");
  string fem=Cfg.CleanupMode==Settings.Batch?Path.ChangeExtension(p.Prt,".fem"):AvailablePath(p.Prt,true);
  job.CleanPart=p.Prt;
  job.StagedFem=job.PathOf(Path.GetFileName(fem));
  job.InvokeNX("pair");
  G.Require(HasData(job.StagedFem)&&HasData(job.PathOf("verified.txt")),"FEM 저장 후 검증 기록 누락");
  string verified=File.ReadAllText(job.PathOf("verified.txt")).Trim();
  G.Require(verified==p.Nodes+"|"+p.Quads+"|"+p.Prt,"저장된 FEM 연결 또는 메시 개수 검증 실패");
  G.Require(HashFile(p.Prt)==p.Fingerprint,"FEM 생성 중에 PRT가 변경되었습니다. PRT를 확인하세요.");
  G.Require(!stopRequested,"중지 요청");
  File.Move(job.StagedFem,fem);
  p.Fem=fem;p.Ready=true;
  Mark(p,job.Audit.Warnings.Count>0||p.KeptSteps.Count>0?"저장 · 검토":"저장",p.Nodes+" 노드 · "+p.Quads+" QUAD");
  job.Log("FEM 저장   "+fem);
 }
 string LocalLink(string path,string title){
  if(string.IsNullOrWhiteSpace(path)||!Path.IsPathRooted(path)||!HasData(path))return "";
  string file=Path.GetFullPath(path),address;
  if(file.StartsWith(Dir+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))
   address=string.Join("/",file.Substring(Dir.Length+1).Split(Path.DirectorySeparatorChar).Select(Uri.EscapeDataString));
  else if(string.Equals(Path.Combine(OutputDir,Path.GetFileName(file)),file,StringComparison.OrdinalIgnoreCase))
   address="../"+Uri.EscapeDataString(Path.GetFileName(file));
  else return "";
  return "<a href='"+H(address)+"'>"+H(title)+"</a> ";
 }
 static string Safe(string text){
  text=(text??"").Replace("\r"," ").Replace("\n"," ");
  return "=+-@".Contains(text.TrimStart().FirstOrDefault())?"'"+text:text;
 }
 void WriteAssembly(){
  var csv=new List<string>{"번호,원본 PRT,3.7 처리,선정 이유,판정,결과 PRT,결과 FEM,노드,QUAD,상세,직각화 PRT,분할 PRT,분할 바디 수,단차 통합 수,원본 면 수,단차 처리 PRT,축 방향 직각벽 수"};
  using(var w=new StreamWriter(PathOf("report.html"),false,G.Utf)){
   w.WriteLine(@"<!doctype html><html lang='ko'><meta charset='utf-8'><title>RailPlane 0.3.2 · 부품별 결과</title>
<style>body{font:15px/1.65 'Malgun Gothic',sans-serif;background:#eff3f6;color:#153249}main{max-width:1200px;margin:2em auto;background:white;padding:32px}a,b{color:#006d66}header{border-bottom:2px solid #087975}th,td{text-align:left;vertical-align:top;padding:12px;border-bottom:1px solid #dae6eb;overflow-wrap:anywhere}th{background:#e7f2f4}table{width:100%;border-collapse:collapse}small{color:#46687b}strong{color:#af3e28}</style><main>");
   w.WriteLine("<header><b>RAILPLANE 0.3.2</b><h1>"+H(Path.GetFileName(Cfg.Input))+"</h1><h2>"+H(Status)+"</h2></header>");
   w.WriteLine("<p><a href='../'>결과 폴더</a> &nbsp; <a href='assembly.csv'>부품별 CSV</a> &nbsp; "+LocalLink(PathOf("idealizer.html"),"원본 처리 기록")+" &nbsp; <a href='run.log'>실행 로그</a></p>");
   w.WriteLine(Cfg.CleanupMode==Settings.FemOnly?"<p>이상화 PRT에서 분할 면을 읽어 QUAD 메시와 접합을 검사합니다.</p>":
               Cfg.Targets!=null?"<p>선택한 부품 "+Cfg.Targets.Length+"개의 형상과 체적을 확인하고 이상화합니다.</p>":
               "<p>두 플랜지의 교선, 길이와 폭, 체적을 먼저 확인합니다. 형상만으로 판단하기 어려운 경우 rail 및 longeron 이름을 참조합니다.</p>");
   if(Cfg.CleanupMode!=Settings.FemOnly)
    w.WriteLine("<p>NX 단차 처리 "+Cfg.NxStepText+" · 후속 단차 제거 "+Cfg.MergeText+" · 셸 기준면 "+new[]{"Inner Surface","Mid Surface","Auto"}[Cfg.Reference]+"</p>");
   w.WriteLine("<table><tr><th>번호</th><th>설계 부품</th><th>선정 근거</th><th>판정과 상세</th><th>결과</th></tr>");
   foreach(var p in Parts){
    csv.Add(G.Csv(p.Id,Safe(p.Master),Safe(p.OriginalStatus),Safe(p.Reason),Safe(p.Outcome),Safe(p.Prt),Safe(p.Fem),p.Nodes,p.Quads,Safe(p.Note),Safe(p.Rectified),Safe(p.SplitPrt),p.SplitBodies==null?0:p.SplitBodies.Count,p.MergedSteps,p.OriginalFaces,Safe(p.FlatPrt),p.RightWalls));
    string tag=p.Error?"strong":"b";
    string details=p.Work==null?"":LocalLink(Path.Combine(p.Work,"report.html"),"형상 검사")+LocalLink(Path.Combine(p.Work,"fem.html"),"메시 검사")+LocalLink(Path.Combine(p.Work,"NX.log"),"NX 기록");
    if(p.Work!=null&&(!p.Ready||p.Dummy)&&Cfg.CleanupMode!=Settings.FemOnly&&InOutput(p.Source))details+=LocalLink(p.Source,"1차 정리 PRT");
    if(p.Work!=null)details+=LocalLink(Path.Combine(p.Work,"reopened_flat.csv"),"단차 처리 검증")+LocalLink(Path.Combine(p.Work,"reopened_walls.csv"),"최종 직각벽 검사")+LocalLink(Path.Combine(p.Work,"nx.levels"),"1차 단차 기준면")+LocalLink(Path.Combine(p.Work,"original_faces.csv"),"원본 면별 절단 결과")+LocalLink(Path.Combine(p.Work,"split_planes.csv"),"바디 절단 평면")+LocalLink(Path.Combine(p.Work,"reopened_split.csv"),"분할 재개방 검사")+LocalLink(Path.Combine(p.Work,"reopened_solid.csv"),"솔리드 재개방 검사")+LocalLink(Path.Combine(p.Work,"kept_steps.csv"),"보존 위치")+LocalLink(Path.Combine(p.Work,"shell_planes.csv"),"분할 평면")+LocalLink(Path.Combine(p.Work,"thickness.csv"),"국부 두께");
    string kept=p.KeptSteps.Count==0?"":"<details open><summary>보존한 영역 "+p.KeptSteps.Count+"곳</summary>"+
      string.Join("<br>",p.KeptSteps.Take(10).Select(t=>"F"+(t.Item1+1)+"  "+G.F(t.Item2)+" ~ "+G.F(t.Item3)+" mm · "+H(t.Item4)))+"</details>";
    w.WriteLine("<tr><td>"+p.Id+"</td><td title='"+H(p.Master)+"'>"+H(Path.GetFileName(p.Master))+"<br><small>"+H(p.OriginalStatus)+"</small></td><td>"+H(p.Reason)+"</td><td><"+tag+">"+H(p.Outcome)+"</"+tag+"><br>"+H(p.Note)+kept+"</td><td>"+LocalLink(p.FlatPrt,p.Dummy?"더미 PRT":"단차 처리 솔리드 PRT")+LocalLink(p.SplitPrt,"분할 바디 PRT")+LocalLink(p.Rectified,"직각화 중간 PRT")+LocalLink(p.Prt,"이상화 PRT")+LocalLink(p.Fem,"FEM")+details+LocalLink(p.Detail,"정리 CSV")+"</td></tr>");
   }
   w.WriteLine(Cfg.SolidOnly&&!Cfg.RectifiedOnly?"</table><p>분할 PRT에서 솔리드를 확인하세요. 셸과 FEM은 생성하지 않았습니다.</p></main></html>":Cfg.RectifiedOnly?"</table><p>직각화 직후의 솔리드만 저장했습니다. 조립용 단차 통합, 면 분할과 FEM은 수행하지 않았습니다.</p></main></html>":"</table><p>이상화 PRT에 분할한 셸 면을 저장합니다. 구버전 PRT의 면 분할은 FEM 계산에만 적용합니다. 해석 전 단위와 재질, 두께, 오프셋 및 경계조건을 확인하세요.</p></main></html>");
  }
  File.WriteAllLines(PathOf("assembly.csv"),csv,G.Utf);
 }
}
}
