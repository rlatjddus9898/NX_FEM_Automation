using System;
using System.IO;
using System.Drawing;
using System.Linq;
using System.Windows.Forms;

namespace PanelCore
{
partial class Home
{
    const AnchorStyles BottomSides = AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;
    const AnchorStyles AllSides = LR | AnchorStyles.Bottom;
    const int RailWidth = 356;
    readonly Color surface37 = Color.FromArgb(235, 240, 246), accent37 = Color.FromArgb(15, 106, 172);
    Panel side37, main37;
    Panel idealSettings37, inputList37, resultBar37;
    Label resultTitle37, resultPath37;
    Button stopQuick37;
    bool showIdealOptions;
    Label fileCount37, blank37, path37;
    const int RunBarHeight37 = 48;
    const int TreeSpace37 = 92 + 10 + 250 + RunBarHeight37;
    readonly Font itemName37 = Ft(9, true), itemPath37 = Ft(9);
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
    Label complete37, quickComplete37;
    void SetDone37(bool done)
    {
        complete37.Visible=quickComplete37.Visible=done;
    }
    internal static Label DoneBadge(Control parent,int left,int top,int width,int height)
    {
        var badge=L(parent,"완료",left,top,width,height,Ft(10,true),Color.White);
        badge.BackColor=Teal;badge.TextAlign=ContentAlignment.MiddleCenter;badge.Visible=false;
        return badge;
    }
    void CreateDesk()
    {
        desk = new Panel { Size = ClientSize, BackColor = surface37, Dock = DockStyle.Fill };
        Controls.Add(desk);
        int w = desk.Width, h = desk.Height;
        var bar = new Brand { Bounds = new Rectangle(0, 0, w, 56), Anchor = LR };
        desk.Controls.Add(bar);
        L(bar, "Panel", 69, 6, 85, 42, Ft(15, true), Color.White);
        L(bar, "0.99.4", 157, 8, 67, 40, Ft(10, true), Color.FromArgb(130, 223, 215));
        Color dark = Color.FromArgb(42, 65, 91);
        fem37 = B(bar, "FEM 생성", w - 168, 10, 152, PrimaryFem, Teal, 36);
        fem37.Enabled=false;
        fem37.Font = Ft(10.5f, true);
        fem37.Anchor = TR;
        openFem37 = Action37(bar, "FEM 열기", w - 311, 12, 128, () => View(CurrentFemJob().Fem), dark);
        openFem37.Anchor = TR;
        openFem37.BringToFront();
        side37 = Box(desk, 12, 68, RailWidth, h - 127);
        side37.Anchor = AnchorStyles.Left | AnchorStyles.Top | AnchorStyles.Bottom;
        main37 = Box(desk, RailWidth + 24, 68, w - RailWidth - 36, h - 127);
        main37.Anchor = AllSides;
        main37.BackColor = surface37;
        CreateFiles37();
        CreateViewer37();
        idealFooter=new WorkflowFooter(desk,Journal37,true);
        stat=idealFooter.State;
        notice=idealFooter.Detail;
        leftName.UseMnemonic = rightName.UseMnemonic = false;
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
        TreeControls37(rail, w, h);
        int bottom = h - RunBarHeight37;
        var settings = idealSettings37 = Box(rail, 0, bottom - 250, w, 250);
        settings.Anchor = BottomSides;
        Separator37(settings, 0);
        L(settings, "이상화 설정", 16, 3, 142, 31, Ft(11, true), Ink);
        var unit = L(settings, "mm   ·   0은 제외", w - 140, 4, 124, 30, Ft(8.5f), Muted);
        unit.TextAlign = ContentAlignment.MiddleRight;
        int fieldWidth = (w - 46) / 2, nextField = 30 + fieldWidth;
        L(settings, "블렌드·필렛 제거", nextField, 34, fieldWidth, 22, Ft(8.75f), Ink);
        var blend = L(settings, "반경 제한 없음", nextField, 56, fieldWidth, 28, Ft(9, true), Teal);
        deskTips.SetToolTip(blend, "블렌드와 필렛은 반경에 관계없이 제거를 시도합니다.");
        string[] names = { "홀 최대 지름·폭", "음각 최대 깊이", "단차 최대 높이" };
        for (int i = 0; i < limits.Length; i++)
        {
            int index = i, top = i == 0 ? 34 : 88, left = i == 2 ? nextField : 16;
            L(settings, names[i], left, top, fieldWidth, 22, Ft(8.75f), Ink);
            var num = limits[i] = new NumericUpDown { Bounds = new Rectangle(left, top + 22, fieldWidth, 28),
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
            deskTips.SetToolTip(num, i==2 ? "이름과 관계없이 패널의 평행면을 검사합니다. 두 창을 유지하면서 내벽의 연장 평면 사이 수직거리가 한도 이내면 같은 평면으로 맞춥니다. 0이면 단차 처리를 끕니다." :
                names[i] + " (mm) · 0으로 설정하면 해당 형상을 처리하지 않습니다.");
        }
        promote = new CheckBox { Text = "원본 연결  (Promote)", Bounds = new Rectangle(16, 146, w - 130, 29),
                                 Font = Ft(9.25f, true) };
        settings.Controls.Add(promote);
        promote.CheckedChanged += (o, e) =>
        {
            if (!syncing)
                s.Promote = promote.Checked;
        };
        deskTips.SetToolTip(promote,
                            "New Idealized Part를 만들고 원본 PRT의 바디를 승격합니다. 해제 시 복사본을 편집합니다.");
        path37 = L(settings, "", 16, 174, w - 32, 25, Ft(8.5f), Muted);
        path37.UseMnemonic = false;
        Action37(settings, "설정", w - 110, 146, 94, Options37, null, 29);
        Separator37(settings, 202);
        preview37 = Action37(settings, "다시 읽기", 16, 210, w - 116, () => Start37(true), null, 32);
        cancel37 = B(settings, "중지", w - 92, 210, 76, Stop, null, 32);
        complete37=DoneBadge(settings,w-92,210,76,32);
        // One pair of actions stays in the same place in setup and result modes.
        var runBar = Box(rail, 0, bottom, w, RunBarHeight37);
        runBar.Anchor = BottomSides;
        int half = (w - 40) / 2;
        idealSelected37 = Action37(runBar, "선택 이상화", 16, 0, half, () => StartIdeal37(false), accent37, 38);
        idealAll37 = Action37(runBar, "전체 이상화", 24 + half, 0, half, () => StartIdeal37(true), Teal, 38);
        idealSelected37.Font = idealAll37.Font = Ft(10, true);
        deskTips.SetToolTip(idealSelected37, "체크한 항목만 처리합니다. 체크가 없으면 현재 선택한 항목을 처리합니다.");
        deskTips.SetToolTip(idealAll37, "입력 트리의 하위 PRT도 이름에 관계없이 이상화합니다. 체결류와 지정 제외어는 유지합니다. FEM은 별도로 생성합니다.");
        resultBar37 = Box(rail, 0, bottom - 70, w, 70);
        resultBar37.Anchor = BottomSides;
        Separator37(resultBar37, 0);
        resultTitle37 = L(resultBar37, "", 16, 8, w - 114, 28, Ft(10, true), Teal);
        resultPath37 = L(resultBar37, "", 16, 38, w - 32, 26, Ft(9), Ink);
        resultPath37.UseMnemonic = false;
        stopQuick37 = B(resultBar37, "중지", w - 92, 6, 76, Stop, null, 30);
        quickComplete37=DoneBadge(resultBar37,w-92,6,76,30);
        resultBar37.BringToFront();
    }
    void CreateViewer37()
    {
        var center = main37;
        Panel a = Pane(center, false, out before, out leftName), b = Pane(center, true, out after, out rightName);
        Action arrange = () =>
        {
            int cell = (center.Width - 10) / 2;
            a.SetBounds(0, 0, cell, center.Height);
            b.SetBounds(cell + 10, 0, center.Width - cell - 10, center.Height);
        };
        center.Resize += (o, e) => arrange();
        arrange();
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
        view.FitAll = () => camera.Fit(scene);
        p.Controls.Add(view);
        return p;
    }
    void Folder37()
    {
        if (path37 == null)
            return;
        string path = ResultPaths.Root(currentJob);
        path37.Text = path == "" ? "저장  ·  원본 옆에 자동 생성" : "저장  ·  " + Path.GetFileName(path);
        deskTips.SetToolTip(path37, path);
    }
    void Journal37()
    {
        if (journalWindow == null || journalWindow.IsDisposed)
        {
            journalWindow = new Form { Text = "Panel 0.99.4   ·   실행 기록",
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
