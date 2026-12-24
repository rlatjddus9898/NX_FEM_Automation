using System;
using System.Drawing;
using System.Windows.Forms;

namespace AssyIdealizer
{
    /// <summary>The buttons above a 3D view. The run and its finished AFM use the same ones and hand them over.</summary>
    class ViewTools : Panel
    {
        readonly AfmView view;
        readonly CheckBox lines, partColors;
        readonly TrackBar explode;
        /// <summary>The colours have changed.</summary>
        public event Action Recoloured = delegate { };

        public ViewTools(AfmView view)
        {
            this.view = view;
            Size = new Size(680, 34);
            int x = 0;
            foreach (var look in new[] { Tuple.Create("등각", .505, .85), Tuple.Create("위", 0.0, Math.PI / 2), Tuple.Create("앞", 0.0, 0.0),
                                         Tuple.Create("옆", Math.PI / 2, 0.0) })
            {
                var button = new Button { Text = look.Item1, Bounds = new Rectangle(x, 0, 54, 30) };
                button.Click += (o, e) => view.Look(look.Item2, look.Item3);
                Controls.Add(button);
                x += 60;
            }
            Controls.Add(lines = new CheckBox { Text = "메시 선", Checked = view.MeshLines, Bounds = new Rectangle(252, 4, 78, 24) });
            lines.CheckedChanged += (o, e) => { view.MeshLines = lines.Checked; view.Invalidate(); };
            Controls.Add(partColors = new CheckBox { Text = "부품별 색", Checked = view.PartColors, Bounds = new Rectangle(336, 4, 90, 24) });
            partColors.CheckedChanged += (o, e) => { view.PartColors = partColors.Checked; Recoloured(); view.Invalidate(); };
            Controls.Add(new Label { Text = "수직 분해", Bounds = new Rectangle(432, 7, 66, 20) });
            Controls.Add(explode = new TrackBar { Bounds = new Rectangle(498, 0, 180, 34), AutoSize = false, Maximum = 100, TickStyle = TickStyle.None });
            explode.ValueChanged += (o, e) => view.Explode = explode.Value / 25.0;
        }

        /// <summary>Goes on with the settings and the camera of the view that is replaced.</summary>
        public void TakeOver(ViewTools before)
        {
            lines.Checked = before.lines.Checked;
            partColors.Checked = before.partColors.Checked;
            explode.Value = before.explode.Value;
            view.Follow(before.view);
        }
    }
}
