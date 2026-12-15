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
    public string FemHash = "";
    public string Id = Guid.NewGuid().ToString("N"), Source = "", Ideal = "", Hash = "", Approval = "", ApprovedAt = "",
                  ApprovedBy = "", Status = "Pending", Result = "", Folder = "", Review = "", Cad = "", Fem = "",
                  Report = "", Note = "", History = "", FEMConfig = "", Created = "", Modified = "", Bind = "",
                  MasterHash = "", LastCheck = "", Boundary = "";
    public string Comparison = "", LastPreview = "", PreviewReport = "";
    public bool Direct;
    public string QuickGeometry = "", AssemblyOutput = "", OriginalFolder = "";
    public bool HasQuickMesh
    {
        get { return CanGenerate && !String.IsNullOrEmpty(QuickGeometry) && File.Exists(Fem); }
    }
    public bool CanGenerate
    {
        get { return Status != "Rejected" && Status != "Rework" && Result != "CAD 실패" &&
                     !String.IsNullOrEmpty(Hash) && File.Exists(Ideal); }
    }
    internal void CheckInput(string version)
    {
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
        Approval = ApprovedAt = ApprovedBy = Bind = "";
        Status = state;
        Fem = Report = FemHash = QuickGeometry = AssemblyOutput = "";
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
    public List<Job> Jobs = new List<Job>();
    public Settings Config = new Settings();
    public static string PathName =
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "PanelLab", "jobs.xml");
    public static DataStore Load()
    {
        if (!File.Exists(PathName))
            return new DataStore();
        using (var r = File.OpenRead(PathName)) return (DataStore) new XmlSerializer(typeof(DataStore)).Deserialize(r);
    }
    public void Save()
    {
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
    public static string InstallJournal(string path, string act)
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
            return py;
        }
        string src = Path.Combine(path, "panel_" + act + ".cs");
        File.WriteAllText(
            src, Journal("PanelJournal.cs").Replace("__PANEL_RUN_DIRECTORY__", path.Replace("\"", "\"\"")).Replace("__ACTION__", act),
            Encoding.UTF8);
        return src;
    }
    public virtual void Run(string folder, string act, string src, string dst, bool direct = false, string plus = "")
    {
        Cancelled();
        string runner = FindNx("run_journal.exe", s.Runner);
        if (!File.Exists(runner) ||
            !Path.GetFileName(runner).Equals("run_journal.exe", StringComparison.OrdinalIgnoreCase))
            throw new Exception("NX 2007 run_journal.exe 경로를 실행 환경에서 지정하십시오.");
        if (dst != "" && File.Exists(dst))
            throw new Exception("중복 출력 파일 " + dst);
        var content = s.Serialize() + "Action=" + act + "\r\nSource=" + src + "\r\nOutput=" + dst +
                      "\r\nDirect=" + direct + "\r\n" + plus;
        string script = InstallJournal(folder, act);
        string strategy = "Direct", prefix = Path.Combine(folder, act);
        string error = prefix + ".error", retry = prefix + ".retry", ok = prefix + ".ok";
        for (;;)
        {
            Cancelled();
            if ((dst != "" && (File.Exists(dst) || Directory.Exists(dst))) ||
                File.Exists(error) || File.Exists(retry) || File.Exists(ok))
                throw new IOException("기존 NX 결과 또는 상태 파일이 있습니다. " + folder);
            File.WriteAllText(prefix + ".ini", content + "\r\nLoadStrategy=" + strategy + "\r\n", Encoding.UTF8);
            log("NX Open · " + act + "  " + Path.GetFileName(src) + "  " + strategy);
            int exit = JournalProcess(runner, script, folder, act);
            Cancelled();
            if (File.Exists(error))
            {
                string reason = File.ReadAllText(error).Trim();
                string next = File.Exists(retry) ? File.ReadAllText(retry).Trim() : "";
                bool written = File.Exists(ok) || (dst != "" && (File.Exists(dst) || Directory.Exists(dst)));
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
                throw new Exception(act + " 확인 실패 · " + exit + " · " + prefix + ".stdout.txt");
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
            while (!p.WaitForExit(300))
            {
                if (stop)
                {
                    if (act=="split")
                    {
                        string flag=Path.Combine(folder,"split.stop");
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
    public void Fem(Job j, bool native)
    {
        BuildFem(j, native, false, null);
    }
    // The current input is checked at every step. A click does not grant batch approval.
    public void QuickFem(Job j, Settings materials = null)
    {
        BuildFem(j, true, true, materials);
    }
    static string NextFem(string folder, string stem)
    {
        for (int i = 1; i < 10000; i++)
        {
            string path = Path.Combine(folder, stem + (i == 1 ? "" : "_" + i.ToString("00")) + ".fem");
            if (!File.Exists(path) && !Directory.Exists(path))
                return path;
        }
        throw new IOException("사용 가능한 FEM 파일명이 없습니다.");
    }
    void BuildFem(Job j, bool native, bool quick, Settings materials)
    {
        bool meshOnly = quick && materials == null;
        var settings = s;
        string version = j.Hash;
        Action check = () =>
        {
            Cancelled();
            if (quick)
            {
                if (materials != null)
                {
                    if (version != j.Hash) throw new Exception("I_PRT가 변경되었습니다.");
                    j.CheckMesh();
                }
                else j.CheckInput(version);
            }
            else
            {
                j.Guard(settings);
                if (j.Approval != version) throw new Exception("승인 변경");
            }
        };
        check();
        string stem = Path.GetFileNameWithoutExtension(j.Ideal);
        if (stem.Length > 2 && stem.EndsWith("_i", StringComparison.OrdinalIgnoreCase))
            stem = stem.Substring(0, stem.Length - 2);
        string parent = Path.GetDirectoryName(Path.GetFullPath(j.Ideal));
        string origin = Directory.Exists(j.OriginalFolder) ? j.OriginalFolder : Path.GetDirectoryName(j.Source);
        string refs = "ReferenceDir=" + parent + "\r\nOriginalDir=" + origin + "\r\n";
        string folder = Fresh(quick ? parent : settings.Folder, stem + "_fem");
        log("작업 폴더 · " + folder);
        try
        {
            s = materials == null ? settings.Copy() : materials.Copy();
            s.Runner = settings.Runner;
            if (meshOnly)
            {
                s = s.ForMesh();
                s.Up = s.Down = s.Core = s.Glue = 0;
                s.Perfect = true;
                s.Surface = Reference.Inner;
            }
            if (!j.Direct) s.Bodies = "";
            string originalBodies = s.Bodies;
            s.CheckCad();
            if (materials != null) s.CheckMaterials();
            string input = j.Ideal;
            FemProgress(5, "패널 형상 확인 중");
            if (s.CutHoles || s.CutOutline || !String.IsNullOrWhiteSpace(s.Lines))
            {
                input = Path.Combine(folder, stem + "_split.prt");
                Run(folder, "split", j.Ideal, input, true, refs);
                check();
                s.Bodies = File.ReadAllText(Path.Combine(folder, "split.bodies")).Trim();
            }
            FemProgress(24, "적층과 경계 읽는 중");
            Run(folder, "read", input, "", true, refs);
            check();
            Design g = Design.Read(Path.Combine(folder, "read.boundary"));
            FemProgress(40, "메시 생성 및 품질 확인 중");
            Net n = Net.Build(g, s, log, meshOnly);
            s = n.s;
            Cancelled();
            if (meshOnly)
                Thermal.ExportMesh(n, folder);
            else
            {
                Thermal test = new Thermal(n);
                test.Run(folder);
                test.Export(folder);
            }
            string report = Path.Combine(folder, "quality.txt");
            string config = s.Serialize();
            check();
            File.WriteAllText(Path.Combine(folder, quick ? "input.txt" : "approved.txt"),
                              j.Ideal + "\r\n" + (quick ? "" : j.ApprovedAt + " " + j.ApprovedBy + "\r\n") +
                              version + "\r\n" + config, Encoding.UTF8);
            if (!native)
            {
                j.Report = report;
                j.Folder = folder;
                j.Result = "메시 검증 완료";
                j.Record(j.Result);
                return;
            }
            FemProgress(55, "FEM용 파트 생성 중");
            string part = Path.Combine(folder, stem + "_layers.prt");
            Run(folder, "derive", input, part, true, refs);
            check();
            FemProgress(72, meshOnly ? "NX FEM 저장 중" : "열물성 적용 및 FEM 저장 중");
            string target = quick ? NextFem(parent, stem + (meshOnly ? "_i" : "_i_material"))
                                  : Path.Combine(folder, stem + "_fem.fem");
            Run(folder, "fem", "", target, false, refs + "MeshOnly=" + meshOnly + "\r\nWorkPart=" + part);
            check();
            FemProgress(90, "저장된 FEM의 절점과 요소 확인 중");
            Run(folder, "verify", target, "", false, refs + "WorkPart=" + part);
            check();
            string stat = Path.Combine(folder, "material-status.txt");
            if (File.Exists(stat))
            {
                string detail = File.ReadAllText(stat);
                File.AppendAllText(report, Environment.NewLine + detail, Encoding.UTF8);
                log(detail);
            }
            if (materials != null && !File.Exists(Path.Combine(folder, "materials.applied")))
                throw new Exception("NX에서 물성 적용에 실패했습니다. 기존 FEM을 유지합니다. " + stat);
            if (new FileInfo(target).Length == 0) throw new IOException("저장된 FEM이 비어 있습니다.");
            string resultHash = Job.Version(target);
            var geometry = s.Copy();
            geometry.Bodies = originalBodies;
            if (quick && j.Fem != "") j.Record("이전 FEM 보존 · " + j.Fem);
            j.QuickGeometry = meshOnly ? geometry.Serialize() : quick ? j.QuickGeometry : "";
            j.Fem = target;
            j.FemHash = resultHash;
            j.Folder = folder;
            j.Report = report;
            j.FEMConfig = config;
            j.Status = "Mesh Verified";
            j.Result = meshOnly ? (s.Up == 0 ? "FEM 생성 완료 · 전체 두께 기준, 표피 두께 및 물성 미입력"
                                              : "FEM 생성 완료 · 적층 감지, 물성 미입력")
                     : materials != null ? "물성 적용본 생성 완료 · NX에서 물성 및 계면 확인 필요"
                                         : "NX 메시 재확인 · 열물성 및 연결 검토 필요";
            j.Record(j.Result + " · " + target);
            FemProgress(100, j.Result);
        }
        catch (Exception ex)
        {
            if (!quick && j.Approved) j.Status = "Failed";
            j.Record("FEM 중단 · " + ex.Message + " · " + folder);
            throw;
        }
        finally
        {
            s = settings;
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
        QuickFemTests.Run(folder, log);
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
