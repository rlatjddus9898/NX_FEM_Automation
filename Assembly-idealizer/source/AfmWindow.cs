using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace AssyIdealizer
{
    /// <summary>Left: the tree of the AFM, equal FEMs packed as in NX ("x7"). Right: the same placements in 3D.</summary>
    class AfmWindow : Form
    {
        static readonly Color Muted = Color.FromArgb(94, 110, 128), Danger = Color.FromArgb(178, 44, 44);
        readonly AfmModel model;
        readonly AfmView view;
        readonly TreeView tree;
        readonly Label chosen;
        readonly CheckBox partColors;
        readonly Dictionary<Place, TreeNode> nodes = new Dictionary<Place, TreeNode>();
        readonly Settings settings;
        HeatWindow heat;
        bool changing;

        public AfmWindow(AfmModel model, Settings settings)
        {
            this.settings = settings;
            this.model = model;
            Text = "AFM 3D 보기 · " + model.Afm;
            Font = new Font("Malgun Gothic", 9f);
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            ClientSize = new Size(1180, 740);
            MinimumSize = new Size(1196, 480);
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.White;
            const AnchorStyles Left = AnchorStyles.Left, Top = AnchorStyles.Top, Right = AnchorStyles.Right, Bottom = AnchorStyles.Bottom;

            Add(new Label { Text = model.Summary, Bounds = new Rectangle(16, 12, 340, 38), AutoEllipsis = true,
                            ForeColor = model.Places.Any(p => p.Missing) ? Danger : ForeColor });
            tree = Add(new TreeView { Bounds = new Rectangle(16, 54, 340, 590), Anchor = Left | Top | Bottom, CheckBoxes = true, HideSelection = false,
                                      ShowNodeToolTips = true, ImageList = new ImageList { ColorDepth = ColorDepth.Depth32Bit, ImageSize = new Size(16, 16) } });
            chosen = Add(new Label { Bounds = new Rectangle(16, 652, 340, 76), Anchor = Left | Bottom, ForeColor = Muted, UseMnemonic = false });

            view = Add(new AfmView(model) { Bounds = new Rectangle(368, 54, 796, 674), Anchor = Left | Top | Right | Bottom });
            int x = 368;
            foreach (var look in new[] { Tuple.Create("등각", .505, .85), Tuple.Create("위", 0.0, Math.PI / 2), Tuple.Create("앞", 0.0, 0.0),
                                         Tuple.Create("옆", Math.PI / 2, 0.0) })
            {
                var button = Add(new Button { Text = look.Item1, Bounds = new Rectangle(x, 12, 54, 30) });
                button.Click += (o, e) => view.Look(look.Item2, look.Item3);
                x += 60;
            }
            var lines = Add(new CheckBox { Text = "메시 선", Checked = view.MeshLines, Bounds = new Rectangle(620, 16, 78, 24) });
            lines.CheckedChanged += (o, e) => { view.MeshLines = lines.Checked; view.Invalidate(); };
            partColors = Add(new CheckBox { Text = "부품별 색", Bounds = new Rectangle(704, 16, 90, 24) });
            partColors.CheckedChanged += (o, e) => { view.PartColors = partColors.Checked; Swatches(); view.Invalidate(); };
            Add(new Label { Text = "수직 분해", Bounds = new Rectangle(800, 19, 62, 20) });
            var explode = Add(new TrackBar { Bounds = new Rectangle(862, 12, 180, 34), AutoSize = false, Maximum = 100, TickStyle = TickStyle.None });
            explode.ValueChanged += (o, e) => view.Explode = explode.Value / 25.0;

            var heatButton = Add(new Button { Text = "소자 발열 입력", Bounds = new Rectangle(1044, 12, 120, 30), Anchor = Top | Right });
            heatButton.Click += (o, e) => OpenHeat();

            Fill();
            tree.AfterCheck += Checked;
            tree.AfterSelect += (o, e) => { if (!changing) Choose(e.Node); };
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
            if (model.Couplings.Count > 0)
                AddCouplings();
            root.EnsureVisible();
        }

        void AddCouplings()
        {
            var places = model.Places.Where(p => p.Coupling != null).ToDictionary(p => p.Coupling);
            TreeNode made = AddNode(tree.Nodes, "열 커플링  x" + model.Couplings.Count(c => c.Made), "");
            made.Tag = new Pack();
            made.Checked = false;
            TreeNode rest = null;
            foreach (Coupling coupling in model.Couplings)
            {
                if (!coupling.Made && rest == null)
                    rest = AddNode(tree.Nodes, "만들지 않은 접촉  x" + model.Couplings.Count(c => !c.Made), "");
                TreeNode node = AddNode((coupling.Made ? made : rest).Nodes, coupling.Made ? coupling.Name :
                                        "[" + coupling.Pair + "] " + coupling.Primary + " / " + coupling.Secondary + "  (" + coupling.State + ")", "");
                node.Checked = false;
                node.Tag = coupling;
                node.ToolTipText = About(coupling);
                if (coupling.State == "실패")
                    node.ForeColor = Danger;
                Place place;
                if (places.TryGetValue(coupling, out place))
                    nodes[place] = node;
            }
            if (rest != null)
                rest.Checked = false;
            made.Expand();
        }

        static string About(Coupling c)
        {
            string kind = c.Bond ? "본딩" : "볼트 " + c.Size + " x " + c.Count;
            return c.Primary + " / " + c.Secondary + "\n" + kind + (c.Value == "" ? "" : ", " + c.Value + " W/K") + "\n" + c.Note;
        }

        void AddPacks(TreeNode parent, IEnumerable<Place> places, Func<Place, string> title)
        {
            foreach (var pack in places.GroupBy(title, StringComparer.OrdinalIgnoreCase))
            {
                Place first = pack.First();
                string image = first.Shape == null ? "" : first.Fem;
                int count = pack.Count();
                TreeNode node = AddNode(parent.Nodes, count == 1 ? pack.Key : pack.Key + "  x" + count, image);
                node.ForeColor = first.Missing || first.State == "형상 없음" ? Danger : first.State == "억제" || first.State == "제외" ? Muted : tree.ForeColor;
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
                colors[place.Fem] = partColors != null && partColors.Checked ? AfmView.PartColor(place.Fem) : place.Shape.Color;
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
            if (couplings.Count > 0)
                chosen.Text = couplings.Count == 1 ? About(couplings[0]) :
                              node.Text + "\n빨강은 Primary, 파랑은 Secondary 요소입니다. 체크한 커플링은 계속 보입니다.";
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
            view.Invalidate();
        }
    }
}
