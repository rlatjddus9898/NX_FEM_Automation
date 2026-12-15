using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace PanelCore
{
// The two views share the same coordinate system and camera, including scale.
// Triangle buffers are strictly display data and never enter the FEM pipeline.
class Camera37
{
    public double Yaw, Elevation, Zoom, X, Y, Z, Radius = 1, OffsetX, OffsetY;
    public bool Markers = true, Moving;
    public int Selected = -1, Group;
    public event Action Updated = delegate {};
    public void Refresh()
    {
        Updated();
    }
    public void Fit(Scene37 scene, bool top = false)
    {
        double ax = 1e9, ay = 1e9, az = 1e9, bx = -1e9, by = -1e9, bz = -1e9;
        if (scene != null)
            foreach (var a in new[] { scene.Before, scene.After })
                if (a != null)
                    for (int i = 0; i < a.Length; i += 3)
                    {
                        ax = Math.Min(ax, a[i]);
                        ay = Math.Min(ay, a[i + 1]);
                        az = Math.Min(az, a[i + 2]);
                        bx = Math.Max(bx, a[i]);
                        by = Math.Max(by, a[i + 1]);
                        bz = Math.Max(bz, a[i + 2]);
                    }
        X = (ax + bx) / 2;
        Y = (ay + by) / 2;
        Z = (az + bz) / 2;
        Radius = bx < ax
                     ? 1
                     : Math.Max(.00001,
                                Math.Sqrt((bx - ax) * (bx - ax) + (by - ay) * (by - ay) + (bz - az) * (bz - az)) * .5);
        Yaw = top ? 0 : .505;
        Elevation = top ? Math.PI / 2 : .85;
        OffsetX = OffsetY = 0;
        Zoom = 1;
        Selected = -1;
        Refresh();
    }
    public void FocusMark(Mark37 m, int id)
    {
        Selected = id;
        X = m.X;
        Y = m.Y;
        Z = m.Z;
        OffsetX = OffsetY = 0;
        Zoom = Math.Max(2, Math.Min(25, Radius / Math.Max(m.Size * 2, .01)));
        Refresh();
    }
}

class View37 : Control
{
    readonly Camera37 cam;
    readonly bool right;
    Point start, down;
    public Action<int> PickMark = delegate {};
    public Action FitAll = delegate {};
    MouseButtons dragging;
    public Scene37 Scene;
    public string Empty, Hint;
    float[] depth;
    int[] color;
    readonly Font title = Home.Ft(13, true), small = Home.Ft(9), tiny = Home.Ft(8, true);
    public View37(Camera37 camera, bool after)
    {
        cam = camera;
        right = after;
        DoubleBuffered = ResizeRedraw = true;
        BackColor = Color.FromArgb(246, 249, 252);
        cam.Updated += Invalidate;
        Cursor = Cursors.Hand;
        MouseDown += (o, e) =>
        {
            Focus();
            Capture = true;
            down = start = e.Location;
            dragging = e.Button;
            cam.Moving = true;
        };
        MouseCaptureChanged += (o, e) =>
        {
            if (!Capture)
            {
                dragging = MouseButtons.None;
                cam.Moving = false;
                cam.Refresh();
            }
        };
        MouseUp += (o, e) =>
        {
            Capture = false;
            if (e.Button == MouseButtons.Left && Math.Abs(e.X - down.X) + Math.Abs(e.Y - down.Y) < 4)
                Hit(e.Location);
        };
        MouseMove += (o, e) =>
        {
            if (dragging == MouseButtons.None)
                return;
            int dx = e.X - start.X, dy = e.Y - start.Y;
            if (dragging == MouseButtons.Left)
            {
                cam.Yaw += dx * .009;
                cam.Elevation += dy * .009;
            }
            else
            {
                cam.OffsetX += dx;
                cam.OffsetY += dy;
            }
            start = e.Location;
            cam.Refresh();
        };
        MouseWheel += (o, e) =>
        {
            double next = Math.Max(.05, Math.Min(150, cam.Zoom * Math.Pow(1.18, e.Delta / 120.0)));
            cam.OffsetX += (e.X - Width * .5 - cam.OffsetX) * (1 - next / cam.Zoom);
            cam.OffsetY += (e.Y - Height * .5 - cam.OffsetY) * (1 - next / cam.Zoom);
            cam.Zoom = next;
            cam.Refresh();
        };
        DoubleClick += (o, e) =>
        {
            down = new Point(-55, -55);
            FitAll();
        };
    }
    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            cam.Updated -= Invalidate;
            title.Dispose();
            small.Dispose();
            tiny.Dispose();
        }
        base.Dispose(disposing);
    }
    double co, si, ce, se, scale, ox, oy;
    struct Vertex
    {
        public double X, Y, Z;
    }
    Vertex Project(double x, double y, double z)
    {
        x -= cam.X;
        y -= cam.Y;
        z -= cam.Z;
        double a = si * x - co * y;
        return new Vertex { X = ox + (co * x + si * y) * scale, Y = oy + (se * a - ce * z) * scale,
                            Z = (ce * a + se * z) * scale };
    }
    // Orthographic z-buffer. Interpolate depth per pixel, including recessed
    // and through features that cannot be drawn correctly by sorting faces.
    static void Raster(Vertex a, Vertex b, Vertex c, int w, int h, float[] zbuf, int[] pixels, bool after)
    {
        double x = b.X - a.X, y = b.Y - a.Y, z = b.Z - a.Z, u = c.X - a.X, v = c.Y - a.Y, t = c.Z - a.Z;
        double nx = y * t - z * v, ny = z * u - x * t, nz = x * v - y * u;
        if (Math.Abs(nz) < 1e-8)
            return;
        int x0 = (int)Math.Max(0, Math.Min(w, Math.Ceiling(Math.Min(a.X, Math.Min(b.X, c.X))))),
            x1 = (int)Math.Min(w - 1, Math.Max(-1, Math.Max(a.X, Math.Max(b.X, c.X)))),
            y0 = (int)Math.Max(0, Math.Min(h, Math.Ceiling(Math.Min(a.Y, Math.Min(b.Y, c.Y))))),
            y1 = (int)Math.Min(h - 1, Math.Max(-1, Math.Max(a.Y, Math.Max(b.Y, c.Y))));
        if (x0 > x1 || y0 > y1)
            return;
        double inv = (nz < 0 ? -1 : 1) / Math.Sqrt(nx * nx + ny * ny + nz * nz);
        double light = .56 + .28 * nz * inv + .32 * Math.Max(0, (-nx * .33 - ny * .68 + nz * .65) * inv);
        int r = (int)((after ? 86 : 142) * light), g = (int)((after ? 188 : 177) * light),
            blue = (int)((after ? 182 : 212) * light);
        int rgb = (r << 16) | (g << 8) | blue;
        double du = v / nz, dv = -y / nz;
        for (int row = y0; row <= y1; row++)
        {
            double j = row - a.Y, p = (v * (x0 - a.X) - u * j) / nz, q = (x * j - y * (x0 - a.X)) / nz;
            int idx = row * w + x0;
            for (int col = x0; col <= x1; col++, idx++, p += du, q += dv)
            {
                if (p < -1e-7 || q < -1e-7 || p + q > 1.0000001)
                    continue;
                float d = (float)(a.Z + z * p + t * q);
                if (d > zbuf[idx])
                {
                    zbuf[idx] = d;
                    pixels[idx] = rgb;
                }
            }
        }
    }
    const float Blank = -1e30f;
    static int Pixel(int[] pixels, float[] d, int i, int width)
    {
        float z = d[i];
        if (z == Blank)
            return 0xf6f9fc;
        int c = pixels[i];
        if (i >= width && i < d.Length - width &&
            (z - d[i - 1] > 3 || z - d[i + 1] > 3 || z - d[i - width] > 3 || z - d[i + width] > 3 ||
             ((c & 255) - (pixels[i + 1] & 255) > 42) || ((c & 255) - (pixels[i + width] & 255) > 42)))
            return 0x335066;
        return c;
    }
    void DrawModel(Graphics g, float[] a)
    {
        int samples = cam.Moving || Width * Height > 1450000 ? 1 : 2;
        int w = Width * samples, h = Height * samples;
        if (depth == null || depth.Length < w * h)
        {
            depth = new float[w * h];
            color = new int[w * h];
        }
        for (int i = 0; i < w * h; i++)
        {
            depth[i] = Blank;
            color[i] = 0;
        }
        scale *= samples;
        ox *= samples;
        oy *= samples;
        for (int i = 0; i < a.Length; i += 9)
            Raster(Project(a[i], a[i + 1], a[i + 2]), Project(a[i + 3], a[i + 4], a[i + 5]),
                   Project(a[i + 6], a[i + 7], a[i + 8]), w, h, depth, color, right);
        scale /= samples;
        ox /= samples;
        oy /= samples;
        var buffer = new int[Width * Height];
        for (int y = 0; y < Height; y++)
            for (int x = 0; x < Width; x++)
            {
                int k = samples * (w * y + x);
                int rgb = Pixel(color, depth, k, w);
                if (samples == 2)
                {
                    int b = Pixel(color, depth, k + 1, w), c = Pixel(color, depth, k + w, w),
                        d = Pixel(color, depth, k + w + 1, w);
                    rgb = ((((rgb & 0xff00ff) + (b & 0xff00ff) + (c & 0xff00ff) + (d & 0xff00ff)) >> 2) & 0xff00ff) |
                          ((((rgb & 0xff00) + (b & 0xff00) + (c & 0xff00) + (d & 0xff00)) >> 2) & 0xff00);
                }
                buffer[y * Width + x] = rgb | unchecked((int)0xff000000);
            }
        using (var image = new Bitmap(Width, Height, PixelFormat.Format32bppRgb))
        {
            var data = image.LockBits(ClientRectangle, ImageLockMode.WriteOnly, image.PixelFormat);
            try
            {
                Marshal.Copy(buffer, 0, data.Scan0, buffer.Length);
            }
            finally
            {
                image.UnlockBits(data);
            }
            g.DrawImageUnscaled(image, 0, 0);
        }
    }
    static readonly Color[] colors = { Color.Gray,
                                       Color.FromArgb(218, 108, 28),
                                       Color.FromArgb(121, 79, 180),
                                       Color.FromArgb(0, 106, 201),
                                       Color.FromArgb(218, 108, 28),
                                       Color.FromArgb(218, 108, 28),
                                       Color.FromArgb(26, 130, 111),
                                       Color.FromArgb(26, 130, 111) };
    public static int Category(int kind)
    {
        return kind == 4 || kind == 5 ? 1 : kind >= 6 ? 4 : kind;
    }
    public static Color CategoryColor(int group)
    {
        return colors[group == 4 ? 6 : group];
    }
    void Hit(Point p)
    {
        if (!cam.Markers || Scene == null || (right ? Scene.After : Scene.Before) == null || cam.Selected >= 0)
            return;
        int nearest = -1;
        double min = 14 * 14;
        int step = Math.Max(1, (Scene.Marks.Length + 11999) / 12000);
        for (int i = 0; i < Scene.Marks.Length; i += step)
        {
            var m = Scene.Marks[i];
            if (cam.Group != 0 && Category(m.Kind) != cam.Group)
                continue;
            var v = Project(m.X, m.Y, m.Z);
            double dist = (v.X - p.X) * (v.X - p.X) + (v.Y - p.Y) * (v.Y - p.Y);
            if (dist < min)
            {
                min = dist;
                nearest = i;
            }
        }
        if (nearest >= 0)
            PickMark(nearest);
    }
    void DrawMarks(Graphics g)
    {
        if (!cam.Markers)
            return;
        using (var p = new Pen(Color.White, 2)) using (
            var white = new Pen(Color.FromArgb(215, 255, 255, 255), 4)) using (var fill = new SolidBrush(Color.White))
        {
            int step = Math.Max(1, (Scene.Marks.Length + 11999) / 12000);
            for (int i = cam.Selected < 0 ? 0 : cam.Selected; i < Scene.Marks.Length; i += step)
            {
                var m = Scene.Marks[i];
                if (cam.Group != 0 && Category(m.Kind) != cam.Group)
                    continue;
                var a = Project(m.X, m.Y, m.Z);
                if (a.X >= -16 && a.Y >= -16 && a.X < Width + 16 && a.Y < Height + 16)
                {
                    float r = cam.Selected >= 0 ? 11 : Scene.Marks.Length > 150 ? 3.5f : 6;
                    float x = (float)a.X, y = (float)a.Y;
                    p.Color = m.State == 3 ? Color.Firebrick : m.State == 4 ? Color.Gray : colors[m.Kind];
                    fill.Color = Color.FromArgb(68, p.Color);
                    g.DrawEllipse(white, x - r, y - r, 2 * r, 2 * r);
                    g.FillEllipse(fill, x - r, y - r, 2 * r, 2 * r);
                    g.DrawEllipse(p, x - r, y - r, 2 * r, 2 * r);
                }
                if (cam.Selected >= 0)
                    break;
            }
        }
    }
    void Axis(Graphics g, double x, double y, Color color, string text)
    {
        float cx = 51, cy = Height - 48;
        using (var p = new Pen(color, 2)) using (var b = new SolidBrush(color))
        {
            g.DrawLine(p, cx, cy, cx + (float)x * 27, cy + (float)y * 27);
            g.DrawString(text, tiny, b, cx + (float)x * 37 - 5, cy + (float)y * 37 - 8);
        }
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        if (Width < 10 || Height < 10)
            return;
        var g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        co = Math.Cos(cam.Yaw);
        si = Math.Sin(cam.Yaw);
        ce = Math.Cos(cam.Elevation);
        se = Math.Sin(cam.Elevation);
        ox = Width * .5 + cam.OffsetX;
        oy = Height * .5 + cam.OffsetY;
        scale = .465 * Math.Min(Width, Height * 1.14) / cam.Radius * cam.Zoom;
        var surface = Scene == null ? null : right ? Scene.After : Scene.Before;
        if (surface != null)
        {
            DrawModel(g, surface);
            DrawMarks(g);
            Axis(g, co, si * se, Color.IndianRed, "X");
            Axis(g, si, -se * co, Home.Teal, "Y");
            Axis(g, 0, -ce, Home.Blue, "Z");
            TextRenderer.DrawText(
                g, Math.Round(cam.Zoom * 100) + "%   ·   " + (surface.Length / 9).ToString("N0") + " 삼각형", tiny,
                new Rectangle(0, Height - 36, Width - 18, 22), Home.Muted,
                TextFormatFlags.Right | TextFormatFlags.VerticalCenter);
        }
        else
        {
            using (var p = new Pen(Color.FromArgb(226, 233, 240)))
            {
                for (int x = Width / 2 % 32; x < Width; x += 32)
                    for (int y = Height / 2 % 32; y < Height; y += 32)
                        g.DrawLine(p, x, y, x + 1, y);
            }
            int cx = Width / 2, cy = Height / 2 - 58;
            using (var pen = new Pen(right ? Home.Teal : Home.Blue, 2))
            {
                Point[] a = { new Point(cx - 38, cy), new Point(cx - 7, cy - 17), new Point(cx + 38, cy - 4),
                              new Point(cx + 7, cy + 13) };
                g.DrawPolygon(pen, a);
                for (int k = 0; k < 4; k++)
                    a[k].Y += 10;
                g.DrawLines(pen, new[] { a[0], a[3], a[2] });
            }
            var flags = TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter |
                        TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix;
            TextRenderer.DrawText(g, Empty, title, new Rectangle(15, cy + 40, Width - 30, 34), Home.Ink, flags);
            TextRenderer.DrawText(g, Hint, small, new Rectangle(15, cy + 78, Width - 30, 28), Home.Muted, flags);
        }
    }
}
}
