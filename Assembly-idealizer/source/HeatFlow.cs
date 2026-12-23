using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;

namespace AssyIdealizer
{
    // Heat loads of the components in the SIM. FEMs and AFM are not changed.
    public partial class Engine
    {
        /// <summary>
        /// Replaces the heat loads this program made before. The SIM is the newest one of the AFM, or a new one.
        /// If anything fails the SIM stays as it was.
        /// </summary>
        public string ApplyHeat(string folder, HeatPlan plan, string runner)
        {
            plan.Check();
            if (!IsRunner(runner))
                throw new Exception("NX의 run_journal.exe를 찾지 못했습니다.");
            folder = Path.GetFullPath(folder);
            AfmModel model = AfmModel.Read(folder);
            string stem = Path.GetFileNameWithoutExtension(model.Afm), afm = Path.Combine(folder, model.Afm);
            string master = Path.Combine(folder, stem.Substring(0, stem.Length - 2) + ".prt"); // <assembly>_i.afm
            foreach (string file in new[] { afm, master })
                if (!File.Exists(file))
                    throw new Exception("파일이 없습니다. " + file);

            var active = plan.Sources.Where(s => s.On > 0 || s.Off > 0).ToList();
            var placed = model.Places.Where(p => p.Mapped).ToLookup(model.Key);
            var jobs = new List<object>();
            foreach (HeatSource source in active)
            {
                Place place = placed[source.Location].FirstOrDefault();
                if (place == null || place.Shape == null || !Names.Equals(place.Fem, source.Fem))
                    throw new Exception("AFM에서 소자를 찾지 못했습니다. " + source.Location);
                var points = plan.Mode == "table" && source.Average(plan.Period) != source.At(0, plan.Period) ? plan.Table(source) : new List<double[]>();
                jobs.Add(new { name = "[HEAT" + (jobs.Count + 1).ToString("000") + "]_" + Path.GetFileNameWithoutExtension(source.Fem), location = source.Location,
                               fem = source.Fem, box = place.Box(), power = plan.Mode == "average" ? source.Average(plan.Period) : source.On, points });
            }

            NewRun();
            string scripts = At("heat"), sim = Directory.GetFiles(folder, stem + "_sim*.sim").OrderByDescending(File.GetLastWriteTimeUtc).FirstOrDefault();
            bool fresh = sim == null;
            if (fresh)
                sim = NewFile(folder, stem + "_sim", ".sim");
            Directory.CreateDirectory(scripts);
            foreach (string name in new[] { "nx_create_couplings.py", "SimCommon.py" })
                File.WriteAllBytes(Path.Combine(scripts, name), Resource(name));
            var json = new JavaScriptSerializer { MaxJsonLength = Int32.MaxValue };
            File.WriteAllText(At("heat.json"), json.Serialize(new { master, afm, sim, sources = jobs }), Utf);
            string journal = At("Heat.py"), backup = At("before.sim");
            File.WriteAllText(journal, Encoding.UTF8.GetString(Resource("Heat.py")).Replace("__WORK__", json.Serialize(WorkDir)), Utf);
            if (!fresh)
                File.Copy(sim, backup);
            try
            {
                CheckStop();
                RunSimJournal("heat", "발열 입력", journal, sim, runner);
            }
            catch
            {
                if (fresh)
                    File.Delete(sim);
                else if (!File.Exists(sim) || !SameContent(backup, sim))
                    File.Copy(backup, sim, true);
                throw;
            }
            finally
            {
                if (File.Exists(At("heat.log")))
                    File.Copy(At("heat.log"), Path.Combine(folder, "heat_report.txt"), true);
            }
            string note = File.ReadAllText(At("heat.ok"), Encoding.UTF8);
            return Path.GetFileName(sim) + "에 발열 소자 " + jobs.Count + "개 입력" + (note == "" ? "" : ", " + note);
        }

        /// <summary>Coupling.py and Heat.py report through files named after the action.</summary>
        void RunSimJournal(string action, string title, string journal, string sim, string runner)
        {
            string output = Launch(runner, journal, () => {
                string stage = ReadShared(At(action + ".stage"));
                return new Progress { overall = title, file = Path.GetFileName(sim), stage = stage == "" ? "NX 시작" : stage, percentage = "" };
            });
            if (File.Exists(At(action + ".error")))
                throw new Exception(title + " 실패. " + File.ReadAllText(At(action + ".error"), Encoding.UTF8));
            if (File.Exists(At(action + ".ok")))
                return;
            CheckStop();
            throw new Exception("NX가 " + title + " 저널을 끝내지 못했습니다.\n" + output.Trim());
        }
    }
}
