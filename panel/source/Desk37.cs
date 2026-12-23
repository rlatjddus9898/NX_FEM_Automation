using System;
using System.Collections.Generic;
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
    Label notice, leftName, rightName, stat;
    CheckBox promote;
    Button preview37, idealSelected37, idealAll37, cancel37, delete37;
    readonly NumericUpDown[] limits = new NumericUpDown[3];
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
            s.AssyText = v;
            break;
        case 2:
            s.AssyStep = v;
            break;
        }
    }
    void Options37()
    {
        using (var dialog = new Form {
            Text = "설정", StartPosition = FormStartPosition.CenterParent,
            ClientSize = new Size(614, 356), Font = Ft(9), BackColor = Color.White,
            AutoScaleMode = AutoScaleMode.None, AutoScroll = true,
            FormBorderStyle = FormBorderStyle.FixedDialog, MinimizeBox = false, MaximizeBox = false })
        {
            var fields = new TextBox[3];
            string[] values = { currentJob == null ? "각 원본 PRT 옆에 파일명_i 폴더를 만듭니다." : ResultPaths.Root(currentJob), s.Exclusions, s.Lines };
            string[] names = { "결과 저장 폴더  ·  입력별 자동 생성", "파일명 제외어  ·  쉼표로 구분",
                               "수동 분할선  ·  로컬 시작점과 방향    예) 100,0 0,1;0,80 1,0" };
            int[] tops = { 10, 80, 230 };
            for (int i = 0; i < fields.Length; i++)
            {
                L(dialog, names[i], 18, tops[i], 577, 25, Ft(9,true), Ink);
                fields[i] = new TextBox { Text = values[i],
                    Bounds = new Rectangle(18, tops[i] + 27, 578, 28), ReadOnly = i == 0 };
                dialog.Controls.Add(fields[i]);
            }
            L(dialog, "홀 메우기 범위", 18, 150, 160, 30, Ft(9,true), Ink);
            var holeMode = Choice(dialog, 209, 151, 387);
            foreach (HoleSelection mode in Enum.GetValues(typeof(HoleSelection)))
                holeMode.Items.Add(Settings.HoleScopeLabel(mode));
            holeMode.SelectedIndex = (int)s.HoleMode;
            var allFaces = new CheckBox { Text = "외곽·단차 등 모든 면으로 분할", Checked = s.AllFaces, Bounds = new Rectangle(18, 190, 283, 30) };
            var outer = new CheckBox { Text = "비정형 외곽 보조 분할", Checked = s.CutOutline, Bounds = new Rectangle(316, 190, 274, 30) };
            dialog.Controls.Add(allFaces);
            dialog.Controls.Add(outer);
            Action toolMode=() => { outer.Enabled=fields[2].Enabled=!allFaces.Checked; };
            allFaces.CheckedChanged += (sender,args) => toolMode();
            toolMode();
            dialog.CancelButton = B(dialog, "취소", 391, 303, 95, () => dialog.DialogResult = DialogResult.Cancel);
            dialog.AcceptButton = B(dialog, "적용", 495, 303, 101, () =>
            {
                var updated = s.WithIdealOptions(fields[1].Text, (HoleSelection)holeMode.SelectedIndex,
                    fields[2].Text, allFaces.Checked, outer.Checked);
                data.Config = updated;
                properties.SelectedObject = updated;
                data.Save();
                Ready();
                dialog.DialogResult = DialogResult.OK;
            }, Blue);
            dialog.ShowDialog(this);
        }
    }
    void OpenResults()
    {
        if(currentJob!=null && Directory.Exists(ResultPaths.Root(currentJob)))
        {ShowPath(ResultPaths.Root(currentJob));return;}
        var row = DisplayedPart37();
        var active = CurrentFemJob();
        if (active != null && active.HasQuickMesh && (active != currentJob || Branch == null || Branch.Key == "" ||
            (row != null && String.Equals(active.Ideal,row.Output,StringComparison.OrdinalIgnoreCase))))
            ShowPath(Path.GetDirectoryName(active.Fem));
        else if (Branch != null && Branch.Key != "" && row != null && File.Exists(row.Output))
            ShowPath(Path.GetDirectoryName(row.Output));
        else if (active != null && File.Exists(active.Fem))
            ShowPath(Path.GetDirectoryName(active.Fem));
        else if (currentJob != null && openPath != "" && openPath == currentJob.Comparison && File.Exists(currentJob.Ideal))
            ShowPath(Path.GetDirectoryName(currentJob.Ideal));
        else if (currentJob != null && Directory.Exists(currentJob.Folder))
            ShowPath(currentJob.Folder);
        else if (File.Exists(openPath))
            ShowPath(Path.GetDirectoryName(openPath));
        else
            throw new Exception("먼저 원본 PRT를 불러오세요.");
    }
    bool EnsureRunner37()
    {
        if (!File.Exists(Flow.FindNx("run_journal.exe", s.Runner))) Runner();
        if (File.Exists(Flow.FindNx("run_journal.exe", s.Runner))) return true;
        DeskFailure("NX 경로를 지정하십시오.");
        return false;
    }
    void Start37(bool scan, bool autoPreview = false)
    {
        if (!scan) { StartIdeal37(false); return; }
        if (busy || currentJob == null || !EnsureRunner37()) return;
        if (autoPreview)
        {
            showIdealOptions = true;
            DeskState();
        }
        Batch("scan");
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
        ResetTree37();
        var values = new[] { s.AssyHole, s.AssyText, s.AssyStep };
        for (int i = 0; i < limits.Length; i++)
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
        TreeButtons37();
        UpdateFemActions();
        Folder37();
        inputs.Invalidate();
        cancel37.Visible=cancel37.Enabled = busy;
        preview37.Enabled = active;
        promote.Enabled = !busy && (currentJob == null || !currentJob.Direct);
        syncing = true;
        promote.Checked = (currentJob == null || !currentJob.Direct) && s.Promote;
        syncing = false;
    }
    void BindJob(Job j, TreeNode focus = null)
    {
        if(currentJob!=j)SetDone37(false);
        if (j == null) CheckRoots37(false);
        showIdealOptions = false;
        currentJob = j;
        syncing = true;
        if (inputs.Nodes.Count > data.Jobs.Count)
            inputs.Nodes.RemoveAt(inputs.Nodes.Count - 1);
        inputs.SelectedNode = focus ?? (j != null && roots37.ContainsKey(j) ? roots37[j] : null);
        syncing = false;
        DeskState();
    }
    void SelectJob(Job j, string requested = null, TreeNode focus = null)
    {
        BindJob(j, focus);
        string path = requested ?? (j == null ? "" : j.PreferredReview37());
        if (focus == null && j != null && String.Equals(path, j.Comparison, StringComparison.OrdinalIgnoreCase))
            SelectPanelOwner37(j);
        if (j != null && Branch != null && Branch.Job==j && (focus!=null || Branch.Key!="") &&
            File.Exists(Branch.Part.Prototype.Comparison)) path=Branch.Part.Prototype.Comparison;
        ClearBook();
        if (j != null)
        {
            if (!String.IsNullOrEmpty(path) && File.Exists(path))
                TryBook(path, focus != null);
            else if (focus!=null) DisplayPart(null,true);
            if (!j.Direct && openPath == j.LastPreview && File.Exists(openPath))
            {
                showIdealOptions = true;
                Message("트리에서 F5를 누르면 하위 목록을 다시 읽습니다.");
            }
            else if (j.HasQuickMesh)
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
        message = (message ?? "").Replace("미리보기 후보 ", "후보 ").Replace("미리보기", "입력 확인");
        notice.Text = message.Replace("\r", " ").Replace("\n", "  ");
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
        DisplayPart(null);
        Message("PRT를 불러온 뒤 트리에서 이상화 대상을 선택하세요.");
    }
    void Live37(Job j, string path, string message)
    {
        if (j != currentJob)
            BindJob(j);
        if (String.IsNullOrEmpty(path))
        {
            if (openPath != "" || scene != null)
                ClearBook();
            after.SetBoundary(null);
            stat.Text = "처리 중";
            before.Empty = "원본을 불러오는 중입니다";
            before.Hint = "NX에서 원본 3D를 생성하면 여기에 표시됩니다.";
            before.Invalidate();
        }
        else
        {
            TreeNode root;
            if (path == j.Comparison && roots37.TryGetValue(j, out root) &&
                ((Branch37)root.Tag).Comparison != path)
                RefreshTree37(j, path);
            TryBook(path);
        }
        if (scene == null && !String.IsNullOrEmpty(path) && stat.Text != "비교 오류")
            stat.Text = "처리 중";
        if (message!=null && message.StartsWith("미리보기 ",StringComparison.Ordinal))
            message = "입력 " + message.Substring("미리보기 ".Length);
        Message(message);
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
        var node = inputs.Nodes.Add("");
        inputs.SetCaption(node,name,"");
        node.ToolTipText = name + "\n" + path;
        inputs.SelectedNode = node;
        syncing = false;
        blank37.Visible = false;

        if (data.Jobs.Count == 0)
            fileCount37.Text = name.StartsWith("[예제]") ? "예제" : "읽기 전용";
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
        string fullPath = Path.GetFullPath(path);
        var owner = data.Jobs.FirstOrDefault(j => String.Equals(j.Comparison, fullPath, StringComparison.OrdinalIgnoreCase));
        if (owner != null && roots37.ContainsKey(owner))
        {
            RefreshTree37(owner, owner.Comparison);
            SelectJob(owner, owner.Comparison);
            return;
        }
        BindJob(null);
        AddReviewEntry37(Path.GetFileName(Path.GetDirectoryName(path)), path);
        ClearBook();
        TryBook(path);
        Message(path);
    }
    void TryBook(string path, bool explicitSelection = false)
    {
        try
        {
            if (book == null || openPath != path)
            {
                ClearBook();
                book = new Index37(path);
                openPath = path;
            }
            if (!book.Refresh())
            {
                if (book.Parts.Count == 0)
                {
                    if (!busy && !book.Preview && Branch != null)
                    {
                        DisplayPart(null,true);
                        if (scene!=null || after.Overlay != null) return;
                    }
                    stat.Text = busy ? "처리 중" : "비교 대기";
                    before.Empty = busy ? "원본을 불러오는 중입니다" : "원본 형상 없음";
                    before.Hint = "NX에서 원본 3D를 생성하면 여기에 표시됩니다.";
                    before.Invalidate();
                }
                return;
            }
            // The tree owns the selected part. A streaming journal can still
            // show the latest available record without changing that selection.
            int target;
            if (!busy && currentJob != null && Branch != null && Branch.Job == currentJob &&
                (explicitSelection || !book.Preview || Branch.Key != ""))
                target = Branch.Part.Find(book.Parts);
            else
            {
                // Hidden rows from older review streams must not replace a
                // visible panel in either comparison pane.
                Predicate<Record37> visible = x => (currentJob != null &&
                    String.Equals(currentJob.Source,x.Source,StringComparison.OrdinalIgnoreCase)) ||
                    !PartTree37.SkipInTree(PartRow37.FromRecord(x));
                target = busy ? -1 : book.Parts.FindIndex(x => (x.Flags & 3) != 0 && visible(x));
                if (target < 0) target = book.Parts.FindLastIndex(visible);
            }
            var record = target < 0 ? null : book.Parts[target];
            if (!busy && currentJob == null && book.Parts.Count > 1)
                record = ReadOnlyParts37(record);
            if (!busy && !explicitSelection && book.Preview)
            {
                SyncSelectedPart37(record);
                if (Branch!=null && Branch.Job==currentJob && File.Exists(Branch.Part.Prototype.Comparison) &&
                    !String.Equals(openPath,Branch.Part.Prototype.Comparison,StringComparison.OrdinalIgnoreCase))
                {
                    TryBook(Branch.Part.Prototype.Comparison,true);
                    return;
                }
            }
            DisplayPart(record,explicitSelection || !book.Preview);
        }
        catch (Exception e)
        {
            string error = "비교 자료를 열 수 없습니다.  " + e.Message;
            before.Empty = "비교 파일을 확인하세요";
            before.Hint = "기존 작업 폴더에서 review.nxcmp를 선택하세요.";
            after.Empty = "비교 자료 없음";
            after.Hint = "같은 폴더에 형상 파일이 있는지 확인하세요.";
            before.Invalidate();
            after.Invalidate();
            stat.Text = "비교 오류";
            stat.ForeColor = Color.Firebrick;
            Log(error + "  ·  " + path);
            deskTips.SetToolTip(stat, error);
        }
    }
    // A standalone nxcmp has no input Job. Keep its parts navigable in the
    // same tree without making the review or its children executable.
    Record37 ReadOnlyParts37(Record37 preferred)
    {
        var root = inputs.SelectedNode;
        if (root == null) return preferred;
        TreeNode chosen = null;
        syncing = true;
        inputs.BeginUpdate();
        try
        {
            root.Nodes.Clear();
            foreach (var item in book.Parts)
            {
                var row = PartRow37.FromRecord(item);
                if (PartTree37.SkipInTree(row)) continue;
                var node = root.Nodes.Add("");
                inputs.SetCaption(node,item.Name,"");
                node.Tag = item;
                node.ToolTipText = item.Name + row.Detail + "\n" + item.Source;
                if (chosen == null || item == preferred) chosen = node;
            }
            root.Expand();
            inputs.SelectedNode = chosen ?? root;
        }
        finally { inputs.EndUpdate(); syncing = false; }
        return chosen == null ? null : (Record37)chosen.Tag;
    }
    void DisplayPart(Record37 rec, bool treePick=false)
    {
        if (treePick && !busy && currentJob!=null && !currentJob.Direct && Branch!=null && Branch.Job==currentJob)
            rec=currentJob.SourceViews.Resolve(Branch.Part,rec);
        bool same = scene != null && rec != null && scene.Item.Prefix == rec.Prefix && scene.Before != null;
        bool original = !busy && Branch!=null && Branch.Job==currentJob && Branch.Part.Prototype.Restored;
        scene = rec == null ? null : new Scene37(rec, book==null || book.Preview || original, scene, loadMarks: false);
        before.Scene = after.Scene = scene;
        stat.ForeColor = Teal;
        leftName.Text = currentJob == null ? "" : Path.GetFileName(currentJob.Source);
        rightName.Text = "";
        before.Empty = currentJob == null ? "PRT 파일을 여세요" : "원본 표시 준비";
        before.Hint = currentJob == null ? "[PRT 불러오기]를 누르거나 이곳에 파일을 놓으세요."
                                         : "다시 읽기, 선택 이상화 또는 전체 이상화를 누르세요.";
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
        stat.Text = "준비";
        deskTips.SetToolTip(leftName, currentJob == null ? "" : currentJob.Source);
        if (scene != null)
        {
            leftName.Text = rec.Name;
            bool preview = original || book==null || book.Preview || rec.Status == "preview";
            bool draft = rec.Status == "working";
            stat.Text = openPath == examplePath ? "예제" + (rec.Label=="" ? "" : "  ·  "+rec.Label) : rec.Label;
            if (rec.Status == "partial" || rec.Status == "error")
                stat.ForeColor = Color.Firebrick;
            if (scene.Before == null)
            {
                before.Empty = "원본 형상 없음";
                before.Hint = "트리에서 부품을 선택하고 아래 안내를 확인하세요.";
            }
            if (scene.After != null)
                rightName.Text = (rec.Flags & 4) != 0 ? "원본과 동일" : rec.Name + "  ·  처리 후";
            else if (preview)
            {
                after.Empty = "이상화 결과 대기";
                after.Hint = "결과를 만들려면 선택 이상화 또는 전체 이상화를 누르세요.";
            }
            else if (rec.Status == "container" && rec.Label == "미선택")
            {
                after.Empty = "이번 실행에서 미선택";
                after.Hint = "이 부품을 처리하려면 트리에서 선택 이상화를 실행하세요.";
            }
            else if (!draft)
            {
                after.Empty = "결과 형상 없음";
                after.Hint = "저장 및 표시 상태를 아래에서 확인하세요.";
            }
            deskTips.SetToolTip(leftName, rec.Source);
            if (scene.Problem != "" || (rec.Flags & 16) != 0)
            {
                stat.ForeColor = Color.Firebrick;
                Log(scene.Problem + rec.Message);
            }
        }
        if (original)
        {
            stat.Text="원본";
            stat.ForeColor=Ink;
        }
        UpdatePartFiles37();
        if (!busy) Meter37(-1);
        if (!same) camera.Fit(scene);
        else camera.Refresh();
    }
}
}
