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
        readonly Label cadTitle, femTitle, status;
        readonly Dictionary<string, ListViewItem> rows = new Dictionary<string, ListViewItem>(StringComparer.OrdinalIgnoreCase);
        readonly HashSet<string> made = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        bool finished, idealized;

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

            list = Add(new ListView { Bounds = new Rectangle(12, 44, 316, 566), Anchor = Left | Top | Bottom, View = View.Details, FullRowSelect = true,
                                      HideSelection = false, MultiSelect = false, ShowItemToolTips = true, HeaderStyle = ColumnHeaderStyle.Nonclickable });
            list.Columns.Add("부품", 140);
            list.Columns.Add("상태", 154);
            list.Items.Add(new ListViewItem(new[] { All, "" }));
            list.SelectedIndexChanged += (o, e) => { if (list.SelectedItems.Count > 0) ShowPart(); };

            cadView = new AfmView(cad) { Dock = DockStyle.Fill, MeshLines = false };
            femView = new AfmView(fem) { Dock = DockStyle.Fill, PlainPale = true };
            femView.Selected.Add(Nothing);
            cadView.Moved += () => femView.Follow(cadView);
            femView.Moved += () => cadView.Follow(femView);
            cadView.Picked += Pick;
            femView.Picked += Pick;
            cadTitle = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft, UseMnemonic = false };
            femTitle = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft, UseMnemonic = false };
            var panes = Add(new TableLayoutPanel { Bounds = new Rectangle(336, 12, 912, 598), Anchor = Left | Top | Right | Bottom, ColumnCount = 2, RowCount = 2 });
            panes.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            panes.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            panes.RowStyles.Add(new RowStyle(SizeType.Absolute, 30));
            panes.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            panes.Controls.Add(cadTitle, 0, 0);
            panes.Controls.Add(femTitle, 1, 0);
            panes.Controls.Add(cadView, 0, 1);
            panes.Controls.Add(femView, 1, 1);
            Add(new Label { Text = "부품을 고르면 그 부품만 비교합니다.", Bounds = new Rectangle(12, 18, 316, 20), ForeColor = Muted });
            bars = Add(new StepBars { Bounds = new Rectangle(12, 620, 1236, 36), Anchor = Left | Right | Bottom });
            bars.Begin(settings);
            status = Add(new Label { Bounds = new Rectangle(12, 664, 1236, 28), Anchor = Left | Right | Bottom, AutoEllipsis = true, UseMnemonic = false,
                                     TextAlign = ContentAlignment.MiddleLeft, ForeColor = Muted, Text = "NX를 시작하는 중입니다." });
            Titles();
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
            {
                place.Take(shape);
                femView.Selected.Add(place);
            }
        }

        static bool Same(Place place, string part) { return place.Part.Equals(part, StringComparison.OrdinalIgnoreCase); }

        string Chosen { get { return list.SelectedItems.Count == 0 ? null : (string)list.SelectedItems[0].Tag; } }

        void ShowPlaces()
        {
            string part = Chosen;
            for (int i = 0; i < fem.Places.Count; i++)
            {
                // Equal parts look the same, so one of them is enough.
                bool wanted = part == null || (Same(fem.Places[i], part) && fem.Places[i].Matrix != null && !fem.Places.Take(i).Any(p => p.Matrix != null && Same(p, part)));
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
            if (list.SelectedItems.Count > 0)
                list.SelectedItems[0].Selected = false;
            ListViewItem row = place == null ? list.Items[0] : Row(place.Part);
            row.Selected = true;
            row.EnsureVisible();
        }

        void Titles()
        {
            string part = Chosen;
            cadTitle.Text = "CAD 원본   " + (part ?? "");
            femTitle.Text = "FEM   " + (part == null ? made.Count + " / " + rows.Values.Count(r => r.SubItems[1].Text != "제외" && !(idealized && r.SubItems[1].Text == "대기")) + " 부품" : made.Contains(part) ? rows[part].SubItems[1].Text : finished ? "없음" : "아직 만들지 않음 (흐린 모양은 CAD)");
        }

        public void ShowProgress(Progress p)
        {
            bars.ShowProgress(p);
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
