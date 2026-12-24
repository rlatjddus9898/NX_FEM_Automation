using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;

namespace AssyIdealizer
{
    /// <summary>One step of a running job for the 3D window.</summary>
    class LiveEvent
    {
        /// <summary>places (before the AFM), afm (its placements and shapes), part (the state changed), fem (the mesh is ready), coupling or note.</summary>
        public string Kind;
        /// <summary>File name of the source PRT, or the pair number of a coupling.</summary>
        public string Part = "";
        public string Text = "";
        public bool Problem;
        public Shape Shape;
        public Coupling Coupling;
        public List<Place> Places;
    }

    // The placements before the idealization, and every FEM as soon as NX has saved it. A problem here never stops the run.
    public partial class Engine
    {
        /// <summary>Called on the thread of the run.</summary>
        internal Action<LiveEvent> Live;

        void Tell(string kind, string part, string text, bool problem = false, Shape shape = null)
        {
            if (Live != null)
                Live(new LiveEvent { Kind = kind, Part = part, Text = text, Problem = problem, Shape = shape });
        }

        /// <summary>Lists the files of all components (cad.files), their placements for the 3D window, and the holes that a part goes through (cad.holes).</summary>
        /// <param name="starter">The journal of the idealization, whose NX can start while this one is still reading.</param>
        void ReadCad(string input, Settings settings, string starter = null)
        {
            const string Failed = "부품 배치를 읽지 못해 AFM을 만들 때까지 FEM을 하나씩 표시합니다. ";
            try
            {
                string scripts = At("cad");
                Directory.CreateDirectory(scripts);
                foreach (string name in new[] { "SimCommon.py", "PassingHoles.py" })
                    File.WriteAllBytes(Path.Combine(scripts, name), Resource(name));
                var json = new JavaScriptSerializer();
                bool scan = starter != null && several && settings.MakeFem && settings.MakeAfm && settings.MakeCoupling;
                File.WriteAllText(At("cad.json"), json.Serialize(new { input, scan }), Utf);
                if (scan)
                {
                    Directory.CreateDirectory(At("scan.1"));
                    foreach (string name in new[] { "nx_boltscan.py", "ScanSteps.py", "bolt_scan.json" })
                        File.WriteAllBytes(Path.Combine(At("scan.1"), name), Resource(name));
                }
                string journal = At("CadView.py");
                File.WriteAllText(journal, Encoding.UTF8.GetString(Resource("CadView.py")).Replace("__WORK__", json.Serialize(WorkDir)), Utf);
                NxProcess nx = Begin(null, journal);
                Times.Start();
                while (!nx.Nx.WaitForExit(200) && !File.Exists(At("cad.ok")) && !File.Exists(At("cad.error")))
                {
                    string stage = ReadShared(At("cad.stage"));
                    // Not before this one has its licence.
                    if (starter != null && stage != "")
                        StartIdealize(starter);
                    Report(new Progress { overall = "배치 읽기", file = Path.GetFileName(input), stage = stage == "" ? "NX 시작" : stage, percentage = "" });
                }
                string output = "";
                if (scan && File.Exists(At("cad.ok")) && nx.Running)
                {
                    scout = nx;
                    ReadWanted();
                    if (wantedParts != null)
                        AskScan(ScanInput(wantedParts.Keys.ToDictionary(name => name, name => Path.GetFileNameWithoutExtension(name) + "_i_fem1.fem"),
                                          wantedParts.Where(p => Boards.Is(Path.GetFileNameWithoutExtension(p.Key), p.Value.Length == 3 ? p.Value : null)).Select(p => p.Key)));
                }
                else
                {
                    KeepOutput(nx);
                    output = nx.Output.ToString();
                    nx.Nx.Dispose();
                }
                Times.Pause();
                if (Live != null && File.Exists(At("cad.places")))
                    Live(new LiveEvent { Kind = "places", Places = File.ReadAllLines(At("cad.places"), Encoding.UTF8).Select(Place.Parse).ToList() });
                string note = ReadShared(At("cad.ok"));
                if (File.Exists(At("cad.error")))
                    Tell("note", "", Failed + File.ReadAllText(At("cad.error"), Encoding.UTF8), true);
                else if (!File.Exists(At("cad.places")))
                    Tell("note", "", Failed + output.Trim(), true);
                else if (note != "")
                    Tell("note", "", note, true);
            }
            catch (Exception ex) { Tell("note", "", Failed + ex.Message, true); }
        }

        /// <summary>From now on the 3D window shows the real AFM, where the couplings go.</summary>
        void TellAfm()
        {
            if (Live == null)
                return;
            try { Live(new LiveEvent { Kind = "afm", Places = AfmModel.Read(Path.GetDirectoryName(Afm)).Places }); }
            catch (Exception) { } // The window keeps what it has.
        }

        void TellFem(PartRow part, string view, string[] c)
        {
            if (Live == null)
                return;
            string name = Path.GetFileName(part.Source);
            if (c[1] == "SKIP")
                return;
            if (c[1] != "OK")
            {
                Tell("part", name, "FEM 미생성", true);
                return;
            }
            Shape shape = null;
            try { shape = Shape.Read(view); }
            catch (Exception ex) { Tell("note", name, "FEM 형상을 읽지 못함 (" + ex.Message + ")", true); }
            Tell("fem", name, "FEM 생성, 요소 " + Int32.Parse(c[3]).ToString("N0") + "개", false, shape);
        }
    }
}
