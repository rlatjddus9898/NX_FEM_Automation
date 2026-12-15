using System;
using System.IO;
using System.Linq;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Collections.Generic;
using System.Windows.Forms;
using System.Diagnostics;
namespace PanelCore
{
class ModelView : Panel
{
    P[] nodes;
    int[][] quads;
    int count, top, last, lowerOffset, upperOffset;
    double rot = -.18, elev = .98, zoom = 1, radius;
    Point cursor;
    bool gap = true;
    public ModelView()
    {
        DoubleBuffered = true;
        BackColor = Home.Navy;
        ResizeRedraw = true;
        MouseDown += (o, e) =>
        {
            Focus();
            cursor = e.Location;
        };
        MouseMove += (o, e) =>
        {
            if (e.Button != MouseButtons.Left)
                return;
            rot += (e.X - cursor.X) / 160.0;
            elev = Math.Max(.03, Math.Min(1.57, elev + (e.Y - cursor.Y) / 160.0));
            cursor = e.Location;
            Invalidate();
        };
        MouseWheel += (o, e) =>
        {
            zoom = Math.Min(9, Math.Max(.1, zoom * Math.Exp(e.Delta * .001)));
            Invalidate();
        };
    }
    public void LoadMesh(string dir)
    {
        var points = File.ReadLines(Path.Combine(dir, "nodes.csv"))
                         .Select(t => P.Parse(t.Substring(t.IndexOf(',') + 1)))
                         .ToArray();
        var cells = File.ReadLines(Path.Combine(dir, "core.csv"))
                        .Select(t => t.Split(new[] { ',' }).Skip(1).Select(k => int.Parse(k) - 1).ToArray())
                        .ToArray();
        int layers = cells.Length / File.ReadLines(Path.Combine(dir, "lower.csv")).Count();
        count = cells.Length / layers;
        top = cells.Take(count).Max(t => t.Take(4).Max()) + 1;
        last = top * layers;
        lowerOffset = points.Length == top * (layers + 1) ? 0 : last + top;
        upperOffset = lowerOffset == 0 ? last : lowerOffset + top;
        P center = points.Aggregate(new P(), (p, q) => p + q) / points.Length;
        nodes = points.Select(p => p - center).ToArray();
        radius = nodes.Max(p => p.Len);
        quads = cells.Take(count).ToArray();
        Invalidate();
    }
    public void Explode()
    {
        gap = !gap;
        Invalidate();
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        if (nodes == null || last >= nodes.Length)
            return;
        var g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        double k = Math.Min(Width * .47, Height * .55) / radius * zoom, c = Math.Cos(rot), s = Math.Sin(rot),
               v = Math.Sin(elev), w = Math.Cos(elev);
        P up = (nodes[last] - nodes[0]).Unit * (gap ? radius * .21 : 0);
        Func<P, PointF> at = p => new PointF(Width / 2f + (float)((c * p.x - s * p.y) * k),
                                             Height / 2f - (float)(((s * p.x + c * p.y) * v + p.z * w) * k));
        using (var lower = new SolidBrush(Color.FromArgb(71, 108, 149))) using (
            var upper = new SolidBrush(Color.FromArgb(
                71, 197, 192))) using (var body =
                                           new SolidBrush(Color.FromArgb(
                                               233, 176, 91))) using (var wire =
                                                                          new Pen(Color.FromArgb(120, 16, 49, 73), .7f))
        {
            for (int l = gap ? 0 : 1; l < 4; l++)
            {
                int offset = l == 0 ? lowerOffset : l == 3 ? upperOffset : l == 1 ? 0 : last;
                P h = l == 0 ? up * (-1) : l == 3 ? up : new P();
                if (!gap && l == 2)
                    continue;
                foreach (int[] q in quads)
                {
                    if (l == 1)
                    {
                        for (int i = 0; i < 4; i++)
                        {
                            int a = q[i], b = q[(i + 1) % 4];
                            var wall = new[] { at(nodes[a]), at(nodes[b]), at(nodes[b + last]), at(nodes[a + last]) };
                            g.FillPolygon(body, wall);
                            g.DrawPolygon(wire, wall);
                        }
                        continue;
                    }
                    var corners = new PointF[4];
                    for (int j = 0; j < 4; j++)
                        corners[j] = at(nodes[q[j] + offset] + h);
                    g.FillPolygon(l == 0 ? lower : l == 2 ? body : upper, corners);
                    g.DrawPolygon(wire, corners);
                }
            }
        }
        using (var f = Home.Ft(9, true))
        {
            g.DrawString("QUAD4   /   HEXA8   /   QUAD4", f, Brushes.White, 18, 16);
            g.DrawString("마우스 드래그로 회전    ·    휠로 확대 및 축소", f, Brushes.LightBlue, 18, Height - 38);
        }
    }
}
class Preview : Form
{
    ModelView canvas = new ModelView();
    TextBox report = new TextBox();
    ComboBox names = new ComboBox();
    string current;
    public Preview(string folder, bool demo)
    {
        Text = "Panel Lab    |    " + (demo ? "독립 시험 결과" : "메시 검증 결과");
        BackColor = Home.Paper;
        ClientSize = new Size(1160, 700);
        MinimumSize = new Size(890, 590);
        StartPosition = FormStartPosition.CenterScreen;
        Font = Home.Ft(9);
        names.DropDownStyle = ComboBoxStyle.DropDownList;
        names.SetBounds(16, 18, 268, 32);
        Controls.Add(names);
        if (demo)
            for (int i = 1; i <= 10; i++)
                names.Items.Add(i.ToString("00") + "     " + Fixtures.Names[i]);
        else
            names.Items.Add("승인 형상 메시");
        Home.B(this, "분리 / 조립", 297, 14, 113, () => canvas.Explode(), Home.Teal);
        Home.B(this, "결과 폴더", 418, 14, 106,
               () => Process.Start(new ProcessStartInfo(current) { UseShellExecute = true }));
        Home.L(this, "독립 수치 계산  ·  NX Solver 검증 전", 546, 12, 450, 34, Home.Ft(10, true), Home.Muted);
        canvas.SetBounds(16, 60, Width - 500, Height - 116);
        canvas.Anchor = AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Top | AnchorStyles.Bottom;
        Controls.Add(canvas);
        report.Multiline = true;
        report.ReadOnly = true;
        report.BackColor = Color.White;
        report.ForeColor = Home.Ink;
        report.BorderStyle = BorderStyle.None;
        report.Font = Home.Ft(9);
        report.ScrollBars = ScrollBars.Vertical;
        report.SetBounds(Width - 468, 60, 433, Height - 116);
        report.Anchor = AnchorStyles.Top | AnchorStyles.Right | AnchorStyles.Bottom;
        Controls.Add(report);
        names.SelectedIndexChanged += (o, e) =>
        {
            current = demo ? Path.Combine(folder, "TC" + (names.SelectedIndex + 1).ToString("00")) : folder;
            report.Text =
                File.ReadAllText(Path.Combine(current, "quality.txt")).Replace("\r\n", "\n").Replace("\n", "\r\n");
            canvas.LoadMesh(current);
        };
        names.SelectedIndex = demo ? 4 : 0;
    }
}
}
