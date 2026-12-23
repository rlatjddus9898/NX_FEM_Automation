using System;
using System.IO;
using System.Linq;
using System.Diagnostics;
using System.Text;
using System.Reflection;
using System.Xml.Serialization;
using System.Security.Cryptography;
using System.Collections.Generic;
using System.Threading;
using System.Globalization;

namespace PanelCore
{
public class Job
{
    public string HiddenParts = "";
    // A 0.18 comparison can contain just the first loaded component.
    // Preserve the approved result, but refresh its inventory on re-import.
    internal const int CurrentInventory = 25;
    public string TreeLedger = "";
    internal string InventoryHash = "";
    internal SourceViews37 SourceViews = new SourceViews37();
    internal string SingleResult = "";
    public List<PartResult37> StoredParts = new List<PartResult37>();
    public List<string> RestoredSources = new List<string>();
    internal Job PanelCopy()
    {
        var copy = (Job)MemberwiseClone();
        copy.SourceViews = new SourceViews37();
        copy.GeneratedPanels = new List<Job>();
        copy.StoredParts = new List<PartResult37>();
        copy.RestoredSources = new List<string>();
        copy.History = copy.HiddenParts = copy.TreeLedger = "";
        return copy;
    }
    public int InventoryRevision;
    internal bool NeedsScan37()
    {
        return !Direct && (!File.Exists(Comparison) || InventoryRevision < CurrentInventory &&
            (Directory.Exists(AssemblyOutput) || String.Equals(Path.GetFileName(Review),
                    "summary.csv",StringComparison.OrdinalIgnoreCase)));
    }
    internal string PreferredReview37()
    {
        if (!Direct && InventoryRevision>=CurrentInventory && File.Exists(LastPreview) && File.Exists(PreviewReport) &&
            String.Equals(Path.GetFileName(PreviewReport),"summary.csv",StringComparison.OrdinalIgnoreCase))
            return LastPreview;
        return File.Exists(Comparison) ? Comparison : LastPreview;
    }
    public string FemHash = "";
    public string Id = Guid.NewGuid().ToString("N"), Source = "", Ideal = "", Hash = "", Approval = "", ApprovedAt = "",
                  ApprovedBy = "", Status = "Pending", Result = "", Folder = "", Review = "", Cad = "", Fem = "",
                  Report = "", Note = "", History = "", FEMConfig = "", Created = "", Modified = "", Bind = "",
                  MasterHash = "", LastCheck = "", Boundary = "";
    public string Comparison = "", LastPreview = "", PreviewReport = "";
    public bool Direct;
    internal bool PartialCad;
    public List<Job> GeneratedPanels = new List<Job>();
    public string MatingState = "";
    public string QuickGeometry = "", AssemblyOutput = "", OriginalFolder = "", LastFemFolder = "";
    public bool HasQuickMesh
    {
        get { return CanGenerate && !String.IsNullOrEmpty(QuickGeometry) && File.Exists(Fem); }
    }
    public bool CanGenerate
    {
        get { return Status != "Rejected" && Status != "Rework" && Result != "CAD 실패" &&
                     !String.IsNullOrEmpty(Hash) && File.Exists(Ideal) && !File.Exists(Ideal+".panel-cad-only"); }
    }
    internal void CheckInput(string version)
    {
        ResultPaths.CheckModel(Ideal);
        if (!CanGenerate || version != Hash || Version(Ideal) != version)
            throw new Exception("현재 I_PRT를 확인하세요. 파일이 변경됐다면 다시 불러오세요.");
        if (MasterHash.Length > 0 && Version(Source) != MasterHash)
            throw new Exception("원본이 변경되었습니다. 이상화를 다시 실행하세요.");
    }
    public void CheckMesh()
    {
        CheckInput(Hash);
        if (!HasQuickMesh || Version(Fem) != FemHash)
            throw new Exception("FEM이 변경되었거나 없습니다. FEM을 다시 생성하세요.");
    }
    public static string Version(string file)
    {
        using (var f = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.Read)) using (
            var sha = SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(f))
                .Replace("-", "") +
            "-" + f.Length + "-" + File.GetLastWriteTimeUtc(file).Ticks;
    }
    public static Job New(string file, bool direct)
    {
        if (!File.Exists(file) || !file.EndsWith(".prt", StringComparison.OrdinalIgnoreCase))
            throw new Exception("PRT 파일을 확인하십시오.");
        var j = new Job { Source = Path.GetFullPath(file), Direct = direct };
        if (direct)
            j.Attach(j.Source);
        else
            j.Record("원본 등록");
        return j;
    }
    public void Record(string s)
    {
        History += DateTime.Now.ToString("s") + "  " + s + Environment.NewLine;
        Note = s;
    }
    public void Reset(string state, string text)
    {
        PartResults37.Sync(this);
        Approval = ApprovedAt = ApprovedBy = Bind = "";
        Status = state;
        GeneratedPanels.Clear();
        Fem = Report = FemHash = QuickGeometry = AssemblyOutput = MatingState = LastFemFolder = "";
        Record(text);
    }
    public void Attach(string path)
    {
        string hash = Version(path);
        if (new FileInfo(path).Length < 1)
            throw new Exception("빈 I_PRT 파일");
        Ideal = Path.GetFullPath(path);
        Hash = hash;
        Created = File.GetCreationTimeUtc(path).ToString("o");
        Modified = File.GetLastWriteTimeUtc(path).ToString("o");
        Reset("Pending", "검토 대기 · " + Ideal + "  " + hash);
    }
    public bool Refresh()
    {
        if (Ideal.Length == 0)
            return false;
        string now;
        try
        {
            now = Version(Ideal);
        }
        catch
        {
            now = "";
        }
        bool master = false;
        if (MasterHash.Length > 0)
            try
            {
                master = MasterHash != Version(Source);
            }
            catch
            {
                master = true;
            }
        if (now == Hash && !master)
        {
            if (Status == "FEM Completed")
            {
                bool match = false;
                try
                {
                    match = Version(Fem) == FemHash;
                }
                catch
                {
                }
                if (!match)
                {
                    Status = "Approved";
                    Record("FEM 변경 · 완료 확인 해제");
                    return true;
                }
            }
            return false;
        }
        if (master && Status == "Rework" && Approval == "" && now == Hash)
            return false;
        Hash = now;
        Review = Boundary = Comparison = LastPreview = PreviewReport = "";
        if (now != "")
            Modified = File.GetLastWriteTimeUtc(Ideal).ToString("o");
        Reset("Rework", master ? "원본 참조 변경 · 이상화 재실행 필요" : "I_PRT 변경 또는 접근 불가 · 재검토 필요");
        return true;
    }
    public void Approve(Settings cfg)
    {
        if (Refresh() || Ideal == "" || Hash == "" || !File.Exists(Ideal))
            throw new Exception("I_PRT 버전을 다시 확인하십시오.");
        if (MasterHash.Length > 0 && Version(Source) != MasterHash)
            throw new Exception("원본 참조가 변경되었습니다. 재작업이 필요합니다.");
        if (File.Exists(Ideal+".panel-cad-only")) throw new InvalidDataException("CAD 보존본 · "+File.ReadAllText(Ideal+".panel-cad-only"));
        if (Result == "CAD 실패")
            throw new Exception("실패한 재작업은 재실행하거나 검토할 I_PRT를 불러오십시오.");
        Approval = Hash;
        ApprovedAt = DateTime.UtcNow.ToString("o");
        ApprovedBy = Environment.UserName;
        Status = "Approved";
        Bind = (Direct ? cfg.Bodies : "") + "|" + cfg.Flip;
        Record("승인 " + ApprovedAt + " " + ApprovedBy + " " + Approval + " " + Bind);
    }
    public bool Approved
    {
        get {
            return Approval != "" && Approval == Hash &&
                   (Status == "Approved" || Status == "FEM Completed" || Status == "Failed" ||
                    Status == "Mesh Verified");
        }
    }
    public void Guard(Settings s)
    {
        Refresh();
        if (!Approved)
            throw new Exception("승인되지 않았거나 승인 버전이 바뀌었습니다.");
        if (Bind != (Direct ? s.Bodies : "") + "|" + s.Flip)
        {
            Reset("Rework", "대상 Body 또는 상하 방향 변경");
            throw new Exception(Note);
        }
    }
}
public class DataStore
{
    public int PanelRevision = 41;
    public List<Job> Jobs = new List<Job>();
    public Settings Config = new Settings();
    public static string PathName =
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "PanelLab", "jobs.xml");
    public static DataStore Load()
    {
        if (!File.Exists(PathName))
            return new DataStore();
        // Apply the requested limit once to old factory settings and old disabled jobs.
        string xml = File.ReadAllText(PathName, Encoding.UTF8);
        using (var r = new StringReader(xml))
        {
            var store = (DataStore)new XmlSerializer(typeof(DataStore)).Deserialize(r);
            bool legacy = xml.IndexOf("<PanelRevision>", StringComparison.Ordinal) < 0;
            // 0.29 unifies the step threshold at 10 mm once on upgrade.
            // Later explicit edits (including 0 for off) are persisted.
            if (legacy || store.PanelRevision < 29) store.Config.AssyStep = 10;
            // 0.17 saved the restrictive round-hole scope even when the user
            // never opened settings. Upgrade once without resetting face masks or size.
            if (store.PanelRevision < 18) store.Config.HoleMode = HoleSelection.Closed;
            if (store.PanelRevision < 25)
                foreach (var job in store.Jobs)
                    if (!job.Direct && job.StoredParts.Count==0) PartResults37.TryCapture(job,delegate {});
            // Existing jobs predate the separate, selection-based native FEM window.
            if (legacy || store.PanelRevision < 27) store.Config.AutoFem = false;
            store.PanelRevision = Math.Max(41, store.PanelRevision);
            return store;
        }
    }
    public void Save()
    {
        if(ResultPaths.Active)return;
        Directory.CreateDirectory(Path.GetDirectoryName(PathName));
        string temp = PathName + "." + Guid.NewGuid().ToString("N") + ".tmp";
        using (var s = File.Create(temp)) new XmlSerializer(typeof(DataStore)).Serialize(s, this);
        if (File.Exists(PathName))
            File.Replace(temp, PathName, PathName + ".bak");
        else
            File.Move(temp, PathName);
    }
}
public partial class Flow
{
    public Settings s;
    public Action<string> log;
    public volatile bool stop;
    public Action persist = delegate {};
    public Flow(Settings s, Action<string> log)
    {
        this.s = s.Copy();
        this.log = log;
    }
    public static string Fresh(string folder, string prefix)
    {
        if (String.IsNullOrWhiteSpace(folder))
            throw new Exception("결과 폴더를 지정하십시오.");
        var dir = Path.Combine(folder, prefix + "_" + DateTime.Now.ToString("yyyyMMdd_HHmmss") + "_" +
                                           Guid.NewGuid().ToString("N").Substring(0, 8));
        Directory.CreateDirectory(dir);
        return Path.GetFullPath(dir);
    }
    public static string FindNx(string exe, string chosen)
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
    public void Cancelled()
    {
        if (stop)
            throw new OperationCanceledException("사용자 중지");
    }
    static string Journal(string name)
    {
        using (var r = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream(name),
                                        Encoding.UTF8)) return r.ReadToEnd();
    }
    public static string InstallJournal(string path, string act, bool sweep = false)
    {
        if (act == "assyscan" || act == "assy")
        {
            const string resource = "NX_Assy_37.py";
            string py = Path.Combine(path, resource);
            using (var input = Assembly.GetExecutingAssembly().GetManifestResourceStream(resource))
            using (var dest = new FileStream(py, FileMode.CreateNew, FileAccess.Write))
                input.CopyTo(dest);
            if (!Job.Version(py).StartsWith(AssyHash, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("NX ASSY 3.7.7 원본 저널 확인 실패");
            string source = File.ReadAllText(py, Encoding.UTF8);
            string installed = PanelJournalSource(source);
            File.WriteAllText(py, installed, new UTF8Encoding(false));
            return py;
        }
        // Give run_journal a single self-contained source file per NX process.
        if (act=="afm" || act=="afmcheck")
        {
            var journal=Path.Combine(path,"panel_"+act+".vb");
            var text=Journal("PanelAssembly.vb").Replace("__ACTION__",act)
                .Replace("__PANEL_RUN_DIRECTORY__",path.Replace("\"","\"\""));
            File.WriteAllText(journal,text,Encoding.UTF8);
            return journal;
        }
        if (act=="nullcoat")
        {
            string vb=Path.Combine(path,"panel_nullcoat.vb");
            string text=Journal("PanelNullShell.vb").Replace("__PANEL_RUN_DIRECTORY__",path.Replace("\"","\"\""));
            File.WriteAllText(vb,text,Encoding.UTF8);
            return vb;
        }
        string src = Path.Combine(path, "panel_" + act + ".cs");
        // Geometry-only NX runs do not compile or import CAE APIs.
        // A caller cannot select a second meshing path by omitting the legacy flag.
        string symbols = act=="coat" || act=="coatcheck" ? "#define PANEL_NATIVE\r\n#define PANEL_LAYERS\r\n#define PANEL_FEM\r\n#define PANEL_SWEEP\r\n" : act == "fem" || act == "verify"
            ? "#define PANEL_FEM\r\n#define PANEL_SWEEP\r\n" : "";
        bool layers=act=="coat" || act=="coatcheck";
        string sourceCode=symbols+Journal("PanelJournal.cs")
            .Replace("// __PANEL_COAT_BODY__",layers?Journal("PanelCoat.txt"):"")
            .Replace("__ACTION__",act)
            .Replace("__PANEL_RUN_DIRECTORY__",path.Replace("\"","\"\""));

        File.WriteAllText(src,sourceCode,Encoding.UTF8);
        return src;
    }
    static string CatalogInstallRoot(string runner)
    {
        string bin=Path.GetDirectoryName(Path.GetFullPath(runner));
        string leaf=Path.GetFileName(bin);
        if(String.Equals(leaf,"NXBIN",StringComparison.OrdinalIgnoreCase)||
           String.Equals(leaf,"UGII",StringComparison.OrdinalIgnoreCase))bin=Path.GetDirectoryName(bin);
        return bin;
    }
    static bool CatalogLocalPath(string path)
    {
        // Reject directory junctions and file links, including links in a known path.
        try
        {
            for(string p=path;p!=null;p=Path.GetDirectoryName(p))
                if((File.GetAttributes(p)&FileAttributes.ReparsePoint)!=0)return false;
            return true;
        }
        catch(IOException){return false;}
        catch(UnauthorizedAccessException){return false;}
    }
    static string[] CatalogChildren(string folder)
    {
        try{return Directory.GetFileSystemEntries(folder).OrderBy(p=>p,StringComparer.OrdinalIgnoreCase).ToArray();}
        catch(IOException){return new string[0];}
        catch(UnauthorizedAccessException){return new string[0];}
    }
    IEnumerable<string> OpticalCatalogs(string runner)
    {
        var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var roots=new List<string>();
        foreach(string value in new[]{CatalogInstallRoot(runner),Environment.GetEnvironmentVariable("UGII_BASE_DIR")})
        {
            if(String.IsNullOrWhiteSpace(value))continue;
            string root=value.Trim().Trim('"');
            if(!Path.IsPathRooted(root)||!Directory.Exists(root))continue;
            root=Path.GetFullPath(root).TrimEnd(Path.DirectorySeparatorChar,Path.AltDirectorySeparatorChar);
            if(root.Length==0||root.Length<=Path.GetPathRoot(root).Length||!CatalogLocalPath(root)||!seen.Add(root))continue;
            roots.Add(root);
            string exact=Path.Combine(root,"NXCAE_extras","tmg","if","catalogs","optical_prop.xml");
            if(File.Exists(exact)&&CatalogLocalPath(exact)&&seen.Add(exact))yield return exact;
        }
        // Only traverse NX thermal application trees. The queue is bounded per
        // installation so an unrelated or oversized subtree cannot expand the search.
        foreach(string root in roots)
        {
            var queue=new Queue<Tuple<string,int>>();
            foreach(string dir in CatalogChildren(root))
            {
                string name=Path.GetFileName(dir).ToUpperInvariant();
                if(name=="NXCAE_EXTRAS"||name=="NXCAE"||name=="TMG"||name=="NXCAEEXTRAS")queue.Enqueue(Tuple.Create(dir,0));
                else if((name=="SIMULATION"||name=="UGII")&&Directory.Exists(dir)&&CatalogLocalPath(dir))
                    foreach(string child in CatalogChildren(dir))
                    {
                        string branch=Path.GetFileName(child).ToUpperInvariant();
                        if(branch=="TMG"||branch=="NXCAE_EXTRAS"||branch=="NXCAE"||branch=="CATALOGS")
                            queue.Enqueue(Tuple.Create(child,0));
                    }
            }
            int remaining=512;
            while(queue.Count!=0&&remaining-- > 0)
            {
                Cancelled();
                var node=queue.Dequeue();
                if(!Directory.Exists(node.Item1)||!CatalogLocalPath(node.Item1))continue;
                foreach(string path in CatalogChildren(node.Item1))
                {
                    if(Directory.Exists(path))
                    {
                        if(node.Item2<6&&queue.Count<512)queue.Enqueue(Tuple.Create(path,node.Item2+1));
                        continue;
                    }
                    string file=Path.GetFileName(path).ToUpperInvariant().Replace("_","").Replace("-","");
                    if(file!="OPTICALPROP.XML"&&file!="OPTICALPROPERTIES.XML"&&file!="THERMOOPTICALPROPERTIES.XML")continue;
                    if(File.Exists(path)&&CatalogLocalPath(path)&&seen.Add(path))yield return path;
                }
            }
        }
    }
    void ProbeOpticalCatalog(string runner,string folder,string source,string plus)
    {
        string output=Path.Combine(folder,"optical-types.tsv"),seed=Path.Combine(folder,"optical-seed.xml");
        if(File.Exists(output)||File.Exists(seed))throw new IOException("이전 광학 검사 자료가 남아 있습니다. "+folder);
        string code="MISSING",report="NX 광학 카탈로그 파일 없음 · FEM 내부 카드 사용";
        var attempts=new List<string>();
        try
        {
            int n=0;
            foreach(string catalog in OpticalCatalogs(runner).Take(8))
            {
                Cancelled();
                ++n;
                string dir=Path.Combine(folder,n==1?"optprobe":"optprobe_"+n);
                string copy=null;
                try
                {
                    if(Directory.Exists(dir))throw new IOException("광학 검사 폴더 중복");
                    Directory.CreateDirectory(dir);
                    string temp=Path.Combine(dir,"probe.fem");
                    File.Copy(source,temp,false);
                    copy=temp;
                    Cancelled();
                    string args=String.Join("\r\n",plus.Split(new[]{'\r','\n'},StringSplitOptions.RemoveEmptyEntries)
                        .Where(line=>!line.StartsWith("LayerPhase=",StringComparison.Ordinal)&&!line.StartsWith("OpticalCatalog=",StringComparison.Ordinal)))+
                        "\r\nLayerPhase=OpticalProbe\r\nOpticalCatalog="+catalog+"\r\n";
                    Run(dir,"coat",copy,"",true,args);
                    Cancelled();
                    string result=Path.Combine(dir,"optical-types.tsv");
                    var lines=File.ReadAllLines(result,Encoding.UTF8);
                    if(lines.Length==0)
                    {
                        code="EMPTY";
                        report="NX 카탈로그에서 흡수율과 방사율을 모두 지원하는 카드가 확인되지 않음";
                        attempts.Add("EMPTY · "+catalog);
                        continue;
                    }
                    foreach(string line in lines)
                    {
                        var fields=line.Split('\t');
                        if(fields.Length!=4||fields[3]!="3"||fields.Take(3).Any(String.IsNullOrWhiteSpace))
                            throw new InvalidDataException("광학 카탈로그 검사 결과 형식 오류");
                    }
                    string sample=Path.Combine(dir,"optical-seed.xml");
                    bool hasSeed=File.Exists(sample)&&CatalogLocalPath(sample)&&new FileInfo(sample).Length>0;
                    Cancelled();
                    File.Move(result,output);
                    if(hasSeed)
                    {
                        try{File.Move(sample,seed);}
                        catch(IOException ex){hasSeed=false;attempts.Add("광학 카드 XML 이동 실패 · "+ex.Message);}
                        catch(UnauthorizedAccessException ex){hasSeed=false;attempts.Add("광학 카드 XML 이동 실패 · "+ex.Message);}
                    }
                    code="READY";
                    report="NX 카탈로그에서 두 광학값을 지원하는 카드 유형 "+lines.Length+"개 확인"+(hasSeed?" · 단일 카드 XML 확보":"");
                    attempts.Add("READY · "+catalog);
                    return;
                }
                catch(OperationCanceledException){throw;}
                catch(Exception ex)
                {
                    if(code!="EMPTY"){code="ERROR";report="NX 광학 카탈로그 조회 실패 · FEM 내부 카드 사용";}
                    attempts.Add("ERROR · "+catalog+" · "+ex.Message);
                }
                finally
                {
                    try{if(copy!=null)File.Delete(copy);}
                    catch(Exception ex){attempts.Add("검사 사본 정리 실패 · "+ex.Message);}
                }
            }
        }
        catch(OperationCanceledException){code="ERROR";report="NX 광학 카탈로그 조회 취소";throw;}
        catch(Exception ex){code="ERROR";report="NX 광학 카탈로그 검색 실패 · FEM 내부 카드 사용 · "+ex.Message;}
        finally
        {
            try
            {
                File.WriteAllText(Path.Combine(folder,"optical-catalog-code.txt"),code,Encoding.UTF8);
                File.WriteAllLines(Path.Combine(folder,"optical-catalog.txt"),new[]{report}.Concat(attempts),Encoding.UTF8);
            }
            catch(IOException){}
            catch(UnauthorizedAccessException){}
            log(report);
        }
    }
    public virtual void Run(string folder, string act, string src, string dst, bool direct = false, string plus = "")
    {
        Cancelled();
        string runner = FindNx("run_journal.exe", s.Runner);
        if (!File.Exists(runner) ||
            !Path.GetFileName(runner).Equals("run_journal.exe", StringComparison.OrdinalIgnoreCase))
            throw new Exception("NX 2007 run_journal.exe 경로를 실행 환경에서 지정하십시오.");
        bool editFresh = act == "ideal";
        if (editFresh && (src != dst || !File.Exists(src) || !plus.Contains("FreshIdeal=True\r\n") ||
                          !File.Exists(src + ".panel-pending")))
            throw new InvalidDataException("이번 실행에서 만든 I_PRT만 분할할 수 있습니다.");
        string beforeEdit = editFresh ? Job.Version(src) : "";
        if (!editFresh && dst != "" && File.Exists(dst))
            throw new Exception("중복 출력 파일 " + dst);
        var content = s.Serialize() + "Action=" + act + "\r\nSource=" + src + "\r\nOutput=" + dst +
                      "\r\nDirect=" + direct + "\r\n" + plus;
        bool sweep = plus.Split(new[]{'\n','\r'},StringSplitOptions.RemoveEmptyEntries).Contains("NativeSweep=True");
        if ((act=="fem" || act=="verify") && !sweep)
            throw new InvalidOperationException("FEM은 NX CAE 템플릿과 3D Swept Mesh로만 처리할 수 있습니다.");
        if(act=="fem" || act=="coat" || act=="coatcheck")
            content+="\r\nNxInstallRoot="+CatalogInstallRoot(runner)+"\r\n";
        if(act=="coat" && plus.Split(new[]{'\n','\r'},StringSplitOptions.RemoveEmptyEntries).Contains("LayerPhase=Properties"))
        {
            PrepareDiscovery(runner,folder,src,plus);
        }
        if(act=="coat" && plus.Split(new[]{'\n','\r'},StringSplitOptions.RemoveEmptyEntries).Contains("LayerPhase=NullOptics") &&
           !File.Exists(Path.Combine(folder,"optical-types.tsv")))
            ProbeOpticalCatalog(runner,folder,src,plus);
        string script = InstallJournal(folder, act);
        string strategy = "Direct", prefix = Path.Combine(folder, act);
        string error = prefix + ".error", retry = prefix + ".retry", ok = prefix + ".ok";
        for (;;)
        {
            Cancelled();
            if ((!editFresh && dst != "" && (File.Exists(dst) || Directory.Exists(dst))) ||
                File.Exists(error) || File.Exists(retry) || File.Exists(ok))
                throw new IOException("기존 NX 결과 또는 상태 파일이 있습니다. " + folder);
            File.WriteAllText(prefix + ".ini", content + "\r\nLoadStrategy=" + strategy + "\r\n", Encoding.UTF8);
            log("NX Open · " + (script.EndsWith(".vb",StringComparison.OrdinalIgnoreCase)?"VB.NET · ":"") + act + "  " + Path.GetFileName(src) + "  " + strategy);
            string phase=plus.Split(new[]{'\r','\n'},StringSplitOptions.RemoveEmptyEntries)
                .FirstOrDefault(x=>x.StartsWith("LayerPhase=",StringComparison.Ordinal));
            int exit;
            using(TimeNx(act+(phase==null?"":" / "+phase.Substring(11)),src))
                exit=JournalProcess(runner,script,folder,act);
            Cancelled();
            if (File.Exists(error))
            {
                string reason = File.ReadAllText(error).Trim();
                string next = File.Exists(retry) ? File.ReadAllText(retry).Trim() : "";
                bool written = File.Exists(ok) || (editFresh ? Job.Version(src) != beforeEdit : (dst != "" && (File.Exists(dst) || Directory.Exists(dst))));
                if (!RetryLoad(strategy, next, written))
                    throw new Exception(act + " · " + reason + Environment.NewLine + "기록 폴더 " + folder);
                // Only the opening phase can request a retry. Start a fresh NX process
                // to discard any partially loaded components and preserve diagnostics.
                File.Move(error, prefix + "." + strategy + ".error");
                File.Move(retry, prefix + "." + strategy + ".retry");
                log("참조 부품 다시 찾는 중 · " + next + " · " + reason);
                strategy = next;
                continue;
            }
            if (exit != 0 || !File.Exists(ok) || File.Exists(retry) ||
                dst != "" && (!File.Exists(dst) || new FileInfo(dst).Length == 0))
                throw new Exception(FailureDetail(folder,act,exit));
            return;
        }
    }
    internal static bool RetryLoad(string current, string next, bool written)
    {
        if (written) return false;
        if (current == "Direct") return next == "Nested" || next == "AsSaved" || next == "Previous";
        if (current == "Nested") return next == "AsSaved" || next == "Previous";
        return false;
    }
    // Progress is optional. A Windows File.ReadAllText handle would deny
    // write access to NX until the last byte has been read and closed.
    internal static FileStream OpenStage(string path)
    {
        return new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
    }
    internal static string ReadStage(string path)
    {
        try
        {
            using (var stream = OpenStage(path))
            using (var reader = new StreamReader(stream, Encoding.UTF8))
                return reader.ReadToEnd().Trim();
        }
        catch (IOException) { return ""; }
        catch (UnauthorizedAccessException) { return ""; }
    }
    int JournalProcess(string runner, string script, string folder, string act)
    {
        var pi = new ProcessStartInfo(runner, "\"" + script + "\"") { WorkingDirectory = folder, UseShellExecute = false,
                                                                  CreateNoWindow = true, RedirectStandardError = true,
                                                                  RedirectStandardOutput = true };
        var b = new StringBuilder();
        DataReceivedEventHandler write = (o, e) =>
        {
            if (e.Data != null)
                lock (b) b.AppendLine(e.Data);
        };
        using (Process p = new Process { StartInfo = pi })
        {
            p.OutputDataReceived += write;
            p.ErrorDataReceived += write;
            p.Start();
            p.BeginOutputReadLine();
            p.BeginErrorReadLine();
            string stageFile = Path.Combine(folder,act+".stage");
            string lastShown = "";
            while (!p.WaitForExit(300))
            {
                if ((act=="fem" || act=="nullcoat" || act=="afm" || act=="afmcheck") && !stop && File.Exists(stageFile))
                {
                    // Show NX builder and quality-check stages while the journal runs.
                    string detail = ReadStage(stageFile);
                    if (detail!=lastShown && detail.Length>0)
                    {
                        lastShown=detail;
                        if(act=="nullcoat")LayerProgress(detail);
                        else if(act=="afm" || act=="afmcheck")AssemblyProgress(act=="afm"?52:91,detail);
                        else FemProgress(72,detail);
                    }
                }
                if (stop)
                {
                    if (act=="split" || act=="ideal" || act=="derive" || act=="fem" || act=="verify" || act=="afm" || act=="afmcheck")
                    {
                        string flag=Path.Combine(folder,act+".stop");
                        if (!File.Exists(flag)) File.WriteAllText(flag,"stop");
                        continue;
                    }
                    try
                    {
                        p.Kill();
                    }
                    catch
                    {
                    }
                    throw new OperationCanceledException("NX 중지 · 작업 폴더의 미완성 산출물은 등록하지 않습니다.");
                }
            }
            p.WaitForExit();
            File.AppendAllText(Path.Combine(folder, act + ".stdout.txt"), b.ToString() + Environment.NewLine, Encoding.UTF8);
            return p.ExitCode;
        }
    }
    public Action<int, string> FemProgress = delegate {};
    // Advanced workspace batches retain approval checks at each NX handoff.
    public void Fem(Job j, bool native)
    {
        var settings=s.Copy();
        string approved=j.Approval;
        Action check=delegate {
            Cancelled();
            j.Guard(settings);
            if (j.Approval!=approved) throw new InvalidOperationException("승인 변경");
        };
        check();
        if (native) NativeSweep(j,settings.LargestMesh,settings.Size,false,check);
        else ExportBdf(j,settings,check);
    }

    // The mesh dialog works on the current I_PRT. It never grants a batch approval.
    public void QuickFem(Job j)
    {
        NativeSweep(j,s.LargestMesh,s.Size,false);
    }

    internal string ExportMaterials(Job j, Settings materials)
    {
        if (materials==null) throw new ArgumentNullException("materials");
        string version=j.Hash, source=j.Ideal, mesh=j.Fem, meshHash=j.FemHash;
        Action check=delegate {
            Cancelled();
            if (version!=j.Hash || source!=j.Ideal || mesh!=j.Fem || meshHash!=j.FemHash)
                throw new InvalidOperationException("선택한 I_PRT 또는 FEM이 변경되었습니다.");
            j.CheckMesh();
        };
        return ExportBdf(j,materials,check);
    }

    // Independent thermal analysis only. Use the saved panel boundary if
    // available. The only journal permitted here is a read-only geometry query.
    // The generated BDF is never imported, passed to a mesh builder or used to
    // update a verified NX result.
    string ExportBdf(Job j, Settings materials, Action check)
    {
        check();
        string input=j.Ideal;
        if (File.Exists(input+".panel-nonpanel") || File.Exists(input+".panel-pending"))
            throw new InvalidDataException("분할이 끝난 패널 I_PRT를 선택하세요.");
        var cfg=materials.Copy();
        cfg.CheckCad();
        cfg.CheckMaterials();
        FemProgress(10,"열해석 BDF · 패널 경계 확인");
        Design design=ReadSweepDesign(j);
        check();
        FemProgress(40,"열해석 BDF · 적층과 메시 품질 확인");
        Net grid=cfg.LargestMesh ? Net.BuildLargest(design,cfg,log,false) : Net.Build(design,cfg,log,false);
        check();
        string folder=Fresh(Path.GetDirectoryName(input),"Thermal_BDF");
        try
        {
            FemProgress(75,"열해석 BDF · 물성 및 독립 계산 결과 저장");
            var thermal=new Thermal(grid);
            thermal.Run(folder);
            check();
            thermal.Export(folder);
            string deck=Path.Combine(folder,"thermal.bdf");
            if (!File.Exists(deck) || new FileInfo(deck).Length==0)
                throw new InvalidDataException("열해석 BDF 저장 실패");
            File.WriteAllText(Path.Combine(folder,"materials.txt"),grid.s.Serialize(),Encoding.UTF8);
            File.WriteAllText(Path.Combine(folder,"input.txt"),input+"\r\n"+j.Hash+"\r\n"+
                j.ApprovedAt+" "+j.ApprovedBy+"\r\n",Encoding.UTF8);
            string report=Path.Combine(folder,"quality.txt");
            File.AppendAllText(report,"\r\n독립 열해석용 BDF · 기존 NX FEM과 별도 계산\r\n"+deck+"\r\n",Encoding.UTF8);
            check();
            if (!j.HasQuickMesh && String.IsNullOrEmpty(j.Fem))
            {
                j.Report=report;
                j.Folder=folder;
                j.Result="열해석 BDF 검증 완료";
            }
            j.Record("열해석 BDF 별도 저장 · "+deck);
            FemProgress(100,"열해석 BDF 저장 완료");
            return folder;
        }
        catch (Exception ex)
        {
            RetainFailure(Path.Combine(folder,"thermal.bdf"));
            log("열해석 BDF 중단 · "+ex.Message+" · "+folder);
            throw;
        }
    }
#if PANEL_TESTS
    public static void TestGuard(string dir, Action<string> log)
    {
        string script = Journal("PanelJournal.cs");
        Tests.Assert(script.Contains("class PanelJournal") && script.Contains("class JournalSeq") &&
                     !script.Contains("HashSet<") && !script.Contains("using System.Linq;"), "내장 저널의 참조 검사");
        log("PASS  저널 · NX C# 스크립트의 외부 집합 및 LINQ 참조 제거 확인");
        string folder = Path.Combine(dir, "state");
        if (Directory.Exists(folder) && Directory.GetFileSystemEntries(folder).Length > 0)
            throw new Exception("빈 시험 폴더를 지정하십시오.");
        Directory.CreateDirectory(folder);
        TestReview37(folder,log);
        MeshOnlyTests.Run(folder, log);
        RescueMeshTests.Run(folder, log);
        QuickFemTests.Run(folder, log);
        TestPanelStage(folder, log);
        PartitionTests.Run();
        log("PASS  분할 계획 · 회전 개구부 및 비정형 외곽");
        MappedTests.Run(log);
        MaxMeshTests.Run(log);
        PartResultsTests.Run(dir,log);
        TreeTests.Run(log);
        IdealScopeTests.Run(folder, log);
        ResultPathsTests.Run(folder, log);
        SplitOverlay.Test();
        log("PASS  3D 경계 표시");
        var jobs = new List<Job>();
        Settings s = Settings.Sample();
        for (int i = 0; i < 20; i++)
        {
            string path = Path.Combine(folder, i + ".prt");
            File.WriteAllText(path, "APPROVAL_TEST_ONLY_" + i);
            Job j = Job.New(path, true);
            Tests.Refuse(() => j.Guard(s));
            if (i < 15)
                j.Approve(s);
            jobs.Add(j);
        }
        Tests.Assert(jobs.Count(t => t.Approved) == 15, "승인 필터");
        Job item = jobs[0];
        var time = File.GetLastWriteTimeUtc(item.Ideal);
        File.WriteAllText(item.Ideal, "APPROVAL_TEST_ONLY_X");
        File.SetLastWriteTimeUtc(item.Ideal, time);
        Tests.Refuse(() => item.Guard(s));
        Tests.Assert(item.Status == "Rework" && item.Approval == "", "해시 변경");
        jobs[1].Reset("Rejected", "반려");
        Tests.Refuse(() => jobs[1].Guard(s));
        jobs[2].Reset("Pending", "취소");
        Tests.Refuse(() => jobs[2].Guard(s));
        Settings swapped = s.Copy();
        swapped.Flip = true;
        Tests.Refuse(() => jobs[3].Guard(swapped));
        string old = DataStore.PathName;
        try
        {
            DataStore.PathName = Path.Combine(folder, "batch.xml");
            var db = new DataStore { Jobs = jobs };
            db.Save();
            db.Save();
            Tests.Assert(DataStore.Load().Jobs.Count(t => t.Approved) == 11, "저장 재개");
            Tests.Removal(folder, log);
        }
        finally
        {
            DataStore.PathName = old;
        }
        foreach (Job j in jobs)
            File.Delete(j.Source);
        log("PASS  승인 대기 20 → 선택 15 · 해시 변경 / 반려 / 취소 / 방향 변경 차단 · 재시작 11");
    }
#endif
}
}
