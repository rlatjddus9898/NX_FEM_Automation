using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Reflection;
using System.Collections.Generic;
using System.Diagnostics;
using System.Threading;
using System.Windows.Forms;
namespace Longeron {
partial class Job {
 static string History(string root){return Path.Combine(root,"RailPlane.log");}
 static void Record(string folder,string message){
  Directory.CreateDirectory(folder);
  File.AppendAllText(History(folder),DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss")+"  "+message+Environment.NewLine,G.Utf);
 }
 void FinishLog(){
  if(Cfg==null||Cfg.Catalog||!Cfg.AssemblyRun)return;
  var text=new StringBuilder();
  foreach(var n in new[]{"run.log","nx_runner.log","failure.log"})
   if(File.Exists(PathOf(n)))text.AppendLine(File.ReadAllText(PathOf(n),Encoding.UTF8));
  foreach(var p in Parts)if(InOutput(p.Detail)&&HasData(p.Detail)){
   text.AppendLine(p.Master);
   text.AppendLine(File.ReadAllText(p.Detail,Encoding.UTF8));
  }
  Record(OutputDir,"이상화 · "+Cfg.Input+Environment.NewLine+text);
 }
 sealed class Slot{
  internal string Input,Output,Temp,Backup,Hash;
  internal bool Done;internal string Expected;internal Action Generate;
  public Slot(string source,string path){Input=source;Output=path;}
 }
 // Stage on the destination volume. Unrelated user files are never overwritten.
 static void AfterRelease(Action io){
  for(int attempt=0;;attempt++){
   try{io();return;}
   catch(IOException ex){
    int code=ex.HResult&65535;
    if(attempt>=24 || (code!=32&&code!=33))throw;
    Thread.Sleep(250);
   }
  }
 }
 static void CommitSet(string folder,string origin,Slot[] files,Action check){
  Directory.CreateDirectory(folder);
  string track=History(folder);
  using(var access=new FileStream(track,FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.Read)){
   string past;
   using(var reader=new StreamReader(access,Encoding.UTF8,true,4096,true))past=reader.ReadToEnd();
   var record=new StringBuilder();
   bool success=false;
   try{
    foreach(var f in files){
     if(f.Generate!=null)f.Generate();
     string owner=origin;
     if(f.Expected!=null)G.Require(File.Exists(f.Output)&&HashFile(f.Output)==f.Expected,"작업 중 I_PRT 변경");
     G.Require(HasData(f.Input),"저장할 파일이 없습니다. "+f.Input);
     AfterRelease(()=>{f.Hash=HashFile(f.Input);});
     string name=Path.GetFileName(f.Output);
     G.Require(!Directory.Exists(f.Output),"같은 이름의 폴더가 있습니다. "+f.Output);
     if(File.Exists(f.Output)){
      G.Require((File.GetAttributes(f.Output)&FileAttributes.ReparsePoint)==0,"결과 경로가 링크입니다. "+f.Output);
      var old=HashFile(f.Output);
      if(old==f.Hash)continue;
      var key="RP058\t"+name+"\t"+old+"\t"+origin;
      if(f.Expected!=null){
       string prefix="RP058\t"+name+"\t"+old+"\t";
       var previous=past.Split('\n').LastOrDefault(l=>l.StartsWith(prefix,StringComparison.OrdinalIgnoreCase));
       if(previous!=null)owner=previous.TrimEnd('\r').Substring(prefix.Length);
      }
      G.Require(f.Expected==old||past.Split('\n').Any(l=>String.Equals(l.TrimEnd('\r'),key,StringComparison.OrdinalIgnoreCase)),
        "기존 파일의 내용이나 원본이 다릅니다. 기존 파일 보존 · "+f.Output);
      f.Backup=Path.Combine(folder,".rp-"+Guid.NewGuid().ToString("N")+".bak");
     }
     f.Temp=Path.Combine(folder,".rp-"+Guid.NewGuid().ToString("N")+".tmp");
     AfterRelease(()=>File.Copy(f.Input,f.Temp,false));
     File.SetAttributes(f.Temp,FileAttributes.Normal);
     G.Require(HashFile(f.Temp)==f.Hash,"복사본 검증 실패 · "+name);
     record.AppendLine("RP058\t"+name+"\t"+f.Hash+"\t"+owner);

      if(f.Backup==null)AfterRelease(()=>File.Move(f.Temp,f.Output));
      else AfterRelease(()=>File.Replace(f.Temp,f.Output,f.Backup));
      f.Done=true;
    }
    if(check!=null)check();
    access.Seek(0,SeekOrigin.End);
    using(var writer=new StreamWriter(access,new UTF8Encoding(false),4096,true)){
     writer.Write(record.ToString());
     writer.WriteLine(DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss")+"  저장 확인 · "+String.Join(" · ",files.Select(f=>Path.GetFileName(f.Output))));
    }
    success=true;
   }finally{
    foreach(var f in files.Reverse()){
     if(!success&&f.Done){
      if(f.Backup==null)AfterRelease(()=>File.Delete(f.Output));
      else AfterRelease(()=>File.Replace(f.Backup,f.Output,null));
     }
     if(f.Temp!=null&&File.Exists(f.Temp))File.Delete(f.Temp);
     if(success&&f.Backup!=null&&File.Exists(f.Backup))File.Delete(f.Backup);
    }
   }
  }
 }
 string PublishPair(RailPart p){
  string src=Path.GetFullPath(p.Master),stem=Path.GetFileNameWithoutExtension(src);
  string dest=Path.Combine(OutputDir,stem+"_i.prt");
  var files=new List<Slot>();
  if(src.EndsWith(".prt",StringComparison.OrdinalIgnoreCase)){
   var copy=Path.Combine(OutputDir,Path.GetFileName(src));
   G.Require(!ComparePart.Matches(src,copy),"원본과 결과 폴더를 분리하세요.");
   files.Add(new Slot(src,copy));
  }
  files.Add(new Slot(p.Source,dest));
  CommitSet(OutputDir,src,files.ToArray(),null);
  if(File.Exists(Path.ChangeExtension(dest,".fem")))Log("기존 FEM을 유지했습니다. 형상 변경 시 FEM을 별도로 다시 생성하세요.");
  return dest;
 }
 static void Unpack(string dir,string name){
  using(var src=Assembly.GetExecutingAssembly().GetManifestResourceStream(name)){
   if(src==null)throw new IOException("실행 파일에 저널이 없습니다. "+name);
   using(var dest=File.Create(Path.Combine(dir,name)))src.CopyTo(dest);
  }
 }
 static string RunnerError(string trace){
  string[] lines=trace.Split(new[]{'\r','\n'},StringSplitOptions.RemoveEmptyEntries);
  int first=0;
  for(int i=0;i<lines.Length;i++){
   string line=lines[i].Trim().ToLowerInvariant();
   if(line.StartsWith("line ")||line.Contains("error cs")||line.Contains("error bc")||line.Contains("오류 cs")||line.Contains("줄 ")){
    first=i;break;
   }
  }
  if(lines.Length==0)return trace;
  return String.Join(Environment.NewLine,lines,first,Math.Min(8,lines.Length-first));
 }
 static void Journal(string runner,string work,string cad,string path,int phase,double size,Action<string> log,bool coat=false,string railMode="combined"){
  string result=Path.Combine(work,phase+".result");
  string file=phase==0?"RailSplit.cs":phase>=5?"RailCoat.cs":"ThermalEntry.py";
  if(phase>=5){
   string resource=Path.ChangeExtension(file,".inc");
   Unpack(work,resource);
   File.WriteAllText(Path.Combine(work,file),File.ReadAllText(Path.Combine(work,resource)),new UTF8Encoding(true));
  }
  var pi=new ProcessStartInfo(runner,"\""+Path.Combine(work,file)+"\""){
   UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=work,RedirectStandardError=true,RedirectStandardOutput=true};
  var env=pi.EnvironmentVariables;
  env["RP_FEM_WORK"]=work;env["RP_RESULT"]=result;env["RP_NX_HOME"]=Directory.GetParent(Path.GetDirectoryName(runner)).FullName;
  env["RP_COAT"]=coat?"1":"0";env["RP_CAD"]=cad;env["RP_FEM"]=path;env["RP_VERIFY"]=phase==2?"1":"0";
  env["RP_RAIL_MODE"]=railMode;
  env["RP_SIZE"]=size.ToString("R",G.CI);env["RP_PHASE"]=phase.ToString();
  using(var proc=Process.Start(pi)){
   var output=proc.StandardOutput.ReadToEndAsync();var error=proc.StandardError.ReadToEndAsync();
   proc.WaitForExit();
   string step=new[]{"PRT Split","Thermal QUAD4","FEM 재열기","FEM 보기","이상화 PRT 미리보기","Shell 물성 적용","Shell 물성 재검증"}[phase];
   if(phase==0&&railMode=="fem")step="FEM 입력 검사 · 외곽/보강면 판정";
   if(phase==0&&railMode=="verify")step="Split 저장본 재검증";
   string receipt=File.Exists(result)?File.ReadAllText(result,Encoding.UTF8).Trim():"";
   string trace=String.Join(Environment.NewLine,new[]{error.Result.Trim(),output.Result.Trim()}).Trim();
   if(File.Exists(result+".stage"))step+=" · "+File.ReadAllText(result+".stage").Trim();
   string context=step+" · "+file+" · exit "+proc.ExitCode;
   if(phase>=5)foreach(string name in new[]{"nx.log","template-search.txt","nx-mating.txt","material-readback.tsv","panel-diagnostics.txt","panel-issues.txt","optical-card-status.tsv"}){
    string extra=Path.Combine(work,name);if(File.Exists(extra))log(name+Environment.NewLine+File.ReadAllText(extra));
   }
   log(context+Environment.NewLine+trace+Environment.NewLine+receipt);
   if(proc.ExitCode==0&&receipt.StartsWith("OK ",StringComparison.Ordinal)&&(phase==2||phase==3))
    G.Require(HasData(Path.Combine(work,"mesh.bin")),"저장된 FEM의 절점 데이터 누락");
   if(proc.ExitCode!=0||!receipt.StartsWith("OK ",StringComparison.Ordinal)||!HasData(path)){
    string why;
    if(receipt.Length>0&&!receipt.StartsWith("OK ",StringComparison.Ordinal))why=receipt;
    else if(trace.Length!=0)why=RunnerError(trace);
    else if(receipt.Length==0)why="저널 결과와 NX 출력이 모두 없습니다. 실행 경로와 NX 로그를 확인하세요.";
    else if(!HasData(path))why="결과 파일 누락 · "+Path.GetFileName(path);
    else why="NX 프로세스 비정상 종료";
    throw new InvalidDataException(context+" 실패"+Environment.NewLine+why);
   }
  }
 }
 static void Coat(string runner,string cad,string target,string proof,string settings,bool check,Action<string> log){
  string dir=Path.Combine(proof,"properties");
  if(!check){
   Directory.CreateDirectory(dir);
   File.Copy(Path.Combine(proof,"shell-labels.tsv"),Path.Combine(dir,"shell-labels.tsv"));
  }
  File.WriteAllText(Path.Combine(dir,"job.ini"),"Phase="+(check?"Check":"Apply")+"\nTarget="+target+"\nWorkPart="+cad+"\n"+settings,Encoding.UTF8);
  Journal(runner,dir,cad,target,check?6:5,0,log);

 }
 static string FemWork(string plan){
  string work=ResultPaths.NewWork();
  Unpack(work,"ThermalEntry.py");Unpack(work,"NX_Assy_37.py");
  if(plan!=null)File.Copy(plan,Path.Combine(work,"plan.txt"));
  return work;
 }
 static bool Expired(Exception ex){
  string value=ex.Message.ToLowerInvariant();
  int start=value.IndexOf("실패 단계 · ",StringComparison.Ordinal);
  string msg=start<0?value:value.Substring(start).Split((char)10)[0];
  return !msg.Contains("906")&&(msg.Contains("invalid self parameter")||msg.Contains("no longer exists")||msg.Contains("더 이상 존재하지"));
 }
 internal static string PreviewSolid(string runner,string path){
  var root=FemWork(null);
  Journal(runner,root,path,path,4,0,s=>{});
  string asset=Path.Combine(root,"solid.bin");
  G.Require(HasData(asset),"이상화 PRT 표시 데이터 없음");
  return asset;
 }
 public static string ReadThermal(string runner,string file,Action<string> progress){
  string path=Path.GetFullPath(file),dir=FemWork(null);
  G.Require(path.EndsWith(".fem",StringComparison.OrdinalIgnoreCase)&&HasData(path),"FEM 파일을 확인하세요.");
  progress("FEM 재열기 · "+path);
  Journal(runner,dir,"",path,3,0,s=>progress(s));
  return Path.Combine(dir,"mesh.bin");
 }
 internal enum RailStage { Combined,Split,Fem }
 internal static string SplitPath(string input,bool separate){
  return separate?Path.Combine(Path.GetDirectoryName(input),Path.GetFileNameWithoutExtension(input)+"_split.prt"):input;
 }
 static string GeometryJob(string runner,string input,string master,string mode,Action<string> append,Action<string> progress,out string info){
  string dir=ResultPaths.NewWork(),copy=Path.Combine(dir,Path.GetFileName(input));
  string hash=HashFile(input);
  File.Copy(input,copy);File.SetAttributes(copy,FileAttributes.Normal);
  G.Require(HashFile(copy)==hash,"PRT 복사 실패");
  if(HasData(master))File.Copy(master,Path.Combine(dir,Path.GetFileName(master)));
  Unpack(dir,"RailPlan.inc");Unpack(dir,"RailSplit.inc");
  File.WriteAllText(Path.Combine(dir,"RailSplit.cs"),File.ReadAllText(Path.Combine(dir,"RailSplit.inc")).Replace("// PLAN",File.ReadAllText(Path.Combine(dir,"RailPlan.inc"))),new UTF8Encoding(true));
  Journal(runner,dir,copy,Path.Combine(dir,"plan.txt"),0,0,append,false,mode);
  info=File.ReadLines(Path.Combine(dir,"0.result")).First();
  progress(info);
  G.Require(HashFile(input)==hash,"작업 도중 PRT가 변경됐습니다.");
  if(mode=="fem"||mode=="verify")G.Require(HashFile(copy)==hash,"읽기 전용 검사에서 PRT 변경 감지");
  return dir;
 }
 public static string SaveThermal(string runner,string input,Action<string> progress,double size=10,bool separate=false,Action<string> preview=null,string settings=null,RailStage stage=RailStage.Combined){
  bool splitOnly=stage==RailStage.Split,femOnly=stage==RailStage.Fem;
  G.Require(File.Exists(runner)&&String.Equals(Path.GetFileName(runner),"run_journal.exe",StringComparison.OrdinalIgnoreCase),"NX run_journal.exe를 확인하세요.");
  string cad=Path.GetFullPath(input),folder=Path.GetDirectoryName(cad);
  if(femOnly&&cad.EndsWith("_i_split.prt",StringComparison.OrdinalIgnoreCase)){
   cad=cad.Substring(0,cad.Length-10)+".prt";separate=true;
  }
  G.Require(cad.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase),"*_i.prt를 선택하세요.");
  string split=SplitPath(cad,separate),dest=Path.ChangeExtension(cad,".fem");
  string master=cad.Substring(0,cad.Length-6)+".prt",info;
  string task=splitOnly?"① Split":femOnly?"② FEM":"Split + FEM";
  var trace=new StringBuilder(task+" · "+split+Environment.NewLine);
  Action<string> append=s=>trace.AppendLine(s);
  try{
   if(!splitOnly)G.Require(size>=.01&&size<=10000,"메시 크기 0.01~10000 mm");
   string source=femOnly?split:cad;
   G.Require(HasData(source),femOnly?"분할본 없음 · ① Split을 먼저 실행하세요. "+source:"I_PRT가 없습니다. "+source);
   string hash=HashFile(source);
   if(!femOnly&&!separate)G.Require((File.GetAttributes(cad)&FileAttributes.ReadOnly)==0,"읽기 전용 I_PRT · 별도 분할본 저장을 선택하세요.");
   progress((femOnly?"② FEM 입력 검사 · 분할 상태 및 면 분석 · ":splitOnly?"① 전체 평면 Split · ":"1/3   전체 평면 Split · ")+Path.GetFileName(source));
   var dir=GeometryJob(runner,source,master,femOnly?"fem":splitOnly?"split":"combined",append,progress,out info);
   string plan=Path.Combine(dir,"plan.txt"),copy=Path.Combine(dir,Path.GetFileName(source));
   G.Require(HashFile(source)==hash,"작업 중 입력 변경");
   var prt=new Slot(copy,split){Expected=separate?null:hash};
   if(splitOnly){
    CommitSet(folder,cad,new[]{prt},delegate{
     string reopened;
     string verify=GeometryJob(runner,split,master,"verify",append,progress,out reopened);
     var a=File.ReadAllText(plan).Trim().Split(' ');
     var b=File.ReadAllText(Path.Combine(verify,"plan.txt")).Trim().Split(' ');
     G.Require(a.Length==2&&b.Length==2&&a[0]==b[0]&&G.D(a[1])>0&&Math.Abs(G.D(a[1])-G.D(b[1]))<=Math.Max(.001,G.D(a[1])*1.0e-6),"저장 후 Solid 수 또는 체적 불일치");
    });
    progress("① Split 완료 · "+split+" · FEM 미실행");
    return split;
   }
   string work=null,proof=null;
   var mesh=new Slot("",dest);
   mesh.Generate=delegate{
    progress((femOnly?"② FEM · ":"2/3   ")+"Space Systems Thermal · Mesh Mating · 2D QUAD4 · "+size+" mm");
    for(int attempt=0;;attempt++){
     work=FemWork(plan);
     mesh.Input=PanelTarget(work,split);
     try{
      progress("Panel · FileNew → Polygon High → Glue Coincident");
      PanelFem(runner,work,split,mesh.Input,size,append,progress);
      progress("분할면 선택 · 2D QUAD4");
      Journal(runner,work,split,mesh.Input,1,size,append,settings!=null);
      proof=work;
      if(settings!=null){
       progress("플랜지 및 보강면 · 열물성, 두께, 광학값 적용");
       Coat(runner,split,mesh.Input,proof,settings,false,append);
      }
      break;
     }
     catch(InvalidDataException ex){
      if(attempt!=0||!Expired(ex))throw;
      progress("NX 객체 만료 · 새 NX 세션에서 분할본을 다시 엽니다.");
     }
    }
   };
   G.Require(File.Exists(source)&&HashFile(source)==hash,"작업 중 원본 변경");
   CommitSet(folder,cad,femOnly?new[]{mesh}:new[]{prt,mesh},delegate{
    if(femOnly)G.Require(HashFile(split)==hash,"FEM 생성 도중 분할본 변경");
    progress((femOnly?"② FEM · ":"3/3   ")+"FEM 재열기 · 공통 절점 및 QUAD4 검사");
    string check=FemWork(plan);
    File.Copy(Path.Combine(work,"mesh.check"),Path.Combine(check,"mesh.check"));
    if(settings!=null){
     progress("저장된 FEM · 열물성 및 광학값 재검증");
     Coat(runner,split,dest,proof,settings,true,append);
    }
    work=check;
    Journal(runner,check,split,dest,2,size,append);
   });
   progress(File.ReadLines(Path.Combine(work,"2.result")).First().Split(new[]{" / "},StringSplitOptions.None)[0]+" · "+dest);
   if(preview!=null)preview(Path.Combine(work,"mesh.bin"));
   return dest;
  }catch(Exception e){trace.AppendLine(task+" 실패 · "+e.ToString());throw new InvalidDataException(task+" 실패 · "+e.Message,e);}
  finally{Record(folder,trace.ToString());}
 }

}
partial class MainWindow {
 void AllRails(){
  if(busy)return;
  foreach(var c in choices)c.Chosen=c.Available&&ResultPaths.IsRail(c.Source);
  treeAnchor=null;RefreshChecks();SelectionState();
  if(!choices.Any(c=>c.Available&&c.Chosen)){
    status.Text="LONGERON · RAIL 대상 없음";
    log.AppendText("파일명에 LONGERON, RAIL, 론저론이 포함된 부품이 없습니다. 다른 부품은 선택 이상화를 사용하세요.\r\n");
    return;
  }
  BeginJob(Settings.Chain);
 }
 NumericUpDown meshSizeBox;
 CheckBox splitCopy;
}
}
