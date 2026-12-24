using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Threading;
using System.Windows.Forms;

namespace AssyIdealizer
{
    /// <summary>Left: the contacts without bolts, equal pairs of parts in one row. Right: the kind of the selected contacts and its values.</summary>
    class ContactWindow : Form
    {
        static readonly Color Trouble = Color.FromArgb(60, 72, 88), Muted = Color.FromArgb(94, 110, 128), Accent = Color.FromArgb(0, 122, 112);
        readonly string folder;
        readonly Settings settings;
        readonly ListView list;
        readonly ComboBox kind;
        readonly Panel form;
        readonly Button assign, clear, apply, stop;
        readonly Label result, status;
        readonly Dictionary<string, TextBox> boxes = new Dictionary<string, TextBox>();
        /// <summary>By pair of parts. Null: the user wants no coupling. Missing: whatever the SIM has. Pairs of other assemblies are kept.</summary>
        readonly Dictionary<string, ContactType> chosen;
        Engine engine;
        bool running;
        /// <summary>The SIM has changed.</summary>
        public bool Applied { get; private set; }

        public ContactWindow(AfmModel model, Settings settings)
        {
            folder = model.Folder;
            this.settings = settings;
            chosen = new Dictionary<string, ContactType>(settings.Contacts, StringComparer.OrdinalIgnoreCase);
            Text = "접촉 종류 지정";
            Font = new Font("Malgun Gothic", 9f);
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            ClientSize = new Size(1080, 540);
            MinimumSize = new Size(980, 560);
            StartPosition = FormStartPosition.CenterParent;
            BackColor = Color.White;
            const AnchorStyles Left = AnchorStyles.Left, Top = AnchorStyles.Top, Right = AnchorStyles.Right, Bottom = AnchorStyles.Bottom;

            Add(this, new Label { Text = "1. 접촉 선택 (Ctrl, Shift로 여러 개 선택)", Bounds = new Rectangle(16, 14, 600, 20) });
            list = Add(this, new ListView { Bounds = new Rectangle(16, 38, 620, 420), Anchor = Left | Top | Right | Bottom, View = View.Details,
                                            FullRowSelect = true, HideSelection = false, ShowItemToolTips = true });
            foreach (var column in new[] { Tuple.Create("맞닿은 부품", 236), Tuple.Create("넓이 mm²", 82), Tuple.Create("종류", 106), Tuple.Create("1곳당 W/K", 88), Tuple.Create("상태", 86) })
                list.Columns.Add(column.Item1, column.Item2);

            Add(this, new Label { Text = "2. 종류와 값", Bounds = new Rectangle(656, 14, 400, 20), Anchor = Top | Right });
            kind = Add(this, new ComboBox { Bounds = new Rectangle(656, 38, 408, 26), Anchor = Top | Right, DropDownStyle = ComboBoxStyle.DropDownList });
            kind.Items.AddRange(ContactType.Names);
            form = Add(this, new Panel { Bounds = new Rectangle(656, 72, 408, 204), Anchor = Top | Right });
            result = Add(this, new Label { Bounds = new Rectangle(656, 284, 408, 92), Anchor = Top | Right, ForeColor = Muted, UseMnemonic = false });
            assign = AddButton("선택한 접촉에 지정", new Rectangle(656, 384, 200, 34), Top | Right, Assign);
            clear = AddButton("지정 해제", new Rectangle(864, 384, 100, 34), Top | Right, () => SetSelected(null));

            status = Add(this, new Label { Bounds = new Rectangle(16, 468, 760, 60), Anchor = Left | Right | Bottom, AutoEllipsis = true, UseMnemonic = false,
                                           Text = "종류를 정하지 않은 접촉은 SIM에 커플링을 만들지 않습니다. 열이 전달되지 않는 것으로 풀립니다." });
            apply = AddButton("3. SIM에 반영", new Rectangle(784, 472, 180, 40), Right | Bottom, Apply);
            apply.BackColor = Accent;
            apply.ForeColor = Color.White;
            apply.FlatStyle = FlatStyle.Flat;
            stop = AddButton("중지", new Rectangle(972, 472, 92, 40), Right | Bottom, () => { engine.Stop(); stop.Enabled = false; });
            stop.Enabled = false;

            kind.SelectedIndexChanged += (o, e) => ShowForm(null);
            list.SelectedIndexChanged += (o, e) => ShowSelected();
            FormClosing += CloseSafely;
            kind.SelectedIndex = 0;
            Fill(model);
        }

        void Fill(AfmModel model)
        {
            list.Items.Clear();
            foreach (var pack in model.Couplings.Where(c => c.Contact).GroupBy(c => c.PartPair, StringComparer.OrdinalIgnoreCase))
            {
                var contacts = pack.ToList();
                list.Items.Add(new ListViewItem(new[] { contacts[0].Primary + " ↔ " + contacts[0].Secondary + (contacts.Count == 1 ? "" : "  x" + contacts.Count),
                                                        Range(contacts.Select(c => c.Area), "0.#"), "", "", "" }) { Tag = contacts });
            }
            ShowRows();
        }

        static string Range(IEnumerable<double> values, string format)
        {
            string a = values.Min().ToString(format, CultureInfo.InvariantCulture), b = values.Max().ToString(format, CultureInfo.InvariantCulture);
            return a == b ? a : a + " ~ " + b;
        }

        static T Add<T>(Control parent, T control) where T : Control
        {
            parent.Controls.Add(control);
            return control;
        }

        Button AddButton(string text, Rectangle bounds, AnchorStyles anchor, Action click)
        {
            var button = Add(this, new Button { Text = text, Bounds = bounds, Anchor = anchor });
            button.Click += (o, e) => click();
            return button;
        }

        /// <summary>The inputs of the chosen kind, with the given values or the defaults.</summary>
        void ShowForm(ContactType type)
        {
            // Bounds are in the scaled size of the window, unlike those of the constructor.
            float scale = form.Width / 408f;
            form.SuspendLayout();
            foreach (Control old in form.Controls.Cast<Control>().ToList())
                old.Dispose();
            boxes.Clear();
            int y = 0;
            foreach (ContactField f in ContactType.Fields(kind.Text))
            {
                double value;
                string text = type == null ? Show(f.Default) : type.Values.TryGetValue(f.Key, out value) ? Show(value) : "";
                Add(form, new Label { Text = f.Label, Bounds = Scaled(0, y + 4, 116, 22, scale) });
                boxes[f.Key] = Add(form, new TextBox { Text = text, Bounds = Scaled(118, y, 84, 24, scale) });
                boxes[f.Key].TextChanged += (o, e) => ShowResult();
                Add(form, new Label { Text = f.Unit + (f.Blank == "" ? "" : "  (" + f.Blank + ")"), Bounds = Scaled(208, y + 4, 200, 22, scale), ForeColor = Muted });
                y += 33;
            }
            form.ResumeLayout();
            ShowResult();
        }

        static Rectangle Scaled(int x, int y, int width, int height, float scale)
        {
            return new Rectangle((int)(x * scale), (int)(y * scale), (int)(width * scale), (int)(height * scale));
        }

        static string Show(double? value) { return value == null ? "" : value.Value.ToString("R", CultureInfo.InvariantCulture); }

        ContactType Entered()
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
            var areas = list.SelectedItems.Cast<ListViewItem>().SelectMany(Contacts).Select(c => c.Area).ToList();
            if (problem != "")
                text += "\n" + problem;
            else if (!type.Perfect && (type.Name != ContactType.PadValue || areas.Count > 0))
                text += "\n접촉 1곳당 " + Range((areas.Count > 0 ? areas : new List<double> { 0 }).Select(type.Conductance), "G4") + " W/K";
            result.Text = text;
        }

        static List<Coupling> Contacts(ListViewItem item) { return (List<Coupling>)item.Tag; }

        /// <summary>False when the user has decided nothing for these parts.</summary>
        bool Decided(ListViewItem item, out ContactType type) { return chosen.TryGetValue(Contacts(item)[0].PartPair, out type); }

        /// <summary>The values of an open contact stay as they were typed, so that they can be used for the next component too.</summary>
        void ShowSelected()
        {
            ContactType type;
            if (list.SelectedItems.Count == 1 && Decided(list.SelectedItems[0], out type) && type != null && ContactType.Names.Contains(type.Name))
            {
                kind.SelectedItem = type.Name;
                ShowForm(type);
            }
            else
                ShowResult();
        }

        void Assign()
        {
            ContactType type = Entered();
            string problem = type.Problem();
            if (problem != "")
                Say(problem, true);
            else
                SetSelected(type);
        }

        void SetSelected(ContactType type)
        {
            if (list.SelectedItems.Count == 0)
            {
                Say("왼쪽 목록에서 접촉을 먼저 고르세요.", true);
                return;
            }
            foreach (ListViewItem item in list.SelectedItems)
                chosen[Contacts(item)[0].PartPair] = type;
            Say("지정했습니다. [SIM에 반영]을 누르면 SIM에 들어갑니다.", false);
            ShowRows();
            Store();
        }

        void ShowRows()
        {
            foreach (ListViewItem item in list.Items)
            {
                ContactType type;
                var contacts = Contacts(item);
                var made = contacts.Where(c => c.Made).ToList();
                bool decided = Decided(item, out type);
                string name = "미지정", value = "", state = "";
                if (type != null)
                {
                    name = type.Name;
                    value = type.Perfect ? "완전 접촉" : Range(contacts.Select(c => type.Conductance(c.Area)), "G4");
                    state = contacts.All(c => c.Has(type)) ? "반영됨" : "반영 대기";
                }
                else if (decided && made.Count > 0)
                    state = "해제 대기";
                else if (made.Count > 0)
                {
                    // Made with another PC or an older version.
                    name = made[0].Size;
                    value = made.Any(c => !Char.IsDigit(c.Value[0])) ? "완전 접촉" : Range(made.Select(c => Double.Parse(c.Value, CultureInfo.InvariantCulture)), "G4");
                    state = "반영됨";
                }
                item.SubItems[2].Text = name;
                item.SubItems[3].Text = value;
                item.SubItems[4].Text = state;
                item.ForeColor = state == "반영됨" ? Accent : state == "" ? Muted : ForeColor;
                item.ToolTipText = type == null ? "" : type.About;
            }
        }

        void Store()
        {
            try
            {
                settings.Contacts = chosen.Where(c => c.Value != null).ToDictionary(c => c.Key, c => c.Value);
                settings.Save();
            }
            catch (IOException ex) { Say("지정 내용을 저장하지 못했습니다. " + ex.Message, true); }
            catch (UnauthorizedAccessException ex) { Say("지정 내용을 저장하지 못했습니다. " + ex.Message, true); }
        }

        void Apply()
        {
            var jobs = new Dictionary<Coupling, ContactType>();
            foreach (ListViewItem item in list.Items)
            {
                ContactType type;
                if (Decided(item, out type))
                    foreach (Coupling c in Contacts(item))
                        if (type == null ? c.Made : !c.Has(type))
                            jobs[c] = type;
            }
            if (jobs.Count == 0)
            {
                Say("새로 반영할 접촉이 없습니다. 접촉을 고르고 [선택한 접촉에 지정]을 먼저 누르세요.", false);
                return;
            }
            engine = new Engine();
            engine.Update = p => Post(() => Say(p.overall + "   |   " + p.file + "   |   " + p.stage, false));
            SetRunning(true);
            Say("NX를 시작하는 중입니다.", false);
            new Thread(() => {
                string text = "", error = null;
                try { text = engine.ApplyContacts(folder, jobs, settings.Runner); }
                catch (Exception ex) { error = ex.Message; }
                Post(() => Finish(text, error));
            }) { IsBackground = true }.Start();
        }

        void Finish(string text, string error)
        {
            SetRunning(false);
            if (error == null)
            {
                Applied = true;
                Fill(AfmModel.Read(folder));
            }
            Say(error == null ? text : "SIM은 그대로입니다. " + error, error != null);
        }

        void SetRunning(bool on)
        {
            running = on;
            list.Enabled = kind.Enabled = form.Enabled = assign.Enabled = clear.Enabled = apply.Enabled = !on;
            stop.Enabled = on;
        }

        void Post(Action action)
        {
            try { BeginInvoke(action); }
            catch (InvalidOperationException) { }  // The window is already gone.
        }

        void Say(string text, bool problem)
        {
            status.Text = text;
            status.ForeColor = problem ? Trouble : ForeColor;
        }

        void CloseSafely(object sender, FormClosingEventArgs e)
        {
            if (running)
            {
                e.Cancel = true;
                Say("반영 중에는 닫을 수 없습니다. 먼저 [중지]를 누르세요.", true);
                return;
            }
        }
    }
}
