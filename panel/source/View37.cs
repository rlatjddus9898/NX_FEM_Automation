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
    internal float[] BoundaryBounds;
    public double Yaw, Elevation, Zoom, X, Y, Z, Radius = 1, OffsetX, OffsetY;
    public bool Moving;
    public event Action Updated = delegate {};
    public void Refresh()
    {
        Updated();
    }
    public void Fit(Scene37 scene)
    {
        double ax = 1e9, ay = 1e9, az = 1e9, bx = -1e9, by = -1e9, bz = -1e9;
        var arrays = scene == null ? new[] { BoundaryBounds }
            : new[] { scene.Before, scene.After, BoundaryBounds };
        foreach (var a in arrays)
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
        Yaw = .505;
        Elevation = .85;
        OffsetX = OffsetY = 0;
        Zoom = 1;
        Refresh();
    }
}

class View37 : Control
{
    readonly Camera37 cam;
    readonly bool right;
    Point start;
    public Action FitAll = delegate {};
    MouseButtons dragging;
    Scene37 scene;
    SplitOverlay boundary;
    internal SplitOverlay Overlay { get { return boundary; } }
    public Scene37 Scene
    {
        get { return scene; }
        set
        {
            scene = value;
            if (right) SetBoundary(null);
        }
    }
    public void SetBoundary(string part)
    {
        if (!right) return;
        boundary = null;
        cam.BoundaryBounds = null;
        try
        {
            boundary = SplitOverlay.Load(part, scene == null ? null : scene.After);
            if (boundary != null && (scene == null || scene.After == null))
            {
                cam.BoundaryBounds = boundary.Bounds;
                cam.Fit(scene);
            }
        }
        catch (Exception ex)
        {
            // A missing or damaged comparison sidecar must not disable the
            // original NXCM1 viewer or the user's FEM commands.
            System.Diagnostics.Trace.WriteLine("분할 표시 생략 · " + ex.Message);
        }
        Invalidate();
    }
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
            start = e.Location;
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
        MouseUp += (o, e) => Capture = false;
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
        DoubleClick += (o, e) => FitAll();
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
    Vertex EdgePoint(P p, double height)
    {
        P q = boundary.Frame.World(p, height);
        return Project(q.x, q.y, q.z);
    }
    // Clip to the major screen axis before walking a line. Correct its depth
    // to the pixel centre on the cap so the rear surface stays hidden even
    // when the camera is nearly level with the panel.
    void BoundaryLine(Vertex a, Vertex b, P normal, int w, int h, int samples)
    {
        double dx = b.X - a.X, dy = b.Y - a.Y;
        bool alongX = Math.Abs(dx) > Math.Abs(dy);
        double from = alongX ? a.X : a.Y, to = alongX ? b.X : b.Y;
        if (Math.Abs(to - from) < 1e-5) return;
        int first = (int)Math.Max(0, Math.Min(alongX ? w : h, Math.Ceiling(Math.Min(from, to))));
        int last = (int)Math.Max(-1, Math.Min((alongX ? w : h) - 1, Math.Floor(Math.Max(from, to))));
        double radius = .7 * samples * Math.Sqrt(dx * dx + dy * dy) / Math.Abs(to - from);
        bool cap = Math.Abs(normal.z) > 1e-5;
        for (int i = first; i <= last; ++i)
        {
            double t = (i - from) / (to - from);
            double center = alongX ? a.Y + dy * t : a.X + dx * t;
            if (center < -radius || center >= (alongX ? h : w) + radius) continue;
            double z = a.Z + (b.Z - a.Z) * t;
            for (int j = (int)Math.Ceiling(center - radius); j <= center + radius; ++j)
            {
                if (j < 0 || j >= (alongX ? h : w)) continue;
                int k = alongX ? j * w + i : i * w + j;
                if (depth[k] == Blank) continue;
                double surface = cap ? z - (j - center) * (alongX ? normal.y : normal.x) / normal.z : z;
                if (Math.Abs(surface - depth[k]) <= (cap ? .08 + .001 * scale : 1.5 * samples))
                    color[k] = 0x182f58;
            }
        }
    }
    P CapNormal()
    {
        P n = boundary.Frame.z;
        double a = si * n.x - co * n.y;
        return new P(co * n.x + si * n.y, se * a - ce * n.z, ce * a + se * n.z);
    }
    void DrawSeams(int w, int h, int samples)
    {
        P n = CapNormal();
        double level = n.z >= 0 ? boundary.Frame.h : 0;
        if (Math.Abs(n.z) > 1e-5)
            foreach (var edge in boundary.Seams)
                BoundaryLine(EdgePoint(edge.A, level), EdgePoint(edge.B, level), n, w, h, samples);
        foreach (P p in boundary.Ends)
            BoundaryLine(EdgePoint(p, 0), EdgePoint(p, boundary.Frame.h), new P(), w, h, samples);
    }
    void Wireframe(Graphics g)
    {
        double h = boundary.Frame.h, near = CapNormal().z >= 0 ? h : 0;
        Action<Pen, Vertex, Vertex> draw = (p, a, b) =>
            g.DrawLine(p, (float)a.X, (float)a.Y, (float)b.X, (float)b.Y);
        using (var rim = new Pen(Home.Teal, 1.4f))
        using (var rear = new Pen(Color.FromArgb(147, 175, 190), 1))
        using (var cut = new Pen(Color.FromArgb(24, 47, 88), 1.6f))
        {
            foreach (var e in boundary.Rims)
            {
                draw(rear, EdgePoint(e.A, h - near), EdgePoint(e.B, h - near));
                draw(rear, EdgePoint(e.A, 0), EdgePoint(e.A, h));
            }
            foreach (var e in boundary.Rims)
                draw(rim, EdgePoint(e.A, near), EdgePoint(e.B, near));
            foreach (var e in boundary.Seams)
                draw(cut, EdgePoint(e.A, near), EdgePoint(e.B, near));
            foreach (P p in boundary.Ends)
                draw(cut, EdgePoint(p, 0), EdgePoint(p, h));
        }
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
        if (boundary != null) DrawSeams(w, h, samples);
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
        if (surface != null || boundary != null)
        {
            if (surface != null)
                DrawModel(g, surface);
            else Wireframe(g);
            Axis(g, co, si * se, Color.IndianRed, "X");
            Axis(g, si, -se * co, Home.Teal, "Y");
            Axis(g, 0, -ce, Home.Blue, "Z");
            string info = boundary == null ? (surface.Length / 9).ToString("N0") + " 삼각형"
                : (surface == null ? "경계선 보기" : "I_PRT") + "   ·   " + boundary.Count.ToString("N0") + "개 영역";
            TextRenderer.DrawText(
                g, Math.Round(cam.Zoom * 100) + "%   ·   " + info, tiny,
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
