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
        /// <summary>Below the tree while contacts without bolts are selected there: their kind and values.</summary>
        readonly Panel entry;
        readonly ContactForm form;
        readonly Button apply, materials;
        readonly Button heatButton;
        List<Coupling> contacts = new List<Coupling>();
        bool busy;
        HeatWindow heat;
        bool changing;
        public string Folder { get { return model.Folder; } }

        public AfmPage(AfmModel model, Settings settings)
        {
            this.settings = settings;
            this.model = model;
            plan = new ContactPlan(model.Folder, settings);
            Size = new Size(1180, 740);
            BackColor = Color.White;
            const AnchorStyles Left = AnchorStyles.Left, Top = AnchorStyles.Top, Right = AnchorStyles.Right, Bottom = AnchorStyles.Bottom;

            Add(new Label { Text = model.Summary, Bounds = new Rectangle(16, 12, 340, 38), AutoEllipsis = true });
            tree = Add(new TreeView { Bounds = new Rectangle(16, 54, 340, 590), Anchor = Left | Top | Bottom, CheckBoxes = true, HideSelection = false,
                                      ShowNodeToolTips = true, ImageList = new ImageList { ColorDepth = ColorDepth.Depth32Bit, ImageSize = new Size(16, 16) } });
            chosen = Add(new Label { Bounds = new Rectangle(16, 652, 340, 76), Anchor = Left | Bottom, ForeColor = Muted, UseMnemonic = false });

            view = Add(new AfmView(model) { Bounds = new Rectangle(368, 54, 796, 674), Anchor = Left | Top | Right | Bottom });
            Tools = Add(new ViewTools(view) { Location = new Point(368, 12) });
            Tools.Recoloured += Swatches;

            heatButton = Add(new Button { Text = "소자 발열 입력", Bounds = new Rectangle(1044, 12, 120, 30), Anchor = Top | Right });
            heatButton.Click += (o, e) => OpenHeat();

            materials = Add(new Button { Text = "FEM 재료 지정", Bounds = new Rectangle(16, 612, 340, 32), Anchor = Left | Bottom });
            materials.Click += (o, e) => { if (Materials != null) Materials(); };
            entry = Add(new Panel { Bounds = new Rectangle(16, 310, 340, 294), Anchor = Left | Bottom, Visible = false });
            entry.Controls.Add(form = new ContactForm(new Rectangle(0, 0, 340, 256)));
            var assign = new Button { Text = "지정", Bounds = new Rectangle(0, 262, 82, 32) };
            assign.Click += (o, e) => Assign();
            var clear = new Button { Text = "해제", Bounds = new Rectangle(88, 262, 82, 32) };
            clear.Click += (o, e) => Set(null);
            apply = new Button { Bounds = new Rectangle(176, 262, 164, 32), BackColor = Waits, ForeColor = Color.White, FlatStyle = FlatStyle.Flat };
            apply.Click += (o, e) => ApplyContacts();
            entry.Controls.AddRange(new Control[] { assign, clear, apply });
            FitTree();

            Fill();
            tree.AfterCheck += Checked;
            tree.AfterSelect += (o, e) => { if (!changing) Choose(e.Node); };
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

        T Add<T>(T control) where T : Control
        {
            Controls.Add(control);
            return control;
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
            foreach (Coupling coupling in model.Couplings)
            {
                if (!coupling.Drawn && rest == null)
                    rest = AddNode(tree.Nodes, "만들지 않은 접촉  x" + model.Couplings.Count(c => !c.Drawn), "");
                TreeNode node = AddNode((coupling.Drawn ? all : rest).Nodes, coupling.Drawn ? coupling.Name :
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

        void FitTree()
        {
            tree.Height = (entry.Visible ? entry : (Control)materials).Top - 8 - tree.Top;
        }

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
            all.Text = "열 커플링  x" + model.Couplings.Count(c => c.Drawn) + (open == 0 ? "" : "  (미지정 " + open + ")");
            apply.Text = "SIM에 반영" + (jobs.Count == 0 ? "" : " (" + jobs.Count + "곳)");
        }

        static string Waiting(ContactType type, Coupling c)
        {
            return "반영 대기: " + (type == null ? "커플링 지우기" : type.Name + (type.Perfect ? "" : ", " + type.Shown(c.Area) + " W/K"));
        }

        void ShowContacts(List<Coupling> wanted)
        {
            if (wanted.SequenceEqual(contacts))
                return;  // Keeps what is being typed.
            contacts = wanted;
            entry.Visible = contacts.Count > 0;
            FitTree();
            if (contacts.Count == 0)
                return;
            ContactType type = null;
            form.Fill(contacts.Select(c => c.PartPair).Distinct(StringComparer.OrdinalIgnoreCase).Count() == 1 && plan.Decided(contacts[0], out type) ? type : null);
            form.SetAreas(Alike().Select(c => c.Area));
            if (tree.SelectedNode != null)
                tree.SelectedNode.EnsureVisible();
        }

        /// <summary>All contacts between the selected parts. They get the same kind.</summary>
        List<Coupling> Alike()
        {
            var pairs = new HashSet<string>(contacts.Select(c => c.PartPair), StringComparer.OrdinalIgnoreCase);
            return model.Couplings.Where(c => c.Contact && pairs.Contains(c.PartPair)).ToList();
        }

        bool Assign()
        {
            ContactType type = form.Entered();
            string problem = type.Problem();
            if (problem == "")
                return Set(type);
            chosen.Text = problem;
            return false;
        }

        bool Set(ContactType type)
        {
            var alike = Alike();
            string problem = plan.Set(alike, type);
            form.Fill(type);
            MarkContacts();
            chosen.Text = (alike.Count > contacts.Count ? "같은 부품끼리 맞닿은 " + alike.Count + "곳에 함께 " : alike.Count + "곳에 ") + (type == null ? "해제" : "지정") +
                          "했습니다.\n" + (problem != "" ? problem : "[SIM에 반영]을 누르면 NX의 SIM에 들어갑니다. 여러 접촉을 지정한 뒤 한 번에 반영해도 됩니다.");
            return true;
        }

        void ApplyContacts()
        {
            // Values that were typed but not assigned are meant too.
            if (form.Touched && !Assign())
                return;
            var jobs = plan.Jobs(model.Couplings);
            if (jobs.Count == 0)
            {
                chosen.Text = "새로 반영할 값이 없습니다. 종류와 값을 넣고 [지정]을 누르세요.";
                return;
            }
            if (heat != null && !heat.IsDisposed && heat.Running)
            {
                chosen.Text = "소자 발열을 저장하는 중입니다. 끝난 뒤 다시 누르세요.";
                return;
            }
            string pair = contacts[0].Pair;
            SetBusy(true);
            chosen.Text = "NX를 시작하는 중입니다.";
            Working(plan.Apply(jobs, p => Post(() => { chosen.Text = p.overall + "\n" + p.stage; News(p.overall + "   " + p.stage); }), (text, error) => Post(() => {
                SetBusy(false);
                AfmPage next = error == null ? Reload() : null;
                (next ?? this).Tell(pair, error ?? text);
                News(error ?? text);
                Working(null);
            })));
        }

        /// <summary>Selects the coupling again after its change.</summary>
        void Tell(string pair, string text)
        {
            var node = tree.Nodes.Cast<TreeNode>().SelectMany(Below).FirstOrDefault(n => n.Tag is Coupling && ((Coupling)n.Tag).Pair == pair);
            tree.SelectedNode = node;
            chosen.Text = text;
        }

        void SetBusy(bool on)
        {
            busy = on;
            entry.Enabled = materials.Enabled = heatButton.Enabled = !on;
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

        /// <summary>Highlights the placements of a tree node. The top nodes and an empty spot clear the highlight.</summary>
        void Choose(TreeNode node)
        {
            var places = node == null || node.Tag == null ? new List<Place>() : Below(node).Select(n => n.Tag).OfType<Place>().ToList();
            var couplings = node == null ? new List<Coupling>() : Below(node).Select(n => n.Tag).OfType<Coupling>().ToList();
            view.Selected = new HashSet<Place>(places.Where(p => p.Shape != null));
            foreach (Place place in model.Places.Where(p => p.Coupling != null))
            {
                place.Visible = nodes[place].Checked || couplings.Contains(place.Coupling);
                if (place.Visible)
                    view.Selected.Add(place);
            }
            // The node of all couplings may hold kinds that are already chosen, so they are not set together.
            if (!busy)
                ShowContacts(couplings.Where(c => c.Contact && couplings.Count == 1).ToList());
            view.Invalidate();
            if (busy)
                return;  // The label tells the progress.
            if (couplings.Count > 0)
                chosen.Text = couplings.Count == 1 ? Describe(couplings[0]) :
                              node.Text + "\n항목을 눌러 종류와 값을 넣으세요.\n빨간 글자: 미지정, 초록 글자: 반영 대기";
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
