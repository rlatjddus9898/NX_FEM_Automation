using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;

namespace AssyIdealizer
{
    /// <summary>One contact between two parts, as found by nx_boltscan.py.</summary>
    class Coupling
    {
        public string State, Pair, Name, Primary, Secondary, Value, Kind, Size, Count, Note;
        /// <summary>For the user. The names are made in Coupling.py.</summary>
        public const string NameRule = "이름 규칙: [TC][번호][Primary_2_Secondary]. Primary가 항상 먼저 옵니다.";
        public bool Made { get { return State == "생성"; } }
        /// <summary>The state in the words of the window.</summary>
        public string Shown { get { return State == "실패" ? "미생성" : State; } }
        public bool Bond { get { return Kind == "bond"; } }

        public Coupling Copy() { return (Coupling)MemberwiseClone(); }
        /// <summary>Both parts, the kind with its value, and the note, one per line.</summary>
        public string About
        {
            get { return Primary + " / " + Secondary + "\n" + (Bond ? "본딩" : "볼트 " + Size + " x " + Count) + (Value == "" ? "" : ", " + Value + " W/K") + "\n" + Note; }
        }

        public static List<Coupling> Read(string file)
        {
            return File.ReadAllLines(file, Encoding.UTF8).Select(line => line.Split('\t')).Select(c => {
                if (c.Length != 10)
                    throw new InvalidDataException("커플링 목록 형식이 다릅니다. " + file);
                return new Coupling { State = c[0], Pair = c[1], Name = c[2], Primary = c[3], Secondary = c[4], Value = c[5],
                                      Kind = c[6], Size = c[7], Count = c[8], Note = c[9] };
            }).ToList();
        }
    }

    // Thermal couplings on the AFM. The journals are Thermo-coupling's, embedded without changes. FEMs and AFM are never touched here.
    public partial class Engine
    {
        static readonly string[] CouplingFiles = { "nx_create_couplings.py", "nx_boltscan.py", "create_couplings.json", "bolt_scan.json", "SimCommon.py", "ScanSteps.py" };

        static string NewFile(string folder, string stem, string extension)
        {
            for (int n = 1; ; n++)
            {
                string file = Path.Combine(folder, stem + n + extension);
                if (!File.Exists(file))
                    return file;
            }
        }

        void MakeCouplings(string input, Settings settings)
        {
            CheckStop();
            string folder = Path.GetDirectoryName(Afm), scripts = At("coupling");
            // The name NX itself proposes. NX does not open two parts with the same base name.
            string sim = NewFile(folder, Path.GetFileNameWithoutExtension(Afm) + "_sim", ".sim");
            Directory.CreateDirectory(scripts);
            foreach (string name in CouplingFiles)
                File.WriteAllBytes(Path.Combine(scripts, name), Resource(name));
            var json = new JavaScriptSerializer();
            File.WriteAllText(At("coupling.json"), json.Serialize(new Dictionary<string, object> {
                { "master", Path.Combine(folder, Path.GetFileName(input)) }, { "afm", Afm }, { "sim", sim }, { "skipped", skipped.ToList() } }), Utf);
            string journal = At("Coupling.py");
            File.WriteAllText(journal, Encoding.UTF8.GetString(Resource("Coupling.py")).Replace("__WORK__", json.Serialize(WorkDir)), Utf);

            List<Coupling> found;
            string note;
            try
            {
                RunSimJournal("coupling", "열 커플링", journal, sim, settings.Runner, FollowCouplings());
                note = File.ReadAllText(At("coupling.ok"), Encoding.UTF8);
                found = Coupling.Read(At("coupling.tsv"));
                // The states of the list are final only now.
                foreach (Coupling c in found)
                    TellCoupling(c, null);
            }
            catch
            {
                File.Delete(sim); // Created by this run and not finished.
                throw;
            }
            finally { KeepReports(folder, scripts); }

            Sim = sim;
            int bolts = found.Count(c => c.Made && !c.Bond), bonds = found.Count(c => c.Made && c.Bond);
            SimInfo = "열 커플링 " + (bolts + bonds) + "개 (볼트 " + bolts + ", 본딩 " + bonds + ")";
            foreach (string state in new[] { "합침", "제외", "미생성" })
                if (found.Any(c => c.Shown == state))
                    SimInfo += ", " + state + " " + found.Count(c => c.Shown == state) + "개";
            if (found.Count == 0)
                SimInfo += ", 볼트로 체결되거나 맞닿은 부품을 찾지 못함";
            if (note != "")
                SimInfo += ", " + note;
            // For the 3D view of the program.
            for (int i = 0; i < found.Count; i++)
                if (found[i].Made)
                    File.Move(At("coupling." + i + ".view"), FreshView(Path.Combine(folder, Path.GetFileName(Afm) + "." + found[i].Pair + ".view")));
            File.Move(At("coupling.tsv"), FreshView(Afm + ".couplings"));
        }

        void TellCoupling(Coupling c, Shape shape)
        {
            if (Live != null)
                Live(new LiveEvent { Kind = "coupling", Part = c.Pair, Text = c.State, Problem = c.State == "실패", Coupling = c, Shape = shape });
        }

        /// <summary>Reads the live list of Coupling.py while NX works on it.</summary>
        Action FollowCouplings()
        {
            if (Live == null)
                return null;
            var states = new Dictionary<string, string> { { "pick", "요소 고르는 중" }, { "make", "만드는 중" }, { "made", "생성" }, { "merged", "합침" }, { "failed", "실패" } };
            var plan = new Dictionary<string, Coupling>();
            int read = 0;
            return () => {
                string[] lines = ReadShared(At("coupling.live")).Split('\n');
                for (; read < lines.Length; read++)
                {
                    string[] c = lines[read].TrimEnd('\r').Split('\t');
                    if (c.Last() != ".")
                        return; // NX is still writing it.
                    Coupling coupling;
                    if (c[0] == "plan" && c.Length == 10)
                        plan[c[1]] = coupling = new Coupling { State = c[8] == "" ? "대기" : "제외", Pair = c[1], Name = "", Primary = c[2], Secondary = c[3], Value = c[4],
                                                               Kind = c[5], Size = c[6], Count = c[7], Note = c[8] };
                    else if (!plan.TryGetValue(c[1], out coupling) || !states.ContainsKey(c[0]))
                        continue;
                    else
                    {
                        coupling.State = states[c[0]];
                        coupling.Note = c.Length > 3 ? c[2] : "";
                        // Only now it is settled which part is the primary one.
                        if (c.Length == 6 && c[3] != "" && c[4] != "")
                        {
                            coupling.Primary = c[3];
                            coupling.Secondary = c[4];
                        }
                        if (c[0] == "failed" && (skipped.Contains(coupling.Primary) || skipped.Contains(coupling.Secondary)))
                            coupling.State = "제외";
                    }
                    Shape shape = null;
                    if (c[0] == "made")
                        try { shape = Shape.Read(At("coupling." + c[1] + ".live")); }
                        catch (Exception) { } // Only the picture is missing.
                    TellCoupling(coupling.Copy(), shape);
                }
            };
        }

        /// <summary>The joint list and the logs explain every value and every joint left out.</summary>
        static void KeepReports(string folder, string scripts)
        {
            string target = Path.Combine(folder, "coupling_report");
            Directory.CreateDirectory(target);
            foreach (string file in Directory.GetFiles(scripts, "*.csv").Concat(Directory.GetFiles(scripts, "*.txt")))
                File.Copy(file, Path.Combine(target, Path.GetFileName(file)), true);
        }
    }
}
