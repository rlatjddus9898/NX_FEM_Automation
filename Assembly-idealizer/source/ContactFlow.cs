using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;

namespace AssyIdealizer
{
    /// <summary>
    /// How a contact without bolts conducts heat, such as Lead, Soldering or Thermal pad. One of the three ways to give the
    /// value is filled in. A value that is not entered yet stays null and is never guessed.
    /// </summary>
    public class ContactType
    {
        public string Name { get; set; }
        /// <summary>W/mK and mm: G = k A / t.</summary>
        public double? Conductivity { get; set; }
        public double? Thickness { get; set; }
        /// <summary>W/m2K: G = h A.</summary>
        public double? PerArea { get; set; }
        /// <summary>W/K of one contact, whatever its area.</summary>
        public double? Total { get; set; }

        public static List<ContactType> Defaults()
        {
            return new[] { "Lead", "Soldering", "Thermal pad" }.Select(n => new ContactType { Name = n }).ToList();
        }

        public string Problem()
        {
            if (String.IsNullOrWhiteSpace(Name) || Name.IndexOfAny("\t\r\n\"|=:".ToCharArray()) >= 0)
                return "종류 이름을 확인하세요.";
            if (new[] { Conductivity, Thickness, PerArea, Total }.Any(v => v != null && (!(v > 0) || Double.IsInfinity(v.Value))))
                return Name + "의 값은 0보다 커야 합니다.";
            bool layer = Conductivity != null || Thickness != null;
            int ways = (layer ? 1 : 0) + (PerArea != null ? 1 : 0) + (Total != null ? 1 : 0);
            return ways == 0 ? Name + "의 값을 입력하세요." : ways > 1 ? Name + "은(는) 한 가지 방식으로만 입력하세요." :
                   layer && (Conductivity == null || Thickness == null) ? Name + "의 k와 두께를 모두 입력하세요." : "";
        }

        /// <summary>W/K for a contact of this many mm2.</summary>
        public double Conductance(double area)
        {
            return Total ?? (PerArea != null ? PerArea.Value * area * 1e-6 : Conductivity.Value * area / Thickness.Value / 1000);
        }

        public string About
        {
            get
            {
                return Total != null ? "값 " + Text(Total) + " W/K" : PerArea != null ? "h " + Text(PerArea) + " W/m2K" : "k " + Text(Conductivity) + " W/mK, t " + Text(Thickness) + " mm";
            }
        }

        public static string Text(double? value) { return value == null ? "" : value.Value.ToString("G6", CultureInfo.InvariantCulture); }
    }

    public partial class Engine
    {
        static readonly string[] ContactFiles = { "nx_create_couplings.py", "create_couplings.json", "SimCommon.py" };

        /// <summary>
        /// Makes, changes or removes (null) the couplings of these contacts in the newest SIM of the AFM. If anything fails the SIM stays
        /// as it was.
        /// </summary>
        internal string ApplyContacts(string folder, IDictionary<Coupling, ContactType> wanted, string runner)
        {
            string problem = wanted.Values.Where(t => t != null).Select(t => t.Problem()).FirstOrDefault(p => p != "");
            if (problem != null)
                throw new Exception(problem);
            if (!IsRunner(runner))
                throw new Exception("NX의 run_journal.exe를 찾지 못했습니다.");
            folder = Path.GetFullPath(folder);
            AfmModel model = AfmModel.Read(folder);
            string stem = Path.GetFileNameWithoutExtension(model.Afm), afm = Path.Combine(folder, model.Afm);
            string master = Path.Combine(folder, stem.Substring(0, stem.Length - 2) + ".prt"); // <assembly>_i.afm
            string sim = Directory.GetFiles(folder, stem + "_sim*.sim").OrderByDescending(File.GetLastWriteTimeUtc).FirstOrDefault();
            if (sim == null)
                throw new Exception("결과 폴더에 SIM이 없습니다. 열 커플링을 켜고 다시 실행하세요.");
            // The list on disk gets the new values, so its own objects are used.
            var jobs = new Dictionary<Coupling, ContactType>();
            foreach (var pair in wanted)
            {
                Coupling own = model.Couplings.FirstOrDefault(c => c.Pair == pair.Key.Pair && c.Contact);
                if (own == null || (pair.Value != null && pair.Value.Total == null && own.Area <= 0))
                    throw new Exception("접촉 정보를 찾지 못했습니다. " + pair.Key.Name);
                jobs[own] = pair.Value;
            }
            NewRun();
            string scripts = At("contact"), journal = At("Contact.py"), backup = At("before.sim");
            Directory.CreateDirectory(scripts);
            foreach (string name in ContactFiles)
                File.WriteAllBytes(Path.Combine(scripts, name), Resource(name));
            var json = new JavaScriptSerializer { MaxJsonLength = Int32.MaxValue };
            File.WriteAllText(At("contact.json"), json.Serialize(new { master, afm, sim, contacts = jobs.Select(j => new {
                name = j.Key.Name, groups = j.Key.Groups, value = j.Value == null ? (double?)null : j.Value.Conductance(j.Key.Area),
                text = j.Value == null ? "" : j.Value.Name + ", " + j.Value.About + ", " + ContactType.Text(j.Key.Area) + " mm2" }).ToList() }), Utf);
            File.WriteAllText(journal, Encoding.UTF8.GetString(Resource("Contact.py")).Replace("__WORK__", json.Serialize(WorkDir)), Utf);
            File.Copy(sim, backup);
            try
            {
                CheckStop();
                RunSimJournal("contact", "접촉 반영", journal, sim, runner);
                foreach (var job in jobs)
                    job.Key.Assign(job.Value);
                File.WriteAllLines(Path.Combine(folder, AfmModel.FolderName, model.Afm + ".couplings"), model.Couplings.Select(c => c.Line), Utf);
            }
            catch
            {
                if (!File.Exists(sim) || !SameContent(backup, sim))
                    File.Copy(backup, sim, true);
                throw;
            }
            int left = model.Couplings.Count(c => c.Open);
            return Path.GetFileName(sim) + "에 접촉 " + jobs.Count(j => j.Value != null) + "개 반영" + (left == 0 ? "" : ", 종류 미지정 " + left + "개");
        }
    }
}
