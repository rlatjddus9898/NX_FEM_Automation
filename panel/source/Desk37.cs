using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace PanelCore
{
partial class Home
{
    Panel workspace, desk;
    bool deskActive, syncing;
    Job currentJob;
    string examplePath, openPath = "";
    Index37 book;
    Scene37 scene;
    readonly Camera37 camera = new Camera37();
    readonly ToolTip deskTips = new ToolTip { AutoPopDelay = 22000, InitialDelay = 250 };
    View37 before, after;
    ComboBox inputs, parts, positions;
    Label runnerLabel, notice, detail, leftName, rightName, stat, counts;
    CheckBox markers, promote;
    Button preview37, execute37, cancel37, delete37, report37;
    readonly NumericUpDown[] limits = new NumericUpDown[4];
    const AnchorStyles TR = AnchorStyles.Top | AnchorStyles.Right;
    const AnchorStyles LR = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
    ComboBox Choice(Control host, int x, int y, int w)
    {
        var c = new ComboBox { Bounds = new Rectangle(x, y, w, 31),
                               DropDownStyle = ComboBoxStyle.DropDownList,
                               Font = Ft(9.5f),
                               ForeColor = Ink,
                               MaxDropDownItems = 16,
                               DropDownWidth = Math.Max(w, 410) };
        host.Controls.Add(c);
        return c;
    }
    void CreateDesk()
    {
        desk = new Panel { Size = ClientSize, BackColor = Paper, Dock = DockStyle.Fill };
        Controls.Add(desk);
        int w = desk.Width;
        var top = new Brand { Bounds = new Rectangle(0, 0, w, 62), Anchor = LR };
        desk.Controls.Add(top);
        L(top, "Panel Lab", 74, 4, 144, 34, Ft(16, true), Color.White);
        L(top, "NX ASSY  3.7.7", 76, 34, 140, 19, Ft(8, true), Color.FromArgb(148, 214, 226));
        L(top, "이상화 전후 비교", 226, 11, 201, 39, Ft(13, true), Color.White);
        runnerLabel = L(top, "", w - 691, 13, 137, 35, Ft(9, true), Color.FromArgb(161, 222, 233));
        runnerLabel.Anchor = TR;
        runnerLabel.TextAlign = ContentAlignment.MiddleRight;
        Color alt = Color.FromArgb(42, 66, 94);
        Btn(top, "NX 경로", w - 533, 14, 91, Runner, alt).Anchor = TR;
        Btn(top, "비교 불러오기", w - 432, 14, 127, ReadComparison, alt).Anchor = TR;
        Btn(top, "예제 보기", w - 295, 14, 103, Example37, alt).Anchor = TR;
        Btn(top, "검토 및 FEM   ›", w - 179, 14, 159, ShowWorkspace, Teal).Anchor = TR;

        var strip = Box(desk, 16, 76, w - 32, 105);
        strip.Anchor = LR;
        int wide = strip.Width;
        Btn(strip, "＋  PRT 불러오기", 14, 12, 151, () => Pick(false), Blue);
        inputs = Choice(strip, 177, 14, wide - 635);
        inputs.Anchor = LR;
        inputs.SelectedIndexChanged += (o, e) =>
        {
            if (!syncing && inputs.SelectedIndex >= 0 && inputs.SelectedIndex < data.Jobs.Count)
                SelectJob(data.Jobs[inputs.SelectedIndex]);
        };
        lockable.Add(inputs);
        delete37 = Btn(strip, "삭제", wide - 448, 12, 70, Remove);
        delete37.Anchor = TR;
        preview37 = Btn(strip, "미리보기", wide - 346, 12, 104, () => Start37(true));
        preview37.Anchor = TR;
        execute37 = Btn(strip, "이상화 실행", wide - 232, 12, 133, () => Start37(false), Blue);
        execute37.Anchor = TR;
        cancel37 = B(strip, "중지", wide - 89, 12, 74, Stop);
        cancel37.Anchor = TR;
        string[] names = { "홀 Ø", "블렌드 R", "음각", "단차" };
        int[] xs = { 16, 165, 342, 489 }, offset = { 51, 78, 49, 49 };
        for (int k = 0; k < 4; k++)
        {
            int index = k;
            L(strip, names[k], xs[k], 55, offset[k], 35, Ft(9, true), Muted);
            var n = limits[k] = new NumericUpDown { Bounds = new Rectangle(xs[k] + offset[k], 60, 79, 29),
                                                    Font = Ft(9.5f),
                                                    DecimalPlaces = 2,
                                                    Minimum = 0,
                                                    Maximum = 100000,
                                                    Increment = .1M,
                                                    ForeColor = Ink };
            strip.Controls.Add(n);
            n.ValueChanged += (o, e) =>
            {
                if (!syncing)
                    SetLimit(index, (double)n.Value);
            };
            deskTips.SetToolTip(n, names[k] + " 상한 (mm) · 0으로 설정하면 처리하지 않습니다.");
            lockable.Add(n);
        }
        L(strip, "mm   ·   0은 제외", 640, 55, 149, 35, Ft(9), Muted);
        promote = new CheckBox { Text = "Promote", Bounds = new Rectangle(wide - 259, 56, 112, 32), Anchor = TR,
                                 Font = Ft(9, true) };
        strip.Controls.Add(promote);
        promote.CheckedChanged += (o, e) =>
        {
            if (!syncing)
                s.Promote = promote.Checked;
        };
        deskTips.SetToolTip(promote, "원본 PRT에 연결된 Idealized Part를 생성합니다. 해제하면 복사본을 편집합니다.");
        Btn(strip, "상세 설정", wide - 132, 56, 117, Options37).Anchor = TR;
        var bar = Box(desk, 16, 190, w - 32, 46);
        bar.BackColor = Paper;
        bar.Anchor = LR;
        L(bar, "부품", 1, 4, 50, 34, Ft(9, true), Muted);
        parts = Choice(bar, 51, 6, wide - 592);
        parts.Anchor = LR;
        parts.SelectedIndexChanged += (o, e) =>
        {
            if (!syncing)
                DisplayPart(parts.SelectedItem as Record37);
        };
        markers = new CheckBox { Bounds = new Rectangle(wide - 512, 3, 134, 34), Text = "변경 위치", Font = Ft(9, true),
                                 Checked = true, Anchor = TR };
        bar.Controls.Add(markers);
        markers.CheckedChanged += (o, e) =>
        {
            camera.Markers = markers.Checked;
            camera.Refresh();
        };
        deskTips.SetToolTip(
            markers, "주황은 홀, 보라는 블렌드, 파랑은 음각, 녹색은 단차입니다. 실패는 빨강, 취소는 회색입니다.");
        B(bar, "정면 보기", wide - 358, 3, 101,
          () =>
          {
              ResetView37(false);
              camera.Yaw = camera.Elevation = 0;
              camera.Refresh();
          }).Anchor = TR;
        B(bar, "상면 보기", wide - 249, 3, 101, () => ResetView37(true)).Anchor = TR;
        B(bar, "화면 맞춤", wide - 140, 3, 140, () => ResetView37(false), Teal).Anchor = TR;
        var center = Box(desk, 16, 240, w - 32, desk.Height - 374);
        center.Anchor = LR | AnchorStyles.Bottom;
        center.BackColor = Paper;
        Panel first = Pane(center, false, out before, out leftName);
        Panel second = Pane(center, true, out after, out rightName);
        Action sizePanes = () =>
        {
            int cell = (center.Width - 12) / 2;
            first.SetBounds(0, 0, cell, center.Height);
            second.SetBounds(cell + 12, 0, center.Width - cell - 12, center.Height);
        };
        center.Resize += (o, e) => sizePanes();
        sizePanes();

        var foot = Box(desk, 16, desk.Height - 123, w - 32, 108);
        foot.Anchor = AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Bottom;
        stat = L(foot, "", 16, 7, 126, 32, Ft(10, true), Teal);
        counts = L(foot, "", 143, 7, 388, 32, Ft(10, true), Ink);
        positions = Choice(foot, 543, 9, wide - 822);
        positions.Anchor = LR;
        positions.SelectedIndexChanged += (o, e) =>
        {
            if (syncing || scene == null)
                return;
            int ix = positions.SelectedIndex - 1;
            if (ix < 0)
                camera.Fit(scene);
            else
            {
                markers.Checked = true;
                camera.FocusMark(scene.Marks[ix], ix);
            }
        };
        report37 = Btn(foot, "CSV 열기", wide - 257, 7, 108, () => ShowPath(ActiveReport()));
        report37.Anchor = TR;
        Btn(foot, "결과 폴더", wide - 140, 7, 125, OpenResults).Anchor = TR;
        detail = L(foot, "", 16, 42, wide - 30, 27, Ft(9), Ink);
        notice = L(foot, "", 16, 70, wide - 566, 27, Ft(9), Muted);
        detail.Anchor = notice.Anchor = LR;
        var help = L(foot, "두 화면 연동    ·    왼쪽 드래그 회전    ·    오른쪽 이동    ·    휠 확대", wide - 536, 70,
                     520, 27, Ft(9), Muted);
        help.TextAlign = ContentAlignment.MiddleRight;
        help.Anchor = TR;
        detail.UseMnemonic = notice.UseMnemonic = leftName.UseMnemonic = rightName.UseMnemonic = false;
        OpenDesk(data.Jobs.LastOrDefault());
        Ready();
    }
    Panel Pane(Panel center, bool result, out View37 view, out Label file)
    {
        var p = Box(center, 0, 0, 600, 400);
        Color hue = result ? Teal : Blue;
        var accent = Box(p, 0, 0, p.Width, 3);
        accent.BackColor = hue;
        accent.Anchor = LR;
        L(p, result ? "02    이상화 결과" : "01    원본 PRT", 17, 6, 186, 39, Ft(11, true), hue);
        file = L(p, "", 200, 7, p.Width - 217, 37, Ft(9), Muted);
        file.TextAlign = ContentAlignment.MiddleRight;
        file.Anchor = LR;
        view = new View37(camera, result) { Bounds = new Rectangle(1, 48, p.Width - 2, p.Height - 49),
                                            Anchor = LR | AnchorStyles.Bottom };
        p.Controls.Add(view);
        return p;
    }

    void SetLimit(int k, double v)
    {
        switch (k)
        {
        case 0:
            s.AssyHole = v;
            break;
        case 1:
            s.AssyBlend = v;
            break;
        case 2:
            s.AssyText = v;
            break;
        case 3:
            s.AssyStep = v;
            break;
        }
    }
    void Options37()
    {
        using (var dialog =
                   new Form { Text = "NX ASSY 3.7.7  ·  상세 설정", StartPosition = FormStartPosition.CenterParent,
                              ClientSize = new Size(604, 307), Font = Ft(9), BackColor = Color.White,
                              FormBorderStyle = FormBorderStyle.FixedDialog, MinimizeBox = false, MaximizeBox = false })
        {
            L(dialog, "결과 저장 폴더", 18, 9, 500, 27, Ft(9, true), Ink);
            L(dialog, "조립품 참조 폴더  ·  선택 사항", 18, 82, 500, 27, Ft(9, true), Ink);
            L(dialog, "파일명 제외어  ·  쉼표로 구분", 18, 156, 500, 27, Ft(9, true), Ink);
            var fields = new TextBox[3];
            string[] text = { s.Folder, s.ReferenceFolder, s.Exclusions };
            for (int i = 0; i < 3; i++)
            {
                var input = fields[i] =
                    new TextBox { Text = text[i], Bounds = new Rectangle(18, 39 + i * 74, i == 2 ? 568 : 473, 32) };
                dialog.Controls.Add(input);
                if (i < 2)
                    B(dialog, "선택", 500, 35 + i * 74, 86,
                      () =>
                      {
                          using (var picker = new FolderBrowserDialog {
                              SelectedPath = input.Text
                          }) if (picker.ShowDialog(dialog) == DialogResult.OK) input.Text = picker.SelectedPath;
                      });
            }
            B(dialog, "취소", 390, 244, 89, () => dialog.DialogResult = DialogResult.Cancel);
            B(dialog, "적용", 488, 244, 98,
              () =>
              {
                  if (!Path.IsPathRooted(fields[0].Text))
                      throw new Exception("결과 폴더의 전체 경로를 지정하십시오.");
                  if (fields[1].Text != "" && !Directory.Exists(fields[1].Text))
                      throw new Exception("참조 폴더를 확인하십시오.");
                  s.Folder = Path.GetFullPath(fields[0].Text);
                  s.ReferenceFolder = fields[1].Text;
                  s.Exclusions = fields[2].Text;
                  data.Save();
                  Ready();
                  dialog.DialogResult = DialogResult.OK;
              },
              Blue);
            dialog.ShowDialog(this);
        }
    }
    string ActiveReport()
    {
        if (currentJob == null)
            return "";
        if (openPath != "" && openPath == currentJob.LastPreview)
            return currentJob.PreviewReport;
        return File.Exists(currentJob.Review) ? currentJob.Review : currentJob.PreviewReport;
    }
    void OpenResults()
    {
        if (currentJob != null && openPath != "" && openPath == currentJob.Comparison && File.Exists(currentJob.Ideal))
            ShowPath(Path.GetDirectoryName(currentJob.Ideal));
        else if (currentJob != null && Directory.Exists(currentJob.Folder))
            ShowPath(currentJob.Folder);
        else if (File.Exists(openPath))
            ShowPath(Path.GetDirectoryName(openPath));
        else
            OpenDir(s.Folder);
    }
    void Start37(bool scan)
    {
        if (busy || currentJob == null)
            return;
        if (!File.Exists(Flow.FindNx("run_journal.exe", s.Runner)))
            Runner();
        if (!File.Exists(Flow.FindNx("run_journal.exe", s.Runner)))
        {
            DeskFailure("NX 경로를 지정하십시오.");
            return;
        }
        Batch(scan ? "scan" : "cad");
    }
    void ShowWorkspace()
    {
        if (busy)
            return;
        deskActive = false;
        desk.Hide();
        workspace.Show();
        workspace.BringToFront();
        properties.Refresh();
        filter.Checked = false;
        foreach (ListViewItem it in queue.Items)
        {
            it.Selected = it.Tag == currentJob;
            if (it.Selected)
                it.EnsureVisible();
        }
        UpdateButtons();
    }
    void OpenDesk(Job j)
    {
        deskActive = true;
        workspace.Hide();
        desk.Show();
        desk.BringToFront();
        syncing = true;
        inputs.Items.Clear();
        foreach (var q in data.Jobs)
            inputs.Items.Add((q.Direct ? "I_PRT  ·  " : "") + q.Source);
        var values = new[] { s.AssyHole, s.AssyBlend, s.AssyText, s.AssyStep };
        for (int i = 0; i < 4; i++)
        {
            double v = values[i];
            limits[i].Value = Double.IsNaN(v) ? 0 : (decimal)Math.Max(0, Math.Min(100000, v));
        }
        syncing = false;
        SelectJob(data.Jobs.Contains(j) ? j : data.Jobs.LastOrDefault());
    }
    void DeskState()
    {
        if (desk == null)
            return;
        bool active = !busy && currentJob != null;
        cancel37.Enabled = busy;
        execute37.Enabled = preview37.Enabled = delete37.Enabled = active;
        report37.Enabled = active && File.Exists(ActiveReport());
        promote.Enabled = !busy && (currentJob == null || !currentJob.Direct);
        syncing = true;
        promote.Checked = (currentJob == null || !currentJob.Direct) && s.Promote;
        syncing = false;
    }
    void BindJob(Job j)
    {
        currentJob = j;
        syncing = true;
        if (inputs.Items.Count > data.Jobs.Count)
            inputs.Items.RemoveAt(inputs.Items.Count - 1);
        if (j == null)
            inputs.Items.Add("원본 PRT를 선택하세요.");
        inputs.SelectedIndex = j == null ? inputs.Items.Count - 1 : data.Jobs.IndexOf(j);
        deskTips.SetToolTip(inputs, j == null ? "원본 PRT를 불러오세요." : j.Source);
        syncing = false;
        DeskState();
    }
    void SelectJob(Job j)
    {
        BindJob(j);
        ClearBook();
        if (j != null)
        {
            string path = File.Exists(j.Comparison) ? j.Comparison : j.LastPreview;
            if (!String.IsNullOrEmpty(path))
                TryBook(path);
            if (!String.IsNullOrEmpty(j.Note))
                Message(j.Note);
            DeskState();
        }
    }
    void Message(string message)
    {
        notice.Text = (message ?? "").Replace("\r", " ").Replace("\n", "  ");
        notice.ForeColor = Muted;
        deskTips.SetToolTip(notice, message);
    }
    void DeskFailure(string text, bool stopped = false)
    {
        Message(text);
        notice.ForeColor = Color.Firebrick;
        stat.Text = stopped ? "중지" : "실행 중단";
        stat.ForeColor = Color.Firebrick;
        if (scene == null || scene.After == null)
        {
            after.Empty = stopped ? "사용자가 중지했습니다" : "결과를 만들지 못했습니다";
            after.Hint = "아래 상태와 실행 로그를 확인하세요.";
            after.Invalidate();
        }
    }
    void ClearBook()
    {
        book = null;
        openPath = "";
        scene = null;
        syncing = true;
        parts.Items.Clear();
        positions.Items.Clear();
        syncing = false;
        DisplayPart(null);
        Message("기존 자료는 [비교 불러오기]에서 review.nxcmp를 선택하세요.");
    }
    void Live37(Job j, string path, string message)
    {
        if (j != currentJob)
            BindJob(j);
        if (String.IsNullOrEmpty(path))
        {
            if (openPath != "" || scene != null)
                ClearBook();
            stat.Text = "처리 중";
            before.Empty = "원본을 불러오는 중입니다";
            before.Hint = "NX에서 원본 3D를 생성하면 여기에 표시됩니다.";
            before.Invalidate();
        }
        else
            TryBook(path);
        Message(message);
        if (scene != null && scene.After != null && File.Exists(j.Ideal))
            rightName.Text = Path.GetFileName(j.Ideal);
    }
    void Example37()
    {
        if (!File.Exists(examplePath))
            examplePath = Index37.Example();
        BindJob(null);
        inputs.Items[inputs.SelectedIndex] = "[예제]   DEMO_PANEL.prt   ·   3D 비교 체험";
        ClearBook();
        TryBook(examplePath);
        Message("예제 보기   ·   Open CASCADE 시험 형상   ·   실제 NX 작업과 분리된 예제입니다.");
    }
    void ReadComparison()
    {
        using (var picker = new OpenFileDialog { Filter = "NX ASSY 비교 (*.nxcmp)|*.nxcmp" })
        {
            if (picker.ShowDialog(this) != DialogResult.OK)
                return;
            OpenComparison(picker.FileName);
        }
    }
    void OpenComparison(string path)
    {
        BindJob(null);
        inputs.Items[inputs.SelectedIndex] = "[저장된 비교]   " + path;
        ClearBook();
        TryBook(path);
        Message(path);
    }
    void TryBook(string path)
    {
        try
        {
            if (book == null || openPath != path)
            {
                ClearBook();
                book = new Index37(path);
                openPath = path;
            }
            int old = book.Parts.Count;
            if (!book.Refresh())
            {
                if (book.Parts.Count == 0)
                {
                    stat.Text = busy ? "처리 중" : "비교 대기";
                    detail.Text = "표시할 형상이 아직 없습니다.";
                    before.Empty = busy ? "원본을 불러오는 중입니다" : "원본 형상 없음";
                    before.Hint = "NX에서 원본 3D를 생성하면 여기에 표시됩니다.";
                    before.Invalidate();
                }
                return;
            }
            syncing = true;
            parts.BeginUpdate();
            try
            {
                for (int i = Math.Max(0, old - 1); i < book.Parts.Count; i++)
                {
                    if (i < parts.Items.Count)
                        parts.Items[i] = book.Parts[i];
                    else
                        parts.Items.Add(book.Parts[i]);
                }
                int target = book.Parts.Count - 1;
                if (!busy)
                {
                    int first = book.Parts.FindIndex(x => (x.Flags & 3) != 0);
                    if (first >= 0)
                        target = first;
                }
                parts.SelectedIndex = target;
            }
            finally
            {
                parts.EndUpdate();
                syncing = false;
            }
            DisplayPart((Record37)parts.SelectedItem);
        }
        catch (Exception e)
        {
            detail.Text = "비교 자료를 열 수 없습니다.  " + e.Message;
            detail.ForeColor = Color.Firebrick;
            deskTips.SetToolTip(detail, detail.Text);
        }
    }
    void ResetView37(bool top)
    {
        syncing = true;
        if (positions.Items.Count > 0)
            positions.SelectedIndex = 0;
        syncing = false;
        camera.Fit(scene, top);
    }
    void DisplayPart(Record37 rec)
    {
        bool same = scene != null && rec != null && scene.Item.Prefix == rec.Prefix && scene.Before != null;
        scene = rec == null ? null : new Scene37(rec, book.Preview, scene);
        before.Scene = after.Scene = scene;
        stat.ForeColor = Teal;
        detail.ForeColor = Ink;
        leftName.Text = currentJob == null ? "" : Path.GetFileName(currentJob.Source);
        rightName.Text = "";
        before.Empty = currentJob == null ? "PRT 파일을 여세요" : "원본 표시 준비";
        before.Hint = currentJob == null ? "[PRT 불러오기]를 누르거나 이곳에 파일을 놓으세요."
                                         : "미리보기 또는 이상화 실행을 누르세요.";
        after.Empty = "이상화 결과 대기";
        after.Hint = "NX에서 저장과 검증이 끝나면 여기에 표시됩니다.";
        counts.Text = "홀    —       블렌드    —       음각    —       단차    —";
        stat.Text = "준비";
        detail.Text = currentJob == null ? "원본 PRT를 선택하거나 [예제 보기]로 전후 형상을 확인하세요."
                                         : "입력   ·   " + currentJob.Source;
        syncing = true;
        positions.Items.Clear();
        positions.Enabled = false;
        if (scene != null)
        {
            leftName.Text = rec.Name;
            bool preview = book.Preview || rec.Status == "preview";
            bool draft = rec.Status == "working";
            stat.Text = (openPath == examplePath ? "예제  ·  " : "") + rec.Label;
            if (rec.Status == "partial" || rec.Status == "error")
                stat.ForeColor = Color.Firebrick;
            if (scene.Before == null)
            {
                before.Empty = "원본 형상 없음";
                before.Hint = "부품 상태와 아래 안내를 확인하세요.";
            }
            if (scene.After != null)
                rightName.Text = (rec.Flags & 4) != 0 ? "원본과 동일"
                                 : currentJob != null && File.Exists(currentJob.Ideal)
                                     ? Path.GetFileName(currentJob.Ideal)
                                     : rec.Name + "  ·  처리 후";
            else if (preview)
            {
                after.Empty = "미리보기 모드";
                after.Hint = "후보만 표시합니다. 결과를 만들려면 이상화 실행을 누르세요.";
            }
            else if (!draft)
            {
                after.Empty = "결과 형상 없음";
                after.Hint = "저장 및 표시 상태를 아래에서 확인하세요.";
            }
            counts.Text = String.Format("홀   {0}       블렌드   {1}       음각   {2}       단차   {3}", rec.Holes,
                                        rec.Blends, rec.Texts, scene.Levels);
            detail.Text = scene.Problem + rec.Message;
            if (scene.Marks.Length > 5000)
                detail.Text += "   ·   위치 목록은 처음 5,000개까지 표시합니다.";
            if (scene.Problem != "" || (rec.Flags & 16) != 0)
                detail.ForeColor = Color.Firebrick;
            positions.BeginUpdate();
            positions.Items.Add("전체 위치   ·   " + scene.Marks.Length + "개");
            for (int i = 0; i < Math.Min(5000, scene.Marks.Length); i++)
                positions.Items.Add((i + 1) + "    " + scene.Marks[i]);
            positions.SelectedIndex = 0;
            positions.Enabled = scene.Marks.Length > 0;
            positions.EndUpdate();
            deskTips.SetToolTip(parts, rec.Source);
        }
        syncing = false;
        deskTips.SetToolTip(detail, detail.Text);
        if (!same || camera.Selected >= 0)
            camera.Fit(scene);
        else
        {
            camera.Selected = -1;
            camera.Refresh();
        }
    }
}
}
