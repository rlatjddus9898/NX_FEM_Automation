using System;
using System.IO;
using System.Collections.Generic;
using System.Linq;
using System.Globalization;
using System.Text;

namespace PanelCore
{
internal sealed class SweepResult
{
    internal string FileName, RunFolder, Mating, Template;
    internal double Size;
    internal int Solids, Nodes, Hexes;
    internal SweepSurface Surface;
    internal static SweepResult Read(string folder)
    {
        var r = new SweepResult { RunFolder = folder };
        string[] fields = File.ReadAllText(Path.Combine(folder,"sweep-result.txt")).Trim().Split('|');
        if (fields.Length != 4 ||
            !Double.TryParse(fields[0],NumberStyles.Float,CultureInfo.InvariantCulture,out r.Size) ||
            !(r.Size>0 && r.Size<Double.PositiveInfinity) ||
            !Int32.TryParse(fields[1],out r.Solids) || r.Solids<1 ||
            !Int32.TryParse(fields[2],out r.Nodes) || r.Nodes<8 ||
            !Int32.TryParse(fields[3],out r.Hexes) || r.Hexes<r.Solids)
            throw new InvalidDataException("NX 3D Swept Mesh 결과 수치 오류");
        r.Template = File.ReadAllText(Path.Combine(folder,"sweep-template.txt")).Trim();
        string[] solver = r.Template.Split('|');
        string key=new string(solver[0].Where(Char.IsLetterOrDigit).ToArray()).ToUpperInvariant();
        if (solver.Length!=2 || (key!="NXSPACESYSTEMSTHERMAL" && key!="SPACESYSTEMSTHERMAL" &&
            key!="SIMCENTERSPACESYSTEMSTHERMAL" && key!="SIMCENTER3DSPACESYSTEMSTHERMAL") ||
            !String.Equals(solver[1].Trim(),"Thermal",StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Space Systems Thermal 재확인 실패 · "+r.Template);
        r.Surface = SweepSurface.FromNative(folder,r.Nodes,r.Hexes);
        return r;
    }
    internal string Summary
    {
        get { return String.Format(CultureInfo.InvariantCulture,
            "{0:0.######} mm  ·  Solid {1:N0}  ·  HEXA8 {2:N0}  ·  절점 {3:N0}",Size,Solids,Hexes,Nodes); }
    }
}
public partial class Flow
{
    internal const string SweepSolver = Settings.ThermalSolver;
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
    static string SweepReferences(Job j)
    {
        string parent = Path.GetDirectoryName(Path.GetFullPath(ResultPaths.Model(j.Ideal)));
        string original = Directory.Exists(j.OriginalFolder) ? j.OriginalFolder : Path.GetDirectoryName(j.Source);
        string ids,children;
        bool ok = ReadVerifiedPanel(j.Ideal,out ids,out children);
        if (!ok && File.Exists(j.Ideal+".panel-ok"))
            throw new InvalidDataException("검증 이후 I_PRT 또는 경계가 변경되었습니다.");
        return "ReferenceDir="+parent+"\r\nOriginalDir="+original+"\r\n"+(ok ? children : "");
    }

    // Only a display aid. Do not re-split, derive a new CAD part or constrain
    // the native sweep to the subset recognised by this boundary reader.
    internal Design ReadSweepDesign(Job j)
    {
        j.CheckInput(j.Hash);
        if (IsVerifiedPanel(j.Ideal)) return Design.Read(j.Ideal+".panel-boundary");
        string folder=Fresh(Path.GetTempPath(),"Panel_read");
        var old=s;
        try
        {
            s=old.ForMesh();
            s.Bodies="";
            Run(folder,"read",j.Ideal,"",true,SweepReferences(j));
            j.CheckInput(j.Hash);
            return Design.Read(Path.Combine(folder,"read.boundary"));
        }
        finally
        {
            s=old;
            RemoveSweepPreview(folder);
        }
    }
    void RemoveSweepPreview(string folder)
    {
        // Only remove a directory freshly allocated for one private preview.
        try { Directory.Delete(folder,true); }
        catch (Exception ex) { log("임시 메시 폴더 정리 보류 · "+folder+" · "+ex.Message); }
    }
    static void WriteNxCheck(string run,string outcome,string summary)
    {
        // Include only lines relevant to a failed call or a successful fallback.
        try
        {
            var report=new StringBuilder("Panel 0.99.4 · "+outcome+"\r\n"+summary+"\r\n");
            foreach(string step in new[]{"fem","verify"})
            {
                string stage=Path.Combine(run,step+".stage");
                if(File.Exists(Path.Combine(run,"panel_"+step+".cs")))
                {
                    string last=ReadStage(stage);
                    report.AppendLine("panel_"+step+".cs · "+(last.Length>0?last:"시작 단계 기록 없음"));
                }
            }
            foreach(string name in new[]{"sweep-template.txt","sweep-quality.txt","sweep-verified.txt"})
            {
                string path=Path.Combine(run,name);
                if(File.Exists(path)) report.AppendLine(File.ReadAllText(path).Trim());
            }
            string logPath=Path.Combine(run,"nx.log");
            if(File.Exists(logPath)) foreach(string line in File.ReadLines(logPath).Where(x=>
                SignatureError(x) || x.Contains("3520035") || x.Contains("Action fem NXOpen") || x.Contains("Action verify NXOpen")).Distinct().Take(15))
                report.AppendLine(line);
            File.WriteAllText(Path.Combine(run,"NX-check.txt"),report.ToString(),Encoding.UTF8);
        }
        catch(IOException) {}
        catch(UnauthorizedAccessException) {}
    }
    internal SweepResult NativeSweep(Job j, bool automatic, double size, bool preview, Action approvalCheck=null)
    {
        if (j==null) throw new InvalidDataException("I_PRT를 선택하세요.");
        string input=ResultPaths.Model(j.Ideal), version=j.Hash;
        Action check = delegate {
            Cancelled();
            if (input!=ResultPaths.Model(j.Ideal)) throw new IOException("선택한 I_PRT가 바뀌었습니다.");
            if (approvalCheck!=null) approvalCheck();
            j.CheckInput(version);
        };
        check();
        if (File.Exists(input+".panel-pending") || File.Exists(input+".panel-nonpanel") || File.Exists(input+".panel-cad-only"))
            throw new InvalidDataException("분할이 끝난 패널 I_PRT를 선택하세요.");
        if (!automatic && !(size>=.001 && size<=1000000))
            throw new ArgumentOutOfRangeException("size","메시 크기는 0.001~1000000 mm입니다.");
        string parent=Path.GetDirectoryName(input), stem=Path.GetFileNameWithoutExtension(input);
        var reserved=new HashSet<string>(StringComparer.OrdinalIgnoreCase) { stem };
        CollectNxNames(reserved,parent);
        if(!String.Equals(parent,j.OriginalFolder,StringComparison.OrdinalIgnoreCase))
            CollectNxNames(reserved,j.OriginalFolder);
        bool renamed=false, storageRetry=false;
        string refs=SweepReferences(j);
        var old=s;
        string folder=Fresh(preview ? Path.GetTempPath() : ResultPaths.Work(parent),preview ? "Panel_preview" : "mesh");
        // The stable thermal file is replaced only after NX has closed and
        // verified a fresh, separately named working copy.
        if(ResultPaths.Active && !preview)reserved.Remove(stem+"_thermal");
        bool complete=false;
        try
        {
            s=old.ForMesh();

            s.Bodies="";
            s.Mating=true;
            s.LargestMesh=automatic;
            s.Up=s.Down=s.Core=s.Glue=0;
            if (!automatic) s.Size=size;
            s.CheckCad();
            string link=refs+"WorkPart="+input+"\r\nNativeSweep=True\r\nMeshOnly=True\r\nSweepAuto="+automatic+
                "\r\nSweepSize="+(automatic ? "0" : size.ToString("R",CultureInfo.InvariantCulture))+"\r\nSweepMin=0\r\n";
            string hintKey=automatic && !preview && ResultPaths.Active ?
                input+"\n"+version+"\n"+j.MasterHash+"\n"+link+s.Serialize()+"\n"+RunnerStamp(s.Runner) : "";
            double known=Performance99.LastSize(hintKey);
            if(known>=1 && known==Math.Floor(known))
                link+="SweepHint="+known.ToString("R",CultureInfo.InvariantCulture)+"\r\n";
            for (int pass=0;;pass++)
            {
                check();
                string run=pass==0 ? folder : Fresh(folder,"retry");
                string target=SweepPath(preview || ResultPaths.Active ? run : parent,stem,reserved);
                File.WriteAllText(Path.Combine(run,"fem-target.txt"),input+Environment.NewLine+target,Encoding.UTF8);
                bool generating=true;
                if (!preview) j.LastFemFolder=run;
                File.WriteAllText(Path.Combine(run,"sweep-input.txt"),version+"\r\n"+link+s.Serialize(),Encoding.UTF8);
                log("NX 3D Swept Mesh · "+Path.GetFileName(input)+" · "+run);
                FemProgress(12,pass==0 ? "Space Systems Thermal CAE 템플릿 · 폴리곤 High · 기존 메시 정리" :
                    "새 FEM 이름으로 3D Swept Mesh 재시도 · "+Path.GetFileName(target));
                try
                {
                    using(TimingTarget(input))Run(run,"fem",input,target,true,link);
                    generating=false;
                    check();
                    string hash=Job.Version(target);
                    if (new FileInfo(target).Length==0) throw new IOException("빈 FEM이 생성되었습니다.");
                    FemProgress(87,"FEM 재열기 · 전체 바디와 3D 요소 확인");
                    using(TimingTarget(input))Run(run,"verify",target,"",true,link);
                    check();
                    if (hash!=Job.Version(target)) throw new InvalidDataException("검증 중 FEM이 변경되었습니다.");
                    // Reject a stale journal or a partial save, even if a
                    // child process accidentally emitted an OK status.
                    string proof=Path.Combine(run,"sweep-verified.txt");
                    string resultRow=File.ReadAllText(Path.Combine(run,"sweep-result.txt")).Trim();
                    if (!File.Exists(proof) || File.ReadAllText(proof).Trim()!="CAE|High|CommitMesh|"+resultRow)
                        throw new InvalidDataException("CAE 템플릿 · High · CommitMesh 재검증 기록이 없습니다.");
                    var r=SweepResult.Read(run);
                    if (automatic && (r.Size<1 || r.Size!=Math.Floor(r.Size)))
                        throw new InvalidDataException("자동 탐색 결과가 1 mm 단위와 일치하지 않습니다.");
                    if (!automatic && Math.Abs(r.Size-size)>Math.Max(1e-6,size*1e-7))
                        throw new InvalidDataException("지정 크기와 NX 적용 크기가 다릅니다.");
                    string state;
                    r.Mating=ReadMatingStatus(run,true,out state);
                    if (state=="FALLBACK" || (r.Solids>1 && state!="VERIFIED"))
                        throw new InvalidDataException("Mesh Mating 재확인 실패 · "+File.ReadAllText(Path.Combine(run,"nx-mating.txt")));
                    r.FileName=preview ? "" : target;
                    string report=Path.Combine(run,"quality.txt");
                    string note="Space Systems Thermal CAE · 폴리곤 High · 기존 메시 정리 · 3D Swept Mesh (CommitMesh)\r\n"+r.Summary+"\r\n"+r.Mating;
                    File.AppendAllText(report,"\r\n"+note+"\r\n"+input+"\r\n"+target+"\r\n",Encoding.UTF8);
                    check();
                    if (!preview)
                    {
                        s.Size=r.Size;
                        string config=s.Serialize()+"NativeSweep=True\r\n";
                        if(ResultPaths.Active)
                        {
                            target=ResultPaths.PublishFem(input,target);
                            r.FileName=target;
                            hash=Job.Version(target);
                            ResultPaths.WriteLog(target,"FEM 생성 완료 · "+Path.GetFileName(target)+" · "+r.Summary+" · "+r.Mating);
                        }
                        else if (!String.IsNullOrEmpty(j.Fem)) j.Record("이전 FEM 보존 · "+j.Fem);
                        Performance99.AcceptSize(hintKey,r.Size);
                        int tries=CountTrials(run);
                        if(tries>0) ResultPaths.WriteLog(target,Path.GetFileName(target)+" · 메시 시도 "+tries+
                            "회 · "+(known>0?"이전 크기 우선 · ":"")+r.Summary);
                        j.Fem=target;
                        j.FemHash=hash;
                        j.QuickGeometry=j.FEMConfig=config;
                        j.Report=report;
                        j.Folder=run;
                        j.MatingState=state;
                        j.Status="Mesh Verified";
                        j.Result="3D Swept Mesh 완료 · "+r.Summary;
                        j.Record(j.Result+" · "+r.Mating+" · "+target);
                    }
                    WriteNxCheck(run,"PASS",note);
                    complete=true;
                    return r;
                }
                catch (Exception ex)
                {
                    // No existing FEM is used as a target. Quarantine only
                    // incomplete, uniquely named files from this invocation.
                    WriteNxCheck(run,"FAIL",ex.Message);
                    if(!preview)ResultPaths.WriteLog(input,"FEM 생성 실패 · "+ex.Message);
                    bool collision=generating && SameBaseNameError(ex.Message);
                    // A name conflict can refer to a file created by another session.
                    if (!preview && !collision && !ResultPaths.Active) RetainFailure(target);
                    try { File.WriteAllText(Path.Combine(run,"failure.txt"),ex.ToString(),Encoding.UTF8); }
                    catch (IOException) {}
                    if (!stop && !(ex is OperationCanceledException) && collision && !renamed)
                    {
                        renamed=true;
                        stem="PL_"+Guid.NewGuid().ToString("N").Substring(0,12);
                        log("NX 기본 이름 중복 · 새 세션에서 다른 이름으로 재시도");
                        continue;
                    }
                    if (!stop && !storageRetry && StorageTrailer(ex.Message))
                    {
                        storageRetry=true;
                        continue;
                    }
                    if (ex is OperationCanceledException) throw;
                    throw new IOException(ex.Message+Environment.NewLine+"NX 검증 기록 · "+Path.Combine(run,"NX-check.txt"),ex);
                }
            }
        }
        finally
        {
            s=old;
            if (preview && complete) RemoveSweepPreview(folder);
            else if (preview) log("임시 메시 확인 실패 기록 · "+folder);
        }
    }
}
}
