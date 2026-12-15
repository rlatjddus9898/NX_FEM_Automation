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
    ComboBox parts, positions;
    Label runnerLabel, notice, detail, leftName, rightName, stat;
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
            L(dialog, "참조 폴더는 선택한 PRT가 있는 폴더로 자동 지정됩니다.", 18, 87, 565, 36, Ft(9), Muted);
            L(dialog, "파일명 제외어  ·  쉼표로 구분", 18, 156, 500, 27, Ft(9, true), Ink);
            var fields = new TextBox[2];
            string[] text = { s.Folder, s.Exclusions };
            for (int i = 0; i < 2; i++)
            {
                var input = fields[i] =
                    new TextBox { Text = text[i], Bounds = new Rectangle(18, 39 + i * 148, i == 1 ? 568 : 473, 32) };
                dialog.Controls.Add(input);
                if (i == 0)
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
                  s.Folder = Path.GetFullPath(fields[0].Text);
                  s.Exclusions = fields[1].Text;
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
        if (currentJob != null && File.Exists(currentJob.Fem))
            ShowPath(Path.GetDirectoryName(currentJob.Fem));
        else if (currentJob != null && openPath != "" && openPath == currentJob.Comparison && File.Exists(currentJob.Ideal))
            ShowPath(Path.GetDirectoryName(currentJob.Ideal));
        else if (currentJob != null && Directory.Exists(currentJob.Folder))
            ShowPath(currentJob.Folder);
        else if (File.Exists(openPath))
            ShowPath(Path.GetDirectoryName(openPath));
        else
            OpenDir(s.Folder);
    }
    void Start37(bool scan, bool autoPreview = false)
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
        if (!scan) showIdealOptions = false;
        Batch(scan ? "scan" : "cad", !autoPreview && allInputs37.Checked);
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
        if (expanded37)
            ToggleRail37();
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
        fileCount37.Text = data.Jobs.Count == 0 && inputs.Items.Count > 0 ? "읽기 전용" : data.Jobs.Count + "개";
        blank37.Visible = inputs.Items.Count == 0;
        allInputs37.Enabled = active && data.Jobs.Count > 1;
        if (data.Jobs.Count < 2 || currentJob == null)
            allInputs37.Checked = false;
        RunLabel37();
        UpdateFemActions();
        Folder37();
        inputs.Invalidate();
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
        showIdealOptions = false;
        currentJob = j;
        syncing = true;
        if (inputs.Items.Count > data.Jobs.Count)
            inputs.Items.RemoveAt(inputs.Items.Count - 1);
        inputs.SelectedIndex = data.Jobs.IndexOf(j);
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
            if (j.HasQuickMesh)
                Message(j.Result + "   ·   " + j.Fem);
            else if (j.Direct && j.CanGenerate)
                Message("I_PRT 준비 완료   ·   [FEM 생성]을 누르세요.   " + j.Ideal);
            else if (!String.IsNullOrEmpty(j.Note))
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
        Meter37(-1);
        notice.ForeColor = Color.Firebrick;
        stat.Text = stopped ? "중지" : "실행 중단";
        stat.ForeColor = Color.Firebrick;
        if (scene == null || scene.After == null)
        {
            after.Empty = stopped ? "사용자가 중지했습니다" : "결과를 만들지 못했습니다";
            after.Hint = "아래 상태와 실행 기록을 확인하세요.";
            after.Invalidate();
        }
    }
    void ClearBook()
    {
        Meter37(-1);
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
        if (scene == null && !String.IsNullOrEmpty(path) && stat.Text != "비교 오류")
            stat.Text = "처리 중";
        Message(message);
        if (scene != null && scene.After != null && File.Exists(j.Ideal))
            rightName.Text = Path.GetFileName(j.Ideal);
    }
    void Example37()
    {
        if (!File.Exists(examplePath))
            examplePath = Index37.Example();
        BindJob(null);
        AddReviewEntry37("[예제] DEMO_PANEL.prt", examplePath);
        ClearBook();
        TryBook(examplePath);
        Message("예제 보기   ·   Open CASCADE 시험 형상   ·   실제 NX 작업과 분리된 예제입니다.");
    }
    void AddReviewEntry37(string name, string path)
    {
        syncing = true;
        inputs.Items.Add(name);
        inputs.SelectedIndex = inputs.Items.Count - 1;
        syncing = false;
        blank37.Visible = false;
        deskTips.SetToolTip(inputs, path);
        if (data.Jobs.Count == 0)
            fileCount37.Text = name.StartsWith("[예제]") ? "예제" : "읽기 전용";
        if (expanded37)
            ToggleRail37();
    }
    void ReadComparison()
    {
        using (var picker = new OpenFileDialog { Filter = "NX ASSY 비교 (*.nxcmp)|*.nxcmp" })
        {
            string directory = File.Exists(openPath) && openPath != examplePath ? Path.GetDirectoryName(openPath)
                               : currentJob != null && Directory.Exists(currentJob.Folder) ? currentJob.Folder
                                                                                           : s.Folder;
            if (Directory.Exists(directory))
                picker.InitialDirectory = directory;
            picker.Title = "3.7 비교 불러오기  ·  review.nxcmp";
            if (picker.ShowDialog(this) != DialogResult.OK)
                return;
            LoadSavedComparison(picker.FileName);
        }
    }
    public void LoadSavedComparison(string path)
    {
        BindJob(null);
        AddReviewEntry37(Path.GetFileName(Path.GetDirectoryName(path)), path);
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
            before.Empty = "비교 파일을 확인하세요";
            before.Hint = "기존 작업 폴더에서 review.nxcmp를 선택하세요.";
            after.Empty = "비교 자료 없음";
            after.Hint = "같은 폴더에 형상 파일이 있는지 확인하세요.";
            before.Invalidate();
            after.Invalidate();
            stat.Text = "비교 오류";
            stat.ForeColor = Color.Firebrick;
            Log(detail.Text + "  ·  " + path);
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
        ShowPosition37();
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
        if (currentJob != null && currentJob.Direct && currentJob.CanGenerate)
        {
            before.Empty = Path.GetFileName(currentJob.Ideal);
            before.Hint = "저장된 I_PRT를 사용합니다.";
        }
        after.Empty = "이상화 결과 대기";
        after.Hint = "NX에서 저장과 검증이 끝나면 여기에 표시됩니다.";
        if (currentJob != null && currentJob.Direct && currentJob.CanGenerate)
        {
            after.Empty = currentJob.HasQuickMesh ? "FEM 생성 완료" : "FEM 생성 준비 완료";
            after.Hint = currentJob.HasQuickMesh ? "[FEM 열기]로 결과를 확인하세요." : "오른쪽 위 [FEM 생성]을 누르세요.";
        }
        group37 = 0;
        camera.Group = 0;
        stat.Text = "준비";
        detail.Text = currentJob == null ? "PRT를 선택하거나 창에 끌어 놓으세요."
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
            detail.Text = scene.Problem + rec.Message;
            if (scene.Marks.Length > 5000)
                detail.Text += "   ·   위치 목록은 처음 5,000개까지 표시합니다.";
            if (scene.Problem != "" || (rec.Flags & 16) != 0)
                detail.ForeColor = Color.Firebrick;
            deskTips.SetToolTip(parts, rec.Source);
        }
        syncing = false;
        previousPart.Enabled = parts.SelectedIndex > 0;
        nextPart.Enabled = parts.SelectedIndex >= 0 && parts.SelectedIndex < parts.Items.Count - 1;
        parts.Enabled = parts.Items.Count > 0;
        RefreshMarks37();
        if (!busy)
            Meter37(-1);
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
