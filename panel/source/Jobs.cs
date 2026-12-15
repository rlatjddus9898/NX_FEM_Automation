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
        Fem = Report = "";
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
    public void Run(string folder, string act, string src, string dst, bool direct = false, string plus = "")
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
        File.WriteAllText(Path.Combine(folder, act + ".ini"), content, Encoding.UTF8);
        string script = InstallJournal(folder, act);
        log("NX Open · " + act + "  " + Path.GetFileName(src));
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
            File.WriteAllText(Path.Combine(folder, act + ".stdout.txt"), b.ToString(), Encoding.UTF8);
            Cancelled();
            string error = Path.Combine(folder, act + ".error");
            if (File.Exists(error))
                throw new Exception(act + " · " + File.ReadAllText(error));
            if (p.ExitCode != 0 || !File.Exists(Path.Combine(folder, act + ".ok")) ||
                dst != "" && (!File.Exists(dst) || new FileInfo(dst).Length == 0))
                throw new Exception(act + " 확인 실패 · " + p.ExitCode + " · " +
                                    b.ToString().Trim().Substring(0, Math.Min(b.ToString().Trim().Length, 480)) + "  " +
                                    folder);
        }
    }
    public string Sample(int n)
    {
        string dir = Fresh(s.Folder, "NX_TC" + n.ToString("00"));
        string path = Path.Combine(dir, "Panel_TC" + n.ToString("00") + ".prt");
        Run(dir, "sample", "", path, false, "Fixture=" + n);
        return path;
    }
    public void Fem(Job j, bool native)
    {
        j.Guard(s);
        string version = j.Approval;
        var settings = s;
        s = settings.Copy();
        if (!j.Direct)
            s.Bodies = "";
        string stem = Path.GetFileNameWithoutExtension(j.Ideal);
        if (stem.EndsWith("_i", StringComparison.OrdinalIgnoreCase))
            stem = stem.Substring(0, stem.Length - 2);
        string folder = Fresh(s.Folder, stem + "_fem");
        j.Folder = folder;
        j.Fem = "";
        j.Report = "";
        j.FEMConfig = s.Serialize();
        j.Status = "Approved";
        j.Record("FEM · " + version);
        persist();
        try
        {
            s.CheckCad();
            string input = j.Ideal;
            if (s.CutHoles || s.CutOutline || !String.IsNullOrWhiteSpace(s.Lines))
            {
                input = Path.Combine(folder, stem + "_split.prt");
                Run(folder, "split", j.Ideal, input, true);
                Check(j, version, settings);
                s.Bodies = File.ReadAllText(Path.Combine(folder, "split.bodies")).Trim();
            }
            Run(folder, "read", input, "", true);
            Check(j, version, settings);
            Design g = Design.Read(Path.Combine(folder, "read.boundary"));
            Net n = Net.Build(g, s, log);
            s = n.s;
            Cancelled();
            Thermal test = new Thermal(n);
            test.Run(folder);
            test.Export(folder);
            j.Report = Path.Combine(folder, "quality.txt");
            j.FEMConfig = s.Serialize();
            Check(j, version, settings);
            File.WriteAllText(Path.Combine(folder, "approved.txt"),
                              j.Ideal + "\r\n" + j.ApprovedAt + " " + j.ApprovedBy + "\r\n" + version + "\r\n" +
                                  j.FEMConfig,
                              Encoding.UTF8);
            if (!native)
            {
                j.Status = "Approved";
                j.Result = "독립 메시 검증 완료";
                j.Record(j.Result);
                return;
            }
            string part = Path.Combine(folder, stem + "_layers.prt");
            Run(folder, "derive", input, part, true);
            Check(j, version, settings);
            string target = Path.Combine(folder, stem + "_fem.fem");
            Run(folder, "fem", "", target, false, "WorkPart=" + part);
            Check(j, version, settings);
            Run(folder, "verify", target, "");
            Check(j, version, settings);
            j.Fem = target;
            j.FemHash = Job.Version(target);
            j.Status = "Mesh Verified";
            j.Result = "NX 메시 재확인 · 열물성 및 연결 검토 필요";
            j.Record(j.Result);
            string stat = Path.Combine(folder, "material-status.txt");
            if (File.Exists(stat))
            {
                string detail = File.ReadAllText(stat);
                File.AppendAllText(j.Report, Environment.NewLine + detail, Encoding.UTF8);
                log(detail);
            }
        }
        catch (Exception ex)
        {
            if (j.Approved)
                j.Status = "Failed";
            j.Result = "FEM 중단";
            j.Record(ex.Message);
            throw;
        }
        finally
        {
            s = settings;
        }
    }
    void Check(Job j, string version, Settings cfg)
    {
        Cancelled();
        j.Guard(cfg);
        if (j.Approval != version)
            throw new Exception("승인 변경");
    }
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
}
}
