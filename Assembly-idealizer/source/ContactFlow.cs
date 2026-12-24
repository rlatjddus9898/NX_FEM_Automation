using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;

namespace AssyIdealizer
{
    /// <summary>One input of a kind of contact.</summary>
    public class ContactField
    {
        public string Key, Label, Unit;
        /// <summary>Filled in for the user. Null stays blank and is never guessed.</summary>
        public double? Default;
        /// <summary>Shown when the field may stay blank.</summary>
        public string Blank = "";

        public ContactField(string key, string label, string unit, double? value = null, string blank = "")
        {
            Key = key;
            Label = label;
            Unit = unit;
            Default = value;
            Blank = blank;
        }
    }

    /// <summary>
    /// How a contact without bolts conducts heat, with the values for it. Lengths in mm, conductivity in W/mmK, result in W/K.
    /// The leads or balls of one component form one contact.
    /// </summary>
    public class ContactType
    {
        public const string Lead = "Lead soldering", Ball = "Ball lead", Pad = "Perfect contact", Unmodelled = "Thermal pad (모델링 안 함)", Direct = "직접 입력";
        string name;
        public string Name { get { return name; } set { name = Renamed(value); } }

        /// <summary>
        /// Up to 1.14.0 "Thermal pad" was NX's Perfect Contact. Up to 1.17.0 there also was one with a value, which 성연 dropped. Both are
        /// the Perfect Contact now, so the kind with the resistance of a pad needs a name of its own.
        /// </summary>
        public static string Renamed(string name) { return new[] { "Thermal pad", "Thermal pad (값)", "Perfect contact (값)" }.Contains(name) ? Pad : name; }

        public Dictionary<string, double> Values { get; set; }

        /// <summary>
        /// NX's Perfect Contact, without a value. A thermal pad is a part with its own FEM, which already has its resistance, so its faces
        /// are only joined.
        /// </summary>
        public bool Perfect { get { return Name == Pad; } }

        public ContactType() { Values = new Dictionary<string, double>(); }

        public static readonly string[] Names = { Lead, Ball, Pad, Unmodelled, Direct };

        public static ContactField[] Fields(string name)
        {
            switch (name)
            {
                case Lead:
                    return new[] { new ContactField("length", "Lead 길이", "mm"), new ContactField("width", "Lead 단면 가로", "mm", null, "면적 입력 시 빈칸"),
                                   new ContactField("height", "Lead 단면 세로", "mm", null, "면적 입력 시 빈칸"),
                                   new ContactField("area", "Lead 1개 단면적", "mm²", null, "가로×세로 시 빈칸"), new ContactField("count", "Lead 개수", "개"),
                                   new ContactField("k", "Lead 선 전도도", "W/mm·K", .033) };
                case Ball:
                    return new[] { new ContactField("count", "Ball 개수", "개"), new ContactField("radius", "Ball 반지름", "mm"),
                                   new ContactField("k", "Solder 전도도", "W/mm·K", .05), new ContactField("depth", "실장깊이", "mm", null, "빈칸은 Ball 반지름") };
                case Unmodelled:
                    return new[] { new ContactField("k", "Pad 전도도", "W/mm·K"), new ContactField("width", "Pad 가로", "mm"), new ContactField("height", "Pad 세로", "mm"),
                                   new ContactField("thickness", "Pad 두께", "mm") };
                case Direct:
                    return new[] { new ContactField("total", "접촉 1곳의 값", "W/K") };
            }
            return new ContactField[0];
        }

        public static string Formula(string name)
        {
            return name == Lead ? "G = 개수 × 전도도 × 단면적 ÷ 길이" : name == Ball ? "G = 개수 × 전도도 × π × 반지름² ÷ 실장깊이" :
                   name == Pad ? "NX의 Perfect Contact로 잇습니다. 접촉저항이 없습니다.\nThermal pad의 저항은 패드 FEM의 재료로 계산됩니다." :
                   name == Unmodelled ? "G = 전도도 × 가로 × 세로 ÷ 두께\nPad에 FEM이 없는 곳에 씁니다. FEM이 있으면 Perfect contact를 쓰세요." : name == Direct ? "G = 입력한 값" : "";
        }

        double? Get(string key)
        {
            double value;
            return Values.TryGetValue(key, out value) ? value : (double?)null;
        }

        public string Problem()
        {
            var fields = Fields(Name);
            if (!Names.Contains(Name))
                return "접촉 종류를 고르세요.";
            foreach (ContactField f in fields)
            {
                double? value = Get(f.Key);
                if (value == null && f.Blank == "")
                    return f.Label + " 값을 입력하세요.";
                if (value != null && (!(value > 0) || Double.IsInfinity(value.Value)))
                    return f.Label + "에는 0보다 큰 숫자를 입력하세요.";
                if (value != null && f.Key == "count" && value != Math.Floor(value.Value))
                    return f.Label + "에는 정수를 입력하세요.";
            }
            if (Name == Lead)
            {
                bool sides = Get("width") != null || Get("height") != null;
                if (sides && Get("area") != null)
                    return "Lead 단면은 가로와 세로, 또는 단면적 중 한 가지로만 입력하세요.";
                if (Get("area") == null && (Get("width") == null || Get("height") == null))
                    return "Lead 단면의 가로와 세로를 모두 넣거나 단면적을 입력하세요.";
            }
            return "";
        }

        /// <summary>W/K of one contact.</summary>
        public double Conductance()
        {
            switch (Name)
            {
                case Lead: return Values["count"] * Values["k"] * (Get("area") ?? Values["width"] * Values["height"]) / Values["length"];
                case Ball: return Values["count"] * Values["k"] * Math.PI * Values["radius"] * Values["radius"] / (Get("depth") ?? Values["radius"]);
                case Pad: return Double.PositiveInfinity;
                case Unmodelled: return Values["k"] * Values["width"] * Values["height"] / Values["thickness"];
                default: return Values["total"];
            }
        }

        /// <summary>The value as the lists show it.</summary>
        public string Shown { get { return Perfect ? "Perfect Contact" : Text(Conductance()); } }

        public string About
        {
            get { return Perfect ? "접촉저항 없음" : String.Join(", ", Fields(Name).Where(f => Get(f.Key) != null).Select(f => f.Label + " " + Text(Get(f.Key)) + " " + f.Unit)); }
        }

        public static string Text(double? value) { return value == null ? "" : value.Value.ToString("G6", CultureInfo.InvariantCulture); }
    }

    public partial class Engine
    {
        /// <summary>What this NX calls its Perfect Contact type, once a SIM has shown it.</summary>
        static string PerfectName { get { return Path.Combine(Home, "perfect_contact.txt"); } }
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
            string master = MasterOf(folder, model.Afm);
            string sim = Directory.GetFiles(folder, stem + "_sim*.sim").OrderByDescending(File.GetLastWriteTimeUtc).FirstOrDefault();
            if (sim == null)
                throw new Exception("결과 폴더에 SIM이 없습니다. 열 커플링을 켜고 다시 실행하세요.");
            // The list on disk gets the new values, so its own objects are used.
            var jobs = new Dictionary<Coupling, ContactType>();
            foreach (var pair in wanted)
            {
                Coupling own = model.Couplings.FirstOrDefault(c => c.Pair == pair.Key.Pair && c.Contact);
                if (own == null)
                    throw new Exception("접촉 정보를 찾지 못했습니다. " + pair.Key.Name);
                jobs[own] = pair.Value;
            }
            NewRun();
            string scripts = At("contact"), journal = At("Contact.py"), backup = At("before.sim");
            Directory.CreateDirectory(scripts);
            foreach (string name in ContactFiles)
                File.WriteAllBytes(Path.Combine(scripts, name), Resource(name));
            var json = new JavaScriptSerializer { MaxJsonLength = Int32.MaxValue };
            File.WriteAllText(At("contact.json"), json.Serialize(new { master, afm, sim, perfect = File.Exists(PerfectName) ? File.ReadAllText(PerfectName, Utf) : "", contacts = jobs.Select(j => new {
                name = j.Key.Name, groups = j.Key.Groups, perfect = j.Value != null && j.Value.Perfect,
                value = j.Value == null ? (double?)null : j.Value.Perfect ? 0 : j.Value.Conductance(),
                text = j.Value == null ? "" : j.Value.Name + ", " + j.Value.About + (j.Key.Near ? ", 마주 보는 넓이 " : ", 맞닿은 넓이 ") + ContactType.Text(j.Key.Area) + " mm²" }).ToList() }), Utf);
            File.WriteAllText(journal, Encoding.UTF8.GetString(Resource("Contact.py")).Replace("__WORK__", json.Serialize(WorkDir)), Utf);
            File.Copy(sim, backup);
            string[] refused = { };
            try
            {
                CheckStop();
                RunSimJournal("contact", "접촉 반영", journal, sim, runner);
                // Contacts for which this NX did not take the Perfect Contact type. They are as they were.
                refused = File.Exists(At("contact.refused")) ? File.ReadAllLines(At("contact.refused"), Utf) : refused;
                if (File.Exists(At("contact.perfect")))
                    File.Copy(At("contact.perfect"), PerfectName, true);
                foreach (var job in jobs.Where(j => !refused.Contains(j.Key.Name)))
                    job.Key.Assign(job.Value);
                File.WriteAllLines(Path.Combine(folder, AfmModel.FolderName, model.Afm + ".couplings"), model.Couplings.Select(c => c.Line), Utf);
            }
            catch
            {
                if (!File.Exists(sim) || !SameContent(backup, sim))
                    File.Copy(backup, sim, true);
                throw;
            }
            finally
            {
                if (File.Exists(At("contact_report.txt")))
                    File.Copy(At("contact_report.txt"), Path.Combine(folder, "contact_report.txt"), true);
            }
            int left = model.Couplings.Count(c => c.Open);
            return Path.GetFileName(sim) + "에 접촉 " + jobs.Count(j => j.Value != null && !refused.Contains(j.Key.Name)) + "개 반영" + (left == 0 ? "" : ", 종류 미지정 " + left + "개") +
                   (refused.Length == 0 ? "" : ". Perfect Contact " + refused.Length + "개는 만들지 못했습니다. 이 NX에서 쓰는 이름을 찾지 못했습니다. SIM에 Perfect Contact를 손으로 하나 만들고 저장한 뒤 다시 누르면 이름을 읽어 씁니다.");
        }
    }
}
