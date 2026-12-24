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
    /// <summary>Left: the contact types and their values. Right: the contacts without bolts, equal pairs of parts in one row.</summary>
    class ContactWindow : Form
    {
        static readonly Color Trouble = Color.FromArgb(60, 72, 88), Muted = Color.FromArgb(94, 110, 128), Accent = Color.FromArgb(0, 122, 112);
        readonly string folder;
        readonly Settings settings;
        readonly DataGridView grid;
        readonly ListView list;
        readonly Button assign, clear, apply, stop;
        readonly Label status;
        /// <summary>Pair of parts to the name of a type. Pairs that are not in this AFM are kept.</summary>
        readonly Dictionary<string, string> chosen;
        Engine engine;
        bool running;
        /// <summary>The SIM has changed.</summary>
        public bool Applied { get; private set; }

        public ContactWindow(AfmModel model, Settings settings)
        {
            folder = model.Folder;
            this.settings = settings;
            chosen = new Dictionary<string, string>(settings.ContactPairs, StringComparer.OrdinalIgnoreCase);
            Text = "접촉 종류 지정";
            Font = new Font("Malgun Gothic", 9f);
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            ClientSize = new Size(1080, 540);
            MinimumSize = new Size(980, 420);
            StartPosition = FormStartPosition.CenterParent;
            BackColor = Color.White;
            const AnchorStyles Left = AnchorStyles.Left, Top = AnchorStyles.Top, Right = AnchorStyles.Right, Bottom = AnchorStyles.Bottom;

            Add(new Label { Text = "1. 종류와 값 (빈 줄에 새 종류 추가)", Bounds = new Rectangle(16, 14, 460, 20) });
            grid = Add(new DataGridView { Bounds = new Rectangle(16, 38, 460, 330), Anchor = Left | Top | Bottom, RowHeadersWidth = 26,
                                          BackgroundColor = Color.White, AllowUserToResizeRows = false, MultiSelect = false,
                                          AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill, ColumnHeadersHeight = 42,
                                          ColumnHeadersHeightSizeMode = DataGridViewColumnHeadersHeightSizeMode.DisableResizing });
            foreach (string title in new[] { "종류", "k\nW/m·K", "두께 t\nmm", "h\nW/m²·K", "1곳당\nW/K" })
                grid.Columns.Add(title, title);
            grid.Columns[0].FillWeight = 150;
            foreach (ContactType t in settings.ContactTypes)
                grid.Rows.Add(t.Name, Show(t.Conductivity), Show(t.Thickness), Show(t.PerArea), Show(t.Total));
            Add(new Label { Text = "세 가지 중 하나로만 입력합니다. A는 맞닿은 넓이입니다.\n  k와 t:  G = k × A ÷ t\n  h:  G = h × A\n  1곳당 W/K:  넓이와 상관없이 그대로",
                            Bounds = new Rectangle(16, 376, 460, 82), Anchor = Left | Bottom, ForeColor = Muted });

            Add(new Label { Text = "2. 접촉 선택 후 종류 지정 (Ctrl, Shift로 여러 개 선택)", Bounds = new Rectangle(492, 14, 570, 20) });
            assign = AddButton("왼쪽에서 고른 종류 지정", new Rectangle(492, 38, 200, 32), Top | Left, Assign);
            clear = AddButton("지정 해제", new Rectangle(700, 38, 100, 32), Top | Left, () => SetSelected(""));
            list = Add(new ListView { Bounds = new Rectangle(492, 78, 572, 380), Anchor = Left | Top | Right | Bottom, View = View.Details,
                                      FullRowSelect = true, HideSelection = false, ShowItemToolTips = true });
            foreach (var column in new[] { Tuple.Create("맞닿은 부품", 206), Tuple.Create("넓이 mm²", 82), Tuple.Create("종류", 92), Tuple.Create("W/K", 82), Tuple.Create("상태", 88) })
                list.Columns.Add(column.Item1, column.Item2);
            Fill(model);

            status = Add(new Label { Bounds = new Rectangle(16, 468, 760, 60), Anchor = Left | Right | Bottom, AutoEllipsis = true, UseMnemonic = false,
                                     Text = "종류를 정하지 않은 접촉은 SIM에 커플링을 만들지 않습니다. 열이 전달되지 않는 것으로 풀립니다." });
            apply = AddButton("3. SIM에 반영", new Rectangle(784, 472, 180, 40), Right | Bottom, Apply);
            apply.BackColor = Accent;
            apply.ForeColor = Color.White;
            apply.FlatStyle = FlatStyle.Flat;
            stop = AddButton("중지", new Rectangle(972, 472, 92, 40), Right | Bottom, () => { engine.Stop(); stop.Enabled = false; });
            stop.Enabled = false;
            grid.CellValueChanged += (o, e) => ShowRows();
            FormClosing += CloseSafely;
            ShowRows();
        }

        void Fill(AfmModel model)
        {
            list.Items.Clear();
            foreach (var pack in model.Couplings.Where(c => c.Contact).GroupBy(c => c.PartPair, StringComparer.OrdinalIgnoreCase))
            {
                var contacts = pack.ToList();
                Coupling made = contacts.FirstOrDefault(c => c.Made);
                if (made != null)
                    chosen[pack.Key] = made.Size;
                double low = contacts.Min(c => c.Area), high = contacts.Max(c => c.Area);
                list.Items.Add(new ListViewItem(new[] { contacts[0].Primary + " ↔ " + contacts[0].Secondary + (contacts.Count == 1 ? "" : "  x" + contacts.Count),
                                                        Range(low, high, "0.#"), "", "", "" }) { Tag = contacts });
            }
        }

        static string Range(double low, double high, string format)
        {
            string a = low.ToString(format, CultureInfo.InvariantCulture), b = high.ToString(format, CultureInfo.InvariantCulture);
            return a == b ? a : a + " ~ " + b;
        }

        T Add<T>(T control) where T : Control
        {
            Controls.Add(control);
            return control;
        }

        Button AddButton(string text, Rectangle bounds, AnchorStyles anchor, Action click)
        {
            var button = Add(new Button { Text = text, Bounds = bounds, Anchor = anchor });
            button.Click += (o, e) => click();
            return button;
        }

        static string Show(double? value) { return value == null ? "" : value.Value.ToString("R", CultureInfo.InvariantCulture); }

        static string Cell(DataGridViewRow row, int column) { return Convert.ToString(row.Cells[column].Value).Trim(); }

        static double? Number(DataGridViewRow row, int column)
        {
            string text = Cell(row, column);
            double value;
            // Something that is not a number must not count as an empty cell.
            return text == "" ? (double?)null : Double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out value) ? value : Double.NaN;
        }

        List<ContactType> Types()
        {
            return grid.Rows.Cast<DataGridViewRow>().Where(r => !r.IsNewRow && Cell(r, 0) != "").Select(r => new ContactType {
                Name = Cell(r, 0), Conductivity = Number(r, 1), Thickness = Number(r, 2), PerArea = Number(r, 3), Total = Number(r, 4) }).ToList();
        }

        static List<Coupling> Contacts(ListViewItem item) { return (List<Coupling>)item.Tag; }

        string TypeOf(ListViewItem item)
        {
            string name;
            return chosen.TryGetValue(Contacts(item)[0].PartPair, out name) ? name : "";
        }

        void Assign()
        {
            string name = grid.CurrentRow == null || grid.CurrentRow.IsNewRow ? "" : Cell(grid.CurrentRow, 0);
            if (name == "")
                Say("왼쪽 표에서 종류를 먼저 고르세요.", true);
            else
                SetSelected(name);
        }

        void SetSelected(string type)
        {
            if (list.SelectedItems.Count == 0)
            {
                Say("오른쪽 목록에서 접촉을 먼저 고르세요.", true);
                return;
            }
            foreach (ListViewItem item in list.SelectedItems)
                chosen[Contacts(item)[0].PartPair] = type;
            ShowRows();
            Store();
        }

        void ShowRows()
        {
            var types = Types();
            foreach (ListViewItem item in list.Items)
            {
                string name = TypeOf(item);
                ContactType type = types.FirstOrDefault(t => t.Name == name);
                bool ready = type != null && type.Problem() == "";
                var contacts = Contacts(item);
                item.SubItems[2].Text = name == "" ? "미지정" : name;
                item.SubItems[3].Text = !ready ? "" : Range(contacts.Min(c => type.Conductance(c.Area)), contacts.Max(c => type.Conductance(c.Area)), "G4");
                item.SubItems[4].Text = name == "" ? (contacts.Any(c => c.Made) ? "해제 대기" : "") : type == null ? "표에 없는 종류" : !ready ? "값 필요" :
                                        contacts.All(c => c.Has(type)) ? "반영됨" : "반영 대기";
                item.ForeColor = name == "" ? Muted : item.SubItems[4].Text == "반영됨" ? Accent : ForeColor;
                item.ToolTipText = name != "" && type != null && !ready ? type.Problem() : "";
            }
        }

        void Store()
        {
            try
            {
                // A cell that is not a number is not worth keeping.
                settings.ContactTypes = Types();
                foreach (ContactType t in settings.ContactTypes)
                {
                    t.Conductivity = Kept(t.Conductivity);
                    t.Thickness = Kept(t.Thickness);
                    t.PerArea = Kept(t.PerArea);
                    t.Total = Kept(t.Total);
                }
                settings.ContactPairs = chosen.Where(c => c.Value != "").ToDictionary(c => c.Key, c => c.Value);
                settings.Save();
            }
            catch (IOException ex) { Say("지정 내용을 저장하지 못했습니다. " + ex.Message, true); }
            catch (UnauthorizedAccessException ex) { Say("지정 내용을 저장하지 못했습니다. " + ex.Message, true); }
        }

        static double? Kept(double? value) { return value != null && Double.IsNaN(value.Value) ? null : value; }

        void Apply()
        {
            grid.EndEdit();
            Store();
            var types = Types();
            string twice = types.GroupBy(t => t.Name).Where(g => g.Count() > 1).Select(g => g.Key).FirstOrDefault();
            if (twice != null)
            {
                Say("같은 이름의 종류가 두 번 있습니다. " + twice, true);
                return;
            }
            var jobs = new Dictionary<Coupling, ContactType>();
            foreach (ListViewItem item in list.Items)
            {
                string name = TypeOf(item);
                ContactType type = types.FirstOrDefault(t => t.Name == name);
                string problem = name == "" ? "" : type == null ? name + " 종류가 왼쪽 표에 없습니다." : type.Problem();
                if (problem != "")
                {
                    Say(problem, true);
                    return;
                }
                foreach (Coupling c in Contacts(item))
                    if (type == null ? c.Made : !c.Has(type))
                        jobs[c] = type;
            }
            if (jobs.Count == 0)
            {
                Say("새로 반영할 접촉이 없습니다.", false);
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
            ShowRows();
            Say(error == null ? text : "SIM은 그대로입니다. " + error, error != null);
        }

        void SetRunning(bool on)
        {
            running = on;
            grid.Enabled = assign.Enabled = clear.Enabled = apply.Enabled = !on;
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
            grid.EndEdit();
            Store();
        }
    }
}
