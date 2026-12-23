using System;
using System.IO;
using System.Text;
using System.Diagnostics;
using System.Globalization;
using System.Linq;
using System.Collections.Generic;
using System.Reflection;
namespace Longeron {
partial class Job {
 // Panel 0.99.2 runner lookup, input loading retries and reserved filenames.
    public static string PanelRunner(string exe, string chosen)
    {
        if (!String.IsNullOrWhiteSpace(chosen) && File.Exists(chosen))
            return chosen;
        var names = new List<string>();
        foreach (string key in new[] { "UGII_BASE_DIR", "UGII_ROOT_DIR" })
        {
            var v = Environment.GetEnvironmentVariable(key);
            if (v != null)
                names.Add(v);
        }
        string root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Siemens");
        if (Directory.Exists(root))
            names.AddRange(Directory.GetDirectories(root, "NX*").OrderByDescending(t => t.Contains("2007")));
        foreach (string d in names)
            foreach (string sub in new[] { "NXBIN", "UGII", "" })
            {
                string file = Path.Combine(d, sub, exe);
                if (File.Exists(file))
                    return file;
            }
        return "";
    }
    static string CatalogInstallRoot(string runner)
    {
        string bin=Path.GetDirectoryName(Path.GetFullPath(runner));
        string leaf=Path.GetFileName(bin);
        if(String.Equals(leaf,"NXBIN",StringComparison.OrdinalIgnoreCase)||
           String.Equals(leaf,"UGII",StringComparison.OrdinalIgnoreCase))bin=Path.GetDirectoryName(bin);
        return bin;
    }
    internal static bool RetryLoad(string current, string next, bool written)
    {
        if (written) return false;
        if (current == "Direct") return next == "Nested" || next == "AsSaved" || next == "Previous";
        if (current == "Nested") return next == "AsSaved" || next == "Previous";
        return false;
    }
    static void CollectNxNames(HashSet<string> names,string folder)
    {
        if(String.IsNullOrEmpty(folder) || !Directory.Exists(folder)) return;
        foreach(string path in Directory.EnumerateFileSystemEntries(folder))
        {
            string name=Path.GetFileName(path);
            if(name.EndsWith(".fem.incomplete",StringComparison.OrdinalIgnoreCase))
                name=Path.GetFileNameWithoutExtension(name);
            switch(Path.GetExtension(name).ToLowerInvariant())
            {
                case ".prt": case ".fem": case ".sim": case ".afm":
                    names.Add(Path.GetFileNameWithoutExtension(name));
                    break;
            }
        }
    }
    static string SweepPath(string folder,string stem,HashSet<string> reserved)
    {
        for (int n=1;n<=9999;++n)
        {
            string key=stem+"_thermal"+(n==1 ? "" : "_"+n.ToString("000",CultureInfo.InvariantCulture));
            if(!reserved.Add(key)) continue;
            string file=Path.Combine(folder,key+".fem");
            if (!File.Exists(file) && !Directory.Exists(file) && !File.Exists(file+".incomplete")) return file;
        }
        throw new IOException("새 FEM 이름을 만들 수 없습니다.");
    }
 static string PanelTarget(string folder,string input){
  var stem=Path.GetFileNameWithoutExtension(input);
  var reserved=new HashSet<string>(StringComparer.OrdinalIgnoreCase){stem};
  CollectNxNames(reserved,Path.GetDirectoryName(input));
  return SweepPath(folder,stem,reserved);
 }
 static string PanelResource(string name){
  using(var r=new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream(name),Encoding.UTF8))return r.ReadToEnd();
 }
 // Panel FEM with catalog lookup adapted from Module 5.3.3. The rail hand-off
 // is to hand off to the 2D skin journal instead of creating panel-core HEX.
 internal static string PanelSource(string path){
  var src="#define PANEL_FEM\r\n#define PANEL_SWEEP\r\n"+PanelResource("PanelJournal.cs")
   .Replace("// __PANEL_COAT_BODY__","").Replace("__ACTION__","fem")
   .Replace("__PANEL_RUN_DIRECTORY__",path.Replace("\"","\"\""));
  const string call="SearchSweep(fem,geometry);";
  G.Require(src.IndexOf(call,StringComparison.Ordinal)>=0&&src.IndexOf(call,StringComparison.Ordinal)==src.LastIndexOf(call,StringComparison.Ordinal),"Panel FEM 분기 불일치");
  return src.Replace(call,"// RailPlane creates QUAD4 in the next NX process.")
    .Replace("3D Swept Mesh FEM 저장과 닫기","Mesh Mating FEM 저장과 닫기");
 }
 static void PanelFem(string runner,string folder,string input,string target,double size,Action<string> log,Action<string> progress){
  string script=Path.Combine(folder,"panel_fem.cs");
  File.WriteAllText(script,PanelSource(folder),Encoding.UTF8);
  string parent=Path.GetDirectoryName(input);
  string mm=size.ToString("R",CultureInfo.InvariantCulture);
  string prefix=Path.Combine(folder,"fem");
  string content=PanelResource("PanelMesh.ini").Replace("\nSize=20\r","\nSize="+mm+"\r")
    +"Action=fem\r\nSource="+input+"\r\nOutput="+target+"\r\nDirect=True\r\n"
    +"ReferenceDir="+parent+"\r\nOriginalDir="+parent+"\r\nWorkPart="+input
    +"\r\nNativeSweep=True\r\nMeshOnly=True\r\nSweepAuto=False\r\nSweepSize="+mm+"\r\nSweepMin=0\r\n"
    +"\r\nNxInstallRoot="+CatalogInstallRoot(runner)+"\r\n";
  string mode="Direct";
  string ok=prefix+".ok",err=prefix+".error",retry=prefix+".retry";
  for(;;){
   G.Require(!File.Exists(target)&&!File.Exists(ok)&&!File.Exists(err)&&!File.Exists(retry),"Panel FEM 작업 경로 충돌");
   File.WriteAllText(prefix+".ini",content+"\r\nLoadStrategy="+mode+"\r\n",Encoding.UTF8);
   File.WriteAllText(Path.Combine(folder,"fem-target.txt"),input+Environment.NewLine+target,Encoding.UTF8);
   // Like Panel Jobs.JournalProcess, inherit the NX launcher's environment unmodified.
   var pi=new ProcessStartInfo(runner,"\""+script+"\""){WorkingDirectory=folder,UseShellExecute=false,CreateNoWindow=true,
       RedirectStandardError=true,RedirectStandardOutput=true};
   int exit;string output;
   string last="",stageFile=prefix+".stage";
   Action poll=delegate{
    try{
     if(!File.Exists(stageFile))return;
     string now;
     using(var stream=new FileStream(stageFile,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete))
     using(var reader=new StreamReader(stream,Encoding.UTF8))now=reader.ReadToEnd().Trim();
     if(now!=""&&last!=now){last=now;progress(now);}
    }catch(IOException){}
   };
   using(var proc=Process.Start(pi)){
    var stdout=proc.StandardOutput.ReadToEndAsync();var stderr=proc.StandardError.ReadToEndAsync();
    while(!proc.WaitForExit(350))poll();proc.WaitForExit();poll();exit=proc.ExitCode;
    output=(stderr.Result+Environment.NewLine+stdout.Result).Trim();
   }
   log("Panel 0.99.2 · panel_fem.cs · "+mode+" · exit "+exit+" · "+runner);
   if(output.Length>0)log(output);
   foreach(string name in new[]{"nx.log","template-search.txt","fem.stage","nx-mating.txt","sweep-template.txt"}){
    string data=Path.Combine(folder,name);if(File.Exists(data))log(name+Environment.NewLine+File.ReadAllText(data));
   }
   if(File.Exists(err)){
    string why=File.ReadAllText(err).Trim();
    if(why.Contains("3815003"))why="NX 3815003 · Space Systems Thermal mm 템플릿 선택 실패 · "+why;
    string next=File.Exists(retry)?File.ReadAllText(retry).Trim():"";
    if(!RetryLoad(mode,next,File.Exists(ok)||File.Exists(target)||Directory.Exists(target)))
     throw new InvalidDataException("Panel FEM · 실패 단계 · "+why);
    File.Move(err,prefix+"."+mode+".error");File.Move(retry,prefix+"."+mode+".retry");
    log("로드 재시도 "+next+" · "+why);mode=next;continue;
   }
   if(exit!=0||!File.Exists(ok)||File.Exists(retry)||!HasData(target))
    throw new InvalidDataException("Panel FEM · "+last+" · panel_fem.cs · exit "+exit+Environment.NewLine+(output.Length>0?RunnerError(output):"NX 결과 파일 누락"));
   string solver=File.ReadAllText(Path.Combine(folder,"sweep-template.txt")).Trim();
   string mating=File.ReadAllText(Path.Combine(folder,"nx-mating.txt")).Trim();
   G.Require(solver.EndsWith("|Thermal",StringComparison.OrdinalIgnoreCase)&&
      (mating.StartsWith("CREATED|")||mating.StartsWith("SINGLE|")),"Panel FEM · 솔버 또는 Mating 확인 실패");
   return;
  }
 }
}
}
