using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;

namespace AssyIdealizer
{
    // FEM for every *_i.prt, then the top-level AFM. A problem here never discards the idealized parts.
    public partial class Engine
    {
        static readonly StringComparer Names = StringComparer.OrdinalIgnoreCase;
        // summary.csv, one row per placement.
        const int Number = 0, Parent = 1, Display = 4, Reference = 6, Suppressed = 7, SourcePath = 8, State = 9, First = 10, Saved = 14, Details = 15, Remark = 16;
        readonly List<string[]> rows = new List<string[]>();

        public string FemError = "", Afm = "", AfmInfo = "", AfmError = "", Sim = "", SimInfo = "", SimError = "";
        public bool FollowUpProblem { get { return FemError != "" || AfmError != "" || SimError != "" || Parts.Any(p => p.FemError != ""); } }

        // What the journal writes after "파일명 제외어 일치".
        static readonly Regex Word = new Regex(@"제외어 일치 · (.+)$");
        const string Excluded = "제외";
        /// <summary>Names of the parts that were left out on purpose, without extension.</summary>
        HashSet<string> skipped = new HashSet<string>(Names);

        /// <summary>Excluded for a screw size inside another word, such as the m4 of beam4.prt.</summary>
        public string Doubtful
        {
            get
            {
                var names = rows.Where(r => r[State] == Excluded).Select(r => new { Name = Leaf(r), Word = Word.Match(r[16]).Groups[1].Value })
                                .Where(x => Regex.IsMatch(x.Word, @"^m\d+$") && Regex.IsMatch(x.Name, @"[A-Za-z]" + x.Word, RegexOptions.IgnoreCase) &&
                                            !Regex.IsMatch(x.Name, @"(^|[^A-Za-z])" + x.Word + @"(?!\d)", RegexOptions.IgnoreCase))
                                .Select(x => x.Name).Distinct(Names).ToList();
                return names.Count == 0 ? "" : "나사 크기로 보고 제외한 부품이 맞는지 확인하세요. " + String.Join(", ", names);
            }
        }

        static string Leaf(string[] row)
        {
            return Path.GetFileName(new[] { row[SourcePath], row[Reference], row[Display] }.First(v => v != "").Replace('\\', '/'));
        }

        string At(string name) { return Path.Combine(WorkDir, name); }

        void CheckStop()
        {
            lock (gate)
                if (stopRequested || File.Exists(At("fem.stop")) || File.Exists(At("material.stop")) || File.Exists(At("afm.stop")) || File.Exists(At("view.stop")) || File.Exists(At("coupling.stop")) || File.Exists(At("heat.stop")) || File.Exists(At("contact.stop")))
                    throw new OperationCanceledException("중지했습니다.");
        }

        void FollowUp(string input, Settings settings)
        {
            if (!settings.MakeFem || Result.status == "stopped" || !Parts.Any(p => p.Saved))
                return;
            try { MakeFems(input, settings); }
            catch (Exception ex)
            {
                FemError = ex.Message;
                return;
            }
            finally { CloseSkips(); }
            if (!settings.MakeAfm || rows.Count == 0)
                return;
            try
            {
                CheckStop();
                MakeAfm(input, settings);
            }
            catch (Exception ex)
            {
                AfmError = ex.Message;
                return;
            }
            if (!settings.MakeCoupling)
                return;
            try { MakeCouplings(input, settings); }
            catch (Exception ex) { SimError = ex.Message; }
            try { FinishCheck(); }
            catch (Exception ex)
            {
                AfmError = ex.Message;
                DropAfm();
                return;
            }
            if (SimError != "")
            {
                // The tree tells it.
                if (Directory.Exists(Path.Combine(Path.GetDirectoryName(Afm), AfmModel.FolderName)))
                    File.WriteAllText(Path.Combine(Path.GetDirectoryName(Afm), AfmModel.FolderName, Path.GetFileName(Afm) + ".nocouplings"), SimError, Utf);
            }
        }

        /// <summary>The check has refused the AFM. The couplings on it are worth nothing.</summary>
        void DropAfm()
        {
            string views = Path.Combine(Path.GetDirectoryName(Afm), AfmModel.FolderName);
            foreach (string file in Directory.Exists(views) ? Directory.GetFiles(views, Path.GetFileName(Afm) + ".*") : new string[0])
                File.Delete(file);
            if (Sim != "")
                File.Delete(Sim);
            Afm = AfmInfo = Sim = SimInfo = SimError = "";
        }

        /// <summary>
        /// The name that NX proposes, FPGA_i_fem1.fem. Never FPGA_i.fem: a FEM is open together with its FPGA_i.prt, and NX crashed on
        /// saving two files of the same base name.
        /// </summary>
        static string FemName(string ideal)
        {
            return NewFile(Path.GetDirectoryName(ideal), Path.GetFileNameWithoutExtension(ideal) + "_fem", ".fem");
        }

        /// <summary>The PRT of the whole assembly, top.prt for top_i.afm.</summary>
        internal static string MasterOf(string folder, string afm)
        {
            return Path.Combine(folder, Regex.Replace(Path.GetFileNameWithoutExtension(afm), @"_i(_assyfem\d+)?$", "", RegexOptions.IgnoreCase) + ".prt");
        }

        /// <summary>FPGA for FPGA_i.prt, FPGA_i_fem1.fem and the FPGA_i.fem of older versions.</summary>
        internal static string PartStem(string file)
        {
            return Regex.Replace(Path.GetFileNameWithoutExtension(file), @"_i(_fem\d+)?$", "", RegexOptions.IgnoreCase);
        }

        void MakeFems(string input, Settings settings)
        {
            var parts = Parts.Where(p => p.Saved).ToList();
            if (settings.Workers > 1)
                // The largest parts first, so that no NX is left alone with one at the end.
                parts = parts.OrderByDescending(p => new FileInfo(p.Output).Length).ToList();
            // NX saves under the final name. The finished file is only moved, never renamed.
            var targets = parts.Select(p => FemName(p.Output)).ToList();
            var staged = targets.Select(t => At(Path.GetFileName(t))).ToList();
            var setup = new[] { settings.ElementSize.ToString("R", CultureInfo.InvariantCulture), Path.GetDirectoryName(parts[0].Output),
                                Path.GetDirectoryName(input) };
            RunBatch("fem", "FEM", setup, parts.Select((p, i) => p.Output + "\t" + staged[i] + "\t" + (settings.MakeAfm && settings.MakeCoupling ? "COAT" : "") + "\t" + Path.GetFileName(p.Source)).ToArray(), (index, c) => {
                PartRow part = parts[index];
                if (c[1] == "SKIP")
                {
                    File.Delete(staged[index]);
                    return;
                }
                if (c[1] != "OK")
                {
                    part.FemError = c[5];
                    return;
                }
                string target = targets[index];
                File.Move(staged[index], target);
                part.Fem = target;
                foreach (string kind in new[] { ".view", ".shells" })
                    if (File.Exists(staged[index] + kind))
                        File.Move(staged[index] + kind, FreshView(target + kind));
                double size = Double.Parse(c[2], CultureInfo.InvariantCulture);
                part.FemInfo = "TET " + size.ToString("0.##") + " mm, 요소 " + Int32.Parse(c[3]).ToString("N0") + "개" + (c[5] == "" ? "" : ", " + c[5]);
            }, (index, c) => TellFem(parts[index], staged[index] + ".view", c), settings.Workers, index => {
                foreach (string kind in new[] { "", ".view", ".shells", ".coat" })
                    File.Delete(staged[index] + kind);
            });
        }

        // The 3D view of the program reads this folder, also long after the run.
        static string FreshView(string file)
        {
            string folder = Path.Combine(Path.GetDirectoryName(file), AfmModel.FolderName);
            Directory.CreateDirectory(folder);
            string view = Path.Combine(folder, Path.GetFileName(file));
            File.Delete(view);
            return view;
        }

        /// <summary>
        /// Runs PartFem.cs over all jobs in one NX process. If NX goes down, the part it was working on is
        /// reported as failed and a new process continues with the rest.
        /// With several workers, that many NX go through the jobs first. What they could not do is left for the one NX, so the
        /// result is the same as without them. clean removes what a failed try has left.
        /// </summary>
        void RunBatch(string action, string title, string[] setup, string[] jobs, Action<int, string[]> finished, Action<int, string[]> live = null, int workers = 1, Action<int> clean = null)
        {
            File.WriteAllLines(At(action + ".ini"), setup.Take(1).Concat(setup.Skip(1).Distinct(Names)), Utf);
            File.WriteAllLines(At(action + ".list"), jobs, Utf);
            string journal = CrewJournal(action), results = At(action + ".tsv"), current = At(action + ".current");
            var done = new HashSet<int>();
            var told = new HashSet<int>();
            Action<string> tell = line => {
                int index;
                string[] c = line.Split('\t');
                if (live != null && c.Length == 6 && Int32.TryParse(c[0], out index) && told.Add(index))
                    live(index, c);
            };
            workers = Math.Min(Math.Min(workers, Settings.MostWorkers), jobs.Length);
            Crew crew = null;
            var failed = new HashSet<int>();
            if (workers > 1)
            {
                crew = RunCrew(action, title, jobs, workers, tell, (index, c) => { done.Add(index); finished(index, c); }, clean);
                // The one NX skips what is in its results.
                File.WriteAllLines(results, done.OrderBy(i => i).Select(i => i + "\tDONE"), Utf);
            }
            while (done.Count < jobs.Length)
            {
                CheckStop();
                File.Delete(current);
                Report(new Progress { file = "", stage = "NX 시작", overall = title + " " + done.Count + "/" + jobs.Length });
                string output = Launch(action, journal, () => {
                    // NX writes a line for each finished job, long before it ends itself.
                    foreach (string line in live == null ? new string[0] : ReadShared(results).Split('\n'))
                        tell(line.TrimEnd('\r'));
                    return BatchProgress(action, title);
                });
                int before = done.Count, active;
                foreach (string line in File.Exists(results) ? File.ReadAllLines(results, Encoding.UTF8) : new string[0])
                {
                    string[] c = line.Split('\t');
                    tell(line);
                    if (done.Add(Int32.Parse(c[0])))
                    {
                        if (c[1] == "FAIL")
                            failed.Add(Int32.Parse(c[0]));
                        finished(Int32.Parse(c[0]), c);
                    }
                }
                CheckStop();
                if (File.Exists(At(action + ".error")))
                    throw new Exception(title + " 실패. " + File.ReadAllText(At(action + ".error"), Encoding.UTF8));
                if (done.Count < jobs.Length && Int32.TryParse(ReadShared(current), out active) && done.Add(active))
                {
                    string row = active + "\tFAIL\t0\t0\t0\t작업 중 NX가 종료되었습니다.";
                    File.AppendAllText(results, row + Environment.NewLine, Utf);
                    tell(row);
                    failed.Add(active);
                    finished(active, row.Split('\t'));
                }
                if (done.Count == before)
                    throw new Exception("NX가 " + title + " 저널을 실행하지 못했습니다. CAE 라이선스와 C# 저널 환경을 확인하세요.\n" + output.Trim());
            }
            if (crew == null)
                return;
            // A part that fails in the one NX as well was no fault of the others.
            var trouble = crew.Trouble.Where(t => !failed.Contains(t.Key)).ToList();
            // Quick jobs can be over before an NX was ever seen at work.
            TellWorkers(title, Math.Max(1, crew.Most), trouble.Count, trouble.Select(t => t.Value).FirstOrDefault(r => r != "") ?? "");
        }

        /// <summary>What several NX did with one list.</summary>
        class Crew
        {
            /// <summary>NX that worked at the same time.</summary>
            public int Most;
            /// <summary>One entry for each NX that has done nothing: the job it failed with or -1, and the reason.</summary>
            public readonly List<KeyValuePair<int, string>> Trouble = new List<KeyValuePair<int, string>>();
        }

        class Worker
        {
            public string Name, Journal;
            public NxProcess Nx;
            /// <summary>Rows of the processes before this one.</summary>
            public int Before;
            public bool Spent;
        }

        /// <summary>Several NX share the list. A job counts only if it succeeded or was skipped.</summary>
        Crew RunCrew(string action, string title, string[] jobs, int count, Action<string> tell, Action<int, string[]> finished, Action<int> clean)
        {
            var result = new Crew();
            var crew = Enumerable.Range(1, count).Select(n => new Worker { Name = action + "_" + n, Journal = CrewJournal(action, n) }).ToList();
            var good = new HashSet<int>();
            Func<Worker, string[]> live = w => ReadShared(At(w.Name + ".tsv")).Split(new[] { '\n' }, StringSplitOptions.RemoveEmptyEntries).Select(l => l.TrimEnd('\r')).ToArray(),
                                   last = w => File.Exists(At(w.Name + ".tsv")) ? File.ReadAllLines(At(w.Name + ".tsv"), Encoding.UTF8) : new string[0];
            Func<string, bool> success = row => row.Contains("\tOK\t") || row.Contains("\tSKIP\t");
            Report(new Progress { file = "", stage = "NX 시작", overall = title + " 0/" + jobs.Length });
            Times.Start();
            try
            {
                while (true)
                {
                    bool stopped;
                    lock (gate)
                        stopped = stopRequested;
                    int open = stopped ? 0 : jobs.Length - Directory.GetFiles(WorkDir, action + ".*.claim").Length;
                    foreach (Worker w in crew.Where(w => w.Nx == null && !w.Spent))
                        // One that is still starting will take a job, too.
                        if (open > crew.Count(x => x.Nx != null && !File.Exists(At(x.Name + ".current"))))
                            Begin(w, result);
                    var running = crew.Where(w => w.Nx != null).ToList();
                    if (running.Count == 0)
                        break;
                    running[0].Nx.Nx.WaitForExit(300);
                    if (open == 0 && action == "fem")
                        StartNext(running.Count);
                    foreach (Worker w in running)
                    {
                        bool ended = !w.Nx.Running;
                        string[] all = ended ? last(w) : live(w);
                        // NX writes a line for each finished job, long before it ends itself. Only then the file is closed.
                        foreach (string row in all.Where(success))
                        {
                            string[] c = row.Split('\t');
                            tell(row);
                            if (ended && good.Add(Int32.Parse(c[0])))
                                finished(Int32.Parse(c[0]), c);
                        }
                        if (ended)
                            End(w, all, all.Skip(w.Before).Any(success), all.Any(success) || stopped, result);
                    }
                    var active = new Dictionary<string, string>(Names);
                    foreach (Worker w in crew.Where(w => w.Nx != null))
                    {
                        string[] c = ReadShared(At(w.Name + ".stage")).Split('\t');
                        if (c.Length == 4)
                            active[c[2]] = c[3];
                    }
                    result.Most = Math.Max(result.Most, active.Count);
                    int made = crew.Sum(w => live(w).Count(success));
                    Report(new Progress { overall = title + " " + Math.Min(jobs.Length, made + 1) + "/" + jobs.Length, percentage = (100 * made / jobs.Length).ToString(), Active = active, file = String.Join(", ", active.Keys),
                                          stage = active.Count == 0 ? made < jobs.Length ? "NX 시작" : "마무리" : "NX " + active.Count + "개 동시에 · " + String.Join(", ", active.Values.Select(s => s.Split('·')[0].Trim()).Distinct().Take(3)) });
                }
            }
            finally { Times.Pause(); }
            CheckStop();
            for (int i = 0; i < jobs.Length; i++)
                if (!good.Contains(i) && clean != null)
                    clean(i);
            return result;
        }

        /// <summary>PartFem.cs for this action, and for one NX of several. A waiting NX may have read it already.</summary>
        string CrewJournal(string action, int number = 0)
        {
            string worker = number == 0 ? "" : "_" + number, journal = At("PartFem_" + action + worker + ".cs");
            if (!File.Exists(journal))
                File.WriteAllText(journal, Encoding.UTF8.GetString(Resource("PartFem.cs")).Replace("__RUN_DIRECTORY__", WorkDir).Replace("__ACTION__", action).Replace("__WORKER__", worker), new UTF8Encoding(true));
            return journal;
        }

        void Begin(Worker w, Crew crew)
        {
            File.Delete(At(w.Name + ".current"));
            File.Delete(At(w.Name + ".stage"));
            try { w.Nx = Begin(w.Name, w.Journal); }
            catch (System.ComponentModel.Win32Exception ex)
            {
                w.Spent = true;
                crew.Trouble.Add(new KeyValuePair<int, string>(-1, ex.Message));
            }
        }

        /// <summary>One NX of the crew has ended. useful: it has done something now. ever: some time, or nobody waits for it.</summary>
        void End(Worker w, string[] all, bool useful, bool ever, Crew crew)
        {
            KeepOutput(w.Nx);
            string error = ReadShared(At(w.Name + ".error")), current = ReadShared(At(w.Name + ".current")), said = w.Nx.Output.ToString().Trim().Split('\n').Last().Trim();
            w.Nx.Nx.Dispose();
            bool again = Again(w.Nx);
            w.Nx = null;
            if (again)
                return;
            w.Spent = error != "" || !useful;
            // An NX that ran but came too late for a job is no trouble.
            bool late = error == "" && current == "" && File.Exists(At(w.Name + ".log"));
            if (w.Spent && !ever && !late)
                crew.Trouble.Add(new KeyValuePair<int, string>(current == "" ? -1 : Int32.Parse(current),
                                                               error != "" ? error : all.Length > w.Before ? all.Last().Split('\t').Last() : "NX가 작업 없이 종료됨 " + said));
            w.Before = all.Length;
        }

        Progress BatchProgress(string action, string title)
        {
            string[] c = ReadShared(At(action + ".stage")).Split('\t');
            if (c.Length != 4)
                return null;
            int index = Int32.Parse(c[0]), total = Int32.Parse(c[1]);
            return new Progress { overall = title + " " + (index + 1) + "/" + total, file = c[2], stage = c[3], percentage = (100 * index / total).ToString() };
        }

        // ---- AFM. The journal is panel/source/PanelAssembly.vb, embedded without changes. ----
        // It needs the assembly, all components, *_i.prt and FEMs together in one folder.
        void MakeAfm(string input, Settings settings)
        {
            string folder = Path.GetDirectoryName(Parts.First(p => p.Saved).Output);
            string root = rows.First(r => r[Parent] == "")[Number];
            var byNumber = rows.ToDictionary(r => r[Number]);
            var children = rows.Where(r => r[Parent] != "").ToLookup(r => r[Parent]);
            var sources = new Dictionary<string, string>(Names) { { Path.GetFileName(input), input } };
            var counts = new Dictionary<string, int>(Names);
            var missing = new HashSet<string>(Names);
            var expanded = new HashSet<string>();
            Action<string, bool> visit = null;
            visit = (number, active) =>
            {
                if (!expanded.Add(number))
                    return;
                foreach (string[] row in children[number])
                {
                    if (row[State] == "순환 참조")
                        continue;
                    // A repeated component has its children listed only under its first placement.
                    string[] first = row[First] == "" ? row : byNumber[row[First]];
                    bool used = active && row[Suppressed] != "억제";
                    string path = first[SourcePath];
                    if (path == "" || !File.Exists(path))
                    {
                        foreach (string name in new[] { path, row[Reference], row[Display] })
                            if (name != "")
                                missing.Add(Path.GetFileName(name.Replace('\\', '/')));
                        continue;
                    }
                    path = Path.GetFullPath(path);
                    string leaf = Path.GetFileName(path), other;
                    if (sources.TryGetValue(leaf, out other) && !Names.Equals(Path.GetFullPath(other), path))
                        throw new Exception("이름이 같은 서로 다른 부품이 있어 AFM을 만들 수 없습니다. " + other + " / " + path);
                    sources[leaf] = path;
                    if (used)
                        counts[path] = (counts.ContainsKey(path) ? counts[path] : 0) + 1;
                    visit(first[Number], used);
                }
                expanded.Remove(number);
            };
            visit(root, true);

            var mapped = Parts.Where(p => p.Fem != "" && counts.ContainsKey(Path.GetFullPath(p.Source))).ToList();
            if (mapped.Count == 0)
                throw new Exception("조립할 FEM이 없습니다.");
            foreach (var source in sources)
                CopyOnce(source.Value, Path.Combine(folder, source.Key));
            // Parts without *_i.prt still come along as CAD, because the couplings find the bolts there.
            List<string> extra = ExcludedSources(input, settings, sources, new HashSet<string>(mapped.Select(p => Path.GetFileName(p.Source)), Names), missing);
            foreach (string file in extra)
                CopyOnce(file, Path.Combine(folder, Path.GetFileName(file)));
            string[] map = mapped.Select(p => Path.GetFileName(p.Source) + "\t" + Path.GetFileName(p.Fem) + "\t" +
                                              counts[Path.GetFullPath(p.Source)]).ToArray();
            File.WriteAllLines(At("assembly.tsv"), map, Utf);
            File.WriteAllLines(At("missing.txt"), missing, Utf);

            string master = Path.Combine(folder, Path.GetFileName(input));
            string leafName = Path.GetFileNameWithoutExtension(input) + "_i.afm";
            // An assembly with solids of its own has an _i.prt as well. NX crashes on saving two files of the same base name.
            if (File.Exists(Path.Combine(folder, Path.ChangeExtension(leafName, ".prt"))))
                leafName = Path.GetFileNameWithoutExtension(input) + "_i_assyfem1.afm";
            string staged = At(leafName), target = Path.Combine(folder, leafName);
            string without = "";
            try { AfmStep("afm", master, staged, master, map); }
            catch (OperationCanceledException) { throw; }
            catch (Exception)
            {
                if (extra.Count == 0)
                    throw;
                // NX may not find something below an excluded part. The AFM itself does not need these files.
                foreach (string file in extra)
                    File.Delete(Path.Combine(folder, Path.GetFileName(file)));
                foreach (string name in new[] { "afm.error", "afm.ok", "afm.mapped", "afm.stage", leafName })
                    File.Delete(At(name));
                AfmStep("afm", master, staged, master, map);
                without = ", 제외한 부품의 원본 없이 조립해 볼트 커플링이 빠질 수 있음";
            }
            File.Move(staged, target);
            string note;
            try
            {
                note = ReadPlaces(target, master);
                CheckStop();
                // It only reads the AFM, as the couplings do.
                DateTime begun = DateTime.UtcNow;
                NxProcess check = AfmBegin("afmcheck", target, "", master);
                bool beside = several && settings.MakeCoupling;
                finishCheck = () => {
                    try
                    {
                        AfmEnd("afmcheck", check, master, map);
                        if (beside)
                            Times.Beside("AFM 확인", (File.GetLastWriteTimeUtc(At("afmcheck.ok")) - begun).TotalSeconds);
                    }
                    catch
                    {
                        File.Move(target, staged); // Never leave an unverified AFM among the results.
                        throw;
                    }
                };
                if (!beside)
                    FinishCheck();
            }
            catch
            {
                if (File.Exists(target))
                    File.Move(target, staged);
                throw;
            }
            Afm = target;
            AfmInfo = "FEM " + mapped.Count + "개, 배치 " + mapped.Sum(p => counts[Path.GetFullPath(p.Source)]) + "개";
            int left = counts.Keys.Count(path => Parts.Any(p => Names.Equals(p.Source, path) && (p.Saved || p.Problem) && p.Fem == ""));
            if (left > 0)
                AfmInfo += ", FEM이 없어 빠진 부품 " + left + "개";
            if (Parts.Any(p => p.Fem != "" && Names.Equals(Path.GetFullPath(p.Source), Path.GetFullPath(input))))
                AfmInfo += ", 최상위 조립품 자체 솔리드의 FEM은 조립할 자리가 없어 제외";
            AfmInfo += without + note;
            TellAfm();
        }

        /// <summary>
        /// The CAD files of the excluded parts and of everything below them. A file that is not found is only added to missing.
        /// </summary>
        List<string> ExcludedSources(string input, Settings settings, Dictionary<string, string> sources, HashSet<string> withFem, HashSet<string> missing)
        {
            var result = new Dictionary<string, string>(Names);
            var left = rows.Where(r => r[State] == Excluded).GroupBy(Leaf, Names).Select(g => g.First()).ToList();
            skipped = new HashSet<string>(left.Select(r => Path.GetFileNameWithoutExtension(Leaf(r))), Names);
            if (left.Count == 0)
                return new List<string>();
            // The idealization stops at an excluded assembly. Only NX knows what is below.
            if (!File.Exists(At("cad.json")))
                ReadCad(input, settings);
            CheckStop();
            var parts = File.Exists(At("cad.files")) ? File.ReadAllLines(At("cad.files"), Encoding.UTF8).Select(line => line.Split('\t')).ToList() : new List<string[]>();
            var below = parts.ToLookup(c => c[1]);
            Func<string[], string> name = c => Path.GetFileName((c[3] == "" ? c[2] : c[3]).Replace('\\', '/'));
            foreach (string[] row in left)
            {
                string leaf = Leaf(row), file = new[] { row[Reference], Path.Combine(Path.GetDirectoryName(input), leaf) }.FirstOrDefault(File.Exists);
                var found = new List<string[]>();
                string[] top = parts.FirstOrDefault(c => c[3] != "" && Names.Equals(name(c), leaf));
                Action<string[]> add = null;
                add = c => { found.Add(c); foreach (string[] child in below[c[0]]) add(child); };
                if (top != null)
                {
                    add(top);
                    file = File.Exists(top[3]) ? top[3] : file;
                }
                missing.Add(leaf);
                // A part with a FEM would get more placements than the AFM should have.
                if (file == null || found.Any(c => withFem.Contains(name(c))))
                    continue;
                foreach (string[] c in found.Skip(1))
                {
                    missing.Add(name(c));
                    skipped.Add(Path.GetFileNameWithoutExtension(name(c)));
                    if (c[3] != "" && File.Exists(c[3]) && !sources.ContainsKey(name(c)))
                        result[name(c)] = c[3];
                }
                if (!sources.ContainsKey(leaf))
                    result[leaf] = Path.GetFullPath(file);
            }
            return result.Values.ToList();
        }

        /// <summary>Saves the placements for the 3D view and sets the AFM's colour basis. The AFM stays valid without both.</summary>
        string ReadPlaces(string afm, string master)
        {
            string backup = At("before_view.afm"), places = At("view.places"), note = "";
            File.Copy(afm, backup);
            try
            {
                RunBatch("view", "AFM 배치 읽기", new[] { "0", Path.GetDirectoryName(afm) }, new[] { afm + "\t" + master + "\t" + places },
                         (index, c) => note = c[1] == "OK" ? c[5] : "3D 보기를 만들지 못함 (" + c[5] + ")");
                if (File.Exists(places))
                {
                    // Left out on purpose, not missing.
                    File.WriteAllLines(FreshView(afm + ".tsv"), File.ReadAllLines(places, Encoding.UTF8).Select(line => {
                        string[] c = line.Split('\t');
                        string stem = Path.GetFileNameWithoutExtension(c[3] == "" ? c[2] : c[3]);
                        if ((c[5] == "FEM 없음" || c[5] == "로드 안 됨") && skipped.Contains(stem))
                            c[5] = Excluded;
                        return String.Join("\t", c);
                    }), Utf);
                }
            }
            catch (OperationCanceledException) { throw; }
            catch (Exception ex) { note = "3D 보기를 만들지 못함 (" + ex.Message + ")"; }
            if (note == "")
                return "";
            File.Copy(backup, afm, true);
            return ", " + note;
        }

        static void CopyOnce(string source, string target)
        {
            if (Names.Equals(Path.GetFullPath(source), Path.GetFullPath(target)))
                return;
            if (!File.Exists(target))
                File.Copy(source, target);
            else if (!SameContent(source, target))
                throw new Exception("결과 폴더에 내용이 다른 같은 이름의 PRT가 있습니다. " + target);
        }

        static bool SameContent(string a, string b)
        {
            using (var x = File.OpenRead(a))
            using (var y = new BinaryReader(File.OpenRead(b)))
            {
                if (x.Length != y.BaseStream.Length)
                    return false;
                var block = new byte[1 << 20];
                int count;
                while ((count = x.Read(block, 0, block.Length)) > 0)
                {
                    byte[] other = y.ReadBytes(count);
                    if (other.Length != count)
                        return false;
                    for (int i = 0; i < count; i++)
                        if (block[i] != other[i])
                            return false;
                }
                return true;
            }
        }

        void AfmStep(string action, string source, string output, string master, string[] map)
        {
            CheckStop();
            AfmEnd(action, AfmBegin(action, source, output, master), master, map);
        }

        /// <summary>The check of the AFM goes on during the couplings. This waits for its end.</summary>
        Action finishCheck;

        void FinishCheck()
        {
            Action finish = finishCheck;
            finishCheck = null;
            if (finish != null)
                finish();
        }

        string AfmJournal(string action)
        {
            string journal = At("PanelAssembly_" + action + ".vb");
            if (File.Exists(journal))
                return journal;
            const string Main = "Public Sub Main()";
            string code = Encoding.UTF8.GetString(Resource("PanelAssembly.vb")).TrimStart('\uFEFF')
                .Replace("__PANEL_RUN_DIRECTORY__", WorkDir).Replace("__ACTION__", action);
            // As in EarlyStart.py.
            File.WriteAllText(journal, code.Replace(Main, Main + @"
        Do Until File.Exists(At(ActionName & "".go""))
            If Not File.Exists(At(""nx.alive"")) OrElse DateTime.UtcNow.Subtract(File.GetLastWriteTimeUtc(At(""nx.alive""))).TotalSeconds>60 Then Return
            System.Threading.Thread.Sleep(50)
        Loop
        File.WriteAllText(At(ActionName & "".took""),"""")"), new UTF8Encoding(true));
            return journal;
        }

        NxProcess AfmBegin(string action, string source, string output, string master)
        {
            File.WriteAllLines(At(action + ".ini"), new[] { "Source=" + source, "Output=" + output, "AssemblyMaster=" + master,
                                                           "ReferenceDir=" + Path.GetDirectoryName(master) }, Utf);
            return Begin(action, AfmJournal(action));
        }

        void AfmEnd(string action, NxProcess nx, string master, string[] map)
        {
            string title = action == "afm" ? "AFM 조립" : "AFM 확인";
            string text = Finish(nx, () => {
                string stage = ReadShared(At(action + ".stage"));
                return new Progress { overall = title, file = Path.GetFileName(master), stage = stage == "" ? "NX 시작" : stage, percentage = "" };
            });
            string error = At(action + ".error");
            if (File.Exists(error))
            {
                CheckStop();
                throw new Exception(title + " 실패. " + File.ReadAllText(error, Encoding.UTF8));
            }
            if (!File.Exists(At(action + ".ok")))
                throw new Exception("NX가 " + title + " 저널을 끝내지 못했습니다.\n" + text.Trim());
            if (!map.SequenceEqual(File.ReadAllLines(At(action + ".mapped"), Encoding.UTF8), Names))
                throw new Exception(title + " 결과의 부품 배치가 원래 조립품과 다릅니다.");
        }
    }
}
