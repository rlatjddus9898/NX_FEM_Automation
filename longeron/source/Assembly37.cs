using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
namespace Longeron {
// Treat the supplied journal and its output as immutable. Only child files in
// its signed-off manifest can enter the mesh/CAE pipeline.
internal class RailPart {
 public int Id,Parent,First,Nodes,Quads;
 public Model Orientation;
 public string Master,Name,OriginalStatus,Source,Detail,Info,Reason="",Outcome="",Note="",Work,Prt,Fem;
 public bool Error,Ready;
 public string ComponentDir{get{return Path.IsPathRooted(Master)?Path.GetDirectoryName(Master):"";}}
 public bool Named{get{return Regex.IsMatch(Name+" "+Path.GetFileName(Master??"")+" "+Path.GetFileName(Source??""),"rail|longeron|longern",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant);}}
 public override string ToString(){return "QUAD   ·   "+Path.GetFileName(Fem);}
 public Mesh Display(){
  var mesh=new Mesh{Components=1};
  foreach(var line in File.ReadLines(Path.Combine(Work,"nx_mesh.txt"))){
   var f=line.Split('|');
   if(f[0]=="N")mesh.Nodes.Add(new V(G.D(f[2]),G.D(f[3]),G.D(f[4])));
   if(f[0]=="Q")mesh.Q.Add(new Quad{Id=int.Parse(f[1]),Region="F1",T=G.D(f[3]),Good=true,N=f.Skip(5).Select(int.Parse).ToArray()});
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
 public bool AssemblyFinished;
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
    Master=a[8]!=""?a[8]:a[6],Name=a[4]+" "+a[5]+" "+Path.GetFileName(a[6]),OriginalStatus=a[9],Source=a[14],Detail=a[15],Info=a[16]};
   ids.Add(id,p);rows.Add(p);
  }
  foreach(var p in rows)if(p.First>0&&ids.ContainsKey(p.First)&&p.OriginalStatus=="중복")ids[p.First].Name+=" "+p.Name;
  return rows.OrderBy(p=>p.Id).ToList();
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
 void RunAssembly(Result37 result){
  Phase="3.7 부품 목록 읽기";
  G.Require(InOutput(result.report)&&HasData(result.report),"3.7 실행 내역 없음 • "+result.message);
  bool assembly=string.Equals(Path.GetFileName(result.report),"summary.csv",StringComparison.OrdinalIgnoreCase);
  if(assembly)Parts=ReadAssembly(result.report);
  else{
   G.Require(result.status=="ok"||result.status=="unchanged","3.7 • "+result.message);
   Parts.Add(new RailPart{Id=1,Master=Cfg.Input,Name=Path.GetFileName(Cfg.Input),OriginalStatus="완료",Source=result.output,Detail=result.report,Info=result.message});
  }
  G.Require(Parts.Count>0,"3.7 부품 목록이 비어 있습니다.");
  string output=PathOf("pairs");Directory.CreateDirectory(output);
  var sources=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
  var used=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
  var queue=new List<RailPart>();
  foreach(var p in Parts){
   if(p.OriginalStatus=="중복"||p.OriginalStatus=="순환 참조"){Mark(p,p.OriginalStatus,"최초 번호 "+p.First);continue;}
   if(p.OriginalStatus=="제외"||p.OriginalStatus=="하위 부품만 처리"||p.OriginalStatus=="솔리드 없음"){Mark(p,p.OriginalStatus,p.Info);continue;}
   if(p.OriginalStatus!="완료"&&p.OriginalStatus!="변경 없이 복사"){Mark(p,p.OriginalStatus,p.Info,true);continue;}
   if(assembly&&p.Parent==0){Mark(p,"루트 조립품","하위 부품별 결과 사용");continue;}
   try{
    G.Require(InOutput(p.Source)&&HasData(p.Source)&&p.Source.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase),"3.7 결과 PRT가 없거나 실행 폴더 밖입니다.");
    G.Require(InOutput(p.Detail)&&HasData(p.Detail)&&p.Detail.EndsWith(".csv",StringComparison.OrdinalIgnoreCase),"3.7 상세 CSV 없음");
    if(!sources.Add(Path.GetFullPath(p.Master))){Mark(p,"중복","동일 원본의 결과 재사용");continue;}
    G.Require(used.Add(Path.GetFileName(p.Source)),"3.7 결과 파일명 충돌");
    p.Work=PathOf(Path.Combine("work",p.Id.ToString("D5",G.CI)));Directory.CreateDirectory(p.Work);
    Mark(p,"대기",p.Info);queue.Add(p);
   }catch(Exception ex){Mark(p,"입력 오류",ex.Message,true);}
  }
  Status="형상 분석 중";WaitingForIdealizer=true;
  try{
   WriteAssembly();
   if(queue.Count>0&&!stopRequested&&result.status!="stopped"){
    File.WriteAllLines(PathOf("scan.txt"),queue.Select(p=>p.Id+"|"+p.Source+"|"+p.ComponentDir),G.Utf);
    Log("3.7 정리 완료   /   "+queue.Count+"개 고유 부품 형상 확인");
    try{InvokeNX("scan");}
    catch(Exception ex){Log("NX 경계 추출 중단 • "+ex.Message);}
   }
   int pos=0;
   foreach(var part in queue){
    pos++;
    if(stopRequested||result.status=="stopped"){Mark(part,"미실행","중지 요청",true);continue;}
    Log("["+pos+"/"+queue.Count+"]   "+Path.GetFileName(part.Source));
    try{ProcessRail(part,output);}
    catch(Exception ex){
     Mark(part,"실패",ex.Message,true);
     File.WriteAllText(Path.Combine(part.Work,"failure.log"),ex.ToString(),G.Utf);
    }
    Log(part.Outcome+"   /   "+part.Reason+"   /   "+part.Note);
    Status=pos+" / "+queue.Count+"   ·   "+Completed+"쌍 저장";
    WriteAssembly();
   }
   Failed=Completed==0||Errors!=0||stopRequested||result.status=="error"||result.status=="stopped"||result.status=="partial";
   int review=Parts.Count(p=>p.Outcome.Contains("검토"));
   Status=(stopRequested||result.status=="stopped"?"중지":Completed==0?"생성 결과 없음":Failed?"일부 완료":"완료")+"   ·   "+Completed+"쌍   /   검토 "+review+"건   /   오류 "+Errors+"건";
   AssemblyFinished=true;
   WriteAssembly();Log(Status+"   /   "+output);
  }finally{WaitingForIdealizer=false;}
 }
 void ProcessRail(RailPart p,string output){
  string poly=Path.Combine(p.Work,"source.poly");
  string err=Path.Combine(p.Work,"extract.error");
  if(!HasData(poly)||!File.Exists(Path.Combine(p.Work,"extract.ok"))){
   string text=File.Exists(err)?File.ReadAllText(err):"NX 경계 추출 실패 • nx_runner.log 확인";
   if(p.Named)p.Reason="이름 보완";
   if(!p.Named&&(text.StartsWith("Non-planar")||text.StartsWith("Nonlinear")))Mark(p,"형상 검토",text);
   else Mark(p,"추출 실패",text,true);
   return;
  }
  var job=new Job{Dir=p.Work,Cfg=Cfg.ForPart(poly,p.Work,p.ComponentDir),Update=Update};
  job.Audit.Log=job.Log;
  File.WriteAllText(job.PathOf("settings.json"),new JavaScriptSerializer().Serialize(job.Cfg),G.Utf);
  List<Solid> source;
  try{source=Solid.Read(poly);}catch(Exception ex){Mark(p,"경계 검토",ex.Message,p.Named);return;}
  double? volume=Volume37(p.Detail);
  if(volume.HasValue)G.Require(Math.Abs(source.Sum(o=>o.Vol)-volume.Value)<=Math.Max(.001,volume.Value*.0001),"3.7 정리 후 체적과 추출 체적 불일치");
  else job.Audit.Warn("3.7 체적 정보 없음 • 솔리드 경계와 재구성 체적만 비교");
  Model m=null;string rejected="";
  try{m=Model.Detect(source,job.Log);}catch(InvalidDataException ex){rejected=ex.Message;}
  if(m!=null){
   double width=m.W.Max(w=>w.Widths.Max(t=>Math.Max(t.T,t.U)));
   bool longSection=m.L>=2*width;
   if(!longSection&&!p.Named){Mark(p,"비대상","짧은 단면 • 길이가 최대 폭의 2배 미만");return;}
   p.Reason=(longSection?"형상 우선":"이름 보완")+" · "+m.Angle.ToString("0.###",G.CI)+"° · "+m.L.ToString("0.###",G.CI)+" mm";
   job.Start=job.Final=m;
   p.Orientation=m;
   job.Export(0,source);
   job.Compute(job.Cfg);
  }else{
   if(!p.Named){Mark(p,"비대상 · 확인 가능",rejected);return;}
   p.Reason="이름 보완 · rail / longeron";
   if(!job.Prismatic(source)){
    Mark(p,"메시 검토","이름 일치, 지원 단면 확인 실패 • "+rejected,true);return;
   }
  }
  G.Require(job.Mesh!=null&&!job.Failed&&job.Mesh.Good,"형상 또는 QUAD 품질 검사 미통과 • 부품 보고서 확인");
  p.Nodes=job.Mesh.Nodes.Count;p.Quads=job.Mesh.Q.Count;
  if(stopRequested){Mark(p,"미실행","중지 요청",true);return;}
  string cad=Path.Combine(output,Path.GetFileName(p.Source)),fem=Path.ChangeExtension(cad,".fem");
  G.Require(!File.Exists(cad)&&!File.Exists(fem),"결과 경로 충돌");
  File.Copy(p.Source,cad,false);
  bool ok=false;
  try{
   job.CleanPart=cad;
   job.InvokeNX("pair");
   G.Require(HasData(fem)&&File.Exists(job.PathOf("verified.txt")),"FEM 저장 후 검증 기록 누락");
   string verified=File.ReadAllText(job.PathOf("verified.txt")).Trim();
   G.Require(verified==p.Nodes+"|"+p.Quads+"|"+cad,"저장된 FEM 연결 또는 메시 개수 검증 실패");
   G.Require(HashFile(cad)==HashFile(p.Source),"3.7 원본 결과와 최종 PRT가 다릅니다.");
   ok=true;p.Prt=cad;p.Fem=fem;p.Ready=true;
   Mark(p,job.Audit.Warnings.Count>0?"저장 · 검토":"저장",p.Nodes+" 노드 · "+p.Quads+" QUAD");
  }finally{
   if(!ok)foreach(string file in new[]{fem,cad})if(File.Exists(file))File.Move(file,job.PathOf(Path.GetFileName(file)+".incomplete"));
  }
 }
 string LocalLink(string path,string title){
  if(string.IsNullOrWhiteSpace(path)||!Path.IsPathRooted(path)||!Path.GetFullPath(path).StartsWith(Dir+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)||!HasData(path))return "";
  string address=string.Join("/",Path.GetFullPath(path).Substring(Dir.Length+1).Split(Path.DirectorySeparatorChar).Select(Uri.EscapeDataString));
  return "<a href='"+H(address)+"'>"+H(title)+"</a> ";
 }
 static string Safe(string text){
  text=(text??"").Replace("\r"," ").Replace("\n"," ");
  return "=+-@".Contains(text.TrimStart().FirstOrDefault())?"'"+text:text;
 }
 void WriteAssembly(){
  var csv=new List<string>{"번호,원본 PRT,3.7 처리,선정 이유,판정,결과 PRT,결과 FEM,노드,QUAD,상세"};
  using(var w=new StreamWriter(PathOf("report.html"),false,G.Utf)){
   w.WriteLine(@"<!doctype html><html lang='ko'><meta charset='utf-8'><title>Longeron 2.2 · 조립품 결과</title>
<style>body{font:15px/1.65 'Malgun Gothic',sans-serif;background:#eff3f6;color:#153249}main{max-width:1200px;margin:2em auto;background:white;padding:32px}a,b{color:#006d66}header{border-bottom:2px solid #087975}th,td{text-align:left;vertical-align:top;padding:12px;border-bottom:1px solid #dae6eb;overflow-wrap:anywhere}th{background:#e7f2f4}table{width:100%;border-collapse:collapse}small{color:#46687b}strong{color:#af3e28}</style><main>");
   w.WriteLine("<header><b>NX ASSY 3.7 &nbsp; / &nbsp; LONGERON 2.2</b><h1>"+H(Path.GetFileName(Cfg.Input))+"</h1><h2>"+H(Status)+"</h2></header>");
   w.WriteLine("<p><a href='pairs/'>완료 PRT · FEM 폴더</a> &nbsp; <a href='assembly.csv'>부품별 CSV</a> &nbsp; <a href='idealizer.html'>3.7 원본 실행 결과</a> &nbsp; <a href='run.log'>실행 로그</a></p>");
   w.WriteLine("<p>두 플랜지의 교선, 길이와 폭, 체적을 먼저 확인합니다. 형상만으로 판단하기 어려운 경우 rail 및 longeron 이름을 참조합니다. 3.7의 원본 출력과 추가 계산 파일은 별도 보관합니다.</p>");
   w.WriteLine("<table><tr><th>번호</th><th>설계 부품</th><th>선정 근거</th><th>판정과 상세</th><th>결과</th></tr>");
   foreach(var p in Parts){
    csv.Add(G.Csv(p.Id,Safe(p.Master),Safe(p.OriginalStatus),Safe(p.Reason),Safe(p.Outcome),Safe(p.Prt),Safe(p.Fem),p.Nodes,p.Quads,Safe(p.Note)));
    string tag=p.Error?"strong":"b";
    string details=p.Work==null?"":LocalLink(Path.Combine(p.Work,"report.html"),"메시 검사")+LocalLink(Path.Combine(p.Work,"NX.log"),"NX 기록");
    w.WriteLine("<tr><td>"+p.Id+"</td><td title='"+H(p.Master)+"'>"+H(Path.GetFileName(p.Master))+"<br><small>"+H(p.OriginalStatus)+"</small></td><td>"+H(p.Reason)+"</td><td><"+tag+">"+H(p.Outcome)+"</"+tag+"><br>"+H(p.Note)+"</td><td>"+LocalLink(p.Prt,"PRT")+LocalLink(p.Fem,"FEM")+details+LocalLink(p.Detail,"정리 CSV")+"</td></tr>");
   }
   w.WriteLine("</table><p>최종 PRT는 3.7의 정리 결과와 바이트 단위로 같습니다. 직각화와 분할, 셸 기준면은 부품별 작업 폴더의 STEP과 FEM에 반영합니다. 해석 전 단위와 재질, 두께, 오프셋 및 경계조건을 확인하세요.</p></main></html>");
  }
  File.WriteAllLines(PathOf("assembly.csv"),csv,G.Utf);
 }
}
}
