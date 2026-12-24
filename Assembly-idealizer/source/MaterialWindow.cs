using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace AssyIdealizer
{
    /// <summary>Left: material categories and values. Right: the FEMs of one result folder and their category.</summary>
    class MaterialWindow : Form
    {
        // Saved beside the FEMs so the choice survives closing the program.
        public class Record
        {
            public Dictionary<string, string> Assigned { get; set; }
            public Dictionary<string, string> Applied { get; set; }
            public Record()
            {
                Assigned = new Dictionary<string, string>();
                Applied = new Dictionary<string, string>();
            }
        }

        static readonly Color Trouble = Color.FromArgb(60, 72, 88), Muted = Color.FromArgb(94, 110, 128), Accent = Color.FromArgb(0, 122, 112);
        readonly string folder;
        readonly Settings settings;
        readonly Record record;
        readonly Dictionary<string, string> errors = new Dictionary<string, string>();
        readonly DataGridView grid;
        readonly ListView list;
        readonly Button assign, clear, apply, stop;
        readonly Label status;
        Engine engine;
        bool running;

        public MaterialWindow(string folder, Settings settings)
        {
            this.folder = folder;
            this.settings = settings;
            record = ReadRecord(RecordFile);
            Text = "FEM 재료 지정";
            Font = new Font("Malgun Gothic", 9f);
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            ClientSize = new Size(960, 540);
            MinimumSize = new Size(860, 420);
            StartPosition = FormStartPosition.CenterParent;
            BackColor = Color.White;
            const AnchorStyles Left = AnchorStyles.Left, Top = AnchorStyles.Top, Right = AnchorStyles.Right, Bottom = AnchorStyles.Bottom;

            Add(new Label { Text = "1. 재료와 물성 (빈 줄에 새 재료 추가)", Bounds = new Rectangle(16, 14, 420, 20) });
            grid = Add(new DataGridView { Bounds = new Rectangle(16, 38, 420, 420), Anchor = Left | Top | Bottom, RowHeadersWidth = 26,
                                          BackgroundColor = Color.White, AllowUserToResizeRows = false, MultiSelect = false,
                                          AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill, ColumnHeadersHeight = 42,
                                          ColumnHeadersHeightSizeMode = DataGridViewColumnHeadersHeightSizeMode.DisableResizing });
            foreach (string title in new[] { "재료", "밀도\nkg/m³", "비열\nJ/kg·K", "열전도율\nW/m·K" })
                grid.Columns.Add(title, title);
            grid.Columns[0].FillWeight = 150;
            foreach (Material m in settings.Materials)
                grid.Rows.Add(m.Name, Show(m.Density), Show(m.Heat), Show(m.Conductivity));

            Add(new Label { Text = "2. FEM 선택 후 재료 지정 (Ctrl, Shift로 여러 개 선택)", Bounds = new Rectangle(452, 14, 490, 20) });
            assign = AddButton("왼쪽에서 고른 재료 지정", new Rectangle(452, 38, 200, 32), Top | Left, Assign);
            clear = AddButton("지정 해제", new Rectangle(660, 38, 100, 32), Top | Left, () => SetSelected(null));
            list = Add(new ListView { Bounds = new Rectangle(452, 78, 492, 380), Anchor = Left | Top | Right | Bottom, View = View.Details,
                                      FullRowSelect = true, HideSelection = false, ShowItemToolTips = true });
            list.Columns.Add("FEM", 210);
            list.Columns.Add("재료", 110);
            list.Columns.Add("상태", 165);
            foreach (string file in Directory.GetFiles(folder, "*_i*.fem").OrderBy(f => f, StringComparer.CurrentCultureIgnoreCase))
            {
                string name = Path.GetFileName(file);
                if (!record.Assigned.ContainsKey(name))
                    record.Assigned[name] = Suggest(name);
                list.Items.Add(new ListViewItem(new[] { name, "", "" }));
            }

            status = Add(new Label { Bounds = new Rectangle(16, 468, 640, 60), Anchor = Left | Right | Bottom, AutoEllipsis = true, UseMnemonic = false,
                                     Text = "지정하지 않은 FEM은 건너뜁니다. 물성은 FEM 파일에 바로 저장됩니다. AFM은 다시 만들 필요가 없습니다." });
            apply = AddButton("3. FEM에 물성 입력", new Rectangle(664, 472, 180, 40), Right | Bottom, Apply);
            apply.BackColor = Accent;
            apply.ForeColor = Color.White;
            apply.FlatStyle = FlatStyle.Flat;
            stop = AddButton("중지", new Rectangle(852, 472, 92, 40), Right | Bottom, () => { engine.Stop(); stop.Enabled = false; });
            stop.Enabled = false;
            grid.CellValueChanged += (o, e) => ShowRows();
            FormClosing += CloseSafely;
            ShowRows();
        }

        string RecordFile { get { return Path.Combine(folder, "fem_materials.json"); } }

        static Record ReadRecord(string file)
        {
            try
            {
                if (File.Exists(file))
                    return new JavaScriptSerializer().Deserialize<Record>(File.ReadAllText(file, Encoding.UTF8)) ?? new Record();
            }
            catch (ArgumentException) { }
            catch (InvalidOperationException) { }
            return new Record();
        }

        // Only names that state the category themselves. Everything else is the user's choice.
        static string Suggest(string fem)
        {
            string name = fem.ToUpperInvariant();
            return name.Contains("PCB") || name.Contains("PWB") ? "PCB" : name.Contains("EEE") ? "General_EEE" :
                   System.Text.RegularExpressions.Regex.IsMatch(name, "(^|[^A-Z])PAD([^A-Z]|$)") ? Material.Pad : "";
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

        static double? Number(string text)
        {
            double value;
            return Double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out value) ? value : (double?)null;
        }

        static Material Read(DataGridViewRow row)
        {
            return new Material { Name = Cell(row, 0), Density = Number(Cell(row, 1)), Heat = Number(Cell(row, 2)), Conductivity = Number(Cell(row, 3)) };
        }

        List<Material> Materials()
        {
            return grid.Rows.Cast<DataGridViewRow>().Where(r => !r.IsNewRow && Cell(r, 0) != "").Select(Read).ToList();
        }

        void Assign()
        {
            string name = grid.CurrentRow == null || grid.CurrentRow.IsNewRow ? "" : Cell(grid.CurrentRow, 0);
            if (name == "")
                Say("왼쪽 표에서 재료를 먼저 고르세요.", true);
            else
                SetSelected(name);
        }

        void SetSelected(string material)
        {
            if (list.SelectedItems.Count == 0)
            {
                Say("오른쪽 목록에서 FEM을 먼저 고르세요.", true);
                return;
            }
            foreach (ListViewItem item in list.SelectedItems)
                record.Assigned[item.Text] = material ?? "";
            ShowRows();
            Store();
        }

        void ShowRows()
        {
            var materials = Materials();
            foreach (ListViewItem item in list.Items)
            {
                string assigned = record.Assigned[item.Text], applied, error;
                record.Applied.TryGetValue(item.Text, out applied);
                Material material = materials.FirstOrDefault(m => m.Name == assigned);
                bool bad = errors.TryGetValue(item.Text, out error);
                item.SubItems[1].Text = assigned;
                item.SubItems[2].Text = bad ? "미입력. " + error
                    : applied != null && (material == null || applied != material.Values) ? "이전 입력: " + applied.Split('\t')[0] + (assigned == "" ? "" : ", 다시 입력 필요")
                    : applied != null ? "입력됨" : assigned == "" ? "지정 안 함" : material == null ? "표에 없는 재료" : material.Problem() != "" ? "물성값 필요" : "입력 대기";
                item.ForeColor = bad || assigned != "" && (material == null || material.Problem() != "") ? Trouble : assigned == "" ? Muted : ForeColor;
                item.ToolTipText = item.SubItems[2].Text;
            }
        }

        void Store()
        {
            try
            {
                settings.Materials = Materials();
                settings.Save();
                File.WriteAllText(RecordFile, new JavaScriptSerializer().Serialize(record), new UTF8Encoding(false));
            }
            catch (IOException ex) { Say("지정 내용을 저장하지 못했습니다. " + ex.Message, true); }
            catch (UnauthorizedAccessException ex) { Say("지정 내용을 저장하지 못했습니다. " + ex.Message, true); }
        }

        void Apply()
        {
            grid.EndEdit();
            Store();
            var materials = Materials();
            string twice = materials.GroupBy(m => m.Name).Where(g => g.Count() > 1).Select(g => g.Key).FirstOrDefault();
            if (twice != null)
            {
                Say("같은 이름의 재료가 두 번 있습니다. " + twice, true);
                return;
            }
            var jobs = new List<MaterialJob>();
            foreach (ListViewItem item in list.Items)
            {
                string name = record.Assigned[item.Text], applied;
                if (name == "")
                    continue;
                Material material = materials.FirstOrDefault(m => m.Name == name);
                string problem = material == null ? name + " 재료가 왼쪽 표에 없습니다." : material.Problem();
                if (problem != "")
                {
                    Say(problem, true);
                    return;
                }
                if (!record.Applied.TryGetValue(item.Text, out applied) || applied != material.Values)
                    jobs.Add(new MaterialJob { Fem = Path.Combine(folder, item.Text), Material = material });
            }
            if (jobs.Count == 0)
            {
                Say("새로 입력할 FEM이 없습니다.", false);
                return;
            }
            errors.Clear();
            engine = new Engine();
            engine.Update = p => Post(() => Say(p.overall + "   |   " + p.file + "   |   " + p.stage, false));
            SetRunning(true);
            Say("NX를 시작하는 중입니다.", false);
            new Thread(() => {
                string error = null;
                try { engine.ApplyMaterials(jobs, settings.Runner); }
                catch (Exception ex) { error = ex.Message; }
                Post(() => Finish(jobs, error));
            }) { IsBackground = true }.Start();
        }

        void Finish(List<MaterialJob> jobs, string error)
        {
            foreach (MaterialJob job in jobs)
            {
                string name = Path.GetFileName(job.Fem);
                if (job.Applied)
                    record.Applied[name] = job.Material.Values;
                else if (job.Error != "")
                    errors[name] = job.Error;
            }
            SetRunning(false);
            ShowRows();
            int done = jobs.Count(j => j.Applied);
            Say("물성 입력 " + done + "개 완료" + (done == jobs.Count ? "" : ", " + (jobs.Count - done) + "개는 원래 FEM 그대로") + (error == null ? "" : "\n" + error),
                done != jobs.Count);
            Store();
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
                Say("입력 중에는 닫을 수 없습니다. 먼저 [중지]를 누르세요.", true);
                return;
            }
            grid.EndEdit();
            Store();
        }
    }
}
