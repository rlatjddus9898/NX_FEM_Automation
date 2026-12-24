using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;

namespace AssyIdealizer
{
    /// <summary>One step of a running job for the comparison window.</summary>
    class LiveEvent
    {
        /// <summary>places, cad, part (the state changed), fem (the mesh is ready), coupling or note.</summary>
        public string Kind;
        /// <summary>File name of the source PRT, or the pair number of a coupling.</summary>
        public string Part = "";
        public string Text = "";
        public bool Problem;
        public Shape Shape;
        public Coupling Coupling;
        public List<Place> Places;
    }

    // CAD shapes before the idealization, and every FEM as soon as NX has saved it. A problem here never stops the run.
    public partial class Engine
    {
        /// <summary>Called on the thread of the run.</summary>
        internal Action<LiveEvent> Live;

        void Tell(string kind, string part, string text, bool problem = false, Shape shape = null)
        {
            if (Live != null)
                Live(new LiveEvent { Kind = kind, Part = part, Text = text, Problem = problem, Shape = shape });
        }

        /// <summary>Without shapes it only lists the files of all components (cad.files).</summary>
        void ReadCad(string input, Settings settings, bool shapes)
        {
            try
            {
                string scripts = At("cad");
                Directory.CreateDirectory(scripts);
                foreach (string name in new[] { Journal, "SimCommon.py" })
                    File.WriteAllBytes(Path.Combine(scripts, name), Resource(name));
                var json = new JavaScriptSerializer();
                File.WriteAllText(At("cad.json"), json.Serialize(new { input, shapes }), Utf);
                string journal = At("CadView.py");
                File.WriteAllText(journal, Encoding.UTF8.GetString(Resource("CadView.py")).Replace("__WORK__", json.Serialize(WorkDir)), Utf);
                bool placed = false;
                int shown = 0;
                string output = Launch(settings.Runner, journal, () => {
                    if (!placed && File.Exists(At("cad.places")))
                    {
                        placed = true;
                        if (Live != null && shapes)
                            Live(new LiveEvent { Kind = "places", Places = File.ReadAllLines(At("cad.places"), Encoding.UTF8).Select(Place.Parse).ToList() });
                    }
                    foreach (string line in ReadShared(At("cad.tsv")).Split('\n').Skip(shown))
                    {
                        string[] c = line.TrimEnd('\r').Split('\t');
                        if (c.Length != 3 || c[2] == "")
                            break;
                        shown++;
                        if (c[2] == "OK")
                            Tell("cad", c[1], "", false, Shape.Read(At("cad_" + c[0] + ".view")));
                        else
                            Tell("note", c[1], "CAD 형상을 읽지 못함 (" + c[2] + ")", true);
                    }
                    string stage = ReadShared(At("cad.stage"));
                    return new Progress { overall = shapes ? "CAD 읽기" : "AFM 준비", file = Path.GetFileName(input), stage = stage == "" ? "NX 시작" : stage, percentage = "" };
                });
                if (File.Exists(At("cad.error")))
                    Tell("note", "", "CAD를 표시하지 못함. " + File.ReadAllText(At("cad.error"), Encoding.UTF8), true);
                else if (!placed)
                    Tell("note", "", "CAD를 표시하지 못함. " + output.Trim(), true);
            }
            catch (Exception ex) { Tell("note", "", "CAD를 표시하지 못함. " + ex.Message, true); }
        }

        void TellFem(PartRow part, string view, string[] c)
        {
            if (Live == null)
                return;
            string name = Path.GetFileName(part.Source);
            if (c[1] != "OK")
            {
                Tell("part", name, "FEM 실패. " + c[5], true);
                return;
            }
            Shape shape = null;
            try { shape = Shape.Read(view); }
            catch (Exception ex) { Tell("note", name, "FEM 형상을 읽지 못함 (" + ex.Message + ")", true); }
            Tell("fem", name, "FEM 완료, 요소 " + Int32.Parse(c[3]).ToString("N0") + "개", false, shape);
        }
    }
}
