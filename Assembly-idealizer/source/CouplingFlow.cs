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
        public bool Made { get { return State == "생성"; } }
        public bool Bond { get { return Kind == "bond"; } }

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
        static readonly string[] CouplingFiles = { "nx_create_couplings.py", "nx_boltscan.py", "create_couplings.json", "bolt_scan.json" };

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
            File.WriteAllText(At("coupling.json"), json.Serialize(new Dictionary<string, string> {
                { "master", Path.Combine(folder, Path.GetFileName(input)) }, { "afm", Afm }, { "sim", sim } }), Utf);
            string journal = At("Coupling.py");
            File.WriteAllText(journal, Encoding.UTF8.GetString(Resource("Coupling.py")).Replace("__WORK__", json.Serialize(WorkDir)), Utf);

            List<Coupling> found;
            string note;
            try
            {
                string output = Launch(settings.Runner, journal, () => {
                    string stage = ReadShared(At("coupling.stage"));
                    return new Progress { overall = "열 커플링", file = Path.GetFileName(sim), stage = stage == "" ? "NX 시작" : stage, percentage = "" };
                });
                if (File.Exists(At("coupling.error")))
                    throw new Exception("열 커플링 실패. " + File.ReadAllText(At("coupling.error"), Encoding.UTF8));
                if (!File.Exists(At("coupling.ok")))
                {
                    CheckStop();
                    throw new Exception("NX가 열 커플링 저널을 끝내지 못했습니다.\n" + output.Trim());
                }
                note = File.ReadAllText(At("coupling.ok"), Encoding.UTF8);
                found = Coupling.Read(At("coupling.tsv"));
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
            foreach (string state in new[] { "합침", "제외", "실패" })
                if (found.Any(c => c.State == state))
                    SimInfo += ", " + state + " " + found.Count(c => c.State == state) + "개";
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
