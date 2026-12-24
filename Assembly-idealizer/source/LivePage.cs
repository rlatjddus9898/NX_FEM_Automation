using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace AssyIdealizer
{
    /// <summary>
    /// The 3D page of a run. Every FEM appears as soon as NX has made it, then the contacts of the couplings.
    /// When the AFM is ready the main window puts the AFM page in its place.
    /// </summary>
    class LivePage : UserControl
    {
        const string All = "전체 조립품";
        static readonly Color Muted = Color.FromArgb(94, 110, 128), Trouble = Color.FromArgb(60, 72, 88), Good = Color.FromArgb(0, 122, 112);
        static readonly double[] Origin = { 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0 };
        /// <summary>Keeps the parts pale while no contact is ready.</summary>
        static readonly Place Nothing = new Place();
        readonly AfmModel model = new AfmModel();
        readonly AfmView view;
        public readonly ViewTools Tools;
        readonly ListView list, joints;
        readonly StepBars bars;
        readonly TabControl tabs;
        readonly Dictionary<string, Place> patches = new Dictionary<string, Place>();
        readonly TextBox times;
        /// <summary>Set by the main window.</summary>
        internal RunTimes Times;
        readonly Label now, detail, steps, status;
        readonly Dictionary<string, ListViewItem> rows = new Dictionary<string, ListViewItem>(StringComparer.OrdinalIgnoreCase);
        readonly HashSet<string> made = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        readonly StageClock clock = new StageClock();
        readonly DateTime?[] begun = new DateTime?[StepBars.CouplingSteps.Length];
        /// <summary>Bolts and contacts were found beside the steps before.</summary>
        bool scanned;
        int couplingStep = -1;
        /// <summary>Without placements the FEMs are shown one at a time.</summary>
        bool placed;
        bool finished, idealized, checking;
        readonly HashSet<string> skipped = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        readonly Button skip;
        /// <summary>Set by the main window.</summary>
        public Func<string, bool> CanSkip;
        public Action<string> Skip;

        public LivePage(Settings settings)
        {
            Font = new Font("Malgun Gothic", 9f);
            Size = new Size(1180, 740);
            BackColor = Color.White;
            const AnchorStyles Left = AnchorStyles.Left, Top = AnchorStyles.Top, Right = AnchorStyles.Right, Bottom = AnchorStyles.Bottom;

            now = Add(new Label { Bounds = new Rectangle(16, 8, 1148, 28), Anchor = Left | Top | Right, AutoEllipsis = true, UseMnemonic = false,
                                  TextAlign = ContentAlignment.MiddleLeft, Font = new Font(Font.FontFamily, 12f, FontStyle.Bold), Text = "NX를 시작하는 중입니다." });
            detail = Add(new Label { Bounds = new Rectangle(16, 36, 1148, 22), Anchor = Left | Top | Right, AutoEllipsis = true, UseMnemonic = false,
                                     TextAlign = ContentAlignment.MiddleLeft, ForeColor = Muted });
            bars = Add(new StepBars { Bounds = new Rectangle(16, 62, 1148, 36), Anchor = Left | Top | Right });
            bars.Begin(settings);
            tabs = Add(new TabControl { Bounds = new Rectangle(16, 110, 440, 592), Anchor = Left | Top | Bottom, ShowToolTips = true });
            tabs.TabPages.Add("부품");
            tabs.TabPages.Add("열 커플링");
            tabs.TabPages[0].ToolTipText = "부품을 고르면 그 부품만 봅니다. 체크를 끄면 숨깁니다.";
            tabs.TabPages[1].ToolTipText = "커플링을 고르면 그 접촉면만 표시합니다. 빨강이 Primary, 파랑이 Secondary입니다.";
            list = AddList(0, Tuple.Create("부품", 220), Tuple.Create("상태", 190));
            list.CheckBoxes = true;
            skip = new Button { Text = "선택한 부품 건너뛰기", Dock = DockStyle.Bottom, Height = 32, Enabled = false };
            skip.Click += (o, e) => { if (Skippable) Skip(Chosen); };
            tabs.TabPages[0].Controls.Add(skip);
            var menu = new ContextMenuStrip();
            menu.Items.Add("건너뛰기", null, (o, e) => skip.PerformClick());
            menu.Opening += (o, e) => e.Cancel = !Skippable;
            list.ContextMenuStrip = menu;
            list.Items.Add(new ListViewItem(new[] { All, "" }) { Checked = true });
            list.ItemChecked += (o, e) => {
                if (checking)
                    return;
                if (e.Item == list.Items[0])
                {
                    checking = true;
                    foreach (ListViewItem row in rows.Values)
                        row.Checked = e.Item.Checked;
                    checking = false;
                }
                ShowPlaces();
            };
            joints = AddList(1, Tuple.Create("번호", 54), Tuple.Create("부품 사이", 200), Tuple.Create("종류", 62), Tuple.Create("상태", 96));
            steps = new Label { Dock = DockStyle.Top, Height = 160, Padding = new Padding(6, 8, 6, 4), UseMnemonic = false, BackColor = Color.White };
            tabs.TabPages[1].Controls.Add(steps);
            tabs.TabPages.Add("소요 시간");
            times = new TextBox { Dock = DockStyle.Fill, Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical, BorderStyle = BorderStyle.None, BackColor = Color.White };
            tabs.TabPages[2].Padding = new Padding(8);
            tabs.TabPages[2].Controls.Add(times);
            view = Add(new AfmView(model) { Bounds = new Rectangle(468, 148, 696, 554), Anchor = Left | Top | Right | Bottom });
            Tools = Add(new ViewTools(view) { Location = new Point(468, 110) });
            status = Add(new Label { Bounds = new Rectangle(16, 706, 1148, 26), Anchor = Left | Right | Bottom, AutoEllipsis = true, UseMnemonic = false,
                                     TextAlign = ContentAlignment.MiddleLeft, ForeColor = Muted });

            joints.SelectedIndexChanged += (o, e) => ShowPlaces();
            tabs.SelectedIndexChanged += (o, e) => { ShowPlaces(); ShowTimes(); };
            list.SelectedIndexChanged += (o, e) => {
                if (list.SelectedItems.Count == 0)
                    return;
                ShowPlaces();
                view.Fit();
            };
            view.Picked += Pick;
            ShowSteps();
            ShowPlaces();
            Titles();
        }

        ListView AddList(int page, params Tuple<string, int>[] columns)
        {
            var added = new ListView { Dock = DockStyle.Fill, View = View.Details, FullRowSelect = true, HideSelection = false, MultiSelect = false,
                                       ShowItemToolTips = true, HeaderStyle = ColumnHeaderStyle.Nonclickable };
            foreach (var column in columns)
                added.Columns.Add(column.Item1, column.Item2);
            tabs.TabPages[page].Controls.Add(added);
            return added;
        }

        T Add<T>(T control) where T : Control
        {
            Controls.Add(control);
            return control;
        }

        ListViewItem Row(string part)
        {
            ListViewItem row;
            if (!rows.TryGetValue(part, out row))
            {
                int count = model.Places.Count(p => Same(p, part));
                row = new ListViewItem(new[] { Path.GetFileNameWithoutExtension(part) + (count > 1 ? "  x" + count : ""), "대기" }) { Tag = part, ForeColor = Muted, Checked = list.Items[0].Checked };
                rows[part] = row;
                list.Items.Add(row);
            }
            return row;
        }

        /// <summary>A part that waits, is in work or has a FEM. Not one that is left out anyway.</summary>
        bool Skippable
        {
            get
            {
                string part = Chosen;
                return part != null && !finished && !skipped.Contains(part) && rows[part].SubItems[1].Text != "제외" && CanSkip != null && CanSkip(part);
            }
        }

        public void TakeOut(string part)
        {
            State(part, "건너뜀", Muted);
            skipped.Add(part);
            made.Remove(part);
            ListViewItem row = Row(part);
            row.Selected = false;
            row.Checked = false;
            ShowPlaces();
            Titles();
        }

        void State(string part, string text, Color color)
        {
            if (skipped.Contains(part))
                return;
            ListViewItem row = Row(part);
            row.SubItems[1].Text = row.ToolTipText = text;
            row.ForeColor = color;
        }

        public void Receive(LiveEvent e)
        {
            if (e.Kind == "places")
            {
                model.Places.AddRange(e.Places);
                placed = e.Places.Any(p => p.Matrix != null);
                foreach (Place place in e.Places.Where(p => p.Matrix != null || p.State == "배치 모름"))
                    Row(place.Part);
            }
            if (e.Kind == "afm" && e.Places.Any(p => p.Shape != null))
            {
                // Same parts, but as NX has put them into the AFM.
                model.Places.Clear();
                model.Places.AddRange(e.Places.Where(p => p.Shape != null));
                if (!placed && list.SelectedItems.Count > 0)
                    list.SelectedItems[0].Selected = false;
                placed = true;
            }
            if (e.Kind == "part")
            {
                idealized = true;
                // An assembly without solids of its own gets no FEM.
                if (e.Problem || e.Text != "하위 부품만 처리")
                    State(e.Part, e.Text, e.Problem ? Trouble : Muted);
            }
            if (e.Kind == "note")
            {
                if (e.Part != "")
                    Row(e.Part).ToolTipText = e.Text;
                Say(e.Text, true);
            }
            if (e.Kind == "fem")
            {
                State(e.Part, e.Text, Good);
                if (e.Shape != null && !skipped.Contains(e.Part))
                    Mesh(e.Part, e.Shape);
            }
            if (e.Kind == "coupling")
                Joint(e.Coupling, e.Shape);
            ShowPlaces();
            if (e.Kind == "afm" || e.Kind == "fem")
                view.FitUntouched();
            Titles();
        }

        void Mesh(string part, Shape shape)
        {
            made.Add(part);
            var places = model.Places.Where(p => p.Matrix != null && Same(p, part)).ToList();
            if (places.Count == 0)
            {
                // The part can still be looked at alone.
                var alone = new Place { Id = model.Places.Count + 1, Name = part, Part = part, Fem = "", State = "", Matrix = Origin };
                model.Places.Add(alone);
                places.Add(alone);
                if (!placed)
                    Row(part).Selected = true;
            }
            foreach (Place place in places)
                place.Take(shape);
        }

        void Joint(Coupling c, Shape shape)
        {
            ListViewItem row = joints.Items.Cast<ListViewItem>().FirstOrDefault(i => ((Coupling)i.Tag).Pair == c.Pair);
            if (row == null)
                row = joints.Items.Add(new ListViewItem(new[] { c.Pair, c.Primary + " ↔ " + c.Secondary, c.KindText, "" }));
            row.Tag = c;
            row.SubItems[1].Text = c.Primary + " ↔ " + c.Secondary;
            row.SubItems[3].Text = c.Shown;
            row.ToolTipText = c.About;
            row.ForeColor = c.Made ? Good : c.Open || c.State.EndsWith("중") ? Color.Black : Muted;
            if (c.State.EndsWith("중") && joints.SelectedItems.Count == 0)
                row.EnsureVisible();
            if (shape != null && shape.Triangles > 0 && !patches.ContainsKey(c.Pair))
            {
                // The elements were read in AFM coordinates.
                var place = new Place { Id = 0, Name = c.Name, Part = "", Fem = "", State = "커플링", Coupling = c, Matrix = Origin };
                place.Take(shape);
                patches[c.Pair] = place;
                model.Places.Add(place);
            }
        }

        bool Joints { get { return tabs.SelectedIndex == 1; } }

        static bool Same(Place place, string part) { return place.Part.Equals(part, StringComparison.OrdinalIgnoreCase); }

        string Chosen { get { return Joints || list.SelectedItems.Count == 0 ? null : (string)list.SelectedItems[0].Tag; } }

        void ShowPlaces()
        {
            string part = Chosen;
            Place first = part == null ? null : model.Places.FirstOrDefault(p => p.Shape != null && Same(p, part));
            string chosen = joints.SelectedItems.Count == 0 ? null : ((Coupling)joints.SelectedItems[0].Tag).Pair;
            var hidden = new HashSet<string>(rows.Where(r => !r.Value.Checked).Select(r => r.Key), StringComparer.OrdinalIgnoreCase);
            view.Selected.Clear();
            if (Joints)
                view.Selected.Add(Nothing);
            foreach (Place place in model.Places)
                if (place.Coupling == null)
                    place.Visible = part == null ? !hidden.Contains(place.Part) : place == first; // Equal parts look the same.
                else
                {
                    place.Visible = Joints && (chosen == null || place.Coupling.Pair == chosen);
                    view.Selected.Add(place);
                }
            view.Invalidate();
            skip.Enabled = Skippable;
        }

        void Pick(Place place)
        {
            if (Joints)
            {
                ListViewItem joint = place == null || place.Coupling == null ? null : joints.Items.Cast<ListViewItem>().First(i => ((Coupling)i.Tag).Pair == place.Coupling.Pair);
                joints.SelectedItems.Clear();
                if (joint == null)
                    return;
                joint.Selected = true;
                joint.EnsureVisible();
                return;
            }
            ListViewItem row = place == null ? list.Items[0] : Row(place.Part);
            row.Selected = true;
            row.EnsureVisible();
        }

        void Titles()
        {
            int waiting = rows.Values.Count(r => r.SubItems[1].Text != "제외" && r.SubItems[1].Text != "건너뜀" && !(idealized && r.SubItems[1].Text == "대기"));
            tabs.TabPages[0].Text = "부품" + (waiting == 0 ? "" : "  FEM " + made.Count + " / " + waiting);
            if (joints.Items.Count > 0)
                tabs.TabPages[1].Text = "열 커플링 " + joints.Items.Cast<ListViewItem>().Count(i => ((Coupling)i.Tag).Drawn) + " / " + joints.Items.Count;
        }

        /// <summary>The list of the couplings is only known after the scan, so the steps are shown from the start.</summary>
        void ShowSteps()
        {
            DateTime time = DateTime.UtcNow;
            string text = "";
            for (int i = 0; i < begun.Length; i++)
            {
                // A short step may pass unseen between two reports.
                bool done = i < couplingStep || (finished && begun[i] != null);
                DateTime end = done ? begun.Skip(i + 1).FirstOrDefault(b => b != null) ?? time : time;
                bool early = scanned && begun[i] == null && (i == 1 || i == 2);
                text += (done || early ? "✓  " : i == couplingStep ? "▶  " : "○  ") + (i + 1) + ". " + StepBars.CouplingSteps[i] +
                        (early ? "   미리 끝냄" : begun[i] == null ? "" : "   " + StageClock.Text(end - begun[i].Value)) + "\n";
            }
            text += "\n" + Coupling.NameRule;
            if (steps.Text != text)
                steps.Text = text;
        }

        void ShowTimes()
        {
            string text = Times == null ? "" : Times.ToString().Replace("\n", "\r\n");
            // Only while it is looked at, or a scrolled list would jump.
            if ((tabs.SelectedIndex == 2 || finished) && times.Text != text)
                times.Text = text;
        }

        public void ShowProgress(Progress p)
        {
            if (finished)
                return;
            ShowTimes();
            bars.ShowProgress(p);
            if (skip.Enabled != Skippable)
                skip.Enabled = !skip.Enabled;
            bool coupling = StepBars.StepOf(p.overall) == 3;
            if (scanned != p.Scanned)
            {
                scanned = p.Scanned;
                ShowSteps();
            }
            if (coupling)
            {
                if (couplingStep < 0)
                    tabs.SelectedIndex = 1;
                int step = StepBars.CouplingStep(p.stage);
                if (step > couplingStep)
                {
                    couplingStep = step;
                    begun[step] = DateTime.UtcNow;
                }
                ShowSteps();
            }
            string time = clock.Tell(p);
            now.Text = coupling ? "열 커플링  " + p.stage : p.overall + "  " + (p.Active != null && p.Active.Count > 1 ? "부품 " + p.Active.Count + "개 동시에" : p.file);
            detail.Text = (coupling ? couplingStep + 1 + "단계 / " + begun.Length + "단계  " + StepBars.CouplingSteps[couplingStep] : p.stage) + "   |   " + time;
            bool meshing = StepBars.StepOf(p.overall) == 1;
            if (p.overall == "배치 읽기" || (idealized && !meshing))
                return;
            var work = new Dictionary<ListViewItem, string>();
            foreach (var part in p.Active ?? new Dictionary<string, string> { { p.file ?? "", meshing ? p.stage : "이상화 중" } })
            {
                string name = (meshing ? Engine.PartStem(part.Key) : Path.GetFileNameWithoutExtension(part.Key)) + ".prt";
                ListViewItem found;
                if (rows.TryGetValue(name, out found) && !made.Contains(name) && !skipped.Contains(name) && found.ForeColor != Trouble)
                    work[found] = part.Value;
            }
            if (work.Count == 0)
                return;
            foreach (ListViewItem other in rows.Values.Where(r => !work.ContainsKey(r) && r.ForeColor == Color.Black))
            {
                other.ForeColor = Muted;
                if (other.SubItems[1].Text == "이상화 중")
                    other.SubItems[1].Text = "이상화함";
            }
            foreach (var row in work)
            {
                if (row.Key.SubItems[1].Text != row.Value)
                    row.Key.SubItems[1].Text = row.Value;
                row.Key.ForeColor = Color.Black;
            }
        }

        public void Finish(Engine engine, string error, string text, bool problem)
        {
            bars.Finish(engine, error);
            finished = true;
            ShowTimes();
            foreach (ListViewItem row in rows.Values.Where(r => r.ForeColor == Color.Black || r.SubItems[1].Text == "대기"))
            {
                row.ForeColor = Muted;
                // Parts below an excluded assembly are never reported.
                row.SubItems[1].Text = idealized && row.SubItems[1].Text == "대기" ? "제외" : "FEM 미생성";
            }
            ShowSteps();
            ShowPlaces();
            Titles();
            string[] lines = text.Split('\n');
            now.Text = lines[0];
            now.ForeColor = problem ? Trouble : Good;
            detail.Text = String.Join("   ", lines.Skip(1));
            Say("", false);
        }

        void Say(string text, bool problem)
        {
            status.Text = text;
            status.ForeColor = problem ? Trouble : Muted;
        }
    }
}
