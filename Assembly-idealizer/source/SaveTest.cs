using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

namespace AssyIdealizer
{
    /// <summary>Finds out what makes NX crash when the user saves the SIM. Works on copies only.</summary>
    public partial class Engine
    {
        public const string SaveTestFolder = "save_test";

        /// <summary>What is left out of the SIM, one after the other. Couplings use the groups, so they go first.</summary>
        static readonly string[][] LeftOut = { new[] { "couplings", "열 커플링" }, new[] { "loads", "발열 하중과 Field" }, new[] { "groups", "요소 그룹" }, new[] { "solution", "솔루션" } };

        enum Try { Yes, Crashed, Unknown }

        /// <summary>
        /// The answer in words, then a code that says the same in a few letters: 성연 cannot send files from the company network. The details
        /// and the logs of NX are in the folder save_test of the result.
        /// </summary>
        internal string TestSave(string folder, string runner)
        {
            if (!IsRunner(runner))
                throw new Exception("NX의 run_journal.exe를 찾지 못했습니다.");
            folder = Path.GetFullPath(folder);
            string afm = AfmModel.Read(folder).Afm;
            string sim = Directory.GetFiles(folder, Path.GetFileNameWithoutExtension(afm) + "_sim*.sim").OrderByDescending(File.GetLastWriteTimeUtc).FirstOrDefault();
            if (sim == null)
                throw new Exception("결과 폴더에 SIM이 없습니다.");
            NewRun(runner);
            string scripts = At("savetest"), copies = At("copies"), report = Path.Combine(folder, SaveTestFolder);
            Directory.CreateDirectory(scripts);
            Directory.CreateDirectory(report);
            File.WriteAllBytes(Path.Combine(scripts, "SimCommon.py"), Resource("SimCommon.py"));
            File.WriteAllText(At("SaveTest.py"), Encoding.UTF8.GetString(Resource("SaveTest.py")).Replace("__WORK__", new JavaScriptSerializer().Serialize(WorkDir)), Utf);
            // The latest logs of the user's own NX are the ones with the crash.
            foreach (string log in NxLogs().Take(3))
                CopyLog(log, Path.Combine(report, "NX_" + Path.GetFileName(log)));

            var files = new[] { "*.prt", "*.fem", "*.afm" }.SelectMany(p => Directory.GetFiles(folder, p)).Concat(new[] { sim }).ToList();
            var lines = new List<string> { "SIM 저장 시험 " + DateTime.Now.ToString("yyyy-MM-dd HH:mm") + ", " + Path.GetFileName(sim) };
            string answer;
            try
            {
                int step = 0;
                Func<string, string, string, string[], Try> attempt = (title, file, how, without) => {
                    Try saved = TrySave(++step, title, folder, files, copies, Path.GetFileName(file), how, without, runner, report);
                    code += saved == Try.Yes ? "O" : saved == Try.Crashed ? "X" : "?";
                    lines.Add(step + ". " + title + ": " + (saved == Try.Yes ? "저장됨" : saved == Try.Crashed ? "NX가 꺼짐" : "확인하지 못함") + lastNote);
                    return saved;
                };
                answer = Search(attempt, sim, afm) + "\n진단 코드 " + code + (crashedIn == "" ? "" : ", " + crashedIn);
                string own = NxLogs().Select(CrashModules).FirstOrDefault(m => m != "");
                if (own != null && own != crashedIn)
                    answer += ", 최근 NX " + own;
            }
            finally
            {
                try { Directory.Delete(copies, true); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
            }
            lines.Add("");
            lines.Add(answer);
            File.WriteAllLines(Path.Combine(report, "result.txt"), lines, new UTF8Encoding(true));
            return answer;
        }

        string Search(Func<string, string, string, string[], Try> attempt, string sim, string afm)
        {
            var none = new string[0];
            const string Unsure = "시험을 끝까지 하지 못해 원인을 가려내지 못했습니다.", Only = " NX에서 [작업 파트만 저장]을 쓰면 SIM은 저장됩니다.";
            Try whole = attempt("SIM을 AFM, FEM과 함께 저장", sim, "all", none);
            if (whole == Try.Yes && attempt("SIM을 다른 이름으로 저장 (Save As)", sim, "as", none) == Try.Crashed)
                return "그냥 저장은 되고 Save As에서만 NX가 꺼집니다. [작업 파트만 저장]을 쓰세요.";
            if (whole == Try.Yes)
                return "화면 없이 실행한 NX에서는 SIM이 정상으로 저장됩니다. 파일 내용보다 NX 화면이나 미리보기 쪽 문제일 가능성이 큽니다.";
            if (whole == Try.Unknown)
                return Unsure;
            Try alone = attempt("AFM만 열어 FEM과 함께 저장", afm, "all", none);
            if (alone == Try.Unknown)
                return Unsure;
            if (alone == Try.Crashed)
                return SearchFem(attempt, afm, Path.GetDirectoryName(sim)) + Only;
            if (attempt("함께 저장되는 파일을 하나씩 저장", sim, "each", none) == Try.Crashed && culprit != "")
                return "SIM이 아니라 함께 저장되는 " + culprit + " 파일을 저장할 때 NX가 꺼집니다." + Only;
            Try only = attempt("SIM 파일만 저장", sim, "only", none);
            string way = only == Try.Yes ? Only : "";
            var without = new List<string>();
            foreach (string[] kind in LeftOut)
            {
                without.Add(kind[0]);
                Try saved = attempt(kind[1] + "까지 빼고 저장", sim, "all", without.ToArray());
                if (saved == Try.Unknown)
                    return Unsure + way;
                if (saved == Try.Yes)
                    return "SIM의 " + kind[1] + " 때문에 NX가 꺼집니다. 빼면 저장됩니다." + way;
            }
            return "내용을 모두 뺀 SIM도 저장하면 NX가 꺼집니다. SIM과 AFM의 연결 쪽 문제입니다." + way;
        }

        /// <summary>The AFM crashes as well, as 성연 saw on 2026-12-24, even a FEM alone. The smallest FEM is enough to tell more.</summary>
        string SearchFem(Func<string, string, string, string[], Try> attempt, string afm, string folder)
        {
            var none = new string[0];
            Func<string, string> cad = f => Path.Combine(Path.GetDirectoryName(f), PartStem(f) + "_i.prt");
            string fem = Directory.GetFiles(folder, "*.fem").Where(f => File.Exists(cad(f))).OrderBy(f => new FileInfo(f).Length).FirstOrDefault();
            if (fem == null)
                return "AFM만 저장해도 NX가 꺼집니다. 커플링 문제가 아닙니다.";
            string name = Path.GetFileName(fem);
            Try saved = attempt("FEM 하나를 _i.prt와 함께 저장", fem, "all", none);
            if (saved != Try.Crashed)
            {
                attempt("AFM과 함께 저장되는 파일을 하나씩 저장", afm, "each", none);
                return (culprit != "" ? culprit + " 파일을 저장할 때 NX가 꺼집니다." : "AFM을 저장하면 NX가 꺼지고, FEM 하나(" + name + ")는 꺼지지 않습니다.") + " 커플링 문제가 아닙니다.";
            }
            Try own = attempt("FEM 파일만 저장", fem, "only", none), ideal = attempt("_i.prt만 열어 원본과 함께 저장", cad(fem), "all", none),
                renamed = attempt("FEM 이름을 바꿔 _i.prt와 함께 저장", fem, "renamed", none);
            if (renamed == Try.Yes)
                return "FEM과 _i.prt의 이름이 같아서 저장할 때 NX가 꺼집니다. FEM 이름을 바꾸면 저장됩니다. 1.16.0 이후로 새로 실행하면 이름이 겹치지 않습니다.";
            if (ideal == Try.Crashed)
                return "FEM 없이 _i.prt만 저장해도 NX가 꺼집니다. 이상화한 PRT 쪽 문제입니다.";
            return own == Try.Crashed ? "FEM 파일 하나(" + name + ")만 저장해도 NX가 꺼집니다. FEM 내용 쪽 문제입니다."
                                      : "FEM(" + name + ")을 _i.prt와 함께 저장할 때만 NX가 꺼집니다. 이름을 바꿔도 같습니다.";
        }

        /// <summary>What the last attempt said, for the report.</summary>
        string lastNote = "";
        /// <summary>The file that NX was saving when it crashed, if the attempt saved them one by one.</summary>
        string culprit = "";
        /// <summary>One letter per attempt, O saved, X crashed, ? unknown. crashedIn has the modules of NX that the log names.</summary>
        string code = "", crashedIn = "";

        /// <summary>The libraries of NX named last before a crash, nearest first. Empty if the log tells of none.</summary>
        static string CrashModules(string log)
        {
            try
            {
                using (var file = new FileStream(log, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                using (var reader = new StreamReader(file))
                {
                    file.Seek(-Math.Min(file.Length, 200000), SeekOrigin.End);
                    string text = reader.ReadToEnd();
                    Match crash = Regex.Match(text, "access violation|caught signal|unhandled exception|abnormal termination", RegexOptions.IgnoreCase);
                    if (!crash.Success)
                        return "";
                    var names = Regex.Matches(text.Substring(crash.Index), @"\b(\w+)\.dll\b", RegexOptions.IgnoreCase).Cast<Match>().Select(m => m.Groups[1].Value.ToLowerInvariant())
                                     .Where(n => !Regex.IsMatch(n, "^(ntdll|kernel|msvc|vcruntime|ucrt|user32|libsyss)")).Distinct().Take(3).ToList();
                    return names.Count == 0 ? "" : String.Join("+", names);
                }
            }
            catch (IOException) { return ""; }
            catch (UnauthorizedAccessException) { return ""; }
        }

        Try TrySave(int step, string title, string folder, List<string> files, string copies, string file, string how, string[] without, string runner, string report)
        {
            CheckStop();
            lastNote = culprit = "";
            string overall = "SIM 저장 시험 " + step;
            Report(new Progress { overall = overall, file = file, stage = "파일 복사", percentage = "" });
            if (Directory.Exists(copies))
                Directory.Delete(copies, true);
            Directory.CreateDirectory(copies);
            foreach (string source in files)
            {
                CheckStop();
                string target = Path.Combine(copies, Path.GetFileName(source));
                File.Copy(source, target);
                File.SetAttributes(target, FileAttributes.Normal);
            }
            foreach (string end in new[] { "stage", "ok", "error" })
                File.Delete(At("savetest." + end));
            File.WriteAllText(At("savetest.json"), new JavaScriptSerializer().Serialize(new { file = Path.Combine(copies, file), how, without }), Utf);
            DateTime begun = DateTime.UtcNow;
            string output = Launch(null, At("SaveTest.py"), () => new Progress { overall = overall, file = file, stage = title + " · " + ReadShared(At("savetest.stage")), percentage = "" });
            CheckStop();
            foreach (string line in output.Split('\n').Where(l => l.StartsWith("변경된 파트: ")))
                lastNote += "\n   " + line.Trim();
            if (File.Exists(At("savetest.ok")))
            {
                string note = File.ReadAllText(At("savetest.ok"), Encoding.UTF8);
                lastNote = (note == "" ? "" : ", " + note) + lastNote;
                return Try.Yes;
            }
            string stage = ReadShared(At("savetest.stage"));
            foreach (string log in NxLogs().Where(l => File.GetLastWriteTimeUtc(l) >= begun).Take(1))
            {
                string modules = CrashModules(log);
                crashedIn = modules == "" ? crashedIn : modules;
                CopyLog(log, Path.Combine(report, "step" + step + "_" + Path.GetFileName(log)));
            }
            if (File.Exists(At("savetest.error")))
                lastNote = ", " + File.ReadAllText(At("savetest.error"), Encoding.UTF8) + lastNote;
            culprit = stage.StartsWith("저장 ") ? stage.Substring(3) : "";
            if (culprit != "")
                lastNote = ", " + culprit + lastNote;
            // Without the stage NX has ended before it saved, for example for want of a license.
            return !File.Exists(At("savetest.error")) && stage.StartsWith("저장") ? Try.Crashed : Try.Unknown;
        }

        /// <summary>The newest first.</summary>
        static List<string> NxLogs()
        {
            var logs = new List<string>();
            foreach (string folder in new[] { Environment.GetEnvironmentVariable("UGII_TMP_DIR"), Path.GetTempPath() }.Where(f => !String.IsNullOrEmpty(f) && Directory.Exists(f)))
                logs.AddRange(Directory.GetFiles(folder, "*.syslog"));
            return logs.Distinct(StringComparer.OrdinalIgnoreCase).OrderByDescending(File.GetLastWriteTimeUtc).ToList();
        }

        /// <summary>NX may still be writing it.</summary>
        static void CopyLog(string source, string target)
        {
            try
            {
                using (var from = new FileStream(source, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                using (var to = File.Create(target))
                    from.CopyTo(to);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }
}
