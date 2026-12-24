using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Threading;
using System.Windows.Forms;

namespace AssyIdealizer
{
    class MainWindow : Form
    {
        static readonly Color Ink = Color.FromArgb(28, 46, 66), Muted = Color.FromArgb(94, 110, 128),
                              Accent = Color.FromArgb(0, 122, 112), Danger = Color.FromArgb(178, 44, 44);
        const AnchorStyles Wide = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
        const AnchorStyles TopRight = AnchorStyles.Top | AnchorStyles.Right;

        readonly Settings settings = Settings.Load();
        readonly Label excluded, drop, runner, stage, summary;
        readonly NumericUpDown hole, blend, engraving, step, element;
        readonly CheckBox showLive;
        LiveWindow live;
        AfmWindow result;
        StageClock clock;
        readonly CheckBox exclude, fem, afm, coupling;
        readonly Button excludeList, browse, chooseRunner, start, stop, openResult, openLog, materials, view, heatLoads;
        readonly StepBars meter;
        readonly ListView list;
        string input;
        Engine engine;
        bool running, closing;

        public MainWindow(string file)
        {
            Text = "조립품 일괄 이상화·FEM·AFM " + Program.Version;
            Font = new Font("Malgun Gothic", 9f);
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            ClientSize = new Size(860, 688);
            MinimumSize = new Size(760, 520);
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.White;
            ForeColor = Ink;
            AllowDrop = true;

            drop = Add(new Label { Bounds = new Rectangle(16, 16, 712, 64), Anchor = Wide, BackColor = Color.FromArgb(236, 244, 246),
                                   TextAlign = ContentAlignment.MiddleCenter, AutoEllipsis = true, UseMnemonic = false,
                                   Text = "조립품 PRT 파일을 여기에 끌어다 놓으세요" });
            browse = AddButton("파일 선택", 740, 16, 104, 64, Browse);
            browse.Anchor = TopRight;

            hole = AddLimit("홀 최대 지름", 16, settings.Hole);
            blend = AddLimit("블렌드 최대 반경", 146, settings.Blend);
            engraving = AddLimit("음각 최대 깊이", 276, settings.Engraving);
            step = AddLimit("단차 최대 높이", 406, settings.Step);
            Add(new Label { Text = "단위 mm, 0은 제거 안 함", Bounds = new Rectangle(536, 119, 170, 22), ForeColor = Muted });
            showLive = Add(new CheckBox { Text = "실시간 3D 창", Bounds = new Rectangle(712, 116, 134, 24), Checked = settings.ShowLive });
            exclude = Add(new CheckBox { Text = "체결류 제외 (M3~M12, Washer + 다음 규칙)", Bounds = new Rectangle(16, 150, 286, 24), Checked = settings.Exclude });
            excludeList = AddButton("제외 목록", 304, 148, 92, 28, ChooseExcluded);
            excluded = Add(new Label { Bounds = new Rectangle(404, 150, 440, 24), Anchor = Wide, AutoEllipsis = true, UseMnemonic = false,
                                       TextAlign = ContentAlignment.MiddleLeft, ForeColor = Muted });
            exclude.CheckedChanged += (o, e) => RefreshState();
            fem = Add(new CheckBox { Text = "모든 _i.prt에 FEM 생성 (Space Systems Thermal, TET)", Bounds = new Rectangle(16, 180, 340, 24),
                                     Checked = settings.MakeFem });
            afm = Add(new CheckBox { Text = "최상위 AFM 조립", Bounds = new Rectangle(362, 180, 122, 24), Checked = settings.MakeAfm });
            coupling = Add(new CheckBox { Text = "열 커플링 (SIM)", Bounds = new Rectangle(488, 180, 118, 24), Checked = settings.MakeCoupling });
            Add(new Label { Text = "요소 크기", Bounds = new Rectangle(608, 183, 74, 20) });
            element = Add(new NumericUpDown { Bounds = new Rectangle(684, 180, 68, 26), DecimalPlaces = 1, Maximum = 100000,
                                              Value = (decimal)Math.Max(0, Math.Min(100000, settings.ElementSize)) });
            Add(new Label { Text = "mm, 0은 자동", Bounds = new Rectangle(756, 183, 100, 20), ForeColor = Muted });
            fem.CheckedChanged += (o, e) => RefreshState();
            afm.CheckedChanged += (o, e) => RefreshState();

            if (!Engine.IsRunner(settings.Runner))
                settings.Runner = Engine.FindRunner();
            runner = Add(new Label { Bounds = new Rectangle(16, 220, 712, 24), Anchor = Wide, ForeColor = Muted,
                                     TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true, UseMnemonic = false });
            chooseRunner = AddButton("NX 경로", 740, 218, 104, 28, () => ChooseRunner());
            chooseRunner.Anchor = TopRight;

            start = AddButton("실행", 16, 256, 712, 40, Start);
            start.Anchor = Wide;
            start.BackColor = Accent;
            start.ForeColor = Color.White;
            start.FlatStyle = FlatStyle.Flat;
            start.Font = new Font(Font.FontFamily, 11f, FontStyle.Bold);
            stop = AddButton("중지", 740, 256, 104, 40, Stop);
            stop.Anchor = TopRight;

            meter = Add(new StepBars { Bounds = new Rectangle(16, 304, 828, 36), Anchor = Wide });
            stage = Add(new Label { Bounds = new Rectangle(16, 344, 828, 24), Anchor = Wide, AutoEllipsis = true, UseMnemonic = false,
                                    TextAlign = ContentAlignment.MiddleLeft, ForeColor = Muted });

            list = Add(new ListView { Bounds = new Rectangle(16, 372, 828, 190), View = View.Details, FullRowSelect = true,
                                      ShowItemToolTips = true,
                                      Anchor = Wide | AnchorStyles.Bottom });
            list.Columns.Add("이상화", 116);
            list.Columns.Add("부품", 140);
            list.Columns.Add("_i.prt", 144);
            list.Columns.Add("FEM", 220);
            list.Columns.Add("이상화 내용", 420);
            summary = Add(new Label { Bounds = new Rectangle(16, 570, 456, 110), AutoEllipsis = true, UseMnemonic = false,
                                      Anchor = AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Bottom });
            openLog = AddButton("실행 기록", 608, 598, 112, 34, () => Open(engine.WorkDir));
            openResult = AddButton("결과 폴더", 732, 598, 112, 34, () => Open(ResultFolder()));
            materials = AddButton("FEM 재료 지정", 732, 638, 112, 34, ChooseMaterials);
            view = AddButton("AFM 3D 보기", 608, 638, 112, 34, () => ShowAfm(false));
            heatLoads = AddButton("소자 발열 입력", 484, 638, 112, 34, () => ShowAfm(true));
            materials.Anchor = view.Anchor = heatLoads.Anchor = AnchorStyles.Right | AnchorStyles.Bottom;
            openLog.Anchor = openResult.Anchor = AnchorStyles.Right | AnchorStyles.Bottom;

            DragEnter += (o, e) => e.Effect = !running && Dropped(e) != null ? DragDropEffects.Copy : DragDropEffects.None;
            DragDrop += (o, e) => { if (!running && Dropped(e) != null) SelectInput(Dropped(e)); };
            FormClosing += CloseSafely;
            meter.Begin(settings);
            RefreshState();
            if (file != null)
                Shown += (o, e) => { if (SelectInput(file)) Start(); };
        }

        T Add<T>(T control) where T : Control
        {
            Controls.Add(control);
            return control;
        }

        Button AddButton(string text, int x, int y, int w, int h, Action click)
        {
            var button = Add(new Button { Text = text, Bounds = new Rectangle(x, y, w, h) });
            button.Click += (o, e) => click();
            return button;
        }

        NumericUpDown AddLimit(string text, int x, double value)
        {
            Add(new Label { Text = text, Bounds = new Rectangle(x, 94, 124, 20) });
            return Add(new NumericUpDown { Bounds = new Rectangle(x, 116, 112, 26), DecimalPlaces = 2, Increment = .5M,
                                           Maximum = 100000, Value = (decimal)Math.Max(0, Math.Min(100000, value)) });
        }

        static string Dropped(DragEventArgs e)
        {
            var files = e.Data.GetData(DataFormats.FileDrop) as string[];
            return files != null && files.Length == 1 && files[0].EndsWith(".prt", StringComparison.OrdinalIgnoreCase) ? files[0] : null;
        }

        void Browse()
        {
            using (var dialog = new OpenFileDialog { Title = "조립품 PRT 선택", Filter = "NX 조립품|*.prt" })
                if (dialog.ShowDialog(this) == DialogResult.OK)
                    SelectInput(dialog.FileName);
        }

        bool SelectInput(string file)
        {
            if (!File.Exists(file) || !file.EndsWith(".prt", StringComparison.OrdinalIgnoreCase))
            {
                Say("PRT 파일이 아닙니다. " + file, true);
                return false;
            }
            input = Path.GetFullPath(file);
            drop.Text = input;
            engine = null;
            list.Items.Clear();
            meter.Begin(settings);
            stage.Text = "";
            Say("원본은 그대로 두고, 조립품 옆의 새 폴더에 *_i.prt, FEM, AFM을 저장합니다.", false);
            RefreshState();
            return true;
        }

        bool ChooseRunner()
        {
            using (var dialog = new OpenFileDialog { Title = "NX 설치 폴더의 NXBIN\\run_journal.exe 선택", Filter = "NX 저널 실행기|run_journal.exe" })
            {
                if (dialog.ShowDialog(this) != DialogResult.OK || !Engine.IsRunner(dialog.FileName))
                    return false;
                settings.Runner = dialog.FileName;
            }
            RefreshState();
            return true;
        }

        void ChooseExcluded()
        {
            using (var dialog = new ExcludeWindow(settings.ExcludeRules))
                if (dialog.ShowDialog(this) == DialogResult.OK)
                    settings.ExcludeRules = dialog.Rules;
            RefreshState();
        }

        void Start()
        {
            if (input == null || (!Engine.IsRunner(settings.Runner) && !ChooseRunner()))
                return;
            settings.Hole = (double)hole.Value;
            settings.Blend = (double)blend.Value;
            settings.Engraving = (double)engraving.Value;
            settings.Step = (double)step.Value;
            settings.Exclude = exclude.Checked;
            settings.ShowLive = showLive.Checked;
            settings.MakeFem = fem.Checked;
            settings.MakeAfm = afm.Checked;
            settings.MakeCoupling = coupling.Checked;
            settings.ElementSize = (double)element.Value;
            if (settings.Hole + settings.Blend + settings.Engraving + settings.Step == 0)
            {
                Say("제거할 항목을 하나 이상 0보다 크게 입력하세요.", true);
                return;
            }
            try { settings.Save(); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }

            list.Items.Clear();
            meter.Begin(settings);
            stage.Text = "NX를 시작하는 중입니다. 창 없이 실행됩니다.";
            Say("", false);
            clock = new StageClock();
            var job = engine = new Engine();
            job.Update = p => Post(() => ShowProgress(p));
            if (live != null)
                live.Close();
            live = null;
            // One 3D window at a time.
            Point? place = null;
            if (result != null)
            {
                place = result.Location;
                result.Close();
            }
            if (settings.ShowLive && settings.MakeFem)
            {
                // Closing it does not stop the run.
                var window = live = new LiveWindow(input, settings);
                window.FormClosed += (o, e) => { if (live == window) live = null; };
                job.Live = e => Post(() => { if (live == window) window.Receive(e); });
                if (place != null)
                {
                    window.StartPosition = FormStartPosition.Manual;
                    window.Location = place.Value;
                }
                window.Show();
            }
            running = true;
            RefreshState();
            string file = input;
            new Thread(() =>
            {
                string error = null;
                try { job.Run(file, null, settings); }
                catch (Exception ex) { error = ex.Message; }
                Post(() => Finish(error));
            }) { IsBackground = true }.Start();
        }

        void Post(Action action)
        {
            try { BeginInvoke(action); }
            catch (InvalidOperationException) { }  // The window is already gone.
        }

        void Stop()
        {
            try { engine.Stop(); }
            catch (Exception ex)
            {
                if (!(ex is IOException || ex is UnauthorizedAccessException))
                    throw;
                Say("중지 요청을 저장하지 못했습니다. " + ex.Message, true);
                return;
            }
            stop.Enabled = false;
            Say("중지 요청됨. NX가 현재 작업을 마치면 멈추고, 이미 저장된 부품은 남깁니다.", false);
        }

        void ShowProgress(Progress p)
        {
            meter.ShowProgress(p);
            if (live != null)
                live.ShowProgress(p);
            stage.Text = p.overall + "   |   " + p.stage + "   |   " + clock.Tell(p) + "   |   " + p.file;
        }

        void Finish(string error)
        {
            running = false;
            if (closing)
            {
                Close();
                return;
            }
            stage.Text = "";
            meter.Finish(engine, error);
            foreach (var part in engine.Parts.OrderByDescending(p => p.Problem || p.FemError != ""))
            {
                var row = new ListViewItem(new[] { part.Status, Path.GetFileName(part.Source),
                                                   part.Saved ? Path.GetFileName(part.Output) : "",
                                                   part.FemError != "" ? "실패. " + part.FemError : part.FemInfo, part.Detail });
                row.ToolTipText = part.Source + "\n" + part.Detail + "\n" + part.FemInfo + part.FemError;
                if (part.Problem || part.FemError != "")
                    row.ForeColor = Danger;
                else if (!part.Saved)
                    row.ForeColor = Muted;
                list.Items.Add(row);
            }
            if (error != null)
                Say(error, true);
            else
            {
                string status = engine.Result.status;
                bool good = (status == "ok" || status == "unchanged") && engine.Parts.Any(p => p.Saved) && !engine.FollowUpProblem;
                Say((good ? "완료. " : status == "stopped" ? "" : status == "error" ? "실패. " : "확인 필요. ") + "이상화: " + engine.Result.message + FollowUpText(), !good);
            }
            if (live != null)
                live.Finish(engine, error, summary.Text, summary.ForeColor == Danger);
            RefreshState();
            // Without view data the summary above already says why.
            if (engine.Afm != "" && AfmModel.Exists(ResultFolder()))
                ShowAfm(false);
        }

        string FollowUpText()
        {
            int made = engine.Parts.Count(p => p.Fem != ""), failed = engine.Parts.Count(p => p.FemError != "");
            string text = made + failed == 0 ? "" : "\nFEM " + made + "개 생성" + (failed == 0 ? "" : ", " + failed + "개 실패");
            if (engine.Doubtful != "")
                text += "\n" + engine.Doubtful;
            if (engine.FemError != "")
                text += "\n" + engine.FemError;
            if (engine.Afm != "")
                text += "\n" + Path.GetFileName(engine.Afm) + " 조립 완료, " + engine.AfmInfo;
            if (engine.Sim != "")
                text += "\n" + Path.GetFileName(engine.Sim) + " 생성, " + engine.SimInfo;
            foreach (string error in new[] { engine.AfmError, engine.SimError })
                if (error != "")
                    text += "\n" + error;
            return text;
        }

        string ResultFolder()
        {
            string output = engine == null || engine.Result == null ? null : engine.Result.output;
            if (String.IsNullOrEmpty(output))
                return null;
            return Directory.Exists(output) ? output : Path.GetDirectoryName(output);
        }

        /// <summary>Uses the FEMs of this run, or lets the user pick the result folder of an earlier one.</summary>
        void ChooseMaterials()
        {
            if (!Engine.IsRunner(settings.Runner) && !ChooseRunner())
                return;
            string folder = engine != null && engine.Parts.Any(p => p.Fem != "") ? ResultFolder() : AskFolder("FEM이 있는 결과 폴더 선택");
            if (folder == null)
                return;
            if (Directory.GetFiles(folder, "*_i*.fem").Length == 0)
            {
                Say("이 폴더에는 *_i.fem이 없습니다. " + folder, true);
                return;
            }
            using (var window = new MaterialWindow(folder, settings))
                window.ShowDialog(this);
        }

        string AskFolder(string title)
        {
            using (var dialog = new FolderBrowserDialog { Description = title, ShowNewFolderButton = false,
                                                          SelectedPath = input == null ? "" : Path.GetDirectoryName(input) })
                return dialog.ShowDialog(this) == DialogResult.OK ? dialog.SelectedPath : null;
        }

        /// <summary>Shows the AFM of this run, or of an earlier result folder.</summary>
        void ShowAfm(bool heat)
        {
            // The window of this run is still open, maybe with an unfinished heat table.
            if (result != null && engine != null && engine.Afm != "" && result.From == engine)
            {
                result.Activate();
                if (heat)
                    result.OpenHeat();
                return;
            }
            string folder = engine != null && engine.Afm != "" ? ResultFolder() : AskFolder("AFM이 있는 결과 폴더 선택");
            if (folder == null)
                return;
            // Not owned by this window, so either one can be brought to the front.
            try
            {
                var window = new AfmWindow(AfmModel.Read(folder), settings) { From = engine };
                // It takes the place of the window that showed the run, or of the last result.
                Form before = live != null ? (Form)live : result;
                if (before != null)
                {
                    window.StartPosition = FormStartPosition.Manual;
                    window.Bounds = before.WindowState == FormWindowState.Normal ? before.Bounds : before.RestoreBounds;
                }
                window.FormClosed += (o, e) => { if (result == window) result = null; };
                window.Show();
                if (before != null)
                {
                    if (before.WindowState == FormWindowState.Maximized)
                        window.WindowState = FormWindowState.Maximized;
                    before.Close();
                }
                result = window;
                window.Activate();
                if (heat)
                    window.OpenHeat();
            }
            catch (Exception ex)
            {
                if (!(ex is IOException || ex is UnauthorizedAccessException || ex is FormatException))
                    throw;
                Say(ex.Message, true);
            }
        }

        static void Open(string folder)
        {
            Process.Start(new ProcessStartInfo(folder) { UseShellExecute = true });
        }

        void Say(string text, bool problem)
        {
            summary.Text = text;
            summary.ForeColor = problem ? Danger : Ink;
        }

        void RefreshState()
        {
            runner.Text = Engine.IsRunner(settings.Runner) ? "NX   " + settings.Runner : "NX를 찾지 못했습니다. [NX 경로]에서 run_journal.exe를 선택하세요.";
            foreach (Control c in new Control[] { browse, chooseRunner, hole, blend, engraving, step, exclude, showLive, fem })
                c.Enabled = !running;
            excludeList.Enabled = !running && exclude.Checked;
            var off = settings.ExcludeRules.Where(r => !r.On).Select(r => r.Label).ToList();
            excluded.Text = !exclude.Checked ? "모든 부품을 처리합니다" :
                String.Join(", ", settings.ExcludeRules.Where(r => r.On).Select(r => r.Label).Except(new[] { "M3 ~ M12", "Washer" })) + (off.Count == 0 ? "" : "   (제외 안 함: " + String.Join(", ", off) + ")");
            afm.Enabled = element.Enabled = !running && fem.Checked;
            coupling.Enabled = afm.Enabled && afm.Checked;
            start.Enabled = !running && input != null;
            start.BackColor = start.Enabled ? Accent : Color.FromArgb(200, 210, 214);
            stop.Enabled = running;
            materials.Enabled = view.Enabled = heatLoads.Enabled = !running;
            openResult.Enabled = !running && ResultFolder() != null;
            openLog.Enabled = !running && engine != null && engine.WorkDir != null;
        }

        void CloseSafely(object sender, FormClosingEventArgs e)
        {
            if (!running || e.CloseReason != CloseReason.UserClosing)
                return;
            // Never abandon a running NX process. Close once the journal has stopped.
            e.Cancel = true;
            if (closing || MessageBox.Show(this, "작업이 진행 중입니다. 중지하고 닫을까요?\nNX가 현재 작업을 마친 뒤 창이 닫힙니다.",
                                           Text, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes)
                return;
            if (!running)
            {
                e.Cancel = false;
                return;
            }
            closing = true;
            Stop();
        }
    }
}
