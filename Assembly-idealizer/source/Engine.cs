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
        public List<ExcludeRule> ExcludeRules { get; set; }
        /// <summary>The names of 1.6.2. Read once, so that names added by the user are kept.</summary>
        public string SkipNames { get; set; }
        public bool MakeFem { get; set; }
        public bool MakeAfm { get; set; }
        /// <summary>Bolted and bonded contacts as thermal couplings in a SIM of the AFM.</summary>
        public bool MakeCoupling { get; set; }
        /// <summary>TET edge length. 0 lets NX choose.</summary>
        public double ElementSize { get; set; }
        public List<Material> Materials { get; set; }
        public string Runner { get; set; }
        /// <summary>Opens the 3D window that shows the FEMs and the couplings during the run.</summary>
        public bool ShowLive { get; set; }

        public Settings()
        {
            Hole = 25;
            Blend = 25;
            Engraving = .6;
            MakeFem = true;
            MakeAfm = true;
            MakeCoupling = true;
            ShowLive = true;
            Exclude = true;
            ExcludeRules = ExcludeRule.Defaults();
            Runner = "";
            Materials = Material.Defaults();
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
                    return saved;
                }
            }
            catch (Exception ex)
            {
                if (!(ex is IOException || ex is UnauthorizedAccessException || ex is ArgumentException ||
                      ex is InvalidOperationException))
                    throw;
            }
            return new Settings();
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
        public string Source, Status, Output, Detail;
        public string Fem = "", FemInfo = "", FemError = "";
        public bool Saved { get { return Output != ""; } }
        public bool Problem
        {
            get { return Status == "실패" || Status == "참조 미해결" || Status == "일부 처리" || Status == "중지" || Status == "미실행"; }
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
            foreach (string name in new[] { "job.json.stop", "fem.stop", "material.stop", "afm.stop", "afmcheck.stop", "view.stop", "coupling.stop", "heat.stop", "cad.stop" })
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

            NewRun();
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
                { "promote", true }, { "preview", false }, { "workers", 1 }
            };
            File.WriteAllText(JobFile, new JavaScriptSerializer().Serialize(request), Utf);
            if (Live != null)
                ReadCad(input, settings);
            string starter = At("Idealize.py");
            File.WriteAllText(starter, Encoding.UTF8.GetString(Resource("Idealize.py")).Replace("__WORK__", new JavaScriptSerializer().Serialize(WorkDir)), Utf);
            string output = Launch(settings.Runner, starter, ReadProgress);

            string reply = JobFile + ".result.json";
            if (!File.Exists(reply))
                throw new Exception("NX가 결과를 남기지 않고 종료했습니다. NX 라이선스와 Python 저널 환경을 확인하세요.\n" + output.Trim());
            Result = new JavaScriptSerializer().Deserialize<Reply>(File.ReadAllText(reply, Encoding.UTF8));
            ReadParts(input);
            foreach (PartRow part in Parts)
                Tell("part", Path.GetFileName(part.Source), part.Saved ? "이상화 완료" : part.Status, part.Problem);
            KeepReports();
            FollowUp(input, settings);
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

        void NewRun()
        {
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

        string Launch(string runner, string journal, Func<Progress> read)
        {
            runner = Path.GetFullPath(runner);
            string bin = Path.GetDirectoryName(runner);
            var info = new ProcessStartInfo(runner, "\"" + journal + "\"") {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = WorkDir,
                RedirectStandardOutput = true, RedirectStandardError = true
            };
            info.EnvironmentVariables["NX_IDEALIZE_JOB"] = JobFile;
            info.EnvironmentVariables["PATH"] = bin + Path.PathSeparator + info.EnvironmentVariables["PATH"];
            if (String.IsNullOrEmpty(info.EnvironmentVariables["UGII_BASE_DIR"]))
                info.EnvironmentVariables["UGII_BASE_DIR"] = Path.GetDirectoryName(bin);
            var text = new StringBuilder();
            DataReceivedEventHandler collect = (o, e) => { if (e.Data != null) lock (text) text.AppendLine(e.Data); };
            using (var process = new Process { StartInfo = info })
            {
                process.OutputDataReceived += collect;
                process.ErrorDataReceived += collect;
                process.Start();
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                while (!process.WaitForExit(300))
                    Report(read());
                process.WaitForExit();
                Report(read());
                text.AppendLine("exit " + process.ExitCode);
            }
            File.AppendAllText(Path.Combine(WorkDir, "nx_runner.log"), text.ToString(), Utf);
            return text.ToString();
        }

        void Report(Progress state)
        {
            if (state != null && Update != null)
                Update(state);
        }

        Progress ReadProgress()
        {
            string text = ReadShared(JobFile + ".progress.json");
            return text == "" ? null : new JavaScriptSerializer().Deserialize<Progress>(text);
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
                Parts.Add(new PartRow { Source = input, Status = state, Output = Result.output ?? "", Detail = Result.message });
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
                Parts.Add(new PartRow { Source = new[] { c[8], c[6], c[4], c[5] }.FirstOrDefault(v => v != "") ?? "?",
                                        Status = c[9], Output = c[14], Detail = c[16] });
            }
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
