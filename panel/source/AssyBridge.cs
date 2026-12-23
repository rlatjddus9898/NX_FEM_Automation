using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.Serialization.Json;
using System.Text;

namespace PanelCore
{
public partial class Flow
{
    public const string AssyHash = "48aa491fb65790ab0558dbc1f0bc12ffbc7d4875a3021261c286e84ffc42fb03";
    public Action<int, string> OnProgress37 = delegate {};
    public Action<Job, string, string> OnReview = delegate {};

    internal static bool AssemblyIdeal(string folder, string file)
    {
        if (!File.Exists(file) || !file.EndsWith("_i.prt", StringComparison.OrdinalIgnoreCase)) return false;
        string parent = Path.GetDirectoryName(Path.GetFullPath(file));
        string root = Path.GetFullPath(folder).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        return String.Equals(parent, root, StringComparison.OrdinalIgnoreCase) && new FileInfo(file).Length > 0 &&
               !File.Exists(file + ".panel-pending") && !File.Exists(file + ".panel-nonpanel") &&
               !File.Exists(file + ".panel-cad-only") &&
               (!File.Exists(Path.Combine(folder, "panel-stage.csv")) || IsVerifiedPanel(file));
    }
    internal static string[] AssemblyIdeals(string folder)
    {
        return Array.FindAll(Directory.GetFiles(folder, "*.prt"), file => AssemblyIdeal(folder, file));
    }

    public class Request37
    {
        public string input, output_dir, reference_dir, exclude_text, keep_faces, remove_faces, hole_mode;
        public string engraving_mode = "recessed";
        public double hole_mm, engraving_mm, step_mm;
        public bool promote, preview;
        public string[] selected_parts;
        public string inventory_file, panel_scope;
        public int workers = 1;

        public Request37()
        {
        }
        public Request37(Settings s, string src, string dir, bool direct, bool scan, string[] selectedParts = null)
        {
            input = Path.GetFullPath(src);
            if (selectedParts != null)
            {
                if (direct || scan || selectedParts.Length == 0 ||
                    selectedParts.Any(x=>String.IsNullOrWhiteSpace(x) || !Path.IsPathRooted(x) ||
                        !x.EndsWith(".prt",StringComparison.OrdinalIgnoreCase) || !File.Exists(x) ||
                        String.Equals(Path.GetFullPath(x),input,StringComparison.OrdinalIgnoreCase)))
                    throw new InvalidDataException("선택한 하위 부품 경로를 확인하세요.");
                selected_parts = selectedParts.Select(x=>Path.GetFullPath(x))
                    .Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
            }
            output_dir = dir;
            // The stock journal tries SearchDirectories first for a nonempty reference_dir.
            // Use the actual input of this run, including direct I_PRTs and batch entries.
            reference_dir = Path.GetDirectoryName(input);
            exclude_text = s.Exclusions ?? "";
            keep_faces = s.KeepFaces ?? "";
            remove_faces = s.RemoveFaces ?? "";
            hole_mode = s.HoleMode.ToString();
            hole_mm = s.AssyHole;
            step_mm = s.AssyStep;
            engraving_mm = s.AssyText;
            promote = !direct && s.Promote;
            preview = scan;
            foreach (double limit in new[] { hole_mm, step_mm, engraving_mm })
                if (Double.IsNaN(limit) || Double.IsInfinity(limit) || limit < 0)
                    throw new Exception("이상화 상한을 확인하십시오.");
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
                            OnProgress37(request.preview ? pct : pct * 55 / 100, stage);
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
                                                        "입력 PRT 폴더에서 누락된 참조 파일을 확인하세요.")
                                               .Replace("미리보기 후보 ","후보 ").Replace("미리보기","입력 확인");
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

    public void Cad(Job j, bool inspect, string[] selectedParts = null, bool allPanels=false)
    {
        string runner = FindNx("run_journal.exe", s.Runner);
        if (!File.Exists(runner) ||
            !Path.GetFileName(runner).Equals("run_journal.exe", StringComparison.OrdinalIgnoreCase))
            throw new Exception("NX 2007 run_journal.exe를 찾을 수 없습니다.");
        string src = j.Direct && j.Ideal != "" ? j.Ideal : j.Source;
        string hash = Job.Version(src);
        s.CheckCad();
        if(!inspect)ResultPaths.Begin(j);
        string dir = ResultPaths.Cad(j,inspect);
        if(!inspect)log("결과 폴더 · "+ResultPaths.Root(j));
        var request = new Request37(s, src, dir, j.Direct, inspect, selectedParts);
        if(!inspect && !j.Direct)
        {
            request.panel_scope=allPanels ? "panels" : "selection";
            if (PartResults37.IsLedger(j.TreeLedger))
            {
                if(j.InventoryHash!="" && hash!=j.InventoryHash)
                    throw new IOException("입력 조립품이 변경되었습니다. F5로 트리를 갱신하세요.");
                request.inventory_file=j.TreeLedger;
            }
            else if(selectedParts!=null)
                throw new IOException("선택한 부품의 조립 트리가 없습니다. F5로 갱신하세요.");
        }
        log("블렌드·필렛 제거 · 반경 제한 없음");
        if (!inspect)
        {
            log(s.AssyStep > 0
                ? "홀·블렌드 정리 후 패널 형상에 Replace Face · Solid별 평행면 · 내벽 연장 평면 정렬 · 두 창 유지 · 1° 이내 · 수직거리 " +
                  s.AssyStep.ToString("0.###") + " mm 이내"
                : "단차 교체 꺼짐 · 단차 최대 높이 0 mm");
            log("실행 기록 · Panel.log");
        }
        log("홀 메우기 · " + Settings.HoleScopeLabel(s.HoleMode) + " · 최대 지름·폭 " + s.AssyHole.ToString("0.##") + " mm");
        j.Folder = dir;
        j.LastPreview = j.PreviewReport = "";
        if (!inspect)
        {
            j.PartialCad = false;
            j.SingleResult = "";
            j.Comparison = j.Review = j.Boundary = "";
            j.Reset("Rework", request.selected_parts == null ? "NX ASSY 3.7.7 이상화 시작" :
                    "하위 PRT 선택 이상화 · " + String.Join(" | ", request.selected_parts));
            j.Cad = s.ForIdealization().Serialize(true);
            j.Result = "CAD 실패";
            // Never let an old result become approvable if this run produces no file.
            if (!j.Direct)
                j.Ideal = j.Hash = j.MasterHash = "";
        }
        persist();
        Notify(j, "", "NX ASSY 3.7.7  ·  " + Path.GetFileName(src) + " 불러오는 중");
        try
        {
            Reply37 reply;
            string timing=timingOutput;
            if(!inspect && !j.Direct)timingOutput=Path.Combine(ResultPaths.Root(j),"Panel.log");
            try
            {
                using(TimeNx(inspect?"원본 조회":"홀·블렌드 및 형상 정리",src))
                    reply=Execute37(j,request,runner);
            }
            finally{timingOutput=timing;}
            if (hash != Job.Version(src))
                throw new Exception("처리 중 입력 파일이 변경되었습니다.");
            if(inspect)j.InventoryHash=hash;
            if(ResultPaths.Active && !j.Direct && PartResults37.IsLedger(reply.report))
            {
                var assembly=AssemblyPlan.Read(j,reply.report);
                if(assembly!=null)assembly.CopyParts(Cancelled,log);
            }
            if (inspect && !j.Direct) j.SourceViews.Refresh(reply.review,log);
            j.InventoryRevision = Job.CurrentInventory;
            j.InventoryHash=hash;
            string note = reply.message ?? reply.status;
            if (!inspect)
            {
                string output = FinishPanels(j, src, hash, dir, reply, ref note, request.selected_parts);
                j.PartialCad = reply.status == "partial";
                if (File.Exists(output))
                {
                    if (!output.EndsWith(".prt", StringComparison.OrdinalIgnoreCase) ||
                        !Path.GetFullPath(output).StartsWith(dir + Path.DirectorySeparatorChar,
                                                             StringComparison.OrdinalIgnoreCase))
                        throw new Exception("생성된 I_PRT 경로를 확인하십시오.");
                    j.MasterHash = j.Direct ? "" : hash;
                    j.Attach(output);
                    j.Boundary = output + ".panel-boundary";
                    if (!s.AutoFem || j.Direct) note += " · [FEM 생성]을 누르세요.";
                    j.Result = reply.status == "partial" ? "일부 처리 · CSV 검토 필요" : "I_PRT 분할 및 재열기 확인";
                }
                else if (Directory.Exists(output))
                {
                    j.AssemblyOutput = Path.GetFullPath(output);
                    j.Result = "조립품 · 개별 결과 검토";
                    if (!s.AutoFem || j.Direct) note += " · [FEM 설정] 탭에서 I_PRT를 선택하세요.";
                    j.Ideal = j.Hash = j.MasterHash = "";
                }
                else if (reply.status == "cad_only" || reply.status == "cad_partial")
                {
                    // No verified FEM target. Keep the CAD output in this run's
                    // folder and avoid reactivating an older direct I_PRT.
                    j.Ideal = j.Hash = j.MasterHash = "";
                    j.Status = "Pending";
                    j.Result = reply.status == "cad_partial" ? "CAD 저장 · 분할 검토 필요 · FEM 제외"
                                                             : "PRT 이상화 완료 · 패널 분할 제외";
                    j.PartialCad = reply.status=="cad_partial";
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
            if (!j.Direct)
            {
                if (PartResults37.IsLedger(reply.report)) j.TreeLedger=reply.report;
                else if (!inspect && j.SingleResult!="") j.TreeLedger="";
                if (!inspect) PartResults37.TryCapture(j,log);
            }
            if(!inspect && ResultPaths.Active)
            {
                var dest=ResultPaths.Root(j);
                ResultPaths.WriteLog(Path.Combine(dest,"Panel.log"),j.Result+" · "+note.Split('\n')[0].Trim());
                note=j.Result+" · "+dest;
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
            if(!inspect)ResultPaths.WriteLog(Path.Combine(ResultPaths.Root(j),"Panel.log"),ex.Message);
            j.Record(ex.Message);
            throw;
        }
    }
}
}
