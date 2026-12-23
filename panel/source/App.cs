using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Linq;
using System.IO;
using System.Text;
using System.Threading;
using System.Globalization;
using System.Collections.Generic;
using System.Windows.Forms;
using System.Runtime.InteropServices;
using System.Reflection;

[assembly:AssemblyTitle("Panel")]
[assembly:AssemblyProduct("Panel | NX 2007")]
[assembly:AssemblyDescription("Panel CAD inspection, approval and swept thermal mesh")]
[assembly:AssemblyVersion("0.99.4.0")]
[assembly:AssemblyFileVersion("0.99.4.0")]
namespace PanelCore
{
class Entry
{
    [STAThread]
    static int Main(string[] args)
    {
        CultureInfo.DefaultThreadCurrentCulture = CultureInfo.InvariantCulture;
        Thread.CurrentThread.CurrentCulture = CultureInfo.InvariantCulture;
#if PANEL_TESTS
        if (args.Length > 0 && args[0] == "--self-test")
        {
            string dir = args.Length > 1 ? Path.GetFullPath(args[1]) : Flow.Fresh(Path.GetTempPath(), "PanelLab");
            if (Directory.Exists(dir) && Directory.GetFileSystemEntries(dir).Length > 0)
                return 4;
            try
            {
                Tests.Run(dir, Console.WriteLine);
                Flow.TestGuard(dir, t =>
                                    {
                                        File.AppendAllText(Path.Combine(dir, "test.txt"), t + Environment.NewLine,
                                                           Encoding.UTF8);
                                        Console.WriteLine(t);
                                    });
                return 0;
            }
            catch (Exception e)
            {
                File.WriteAllText(Path.Combine(dir, "failed.txt"), e.ToString());
                Console.Error.WriteLine(e);
                return 1;
            }
        }
#endif
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        bool single;
        using (var mutex = new Mutex(true, "Panel_v09_main", out single))
        {
            if (!single)
            {
                MessageBox.Show("이미 실행 중인 Panel 창을 사용하십시오.");
                return 2;
            }
            try
            {
                Application.ThreadException += (o, e) =>
                { MessageBox.Show(e.Exception.Message, "Panel"); };
                ResultPaths.Start();
                var form = new Home();
                if(args.Length==1 && args[0].EndsWith(".nxcmp",StringComparison.OrdinalIgnoreCase) && File.Exists(args[0]))
                    form.Shown += (o,e)=>form.LoadSavedComparison(Path.GetFullPath(args[0]));
                else if (args.Length == 1 && args[0].EndsWith(".prt", StringComparison.OrdinalIgnoreCase) && File.Exists(args[0]))
                    form.Shown += (o,e) => form.OpenInput(Path.GetFullPath(args[0]));
                Application.Run(form);
            }
            catch (Exception e)
            {
                MessageBox.Show(e.Message, "Panel 시작 실패");
                return 1;
            }
            finally { ResultPaths.End(); }
        }
        return 0;
    }
}
class Brand : Panel
{
    public Brand()
    {
        DoubleBuffered = true;
        BackColor = Home.Navy;
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        var g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        for (int i = 2; i >= 0; i--)
        {
            int y = 14 + 9 * i;
            using (var brush = new SolidBrush(new[] {
                       Color.FromArgb(121, 226, 224), Color.FromArgb(31, 157, 190), Color.FromArgb(65, 112, 185)
                   }[i])) g.FillPolygon(brush, new[] { new Point(23, y + 9), new Point(41, y), new Point(59, y + 9),
                                                       new Point(41, y + 18) });
        }
    }
}
partial class Home : Form
{
    public static Color Navy = Color.FromArgb(17, 36, 61), Blue = Color.FromArgb(21, 94, 177),
                        Teal = Color.FromArgb(0, 116, 116), Paper = Color.FromArgb(241, 245, 249),
                        Line = Color.FromArgb(211, 222, 232), Ink = Color.FromArgb(27, 51, 76),
                        Muted = Color.FromArgb(84, 105, 124);
    public static string FontName =
        Environment.OSVersion.Platform == PlatformID.Win32NT ? "Malgun Gothic" : "Noto Sans CJK KR";
    public static Font Ft(float size, bool bold = false)
    {
        return new Font(FontName, size, bold ? FontStyle.Bold : FontStyle.Regular, GraphicsUnit.Point);
    }
    DataStore data;
    Settings s
    {
        get {
            return data.Config;
        }
    }
    ListView queue = new ListView();
    TextBox status = new TextBox(), info = new TextBox();
    Label count, tip;
    Panel blank;
    TabControl tabs;
    PropertyGrid properties = new PropertyGrid();
    Button run, all, inspect, approve, stop, mesh, readFem, stopFem, runCad, deleteSelected;
    CheckBox filter;
    List<Control> lockable = new List<Control>();
    ProgressBar progress = new ProgressBar();
    Flow current;
    bool busy;
    System.Windows.Forms.Timer poll = new System.Windows.Forms.Timer { Interval = 4000 };
    public static Label L(Control parent, string text, int x, int y, int w, int h, Font font, Color color)
    {
        var a =
            new Label { Text = text,        Bounds = new Rectangle(x, y, w, h), Font = font,
                        ForeColor = color,  BackColor = Color.Transparent,      TextAlign = ContentAlignment.MiddleLeft,
                        AutoEllipsis = true };
        parent.Controls.Add(a);
        return a;
    }
    public static Button B(Control parent, string title, int x, int y, int w, Action click, Color? color = null,
                           int h = 33)
    {
        var b = new Button { Text = title,
                             Bounds = new Rectangle(x, y, w, h),
                             BackColor = color ?? Color.White,
                             ForeColor = color.HasValue ? Color.White : Ink,
                             FlatStyle = FlatStyle.Flat,
                             Font = Ft(9, true),
                             Cursor = Cursors.Hand,
                             UseVisualStyleBackColor = false };
        if (color.HasValue)
            b.EnabledChanged += (o, e) => b.BackColor = b.Enabled ? color.Value : Color.FromArgb(221, 230, 238);
        b.FlatAppearance.BorderSize = color.HasValue ? 0 : 1;
        b.FlatAppearance.BorderColor = Line;
        b.Click += (o, e) =>
        {
            try
            {
                click();
            }
            catch (Exception ex)
            {
                MessageBox.Show(ex.Message, "Panel", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        };
        parent.Controls.Add(b);
        return b;
    }
    Button Btn(Control p, string t, int x, int y, int w, Action a, Color? c = null)
    {
        Button b = B(p, t, x, y, w, a, c);
        lockable.Add(b);
        return b;
    }
    Panel Box(Control host, int x, int y, int w, int h)
    {
        var p = new Panel { Bounds = new Rectangle(x, y, w, h), BackColor = Color.White };
        host.Controls.Add(p);
        return p;
    }
    public Home()
    {
        data = new DataStore();
        data.Config.LargestMesh = true;
        data.Config.AutoFem = false;
        Text = "Panel 0.99.4";
        BackColor = Paper;
        ForeColor = Ink;
        Font = Ft(9);
        StartPosition = FormStartPosition.CenterScreen;
        AutoScaleMode = AutoScaleMode.None;
        ClientSize = new Size(1380, 842);
        MinimumSize = new Size(1090, 705);
        AllowDrop = true;
        if (Environment.OSVersion.Platform == PlatformID.Win32NT)
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        if (Screen.PrimaryScreen.WorkingArea.Height < 890 || Screen.PrimaryScreen.WorkingArea.Width < 1400)
            WindowState = FormWindowState.Maximized;
        var header = new Brand { Dock = DockStyle.Top, Height = 64 };
        workspace = new Panel { Size=ClientSize, Dock=DockStyle.Fill };
        Controls.Add(workspace);
        workspace.Controls.Add(header);
        L(header, "Panel", 74, 5, 178, 34, Ft(17, true), Color.White);
        L(header, "THERMAL  /  NX 2007", 76, 35, 200, 20, Ft(8, true), Color.FromArgb(155, 198, 224));
        Btn(header,"‹   이상화 비교",264,15,138,()=>OpenDesk(Selected().FirstOrDefault()),Blue);
        L(header,"고급 작업 관리",430,15,152,33,Ft(11,true),Color.White);
        var quick = Btn(header, "FEM 생성", ClientSize.Width - 170, 13, 146, () => { OpenDesk(One()); PrimaryFem(); }, Teal);
        quick.Anchor = AnchorStyles.Top | AnchorStyles.Right;
        var left = Box(workspace, 16, 80, 912, ClientSize.Height - 96);
        left.BackColor = Paper;
        left.Anchor = AnchorStyles.Top | AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;
        var side = Box(workspace, 944, 80, 370, ClientSize.Height - 96);
        side.Anchor = AnchorStyles.Right | AnchorStyles.Top | AnchorStyles.Bottom;
        left.Width = ClientSize.Width - 418;
        side.Left = ClientSize.Width - side.Width - 16;
        L(side, "실행 설정", 14, 6, 135, 32, Ft(12, true), Ink);
        Btn(side, "불러오기", 188, 7, 80, LoadConfig);
        Btn(side, "내보내기", 274, 7, 84, SaveConfig);
        L(side, "두께·물성은 설계값 사용   ·   블렌드 반경 제한 없음", 15, 44, 337, 24, Ft(9), Muted);
        properties.SelectedObject = s;
        properties.SetBounds(12, 76, 346, side.Height - 171);
        properties.ToolbarVisible = false;
        properties.HelpVisible = true;
        properties.PropertySort = PropertySort.Categorized;
        properties.Font = Ft(9);
        properties.LineColor = Paper;
        properties.ViewForeColor = Ink;
        properties.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Bottom;
        side.Controls.Add(properties);
        lockable.Add(properties);
        properties.PropertyValueChanged += (o, e) =>
        {
            data.Save();
            Ready();
        };
        var fo = Btn(side, "입력별 결과 폴더 열기", 12, side.Height - 84, 346, () =>
        {
            var job = One();
            string root = ResultPaths.Root(job);
            if (Directory.Exists(root)) ShowPath(root);
            else if (Directory.Exists(job.Folder)) ShowPath(job.Folder);
            else ShowPath(Path.GetDirectoryName(job.Source));
        });
        fo.Anchor = AnchorStyles.Bottom | AnchorStyles.Left;
        tip = L(side, "", 14, side.Height - 49, 340, 43, Ft(8), Muted);
        tip.Anchor = AnchorStyles.Left | AnchorStyles.Bottom;
        var top = Box(left, 0, 0, left.Width, 48);
        top.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
        Btn(top, "＋  PRT 추가", 8, 7, 113, () => Pick(false), Blue);
        Btn(top, "I_PRT 추가", 127, 7, 114, () => Pick(true));
        deleteSelected = Btn(top, "선택 삭제", 247, 7, 115, Remove);
        deleteSelected.ForeColor = Color.FromArgb(170, 49, 49);
        deleteSelected.FlatAppearance.BorderColor = Color.FromArgb(231, 191, 191);
        filter = new CheckBox { Text = "승인만 보기", Bounds = new Rectangle(377, 8, 117, 32), ForeColor = Ink };
        filter.CheckedChanged += (o, e) => DrawList();
        top.Controls.Add(filter);
        count = L(top, "", top.Width - 250, 9, 236, 28, Ft(9, true), Teal);
        count.TextAlign = ContentAlignment.MiddleRight;
        count.Anchor = AnchorStyles.Top | AnchorStyles.Right;
        var table = Box(left, 0, 50, left.Width, left.Height - 441);
        table.Anchor = AnchorStyles.Top | AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;
        queue.View = System.Windows.Forms.View.Details;
        queue.FullRowSelect = true;
        queue.HideSelection = false;
        queue.MultiSelect = true;
        queue.BorderStyle = BorderStyle.None;
        queue.ShowItemToolTips = true;
        queue.Dock = DockStyle.Fill;
        queue.Font = Ft(9);
        queue.Columns.Add("파일", 202);
        queue.Columns.Add("검토 상태", 110);
        queue.Columns.Add("I_PRT · SHA-256", 136);
        queue.Columns.Add("실행 기록", 385);
        var im = new ImageList { ImageSize = new Size(1, 32) };
        queue.SmallImageList = im;
        table.Controls.Add(queue);
        table.Resize += (o, e) => queue.Columns[3].Width = Math.Max(176, table.Width - 474);
        blank = Box(table, 2, 33, table.Width - 4, table.Height - 34);
        blank.Anchor = AnchorStyles.Top | AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;
        blank.BringToFront();
        Label msg =
            L(blank, "PRT 또는 I_PRT를 이곳에 놓으세요", 4, 0, blank.Width - 8, blank.Height - 29, Ft(13, true), Ink);
        msg.TextAlign = ContentAlignment.MiddleCenter;
        msg.Anchor = AnchorStyles.Top | AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;
        var note = L(blank, "저장된 I_PRT를 선택하고 [FEM 생성]을 누르세요.", 4,
                     blank.Height / 2 + 2, blank.Width - 8, 34, Ft(9), Muted);
        note.TextAlign = ContentAlignment.MiddleCenter;
        blank.Resize += (o, e) => note.Top = blank.Height / 2 + 2;
        note.Anchor = AnchorStyles.Left | AnchorStyles.Right;
        queue.SelectedIndexChanged += (o, e) => UpdateButtons();
        queue.KeyDown += (o, e) =>
        {
            if (busy)
                return;
            if (e.KeyData == Keys.Delete)
            {
                e.SuppressKeyPress = true;
                deleteSelected.PerformClick();
            }
            if (e.KeyData == (Keys.Control | Keys.A))
            {
                e.SuppressKeyPress = true;
                SelectVisible();
            }
        };
        var menu = new ContextMenuStrip();
        var selectAll = menu.Items.Add("표시된 항목 전체 선택     Ctrl+A", null, (o,e) => SelectVisible());
        var deleteItem = menu.Items.Add("선택 삭제…                       Del", null, (o,e) => deleteSelected.PerformClick());
        menu.Opening += (o,e) =>
        {
            e.Cancel = busy;
            selectAll.Enabled = queue.Items.Count > 0;
            deleteItem.Enabled = deleteSelected.Enabled;
        };
        queue.ContextMenuStrip = menu;
        queue.DoubleClick += (o, e) =>
        {
            if (Selected().Count != 0)
                ShowPath(One().Folder);
        };
        var ops = Box(left, 0, left.Height - 380, left.Width, 174);
        ops.Anchor = AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Bottom;
        Phase(ops, "01   CAD", 11);
        Phase(ops, "02   검토", 64);
        Phase(ops, "03   FEM", 117);
        inspect = Btn(ops, "형상 분석", 106, 12, 98, () => Batch("scan"));
        runCad = Btn(ops, "이상화 / 재실행", 211, 12, 133, () => Batch("cad"), Blue);
        stop = B(ops, "중지", 351, 12, 62, Stop);
        Btn(ops, "원본 열기", 420, 12, 90, () => View(One().Source));
        Btn(ops, "전후 비교", 627, 12, 89, Compare);
        Btn(ops, "분석 로그", 723, 12, 99, () => ShowPath(File.Exists(One().Review) ? One().Review : One().PreviewReport));
        approve = Btn(ops, "선택 승인", 106, 65, 98, () => State("Approved"), Teal);
        Btn(ops, "승인 취소", 211, 65, 98, () => State("Pending"));
        Btn(ops, "반려", 316, 65, 72, () => State("Rejected"));
        Btn(ops, "재작업", 395, 65, 83, () => State("Rework"));
        Btn(ops, "수정 I_PRT 연결", 485, 65, 135, Reattach);
        Btn(ops, "작업 폴더", 627, 65, 98, () => ShowPath(One().Folder));
        Btn(ops, "완료 확인", 732, 65, 90, ConfirmFem);
        mesh = Btn(ops, "BDF 검증", 106, 118, 98, () => Batch("mesh"));
        run = Btn(ops, "선택 FEM 생성", 211, 118, 128, () => Batch("fem"), Blue);
        all = Btn(ops, "일괄 FEM 생성", 346, 118, 127, () => Batch("all"), Teal);
        stopFem = B(ops, "중지", 480, 118, 60, Stop);
        readFem = Btn(ops, "FEM 열기", 547, 118, 88, () => View(One().Fem));
        Btn(ops, "품질 결과", 642, 118, 91, () => ShowPath(One().Report));
        Btn(ops, "보기", 740, 118, 68, InspectMesh);
        ops.AutoScroll = true;
        tabs = new TabControl { Bounds = new Rectangle(0, left.Height - 196, left.Width, 161),
                                Anchor = AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Bottom };
        left.Controls.Add(tabs);
        LogTab("실행 로그", status);
        LogTab("파일별 이력", info);
        var help = new TextBox();
        LogTab("사용 안내", help);
        using (var r = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream("Guide.txt")))
            help.Text = r.ReadToEnd();
        progress.SetBounds(0, left.Height - 22, left.Width, 9);
        progress.Anchor = AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;
        left.Controls.Add(progress);
        DragEnter += (o, e) =>
        {
            if (!busy && e.Data.GetDataPresent(DataFormats.FileDrop))
                e.Effect = DragDropEffects.Copy;
        };
        DragDrop += (o, e) =>
        {
            if (!busy)
                Add((string[])e.Data.GetData(DataFormats.FileDrop), false, true);
        };
        FormClosing += (o, e) =>
        {
            if (busy)
            {
                Stop();
                e.Cancel = true;
            }
            else if(NeedsWait)e.Cancel=true;
            else data.Save();
        };
        poll.Tick += (o, e) =>
        {
            if (busy)
                return;
            bool change = false;
            foreach (Job j in data.Jobs.Where(j => j.Approved || j == currentJob && j.CanGenerate).ToList())
            {
                try
                {
                    if (j.Status == "FEM Completed" || !File.Exists(j.Ideal) ||
                        !j.Hash.EndsWith("-" + File.GetLastWriteTimeUtc(j.Ideal).Ticks) ||
                        j.MasterHash != "" && !j.MasterHash.EndsWith("-" + File.GetLastWriteTimeUtc(j.Source).Ticks))
                        change |= j.Refresh();
                }
                catch
                {
                    change |= j.Refresh();
                }
            }
            if (change)
            {
                DeskState();
                data.Save();
                DrawList();
                Log("입력 또는 결과 파일 변경 · 다시 불러오세요.");
            }
        };
        poll.Start();
        foreach (var j in data.Jobs.Where(j => j.Approved))
            j.Refresh();
        DrawList();
        Ready();
        CreateDesk();
        StartTabs();
        Log("Panel 0.99.4   ·   이상화 후 FEM 설정 탭에서 메시를 생성하세요.");
        Log("실행을 종료하면 임시 작업 파일을 정리합니다. I_PRT, FEM과 Panel.log는 원본 옆 결과 폴더에 남습니다.");
    }
    void Phase(Panel p, string t, int y)
    {
        L(p, t, 13, y, 95, 33, Ft(10, true), Teal);
    }
    void LogTab(string title, TextBox b)
    {
        var page = new TabPage(title) { BackColor = Color.White, Padding = new Padding(10, 7, 6, 7) };
        b.ReadOnly = true;
        b.Multiline = true;
        b.ScrollBars = ScrollBars.Vertical;
        b.Font = Ft(9);
        b.BorderStyle = BorderStyle.None;
        b.Dock = DockStyle.Fill;
        b.BackColor = Color.White;
        b.ForeColor = Ink;
        page.Controls.Add(b);
        tabs.TabPages.Add(page);
    }
    void Ready()
    {
        Folder37();
        tip.Text = "저장  ·  원본 옆 파일명_i";
    }
    void Ui(Action a)
    {
        if (InvokeRequired)
            Invoke(a);
        else
            a();
    }
    void Log(string t)
    {
        t = (t ?? "").Replace("미리보기 후보 ", "후보 ").Replace("미리보기", "입력 확인");
        Ui(() =>
           {
               status.AppendText(DateTime.Now.ToString("HH:mm:ss") + "    " + t + Environment.NewLine);
               if(journalText!=null && !journalText.IsDisposed) {
                   journalText.Text=status.Text;journalText.SelectionStart=journalText.TextLength;journalText.ScrollToCaret();
               }
               status.SelectionStart = status.TextLength;
               status.ScrollToCaret();
           });
    }
    List<Job> Selected()
    {
        if (deskActive)
            return currentJob==null ? new List<Job>() : new List<Job>{currentJob};
        return queue.SelectedItems.Cast<ListViewItem>().Select(t => (Job)t.Tag).ToList();
    }
    Job One()
    {
        var js = Selected();
        if (js.Count != 1)
            throw new Exception("파일 하나를 선택하십시오.");
        return js[0];
    }
    void DrawList()
    {
        var sel = Selected();
        queue.BeginUpdate();
        queue.Items.Clear();
        foreach (var j in data.Jobs)
        {
            if (filter.Checked && !j.Approved)
                continue;
            string state = j.Status == "FEM Completed"   ? "검증 완료"
                           : j.Status == "Mesh Verified" ? "FEM 생성 완료"
                           : j.Status == "Pending"       ? (j.Ideal == "" ? "원본" : "검토 대기")
                           : j.Status == "Approved"      ? "승인"
                           : j.Status == "Failed"        ? "실패"
                           : j.Status == "Rejected"      ? "반려"
                                                         : "재작업";
            var it = new ListViewItem(new[] {
                Path.GetFileName(j.Source), state, j.Hash.Length > 11 ? j.Hash.Substring(0, 12) : "—", j.Note
            }) { Tag = j, ToolTipText = j.Source + "\n" + j.Ideal,
                 ForeColor = j.Status == "Failed" ? Color.Firebrick
                             : j.Approved         ? Teal
                                                  : Ink,
                 BackColor = queue.Items.Count % 2 == 0 ? Color.White : Color.FromArgb(247, 250, 252) };
            queue.Items.Add(it);
            it.Selected = sel.Contains(j);
        }
        queue.EndUpdate();
        blank.Visible = queue.Items.Count == 0;
        count.Text = "전체  " + data.Jobs.Count + "      승인  " + data.Jobs.Count(t => t.Approved) + "      대기  " +
                     data.Jobs.Count(t => t.Status == "Pending");
        UpdateButtons();
        if(!busy && fem37!=null) RefreshFemAvailability();
    }
    void UpdateButtons()
    {
        if (busy)
            return;
        var js = Selected();
        bool any = js.Count > 0;
        deleteSelected.Enabled = inspect.Enabled = runCad.Enabled = any;
        run.Enabled = mesh.Enabled = any && js.All(t => t.Approved);
        all.Enabled = data.Jobs.Any(j => j.Approved);
        approve.Enabled = any && js.All(j => j.Ideal != "" && j.Hash != "" && j.Result != "CAD 실패");
        readFem.Enabled = js.Count == 1 && js[0].Fem != "";
        stop.Enabled = stopFem.Enabled = false;
        info.Text = String.Join("\r\n", js.Select(j => j.Source + "\r\n" + j.Ideal + "\r\n" + j.History + j.Fem +
                                                       "\r\n" + j.Cad + j.FEMConfig));
    }
    void Pick(bool d)
    {
        using (var box = new OpenFileDialog { Filter = "NX Part (*.prt)|*.prt",
                                              Multiselect = true }) if (box.ShowDialog() == DialogResult.OK)
            Add(box.FileNames, d, true);
    }
    public void OpenInput(string path)
    {
        Add(new[] { path }, false, true);
    }
    void Add(string[] files, bool direct, bool auto)
    {
        if (deskActive && files.Length==1 && files[0].EndsWith(".nxcmp",StringComparison.OrdinalIgnoreCase))
        {
            LoadSavedComparison(files[0]);
            return;
        }
        Job picked = null;
        var inputsToScan = new List<Job>();
        var originals = new HashSet<Job>();
        foreach (string f in files.Where(f => f.EndsWith(".prt", StringComparison.OrdinalIgnoreCase)))
        {
            bool d = direct || auto && (f.EndsWith("_i.prt", StringComparison.OrdinalIgnoreCase) ||
                                        Path.GetFileName(f).StartsWith("i_", StringComparison.OrdinalIgnoreCase));
            if (!data.Jobs.Any(j => j.Source.Equals(f, StringComparison.OrdinalIgnoreCase) && j.Direct == d))
                data.Jobs.Add(Job.New(f, d));
            Job added = data.Jobs.First(j=>j.Source.Equals(f,StringComparison.OrdinalIgnoreCase)&&j.Direct==d);
            if (d && (!String.Equals(added.Ideal, Path.GetFullPath(f), StringComparison.OrdinalIgnoreCase) ||
                      added.Hash != Job.Version(f) || added.Status == "Rework" || added.Result == "CAD 실패"))
            {
                added.Attach(f);
                added.Result = "I_PRT 다시 불러옴";
                added.MasterHash = added.Comparison = added.LastPreview = added.Review = added.PreviewReport = "";
            }
            if (!d) originals.Add(added);
            if (added.NeedsScan37() && !inputsToScan.Contains(added))
                inputsToScan.Add(added);
            if (picked==null) picked=added;
        }
        var inputs = data.Jobs.SelectMany(j => new[] { j.Source, j.Ideal, j.Fem }).ToArray();
        foreach (var original in originals) ResultPaths.OnInput(original, inputs, Log);
        filter.Checked = false;
        data.Save();
        DrawList();
        if (!deskActive && picked != null)
            foreach (ListViewItem it in queue.Items)
                it.Selected = it.Tag == picked;
        if (deskActive && picked!=null)
        {
            OpenDesk(picked);
            if (inputsToScan.Count > 0 && File.Exists(Flow.FindNx("run_journal.exe",s.Runner)))
                Batch("scan", inputsToScan);
        }
    }
    void Reattach()
    {
        Job j = One();
        using (var box = new OpenFileDialog { Filter = "NX Part|*.prt" }) if (box.ShowDialog() == DialogResult.OK)
        {
            j.Attach(box.FileName);
            j.Result = "외부 수정본";
            j.MasterHash = "";
            j.Boundary = j.Review = j.Comparison = j.LastPreview = j.PreviewReport = "";
            j.Direct = true;
            j.Record("수정본 연결 · 재승인 필요");
            data.Save();
            DrawList();
        }
    }
    void SelectVisible()
    {
        if (busy)
            return;
        queue.BeginUpdate();
        try
        {
            foreach (ListViewItem row in queue.Items)
                row.Selected = true;
        }
        finally { queue.EndUpdate(); }
        UpdateButtons();
    }
    void Remove()
    {
        var jobs = Selected();
        if (busy || jobs.Count == 0)
            return;
        poll.Stop();
        try
        {
            bool recycle;
            using (var dialog = new RemovalDialog(jobs))
            {
                if (dialog.ShowDialog(this) != DialogResult.OK)
                    return;
                recycle = dialog.Recycle;
            }
            Action<string> move = null;
            if (recycle)
            {
                int n = jobs.Select(j => j.Source).Distinct(StringComparer.OrdinalIgnoreCase).Count();
                if (MessageBox.Show(this, "표시된 입력 파일 " + n + "개를 Windows 휴지통으로 이동하시겠습니까?\r\n" +
                        "연결된 조립품과 I_PRT에서 원본 참조가 끊길 수 있습니다.\r\n" +
                        "Windows에서 영구 삭제를 제안하면 취소하세요.",
                        "입력 파일 이동 확인", MessageBoxButtons.YesNo, MessageBoxIcon.Warning,
                        MessageBoxDefaultButton.Button2) != DialogResult.Yes)
                    return;
                move = path => WindowsRecycle.Move(path, Handle);
            }
            var errors = new List<string>();
            int removed = JobRemoval.Apply(data, jobs, move, errors);
            Log("목록에서 " + removed + "개 삭제 · " + (recycle ? "이동에 성공한 파일만 반영" : "디스크 파일 유지"));
            foreach (var error in errors)
                Log(error);
            if (errors.Count != 0)
                MessageBox.Show(this, "이동하지 못한 항목은 목록에 유지했습니다.\r\n\r\n" +
                    String.Join("\r\n", errors.Take(4)) + (errors.Count > 4 ? "\r\n전체 내역은 실행 로그를 확인하세요." : ""),
                    "파일 이동 결과", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
        finally
        {
            if (deskActive) OpenDesk(currentJob);
            DrawList();
            poll.Start();
        }
    }
    void State(string state)
    {
        var js = Selected();
        if (js.Count == 0)
            return;
        if (state == "Approved" &&
            MessageBox.Show("실제 NX에서 확인한 I_PRT " + js.Count + "개의 현재 버전을 승인하시겠습니까?\r\n" +
                                String.Join("\r\n", js.Take(8).Select(j => Path.GetFileName(j.Ideal))),
                            "검토 승인", MessageBoxButtons.YesNo, MessageBoxIcon.Question,
                            MessageBoxDefaultButton.Button2) != DialogResult.Yes)
            return;
        foreach (var j in js)
            try
            {
                if (state == "Approved")
                    j.Approve(s);
                else
                    j.Reset(state, "사용자 처리 · " + state);
            }
            catch (Exception e)
            {
                Log(e.Message);
            }
        data.Save();
        DrawList();
    }
    void ConfirmFem()
    {
        var j = One();
        j.Guard(s);
        if (j.Status != "Mesh Verified" || j.Fem == "" || !File.Exists(j.Fem))
            throw new Exception("FEM 재열기 대조를 통과한 파일을 먼저 선택하십시오.");
        string version = Job.Version(j.Fem);
        string checks=(j.FEMConfig ?? "").Contains("NativeSweep=True")
            ? "• Space Systems Thermal 및 전체 Solid 연결\r\n• 3D Swept Mesh와 접합 상태\r\n• 해석용 물성 및 경계조건"
            : "• 노드 연결과 셸 두께 및 재질\r\n• Core 직교이방성 방향\r\n• 접착층 또는 완전 접촉과 정상·과도 열해석";
        if (MessageBox.Show("NX에서 직접 아래 항목을 모두 확인하셨습니까?\r\n\r\n" + j.Fem +
                            "\r\n\r\n"+checks+"\r\n\r\n이 버튼은 사용자의 확인 이력을 기록합니다.",
                            "사용자 검증 완료", MessageBoxButtons.YesNo, MessageBoxIcon.Question,
                            MessageBoxDefaultButton.Button2) != DialogResult.Yes)
            return;
        j.Guard(s);
        if (version != Job.Version(j.Fem))
            throw new Exception("확인 중 FEM 변경");
        j.Status = "FEM Completed";
        j.FemHash = version;
        j.Record("사용자 열 검증 확인 · " + Environment.UserName + " " + version);
        data.Save();
        DrawList();
    }
    void Runner()
    {
        using (var box =
                   new OpenFileDialog { Filter = "NX 실행기|run_journal.exe" }) if (box.ShowDialog() == DialogResult.OK)
        {
            s.Runner = box.FileName;
            s.Viewer = Flow.FindNx("ugraf.exe", Path.Combine(Path.GetDirectoryName(s.Runner), "ugraf.exe"));
            properties.Refresh();
            data.Save();
            Ready();
        }
    }
    void SaveConfig()
    {
        using (var box = new SaveFileDialog { Filter = "설정 파일|*.ini",
                                              FileName = "Panel.ini" }) if (box.ShowDialog() == DialogResult.OK)
            File.WriteAllText(box.FileName, s.Serialize(), Encoding.UTF8);
    }
    void LoadConfig()
    {
        using (var box =
                   new OpenFileDialog { Filter = "설정 파일|*.ini;*.txt" }) if (box.ShowDialog() == DialogResult.OK)
        {
            var cfg = Settings.Load(box.FileName);
            cfg.Runner = s.Runner;
            cfg.Viewer = s.Viewer;
            cfg.Folder = s.Folder;
            data.Config = cfg;
            properties.SelectedObject = cfg;
            data.Save();
            Ready();
        }
    }
    static void OpenDir(string d)
    {
        Directory.CreateDirectory(d);
        ShowPath(d);
    }
    static void ShowPath(string path)
    {
        if (!File.Exists(path) && !Directory.Exists(path))
            throw new Exception("열 수 있는 결과가 없습니다.");
        Process.Start(new ProcessStartInfo(path) { UseShellExecute = true });
    }
    Process View(string file)
    {
        if (!File.Exists(file))
            throw new Exception("대상 파일이 없습니다.");
        string exe = Flow.FindNx("ugraf.exe", s.Viewer);
        if (!File.Exists(exe) || !Path.GetFileName(exe).Equals("ugraf.exe", StringComparison.OrdinalIgnoreCase))
        {
            ShowPath(file);
            return null;
        }
        return Process.Start(new ProcessStartInfo(exe, "\"" + file + "\"") { UseShellExecute = false });
    }
    void Compare()
    {
        OpenDesk(One());
    }
    void Stop()
    {
        if (current != null)
        {
            current.stop = true;
            if(deskActive) {cancel37.Enabled=false;Message("중지 요청 · NX 작업이 끝날 때까지 기다려 주세요.");}
            Log("중지 요청");
        }
    }
    void Work(Action<Flow> task, Action finished = null)
    {
        if (busy)
            return;
        data.Save();
        SetDone37(false);
        busy = true;
        DeskState();
        foreach (var c in lockable)
            c.Enabled = false;
        stop.Enabled = stopFem.Enabled = true;
        tabs.SelectedIndex = 0;
        progress.Value = 0;
        progress.Style = ProgressBarStyle.Marquee;
        Flow flow = current = new Flow(s, Log);
        flow.OnReview = (job,path,note)=>Ui(()=>Live37(job,path,note));
        flow.OnProgress37 = (pc,stage)=>Ui(()=>{Meter37(pc);Log(stage);});
        flow.persist = () => Ui(() =>
                                {
                                    data.Save();
                                    DrawList();
                                });
        ThreadPool.QueueUserWorkItem(o =>
                                     {
                                         try
                                         {
                                             task(flow);
                                         }
                                         catch (Exception e)
                                         {
                                             Log("중단 · " + e.Message);
                                         }
                                         finally
                                         {
                                             Ui(() =>
                                                {
                                                    busy = false;
                                                    current = null;
                                                    progress.Style = ProgressBarStyle.Continuous;
                                                    progress.Value = flow.stop ? 0 : 100;
                                                    foreach (var c in lockable)
                                                        c.Enabled = true;
                                                    if (finished != null)
                                                    {
                                                        try { finished(); }
                                                        catch (Exception ex) { Log("결과 표시 오류 · " + ex.Message); }
                                                    }
                                                    DeskState();
                                                    data.Save();
                                                    DrawList();
                                                });
                                         }
                                     });
    }
    void Batch(string action, List<Job> specific = null, Dictionary<Job,string[]> scopes = null, string operation = "", bool allPanels = false)
    {
        var jobs = specific ?? (action == "all" ? data.Jobs.Where(j => j.Approved).ToList() : Selected());
        if (jobs.Count == 0)
            return;
        bool idealizing = action == "cad" || action == "scan";
        if (idealizing && !deskActive) OpenDesk(jobs[0]);
        var previous = idealizing && deskActive ? Branch : null;
        string priorSource = previous == null || previous.Key == "" ? null : previous.Part.Prototype.Source;
        Job completedPanel = null;
        int finished = 0, failed = 0, partial = 0;
        bool cancelled = false;
        Work(flow =>
             {
                 int k = 0;
                 foreach (var j in jobs)
                 {
                     flow.Cancelled();
                     completedPanel = null;
                     Log((++k) + " / " + jobs.Count + "   " + Path.GetFileName(j.Source));
                     try
                     {
                         if (action == "cad" || action == "scan")
                         {
                             Ui(()=>Meter37(0));
                             flow.Cad(j, action == "scan", scopes == null ? null : scopes[j], allPanels);
                             if (action == "cad")
                             {
                                 completedPanel = j;
                                 ++finished;
                                 if (j.PartialCad) ++partial;
                             }
                             Ui(()=>Meter37(100));
                         }
                         else
                         {
                             flow.Fem(j, action != "mesh");
                             ++finished;
                         }
                         Log(j.Note);
                     }
                     catch (Exception e)
                     {
                         Log("중단 · " + e.Message);
                         cancelled = e is OperationCanceledException;
                         if (!cancelled) ++failed;
                         if (idealizing) Ui(()=>DeskFailure(e.Message, cancelled));
                         if (j.Folder != "" && Directory.Exists(j.Folder))
                             File.AppendAllText(Path.Combine(j.Folder, "events.log"),
                                                DateTime.Now + " " + e + Environment.NewLine, Encoding.UTF8);
                     }
                     flow.persist();
                     Ui(() =>
                        {
                            if (idealizing)
                            {
                                RefreshTree37(j, action == "scan" ? j.LastPreview : j.Comparison);
                                if (j == currentJob && completedPanel == null)
                                {
                                    if (action=="scan" && !j.Direct && File.Exists(j.LastPreview))
                                        showIdealOptions = true;
                                    UpdatePartFiles37();
                                }
                            }
                            progress.Style = ProgressBarStyle.Continuous;
                            progress.Value = 100 * k / jobs.Count;
                        });
                     if (cancelled) break;
                 }
             }, () =>
             {
                 if (!idealizing)
                 {
                     string title=action=="mesh" ? "열해석 BDF 검증" : "NX 3D Swept Mesh";
                     string summary=title+" · 완료 "+finished+"개 · 실패 "+failed+"개"+(cancelled ? " · 중지" : "");
                     Log(summary);
                     if (failed>0) MessageBox.Show(this,summary+"\r\n실행 로그를 확인하세요.",title,MessageBoxButtons.OK,MessageBoxIcon.Warning);
                     return;
                 }
                 string[] requested = null;
                 if (currentJob != null && scopes != null)
                     scopes.TryGetValue(currentJob,out requested);
                 string focus = previous != null && previous.Job == currentJob ? priorSource : null;
                 if (requested != null)
                 {
                     string target = requested.Contains(focus, StringComparer.OrdinalIgnoreCase) ? focus : requested[0];
                     RestoreTarget37(currentJob, target);
                 }
                 else if (action == "scan" && !String.IsNullOrEmpty(focus))
                     RestoreTarget37(currentJob, focus);
                 else ShowPanelResult37(completedPanel);
                 DeskState();
                 if (operation == "") return;
                 bool interrupted = cancelled || finished + failed < jobs.Count;
                 string tally = operation + (interrupted ? " 중지" : "") + " · 입력 " + jobs.Count +
                     "개 중 완료 " + (finished - partial) + "개 · 일부 처리 " + partial + "개 · 실패 " + failed + "개";
                 Log(tally);
                 bool done=!interrupted && failed==0 && partial==0 && finished==jobs.Count;
                 SetDone37(done);
                 if(!done)Meter37(-1);
                 stat.Text=done?"완료":interrupted?"중지":failed>0?"실패":"일부 처리";
                 if(done)
                 {
                     Meter37(100);
                     Message(operation+" 완료"+(jobs.Any(job=>job.CanGenerate || Directory.Exists(job.AssemblyOutput))
                         ?" · FEM 설정 탭에서 메시를 생성하세요.":""));
                 }
                 else if(failed>0)Message(tally+" · 실행 기록을 확인하세요.");
                 if (jobs.Count > 1 || partial > 0 || interrupted)
                 {
                     Message(tally + "   " + notice.Text);
                     if (failed + partial > 0 || interrupted) notice.ForeColor = Color.SaddleBrown;
                 }
             });
    }
    void InspectMesh()
    {
        Job j = deskActive ? CurrentFemJob() : One();
        if (j!=null && j.HasQuickMesh && (j.FEMConfig ?? "").Contains("NativeSweep=True"))
        {
            if (!deskActive) OpenDesk(j);
            PrimaryFem();
            return;
        }
        if (j==null || !File.Exists(j.Report))
            throw new Exception("FEM 생성 또는 BDF 검증부터 실행하십시오.");
        new Preview(Path.GetDirectoryName(j.Report)).Show(this);
    }
}
}
