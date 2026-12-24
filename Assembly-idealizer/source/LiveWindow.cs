using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace AssyIdealizer
{
    /// <summary>
    /// Opens with the run. Left the CAD, right the FEMs at the same places, seen by the same camera. The FEM side
    /// starts as a pale copy of the CAD, and every part turns into its mesh once NX has made it.
    /// </summary>
    class LiveWindow : Form
    {
        const string All = "전체 조립품";
        static readonly Color Muted = Color.FromArgb(94, 110, 128), Danger = Color.FromArgb(178, 44, 44), Good = Color.FromArgb(0, 122, 112);
        /// <summary>Keeps the other parts pale while no FEM is ready.</summary>
        static readonly Place Nothing = new Place();
        readonly AfmModel cad = new AfmModel(), fem = new AfmModel();
        readonly AfmView cadView, femView;
        readonly ListView list;
        readonly StepBars bars;
        readonly TabControl tabs;
        readonly ListView joints;
        readonly Dictionary<string, Place> patches = new Dictionary<string, Place>();
        readonly Label cadTitle, femTitle, status;
        readonly Dictionary<string, ListViewItem> rows = new Dictionary<string, ListViewItem>(StringComparer.OrdinalIgnoreCase);
        readonly HashSet<string> made = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        bool finished, idealized;
        string jointStage = "";

        public LiveWindow(string input, Settings settings)
        {
            Text = "CAD | FEM 실시간 비교 · " + Path.GetFileName(input);
            Font = new Font("Malgun Gothic", 9f);
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            ClientSize = new Size(1260, 700);
            MinimumSize = new Size(900, 420);
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.White;
            const AnchorStyles Left = AnchorStyles.Left, Top = AnchorStyles.Top, Right = AnchorStyles.Right, Bottom = AnchorStyles.Bottom;

            tabs = Add(new TabControl { Bounds = new Rectangle(12, 14, 380, 596), Anchor = Left | Top | Bottom });
            tabs.TabPages.Add("부품");
            tabs.TabPages.Add("열 커플링");
            list = AddList(0, new ListView { Dock = DockStyle.Fill, View = View.Details, FullRowSelect = true,
                                      HideSelection = false, MultiSelect = false, ShowItemToolTips = true, HeaderStyle = ColumnHeaderStyle.Nonclickable });
            list.Columns.Add("부품", 150);
            list.Columns.Add("상태", 200);
            list.Items.Add(new ListViewItem(new[] { All, "" }));
            joints = AddList(1, new ListView { Dock = DockStyle.Fill, View = View.Details, FullRowSelect = true, HideSelection = false, MultiSelect = false,
                                               ShowItemToolTips = true, HeaderStyle = ColumnHeaderStyle.Nonclickable });
            joints.Columns.Add("번호", 54);
            joints.Columns.Add("부품 사이", 146);
            joints.Columns.Add("종류", 62);
            joints.Columns.Add("상태", 94);
            joints.SelectedIndexChanged += (o, e) => ShowPlaces();
            tabs.SelectedIndexChanged += (o, e) => { ShowPlaces(); Titles(); };
            list.SelectedIndexChanged += (o, e) => { if (list.SelectedItems.Count > 0) ShowPart(); };

            cadView = new AfmView(cad) { Dock = DockStyle.Fill, MeshLines = false };
            femView = new AfmView(fem) { Dock = DockStyle.Fill, PlainPale = true };
            cadView.Moved += () => femView.Follow(cadView);
            femView.Moved += () => cadView.Follow(femView);
            cadView.Picked += Pick;
            femView.Picked += Pick;
            cadTitle = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft, UseMnemonic = false };
            femTitle = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft, UseMnemonic = false };
            var panes = Add(new TableLayoutPanel { Bounds = new Rectangle(400, 12, 848, 598), Anchor = Left | Top | Right | Bottom, ColumnCount = 2, RowCount = 2 });
            panes.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            panes.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            panes.RowStyles.Add(new RowStyle(SizeType.Absolute, 30));
            panes.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            panes.Controls.Add(cadTitle, 0, 0);
            panes.Controls.Add(femTitle, 1, 0);
            panes.Controls.Add(cadView, 0, 1);
            panes.Controls.Add(femView, 1, 1);
            bars = Add(new StepBars { Bounds = new Rectangle(12, 620, 1236, 36), Anchor = Left | Right | Bottom });
            bars.Begin(settings);
            status = Add(new Label { Bounds = new Rectangle(12, 664, 1236, 28), Anchor = Left | Right | Bottom, AutoEllipsis = true, UseMnemonic = false,
                                     TextAlign = ContentAlignment.MiddleLeft, ForeColor = Muted, Text = "NX를 시작하는 중입니다." });
            tabs.TabPages[0].ToolTipText = "부품을 고르면 그 부품만 비교합니다.";
            tabs.TabPages[1].ToolTipText = "커플링을 고르면 그 접촉면만 표시합니다. 빨강이 Primary, 파랑이 Secondary입니다.";
            tabs.ShowToolTips = true;
            ShowPlaces();
            Titles();
        }

        ListView AddList(int page, ListView view)
        {
            tabs.TabPages[page].Controls.Add(view);
            return view;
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
                int count = cad.Places.Count(p => p.Part.Equals(part, StringComparison.OrdinalIgnoreCase));
                row = new ListViewItem(new[] { Path.GetFileNameWithoutExtension(part) + (count > 1 ? "  x" + count : ""), "대기" }) { Tag = part, ForeColor = Muted };
                rows[part] = row;
                list.Items.Add(row);
            }
            return row;
        }

        void State(string part, string text, Color color)
        {
            ListViewItem row = Row(part);
            row.SubItems[1].Text = row.ToolTipText = text;
            row.ForeColor = color;
        }

        public void Receive(LiveEvent e)
        {
            if (e.Kind == "places")
                foreach (Place place in e.Places)
                {
                    cad.Places.Add(place);
                    fem.Places.Add(new Place { Id = place.Id, Parent = place.Parent, Name = place.Name, Part = place.Part, Fem = "", State = place.State, Matrix = place.Matrix });
                }
            if (e.Kind == "places")
                foreach (Place place in e.Places.Where(p => p.Matrix != null))
                    Row(place.Part);
            if (e.Kind == "cad")
                for (int i = 0; i < cad.Places.Count; i++)
                    if (cad.Places[i].Matrix != null && Same(cad.Places[i], e.Part))
                    {
                        cad.Places[i].Take(e.Shape);
                        fem.Places[i].Take(e.Shape);
                    }
            if (e.Kind == "part")
            {
                idealized = true;
                // An assembly without solids of its own gets no FEM.
                if (e.Problem || e.Text != "하위 부품만 처리")
                    State(e.Part, e.Text, e.Problem ? Danger : Muted);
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
                if (e.Shape != null)
                    Mesh(e.Part, e.Shape);
            }
            if (e.Kind == "coupling")
                Joint(e.Coupling, e.Shape);
            ShowPlaces();
            if (e.Kind == "cad" || e.Kind == "fem")
            {
                cadView.FitUntouched();
                if (!cad.Places.Any(p => p.Shape != null))
                    femView.FitUntouched();
            }
            Titles();
        }

        void Mesh(string part, Shape shape)
        {
            made.Add(part);
            if (!fem.Places.Any(p => p.Matrix != null && Same(p, part)))
            {
                // Without the CAD there is no placement. The part can still be looked at alone.
                fem.Places.Add(new Place { Id = fem.Places.Count + 1, Name = part, Part = part, Fem = "", State = "", Matrix = new double[] { 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0 } });
                cad.Places.Add(new Place { Id = fem.Places.Count, Name = part, Part = part, Fem = "", State = "" });
                Row(part).Selected = true;
            }
            foreach (Place place in fem.Places.Where(p => p.Matrix != null && Same(p, part)))
                place.Take(shape);
        }

        void Joint(Coupling c, Shape shape)
        {
            ListViewItem row = joints.Items.Cast<ListViewItem>().FirstOrDefault(i => ((Coupling)i.Tag).Pair == c.Pair);
            if (row == null)
            {
                // The first coupling of a run opens its page once.
                if (joints.Items.Count == 0)
                    tabs.SelectedIndex = 1;
                row = joints.Items.Add(new ListViewItem(new[] { c.Pair, c.Primary + " ↔ " + c.Secondary, c.Bond ? "본딩" : c.Size + " x " + c.Count, "" }));
            }
            row.Tag = c;
            row.SubItems[3].Text = c.State;
            row.ToolTipText = c.About;
            row.ForeColor = c.Made ? Good : c.State == "실패" ? Danger : c.State.EndsWith("중") ? Color.Black : Muted;
            if (c.State.EndsWith("중") && joints.SelectedItems.Count == 0)
                row.EnsureVisible();
            if (shape != null && shape.Triangles > 0 && !patches.ContainsKey(c.Pair))
            {
                // The elements were read in AFM coordinates.
                var place = new Place { Id = 0, Name = c.Name, Part = "", Fem = "", State = "커플링", Coupling = c, Matrix = new double[] { 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0 } };
                place.Take(shape);
                patches[c.Pair] = place;
                fem.Places.Add(place);
            }
        }

        bool Joints { get { return tabs.SelectedIndex == 1; } }

        static bool Same(Place place, string part) { return place.Part.Equals(part, StringComparison.OrdinalIgnoreCase); }

        string Chosen { get { return list.SelectedItems.Count == 0 ? null : (string)list.SelectedItems[0].Tag; } }

        void ShowPlaces()
        {
            string part = Joints ? null : Chosen;
            // Pale are the parts without a FEM so far, or everything but the contacts.
            femView.Selected.Clear();
            femView.Selected.Add(Nothing);
            string chosen = joints.SelectedItems.Count == 0 ? null : ((Coupling)joints.SelectedItems[0].Tag).Pair;
            foreach (var patch in patches)
            {
                patch.Value.Visible = Joints && (chosen == null || patch.Key == chosen);
                femView.Selected.Add(patch.Value);
            }
            if (!Joints)
                foreach (Place place in fem.Places.Where(p => p.Matrix != null && made.Contains(p.Part)))
                    femView.Selected.Add(place);
            for (int i = 0; i < cad.Places.Count; i++)
            {
                // Equal parts look the same, so one of them is enough.
                bool wanted = part == null || (Same(fem.Places[i], part) && fem.Places[i].Matrix != null && !cad.Places.Take(i).Any(p => p.Matrix != null && Same(p, part)));
                cad.Places[i].Visible = wanted;
                fem.Places[i].Visible = wanted && (!finished || made.Contains(fem.Places[i].Part));
            }
            cadView.Invalidate();
            femView.Invalidate();
        }

        void ShowPart()
        {
            ShowPlaces();
            AfmView whole = cad.Places.Any(p => p.Visible && p.Shape != null) ? cadView : femView;
            whole.Fit();
            Titles();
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
            if (list.SelectedItems.Count > 0)
                list.SelectedItems[0].Selected = false;
            ListViewItem row = place == null ? list.Items[0] : Row(place.Part);
            row.Selected = true;
            row.EnsureVisible();
        }

        void Titles()
        {
            if (joints.Items.Count > 0)
                tabs.TabPages[1].Text = "열 커플링 " + joints.Items.Cast<ListViewItem>().Count(i => ((Coupling)i.Tag).Made) + " / " + joints.Items.Count;
            string part = Joints ? null : Chosen;
            cadTitle.Text = "CAD 원본   " + (part ?? "");
            femTitle.Text = Joints && jointStage != "" && !finished ? jointStage : Joints ? "열 커플링 접촉면   빨강 Primary, 파랑 Secondary" : "FEM   " + (part == null ? made.Count + " / " + rows.Values.Count(r => r.SubItems[1].Text != "제외" && !(idealized && r.SubItems[1].Text == "대기")) + " 부품" : made.Contains(part) ? rows[part].SubItems[1].Text : finished ? "없음" : "아직 만들지 않음 (흐린 모양은 CAD)");
        }

        public void ShowProgress(Progress p)
        {
            bars.ShowProgress(p);
            if (StepBars.StepOf(p.overall) == 3 && jointStage != p.stage)
            {
                jointStage = p.stage;
                Titles();
            }
            Say(p.overall + "   |   " + p.file + "   |   " + p.stage, false);
            bool meshing = StepBars.StepOf(p.overall) == 1;
            string stem = Path.GetFileNameWithoutExtension(p.file ?? "");
            if (meshing && stem.EndsWith("_i", StringComparison.OrdinalIgnoreCase))
                stem = stem.Substring(0, stem.Length - 2);
            ListViewItem row;
            if (p.overall.StartsWith("CAD") || (idealized && !meshing) || !rows.TryGetValue(stem + ".prt", out row) || made.Contains(stem + ".prt") || row.ForeColor == Danger)
                return;
            foreach (ListViewItem other in rows.Values.Where(r => r != row && r.ForeColor == Color.Black))
            {
                other.ForeColor = Muted;
                if (other.SubItems[1].Text == "이상화 중")
                    other.SubItems[1].Text = "이상화함";
            }
            string text = meshing ? p.stage : "이상화 중";
            if (row.SubItems[1].Text != text)
                row.SubItems[1].Text = text;
            row.ForeColor = Color.Black;
        }

        public void Finish(Engine engine, string error, string text, bool problem)
        {
            bars.Finish(engine, error);
            finished = true;
            foreach (ListViewItem row in rows.Values.Where(r => r.ForeColor == Color.Black || r.SubItems[1].Text == "대기"))
            {
                row.ForeColor = Muted;
                // Parts below an excluded assembly are never reported.
                row.SubItems[1].Text = idealized && row.SubItems[1].Text == "대기" ? "제외" : "FEM 없음";
            }
            ShowPlaces();
            Titles();
            Say(text.Replace("\n", "   "), problem);
        }

        void Say(string text, bool problem)
        {
            status.Text = text;
            status.ForeColor = problem ? Danger : Muted;
        }
    }
}
