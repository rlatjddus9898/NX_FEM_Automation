using System;
using System.IO;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Linq;
using System.Windows.Forms;
using System.Collections.Generic;

namespace PanelCore
{
partial class Home
{
    const AnchorStyles BottomSides = AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;
    const AnchorStyles AllSides = LR | AnchorStyles.Bottom;
    const AnchorStyles BottomLeft = AnchorStyles.Bottom | AnchorStyles.Left;
    const int RailWidth = 282;
    readonly Color surface37 = Color.FromArgb(235, 240, 246), accent37 = Color.FromArgb(15, 106, 172);
    Panel side37, main37, meter37, activity37;
    Panel idealSettings37, inputList37, resultBar37;
    Label resultTitle37, resultPath37;
    Button stopQuick37;
    bool showIdealOptions;
    Label fileCount37, blank37, path37, percent37, selection37;
    ListBox inputs;
    Button previousPart, nextPart, previousMark, nextMark, expand37;
    CheckBox allInputs37;
    readonly Button[] filters37 = new Button[4];
    readonly string[] categories37 = { "홀", "블렌드", "음각", "단차" };
    readonly List<int> shownMarks = new List<int>();
    readonly Font itemName37 = Ft(9, true), itemPath37 = Ft(8);
    int group37;
    bool expanded37;
    Form journalWindow;
    TextBox journalText;
    Button Action37(Control host, string text, int x, int y, int w, Action click, Color? fill = null, int height = 32)
    {
        var b = B(host, text, x, y, w, click, fill, height);
        lockable.Add(b);
        return b;
    }
    void Separator37(Panel parent, int top)
    {
        var p = Box(parent, 16, top, parent.Width - 32, 1);
        p.BackColor = Line;
        p.Anchor = LR;
    }
    void CreateDesk()
    {
        desk = new Panel { Size = ClientSize, BackColor = surface37, Dock = DockStyle.Fill };
        Controls.Add(desk);
        int w = desk.Width, h = desk.Height;
        var bar = new Brand { Bounds = new Rectangle(0, 0, w, 56), Anchor = LR };
        desk.Controls.Add(bar);
        L(bar, "NX ASSY Idealizer", 69, 6, 212, 42, Ft(15, true), Color.White);
        L(bar, "3.7.7", 283, 8, 67, 40, Ft(10, true), Color.FromArgb(130, 223, 215));
        runnerLabel = L(bar, "", w - 675, 11, 135, 33, Ft(9, true), Color.FromArgb(184, 214, 232));
        runnerLabel.Anchor = TR;
        runnerLabel.TextAlign = ContentAlignment.MiddleRight;
        Color dark = Color.FromArgb(42, 65, 91);
        Action37(bar, "NX 경로", w - 522, 12, 89, Runner, dark).Anchor = TR;
        pickIdeal37 = Action37(bar, "I_PRT 열기", w - 425, 12, 128, () => Pick(true), dark);
        pickIdeal37.Anchor = TR;
        var more = Action37(bar, "더보기  ▾", w - 289, 12, 105, MoreActions, dark);
        more.Anchor = TR;
        more37 = more;
        fem37 = Action37(bar, "FEM 생성", w - 168, 10, 152, PrimaryFem, Teal, 36);
        fem37.Font = Ft(10.5f, true);
        fem37.Anchor = TR;
        openFem37 = Action37(bar, "FEM 열기", w - 425, 12, 128, () => View(One().Fem), dark);
        openFem37.Anchor = TR;
        openFem37.BringToFront();
        side37 = Box(desk, 12, 68, RailWidth, h - 127);
        side37.Anchor = AnchorStyles.Left | AnchorStyles.Top | AnchorStyles.Bottom;
        main37 = Box(desk, RailWidth + 24, 68, w - RailWidth - 36, h - 127);
        main37.Anchor = AllSides;
        main37.BackColor = surface37;
        CreateFiles37();
        CreateViewer37();
        var footer = Box(desk, 0, h - 47, w, 47);
        footer.Anchor = BottomSides;
        stat = L(footer, "", 16, 6, 127, 34, Ft(9.5f, true), Teal);
        notice = L(footer, "", 148, 6, w - 496, 34, Ft(9), Muted);
        notice.Anchor = LR;
        notice.UseMnemonic = false;
        meter37 = Box(footer, w - 344, 19, 168, 8);
        meter37.Anchor = TR;
        meter37.BackColor = Line;
        activity37 = Box(meter37, 0, 0, 0, 8);
        activity37.BackColor = Teal;
        percent37 = L(footer, "", w - 170, 6, 58, 34, Ft(9, true), Teal);
        percent37.Anchor = TR;
        percent37.TextAlign = ContentAlignment.MiddleCenter;
        B(footer, "실행 기록", w - 108, 8, 96, Journal37, null, 30).Anchor = TR;
        leftName.UseMnemonic = rightName.UseMnemonic = detail.UseMnemonic = false;
        FormClosed += (o, e) =>
        {
            itemName37.Dispose();
            itemPath37.Dispose();
            deskTips.Dispose();
        };
        OpenDesk(data.Jobs.LastOrDefault());
        Ready();
    }
    void CreateFiles37()
    {
        var rail = side37;
        int w = rail.Width, h = rail.Height;
        L(rail, "입력 PRT", 16, 10, 128, 32, Ft(11, true), Ink);
        fileCount37 = L(rail, "", w - 118, 10, 102, 32, Ft(9, true), Muted);
        fileCount37.TextAlign = ContentAlignment.MiddleRight;
        Action37(rail, "＋  PRT 불러오기", 16, 50, w - 110, () => Pick(false), accent37, 36);
        delete37 = Action37(rail, "삭제", w - 86, 50, 70, Remove, null, 36);
        delete37.ForeColor = Color.FromArgb(173, 65, 54);
        var list = inputList37 = Box(rail, 16, 96, w - 32, h - 509);
        list.Anchor = AllSides;
        list.BackColor = Line;
        inputs = new ListBox { BorderStyle = BorderStyle.None,
                               IntegralHeight = false,
                               DrawMode = DrawMode.OwnerDrawFixed,
                               ItemHeight = 48,
                               Bounds = new Rectangle(1, 1, list.Width - 2, list.Height - 2),
                               BackColor = Color.FromArgb(249, 251, 253),
                               Anchor = AllSides,
                               SelectionMode = SelectionMode.One };
        list.Controls.Add(inputs);
        inputs.DrawItem += DrawInput37;
        inputs.SelectedIndexChanged += (o, e) =>
        {
            if (!syncing && !busy && inputs.SelectedIndex >= 0 && inputs.SelectedIndex < data.Jobs.Count)
                SelectJob(data.Jobs[inputs.SelectedIndex]);
        };
        inputs.KeyDown += (o, e) =>
        {
            if (!busy && e.KeyCode == Keys.Delete)
            {
                e.SuppressKeyPress = true;
                delete37.PerformClick();
            }
        };
        lockable.Add(inputs);
        blank37 = L(list, "PRT 파일을 이곳에 놓으세요", 1, 1, list.Width - 2, list.Height - 2, Ft(9), Muted);
        blank37.TextAlign = ContentAlignment.MiddleCenter;
        blank37.Anchor = AllSides;
        blank37.BackColor = inputs.BackColor;
        blank37.Cursor = Cursors.Hand;
        blank37.Click += (o, e) =>
        {
            if (!busy)
                Pick(false);
        };
        blank37.BringToFront();
        int y = h - 403;
        allInputs37 = new CheckBox { Text = "등록한 PRT 전체 실행", Bounds = new Rectangle(16, y, w - 32, 26),
                                     Font = Ft(9), Anchor = BottomLeft };
        rail.Controls.Add(allInputs37);
        allInputs37.CheckedChanged += (o, e) => RunLabel37();
        deskTips.SetToolTip(allInputs37, "선택한 설정으로 목록에 등록된 모든 PRT를 위에서부터 순서대로 처리합니다.");
        var settings = idealSettings37 = Box(rail, 0, h - 368, w, 368);
        settings.Anchor = BottomSides;
        Separator37(settings, 0);
        L(settings, "이상화 설정", 16, 7, 142, 36, Ft(11, true), Ink);
        var unit = L(settings, "mm   ·   0은 제외", w - 140, 8, 124, 34, Ft(8.5f), Muted);
        unit.TextAlign = ContentAlignment.MiddleRight;
        string[] names = { "홀 최대 지름", "블렌드 최대 반경", "음각 최대 깊이", "단차 최대 높이" };
        for (int i = 0; i < 4; i++)
        {
            int index = i, top = 49 + i * 37;
            L(settings, names[i], 16, top - 2, 143, 30, Ft(9.5f), Ink);
            var num = limits[i] = new NumericUpDown { Bounds = new Rectangle(w - 116, top, 100, 31),
                                                      DecimalPlaces = 2,
                                                      Maximum = 100000,
                                                      Minimum = 0,
                                                      Increment = .1M,
                                                      TextAlign = HorizontalAlignment.Left,
                                                      Font = Ft(10),
                                                      ForeColor = Ink };
            settings.Controls.Add(num);
            lockable.Add(num);
            num.ValueChanged += (o, e) =>
            {
                if (!syncing)
                    SetLimit(index, (double)num.Value);
            };
            deskTips.SetToolTip(num, names[i] + " (mm) · 0으로 설정하면 해당 형상을 처리하지 않습니다.");
        }
        promote = new CheckBox { Text = "원본 연결  (Promote)", Bounds = new Rectangle(16, 195, w - 32, 29),
                                 Font = Ft(9.25f, true) };
        settings.Controls.Add(promote);
        promote.CheckedChanged += (o, e) =>
        {
            if (!syncing)
                s.Promote = promote.Checked;
        };
        deskTips.SetToolTip(promote,
                            "New Idealized Part를 만들고 원본 PRT의 바디를 승격합니다. 해제 시 복사본을 편집합니다.");
        path37 = L(settings, "", 16, 225, w - 108, 30, Ft(8.5f), Muted);
        path37.UseMnemonic = false;
        Action37(settings, "설정", w - 84, 225, 68, Options37, null, 29);
        Separator37(settings, 265);
        preview37 = Action37(settings, "미리보기", 16, 278, w - 116, () => Start37(true), null, 32);
        cancel37 = B(settings, "중지", w - 92, 278, 76, Stop, null, 32);
        execute37 = Action37(settings, "이상화 실행", 16, 319, w - 32, () => Start37(false), accent37, 38);
        execute37.Font = Ft(10.5f, true);
        resultBar37 = Box(rail, 0, h - 78, w, 78);
        resultBar37.Anchor = BottomSides;
        Separator37(resultBar37, 0);
        resultTitle37 = L(resultBar37, "", 16, 8, w - 114, 28, Ft(10, true), Teal);
        resultPath37 = L(resultBar37, "", 16, 38, w - 32, 26, Ft(9), Ink);
        resultPath37.UseMnemonic = false;
        stopQuick37 = B(resultBar37, "중지", w - 92, 6, 76, Stop, null, 30);
        resultBar37.BringToFront();
    }
    void DrawInput37(object sender, DrawItemEventArgs e)
    {
        if (e.Index < 0 || e.Index >= inputs.Items.Count)
            return;
        bool selected = (e.State & DrawItemState.Selected) != 0;
        var b = e.Bounds;
        var j = e.Index < data.Jobs.Count ? data.Jobs[e.Index] : null;
        string name = j != null ? Path.GetFileName(j.Source) : inputs.Items[e.Index].ToString();
        string path = j != null ? Path.GetDirectoryName(j.Source) : "저장된 비교 자료";
        if (j == null && name.StartsWith("[예제]"))
        {
            name = "DEMO_PANEL.prt";
            path = "예제 형상 · 읽기 전용";
        }
        if (j != null && j.Direct)
            name = "I_PRT   " + name;
        using (var bg = new SolidBrush(selected ? Color.FromArgb(226, 240, 253) : inputs.BackColor))
            e.Graphics.FillRectangle(bg, b);
        if (selected)
            using (var stripe = new SolidBrush(accent37)) e.Graphics.FillRectangle(stripe, b.Left, b.Top, 3, b.Height);
        Color state = j == null              ? Teal
                      : j.Status == "Failed" ? Color.Firebrick
                      : j.Comparison != ""   ? Teal
                      : j.LastPreview != ""  ? accent37
                                             : Color.FromArgb(165, 179, 193);
        using (var dot = new SolidBrush(state)) e.Graphics.FillEllipse(dot, b.Left + 11, b.Top + 13, 7, 7);
        var flags = TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine | TextFormatFlags.VerticalCenter |
                    TextFormatFlags.EndEllipsis;
        TextRenderer.DrawText(e.Graphics, name, itemName37, new Rectangle(b.Left + 24, b.Top + 4, b.Width - 30, 21),
                              selected ? Blue : Ink, flags);
        TextRenderer.DrawText(e.Graphics, path, itemPath37, new Rectangle(b.Left + 24, b.Top + 24, b.Width - 30, 19),
                              Muted, flags);
        using (var p = new Pen(Line)) e.Graphics.DrawLine(p, b.Left + 8, b.Bottom - 1, b.Right - 8, b.Bottom - 1);
    }
    void CreateViewer37()
    {
        int w = main37.Width, h = main37.Height;
        var bar = Box(main37, 0, 0, w, 50);
        bar.Anchor = LR;
        L(bar, "부품", 12, 7, 44, 36, Ft(9, true), Muted);
        parts = Choice(bar, 56, 11, w - 554);
        parts.Anchor = LR;
        parts.SelectedIndexChanged += (o, e) =>
        {
            if (!syncing)
                DisplayPart(parts.SelectedItem as Record37);
        };
        previousPart = B(bar, "‹", w - 490, 10, 31, () => Shift37(parts, -1), null, 30);
        nextPart = B(bar, "›", w - 456, 10, 31, () => Shift37(parts, 1), null, 30);
        previousPart.Anchor = nextPart.Anchor = TR;
        previousPart.Font = nextPart.Font = Ft(13, true);
        deskTips.SetToolTip(previousPart, "이전 부품");
        deskTips.SetToolTip(nextPart, "다음 부품");
        markers = new CheckBox { Bounds = new Rectangle(w - 409, 7, 108, 36), Text = "변경 위치", Checked = true,
                                 Font = Ft(9, true), Anchor = TR };
        bar.Controls.Add(markers);
        markers.CheckedChanged += (o, e) =>
        {
            camera.Markers = markers.Checked;
            camera.Refresh();
        };
        deskTips.SetToolTip(markers, "원본과 결과에 동일한 변경 위치를 표시합니다. 실패는 빨강, 취소는 회색입니다.");
        Button angles = null;
        var menu = new ContextMenuStrip { Font = Ft(9.5f) };
        menu.Items.Add("등각 보기", null, (o, e) => ResetView37(false));
        menu.Items.Add("상면 보기", null, (o, e) => ResetView37(true));
        menu.Items.Add("정면 보기", null, (o, e) => SetView37(0, 0));
        menu.Items.Add("우측 보기", null, (o, e) => SetView37(Math.PI / 2, 0));
        angles = B(bar, "시점  ▾", w - 300, 9, 78, () => menu.Show(angles, 0, angles.Height), null, 32);
        angles.Anchor = TR;
        angles.Disposed += (o, e) => menu.Dispose();
        B(bar, "화면 맞춤", w - 215, 9, 94, () => ResetView37(false), null, 32).Anchor = TR;
        expand37 = B(bar, "넓게 보기", w - 114, 9, 102, ToggleRail37, null, 32);
        expand37.Anchor = TR;
        var center = Box(main37, 0, 60, w, h - 212);
        center.Anchor = AllSides;
        center.BackColor = surface37;
        Panel a = Pane(center, false, out before, out leftName), b = Pane(center, true, out after, out rightName);
        Action arrange = () =>
        {
            int cell = (center.Width - 10) / 2;
            a.SetBounds(0, 0, cell, center.Height);
            b.SetBounds(cell + 10, 0, center.Width - cell - 10, center.Height);
        };
        center.Resize += (o, e) => arrange();
        arrange();
        var foot = Box(main37, 0, h - 142, w, 142);
        foot.Anchor = BottomSides;
        L(foot, "변경 내역", 15, 7, 107, 36, Ft(10.5f, true), Ink);
        int[] start = { 123, 212, 322, 412 }, widths = { 82, 103, 83, 82 };
        for (int i = 0; i < 4; i++)
        {
            int index = i;
            var f = filters37[i] = B(foot, "", start[i], 10, widths[i], () => Filter37(index + 1), null, 30);
            f.ForeColor = View37.CategoryColor(i + 1);
            deskTips.SetToolTip(f, categories37[i] + " 위치만 보기 · 한 번 더 누르면 전체 표시");
        }
        report37 = Action37(foot, "CSV 열기", w - 221, 9, 95, () => ShowPath(ActiveReport()));
        report37.Anchor = TR;
        Action37(foot, "결과 폴더", w - 118, 9, 105, OpenResults).Anchor = TR;
        positions = Choice(foot, 15, 55, Math.Min(330, w - 483));
        positions.SelectedIndexChanged += (o, e) =>
        {
            if (!syncing)
                MarkSelected37();
        };
        previousMark = B(foot, "‹", positions.Right + 7, 53, 32, () => Shift37(positions, -1), null, 30);
        nextMark = B(foot, "›", previousMark.Right + 4, 53, 32, () => Shift37(positions, 1), null, 30);
        previousMark.Font = nextMark.Font = Ft(13, true);
        deskTips.SetToolTip(previousMark, "이전 위치");
        deskTips.SetToolTip(nextMark, "다음 위치");
        selection37 = L(foot, "", nextMark.Right + 14, 51, w - nextMark.Right - 23, 33, Ft(9), Muted);
        selection37.Anchor = LR;
        Separator37(foot, 96);
        detail = L(foot, "", 15, 101, w - 30, 33, Ft(9), Ink);
        detail.Anchor = LR;
    }
    Panel Pane(Panel center, bool result, out View37 view, out Label file)
    {
        var p = Box(center, 0, 0, 510, 430);
        var hue = result ? Teal : accent37;
        var mark = Box(p, 0, 0, p.Width, 3);
        mark.BackColor = hue;
        mark.Anchor = LR;
        L(p, result ? "이상화 후" : "원본", 15, 6, 107, 36, Ft(11, true), hue);
        file = L(p, "", 122, 6, p.Width - 137, 36, Ft(9), Muted);
        file.Anchor = LR;
        file.TextAlign = ContentAlignment.MiddleRight;
        view =
            new View37(camera, result) { Bounds = new Rectangle(1, 46, p.Width - 2, p.Height - 47), Anchor = AllSides };
        view.PickMark = PickMark37;
        view.FitAll = () => ResetView37(false);
        p.Controls.Add(view);
        return p;
    }
    void ToggleRail37()
    {
        expanded37 = !expanded37;
        side37.Visible = !expanded37;
        int x = expanded37 ? 12 : RailWidth + 24;
        main37.SetBounds(x, 68, desk.Width - x - 12, desk.Height - 127);
        expand37.Text = expanded37 ? "설정 표시" : "넓게 보기";
    }
    void SetView37(double yaw, double elevation)
    {
        ResetView37(false);
        camera.Yaw = yaw;
        camera.Elevation = elevation;
        camera.Refresh();
    }
    static void Shift37(ComboBox box, int direction)
    {
        int next = box.SelectedIndex + direction;
        if (next >= 0 && next < box.Items.Count)
            box.SelectedIndex = next;
    }
    void RunLabel37()
    {
        if (execute37 == null)
            return;
        bool batch = allInputs37.Checked && data.Jobs.Count > 1;
        execute37.Text = batch ? "전체 이상화 실행  (" + data.Jobs.Count + ")" : "이상화 실행";
        preview37.Text = batch ? "전체 미리보기" : "미리보기";
    }
    void Folder37()
    {
        if (path37 == null)
            return;
        string path = (s.Folder ?? "").TrimEnd(new[] { '\\', '/' });
        path37.Text = "저장  ·  " + Path.GetFileName(path);
        deskTips.SetToolTip(path37, s.Folder);
    }
    void Journal37()
    {
        if (journalWindow == null || journalWindow.IsDisposed)
        {
            journalWindow = new Form { Text = "NX ASSY 3.7.7   ·   실행 기록",
                                       Font = Ft(9),
                                       ClientSize = new Size(790, 440),
                                       MinimumSize = new Size(500, 300),
                                       StartPosition = FormStartPosition.CenterParent,
                                       BackColor = Color.White };
            journalText = new TextBox { Dock = DockStyle.Fill,
                                        Multiline = true,
                                        ReadOnly = true,
                                        ScrollBars = ScrollBars.Vertical,
                                        BackColor = Color.White,
                                        ForeColor = Ink,
                                        BorderStyle = BorderStyle.None,
                                        Text = status.Text };
            journalWindow.Padding = new Padding(14);
            journalWindow.Controls.Add(journalText);
            journalWindow.Show(this);
            journalText.SelectionStart = journalText.TextLength;
            journalText.ScrollToCaret();
        }
        else
            journalWindow.Activate();
    }
}
}
