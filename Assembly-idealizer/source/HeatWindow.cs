using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Threading;
using System.Windows.Forms;

namespace AssyIdealizer
{
    /// <summary>Heat table of one AFM: every placement with its power, off power and on times within one period.</summary>
    class HeatWindow : Form
    {
        const int Part = 0, Where = 1, On = 2, Off = 3, Times = 4, Duty = 5, Mean = 6, Face = 7;
        const string Auto = "자동";
        static readonly Color Trouble = Color.FromArgb(60, 72, 88), Muted = Color.FromArgb(94, 110, 128), Accent = Color.FromArgb(0, 122, 112);
        readonly string folder;
        readonly Settings settings;
        readonly DataGridView grid;
        readonly NumericUpDown period, cycles;
        readonly RadioButton[] modes;
        readonly CheckBox onlyHeat;
        readonly Panel chart;
        readonly Label status, total;
        readonly Button apply, stop, fill, load;
        Engine engine;
        public bool Running { get { return running; } }
        bool running, filling, changed; // changed: the SIM does not have these values yet
        /// <summary>The placement of the current row, for the 3D view.</summary>
        public event Action<Place> Picked = delegate { };

        public HeatWindow(string folder, AfmModel model, Settings settings)
        {
            this.folder = folder;
            this.settings = settings;
            Text = "소자 발열 입력 · " + model.Afm;
            Font = new Font("Malgun Gothic", 9f);
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            ClientSize = new Size(960, 640);
            MinimumSize = new Size(880, 520);
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.White;
            const AnchorStyles Left = AnchorStyles.Left, Top = AnchorStyles.Top, Right = AnchorStyles.Right, Bottom = AnchorStyles.Bottom;

            Add(new Label { Text = "1주기", Bounds = new Rectangle(16, 18, 40, 20) });
            period = Add(new NumericUpDown { Bounds = new Rectangle(58, 14, 90, 26), Minimum = 1, Maximum = 100000000, DecimalPlaces = 0, Value = 5000 });
            Add(new Label { Text = "s,  반복", Bounds = new Rectangle(152, 18, 54, 20) });
            cycles = Add(new NumericUpDown { Bounds = new Rectangle(208, 14, 60, 26), Minimum = 1, Maximum = 1000, Value = 1 });
            Add(new Label { Text = "회", Bounds = new Rectangle(272, 18, 24, 20) });
            modes = new[] { "시간표 (과도해석)", "1주기 평균 (정상상태)", "항상 ON (정상상태 최대)" }.Select((text, i) =>
                Add(new RadioButton { Text = text, Bounds = new Rectangle(312 + new[] { 0, 142, 306 }[i], 15, new[] { 138, 160, 176 }[i], 24) })).ToArray();
            load = AddButton("발열표 불러오기", new Rectangle(824, 12, 120, 30), Top | Right, Import);

            Add(new Label { Text = "켜지는 구간 예: 2000-2400, 3000-3500   (비우면 항상 ON)",
                            Bounds = new Rectangle(16, 52, 590, 20), ForeColor = Muted });
            onlyHeat = Add(new CheckBox { Text = "발열 소자만 보기", Bounds = new Rectangle(640, 49, 130, 24), Anchor = Top | Right });
            fill = AddButton("선택한 행에 같은 값", new Rectangle(784, 46, 160, 28), Top | Right, FillDown);
            grid = Add(new DataGridView { Bounds = new Rectangle(16, 78, 928, 372), Anchor = Left | Top | Right | Bottom, RowHeadersWidth = 26,
                                          BackgroundColor = Color.White, AllowUserToAddRows = false, AllowUserToDeleteRows = false, AllowUserToResizeRows = false,
                                          SelectionMode = DataGridViewSelectionMode.RowHeaderSelect, EditMode = DataGridViewEditMode.EditOnKeystrokeOrF2,
                                          AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill, ColumnHeadersHeight = 28,
                                          ColumnHeadersHeightSizeMode = DataGridViewColumnHeadersHeightSizeMode.DisableResizing });
            string[] titles = { "소자", "조립 위치", "ON (W)", "OFF (W)", "켜지는 구간 (s)", "Duty", "평균 (W)", "바닥면" };
            float[] widths = { 110, 200, 60, 60, 160, 55, 65, 90 };
            for (int i = 0; i < titles.Length; i++)
            {
                if (i == Face)
                    grid.Columns.Add(new DataGridViewComboBoxColumn { HeaderText = titles[i], FlatStyle = FlatStyle.Flat,
                                                                      DisplayStyle = DataGridViewComboBoxDisplayStyle.DropDownButton });
                else
                    grid.Columns.Add(titles[i], titles[i]);
                grid.Columns[i].FillWeight = widths[i];
                grid.Columns[i].ReadOnly = i == Part || i == Where || i == Duty || i == Mean;
                grid.Columns[i].SortMode = DataGridViewColumnSortMode.NotSortable;
                if (grid.Columns[i].ReadOnly)
                    grid.Columns[i].DefaultCellStyle.ForeColor = Muted;
            }
            foreach (Place place in model.Places.Where(p => p.Mapped && p.Shape != null).OrderBy(p => p.Fem, StringComparer.OrdinalIgnoreCase))
            {
                DataGridViewRow row = grid.Rows[grid.Rows.Add(model.Label(place), model.Key(place), "", "", "", "", "")];
                row.Tag = place;
                row.Cells[Part].ToolTipText = place.Fem;
                HeatFace face = HeatFace.Of(model, place, "");
                var cell = (DataGridViewComboBoxCell)row.Cells[Face];
                cell.Items.Add(Auto + " (" + face.Axis + ")");
                cell.Items.AddRange(HeatFace.Axes);
                cell.Value = cell.Items[0];
                cell.ToolTipText = face.On == null ? "맞닿은 부품이 없어 아래쪽으로 가정했습니다. 다르면 직접 고르세요." : face.On.Name + "에 닿은 면입니다. 다르면 직접 고르세요.";
            }

            Add(new Label { Text = "전체 발열 (1주기)", Bounds = new Rectangle(16, 458, 200, 20), Anchor = Left | Bottom });
            total = Add(new Label { Bounds = new Rectangle(224, 458, 720, 20), Anchor = Left | Right | Bottom, TextAlign = ContentAlignment.TopRight });
            chart = Add(new Panel { Bounds = new Rectangle(16, 480, 928, 92), Anchor = Left | Right | Bottom });
            chart.Paint += (o, e) => DrawChart(e.Graphics);
            chart.Resize += (o, e) => chart.Invalidate();
            status = Add(new Label { Bounds = new Rectangle(16, 584, 640, 48), Anchor = Left | Right | Bottom, AutoEllipsis = true, UseMnemonic = false });
            apply = AddButton("저장 (SIM Field에 반영)", new Rectangle(664, 584, 180, 40), Right | Bottom, Apply);
            apply.BackColor = Accent;
            apply.ForeColor = Color.White;
            apply.FlatStyle = FlatStyle.Flat;
            stop = AddButton("중지", new Rectangle(852, 584, 92, 40), Right | Bottom, () => { engine.Stop(); stop.Enabled = false; });
            stop.Enabled = false;

            var plan = new HeatPlan();
            if (File.Exists(PlanFile))
                try { plan = HeatPlan.Read(PlanFile); }
                catch (Exception ex) { Say("저장된 발열표를 읽지 못했습니다. " + ex.Message, true); }
            Fill(plan);
            changed = false;
            KeyPreview = true;
            KeyDown += (o, e) => { if (e.Control && e.KeyCode == Keys.S && apply.Enabled) { e.SuppressKeyPress = true; Apply(); } };
            grid.CellValueChanged += (o, e) => { if (!filling) Recount(); };
            grid.CurrentCellDirtyStateChanged += (o, e) => { if (grid.CurrentCell is DataGridViewComboBoxCell && grid.IsCurrentCellDirty) grid.CommitEdit(DataGridViewDataErrorContexts.Commit); };
            grid.SelectionChanged += (o, e) => { if (!filling && grid.CurrentRow != null) Picked((Place)grid.CurrentRow.Tag); };
            foreach (NumericUpDown number in new[] { period, cycles })
                number.ValueChanged += (o, e) => { if (!filling) Recount(); };
            foreach (RadioButton mode in modes)
                mode.CheckedChanged += (o, e) => { if (!filling) Recount(); };
            onlyHeat.CheckedChanged += (o, e) => ShowRows();
            FormClosing += CloseSafely;
        }

        string PlanFile { get { return Path.Combine(folder, HeatPlan.FileName); } }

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

        /// <summary>Shows the row of a placement picked in the 3D view.</summary>
        public void Choose(Place place)
        {
            foreach (DataGridViewRow row in grid.Rows)
                if (row.Tag == place && !running)
                {
                    filling = true;
                    row.Visible = true;
                    grid.ClearSelection();
                    grid.CurrentCell = row.Cells[On];
                    filling = false;
                }
        }

        static string Cell(DataGridViewRow row, int column) { return Convert.ToString(row.Cells[column].Value).Trim(); }

        static double Power(DataGridViewRow row, int column)
        {
            string text = Cell(row, column);
            double value;
            if (text == "")
                return 0;
            if (!Double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out value) || value < 0 || Double.IsInfinity(value) || Double.IsNaN(value))
                throw new Exception("발열량은 0 이상의 숫자로 입력하세요. \"" + text + "\"");
            return value;
        }

        static HeatSource Read(DataGridViewRow row)
        {
            return new HeatSource { Fem = ((Place)row.Tag).Fem, Location = Cell(row, Where), On = Power(row, On), Off = Power(row, Off), OnTimes = Cell(row, Times), Face = Side(row) };
        }

        static string Side(DataGridViewRow row) { return Cell(row, Face).StartsWith(Auto) ? "" : Cell(row, Face); }

        static void SetSide(DataGridViewRow row, string side)
        {
            var cell = (DataGridViewComboBoxCell)row.Cells[Face];
            cell.Value = HeatFace.Axes.Contains(side) ? side : cell.Items[0];
        }

        static bool Used(DataGridViewRow row) { return Cell(row, On) != "" || Cell(row, Off) != "" || Cell(row, Times) != ""; }

        /// <summary>The rows without an error.</summary>
        HeatPlan Plan(out string problem)
        {
            problem = "";
            var plan = new HeatPlan { Period = (double)period.Value, Cycles = (int)cycles.Value, Mode = HeatPlan.Modes[Math.Max(0, Array.FindIndex(modes, m => m.Checked))] };
            foreach (DataGridViewRow row in grid.Rows)
            {
                string duty = "", mean = "", error = "";
                if (Used(row))
                    try
                    {
                        HeatSource s = Read(row);
                        duty = (100 * s.Duty(plan.Period)).ToString("0.#") + " %";
                        mean = s.Average(plan.Period).ToString("0.###", CultureInfo.InvariantCulture);
                        plan.Sources.Add(s);
                    }
                    catch (Exception ex)
                    {
                        error = ex.Message;
                        if (problem == "")
                            problem = Cell(row, Where) + ": " + error;
                    }
                filling = true;
                row.Cells[Duty].Value = duty;
                row.Cells[Mean].Value = mean;
                filling = false;
                row.ErrorText = error;
                row.DefaultCellStyle.BackColor = error != "" ? Color.FromArgb(224, 229, 235) : Used(row) ? Color.FromArgb(255, 247, 224) : Color.White;
            }
            return plan;
        }

        HeatPlan shown = new HeatPlan();

        void Recount()
        {
            string problem;
            shown = Plan(out problem);
            var steps = shown.Total();
            total.Text = "발열 소자 " + shown.Sources.Count + "개,  평균 " + HeatPlan.Text(Math.Round(shown.Sources.Sum(s => s.Average(shown.Period)), 3)) +
                         " W,  동시 최대 " + HeatPlan.Text(Math.Round(steps.Max(s => s[1]), 3)) + " W";
            if (problem != "")
                Say(problem, true);
            else
                Say("발열량이 빈 부품은 발열하지 않습니다. 입력한 값은 소자 전체의 W이고, 바닥면에 들어갑니다.", false);
            chart.Invalidate();
            changed = true;
        }

        void Fill(HeatPlan plan)
        {
            filling = true;
            period.Value = (decimal)Math.Max(1, Math.Min(100000000, plan.Period));
            cycles.Value = Math.Max(1, Math.Min(1000, plan.Cycles));
            modes[Math.Max(0, Array.IndexOf(HeatPlan.Modes, plan.Mode))].Checked = true;
            var lost = plan.Sources.ToList();
            foreach (DataGridViewRow row in grid.Rows)
            {
                HeatSource s = plan.Sources.FirstOrDefault(x => x.Location == Cell(row, Where) && String.Equals(x.Fem, ((Place)row.Tag).Fem, StringComparison.OrdinalIgnoreCase));
                lost.Remove(s);
                row.Cells[On].Value = s == null ? "" : HeatPlan.Text(s.On);
                row.Cells[Off].Value = s == null ? "" : HeatPlan.Text(s.Off);
                row.Cells[Times].Value = s == null ? "" : s.OnTimes;
                SetSide(row, s == null ? "" : s.Face);
            }
            filling = false;
            Recount();
            if (lost.Count > 0)
                Say("이 AFM에 없는 소자 " + lost.Count + "개는 불러오지 못했습니다. " + String.Join(", ", lost.Select(s => s.Location)), true);
        }

        void ShowRows()
        {
            grid.CurrentCell = null;
            foreach (DataGridViewRow row in grid.Rows)
                row.Visible = !onlyHeat.Checked || Used(row);
        }

        /// <summary>Copies the values of the first selected row to the others.</summary>
        void FillDown()
        {
            grid.EndEdit();
            var rows = grid.SelectedCells.Cast<DataGridViewCell>().Select(c => c.OwningRow).Distinct().OrderBy(r => r.Index).ToList();
            if (rows.Count < 2)
            {
                Say("값을 넣은 행부터 같은 값을 줄 행까지 함께 선택하세요. 맨 위 행의 값을 복사합니다.", true);
                return;
            }
            filling = true;
            foreach (DataGridViewRow row in rows.Skip(1))
            {
                foreach (int column in new[] { On, Off, Times })
                    row.Cells[column].Value = rows[0].Cells[column].Value;
                SetSide(row, Side(rows[0]));
            }
            filling = false;
            Recount();
        }

        void Import()
        {
            using (var dialog = new OpenFileDialog { Title = "이전 결과 폴더의 발열표 선택", Filter = "발열표|" + HeatPlan.FileName + "|JSON|*.json" })
            {
                if (dialog.ShowDialog(this) != DialogResult.OK)
                    return;
                try { Fill(HeatPlan.Read(dialog.FileName)); }
                catch (Exception ex) { Say("발열표를 읽지 못했습니다. " + ex.Message, true); }
            }
        }

        void DrawChart(Graphics g)
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            var steps = shown.Total();
            double top = Math.Max(1e-9, steps.Max(s => s[1])), length = shown.Period;
            var area = new Rectangle(56, 6, chart.Width - 76, chart.Height - 28);
            using (var line = new Pen(Color.FromArgb(214, 88, 40), 2))
            using (var under = new SolidBrush(Color.FromArgb(60, 214, 88, 40)))
            using (var ink = new SolidBrush(Muted))
            using (var axis = new Pen(Color.FromArgb(190, 200, 210)))
            using (var right = new StringFormat { Alignment = StringAlignment.Far })
            using (var middle = new StringFormat { Alignment = StringAlignment.Center })
            {
                g.DrawLine(axis, area.Left, area.Bottom, area.Right, area.Bottom);
                g.DrawString(HeatPlan.Text(Math.Round(shown.Sources.Count == 0 ? 0 : top, 2)) + " W", Font, ink, area.Left - 4, area.Top - 4, right);
                g.DrawString("0", Font, ink, area.Left - 4, area.Bottom - 10, right);
                for (int i = 0; i <= 5; i++)
                    g.DrawString(HeatPlan.Text(Math.Round(length * i / 5, 1)) + (i == 5 ? " s" : ""), Font, ink, area.Left + area.Width * i / 5f, area.Bottom + 3, middle);
                if (shown.Sources.Count == 0)
                    return;
                var points = new List<PointF>();
                for (int i = 0; i < steps.Count; i++)
                {
                    float y = (float)(area.Bottom - (area.Height - 2) * steps[i][1] / top);
                    points.Add(new PointF((float)(area.Left + area.Width * steps[i][0] / length), y));
                    points.Add(new PointF((float)(area.Left + area.Width * (i + 1 < steps.Count ? steps[i + 1][0] : length) / length), y));
                }
                g.FillPolygon(under, points.Concat(new[] { new PointF(area.Right, area.Bottom), new PointF(area.Left, area.Bottom) }).ToArray());
                g.DrawLines(line, points.ToArray());
            }
        }

        bool Store()
        {
            grid.EndEdit();
            string problem;
            HeatPlan plan = Plan(out problem);
            if (problem != "")
            {
                Say(problem, true);
                return false;
            }
            try { plan.Save(PlanFile); }
            catch (Exception ex)
            {
                if (!(ex is IOException || ex is UnauthorizedAccessException))
                    throw;
                Say("발열표를 저장하지 못했습니다. " + ex.Message, true);
                return false;
            }
            shown = plan;
            return true;
        }

        void Apply()
        {
            if (!Store())
                return;
            if (!shown.Sources.Any(s => s.On > 0 || s.Off > 0) &&
                MessageBox.Show(this, "발열 소자가 없습니다. 이전에 넣은 발열 하중을 SIM에서 모두 지울까요?", Text, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes)
                return;
            HeatPlan plan = shown;
            engine = new Engine();
            engine.Update = p => Post(() => Say(p.overall + "   |   " + p.file + "   |   " + p.stage, false));
            SetRunning(true);
            Say("NX를 시작하는 중입니다.", false);
            new Thread(() => {
                string text, error = null;
                try { text = engine.ApplyHeat(folder, plan, settings.Runner); }
                catch (Exception ex) { text = null; error = ex.Message; }
                Post(() => {
                    SetRunning(false);
                    changed = error != null;
                    if (error == null && plan.Mode == "table")
                        text += ". 솔루션을 과도해석으로 두고 종료 시간을 " + HeatPlan.Text(plan.Period * plan.Cycles) + " s로 맞추세요.";
                    Say(error == null ? text : error + "\nSIM은 입력 전 그대로입니다.", error != null);
                });
            }) { IsBackground = true }.Start();
        }

        void SetRunning(bool on)
        {
            running = on;
            foreach (Control c in new Control[] { grid, period, cycles, apply, fill, load, onlyHeat }.Concat(modes))
                c.Enabled = !on;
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
                Say("입력 중에는 닫을 수 없습니다. 먼저 [중지]를 누르세요.", true);
                return;
            }
            if (changed && e.CloseReason == CloseReason.UserClosing)
            {
                var answer = MessageBox.Show(this, "바뀐 발열표를 아직 SIM에 반영하지 않았습니다. 지금 반영할까요?", Text, MessageBoxButtons.YesNoCancel, MessageBoxIcon.Question);
                if (answer != DialogResult.No)
                {
                    e.Cancel = true;
                    if (answer == DialogResult.Yes)
                        Apply();
                    return;
                }
            }
            // Closing never loses the table silently.
            if (!Store() && e.CloseReason == CloseReason.UserClosing &&
                MessageBox.Show(this, status.Text + "\n\n고치지 않고 닫으면 마지막 변경은 저장되지 않습니다. 닫을까요?", Text, MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes)
                e.Cancel = true;
        }
    }
}
