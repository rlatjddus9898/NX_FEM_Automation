using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

namespace AssyIdealizer
{
    class MainWindow : Form
    {
        static readonly Color Ink = Color.FromArgb(28, 46, 66), Muted = Color.FromArgb(94, 110, 128),
                              Accent = Color.FromArgb(0, 122, 112), Trouble = Color.FromArgb(60, 72, 88);
        const AnchorStyles Wide = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
        const AnchorStyles TopRight = AnchorStyles.Top | AnchorStyles.Right;

        readonly Settings settings = Settings.Load();
        readonly Label excluded, drop, runner, stage, summary;
        readonly NumericUpDown hole, blend, engraving, step, element, workers;
        readonly CheckBox showLive;
        readonly TextBox boards;
        /// <summary>The settings with the list of the parts, and the 3D page: LivePage during a run, then AfmPage.</summary>
        readonly Panel setup, pages;
        readonly Button showSetup, show3D;
        readonly Label news;
        LivePage live;
        Control page;
        StageClock clock;
        readonly CheckBox exclude, fem, afm, coupling;
        readonly Button excludeList, browse, chooseRunner, start, stop, openResult, openLog, materials, view, heatLoads, saveTest;
        readonly StepBars meter;
        readonly ListView list;
        string input;
        Engine engine;
        /// <summary>Changes the SIM for the 3D page. The engine of the last run stays.</summary>
        Engine worker;
        bool running, closing;

        public MainWindow(string file)
        {
            Text = "조립품 일괄 이상화·FEM·AFM " + Program.Version;
            Font = new Font("Malgun Gothic", 9f);
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            ClientSize = new Size(1180, 740);
            MinimumSize = new Size(1196, 600);
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.White;
            ForeColor = Ink;
            AllowDrop = true;

            // Everything happens in this one window. The bar at the top stays, the page below it changes.
            const int Bar = 44;
            pages = new Panel { Bounds = new Rectangle(0, Bar, 1180, 696), Anchor = Wide | AnchorStyles.Bottom };
            setup = new Panel { Size = new Size(860, 688) };
            var bar = new Panel { Bounds = new Rectangle(0, 0, 1180, Bar), Anchor = Wide, BackColor = Color.FromArgb(236, 244, 246) };
            Controls.AddRange(new Control[] { pages, bar });
            showSetup = Tab(bar, "설정과 목록", 16, () => ShowPage(setup));
            show3D = Tab(bar, "3D 화면", 142, () => ShowPage(page));
            news = new Label { Bounds = new Rectangle(276, 8, 776, 28), Anchor = Wide, AutoEllipsis = true, UseMnemonic = false, TextAlign = ContentAlignment.MiddleLeft, ForeColor = Muted };
            stop = new Button { Text = "중지", Bounds = new Rectangle(1060, 7, 104, 30), Anchor = TopRight };
            stop.Click += (o, e) => Stop();
            bar.Controls.AddRange(new Control[] { news, stop });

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
            showLive = Add(new CheckBox { Text = "실행 중 3D 표시", Bounds = new Rectangle(712, 116, 134, 24), Checked = settings.ShowLive });
            exclude = Add(new CheckBox { Text = "체결류 제외 (M3~M12, Washer + 다음 규칙)", Bounds = new Rectangle(16, 150, 286, 24), Checked = settings.Exclude });
            excludeList = AddButton("제외 목록", 304, 148, 92, 28, ChooseExcluded);
            Add(new Label { Text = "PCB 이름 문구", Bounds = new Rectangle(552, 153, 88, 20), Anchor = TopRight });
            boards = Add(new TextBox { Text = settings.BoardWords, Bounds = new Rectangle(644, 149, 200, 26), Anchor = TopRight });
            boards.TextChanged += (o, e) => settings.BoardWords = boards.Text;
            new ToolTip { AutoPopDelay = 15000 }.SetToolTip(boards, "이름에 이 문구가 들어 있는 판 모양 부품을 PCB로 봅니다. 쉼표로 나눕니다.\n소자의 바닥면은 가장 가까운 PCB 쪽 면이고, PCB와 PCB 사이에는 커플링을 만들지 않습니다.");
            excluded = Add(new Label { Bounds = new Rectangle(404, 150, 140, 24), Anchor = Wide, AutoEllipsis = true, UseMnemonic = false,
                                       TextAlign = ContentAlignment.MiddleLeft, ForeColor = Muted });
            exclude.CheckedChanged += (o, e) => RefreshState();
            fem = Add(new CheckBox { Text = "모든 _i.prt에 FEM 생성 (Space Systems Thermal, TET)", Bounds = new Rectangle(16, 180, 340, 24),
                                     Checked = settings.MakeFem });
            afm = Add(new CheckBox { Text = "최상위 AFM 조립", Bounds = new Rectangle(362, 180, 122, 24), Checked = settings.MakeAfm });
            coupling = Add(new CheckBox { Text = "열 커플링 (SIM)", Bounds = new Rectangle(488, 180, 118, 24), Checked = settings.MakeCoupling });
            new ToolTip { AutoPopDelay = 15000 }.SetToolTip(coupling, Coupling.NameRule);
            Add(new Label { Text = "요소 크기", Bounds = new Rectangle(608, 183, 74, 20) });
            element = Add(new NumericUpDown { Bounds = new Rectangle(684, 180, 68, 26), DecimalPlaces = 1, Maximum = 100000,
                                              Value = (decimal)Math.Max(0, Math.Min(100000, settings.ElementSize)) });
            Add(new Label { Text = "mm, 0은 자동", Bounds = new Rectangle(756, 183, 100, 20), ForeColor = Muted });
            fem.CheckedChanged += (o, e) => RefreshState();
            afm.CheckedChanged += (o, e) => RefreshState();

            if (!Engine.IsRunner(settings.Runner))
                settings.Runner = Engine.FindRunner();
            runner = Add(new Label { Bounds = new Rectangle(16, 220, 500, 24), Anchor = Wide, ForeColor = Muted,
                                     TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true, UseMnemonic = false });
            Add(new Label { Text = "동시에 켤 NX", Bounds = new Rectangle(530, 223, 88, 20), Anchor = TopRight });
            workers = Add(new NumericUpDown { Bounds = new Rectangle(620, 219, 48, 26), Minimum = 1, Maximum = Settings.MostWorkers, Anchor = TopRight,
                                              Value = Math.Max(1, Math.Min(Settings.MostWorkers, settings.Workers)) });
            Add(new Label { Text = "개", Bounds = new Rectangle(672, 223, 30, 20), Anchor = TopRight });
            new ToolTip { AutoPopDelay = 15000 }.SetToolTip(workers, "이상화와 FEM 생성을 나눠서 합니다. 부품이 이보다 적으면 부품 수만큼만 켭니다.\n메모리나 라이선스가 모자라 멈춘 NX의 부품은 남은 NX가 다시 처리합니다.");
            chooseRunner = AddButton("NX 경로", 740, 218, 104, 28, () => ChooseRunner());
            chooseRunner.Anchor = TopRight;

            start = AddButton("실행", 16, 256, 828, 40, Start);
            start.Anchor = Wide;
            start.BackColor = Accent;
            start.ForeColor = Color.White;
            start.FlatStyle = FlatStyle.Flat;
            start.Font = new Font(Font.FontFamily, 11f, FontStyle.Bold);

            meter = Add(new StepBars { Bounds = new Rectangle(16, 304, 828, 36), Anchor = Wide });
            stage = Add(new Label { Bounds = new Rectangle(16, 344, 828, 24), Anchor = Wide, AutoEllipsis = true, UseMnemonic = false,
                                    TextAlign = ContentAlignment.MiddleLeft, ForeColor = Muted });

            list = Add(new ListView { Bounds = new Rectangle(16, 372, 828, 190), View = View.Details, FullRowSelect = true,
                                      ShowItemToolTips = true,
                                      Anchor = Wide | AnchorStyles.Bottom });
            list.Columns.Add("FEM", 80);
            list.Columns.Add("부품", 260);
            list.Columns.Add("_i.prt", 260);
            list.Columns.Add("메시", 240);
            summary = Add(new Label { Bounds = new Rectangle(16, 570, 456, 110), AutoEllipsis = true, UseMnemonic = false,
                                      Anchor = AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Bottom });
            openLog = AddButton("실행 기록", 608, 598, 112, 34, () => Open(engine.WorkDir));
            openResult = AddButton("결과 폴더", 732, 598, 112, 34, () => Open(ResultFolder()));
            materials = AddButton("FEM 재료 지정", 732, 638, 112, 34, () => ChooseMaterials(engine != null && engine.Parts.Any(p => p.Fem != "") ? ResultFolder() : AskFolder("FEM이 있는 결과 폴더 선택")));
            view = AddButton("이전 결과 열기", 608, 638, 112, 34, () => OpenAfm(AskFolder("AFM이 있는 결과 폴더 선택")));
            heatLoads = AddButton("소자 발열 입력", 484, 638, 112, 34, () => OnPage(p => p.OpenHeat()));
            saveTest = AddButton("SIM 저장 시험", 484, 598, 112, 34, TestSave);
            saveTest.Anchor = AnchorStyles.Right | AnchorStyles.Bottom;
            new ToolTip { AutoPopDelay = 15000 }.SetToolTip(saveTest, "NX에서 SIM을 저장할 때 NX가 꺼지면 누르세요.\n복사본으로 저장을 반복해 어떤 항목 때문인지 가려내고 NX 로그를 모읍니다.");
            materials.Anchor = view.Anchor = heatLoads.Anchor = AnchorStyles.Right | AnchorStyles.Bottom;
            openLog.Anchor = openResult.Anchor = AnchorStyles.Right | AnchorStyles.Bottom;

            DragEnter += (o, e) => e.Effect = !running && Dropped(e) != null ? DragDropEffects.Copy : DragDropEffects.None;
            DragDrop += (o, e) => { if (!running && Dropped(e) != null) SelectInput(Dropped(e)); };
            FormClosing += CloseSafely;
            meter.Begin(settings);
            pages.Controls.Add(setup);
            setup.Dock = DockStyle.Fill;
            ShowPage(setup);
            RefreshState();
            Rectangle screen = Screen.PrimaryScreen.WorkingArea;
            // The tree and the 3D view get as much room as the screen has.
            Size = new Size(Math.Min(Math.Max(Width, 1600), screen.Width), Math.Min(Math.Max(Height, 960), screen.Height));
            if (file != null)
                Shown += (o, e) => { if (SelectInput(file)) Start(); };
        }

        T Add<T>(T control) where T : Control
        {
            setup.Controls.Add(control);
            return control;
        }

        static Button Tab(Control bar, string text, int x, Action click)
        {
            var button = new Button { Text = text, Bounds = new Rectangle(x, 7, 120, 30), FlatStyle = FlatStyle.Flat };
            button.FlatAppearance.BorderColor = Accent;
            button.Click += (o, e) => click();
            bar.Controls.Add(button);
            return button;
        }

        void ShowPage(Control wanted)
        {
            wanted.Visible = true;
            wanted.BringToFront();
            news.Visible = !(wanted is LivePage); // It has its own headline.
            foreach (Control other in pages.Controls)
                if (other != wanted)
                    other.Visible = false;
            foreach (Button button in new[] { showSetup, show3D })
            {
                bool here = (button == showSetup) == (wanted == setup);
                button.BackColor = here ? Accent : Color.White;
                button.ForeColor = here ? Color.White : Ink;
            }
        }

        /// <summary>Puts a new 3D page in the place of the old one.</summary>
        void Replace(Control next)
        {
            Control old = page;
            page = next;
            if (next != null)
            {
                pages.Controls.Add(next);
                next.Dock = DockStyle.Fill;
                ShowPage(next);
            }
            else
                ShowPage(setup);
            if (old != null)
                old.Dispose();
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
            settings.Workers = (int)workers.Value;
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
            live = null;
            if (settings.ShowLive && settings.MakeFem)
            {
                var view = live = new LivePage(settings);
                string top = Path.GetFileName(input);
                view.Times = job.Times;
                view.CanSkip = part => job.CanSkip && !part.Equals(top, StringComparison.OrdinalIgnoreCase);
                view.Skip = SkipPart;
                job.Live = e => Post(() => { if (live == view) view.Receive(e); });
            }
            Replace(live);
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
            try { (worker ?? engine).Stop(); }
            catch (Exception ex)
            {
                if (!(ex is IOException || ex is UnauthorizedAccessException))
                    throw;
                Say("중지 요청을 저장하지 못했습니다. " + ex.Message, true);
                return;
            }
            stop.Enabled = false;
            if (worker != null)
            {
                news.Text = "중지 요청됨. NX가 현재 작업을 마치면 멈춥니다.";
                return;
            }
            Say("중지 요청됨. NX가 현재 작업을 마치면 멈추고, 이미 저장된 부품은 남깁니다.", false);
        }

        void SkipPart(string part)
        {
            bool always;
            using (var dialog = new SkipWindow(part, settings.Exclude))
            {
                if (dialog.ShowDialog(this) != DialogResult.OK)
                    return;
                always = dialog.Always;
            }
            try
            {
                // The run went on behind the question.
                if (!running || !engine.Skip(part))
                {
                    MessageBox.Show(this, "AFM 조립이 시작되어 건너뛸 수 없습니다. " + part, "부품 건너뛰기", MessageBoxButtons.OK, MessageBoxIcon.Information);
                    return;
                }
                live.TakeOut(part);
                if (!always)
                    return;
                ExcludeRule rule = ExcludeRule.Exact(Path.GetFileNameWithoutExtension(part));
                settings.ExcludeRules = settings.ExcludeRules.Where(r => r.Words != rule.Words).Concat(new[] { rule }).ToList();
                settings.Save();
                RefreshState();
            }
            catch (Exception ex)
            {
                if (!(ex is IOException || ex is UnauthorizedAccessException))
                    throw;
                MessageBox.Show(this, "저장하지 못했습니다. " + ex.Message, "부품 건너뛰기", MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
        }

        void ShowProgress(Progress p)
        {
            meter.ShowProgress(p);
            if (live != null)
                live.ShowProgress(p);
            stage.Text = p.overall + "   |   " + p.stage + "   |   " + clock.Tell(p) + "   |   " + p.file;
            news.Text = p.overall + "   " + p.stage;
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
            foreach (var part in engine.Parts.OrderBy(p => Array.IndexOf(new[] { "미생성", "생성", "제외", "해당 없음" }, settings.MakeFem ? p.FemState : "")))
            {
                string made = settings.MakeFem ? part.FemState : "사용 안 함", mesh = part.Fem == "" ? "" : Regex.Match(part.FemInfo, @"^.*?요소 [\d,]+개").Value;
                list.Items.Add(new ListViewItem(new[] { made, Path.GetFileName(part.Source), part.Saved ? Path.GetFileName(part.Output) : "", mesh }) {
                    ToolTipText = part.Source, ForeColor = made == "생성" ? Accent : made == "미생성" ? Ink : Muted });
            }
            if (error != null)
                Say(error, true);
            else
                Say((engine.Result.status == "stopped" ? "중지했습니다. " : engine.Parts.Any(p => p.Saved) ? "완료. " : engine.Result.message + " ") + FollowUpText(), engine.FollowUpProblem);
            if (live != null)
                live.Finish(engine, error, summary.Text, summary.ForeColor == Trouble);
            RefreshState();
            // Without view data the summary above already says why.
            if (engine.Afm != "" && AfmModel.Exists(ResultFolder()))
                OpenAfm(ResultFolder());
        }

        /// <summary>Several starts of NX, on copies of the result.</summary>
        void TestSave()
        {
            string folder = page is AfmPage ? ((AfmPage)page).Folder : AskFolder("SIM이 있는 결과 폴더 선택");
            if (folder == null || (!Engine.IsRunner(settings.Runner) && !ChooseRunner()))
                return;
            var tester = new Engine { Update = p => Post(() => Say(p.overall + "\n" + p.stage, false)) };
            Work(tester);
            new Thread(() => {
                string text;
                try { text = tester.TestSave(folder, settings.Runner) + "\n기록과 NX 로그: 결과 폴더의 " + Engine.SaveTestFolder; }
                catch (Exception ex) { text = ex.Message; }
                Post(() => {
                    Say(text, false);
                    Work(null);
                });
            }) { IsBackground = true }.Start();
        }

        /// <summary>The 3D page has started to change the SIM, or has finished (null).</summary>
        void Work(Engine now)
        {
            worker = now;
            running = now != null;
            if (!running && closing)
                Close();
            else
                RefreshState();
        }

        string FollowUpText()
        {
            int made = engine.Parts.Count(p => p.Fem != ""), without = engine.Parts.Count(p => p.FemState == "미생성");
            string text = !settings.MakeFem ? "_i.prt " + engine.Parts.Count(p => p.Saved) + "개 저장" : "FEM " + made + "개 생성" + (without == 0 ? "" : ", " + without + "개 미생성");
            if (engine.HoleInfo != "")
                text += "\n" + engine.HoleInfo;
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
            if (engine.WorkerInfo != "")
                text += "\n" + engine.WorkerInfo;
            if (engine.Times.Short() != "")
                text += "\n" + engine.Times.Short();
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
        void ChooseMaterials(string folder)
        {
            if (folder == null || (!Engine.IsRunner(settings.Runner) && !ChooseRunner()))
                return;
            if (Directory.GetFiles(folder, "*_i*.fem").Length == 0)
            {
                Say("이 폴더에는 _i.prt로 만든 FEM이 없습니다. " + folder, true);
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

        /// <summary>Uses the AFM on the 3D page, or lets the user pick an earlier result.</summary>
        void OnPage(Action<AfmPage> action)
        {
            if (page is AfmPage)
                ShowPage(page);
            else if (!OpenAfm(AskFolder("AFM이 있는 결과 폴더 선택")))
                return;
            action((AfmPage)page);
        }

        bool OpenAfm(string folder)
        {
            if (folder == null)
                return false;
            try
            {
                var next = new AfmPage(AfmModel.Read(folder), settings);
                next.Reload = () => OpenAfm(folder) ? (AfmPage)page : null;
                next.Working = Work;
                next.News = text => { news.Text = text; news.ForeColor = Muted; };
                next.Materials = () => ChooseMaterials(folder);
                var shown = page as AfmPage;
                ViewTools before = live != null ? live.Tools : shown != null && shown.Folder == next.Folder ? shown.Tools : null;
                pages.Controls.Add(next); // The camera depends on the size.
                next.Dock = DockStyle.Fill;
                if (before != null)
                    next.Tools.TakeOver(before);
                live = null;
                Replace(next);
                RefreshState();
                return true;
            }
            catch (Exception ex)
            {
                if (!(ex is IOException || ex is UnauthorizedAccessException || ex is FormatException))
                    throw;
                Say(ex.Message, true);
                return false;
            }
        }

        static void Open(string folder)
        {
            Process.Start(new ProcessStartInfo(folder) { UseShellExecute = true });
        }

        void Say(string text, bool problem)
        {
            text = text.Replace("실패", "미완료");
            summary.Text = text;
            summary.ForeColor = problem ? Trouble : Ink;
            news.Text = text.Split('\n')[0];
            news.ForeColor = problem ? Trouble : Muted;
        }

        void RefreshState()
        {
            runner.Text = Engine.IsRunner(settings.Runner) ? "NX   " + settings.Runner : "NX를 찾지 못했습니다. [NX 경로]에서 run_journal.exe를 선택하세요.";
            foreach (Control c in new Control[] { browse, chooseRunner, hole, blend, engraving, step, exclude, showLive, fem, workers })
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
            show3D.Enabled = page != null;
            materials.Enabled = view.Enabled = heatLoads.Enabled = saveTest.Enabled = !running;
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
