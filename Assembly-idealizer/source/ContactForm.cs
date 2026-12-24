using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace AssyIdealizer
{
    /// <summary>What the user has chosen for the contacts of one result.</summary>
    class ContactPlan
    {
        public readonly string Folder;
        readonly Settings settings;
        /// <summary>By pair of parts, what new results start with. Pairs of other assemblies are kept.</summary>
        readonly Dictionary<string, ContactType> usual;
        /// <summary>By number of the coupling, for this result alone. Null: the user wants no coupling. Missing: the usual one.</summary>
        readonly Dictionary<string, ContactType> own = new Dictionary<string, ContactType>();
        readonly string file;

        public ContactPlan(string folder, string afm, Settings settings)
        {
            Folder = folder;
            this.settings = settings;
            usual = new Dictionary<string, ContactType>(settings.Contacts, StringComparer.OrdinalIgnoreCase);
            file = Path.Combine(folder, AfmModel.FolderName, afm + ".kinds");
            try
            {
                if (File.Exists(file))
                    own = new JavaScriptSerializer().Deserialize<Dictionary<string, ContactType>>(File.ReadAllText(file)) ?? own;
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            catch (ArgumentException) { }
            catch (InvalidOperationException) { }
            foreach (string bad in own.Where(c => c.Value != null && c.Value.Problem() != "").Select(c => c.Key).ToList())
                own.Remove(bad);
        }

        static readonly Regex PadName = new Regex(@"THERMAL[ _-]?PAD|GAP[ _-]?PAD|(?<![A-Z])PAD(?![A-Z])", RegexOptions.IgnoreCase);

        /// <summary>
        /// False when nothing is decided for these parts. A part that is called a pad gets the kind of a thermal pad by itself, because
        /// that one needs no values. All other kinds do, and those are never guessed.
        /// </summary>
        public bool Decided(Coupling contact, out ContactType type)
        {
            if (own.TryGetValue(contact.Pair, out type) || usual.TryGetValue(contact.PartPair, out type))
                return true;
            if (contact.Size != ContactType.Pad && !(contact.Open && (PadName.IsMatch(contact.Primary) || PadName.IsMatch(contact.Secondary))))
                return false;
            type = new ContactType { Name = ContactType.Pad };
            return true;
        }

        /// <summary>Returns the problem if the choice could not be stored for the next run. It holds for this one.</summary>
        public string Set(IEnumerable<Coupling> contacts, ContactType type, IEnumerable<Coupling> all)
        {
            // Only these couplings change. The others between the same parts keep what they have.
            foreach (Coupling c in all.Where(c => c.Contact))
            {
                ContactType now;
                if (!own.ContainsKey(c.Pair) && Decided(c, out now))
                    own[c.Pair] = now;
            }
            foreach (Coupling c in contacts)
                own[c.Pair] = type;
            // The next run starts with this where all couplings of two parts are alike.
            foreach (var pack in contacts.GroupBy(c => c.PartPair, StringComparer.OrdinalIgnoreCase))
                if (all.Where(c => c.Contact && String.Equals(c.PartPair, pack.Key, StringComparison.OrdinalIgnoreCase)).All(c => own.ContainsKey(c.Pair) && Same(own[c.Pair], type)))
                    usual[pack.Key] = type;
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(file));
                File.WriteAllText(file, new JavaScriptSerializer().Serialize(own));
                settings.Contacts = usual.Where(c => c.Value != null).ToDictionary(c => c.Key, c => c.Value);
                settings.Save();
                return "";
            }
            catch (IOException ex) { return "지정 내용을 저장하지 못했습니다. " + ex.Message; }
            catch (UnauthorizedAccessException ex) { return "지정 내용을 저장하지 못했습니다. " + ex.Message; }
        }

        static bool Same(ContactType a, ContactType b)
        {
            return a == b || (a != null && b != null && a.Name == b.Name && a.Values.Count == b.Values.Count && a.Values.All(v => b.Values.ContainsKey(v.Key) && b.Values[v.Key] == v.Value));
        }

        /// <summary>The contacts whose coupling in the SIM is not yet what the user has chosen.</summary>
        public Dictionary<Coupling, ContactType> Jobs(IEnumerable<Coupling> couplings)
        {
            var jobs = new Dictionary<Coupling, ContactType>();
            ContactType type;
            foreach (Coupling c in couplings.Where(c => c.Contact))
                if (Decided(c, out type) && (type == null ? c.Made : !c.Has(type)))
                    jobs[c] = type;
            return jobs;
        }

        /// <summary>Changes the SIM in the background. Both callbacks come from that thread, the second one with the result or the error.</summary>
        public Engine Apply(Dictionary<Coupling, ContactType> jobs, Action<Progress> update, Action<string, string> done)
        {
            var engine = new Engine { Update = update };
            new Thread(() => {
                string text = "", error = null;
                try { text = engine.ApplyContacts(Folder, jobs, settings.Runner); }
                catch (Exception ex) { error = "SIM은 그대로입니다. " + ex.Message; }
                done(text, error);
            }) { IsBackground = true }.Start();
            return engine;
        }
    }

    /// <summary>The kind of a contact, its values and the conductance they give.</summary>
    class ContactForm : Panel
    {
        const int Row = 28;
        static readonly Color Muted = Color.FromArgb(94, 110, 128);
        readonly int width;
        readonly ComboBox kind;
        readonly Panel form;
        readonly Label result;
        readonly Dictionary<string, TextBox> boxes = new Dictionary<string, TextBox>();
        List<double> areas = new List<double>();
        bool filling;
        /// <summary>The user has changed something since the last Fill.</summary>
        public bool Touched { get; private set; }

        public ContactForm(Rectangle bounds)
        {
            Bounds = bounds;
            width = bounds.Width;
            int rows = ContactType.Names.Max(n => ContactType.Fields(n).Length) * Row;
            Controls.Add(kind = new ComboBox { Bounds = new Rectangle(0, 0, width, 26), DropDownStyle = ComboBoxStyle.DropDownList });
            Controls.Add(form = new Panel { Bounds = new Rectangle(0, 32, width, rows) });
            Controls.Add(result = new Label { Bounds = new Rectangle(0, 34 + rows, width, bounds.Height - 34 - rows), ForeColor = Muted, UseMnemonic = false });
            kind.Items.AddRange(ContactType.Names);
            kind.SelectedIndexChanged += (o, e) => { if (!filling) { Touched = true; ShowFields(null); } };
            Fill(new ContactType { Name = ContactType.Names[0] }, true);
        }

        /// <summary>The areas (mm2) of the contacts that the values are meant for.</summary>
        public void SetAreas(IEnumerable<double> values)
        {
            areas = values.ToList();
            ShowResult();
        }

        /// <summary>Null leaves everything as it was typed, so that it can be used for the next component too.</summary>
        public void Fill(ContactType type, bool defaults = false)
        {
            if (type != null && ContactType.Names.Contains(type.Name))
            {
                filling = true;
                kind.SelectedItem = type.Name;
                filling = false;
                ShowFields(defaults ? null : type);
            }
            Touched = false;
        }

        /// <summary>The inputs of the chosen kind, with the given values or the defaults.</summary>
        void ShowFields(ContactType type)
        {
            // Bounds are in the scaled size of the window, unlike those of the constructor.
            float scale = form.Width / (float)width;
            form.SuspendLayout();
            foreach (Control old in form.Controls.Cast<Control>().ToList())
                old.Dispose();
            boxes.Clear();
            int y = 0;
            foreach (ContactField f in ContactType.Fields(kind.Text))
            {
                double value;
                string text = type == null ? Show(f.Default) : type.Values.TryGetValue(f.Key, out value) ? Show(value) : "";
                form.Controls.Add(new Label { Text = f.Label, Bounds = Scaled(0, y + 4, 106, 20, scale) });
                form.Controls.Add(boxes[f.Key] = new TextBox { Text = text, Bounds = Scaled(108, y, 64, 24, scale) });
                boxes[f.Key].TextChanged += (o, e) => { Touched = true; ShowResult(); };
                form.Controls.Add(new Label { Text = f.Unit + (f.Blank == "" ? "" : "  (" + f.Blank + ")"), Bounds = Scaled(176, y + 4, width - 176, 20, scale), ForeColor = Muted });
                y += Row;
            }
            form.ResumeLayout();
            ShowResult();
        }

        static Rectangle Scaled(int x, int y, int width, int height, float scale)
        {
            return new Rectangle((int)(x * scale), (int)(y * scale), (int)(width * scale), (int)(height * scale));
        }

        static string Show(double? value) { return value == null ? "" : value.Value.ToString("R", CultureInfo.InvariantCulture); }

        public ContactType Entered()
        {
            var type = new ContactType { Name = kind.Text };
            foreach (var box in boxes)
            {
                string text = box.Value.Text.Trim();
                double value;
                // Something that is not a number must not count as an empty field.
                if (text != "")
                    type.Values[box.Key] = Double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out value) ? value : Double.NaN;
            }
            return type;
        }

        void ShowResult()
        {
            ContactType type = Entered();
            double k;
            string text = ContactType.Formula(kind.Text);
            if (type.Values.TryGetValue("k", out k) && k > 0)
                text += "\n전도도 " + ContactType.Text(k) + " W/mm·K = " + ContactType.Text(k * 1000) + " W/m·K";
            string problem = type.Problem();
            if (problem != "")
                text += "\n" + problem;
            else if (!type.Perfect && (type.Name != ContactType.PadValue || areas.Count > 0))
                text += "\n접촉 1곳당 " + Range((areas.Count > 0 ? areas : new List<double> { 0 }).Select(type.Conductance), "G4") + " W/K";
            result.Text = text;
        }

        public static string Range(IEnumerable<double> values, string format)
        {
            string a = values.Min().ToString(format, CultureInfo.InvariantCulture), b = values.Max().ToString(format, CultureInfo.InvariantCulture);
            return a == b ? a : a + " ~ " + b;
        }
    }
}
