using System;
using System.IO;
using System.Linq;
using System.Net;
using System.Text;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Collections.Generic;
using System.Web.Script.Serialization;
namespace Longeron {
partial class Job {
 const string JournalHash="68fd21517caabdbde79a0179ac954989d1156ec705ed5fd9d8f1b7bab6e20215";
 static string HashFile(string f){
  using(var input=File.OpenRead(f))using(var sha=SHA256.Create())return BitConverter.ToString(sha.ComputeHash(input)).Replace("-","").ToLowerInvariant();
 }
 sealed class Metrics {
  public double? before_mm3{get;set;} public double? after_mm3{get;set;}
  public int holes{get;set;} public int blends{get;set;} public int engravings{get;set;}
  public string[] notes{get;set;}
 }
 sealed class Result37 {
  public string status{get;set;} public string message{get;set;}
  public string output{get;set;} public string report{get;set;} public string review{get;set;}
  public Metrics metrics{get;set;}
 }
 string CleanPart;
 public string ReviewIndex;
 double? CleanVolume;
 public volatile bool WaitingForIdealizer;
 volatile bool stopRequested;
 public void StopIdealizer(){
  if(!WaitingForIdealizer)return;
  File.WriteAllText(PathOf("job.json.stop"),"stop");
  stopRequested=true;
 }
 void Watch(Process p){
  string previous="";
  var json=new JavaScriptSerializer();
  WaitingForIdealizer=true;
  try{
   while(!p.WaitForExit(500)){
    // Progress snapshots can be replaced while we read them. Only the final result is authoritative.
    string line=null;
    try{
     string progress=PathOf("job.json.progress.json");
     if(!File.Exists(progress))continue;
     string snap;
     using(var f=new FileStream(progress,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete))
      using(var r=new StreamReader(f,Encoding.UTF8))snap=r.ReadToEnd();
     var data=json.Deserialize<Dictionary<string,string>>(snap);
     string stage,file;
     if(data!=null&&data.TryGetValue("stage",out stage)&&data.TryGetValue("file",out file))
      line="3.7   /   "+file+"   ·   "+stage;
    }catch(IOException){}catch(UnauthorizedAccessException){}catch(ArgumentException){}catch(InvalidOperationException){}
    if(line!=null&&previous!=line){previous=line;if(Update!=null)Update(line);}
   }
  }finally{WaitingForIdealizer=false;}
 }
 static string H(string s){return WebUtility.HtmlEncode(s??"");}
 static string VText(double? v){return v.HasValue?v.Value.ToString("N3",G.CI)+" mm³":"미측정";}
 bool InOutput(string file){
  if(string.IsNullOrWhiteSpace(file)||!Path.IsPathRooted(file))return false;
  return Path.GetFullPath(file).StartsWith(PathOf("idealizer")+Path.DirectorySeparatorChar,
    Path.DirectorySeparatorChar=='\\'?StringComparison.OrdinalIgnoreCase:StringComparison.Ordinal);
 }
 string Link37(string path,string ext,string name){
  if(!InOutput(path)||!File.Exists(path)||!string.Equals(Path.GetExtension(path),ext,StringComparison.OrdinalIgnoreCase))return "";
  string rel=Path.GetFullPath(path).Substring(Dir.Length+1);
  return "<p><a href='"+H(string.Join("/",rel.Split(Path.DirectorySeparatorChar).Select(Uri.EscapeDataString)))+"'>"+H(name)+" · "+H(Path.GetFileName(path))+"</a></p>";
 }
 void WriteResult37(Result37 result){
  var m=result.metrics;
  using(var w=new StreamWriter(PathOf("idealizer.html"),false,G.Utf)){
   w.WriteLine(@"<!doctype html><html lang='ko'><meta charset='utf-8'><title>Longeron · NX ASSY 3.7</title>
<style>body{font:16px/1.7 'Malgun Gothic',sans-serif;color:#153448;background:#eaf0f4}main{max-width:780px;margin:2em auto;background:white;padding:32px}a,b{color:#006d66}small{color:#4b6173}section{padding:14px;background:#eef8f6;white-space:pre-wrap;overflow-wrap:anywhere}</style><main>");
   w.WriteLine("<b>LONGERON &nbsp; / &nbsp; NX ASSY IDEALIZER 3.7</b><h1>"+H(Path.GetFileName(Cfg.Input))+"</h1>");
   w.WriteLine("<section><b>"+H(result.status)+"</b> &nbsp; "+H(result.message)+"</section>");
   w.WriteLine("<p>NX ASSY 3.7 · 홀 Ø "+Cfg.Hole+" mm · 블렌드 R "+Cfg.Blend+" mm · 음각 깊이 "+Cfg.Engraving+" mm · 모따기 전체 · 플랜지 단차 "+Cfg.FlangeInfo+"</p>");
   if(m!=null){
    w.WriteLine("<h2>"+(Cfg.CleanupMode==Settings.Preview?"미리보기 후보":"정리 기록")+"</h2><p>홀 "+m.holes+"개 · 블렌드 "+m.blends+"그룹 · 음각 "+m.engravings+"개</p>");
    if(Cfg.CleanupMode!=Settings.Preview)w.WriteLine("<p>정리 전 "+VText(m.before_mm3)+" → 정리 후 "+VText(m.after_mm3)+"<br>변화량 "+VText(m.after_mm3-m.before_mm3)+"</p>");
    foreach(var note in m.notes??new string[0])w.WriteLine("<p>"+H(note)+"</p>");
   }
   w.WriteLine("<h2>실행 자료</h2>"+Link37(result.report,".csv","정리 내역")+Link37(result.output,".prt","정리 PRT")+Link37(result.review,".nxcmp","비교 자료"));
   w.WriteLine("<p><a href='idealizer/'>정리 폴더</a> &nbsp; <a href='job.json.result.json'>응답 JSON</a> &nbsp; <a href='run.log'>실행 기록</a></p><small>홀과 블렌드 정리 결과는 정리 폴더의 PRT와 CSV에서 확인하세요.</small></main></html>");
  }
 }
 void RunIdealizer(){
  Phase="NX ASSY Idealizer 3.7";
  var s=Cfg;
  var json=new JavaScriptSerializer();
  string dest=PathOf("idealizer");
  Directory.CreateDirectory(dest);
  bool preview=s.CleanupMode==Settings.Preview;
  bool promote=s.Promote&&s.Input.EndsWith(".prt",StringComparison.OrdinalIgnoreCase)&&!preview;
  var req=new Dictionary<string,object>{
   {"input",s.Input},{"output_dir",dest},{"reference_dir",s.ReferenceDir},{"workers",1},
   {"flange_replace_mm",preview||!s.FlangeReplace?0:10},{"flange_all_parallel",!preview&&s.FlangeReplace&&s.AllParallel},{"hole_mm",s.Hole},{"blend_mm",s.Blend},{"engraving_mm",s.Engraving},{"engraving_mode","recessed"},
   {"step_policy",s.StepMode},{"step_unlimited",s.NxUnbounded},{"curved_outer",s.CurvedOuter},
   {"step_mm",s.NxStepMm},{"promote",promote},{"preview",preview},{"exclude_text",s.Exclude}
  };
  if(s.Catalog||s.Targets!=null){
   // Keep reference_dir anchored to the loaded assembly, even if the first
   // selected component is in a subfolder or another mounted directory.
   req["selection"]=s.Catalog?"catalog":"checked";
   req["assembly"]=s.Input;
   req["inputs"]=s.Targets??new[]{s.Input};
   req["input"]=s.Catalog?s.Input:s.Targets[0];
   req["exclude_text"]="";
  }
  File.WriteAllText(PathOf("job.json"),json.Serialize(req),G.Utf);
  if(s.Targets!=null)Log("선택 부품 "+s.Targets.Length+"개만 이상화합니다.");
  Log("NX ASSY 3.7   /   "+(s.Catalog?"부품 목록 및 입력 형상":preview?"후보만 검사":promote?"New Idealized Part → Promote":"복사본 또는 STEP 가져오기")+"   /   플랜지 Replace Face "+s.FlangeInfo);
  Log("NX ASSY 3.7 · 0.5.8 Thermal 저널 실행 · SHA-256 "+JournalHash);
  InvokeNX("idealizer");
  Phase="3.7 결과 확인";
  string filename=PathOf("job.json.result.json");
  G.Require(File.Exists(filename),"3.7 결과 파일이 없습니다. NX Open Python 환경과 nx_runner.log를 확인하세요.");
  var result=json.Deserialize<Result37>(File.ReadAllText(filename,Encoding.UTF8));
  G.Require(result!=null&&!string.IsNullOrEmpty(result.status),"3.7 응답 형식 오류");
  {
   string receipt=PathOf("job.json.selection");
   G.Require(File.Exists(receipt)&&File.ReadAllText(receipt)==HashFile(PathOf("job.json")),"실행 설정과 저널 실행 기록이 일치하지 않습니다.");
  }
  Log("3.7   /   "+result.status+"   /   "+result.message);
  if(InOutput(result.review)&&Path.GetFileName(result.review)=="review.nxcmp")ReviewIndex=result.review;
  if(result.status=="partial")Log(s.Catalog?"일부 참조를 읽지 못했습니다. 읽은 부품은 선택할 수 있습니다.":"부분 처리 • 잔여 형상과 경고를 정리 CSV에서 확인하세요.");
  WriteResult37(result);
  if(s.AssemblyRun){RunAssembly(result);return;}
  G.Require(!stopRequested&&result.status!="stopped","사용자 중지 요청으로 후속 처리를 중단했습니다. 저장된 결과는 유지됩니다.");
  if(s.Catalog){ReadCatalog(result);return;}
  G.Require(preview?result.status=="preview":result.status=="ok"||result.status=="unchanged"||result.status=="partial",
   "3.7 결과 "+result.status+" • "+result.message+" • 정리 보고서 확인");
  G.Require(InOutput(result.report)&&File.Exists(result.report)&&new FileInfo(result.report).Length>0&&
    Path.GetExtension(result.report).Equals(".csv",StringComparison.OrdinalIgnoreCase),"3.7 정리 CSV를 확인할 수 없습니다.");
  if(preview){Status="후보 검사 완료";Log(Status+"   /   idealizer.html");return;}
  if(result.status=="partial")Audit.Warn("NX 일부 처리 · "+result.message);
  G.Require(InOutput(result.output),"저장된 3.7 결과 PRT가 없습니다. 제외어와 CSV를 확인하세요.");
  if(Directory.Exists(result.output)){
   G.Require(s.StopAfterCleanup,"PRT 조립품을 선택하세요.");
   G.Require(Directory.GetFiles(result.output,"*_i.prt",SearchOption.AllDirectories).Any(f=>new FileInfo(f).Length>0),"조립품에서 저장된 PRT를 찾지 못했습니다.");
  }else{
   CleanPart=Path.GetFullPath(result.output);
   G.Require(CleanPart.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase)&&File.Exists(CleanPart)&&new FileInfo(CleanPart).Length>0,
     "저장된 *_i.prt의 이름 또는 파일 크기가 올바르지 않습니다.");
   Log("3.7 결과 PRT   "+CleanPart);
   var m=result.metrics;
   if(m!=null){
    Log("정리 전 "+VText(m.before_mm3)+"   /   정리 후 "+VText(m.after_mm3));
    CleanVolume=m.after_mm3;
    foreach(var note in m.notes??new string[0])Audit.Warn("3.7 • "+note);
   }
  }
  if(s.StopAfterCleanup){Status=Audit.Warnings.Count>0?"정리 결과 검토 필요":"형상 정리 완료";Log(Status+"   /   idealizer.html");}
 }
 void CheckHandoff(double volume){
  if(!Cfg.Python)return;
  if(!CleanVolume.HasValue){Log("3.7 원본 CSV에서 정리 체적 확인");return;}
  double target=CleanVolume.Value;
  // This compares two representations of the SAME cleaned solid, before any Longeron edit.
  G.Require(target>0&&Math.Abs(volume-target)<=Math.Max(.001,target*.0001),
   "정리된 NX 바디와 추출 형상의 체적 불일치 • "+VText(target)+" / "+VText(volume));
  Log("3.7 결과와 추출 형상의 체적 확인   "+VText(volume));
 }
}
}
