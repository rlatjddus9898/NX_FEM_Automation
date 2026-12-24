using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

namespace AssyIdealizer
{
    /// <summary>Limits are in mm. 0 turns a feature off.</summary>
    public class Settings
    {
        public double Hole { get; set; }
        public double Blend { get; set; }
        public double Engraving { get; set; }
        public double Step { get; set; }
        /// <summary>Off processes every part, whatever the rules say.</summary>
        public bool Exclude { get; set; }
        /// <summary>The parts with one of these in the name are circuit boards.</summary>
        public string BoardWords { get { return Boards.Words; } set { Boards.Words = value ?? ""; } }
        public List<ExcludeRule> ExcludeRules { get; set; }
        /// <summary>CON and VRRAM, new in 1.13.0, are in the rules.</summary>
        public bool ShortNames { get; set; }
        /// <summary>The names of 1.6.2. Read once, so that names added by the user are kept.</summary>
        public string SkipNames { get; set; }
        public bool MakeFem { get; set; }
        public bool MakeAfm { get; set; }
        /// <summary>Bolted and bonded contacts as thermal couplings in a SIM of the AFM.</summary>
        public bool MakeCoupling { get; set; }
        /// <summary>TET edge length. 0 lets NX choose.</summary>
        public double ElementSize { get; set; }
        public List<Material> Materials { get; set; }
        /// <summary>The material for thermal pads, new in 1.12.0, was offered once. The user may have deleted it since.</summary>
        public bool PadMaterial { get; set; }
        /// <summary>Contacts without bolts: the kind and its values for every pair of parts ("A|B").</summary>
        public Dictionary<string, ContactType> Contacts { get; set; }
        /// <summary>성연 corrected the conductivity of leads from 0.33 to 0.033 W/mmK in 1.15.0. Saved contacts with the old default were changed once.</summary>
        public bool LeadCorrected { get; set; }
        public string Runner { get; set; }
        /// <summary>Opens the 3D window that shows the FEMs and the couplings during the run.</summary>
        public bool ShowLive { get; set; }
        /// <summary>How many NX idealize and mesh at the same time.</summary>
        public int Workers { get; set; }
        public const int MostWorkers = 8; // as in NX_Assy_37.py

        public Settings()
        {
            Hole = 25;
            Blend = 25;
            Engraving = .6;
            MakeFem = true;
            MakeAfm = true;
            MakeCoupling = true;
            ShowLive = true;
            Workers = MostWorkers;
            Exclude = true;
            ExcludeRules = ExcludeRule.Defaults();
            Runner = "";
            Materials = Material.Defaults();
            Contacts = new Dictionary<string, ContactType>();
        }

        /// <summary>exclude_text of the journal.</summary>
        public string ExcludeText()
        {
            return Exclude ? String.Join(", ", ExcludeRules.Where(r => r.On).SelectMany(r => r.Forms())) : "";
        }

        static string FilePath { get { return Path.Combine(Engine.Home, "settings.json"); } }

        public static Settings Load()
        {
            try
            {
                if (File.Exists(FilePath))
                {
                    var saved = new JavaScriptSerializer().Deserialize<Settings>(File.ReadAllText(FilePath)) ?? new Settings();
                    if (saved.SkipNames != null)
                    {
                        // V3004 and the like are covered by V####.
                        string own = String.Join(",", ExcludeRule.Split(saved.SkipNames).Where(w => !Regex.IsMatch(w, @"^([Vv][ _-]?\d{4}|connector|커넥터)$", RegexOptions.IgnoreCase)));
                        saved.ExcludeRules.AddRange(ExcludeRule.Own(own));
                        saved.SkipNames = null;
                    }
                    if (!saved.ShortNames)
                        ExcludeRule.Update(saved.ExcludeRules);
                    saved.ShortNames = true;
                    if (!saved.PadMaterial)
                    {
                        if (!saved.Materials.Any(m => m.Name == Material.Pad))
                            saved.Materials.Add(new Material { Name = Material.Pad });
                        saved.PadMaterial = true;
                    }
                    // Values of an older version that no longer fit.
                    saved.Contacts = saved.Contacts.Where(c => c.Value != null && c.Value.Problem() == "").ToDictionary(c => c.Key, c => c.Value);
                    if (!saved.LeadCorrected)
                        foreach (ContactType lead in saved.Contacts.Values.Where(c => c.Name == ContactType.Lead && c.Values["k"] == .33))
                            lead.Values["k"] = .033;
                    saved.LeadCorrected = true;
                    return saved;
                }
            }
            catch (Exception ex)
            {
                if (!(ex is IOException || ex is UnauthorizedAccessException || ex is ArgumentException ||
                      ex is InvalidOperationException))
                    throw;
            }
            return new Settings { ShortNames = true, PadMaterial = true, LeadCorrected = true };
        }

        public void Save()
        {
            Directory.CreateDirectory(Engine.Home);
            File.WriteAllText(FilePath, new JavaScriptSerializer().Serialize(this));
        }
    }

    public class Progress
    {
        public string file { get; set; }
        public string stage { get; set; }
        public string overall { get; set; }
        public string percentage { get; set; }
        /// <summary>With several NX: every part in work and its stage.</summary>
        public Dictionary<string, string> Active;
        /// <summary>The stage of the scan for bolts and contacts that goes on beside this step, or empty.</summary>
        public string Beside = "";
        /// <summary>That scan is done, before the couplings needed it.</summary>
        public bool Scanned;
    }

    public class Reply
    {
        public string status { get; set; }
        public string message { get; set; }
        public string output { get; set; }
        public string report { get; set; }
    }

    public class PartRow
    {
        /// <summary>The PRT is saved, but shapes are left that NX could not remove, or the journal only has a remark.</summary>
        public const string Partly = "이상화 일부 남음", Unsure = "이상화 확인 필요";
        public string Source, Status, Output, Detail;
        public string Fem = "", FemInfo = "", FemError = "";
        public bool Saved { get { return Output != ""; } }
        /// <summary>
        /// What the window says about the part. 성연 only wants to see whether there is a FEM, without failures or reasons.
        /// Those are in parts.txt of the run.
        /// </summary>
        public string FemState
        {
            get { return Fem != "" ? "생성" : Status == "제외" ? "제외" : Status == "하위 부품만 처리" || Status == "솔리드 없음" || Status == "순환 참조" ? "해당 없음" : "미생성"; }
        }
        public bool Problem
        {
            get { return Status == "실패" || Status == "참조 미해결" || Status == Partly || Status == Unsure || Status == "중지" || Status == "미실행"; }
        }
    }

    /// <summary>
    /// Runs the unmodified NX ASSY 3.7 journal on one assembly. The journal walks every
    /// component level and saves each unique part as *_i.prt. Source parts are never saved.
    /// FemFlow.cs then adds one FEM per *_i.prt and the top-level assembly FEM.
    /// </summary>
    public partial class Engine
    {
        const string Journal = "NX_Assy_37.py";
        const string JournalHash = "48aa491fb65790ab0558dbc1f0bc12ffbc7d4875a3021261c286e84ffc42fb03";
        static readonly Encoding Utf = new UTF8Encoding(false);

        public string WorkDir { get; private set; }
        public Reply Result { get; private set; }
        public List<PartRow> Parts = new List<PartRow>();
        public Action<Progress> Update;
        readonly object gate = new object();
        bool stopRequested;

        public static string Home
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "AssyIdealizer"); }
        }
        string JobFile { get { return Path.Combine(WorkDir, "job.json"); } }

        public static bool IsRunner(string path)
        {
            return !String.IsNullOrWhiteSpace(path) && File.Exists(path) &&
                   Path.GetFileName(path).Equals("run_journal.exe", StringComparison.OrdinalIgnoreCase);
        }

        public static string FindRunner()
        {
            var roots = new List<string>();
            foreach (string key in new[] { "UGII_BASE_DIR", "UGII_ROOT_DIR" })
            {
                string value = (Environment.GetEnvironmentVariable(key) ?? "").Trim().Trim('"');
                if (value != "" && Directory.Exists(value))
                    roots.Add(value);
            }
            try
            {
                string vendor = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Siemens");
                if (Directory.Exists(vendor))
                    roots.AddRange(Directory.GetDirectories(vendor)
                                       .OrderByDescending(d => d.Contains("2007")).ThenByDescending(d => d));
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            foreach (string root in roots)
                foreach (string sub in new[] { "NXBIN", "UGII", "" })
                {
                    string file = Path.Combine(root, sub, "run_journal.exe");
                    if (File.Exists(file))
                        return Path.GetFullPath(file);
                }
            return "";
        }

        /// <summary>The journal finishes its current NX call, then keeps the parts already saved.</summary>
        public void Stop()
        {
            lock (gate)
            {
                stopRequested = true;
                if (WorkDir != null)
                    WriteStop();
            }
        }

        void WriteStop()
        {
            File.Delete(Path.Combine(WorkDir, Alive));
            foreach (string name in new[] { "job.json.stop", "scan." + scans + ".stop", "fem.stop", "material.stop", "afm.stop", "afmcheck.stop", "view.stop", "coupling.stop", "heat.stop", "contact.stop", "cad.stop" })
                File.WriteAllText(Path.Combine(WorkDir, name), "stop");
        }

        public void Run(string input, string outputDir, Settings settings)
        {
            input = Path.GetFullPath(input);
            if (!File.Exists(input) || !input.EndsWith(".prt", StringComparison.OrdinalIgnoreCase))
                throw new Exception("조립품 PRT 파일을 지정하세요. " + input);
            if (!IsRunner(settings.Runner))
                throw new Exception("NX의 run_journal.exe를 찾지 못했습니다.");
            string source = Path.GetDirectoryName(input);
            outputDir = String.IsNullOrEmpty(outputDir) ? source : Path.GetFullPath(outputDir);

            NewRun(settings.Runner);
            string journal = At(Journal);
            File.WriteAllBytes(journal, Resource(Journal));
            using (var sha = SHA256.Create())
            using (Stream file = File.OpenRead(journal))
                if (BitConverter.ToString(sha.ComputeHash(file)).Replace("-", "").ToLowerInvariant() != JournalHash)
                    throw new Exception("내장된 NX_Assy_37.py가 원본과 다릅니다. 실행파일을 다시 빌드하세요.");

            var request = new Dictionary<string, object> {
                { "input", input }, { "output_dir", outputDir }, { "reference_dir", source },
                { "hole_mm", settings.Hole }, { "blend_mm", settings.Blend },
                { "engraving_mm", settings.Engraving }, { "engraving_mode", "recessed" }, { "step_mm", settings.Step },
                { "exclude_text", settings.ExcludeText() },
                { "promote", true }, { "preview", false }, { "workers", Math.Max(1, Math.Min(Settings.MostWorkers, settings.Workers)) },
                { "runner", Path.GetFullPath(settings.Runner) }, { "journal", journal }
            };
            File.WriteAllText(JobFile, new JavaScriptSerializer().Serialize(request), Utf);
            top = Path.GetFileName(input);
            string starter = At("Idealize.py");
            File.WriteAllText(starter, Encoding.UTF8.GetString(Resource("Idealize.py")).Replace("__WORK__", new JavaScriptSerializer().Serialize(WorkDir)), Utf);
            File.WriteAllBytes(At("EarlyStart.py"), Resource("EarlyStart.py"));
            OpenEarly(settings);
            try { RunSteps(input, settings, starter); }
            finally { CloseEarly(); }
        }

        void RunSteps(string input, Settings settings, string starter)
        {
            if (Live != null || settings.Hole > 0)
                ReadCad(input, settings, starter);
            string output = Launch("idealize", starter, () => {
                WatchSlots();
                StartCrew(settings);
                return ReadProgress();
            });
            ReadPool();

            string reply = JobFile + ".result.json";
            if (!File.Exists(reply))
                throw new Exception("NX가 결과를 남기지 않고 종료했습니다. NX 라이선스와 Python 저널 환경을 확인하세요.\n" + output.Trim());
            Result = new JavaScriptSerializer().Deserialize<Reply>(File.ReadAllText(reply, Encoding.UTF8));
            ReadParts(input);
            ApplySkips();
            foreach (PartRow part in Parts)
                Tell("part", Path.GetFileName(part.Source), part.Saved ? "이상화 완료" : part.Problem ? "FEM 미생성" : part.Status, part.Problem && !part.Saved);
            KeepReports();
            HoleInfo = ReadHoles(settings);
            try { FollowUp(input, settings); }
            finally
            {
                CloseSkips();
                KeepReasons();
                File.WriteAllText(At("times.txt"), Times.ToString().Replace("\n", "\r\n"), Utf);
                // The page of the result shows it, also later.
                if (Afm != "")
                    File.Copy(At("times.txt"), FreshView(Afm + ".times"));
            }
        }

        /// <summary>
        /// The journal writes one CSV per part beside its *_i.prt. 성연 does not want them there, so they go to the
        /// folder of the run. summary.csv stays.
        /// </summary>
        void KeepReports()
        {
            var reports = rows.Select(r => r[Details]).Concat(new[] { Result.report ?? "" }).Distinct(Names)
                              .Where(f => f.EndsWith(".csv", StringComparison.OrdinalIgnoreCase) && Path.GetFileName(f) != "summary.csv" && File.Exists(f));
            string folder = At("reports");
            Directory.CreateDirectory(folder);
            foreach (string file in reports.ToList())
                try { File.Move(file, Path.Combine(folder, Path.GetFileName(file))); }
                catch (IOException) { }  // Open in Excel, or a second part of the same name.
                catch (UnauthorizedAccessException) { }
        }

        /// <summary>Which holes were kept, in one line that the user can type off. holes.txt of the run has every hole.</summary>
        public string HoleInfo = "";

        string ReadHoles(Settings settings)
        {
            if (settings.Hole <= 0)
                return "";
            string failed = ReadShared(At("cad.noholes")), list = ReadShared(At("holes.txt")), unread = ReadShared(At("cad.unread")), spacers = ReadShared(At("cad.spacers"));
            if (failed != "")
                return failed;
            if (!File.Exists(At("cad.holes")))
                return Parts.Count < 2 ? "" : "부품이 지나가는 홀을 찾지 못해 모두 메웠습니다. 조립품 배치를 읽지 못했습니다.";
            var lines = list.Split('\n').ToList();
            return "부품이 지나가서 남긴 홀 " + lines.Count(l => l.Contains(": 남김, 다른 부품이")) + "개, 메운 홀 " + lines.Count(l => l.Contains(": 메움, ")) + "개" +
                   (spacers == "" || spacers.EndsWith("/0") ? "" : ", spacer 종류 " + spacers + "개가 다른 부품 안에 들어감") +
                   (unread == "" ? "" : ", 형상을 다 읽지 못한 부품 " + unread.Split('\n').Length + "개");
        }

        /// <summary>Every detail that the window leaves out.</summary>
        void KeepReasons()
        {
            File.WriteAllLines(At("parts.txt"), Parts.Select(p => p.Source + "\r\n  FEM: " + p.FemState + (p.FemInfo + p.FemError == "" ? "" : ". " + p.FemInfo + p.FemError) +
                                                             "\r\n  이상화: " + p.Status + ". " + p.Detail + "\r\n"), Utf);
        }

        void NewRun(string runner)
        {
            nxRunner = Path.GetFullPath(runner);
            string dir = Path.Combine(Home, "runs", DateTime.Now.ToString("yyyyMMdd_HHmmss_fff"));
            Directory.CreateDirectory(dir);
            lock (gate)
            {
                WorkDir = dir;
                if (stopRequested)
                    WriteStop();
            }
        }

        static byte[] Resource(string name)
        {
            using (Stream from = Assembly.GetExecutingAssembly().GetManifestResourceStream(name))
            using (var to = new MemoryStream())
            {
                from.CopyTo(to);
                return to.ToArray();
            }
        }

        /// <summary>How many NX worked at the same time, in one line that the user can type off.</summary>
        public string WorkerInfo = "";

        void ReadPool()
        {
            File.WriteAllText(At("holes.txt"), String.Concat(Directory.GetFiles(WorkDir, "holes.*.part").OrderBy(f => f).Select(f => File.ReadAllText(f, Encoding.UTF8))), Utf);
            string[] c = ReadShared(At("pool.txt")).Split('\t');
            if (c.Length >= 3)
            {
                Times.More(Int32.Parse(c[1]));
                TellWorkers("이상화", Int32.Parse(c[0]), Int32.Parse(c[2]), c.Length > 3 ? c[3] : "");
            }
        }

        void TellWorkers(string title, int most, int lost, string reason)
        {
            WorkerInfo += (WorkerInfo == "" ? "동시에 쓴 NX: " : ", ") + title + " " + most + "개" + (lost == 0 ? "" : " (" + lost + "개는 쓰지 못함" + (reason == "" ? "" : ": " + reason) + ")");
        }

        /// <summary>run_journal.exe from the settings.</summary>
        string nxRunner;

        /// <summary>Starts NX without waiting for it. The output is complete once the process has ended.</summary>
        /// <param name="name">Of the step, for the files that EarlyStart.py describes. Null for the journals without them.</param>
        NxProcess StartNx(string name, string journal)
        {
            var nx = new NxProcess { Name = name, Journal = journal };
            string bin = Path.GetDirectoryName(nxRunner);
            var info = new ProcessStartInfo(nxRunner, "\"" + journal + "\"") {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = WorkDir,
                RedirectStandardOutput = true, RedirectStandardError = true
            };
            info.EnvironmentVariables["NX_IDEALIZE_JOB"] = JobFile;
            info.EnvironmentVariables["ASSY_NX"] = name ?? "";
            info.EnvironmentVariables["PATH"] = bin + Path.PathSeparator + info.EnvironmentVariables["PATH"];
            if (String.IsNullOrEmpty(info.EnvironmentVariables["UGII_BASE_DIR"]))
                info.EnvironmentVariables["UGII_BASE_DIR"] = Path.GetDirectoryName(bin);
            DataReceivedEventHandler collect = (o, e) => { if (e.Data != null) lock (nx.Output) nx.Output.AppendLine(e.Data); };
            Process process = nx.Nx = new Process { StartInfo = info };
            process.OutputDataReceived += collect;
            process.ErrorDataReceived += collect;
            process.Start();
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
            Times.More(1);
            return nx;
        }

        /// <summary>Runs one step in an NX of its own to the end, and returns what NX has printed.</summary>
        string Launch(string name, string journal, Func<Progress> read)
        {
            return Finish(Begin(name, journal), read);
        }

        string Finish(NxProcess nx, Func<Progress> read)
        {
            Times.Start();
            while (true)
            {
                while (!nx.Nx.WaitForExit(300))
                    Report(read());
                Report(read());
                KeepOutput(nx);
                string output = nx.Output.ToString();
                nx.Nx.Dispose();
                if (!Again(nx))
                {
                    Times.Pause();
                    return output;
                }
                nx = Begin(nx.Name, nx.Journal);
            }
        }

        /// <summary>How long every step of this run took.</summary>
        internal readonly RunTimes Times = new RunTimes();

        void Report(Progress state)
        {
            if (state != null)
            {
                Times.Now(state);
                TellScan(state);
            }
            if (state != null && Update != null)
                Update(state);
        }

        Progress ReadProgress()
        {
            string text = ReadShared(JobFile + ".progress.json");
            Progress p = text == "" ? null : new JavaScriptSerializer().Deserialize<Progress>(text);
            string[] active = ReadShared(At("pool.active")).Split('\n');
            if (p != null && active[0] != "")
                p.Active = active.Distinct(Names).ToDictionary(name => name.Trim(), name => "이상화 중", Names);
            return p;
        }

        // The journals replace these files while we poll them. A missed read is retried.
        static string ReadShared(string path)
        {
            try
            {
                using (var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                using (var reader = new StreamReader(file, Encoding.UTF8))
                    return reader.ReadToEnd().Trim();
            }
            catch (IOException) { return ""; }
            catch (UnauthorizedAccessException) { return ""; }
        }

        void ReadParts(string input)
        {
            if (String.IsNullOrEmpty(Result.report) || !File.Exists(Result.report))
                return;
            if (Path.GetFileName(Result.report) != "summary.csv")
            {
                // A part without components has no part list.
                string state = Result.status == "ok" || Result.status == "unchanged" ? "완료"
                             : Result.status == "partial" ? "일부 처리" : Result.status == "stopped" ? "중지" : "실패";
                var single = new PartRow { Source = input, Status = state, Output = Result.output ?? "", Detail = Result.message };
                Explain(single, Result.report);
                Parts.Add(single);
                Result.message = Plain(Result.message);
                return;
            }
            foreach (string line in File.ReadLines(Result.report, Encoding.UTF8).Skip(1))
            {
                string[] c = Cells(line);
                if (c.Length != 17)
                    throw new InvalidDataException("부품 목록 형식이 다릅니다. " + Result.report);
                rows.Add(c);
                if (c[9] == "중복")
                    continue;
                var part = new PartRow { Source = new[] { c[8], c[6], c[4], c[5] }.FirstOrDefault(v => v != "") ?? "?",
                                         Status = c[9], Output = c[14], Detail = c[16] };
                Explain(part, c[Details]);
                Parts.Add(part);
            }
            Result.message = Plain(Result.message).Replace("일부 처리", "일부 남음");
        }

        /// <summary>"실패 1개" of the journal is the number of shapes, not of parts or steps.</summary>
        static string Plain(string text)
        {
            text = Regex.Replace(text ?? "", @" 처리 · 실패 (\d+)개 · CSV 확인 필요", m => " 제거" + (m.Groups[1].Value == "0" ? "" : ", " + m.Groups[1].Value + "개는 지우지 못함"));
            return Regex.Replace(text, @"^모든 대상 처리 실패 · ", "이상화할 형상을 하나도 지우지 못함. ");
        }

        /// <summary>Names the shapes that are left and why, from the CSV of the part.</summary>
        static void Explain(PartRow part, string report)
        {
            bool partly = part.Status == "일부 처리";
            part.Detail = Plain(part.Detail);
            if (!partly)
                return;
            var left = new List<string[]>();
            var remarks = new List<string>();
            try
            {
                if (File.Exists(report))
                    foreach (string[] c in File.ReadLines(report, Encoding.UTF8).Skip(1).Select(Cells).Where(c => c.Length == 10))
                        if (c[0] == "실패")
                            left.Add(c);
                        else if (c[0] == "참고" || c[0] == "잔여 홀 후보" || c[0] == "잔여 음각 후보")
                            remarks.Add(c[1] == "" ? c[9] : c[1] + c[2] + " 남음, " + c[9]);
            }
            catch (IOException) { }  // The state alone still says that it was the idealization.
            // The journal counts the failures in its message, also when the CSV cannot be read.
            part.Status = left.Count > 0 || part.Detail.Contains("지우지 못함") ? PartRow.Partly : PartRow.Unsure;
            if (left.Count > 0)
            {
                var kinds = left.GroupBy(c => c[1] + (c[1].EndsWith("R") || c[1].EndsWith("Ø") ? "" : " ") + c[2]).ToList();
                string reason = left[0][9].Trim();
                part.Detail = "지우지 못한 형상: " + String.Join(", ", kinds.Take(4).Select(g => g.Key + " " + g.Count() + "개")) + (kinds.Count > 4 ? " 등 " + left.Count + "개" : "") +
                              (reason == "" ? "" : " (" + (reason.Length > 160 ? reason.Substring(0, 160) + "…" : reason) + ")") + ". 원래 모양으로 남음. " + part.Detail;
            }
            else if (part.Status == PartRow.Unsure)
                part.Detail += remarks.Count == 0 ? "" : ". 확인할 점: " + String.Join(", ", remarks.Distinct().Take(3));
        }

        // The journal removes line breaks from cells, so one line is one record.
        static string[] Cells(string line)
        {
            var cells = new List<string>();
            var cell = new StringBuilder();
            bool quoted = false;
            for (int i = 0; i < line.Length; i++)
            {
                char ch = line[i];
                if (ch == '"')
                {
                    if (quoted && i + 1 < line.Length && line[i + 1] == '"')
                    {
                        cell.Append(ch);
                        i++;
                    }
                    else
                        quoted = !quoted;
                }
                else if (ch == ',' && !quoted)
                {
                    cells.Add(cell.ToString());
                    cell.Clear();
                }
                else
                    cell.Append(ch);
            }
            cells.Add(cell.ToString());
            return cells.ToArray();
        }
    }
}
