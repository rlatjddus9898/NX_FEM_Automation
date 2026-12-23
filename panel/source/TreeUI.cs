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
    InputTree37 inputs;
    readonly TreeSelection37<TreeNode> selection37 = new TreeSelection37<TreeNode>();
    Button removeAll37;
    bool checking37;
    readonly HashSet<TreeNode> checks37 = new HashSet<TreeNode>();
    readonly Dictionary<Job,TreeNode> roots37 = new Dictionary<Job,TreeNode>();
    sealed class Branch37
    {
        internal Job Job;
        internal PartRow37 Part;
        internal HashSet<string> Hidden;
        internal string Key, Comparison;
    }
    Branch37 Branch
    {
        get { return inputs.SelectedNode == null ? null : inputs.SelectedNode.Tag as Branch37; }
    }
    void TreeControls37(Panel rail, int w, int h)
    {
        Action37(rail, "＋  PRT 불러오기", 16, 10, 149, () => Pick(false), accent37, 33);
        fileCount37 = L(rail, "", 165, 10, w - 179, 32, Ft(8.5f, true), Muted);
        fileCount37.TextAlign = ContentAlignment.MiddleRight;
        int buttonWidth=(w-40)/2;
        delete37 = Action37(rail, "선택 삭제", 16, 50, buttonWidth, () => DeleteTree37(false), null, 32);
        removeAll37 = Action37(rail, "전체 삭제", 24+buttonWidth, 50, w-40-buttonWidth, () => DeleteTree37(true), null, 32);
        delete37.ForeColor = removeAll37.ForeColor = Color.FromArgb(173, 65, 54);
        deskTips.SetToolTip(delete37, "Ctrl로 개별 선택, Shift로 범위 선택 후 Delete로 목록에서 삭제합니다. 하위 부품은 숨깁니다.");
        deskTips.SetToolTip(removeAll37, "등록한 모든 입력과 작업 이력을 목록에서 삭제합니다. 파일은 유지됩니다.");
        var list = inputList37 = Box(rail, 16, 92, w - 32, h - TreeSpace37);
        list.Anchor = AllSides;
        list.BackColor = Line;
        inputs = new InputTree37 { Name = "InputPrtTree", SelectRow = SelectRow37, Command = TreeCommand37, BorderStyle = BorderStyle.None,
                                Bounds = new Rectangle(1, 1, list.Width - 2, list.Height - 2),
                                Font = itemPath37, ItemHeight = Math.Max(24, (Math.Max(itemName37.Height,itemPath37.Height) + 7) & ~1),
                                Indent = 14, Scrollable = true,
                                CheckBoxes = true, HideSelection = false, ShowNodeToolTips = true,
                                BackColor = Color.FromArgb(249, 251, 253), Anchor = AllSides };
        list.Controls.Add(inputs);
        inputs.BeforeExpand += (o, e) => LoadBranch37(e.Node, false);
        inputs.AfterSelect += (o, e) =>
        {
            if (syncing || busy || e.Node == null) return;
            if (e.Action == TreeViewAction.ByKeyboard && (ModifierKeys & (Keys.Control | Keys.Shift)) == 0)
            {
                CheckRoots37(false);
                if (e.Node.Tag is Branch37) selection37.Focus(e.Node);
            }
            var saved = e.Node.Tag as Record37;
            if (saved == null) ChooseBranch37();
            else DisplayPart(saved);
        };
        inputs.AfterCheck += (o, e) =>
        {
            if (e.Node.Checked) checks37.Add(e.Node); else checks37.Remove(e.Node);
            e.Node.BackColor = e.Node.Checked ? Color.FromArgb(208, 232, 251) : Color.Empty;
            if (!checking37 && !syncing)
            {
                if (e.Node.Checked) selection37.Focus(e.Node);
                else selection37.Reset();
                TreeButtons37();
            }
        };
        inputs.BeforeCheck += (o, e) => e.Cancel = !(e.Node.Tag is Branch37);
        var menu = new ContextMenuStrip();
        var refresh = menu.Items.Add("하위 목록 새로고침    F5", null, (o,e) => RefreshAssembly37());
        menu.Opening += (o,e) => refresh.Enabled = !busy && currentJob != null && !currentJob.Direct;
        menu.Items.Add("펼친 목록 전체 선택    Ctrl+A", null, (o,e) => CheckRoots37(true));
        menu.Items.Add("체크 해제    Esc", null, (o,e) => CheckRoots37(false));
        menu.Items.Add("선택 삭제    Del", null, (o,e) => delete37.PerformClick());
        inputs.ContextMenuStrip = menu;
        inputs.NodeMouseClick += (o, e) =>
        {
            if (busy || e.Button != MouseButtons.Right) return;
            if (!checks37.Contains(e.Node)) CheckRoots37(false);
            inputs.SelectedNode = e.Node;
        };
        inputs.Disposed += (o,e) => menu.Dispose();
        lockable.Add(inputs);
        blank37 = L(list, "PRT 파일을 이곳에 놓으세요", 1, 1, list.Width - 2, list.Height - 2, Ft(9), Muted);
        blank37.TextAlign = ContentAlignment.MiddleCenter;
        blank37.Anchor = AllSides;
        blank37.BackColor = inputs.BackColor;
        blank37.Cursor = Cursors.Hand;
        blank37.Click += (o, e) => { if (!busy) Pick(false); };
        blank37.BringToFront();
    }
    void RefreshAssembly37()
    {
        if (busy || currentJob == null || currentJob.Direct) return;
        try
        {
            Start37(true,true);
        }
        catch (Exception ex) { DeskFailure(ex.Message); }
    }
    void TreeButtons37()
    {
        blank37.Visible = inputs.Nodes.Count == 0;
        fileCount37.Text = checks37.Count > 0 ? "선택 " + checks37.Count + "개" :
            data.Jobs.Count == 0 && inputs.Nodes.Count > 0 ? "읽기 전용" : "입력 " + data.Jobs.Count + "개";
        idealSelected37.Enabled = !busy && (checks37.Count > 0
            ? checks37.Any(n => !((Branch37)n.Tag).Job.Direct)
            : Branch != null && !Branch.Job.Direct);
        idealAll37.Enabled = !busy && data.Jobs.Any(j => !j.Direct);
        delete37.Enabled = !busy && (checks37.Count > 0 || Branch != null);
        removeAll37.Enabled = !busy && data.Jobs.Count > 0;
    }
    List<TreeNode> VisibleRows37()
    {
        // Traverse the expanded order, including rows outside the viewport.
        // Read-only comparisons and lazy expansion placeholders have no job.
        var rows = new List<TreeNode>();
        for (var n = inputs.Nodes.Count == 0 ? null : inputs.Nodes[0]; n != null; n = n.NextVisibleNode)
            if (n.Tag is Branch37) rows.Add(n);
        return rows;
    }
    void SetChecks37(HashSet<TreeNode> rows)
    {
        checking37 = true;
        inputs.BeginUpdate();
        try
        {
            foreach (var item in checks37.ToArray())
                if (!rows.Contains(item)) item.Checked = false;
            foreach (var item in rows)
                if (!item.Checked) item.Checked = true;
        }
        finally { inputs.EndUpdate(); checking37 = false; }
        TreeButtons37();
    }
    void CheckRoots37(bool value)
    {
        if (busy) return;
        selection37.Reset();
        SetChecks37(value ? new HashSet<TreeNode>(VisibleRows37()) : new HashSet<TreeNode>());
    }
    bool SelectRow37(TreeNode row, Keys modifiers, bool checkbox)
    {
        if (busy || syncing) return false;
        if (!(row.Tag is Branch37))
        {
            CheckRoots37(false);
            return false;
        }
        bool ctrl = (modifiers & Keys.Control) != 0, shift = (modifiers & Keys.Shift) != 0;
        var visible = ctrl || shift || checkbox ? VisibleRows37() : null;
        var selected = selection37.Click(visible,checks37,row,ctrl,shift,checkbox);
        SetChecks37(selected);
        // A deselected caret must not become the implicit Delete target.
        var focus = (ctrl || shift || checkbox) && !selected.Contains(row)
            ? visible.FirstOrDefault(selected.Contains) : row;
        if (focus != row && focus != null) selection37.Focus(focus);
        inputs.SelectedNode = focus;
        if (focus != null) focus.EnsureVisible();
        TreeButtons37();
        return true;
    }
    bool TreeCommand37(Keys keys)
    {
        if (busy || syncing || !deskActive || (keys & Keys.Alt) != 0) return false;
        var key = keys & Keys.KeyCode;
        if (keys == Keys.Delete)
        {
            // Handle the command here, before the native tree can consume
            // Delete. Text editors and the separate work queue are unaffected.
            try { DeleteTree37(false); }
            catch (Exception ex) { MessageBox.Show(this, ex.Message, "Panel Lab", MessageBoxButtons.OK, MessageBoxIcon.Warning); }
        }
        else if (keys == Keys.F5) RefreshAssembly37();
        else if (keys == (Keys.Control | Keys.A)) CheckRoots37(true);
        else if (keys == Keys.Escape) CheckRoots37(false);
        else if (key == Keys.Space && Branch != null) return SelectRow37(inputs.SelectedNode,keys,true);
        else if ((keys & Keys.Shift) != 0 && Branch != null &&
                 (key == Keys.Up || key == Keys.Down || key == Keys.Home || key == Keys.End))
        {
            var rows = VisibleRows37();
            int i = rows.IndexOf(inputs.SelectedNode);
            if (i < 0) return false;
            selection37.BeginKeyRange(rows, inputs.SelectedNode);
            int next = key == Keys.Home ? 0 : key == Keys.End ? rows.Count-1 :
                       Math.Max(0,Math.Min(rows.Count-1,i + (key == Keys.Up ? -1 : 1)));
            return SelectRow37(rows[next],keys,false);
        }
        else return false;
        return true;
    }
    void ResetTree37()
    {
        inputs.BeginUpdate();
        bool old = syncing;
        syncing = true;
        try
        {
            inputs.Nodes.Clear();
            checks37.Clear();
            selection37.Reset();
            roots37.Clear();
            foreach (Job j in data.Jobs)
            {
                var node = inputs.Nodes.Add("");
                roots37[j] = node;
                RefreshTree37(j, null);
            }
        }
        finally { inputs.EndUpdate(); syncing = old; }
    }
    void RefreshTree37(Job j, string requested)
    {
        TreeNode root;
        if (!roots37.TryGetValue(j, out root)) return;
        string path = !String.IsNullOrEmpty(requested) ? requested :
                      j.PreferredReview37();
        bool preview = !String.IsNullOrEmpty(path) && path == j.LastPreview;
        string summary = preview ? j.PreviewReport : j.Review;
        if (String.IsNullOrEmpty(path) && !File.Exists(summary)) { summary = j.PreviewReport; preview = File.Exists(summary); }
        string source = j.Source;
        // A stopped journal can leave a real assembly ledger even if it
        // didn't finish writing its JSON reply. Only inspect this job's own
        // output directory. The CSV root must still match this input.
        if (!File.Exists(summary) && Directory.Exists(j.Folder))
        {
            try
            {
                var ledgers = Directory.EnumerateDirectories(j.Folder, "*_parts", SearchOption.TopDirectoryOnly)
                    .Select(folder => Path.Combine(folder, "summary.csv")).Where(File.Exists).Take(2).ToList();
                if (ledgers.Count == 1) summary = ledgers[0];
            }
            catch (Exception ex) { Log("조립품 중간 기록 확인 필요 · " + ex.Message); }
        }
        PartRow37 row;
        try { row = PartResults37.Tree(j,summary,path); }
        catch (Exception ex)
        {
            Log("조립품 목록 확인 필요 · " + ex.Message);
            try { row = PartResults37.Tree(j,"",path); }
            catch { row = new PartRow37 { Source = source, Id = 1 }; }
        }
        bool old = syncing;
        syncing = true;
        inputs.BeginUpdate();
        try
        {
            bool selected = Branch != null && Branch.Job == j;
            selection37.Reset();
            checks37.RemoveWhere(n => n != root && ((Branch37)n.Tag).Job == j);
            root.Nodes.Clear();
            root.Tag = new Branch37 { Job = j, Part = row, Hidden = PartTree37.Hidden(j),
                                      Key = "", Comparison = path };
            root.NodeFont = itemName37;
            LoadBranch37(root, true);
            int shown = root.Nodes.Count;
            inputs.SetCaption(root, row.Name, "");
            root.ForeColor = j.Status == "Failed" ? Color.Firebrick : j.CanGenerate ? Teal : Ink;
            root.ToolTipText = source + (row.Stage == "" ? "" : "\n" + row.Stage) + (shown > 0 ? "\n표시된 하위 항목 " + shown + "개" : "");
            if (selected) inputs.SelectedNode = root;
        }
        finally { inputs.EndUpdate(); syncing = old; }
        TreeButtons37();
    }
    void LoadBranch37(TreeNode parent, bool first)
    {
        if (!first && (parent.Nodes.Count != 1 || parent.Nodes[0].Tag != null)) return;
        var owner = parent.Tag as Branch37;
        if (owner == null) return;
        parent.Nodes.Clear();
        foreach (var entry in PartTree37.VisibleChildren(owner.Part, owner.Key, owner.Hidden))
        {
            var p = entry.Value;
            string key = entry.Key;
            var child = parent.Nodes.Add("");
            // Instance aliases and progress belong in the tooltip. Only actual
            // NX occurrences have rows, each labelled with the source filename.
            inputs.SetCaption(child, p.Name, "");
            child.Tag = new Branch37 { Job = owner.Job, Key = key, Part = p, Hidden = owner.Hidden,
                                       Comparison = p.Prototype.Comparison };
            child.ToolTipText = String.Join("\n",new[]{p.Source == "" ? p.Name : p.Source,
                p.Detail.Trim(),p.DisplayNote,p.Prototype.StageNote,p.Prototype.Output}
                .Where(x=>!String.IsNullOrWhiteSpace(x)).ToArray());
            child.ForeColor = p.Label.Contains("미해결") || p.Label.Contains("실패") || p.Label.Contains("순환")
                              ? Color.Firebrick :
                                p.Label.Contains("검토") || p.Label.Contains("검증 대기") || p.Label.Contains("제외") ? Color.SaddleBrown :
                                p.Prototype.Output.Length > 0 ? Teal : Ink;
            if (p.Prototype.Children.Count == 0 || p.Status.Contains("순환")) continue;
            bool loop = false;
            for (var n = parent; n != null; n = n.Parent)
                if (((Branch37)n.Tag).Part.Prototype == p.Prototype) { loop = true; break; }
            if (loop) continue;
            // Materialize repeated subassemblies on demand, keeping very
            // large occurrence graphs cheap to open and cycle-safe.
            if (first && p.Original == null && parent.Level < 8) LoadBranch37(child, true);
            else if (PartTree37.VisibleChildren(p, key, owner.Hidden).Any()) child.Nodes.Add("하위 부품");
        }
        if (first && parent.Nodes.Count > 0) parent.Expand();
    }
    PartRow37 DisplayedPart37()
    {
        TreeNode root;
        if (currentJob == null || !roots37.TryGetValue(currentJob, out root)) return null;
        var head = root.Tag as Branch37;
        var selected = Branch;
        if (head == null || selected == null || selected.Job != currentJob) return null;
        string expected = selected.Part.Prototype.Comparison;
        if (!String.Equals(openPath,expected,StringComparison.OrdinalIgnoreCase) &&
            !(book==null && !File.Exists(expected))) return null;
        if (scene != null && (String.IsNullOrEmpty(scene.Item.Source) ||
            !String.Equals(selected.Part.Source, scene.Item.Source, StringComparison.OrdinalIgnoreCase))) return null;
        return selected.Part.Prototype;
    }
    static string PanelOutput37(PartRow37 part, Job job)
    {
        // A missing / incomplete assembly ledger is not evidence that the
        // only successful I_PRT belongs to the assembly's own local solids.
        if (part.Restored) return "";
        if (part.Parent == 0 && String.IsNullOrEmpty(part.Output) &&
            String.Equals(Path.GetFileName(job.Review), "summary.csv", StringComparison.OrdinalIgnoreCase)) return "";
        return part.ComparisonOutput(job);
    }
    // Pick the owning occurrence, not the last streamed NXCM1 record. A single
    // successful child may be the assembly's FEM target but is never its mesh.
    void SelectPanelOwner37(Job job)
    {
        TreeNode root;
        if (job == null || !roots37.TryGetValue(job, out root)) return;
        bool single = job.CanGenerate;
        if (!single && !Directory.Exists(job.AssemblyOutput)) return;
        var pending = new Queue<TreeNode>();
        var expanded = new HashSet<PartRow37>();
        pending.Enqueue(root);
        while (pending.Count != 0)
        {
            var node = pending.Dequeue();
            var entry = node.Tag as Branch37;
            if (entry == null) continue;
            var part = entry.Part.Prototype;
            string file = PanelOutput37(part, job);
            if (!String.IsNullOrEmpty(file) && (single ||
                String.Equals(Path.GetDirectoryName(file),job.AssemblyOutput,StringComparison.OrdinalIgnoreCase)) && (!single ||
                String.Equals(file, job.Ideal, StringComparison.OrdinalIgnoreCase)) &&
                File.Exists(file + ".panel-ok") && File.Exists(file + ".panel-boundary") &&
                !File.Exists(file + ".panel-pending") && File.Exists(file))
            {
                bool was = syncing;
                syncing = true;
                try { inputs.SelectedNode = node; node.EnsureVisible(); }
                finally { syncing = was; }
                return;
            }
            if (expanded.Add(part)) LoadBranch37(node, false);
            foreach (TreeNode child in node.Nodes) pending.Enqueue(child);
        }
    }
    // The split journal writes sidecars after the comparison stream closes.
    // Refresh the selection even when no new bytes were added to that stream.
    void ShowPanelResult37(Job job)
    {
        if (job == null || job != currentJob || busy || (!job.CanGenerate && !Directory.Exists(job.AssemblyOutput))) return;
        if (book == null || !String.Equals(openPath, job.Comparison, StringComparison.OrdinalIgnoreCase))
        {
            SelectJob(job);
            return;
        }
        if (book.Preview) return;
        SelectPanelOwner37(job);
        if (Branch != null) ShowBranchRecord37(Branch);
    }
    void ShowSplitStatus37(string context)
    {
        var overlay = after.Overlay;
        string summary;
        if (overlay == null)
        {
            stat.Text = "분할 표시 불가";
            stat.ForeColor = Color.SaddleBrown;
            summary = "I_PRT와 같은 폴더의 검증 기록·경계 파일 또는 비교 형상과의 좌표 일치를 확인하세요.";
        }
        else
        {
            bool none = overlay.Seams.Count == 0;
            bool review = (context ?? "").StartsWith("검토 필요", StringComparison.Ordinal);
            stat.Text = none ? "분할선 없음" : overlay.Count + "영역 · 분할선 " + overlay.Seams.Count;
            stat.ForeColor = review || (none && overlay.InnerLoops > 0) ? Color.SaddleBrown : Teal;
            summary = "검증된 I_PRT · " + overlay.Count + "개 영역 · 공유 분할선 " + overlay.Seams.Count + "개";
            if (overlay.InnerLoops > 0) summary += " · 영역 내부의 닫힌 개구부 " + overlay.InnerLoops + "개";
            if (review) summary = "검토 필요 · " + summary;
        }
        deskTips.SetToolTip(stat, summary + "\n" + context);
    }
    void UpdatePartFiles37()
    {
        deskTips.SetToolTip(stat, "");
        deskTips.SetToolTip(rightName, "");
        if (currentJob == null || (book != null && book.Preview) ||
            (scene != null && scene.Item.Status == "preview"))
        {
            after.SetBoundary(null);
            return;
        }
        PartRow37 row = DisplayedPart37();
        if (row != null && row.Stage != "" && !busy)
        {
            stat.Text = row.Stage;
            stat.ForeColor = row.Stage.StartsWith("검증 완료") ? Teal : Color.SaddleBrown;
            deskTips.SetToolTip(stat, row.Stage + " " + row.StageNote);
        }
        string actual = row == null ? null : PanelOutput37(row, currentJob);
        if (!File.Exists(actual)) actual = null;
        if (actual != null)
        {
            rightName.Text = Path.GetFileName(actual);
            deskTips.SetToolTip(rightName, actual);
        }
        after.SetBoundary(actual);
        if (busy || actual == null || File.Exists(actual + ".panel-pending")) return;
        if (after.Overlay != null || File.Exists(actual + ".panel-ok") || File.Exists(actual + ".panel-boundary"))
            ShowSplitStatus37(row.Stage + " " + row.StageNote);
        else if (currentJob.Direct || row.Stage.StartsWith("검증 완료") || row.Stage.StartsWith("검토 필요"))
        {
            stat.Text = "분할 기록 없음";
            stat.ForeColor = Color.SaddleBrown;
            deskTips.SetToolTip(stat, "이 I_PRT에는 검증된 경계 파일이 없어 분할선을 표시할 수 없습니다.");
        }
    }
    string SelectedPanel37()
    {
        if (currentJob == null || !Directory.Exists(currentJob.AssemblyOutput) || openPath != currentJob.Comparison ||
            Branch == null || Branch.Key == "") return null;
        var part = DisplayedPart37();
        if (part == null || !File.Exists(part.Output + ".panel-ok") ||
            !String.Equals(Branch.Part.Source, part.Source, StringComparison.OrdinalIgnoreCase)) return null;
        return Flow.AssemblyIdeal(currentJob.AssemblyOutput, part.Output) ? part.Output : null;
    }
    TreeNode FindSource37(Job job, string source)
    {
        TreeNode root;
        if (job == null || String.IsNullOrEmpty(source) || !roots37.TryGetValue(job, out root)) return null;
        var pending = new Queue<TreeNode>();
        var expanded = new HashSet<PartRow37>();
        pending.Enqueue(root);
        while (pending.Count > 0)
        {
            var next = pending.Dequeue();
            var entry = next.Tag as Branch37;
            if (entry == null) continue;
            if (String.Equals(entry.Part.Source, source, StringComparison.OrdinalIgnoreCase)) return next;
            if (!expanded.Add(entry.Part.Prototype)) continue;
            LoadBranch37(next, false);
            foreach (TreeNode child in next.Nodes) pending.Enqueue(child);
        }
        return null;
    }
    void FocusNode37(TreeNode node)
    {
        bool old = syncing;
        syncing = true;
        try
        {
            inputs.SelectedNode = node;
            if (node != null) node.EnsureVisible();
        }
        finally { syncing = old; }
    }
    void SyncSelectedPart37(Record37 record)
    {
        if (record == null || currentJob == null) return;
        var selected = FindSource37(currentJob,record.Source);
        if (selected != null) FocusNode37(selected);
    }
    // A journal streams in traversal order. Its last item need not be the
    // PRT the user asked for. Never turn a lost child into a root selection.
    void RestoreTarget37(Job job, string path)
    {
        var selected = FindSource37(job,path);
        FocusNode37(selected);
        if (selected == null)
        {
            DisplayPart(null);
            Message("선택한 하위 PRT를 찾지 못했습니다. F5로 목록을 갱신하세요.  " + path + "   " + notice.Text);
            return;
        }
        ShowBranchRecord37(Branch);
        DeskState();
    }
    void ChooseBranch37()
    {
        var b = Branch;
        var selectedBranch37 = inputs.SelectedNode;
        if (b == null) return;
        bool switchingJob = currentJob != b.Job;
        if (switchingJob || b.Key == "") SelectJob(b.Job, b.Part.Prototype.Comparison, selectedBranch37);
        if (b.Key == "") return;
        ShowBranchRecord37(b);
        Message(scene!=null && scene.Before!=null && scene.Item.Status=="preview" && b.Part.Prototype.Status=="미선택"
            ? b.Part.Name : (b.Part.Name + "   " + b.Part.Prototype.StageNote + "   " + b.Part.Prototype.DisplayNote).TrimEnd());
        DeskState();
    }
    void ShowBranchRecord37(Branch37 b)
    {
        string path=b.Part.Prototype.Comparison;
        if (!String.Equals(openPath,path,StringComparison.OrdinalIgnoreCase))
        {
            ClearBook();
            if (File.Exists(path))
            {
                TryBook(path,true);
                if (scene!=null && String.Equals(scene.Item.Source,b.Part.Source,StringComparison.OrdinalIgnoreCase)) return;
            }
        }
        int i = book == null ? -1 : b.Part.Find(book.Parts);
        DisplayPart(i < 0 ? null : book.Parts[i],true);
        if (scene == null && b.Key != "")
        {
            leftName.Text = b.Part.Name;
            before.Empty = "부품 형상 없음";
            before.Hint = b.Part.Prototype.Status=="미선택" ? "F5로 원본 형상을 다시 읽으세요." : PartRow37.DisplayStatus(b.Part.Status);
            if (after.Overlay != null) return;
            if (stat.Text == "준비") stat.Text = b.Part.Label;
            after.Empty = "비교 자료 없음";
            after.Hint = "부품의 처리 상태를 확인하세요.";
        }
    }
    void DeleteTree37(bool all)
    {
        if (busy) return;
        var nodes = all ? roots37.Values.ToArray() : checks37.Count > 0 ? checks37.ToArray() :
                    new[] { inputs.SelectedNode };
        var selected = nodes.Where(n => n != null && n.Tag is Branch37).Select(n => (Branch37)n.Tag).ToList();
        if (selected.Count == 0) return;
        var drop = new HashSet<Job>(selected.Where(b => b.Key == "").Select(b => b.Job));
        var children = selected.Where(b => !drop.Contains(b.Job)).ToList();
        var hide = children.GroupBy(b => b.Job).ToDictionary(g => g.Key, g => PartTree37.Hidden(g.Key));
        foreach (var b in children) hide[b.Job].Add(b.Key);
        var msg = (drop.Count == 0 ? "" : "입력 " + drop.Count + "개와 작업 이력을 목록에서 삭제합니다.\n") +
                  (children.Count == 0 ? "" : "하위 항목 " + children.Count + "개를 이번 실행의 목록에서 숨깁니다.\n") +
                  "PRT와 FEM 파일은 유지됩니다. 하위 부품을 숨겨도 NX 조립 구조와 처리 대상은 바뀌지 않습니다.\n\n" +
                  String.Join("\n", selected.Take(6).Select(b => b.Key == "" ? b.Job.Source :
                    Path.GetFileName(b.Job.Source) + " / " + b.Part.Name + "  " + b.Part.Instance).ToArray()) +
                  (selected.Count > 6 ? "\n외 " + (selected.Count - 6) + "개" : "");
        if (MessageBox.Show(this, msg, all ? "전체 삭제" : "선택 삭제", MessageBoxButtons.YesNo,
                            MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
        PartTree37.Apply(data, drop, hide);
        OpenDesk(currentJob);
        DrawList();
        Message("입력 " + drop.Count + "개 목록 삭제  ·  하위 " + children.Count + "개 숨김  ·  파일 유지");
    }
}
}
