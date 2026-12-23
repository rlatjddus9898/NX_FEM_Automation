using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace AssyIdealizer
{
    /// <summary>Left: assembly tree with the FEM of every placement. Right: the same placements in 3D.</summary>
    class AfmWindow : Form
    {
        static readonly Color Muted = Color.FromArgb(94, 110, 128), Danger = Color.FromArgb(178, 44, 44);
        readonly AfmModel model;
        readonly AfmView view;
        readonly TreeView tree;
        readonly Label chosen;
        readonly CheckBox partColors;
        readonly Dictionary<Place, TreeNode> nodes = new Dictionary<Place, TreeNode>();
        bool changing;

        public AfmWindow(AfmModel model)
        {
            this.model = model;
            Text = "AFM 3D 보기 · " + model.Afm;
            Font = new Font("Malgun Gothic", 9f);
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            ClientSize = new Size(1180, 740);
            MinimumSize = new Size(900, 480);
            StartPosition = FormStartPosition.CenterParent;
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
            var lines = Add(new CheckBox { Text = "메시 선", Bounds = new Rectangle(620, 16, 78, 24) });
            lines.CheckedChanged += (o, e) => { view.MeshLines = lines.Checked; view.Invalidate(); };
            partColors = Add(new CheckBox { Text = "부품별 색", Bounds = new Rectangle(704, 16, 90, 24) });
            partColors.CheckedChanged += (o, e) => { view.PartColors = partColors.Checked; Swatches(); view.Invalidate(); };
            Add(new Label { Text = "분해", Bounds = new Rectangle(806, 19, 36, 20) });
            var explode = Add(new TrackBar { Bounds = new Rectangle(842, 12, 180, 34), AutoSize = false, Maximum = 100, TickStyle = TickStyle.None });
            explode.ValueChanged += (o, e) => view.Explode = explode.Value / 50.0;

            Fill();
            tree.AfterCheck += Checked;
            tree.AfterSelect += (o, e) => { if (!changing) Choose(e.Node); };
            view.Picked += Pick;
            Choose(null);
        }

        T Add<T>(T control) where T : Control
        {
            Controls.Add(control);
            return control;
        }

        void Fill()
        {
            Swatches();
            var root = tree.Nodes.Add("", model.Afm, "", "");
            root.Checked = true;
            var byId = new Dictionary<int, TreeNode> { { 0, root } };
            foreach (Place place in model.Places)
            {
                string text = place.Name + (place.Mapped ? "  →  " + place.Fem : place.State == "하위 조립품" ? "" : "  (" + place.State + ")");
                string image = place.Shape == null ? "" : place.Fem;
                TreeNode node = byId[place.Parent].Nodes.Add("", text, image, image);
                node.Tag = place;
                node.Checked = true;
                node.ToolTipText = place.Part + (place.Mapped ? "\n" + place.Fem : "") + (place.State == "" ? "" : "\n" + place.State);
                node.ForeColor = place.Missing || place.State == "형상 없음" ? Danger : place.State == "억제" ? Muted : tree.ForeColor;
                byId[place.Id] = nodes[place] = node;
            }
            root.ExpandAll();
            root.EnsureVisible();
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
                if (node.Tag != null)
                    ((Place)node.Tag).Visible = e.Node.Checked;
            }
            changing = false;
            view.Invalidate();
        }

        void Pick(Place place)
        {
            changing = true;
            tree.SelectedNode = place == null ? null : nodes[place];
            changing = false;
            Choose(tree.SelectedNode);
        }

        /// <summary>Highlights the placements below a tree node. The top node and an empty spot clear the highlight.</summary>
        void Choose(TreeNode node)
        {
            var place = node == null ? null : (Place)node.Tag;
            view.Selected = new HashSet<Place>(place == null ? new Place[0] : Below(node).Select(n => (Place)n.Tag).Where(p => p.Shape != null));
            if (place == null)
                chosen.Text = "부품을 누르면 강조합니다. 체크를 끄면 숨깁니다. 색은 FEM 메시에 넣은 CAD 색입니다.";
            else if (!place.Mapped)
                chosen.Text = place.Name + "\n" + (place.State == "하위 조립품" ? "하위 조립품, FEM 배치 " + Below(node).Count(n => ((Place)n.Tag).Mapped) + "개" : place.State);
            else
                chosen.Text = place.Part + "  →  " + place.Fem + "\n같은 FEM 배치 " +
                              model.Places.Count(p => StringComparer.OrdinalIgnoreCase.Equals(p.Fem, place.Fem)) + "개" +
                              (place.Center == null ? "\n" + place.State : "\n중심 " + String.Join(", ", place.Center.Select(v => v.ToString("0.0"))) + " mm");
            view.Invalidate();
        }
    }
}
