using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.Serialization.Json;
using System.Text;

namespace PanelCore
{
public partial class Flow
{
    public const string AssyHash = "48aa491fb65790ab0558dbc1f0bc12ffbc7d4875a3021261c286e84ffc42fb03";
    public Action<int, string> OnProgress37 = delegate {};
    public Action<Job, string, string> OnReview = delegate {};

    internal static string[] AssemblyIdeals(string folder)
    {
        return Array.FindAll(Directory.GetFiles(folder, "*.prt"), file =>
            file.EndsWith("_i.prt", StringComparison.OrdinalIgnoreCase) && new FileInfo(file).Length > 0);
    }

    public class Request37
    {
        public string input, output_dir, reference_dir, exclude_text;
        public string engraving_mode = "recessed";
        public double hole_mm, blend_mm, engraving_mm, step_mm;
        public bool promote, preview;
        public int workers = 1;

        public Request37()
        {
        }
        public Request37(Settings s, string src, string dir, bool direct, bool scan)
        {
            input = Path.GetFullPath(src);
            output_dir = dir;
            // The stock journal tries SearchDirectories first for a nonempty reference_dir.
            // Use the actual input of this run, including direct I_PRTs and batch entries.
            reference_dir = Path.GetDirectoryName(input);
            exclude_text = s.Exclusions ?? "";
            hole_mm = s.AssyHole;
            blend_mm = s.AssyBlend;
            step_mm = s.AssyStep;
            engraving_mm = s.AssyText;
            promote = !direct && s.Promote;
            preview = scan;
            foreach (double limit in new[] { hole_mm, blend_mm, step_mm, engraving_mm })
                if (Double.IsNaN(limit) || Double.IsInfinity(limit) || limit < 0)
                    throw new Exception("이상화 상한을 확인하십시오.");
            if (hole_mm + blend_mm + step_mm + engraving_mm == 0)
                throw new Exception("이상화할 항목의 상한을 한 개 이상 지정하십시오.");
        }
    }
    public class Reply37
    {
        public string status, message, output, report, review, stage, overall, file, percentage, detail_percent;
    }
    static Reply37 ReadReply(string path)
    {
        using (var f = new FileStream(
                   path, FileMode.Open, FileAccess.Read,
                   FileShare.ReadWrite |
                       FileShare.Delete)) return (Reply37) new DataContractJsonSerializer(typeof(Reply37))
            .ReadObject(f);
    }

    // NX is the only writer of the index. Neither a missing view nor a slow draw
    // should interrupt a native save or invalidate an otherwise usable PRT.
    void Notify(Job job, string index, string text)
    {
        try
        {
            OnReview(job, index, text);
        }
        catch (Exception e)
        {
            log("비교 표시 오류 · " + e.Message);
        }
    }
    Reply37 Execute37(Job job, Request37 request, string runner)
    {
        string folder = request.output_dir;
        string journal = InstallJournal(folder, "assy");
        string wire = Path.Combine(folder, "job.json");
        using (var f = new FileStream(wire, FileMode.CreateNew, FileAccess.Write)) new DataContractJsonSerializer(
            typeof(Request37))
            .WriteObject(f, request);
        var start = new ProcessStartInfo(
            runner, "\"" + journal + "\"") { WorkingDirectory = folder, UseShellExecute = false, CreateNoWindow = true,
                                             RedirectStandardError = true, RedirectStandardOutput = true };
        start.EnvironmentVariables["NX_IDEALIZE_JOB"] = wire;
        var console = new StringBuilder();
        DataReceivedEventHandler write = (o, e) =>
        {
            if (e.Data != null)
                lock (console) console.AppendLine(e.Data);
        };
        string index = "", stage = "NX 실행 중", previous = "";
        using (var process = new Process { StartInfo = start })
        {
            process.OutputDataReceived += write;
            process.ErrorDataReceived += write;
            Cancelled();
            process.Start();
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
            bool finished;
            string progressKey = "";
            do
            {
                finished = process.WaitForExit(240);
                if (stop && !finished && !File.Exists(wire + ".stop"))
                {
                    try
                    {
                        File.WriteAllText(wire + ".stop", "stop");
                    }
                    catch (IOException)
                    { /* retry after next poll */
                    }
                }
                try
                {
                    if (index == "" && File.Exists(wire + ".live"))
                        index = File.ReadAllText(wire + ".live", Encoding.UTF8).Trim();
                    if (File.Exists(wire + ".progress.json"))
                    {
                        var info = ReadReply(wire + ".progress.json");
                        stage = info.file + "  ·  " + info.stage + "  ·  " + info.overall;
                        int pct;
                        if (stage != progressKey && Int32.TryParse(info.percentage, out pct))
                        {
                            progressKey = stage;
                            OnProgress37(pct, stage);
                        }
                    }
                    if (stop)
                        stage = "중지 요청 · NX 작업을 안전하게 마치는 중입니다.";
                    string stamp =
                        stage + "|" + index + (File.Exists(index) ? new FileInfo(index).Length.ToString() : "");
                    if (stamp != previous)
                    {
                        Notify(job, index, stage);
                        previous = stamp;
                    }
                }
                catch (Exception e)
                {
                    if (finished)
                        log("비교 진행 기록 · " + e.Message);
                }
            } while (!finished);
            process.WaitForExit();
            File.WriteAllText(wire + ".stdout.txt", console.ToString(), Encoding.UTF8);
            if (!File.Exists(wire + ".result.json"))
                throw new Exception("NX 결과가 없습니다. 종료 코드 " + process.ExitCode + " · " + folder);
            var result = ReadReply(wire + ".result.json");
            if (result.message != null)
                result.message = result.message.Replace("위 파일이 들어 있는 폴더를 [참조 폴더]에 지정하세요.",
                                                        "입력 PRT 폴더에서 누락된 참조 파일을 확인하세요.");
            result.review = String.IsNullOrEmpty(result.review) ? index : result.review;
            if (request.preview)
            {
                job.LastPreview = result.review;
                job.PreviewReport = result.report ?? "";
            }
            else
            {
                job.Comparison = result.review;
                job.Review = result.report ?? "";
            }
            Notify(job, result.review, result.message);
            if (result.status == "stopped")
                throw new OperationCanceledException(result.message);
            if (process.ExitCode != 0 ||
                (result.status != "ok" && result.status != "unchanged" && result.status != "partial" &&
                 !(request.preview && result.status == "preview")))
                throw new Exception(result.message ?? "NX ASSY 응답 오류");
            return result;
        }
    }

    public void Cad(Job j, bool inspect)
    {
        string runner = FindNx("run_journal.exe", s.Runner);
        if (!File.Exists(runner) ||
            !Path.GetFileName(runner).Equals("run_journal.exe", StringComparison.OrdinalIgnoreCase))
            throw new Exception("상단의 NX 경로에서 NX 2007 run_journal.exe를 선택하십시오.");
        string src = j.Direct && j.Ideal != "" ? j.Ideal : j.Source;
        string hash = Job.Version(src);
        string dir = Fresh(s.Folder, Path.GetFileNameWithoutExtension(src) + (inspect ? "_preview" : "_ideal"));
        var request = new Request37(s, src, dir, j.Direct, inspect);
        j.Folder = dir;
        j.LastPreview = j.PreviewReport = "";
        if (!inspect)
        {
            j.Comparison = j.Review = j.Boundary = "";
            j.Reset("Rework", "NX ASSY 3.7.7 이상화 시작");
            j.Cad = s.Serialize(true);
            j.Result = "CAD 실패";
            // Never let an old result become approvable if this run produces no file.
            if (!j.Direct)
                j.Ideal = j.Hash = j.MasterHash = "";
        }
        persist();
        Notify(j, "", "NX ASSY 3.7.7  ·  " + Path.GetFileName(src) + " 불러오는 중");
        try
        {
            var reply = Execute37(j, request, runner);
            if (hash != Job.Version(src))
                throw new Exception("처리 중 입력 파일이 변경되었습니다.");
            string note = reply.message ?? reply.status;
            if (!inspect)
            {
                string output = reply.output ?? "";
                if (Directory.Exists(output))
                {
                    output = Path.GetFullPath(output);
                    if (!output.StartsWith(dir + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                        throw new Exception("조립품 결과 폴더를 확인하십시오.");
                    string[] parts = AssemblyIdeals(output);
                    if (parts.Length == 1) output = parts[0];
                    if (parts.Length == 0) output = "";
                }
                if (File.Exists(output))
                {
                    if (!output.EndsWith(".prt", StringComparison.OrdinalIgnoreCase) ||
                        !Path.GetFullPath(output).StartsWith(dir + Path.DirectorySeparatorChar,
                                                             StringComparison.OrdinalIgnoreCase))
                        throw new Exception("생성된 I_PRT 경로를 확인하십시오.");
                    j.MasterHash = j.Direct ? "" : hash;
                    j.Attach(output);
                    note += " · [FEM 생성]을 누르세요.";
                    j.Result = reply.status == "partial" ? "일부 처리 · CSV 검토 필요" : "I_PRT 저장 완료";
                }
                else if (Directory.Exists(output))
                {
                    j.AssemblyOutput = Path.GetFullPath(output);
                    j.Result = "조립품 · 개별 결과 검토";
                    note += " · [FEM 생성]을 누르고 결과 폴더에서 원하는 부품의 I_PRT를 선택하세요. " + output;
                    j.Ideal = j.Hash = j.MasterHash = "";
                }
                else if (reply.status == "unchanged")
                {
                    j.Result = "변경 없음";
                    if (j.Direct)
                    {
                        j.Attach(src);
                        note += " · 기존 I_PRT로 [FEM 생성]을 누르세요.";
                    }
                }
                else
                    throw new Exception("결과 PRT 경로를 확인하십시오. " + note);
            }
            j.Record(note);
            Notify(j, reply.review, note);
        }
        catch (Exception ex)
        {
            if (!inspect)
            {
                j.Status = "Failed";
                j.Result = "CAD 실패";
            }
            j.Record(ex.Message);
            throw;
        }
    }
}
}
