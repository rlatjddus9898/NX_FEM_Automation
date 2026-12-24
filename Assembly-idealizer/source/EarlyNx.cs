using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

namespace AssyIdealizer
{
    // NX takes some ten seconds to start, and a run needs it at least seven times. So the next ones start while the present ones
    // still work, and their journals wait for <name>.go, see EarlyStart.py. Every step also works without them.
    public partial class Engine
    {
        class NxProcess
        {
            public string Name, Journal;
            public Process Nx;
            public readonly StringBuilder Output = new StringBuilder();
            /// <summary>Started before its work was ready.</summary>
            public bool Early;
            public bool Running { get { return Nx != null && !Nx.HasExited; } }
        }

        const string Alive = "nx.alive";
        readonly Dictionary<string, NxProcess> early = new Dictionary<string, NxProcess>();
        /// <summary>The NX that has read the assembly. It goes on with the scan for bolts and contacts.</summary>
        NxProcess scout;
        /// <summary>More NX than the step needs may be open. Not with one NX in the settings, nor after a licence was missing.</summary>
        bool several;
        int workers = 1;
        /// <summary>Which steps follow the FEMs.</summary>
        string[] following = new string[0];
        Timer heart;

        void OpenEarly(Settings settings)
        {
            workers = Math.Max(1, Math.Min(Settings.MostWorkers, settings.Workers));
            several = workers > 1;
            following = !settings.MakeFem || !settings.MakeAfm ? new string[0] : settings.MakeCoupling ? new[] { "afm", "view", "coupling", "afmcheck" } : new[] { "afm", "view", "afmcheck" };
            File.WriteAllText(At(Alive), "");
            heart = new Timer(o => {
                try { File.SetLastWriteTimeUtc(At(Alive), DateTime.UtcNow); }
                catch (IOException) { } // Deleted, so that all waiting NX end.
                catch (UnauthorizedAccessException) { }
            }, null, 5000, 5000);
        }

        /// <summary>The NX that still wait have nothing open, and the scan saves nothing.</summary>
        void CloseEarly()
        {
            if (heart != null)
                heart.Dispose();
            File.Delete(At(Alive));
            EndScout();
            foreach (NxProcess nx in early.Values)
                nx.Nx.Dispose();
            early.Clear();
        }

        /// <summary>A licence problem or a slow start here is no problem of the run.</summary>
        void StartEarly(string name, string journal)
        {
            if (!several || early.ContainsKey(name) || File.Exists(At(name + ".go")))
                return;
            lock (gate)
                if (stopRequested)
                    return;
            try
            {
                NxProcess nx = early[name] = StartNx(name, journal);
                nx.Early = true;
                File.WriteAllText(At(name + ".pid"), nx.Nx.Id.ToString());
            }
            catch (Win32Exception) { several = false; }
        }

        int Waiting { get { return early.Values.Count(nx => nx.Running); } }

        /// <summary>The NX for this step, which may start its work now: the one that waits for it, or a new one.</summary>
        NxProcess Begin(string name, string journal)
        {
            if (name == null)
                return StartNx(null, journal);
            File.Delete(At(name + ".took"));
            NxProcess nx;
            if (early.TryGetValue(name, out nx))
            {
                early.Remove(name);
                if (!nx.Running)
                {
                    KeepOutput(nx);
                    nx.Nx.Dispose();
                    nx = null;
                }
            }
            File.WriteAllText(At(name + ".go"), "");
            return nx ?? StartNx(name, journal);
        }

        /// <summary>Whether this NX has ended before its work, and another one may do it.</summary>
        bool Again(NxProcess nx)
        {
            if (nx.Name == null || File.Exists(At(nx.Name + ".took")))
                return false;
            lock (gate)
                if (stopRequested && !nx.Early)
                    return false;
            return nx.Early || FreeLicences();
        }

        /// <summary>A step got no NX, perhaps because others of this run have all licences. Returns whether there were any.</summary>
        bool FreeLicences()
        {
            several = false;
            var others = early.Values.Concat(new[] { scout }).Where(nx => nx != null && nx.Running).ToList();
            if (others.Count == 0)
                return false;
            foreach (NxProcess nx in others)
                try { nx.Nx.Kill(); } // They have saved nothing, and nothing is open in them but the assembly.
                catch (Win32Exception) { }
                catch (InvalidOperationException) { } // Just ended.
            foreach (NxProcess nx in others)
                nx.Nx.WaitForExit(20000);
            return true;
        }

        void KeepOutput(NxProcess nx)
        {
            nx.Nx.WaitForExit(); // The rest of its output.
            lock (nx.Output)
                File.AppendAllText(At("nx_runner.log"), nx.Output + "exit " + nx.Nx.ExitCode + (nx.Name == null ? "" : " " + nx.Name) + "\n", Utf);
        }

        // ---- While the idealization runs ----
        /// <summary>The names of the parts that should get a FEM and their sizes, or null before the assembly is read.</summary>
        Dictionary<string, double[]> wantedParts;

        void ReadWanted()
        {
            if (wantedParts != null || !File.Exists(At("cad.sizes")))
                return;
            wantedParts = File.ReadAllLines(At("cad.sizes"), Encoding.UTF8).Select(line => line.Split('\t')).GroupBy(c => c[0], Names)
                              .ToDictionary(g => g.Key, g => g.First().Skip(1).Select(v => Double.Parse(v, System.Globalization.CultureInfo.InvariantCulture)).ToArray(), Names);
        }

        /// <summary>The NX of the idealization. The first one gives the others their work, see Idealize.py.</summary>
        void StartIdealize(string journal)
        {
            StartEarly("idealize", journal);
            ReadWanted();
            for (int n = 2; wantedParts != null && n <= Math.Min(workers, wantedParts.Count); n++)
                StartEarly("slot_" + n, journal);
        }

        /// <summary>Tells Idealize.py which of them have ended.</summary>
        void WatchSlots()
        {
            foreach (NxProcess nx in early.Values.Where(nx => nx.Name.StartsWith("slot_") && !nx.Running).ToList())
            {
                KeepOutput(nx);
                File.WriteAllText(At(nx.Name + ".log"), nx.Output.ToString(), Utf);
                File.WriteAllText(At(nx.Name + ".ended"), "");
                nx.Nx.Dispose();
                early.Remove(nx.Name);
            }
        }

        /// <summary>One more NX for the FEMs for every one that has no part left to idealize.</summary>
        void StartCrew(Settings settings)
        {
            int busy = ReadShared(At("pool.active")).Split(new[] { '\n' }, StringSplitOptions.RemoveEmptyEntries).Length;
            if (!settings.MakeFem || wantedParts == null || ReadShared(At("pool.waiting")) != "0")
                return;
            int next = early.Values.Count(nx => nx.Name.StartsWith("fem_")) + 1;
            if (next <= Math.Min(workers, wantedParts.Count) - busy)
                StartEarly("fem_" + next, CrewJournal("fem", next));
        }

        /// <summary>While the last FEMs are made: the NX of the steps after them take the places of those without work.</summary>
        void StartNext(int meshing)
        {
            string next = following.FirstOrDefault(name => !early.ContainsKey(name) && !File.Exists(At(name + ".go")));
            if (next != null && meshing + Waiting < workers)
                StartEarly(next, next == "view" ? CrewJournal(next) : next == "coupling" ? CouplingJournal() : AfmJournal(next));
        }

        // ---- The scan for the couplings ----
        int scans;
        string scanned = "";

        /// <summary>The PRT files with a FEM and their FEM files, and the PRT files of the circuit boards.</summary>
        static Dictionary<string, object> ScanInput(Dictionary<string, string> fems, IEnumerable<string> boards)
        {
            return new Dictionary<string, object> { { "fems", fems.OrderBy(f => f.Key, Names).ToDictionary(f => f.Key, f => f.Value) },
                                                    { "boards", boards.Distinct(Names).OrderBy(b => b, Names).ToList() } };
        }

        /// <summary>
        /// Has the scan done for these parts, unless it is already done or under way. Returns its number, or 0 when Coupling.py has to do it.
        /// </summary>
        int AskScan(Dictionary<string, object> input)
        {
            string text = new JavaScriptSerializer().Serialize(input);
            bool same = scans > 0 && Names.Equals(text, scanned);
            if (scout == null || !scout.Running)
                // It may have ended after the scan. Its result stays.
                return same && File.Exists(At("scan." + scans + ".ok")) ? scans : 0;
            if (same)
                return scans;
            if (scans > 0)
                File.WriteAllText(At("scan." + scans + ".stop"), "");
            scanned = text;
            scans++;
            scanBegun = DateTime.UtcNow;
            File.WriteAllText(At("scan.tmp"), text, Utf);
            File.Move(At("scan.tmp"), At("scan." + scans + ".json"));
            return scans;
        }

        DateTime scanBegun;
        bool scanTold;

        void TellScan(Progress state)
        {
            string at = At("scan." + scans);
            if (scans == 0 || File.Exists(at + ".error"))
                return;
            state.Scanned = File.Exists(at + ".ok");
            if (state.Scanned && !scanTold)
                Times.Beside("볼트와 접촉면 찾기", (File.GetLastWriteTimeUtc(at + ".ok") - scanBegun).TotalSeconds);
            scanTold = state.Scanned;
            if (!state.Scanned)
                state.Beside = scout == null ? "" : ReadShared(at + ".stage");
        }

        /// <summary>Coupling.py waits for the scan. It must learn that this NX has ended.</summary>
        void WatchScan()
        {
            if (scans > 0 && scout != null && !scout.Running && !File.Exists(At("scan." + scans + ".ok")) && !File.Exists(At("scan." + scans + ".error")))
                File.WriteAllText(At("scan." + scans + ".error"), "NX가 끝남", Utf);
        }

        void EndScout()
        {
            if (scout == null)
                return;
            File.WriteAllText(At("scan.end"), "");
            if (scans > 0)
                File.WriteAllText(At("scan." + scans + ".stop"), "");
            scout.Nx.Dispose();
            scout = null;
        }
    }
}
