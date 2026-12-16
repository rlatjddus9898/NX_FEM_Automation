using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Reflection;
using System.Diagnostics;
using System.Collections.Generic;
using System.Web.Script.Serialization;
namespace Longeron {
partial class Job {
 public static readonly string[] Stages={"주축 · 플랜지 인식","경사 직각화","단차 제거","전체 면 기준 바디 분할","셸 면 분할","QUAD 메시 · 접합 검증"};
 public Settings Cfg;public Model Start,Final,Squared;public Mesh Mesh;public Shell Shell;public CheckReport Check;
 public Audit Audit=new Audit();public string Dir,Status,Phase="입력";public List<string> Steps=new List<string>();
 public List<List<Solid>> Scenes=new List<List<Solid>>();
 public Action<string> Update;public bool Failed;
 public string OutputDir{get;private set;}
 string StagedFem;
 public string PathOf(string file){return Path.Combine(Dir,file);}
 void Log(string msg){File.AppendAllText(PathOf("run.log"),DateTime.Now.ToString("HH:mm:ss")+"  "+msg+Environment.NewLine,G.Utf);if(Update!=null)Update(msg);}
 void Export(int id,List<Solid> bodies){
  string name=new[]{"00_source","02_rectified","03_replaced","04_split","05_sheets"}[id];
  string filename=PathOf(name+".step");new Step().Save(filename+".part",bodies,id==4);File.Move(filename+".part",filename);
  if(id==3&&Cfg.Split)Solid.Write(PathOf("split_expected.poly"),bodies);
  Scenes.Add(bodies);Steps.Add(name+"|"+(id==4?"sheet":"solid")+"|"+bodies.Count);
  Log(name+".step   /   "+bodies.Count+(id==4?"개 셸":"개 솔리드"));
 }
 public static string GuessRunner(){
  string[] roots={Environment.GetEnvironmentVariable("UGII_BASE_DIR"),Environment.GetEnvironmentVariable("UGII_ROOT_DIR"),@"C:\Program Files\Siemens\NX2007",@"C:\Program Files\Siemens\NX"};
  foreach(string s in roots.Where(t=>!string.IsNullOrEmpty(t)))foreach(string sub in new[]{"NXBIN","UGII",""}){
   string f=Path.Combine(s,sub,"run_journal.exe");if(File.Exists(f))return f;
  }
  foreach(string folder in (Environment.GetEnvironmentVariable("PATH")??"").Split(Path.PathSeparator)){
   if(String.IsNullOrWhiteSpace(folder))continue;
   try{
    string dir=folder.Trim().Trim('"');
    if(!Path.IsPathRooted(dir))continue;
    string f=Path.Combine(dir,"run_journal.exe");
    if(File.Exists(f))return Path.GetFullPath(f);
   }catch(ArgumentException){}
  }
  return "";
 }
 void InvokeNX(string mode){
  Phase="NX Open · "+mode;
  G.Require(File.Exists(Cfg.Runner)&&Path.GetFileName(Cfg.Runner).Equals("run_journal.exe",StringComparison.OrdinalIgnoreCase),"NX run_journal.exe를 찾지 못했습니다. NX 설치 경로나 UGII_BASE_DIR을 확인하세요.");
  bool clean=mode=="cleanup",py=mode=="idealizer";
  string resource=py?"NX_Assy_37.py":"Bridge.vb";
  string journal=clean?Path.GetFullPath(Cfg.Cleaner):PathOf(py?resource:"Longeron.vb");
  if(!clean&&!File.Exists(journal))using(Stream input=Assembly.GetExecutingAssembly().GetManifestResourceStream(resource))
   using(var target=new FileStream(journal,FileMode.CreateNew,FileAccess.Write))input.CopyTo(target);
  if(py)G.Require(HashFile(journal)==JournalHash,"NX ASSY 3.7 원본 해시 불일치");
  if(py){
   foreach(string extension in new[]{"StepPolicy.py","BlendRecovery.py"})
   using(Stream input=Assembly.GetExecutingAssembly().GetManifestResourceStream(extension)){
    G.Require(input!=null,"NX 전처리 저널이 없습니다. "+extension);
    using(var target=new FileStream(PathOf(extension),FileMode.CreateNew,FileAccess.Write))input.CopyTo(target);
   }
   journal=PathOf("Selection.py");
   using(Stream input=Assembly.GetExecutingAssembly().GetManifestResourceStream("Selection.py")){
    G.Require(input!=null,"부품 선택 저널이 없습니다.");
    using(var target=new FileStream(journal,FileMode.CreateNew,FileAccess.Write))input.CopyTo(target);
   }
  }
  var pi=new ProcessStartInfo(Path.GetFullPath(Cfg.Runner),"\""+journal+"\""+(clean?" -args \""+PathOf("input_copy.prt")+"\"":"")){
   UseShellExecute=false,WorkingDirectory=Dir,CreateNoWindow=true,RedirectStandardError=true,RedirectStandardOutput=true
  };
  pi.EnvironmentVariables["LONG_DIR"]=Dir;pi.EnvironmentVariables["LONG_MODE"]=mode;
  pi.EnvironmentVariables["LONG_REFERENCE_DIR"]=Cfg.ReferenceDir;
  pi.EnvironmentVariables["LONG_FLATTEN"]=Cfg.Flatten&&Cfg.Replace&&!Cfg.RectifiedOnly?"1":"0";
  pi.EnvironmentVariables["LONG_COMPONENT_DIR"]=Cfg.ComponentDir??"";
  bool alreadyIdeal=Cfg.Python||(Cfg.CleanupMode==Settings.Cleaned&&Cfg.Input.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase));
  pi.EnvironmentVariables["LONG_PROMOTE"]=Cfg.Prt&&!alreadyIdeal?"1":"0";
  pi.EnvironmentVariables.Remove("NX_IDEALIZE_JOB");
  pi.EnvironmentVariables.Remove("LONG_SELECTION_SHA256");
  pi.EnvironmentVariables.Remove("LONG_SOURCE_PRT");
  pi.EnvironmentVariables.Remove("LONG_OUTPUT_FEM");
  if(mode=="pair")pi.EnvironmentVariables["LONG_OUTPUT_FEM"]=StagedFem;
  if(py)pi.EnvironmentVariables["NX_IDEALIZE_JOB"]=PathOf("job.json");
  if(py)pi.EnvironmentVariables["LONG_SELECTION_SHA256"]=HashFile(PathOf("job.json"));
  if((mode=="extract"||mode=="pair")&&CleanPart!=null)pi.EnvironmentVariables["LONG_SOURCE_PRT"]=CleanPart;
  string bin=Path.GetDirectoryName(pi.FileName);
  pi.EnvironmentVariables["PATH"]=bin+";"+pi.EnvironmentVariables["PATH"];
  if(string.IsNullOrEmpty(pi.EnvironmentVariables["UGII_BASE_DIR"]))pi.EnvironmentVariables["UGII_BASE_DIR"]=Directory.GetParent(bin).FullName;
  Log(Phase+" 실행");
  using(Process p=new Process{StartInfo=pi}){
   var buf=new StringBuilder();DataReceivedEventHandler handler=(sender,e)=>{if(e.Data!=null)lock(buf)buf.AppendLine(e.Data);};
   p.OutputDataReceived+=handler;p.ErrorDataReceived+=handler;p.Start();p.BeginOutputReadLine();p.BeginErrorReadLine();
   if(py)Watch(p);
   p.WaitForExit();File.AppendAllText(PathOf("nx_runner.log"),mode+Environment.NewLine+buf.ToString(),G.Utf);
   bool completed=clean||py||File.Exists(PathOf(mode+".ok"));
   if(!py&&!clean&&(p.ExitCode!=0||!completed)){
    var problem=buf.ToString().Split(new[]{'\n','\r'},StringSplitOptions.RemoveEmptyEntries)
      .FirstOrDefault(line=>System.Text.RegularExpressions.Regex.IsMatch(line,@"(?i)\bBC[0-9]{5}\b|compilation failed|컴파일 실패|Longeron\.vb.*(error|오류|정의되지)"));
    if(problem!=null)throw new InvalidDataException("Longeron.vb 컴파일 실패 • "+problem.Trim()+" • nx_runner.log");
   }
   G.Require(p.ExitCode==0&&completed,"NX 저널 실패 (exit "+p.ExitCode+") • NX.log 및 nx_runner.log 확인");
  }
 }
 public void Execute(Settings s,Action<string> update=null){
  if(s.CleanupMode==Settings.FemOnly){ExecuteFem(s,new[]{s.Input},update);return;}
  Run(s.Copy(),null,update);
 }
 public void ExecuteFem(Settings s,IEnumerable<string> idealizedPrts,Action<string> update=null){
  var inputs=idealizedPrts.Select(Path.GetFullPath).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
  G.Require(inputs.Length>0&&inputs.All(f=>f.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase)),"FEM 생성에는 이상화한 *_i.prt를 선택하세요.");
  Run(s.ForFem(inputs[0]),inputs,update);
 }
 void Run(Settings s,string[] femInputs,Action<string> update){
  Cfg=s;Update=update;Audit.Log=Log;
  bool demo=s.Input=="demo90"||s.Input=="demo120";
  if(!demo)s.Input=Path.GetFullPath(s.Input);
  if(s.AssemblyRun&&s.CleanupMode==Settings.Chain)s.Stage=s.RectifiedOnly?1:s.SolidOnly?3:4;
  if(s.Cad&&String.IsNullOrWhiteSpace(s.Runner))s.Runner=GuessRunner();
  s.Validate();
  if(s.Targets!=null)s.Targets=s.Targets.Select(Path.GetFullPath).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
  if(String.IsNullOrWhiteSpace(s.Output))s.Output=demo?Path.Combine(Environment.CurrentDirectory,"Longeron_results"):Path.GetDirectoryName(s.Input);
  OutputDir=s.Output=Path.GetFullPath(s.Output);
  Dir=Path.Combine(OutputDir,"Longeron_"+DateTime.Now.ToString("yyyyMMdd_HHmmss_fff")+"_"+Guid.NewGuid().ToString("N").Substring(0,8));
  Directory.CreateDirectory(Dir);
  try{
   File.WriteAllText(PathOf("settings.json"),new JavaScriptSerializer().Serialize(s),G.Utf);
   Log("결과 폴더   "+OutputDir);
   Log("실행 기록   "+Dir);
   if(s.Cad)Log("참조 폴더   "+s.ReferenceDir+"   (입력 파일 위치)");
   if(femInputs!=null){RunFem(femInputs);return;}
   string path=PathOf("source.poly");List<Solid> source;
   if(demo){
    bool rotate=s.Input=="demo120";var test=Model.Fixture(rotate?120:90,rotate);
    Solid.Write(path,test.Build());Log(rotate?"120° 회전 시험편":"90° 시험편");
   }else if(s.Cad){
    G.Require(File.Exists(s.Input),"입력 CAD 파일이 없습니다.");
    if(s.Python){
     RunIdealizer();
     if(s.StopAfterCleanup||s.AssemblyRun)return;
    }else{
     File.Copy(s.Input,PathOf("input_copy.prt"));
     if(s.CleanupMode==Settings.Legacy)InvokeNX("cleanup");else Log("정리된 PRT 복사본 사용");
    }
    InvokeNX("extract");
   }else if(Path.GetExtension(s.Input).ToLowerInvariant()==".poly")File.Copy(s.Input,path);
   else throw new InvalidDataException("지원 입력 • .prt, .step, .stp, .poly 또는 내장 시험편");
   Phase=Stages[0];source=Solid.Read(path);CheckHandoff(source.Sum(x=>x.Vol));Export(0,source);
   try{Start=Final=Model.Detect(source,Log,s.Flatten&&s.Replace&&s.Stage>=2);}
   catch(InvalidDataException ex){
    if(s.Stage>=2&&!s.Prt&&!s.Fem&&Prismatic(source))return;
    if(s.Stage!=3||!s.Split||s.Prt||s.Fem)throw;
    Audit.Warn("단면 미인식 · 단차 변경 없이 기존 평면으로 분할 • "+ex.Message);
    SplitSolids(source,new CutPlane[0],null);
    Status="바디 분할 완료 · 단면 검토 필요";Log(Status);return;
   }
   Compute(s);
  }catch(Exception ex){
   Failed=true;Status="실행 실패";Log(Phase+" 실패 • "+ex.Message);
   File.WriteAllText(PathOf("failure.log"),Phase+Environment.NewLine+ex,G.Utf);
   File.WriteAllLines(PathOf("changes.csv"),Audit.Events,G.Utf);
   if(Check!=null){Audit.Warnings.Add(Phase+" • "+ex.Message);Report.Save(this);}
   throw;
  }
 }
 void Compute(Settings s,Action publishSolid=null,Action publishSplit=null){
   if(s.Stage>=1){
    Phase=Stages[1];Squared=Final=Start.Rectify(s,Audit);
    var bodies=Final.Build();
    Export(1,bodies);
    if(Audit.Transitions.Count>0){
     Solid.Write(PathOf("rectified_expected.poly"),bodies);
     var records=SolidProof.Inspect(Start,Squared,Scenes[0],bodies,Audit.Transitions);
     File.WriteAllLines(PathOf("rectification.csv"),records,G.Utf);
     if(publishSolid!=null){
      // The intermediate file is optional. Never let an unavailable NX
      // translator for this preview suppress the actual 3D body split.
      try{publishSolid();}
      catch(Exception ex){
       if(s.RectifiedOnly||!s.Split)throw;
       File.WriteAllText(PathOf("rectified_export_error.log"),ex.ToString(),G.Utf);
       Audit.Warn("직각화 중간 파일 저장 실패 · 단차 제거 및 분할 계속 • "+ex.Message);
      }
     }
    }else if(s.RectifiedOnly)throw new InvalidDataException("직각화 가능한 경사 전이부를 찾지 못했습니다. 보호면 및 인접 평면을 확인하세요.");
   }
   if(s.Stage>=2){
    Phase=Stages[2];Final=Squared.Merge(s,Audit);
    G.Require(Math.Abs(Final.Vol-Squared.Vol-Audit.AddedVolume)<=Math.Max(.0001,Final.Vol*1e-7),"단차 채움 체적과 재구성 체적 불일치");
    Export(2,Final.Build());
   }
   if(s.Stage>=3)SplitRail(publishSplit);
   if(s.Stage>=4){
    var cuts=Final.Stations(s,Audit);
    if(s.Split&&s.Flatten&&Audit.Merges>0)
     cuts=G.Dist(cuts.Concat(Squared.W.SelectMany(w=>w.Profile.Skip(1).Select(p=>p.A))));
    Phase=Stages[4];Shell=Shell.Create(Final,cuts,s,Audit);Export(4,Shell.Geometry());
    WriteShellRecords();
   }
   if(s.Stage>=5){
    Phase=Stages[5];Mesh=Mesh.Generate(Shell,s,Audit);Deck.Save(Dir,Mesh,s);
   }
   Check=new CheckReport(Start,Final,Mesh,s);
   if(!Check.Ok)Audit.Warn("물리량 허용값 초과 • report.html에서 항목 확인");
   // Requested step removal can change mass. Keep that comparison visible in the CAD report.
   bool idealizing=(s.Stage==4||s.SolidOnly)&&s.ComponentDir!=null;
   bool filled=s.Flatten&&Audit.AddedVolume>0;
   bool badMesh=Mesh!=null&&(!Mesh.Good||Math.Abs(G.Pct(Final.Vol,Check.ShellVol))>s.ShellTol+G.E);
   Failed=(!idealizing&&!filled&&!Check.Ok)||badMesh;
   Status=Failed?"검증 실패":Audit.Warnings.Count>0?"검토 필요":"검사 통과";
   Report.Save(this);
   if(s.Prt){File.WriteAllLines(PathOf("steps.txt"),Steps,G.Utf);InvokeNX("steps");}
   if(s.Fem&&s.Stage>=5){
    if(!Failed)InvokeNX("fem");else Log("검증 실패로 NX FEM 생성 중단");
   }
   Log(Status+"   /   report.html");Report.Save(this);
 }
}
}
