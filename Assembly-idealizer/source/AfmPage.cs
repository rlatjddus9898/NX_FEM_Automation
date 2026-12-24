using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace AssyIdealizer
{
    /// <summary>Left: the tree of the AFM, equal FEMs packed as in NX ("x7"). Right: the same placements in 3D.</summary>
    class AfmPage : UserControl
    {
        static readonly Color Muted = Color.FromArgb(94, 110, 128), Waits = Color.FromArgb(0, 122, 112), Unset = Color.FromArgb(200, 30, 30);
        readonly AfmModel model;
        readonly AfmView view;
        readonly TreeView tree;
        readonly Label chosen;
        public readonly ViewTools Tools;
        readonly Dictionary<Place, TreeNode> nodes = new Dictionary<Place, TreeNode>();
        readonly Settings settings;
        readonly ContactPlan plan;
        TreeNode all; // of the couplings
        TreeNode apart; // pairs with a gap and no coupling, or null
        readonly SplitContainer split;
        readonly Button setKinds, materials, heatButton;
        CouplingWindow kinds;
        bool busy;
        HeatWindow heat;
        bool changing;
        public string Folder { get { return model.Folder; } }

        public AfmPage(AfmModel model, Settings settings)
        {
            this.settings = settings;
            this.model = model;
            plan = new ContactPlan(model.Folder, model.Afm, settings);
            Size = new Size(1180, 740);
            BackColor = Color.White;
            const AnchorStyles Left = AnchorStyles.Left, Top = AnchorStyles.Top, Right = AnchorStyles.Right, Bottom = AnchorStyles.Bottom;

            // The line between both halves can be dragged. Names of couplings are long.
            Controls.Add(split = new SplitContainer { Size = Size, SplitterWidth = 8, FixedPanel = FixedPanel.Panel1, SplitterDistance = 440 });
            split.Dock = DockStyle.Fill;
            Control side = split.Panel1, main = split.Panel2;
            int width = side.Width - 16;
            side.Controls.Add(new Label { Text = model.Summary, Bounds = new Rectangle(16, 10, width, 38), Anchor = Left | Top | Right, AutoEllipsis = true });
            tree = new TreeView { Bounds = new Rectangle(16, 52, width, 528), Anchor = Left | Top | Right | Bottom, CheckBoxes = true, HideSelection = false,
                                  ShowNodeToolTips = true, ImageList = new ImageList { ColorDepth = ColorDepth.Depth32Bit, ImageSize = new Size(16, 16) } };
            setKinds = new Button { Text = "Thermal Coupling 설정", Bounds = new Rectangle(16, 588, width, 36), Anchor = Left | Right | Bottom, BackColor = Waits, ForeColor = Color.White, FlatStyle = FlatStyle.Flat };
            setKinds.Click += (o, e) => OpenKinds();
            var row = new TableLayoutPanel { Bounds = new Rectangle(13, 627, width + 6, 38), Anchor = Left | Right | Bottom, ColumnCount = 2, RowCount = 1 };
            row.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            row.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            materials = new Button { Text = "FEM 재료 지정", Dock = DockStyle.Fill };
            materials.Click += (o, e) => { if (Materials != null) Materials(); };
            heatButton = new Button { Text = "소자 발열 입력", Dock = DockStyle.Fill };
            heatButton.Click += (o, e) => OpenHeat();
            row.Controls.Add(materials, 0, 0);
            row.Controls.Add(heatButton, 1, 0);
            chosen = new Label { Bounds = new Rectangle(16, 670, width, 66), Anchor = Left | Right | Bottom, AutoEllipsis = true, ForeColor = Muted, UseMnemonic = false };
            side.Controls.AddRange(new Control[] { tree, setKinds, row, chosen });

            view = new AfmView(model) { Bounds = new Rectangle(4, 52, main.Width - 20, 676), Anchor = Left | Top | Right | Bottom };
            Tools = new ViewTools(view) { Location = new Point(4, 12) };
            Tools.Recoloured += Swatches;
            main.Controls.AddRange(new Control[] { view, Tools });

            Fill();
            tree.AfterCheck += Checked;
            tree.AfterSelect += (o, e) => { if (!changing) Choose(e.Node); };
            tree.NodeMouseDoubleClick += (o, e) => { if (e.Node.Tag is Coupling && ((Coupling)e.Node.Tag).Drawn) OpenKinds(); };
            split.SplitterMoved += (o, e) => { if (fitted) SideWidth = split.SplitterDistance; };
            Layout += (o, e) => FitSide();
            Disposed += (o, e) => { if (kinds != null) kinds.Dispose(); };
            tree.NodeMouseClick += (o, e) => {
                if (e.Node.Tag is string)
                    Post(() => MessageBox.Show(this, (string)e.Node.Tag, "열 커플링", MessageBoxButtons.OK, MessageBoxIcon.Information));
            };
            view.Picked += place => {
                Pick(place);
                if (place != null && place.Mapped && heat != null && !heat.IsDisposed)
                    heat.Choose(place);
            };
            Choose(null);
        }

        /// <summary>What the user has dragged it to, for the next page. 0: as wide as the longest name needs.</summary>
        static int SideWidth;
        bool fitted;

        void FitSide()
        {
            if (fitted || Parent == null || Width < 900)
                return;
            const int Tools = 700;  // the view needs this much for its buttons
            int widest = tree.Nodes.Cast<TreeNode>().SelectMany(Below).Max(n => TextRenderer.MeasureText(n.Text, tree.Font).Width + 19 * (n.Level + 1) + 40);
            split.SplitterDistance = Math.Max(300, Math.Min(SideWidth > 0 ? SideWidth : Math.Max(440, widest + 60), Math.Max(Width - Tools, 440)));
            fitted = true;
        }

        /// <summary>Placements of the same FEM, or of the same part that is not in the AFM.</summary>
        class Pack { }

        void Fill()
        {
            Swatches();
            TreeNode root = AddNode(tree.Nodes, model.Afm, "");
            AddPacks(root, model.Places.Where(p => p.Mapped), p => p.Fem);
            root.Expand();
            var left = model.Places.Where(p => p.Missing || p.State == "억제" || p.State == "제외").ToList();
            if (left.Count > 0)
            {
                TreeNode outside = AddNode(tree.Nodes, "AFM에 없는 부품", "");
                AddPacks(outside, left, p => (p.Part == "" ? p.Name : p.Part) + "  (" + p.State + ")");
                outside.Expand();
            }
            AddCouplings();
            AddTimes();
            root.EnsureVisible();
        }

        /// <summary>How long the steps of the run took, as RunTimes wrote it.</summary>
        void AddTimes()
        {
            string file = Path.Combine(model.Folder, AfmModel.FolderName, model.Afm + ".times");
            if (!File.Exists(file))
                return;
            TreeNode top = null, step = null;
            foreach (string line in File.ReadAllLines(file).Where(l => l.Trim() != ""))
            {
                TreeNode node = AddNode(top == null ? tree.Nodes : line.StartsWith(" ") && step != null ? step.Nodes : top.Nodes, (top == null ? "소요 시간  " : "") + line.Trim(), "");
                node.Checked = false;
                top = top ?? node;
                if (node != top && !line.StartsWith(" "))
                    step = node;
            }
        }

        void AddCouplings()
        {
            var places = model.Places.Where(p => p.Coupling != null).ToDictionary(p => p.Coupling);
            all = AddNode(tree.Nodes, "", "");
            all.Tag = new Pack();
            all.Checked = false;
            string why = model.WhyNoContacts;
            if (why != "")
            {
                TreeNode none = AddNode(all.Nodes, "종류를 지정할 접촉 없음 (눌러서 이유 보기)", "");
                none.Tag = why;
                none.ToolTipText = why;
                none.ForeColor = Unset;
                none.Checked = false;
            }
            TreeNode rest = null;
            apart = null;
            foreach (Coupling coupling in model.Couplings)
            {
                if (!coupling.Drawn && rest == null)
                    rest = AddNode(tree.Nodes, "만들지 않은 접촉  x" + model.Couplings.Count(c => !c.Drawn), "");
                if (coupling.Apart && apart == null)
                {
                    apart = AddNode(tree.Nodes, "떨어져 마주 보는 면  x" + model.Couplings.Count(c => c.Apart), "");
                    apart.ToolTipText = "5 mm까지 떨어져 마주 보는 두 부품입니다. 모델링하지 않은 Thermal pad 같은 연결이 있을 때만 종류를 지정하세요.";
                    apart.Checked = false;
                }
                TreeNode node = AddNode((coupling.Apart ? apart : coupling.Drawn ? all : rest).Nodes, coupling.Drawn ? coupling.Name :
                                        "[" + coupling.Pair + "] " + coupling.Primary + " / " + coupling.Secondary + "  (" + coupling.Shown + ")", "");
                node.Checked = false;
                node.Tag = coupling;
                node.ToolTipText = coupling.About;
                Place place;
                if (places.TryGetValue(coupling, out place))
                    nodes[place] = node;
            }
            if (rest != null)
                rest.Checked = false;
            MarkContacts();
            all.Expand();
        }

        /// <summary>Set by the main window: shows the changed result folder again and returns its page.</summary>
        public Func<AfmPage> Reload;
        /// <summary>Set by the main window: this page works in NX (null: no longer). Nothing else may start NX or close the window meanwhile.</summary>
        public Action<Engine> Working;
        /// <summary>Set by the main window: the headline of the work in NX.</summary>
        public Action<string> News;
        /// <summary>Set by the main window: opens the material window for this result folder.</summary>
        public Action Materials;

        /// <summary>Red: no kind chosen, so no heat flows there. Green: chosen, but not yet in the SIM.</summary>
        void MarkContacts()
        {
            var jobs = plan.Jobs(model.Couplings);
            foreach (TreeNode node in tree.Nodes.Cast<TreeNode>().SelectMany(Below))
            {
                var c = node.Tag as Coupling;
                if (c == null || !c.Contact)
                    continue;
                bool waits = jobs.ContainsKey(c);
                node.ForeColor = waits ? Waits : c.Open ? Unset : tree.ForeColor;
                node.ToolTipText = c.About + (waits ? "\n" + Waiting(jobs[c], c) : "");
            }
            int open = model.Couplings.Count(c => c.Open && !jobs.ContainsKey(c));
            all.Text = "열 커플링  x" + model.Couplings.Count(c => c.Drawn && !c.Apart) + (open == 0 ? "" : "  (미지정 " + open + ")");
            setKinds.Text = "Thermal Coupling 설정" + (open == 0 ? "" : "  (미지정 " + open + ")");
        }

        static string Waiting(ContactType type, Coupling c)
        {
            return "반영 대기: " + (type == null ? "커플링 지우기" : type.Name + (type.Perfect ? "" : ", " + type.Shown + " W/K"));
        }

        /// <summary>The list of all couplings with their kinds and values. What is selected there is shown here.</summary>
        void OpenKinds()
        {
            var c = tree.SelectedNode == null ? null : tree.SelectedNode.Tag as Coupling;
            if (kinds == null || kinds.IsDisposed)
            {
                Adopt(new CouplingWindow(model, plan));
                kinds.Show(FindForm());
            }
            kinds.Activate();
            if (c != null)
                kinds.Choose(c);
        }

        void Adopt(CouplingWindow window)
        {
            kinds = window;
            kinds.Picked += PickCouplings;
            kinds.Changed += MarkContacts;
            kinds.Apply += ApplyContacts;
        }

        CouplingWindow Release()
        {
            CouplingWindow window = kinds;
            kinds = null;
            if (window == null || window.IsDisposed)
                return null;
            window.Picked -= PickCouplings;
            window.Changed -= MarkContacts;
            window.Apply -= ApplyContacts;
            return window;
        }

        void PickCouplings(List<Coupling> couplings)
        {
            changing = true;
            tree.SelectedNode = couplings.Count != 1 ? null : tree.Nodes.Cast<TreeNode>().SelectMany(Below).FirstOrDefault(n => n.Tag == couplings[0]);
            changing = false;
            Highlight(new List<Place>(), couplings);
            chosen.Text = couplings.Count == 1 ? Describe(couplings[0]) : "커플링 " + couplings.Count + "개 선택";
        }

        void ApplyContacts()
        {
            var jobs = plan.Jobs(model.Couplings);
            if (jobs.Count == 0)
            {
                kinds.Say("새로 반영할 값이 없습니다. 종류와 값을 넣고 [지정]을 누르세요.");
                return;
            }
            if (heat != null && !heat.IsDisposed && heat.Running)
            {
                kinds.Say("소자 발열을 저장하는 중입니다. 끝난 뒤 다시 누르세요.");
                return;
            }
            SetBusy(true);
            Tell("NX를 시작하는 중입니다.");
            Working(plan.Apply(jobs, p => Post(() => Tell(p.overall + "   " + p.stage)), (text, error) => Post(() => {
                SetBusy(false);
                CouplingWindow window = Release();
                AfmPage next = (error == null ? Reload() : null) ?? this;
                if (window != null)
                {
                    next.Adopt(window);
                    window.Show(next.model, next.plan);
                }
                next.Tell(error ?? text);
                Working(null);
            })));
        }

        /// <summary>Here, in the window of the couplings and in the headline.</summary>
        void Tell(string text)
        {
            chosen.Text = text;
            News(text);
            if (kinds != null && !kinds.IsDisposed)
                kinds.Say(text);
        }

        void SetBusy(bool on)
        {
            busy = on;
            setKinds.Enabled = materials.Enabled = heatButton.Enabled = !on;
            if (kinds != null && !kinds.IsDisposed)
                kinds.SetBusy(on);
            if (heat != null && !heat.IsDisposed)
                heat.Enabled = !on;
        }

        void Post(Action action)
        {
            try { BeginInvoke(action); }
            catch (InvalidOperationException) { }  // The window is already gone.
        }

        void AddPacks(TreeNode parent, IEnumerable<Place> places, Func<Place, string> title)
        {
            foreach (var pack in places.GroupBy(title, StringComparer.OrdinalIgnoreCase))
            {
                Place first = pack.First();
                string image = first.Shape == null ? "" : first.Fem;
                int count = pack.Count();
                TreeNode node = AddNode(parent.Nodes, count == 1 ? pack.Key : pack.Key + "  x" + count, image);
                node.ForeColor = first.State == "억제" || first.State == "제외" ? Muted : tree.ForeColor;
                if (count == 1)
                {
                    Bind(node, first);
                    continue;
                }
                node.Tag = new Pack();
                node.ToolTipText = first.Part;
                foreach (Place place in pack)
                {
                    TreeNode single = AddNode(node.Nodes, model.Location(place), image);
                    single.ForeColor = node.ForeColor;
                    Bind(single, place);
                }
            }
        }

        static TreeNode AddNode(TreeNodeCollection nodes, string text, string image)
        {
            TreeNode node = nodes.Add("", text, image, image);
            node.Checked = true;
            return node;
        }

        void Bind(TreeNode node, Place place)
        {
            node.Tag = place;
            node.ToolTipText = model.Location(place) + (place.State == "" ? "" : "\n" + place.State);
            nodes[place] = node;
        }

        void Swatches()
        {
            ImageList images = tree.ImageList;
            var colors = new Dictionary<string, int> { { "", -1 } };
            foreach (Place place in model.Places.Where(p => p.Shape != null))
                colors[place.Fem] = view.PartColors ? AfmView.PartColor(place.Fem) : place.Shape.Color;
            foreach (var item in colors)
            {
                var square = new Bitmap(16, 16);
                using (Graphics g = Graphics.FromImage(square))
                    if (item.Value >= 0)
                    {
                        using (var brush = new SolidBrush(Color.FromArgb(item.Value | unchecked((int)0xff000000))))
                            g.FillRectangle(brush, 2, 2, 11, 11);
                        g.DrawRectangle(Pens.Gray, 2, 2, 11, 11);
                    }
                int old = images.Images.IndexOfKey(item.Key);
                if (old < 0)
                    images.Images.Add(item.Key, square);
                else
                    images.Images[old] = square;
            }
            tree.Invalidate();
        }

        static IEnumerable<TreeNode> Below(TreeNode node)
        {
            return new[] { node }.Concat(node.Nodes.Cast<TreeNode>().SelectMany(Below));
        }

        void Checked(object sender, TreeViewEventArgs e)
        {
            if (changing)
                return;
            changing = true;
            foreach (TreeNode node in Below(e.Node))
            {
                node.Checked = e.Node.Checked;
                var place = node.Tag as Place;
                if (place != null)
                    place.Visible = e.Node.Checked;
            }
            changing = false;
            Choose(tree.SelectedNode); // a checked coupling is highlighted as well
        }

        void Pick(Place place, bool single = false)
        {
            changing = true;
            // A packed node stays packed. Once it is open, the single placement is selected.
            TreeNode node = place == null ? null : nodes[place];
            if (single && node != null)
                node.EnsureVisible();
            tree.SelectedNode = node != null && node.Parent.Tag is Pack && !node.Parent.IsExpanded ? node.Parent : node;
            changing = false;
            Choose(tree.SelectedNode);
        }

        /// <summary>The heat table. Its current row and the part picked here follow each other.</summary>
        public void OpenHeat()
        {
            if (heat == null || heat.IsDisposed)
            {
                heat = new HeatWindow(model.Folder, model, settings);
                heat.Picked += place => { if (!IsDisposed) Pick(place, true); };
            }
            heat.Show();
            heat.Activate();
            var chosenPlace = tree.SelectedNode == null ? null : tree.SelectedNode.Tag as Place;
            if (chosenPlace != null)
                heat.Choose(chosenPlace);
        }

        string Describe(Coupling c)
        {
            ContactType type;
            if (!c.Contact)
                return c.About + (c.Made && !c.Bond ? "\n볼트 규격과 개수로 정한 값입니다." : "");
            return plan.Jobs(new[] { c }).TryGetValue(c, out type) ? c.About + "\n" + Waiting(type, c) : c.About;
        }

        void Highlight(List<Place> places, List<Coupling> couplings)
        {
            view.Selected = new HashSet<Place>(places.Where(p => p.Shape != null));
            foreach (Place place in model.Places.Where(p => p.Coupling != null))
            {
                place.Visible = nodes[place].Checked || couplings.Contains(place.Coupling);
                if (place.Visible)
                    view.Selected.Add(place);
            }
            view.Invalidate();
        }

        /// <summary>Highlights the placements of a tree node. The top nodes and an empty spot clear the highlight.</summary>
        void Choose(TreeNode node)
        {
            var places = node == null || node.Tag == null ? new List<Place>() : Below(node).Select(n => n.Tag).OfType<Place>().ToList();
            var couplings = node == null ? new List<Coupling>() : Below(node).Select(n => n.Tag).OfType<Coupling>().ToList();
            Highlight(places, couplings);
            if (busy)
                return;  // The label tells the progress.
            if (couplings.Count > 0)
                chosen.Text = couplings.Count == 1 ? Describe(couplings[0]) :
                              node.Text + "\n[Thermal Coupling 설정]에서 종류와 값을 넣으세요.\n빨간 글자: 미지정, 초록 글자: 반영 대기";
            else if (places.Count == 0)
                chosen.Text = "부품을 누르면 강조합니다. 체크를 끄면 숨깁니다. 색은 FEM 메시에 넣은 CAD 색입니다.";
            else
            {
                Place place = places[0];
                chosen.Text = place.Part + (place.Mapped ? "  →  " + place.Fem : "") + "\n" +
                              (places.Count > 1 ? "배치 " + places.Count + "개" : model.Location(place)) +
                              (place.State != "" ? "\n" + place.State : places.Count > 1 ? "" :
                               "\n중심 " + String.Join(", ", place.Center.Select(v => v.ToString("0.0"))) + " mm");
            }
        }
    }
}
