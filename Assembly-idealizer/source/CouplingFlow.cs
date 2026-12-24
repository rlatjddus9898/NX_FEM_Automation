using System;
using System.Collections.Generic;
using System.Globalization;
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
        public string Shown { get { return State == "실패" ? "미생성" : Apart ? "떨어져 있음" : Open ? "종류 미지정" : State; } }
        /// <summary>Touching without bolts, or near.</summary>
        public bool Bond { get { return Kind == "bond" || Near; } }
        /// <summary>The two faces look at each other across a gap. Only the user knows whether something in it conducts heat.</summary>
        public bool Near { get { return Kind == "near"; } }
        /// <summary>Such a pair without a coupling, which is all right.</summary>
        public bool Apart { get { return Near && State == "미지정"; } }
        /// <summary>mm2, and the element groups in the SIM. Only for contacts without bolts.</summary>
        public double Area;
        public string[] Groups = { "", "" };
        /// <summary>Two circuit boards never get a coupling with each other. One that an older version made can still be removed.</summary>
        public bool TwoBoards;
        /// <summary>The user can choose what kind of contact it is.</summary>
        public bool Contact { get { return Bond && Groups[0] != "" && (Made || !TwoBoards); } }
        /// <summary>Touching, but no kind chosen, so there is no coupling in the SIM.</summary>
        public bool Open { get { return State == "미지정" && !Near && !TwoBoards; } }
        public bool Drawn { get { return Made || (State == "미지정" && !TwoBoards); } }
        /// <summary>The same for every contact between these two parts, whichever is the primary one.</summary>
        public string PartPair { get { return String.Join("|", new[] { Primary, Secondary }.OrderBy(n => n, StringComparer.OrdinalIgnoreCase)); } }
        public string KindText { get { return !Bond ? Size + " x " + Count : Made ? Size : Near ? "떨어짐" : "접촉"; } }

        public void Assign(ContactType type)
        {
            State = type == null ? "미지정" : "생성";
            Size = type == null ? "BOND" : type.Name;
            Value = type == null ? "" : type.Shown(Area);
        }

        /// <summary>False for a Perfect Contact of 1.13.0 to 1.18.2, which has no value, so that it is replaced.</summary>
        public bool Has(ContactType type) { return Made && Size == type.Name && Value == type.Shown(Area); }

        public Coupling Copy() { return (Coupling)MemberwiseClone(); }
        /// <summary>Both parts, the kind with its value, and the note, one per line.</summary>
        public string About
        {
            get { return Primary + " / " + Secondary + "\n" + (!Bond ? "볼트 " + Size + " x " + Count : (Made ? Size : Near ? "떨어져 있음, 커플링 없음" : "접촉, 종류 미지정") + (Area > 0 ? ", " + ContactType.Text(Area) + " mm²" : "")) + (Value == "" || !Char.IsDigit(Value[0]) ? "" : ", " + Value + " W/K") + "\n" + Note; }
        }

        /// <summary>As Coupling.py writes it.</summary>
        public string Line { get { return String.Join("\t", State, Pair, Name, Primary, Secondary, Value, Kind, Size, Count, Note, ContactType.Text(Area), Groups[0], Groups[1]); } }

        public static List<Coupling> Read(string file)
        {
            return File.ReadAllLines(file, Encoding.UTF8).Select(line => line.Split('\t')).Select(c => {
                if (c.Length != 10 && c.Length != 13) // 10 before 1.10.0
                    throw new InvalidDataException("커플링 목록 형식이 다릅니다. " + file);
                return new Coupling { State = c[0], Pair = c[1], Name = c[2], Primary = c[3], Secondary = c[4], Value = c[5],
                                      Kind = c[6], Size = ContactType.Renamed(c[7]), Count = c[8], Note = c[9],
                                      Area = c.Length == 10 ? 0 : Double.Parse(c[10], CultureInfo.InvariantCulture),
                                      Groups = c.Length == 10 ? new[] { "", "" } : new[] { c[11], c[12] } };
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

        /// <summary>Coupling.py and the files beside it.</summary>
        string CouplingJournal()
        {
            string scripts = At("coupling"), journal = At("Coupling.py");
            if (File.Exists(journal))
                return journal;
            Directory.CreateDirectory(scripts);
            foreach (string name in CouplingFiles)
                File.WriteAllBytes(Path.Combine(scripts, name), Resource(name));
            File.WriteAllText(journal, Encoding.UTF8.GetString(Resource("Coupling.py")).Replace("__WORK__", new JavaScriptSerializer().Serialize(WorkDir)), Utf);
            return journal;
        }

        void MakeCouplings(string input, Settings settings)
        {
            CheckStop();
            string folder = Path.GetDirectoryName(Afm), scripts = At("coupling"), journal = CouplingJournal();
            // The name NX itself proposes. NX does not open two parts with the same base name.
            string sim = NewFile(folder, Path.GetFileNameWithoutExtension(Afm) + "_sim", ".sim");
            // The 3D view knows the shapes of the parts, and a board is flat.
            bool viewed = AfmModel.Exists(folder);
            var boards = new HashSet<string>(viewed ? AfmModel.Read(folder).BoardNames : Parts.Where(p => p.Fem != "").Select(p => PartStem(p.Fem)).Where(p => Boards.Is(p, (double[])null)), Names);
            // Contacts are only looked for among the parts with a FEM.
            Dictionary<string, object> values = ScanInput(Parts.Where(p => p.Fem != "").GroupBy(p => Path.GetFileName(p.Source), Names).ToDictionary(g => g.Key, g => Path.GetFileName(g.First().Fem)),
                                                          Parts.Where(p => p.Fem != "" && boards.Contains(PartStem(p.Fem))).Select(p => Path.GetFileName(p.Source)));
            int scan = AskScan(values);
            values["scan"] = scan;
            values["master"] = Path.Combine(folder, Path.GetFileName(input));
            values["afm"] = Afm;
            values["sim"] = sim;
            values["skipped"] = skipped.ToList();
            File.WriteAllText(At("coupling.json"), new JavaScriptSerializer().Serialize(values), Utf);

            List<Coupling> found;
            string note;
            Action follow = FollowCouplings() ?? (() => { });
            try
            {
                RunSimJournal("coupling", "열 커플링", journal, sim, () => { WatchScan(); follow(); });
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
            int open = found.Count(c => c.Open);
            SimInfo = "볼트 커플링 " + found.Count(c => c.Made) + "개" + (open == 0 ? "" : ", 종류 미지정 접촉 " + open + "개 (3D 화면의 Thermal Coupling 설정)");
            foreach (string state in new[] { "합침", "제외", "미생성" })
                if (found.Any(c => c.Shown == state))
                    SimInfo += ", " + state + " " + found.Count(c => c.Shown == state) + "개";
            if (found.Any(c => c.Apart))
                SimInfo += ", 떨어져 마주 보는 면 " + found.Count(c => c.Apart) + "곳 (Thermal pad 후보)";
            string slow = ReadShared(At("coupling.slow"));
            if (slow != "")
                SimInfo += ", 요소를 모두 읽은 FEM " + slow.Split('\n').Length + "개";
            if (found.Count == 0)
                SimInfo += ", 볼트로 체결되거나 맞닿은 부품을 찾지 못함";
            if (note != "")
                SimInfo += ", " + note;
            SimInfo += ". " + Boards.About(boards);
            // For the 3D view of the program.
            for (int i = 0; i < found.Count; i++)
                if (found[i].Drawn)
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
            var states = new Dictionary<string, string> { { "pick", "요소 고르는 중" }, { "make", "만드는 중" }, { "made", "생성" }, { "open", "미지정" }, { "merged", "합침" }, { "failed", "실패" } };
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
                    if (c[0] == "made" || c[0] == "open")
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
