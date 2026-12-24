using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Linq;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace AssyIdealizer
{
    /// <summary>
    /// Software z-buffer view of the AFM. Camera and shading follow panel/source/View37.cs, the mouse follows NX.
    /// Added here: one matrix per placement, mesh colours, mesh lines, picking and an exploded view.
    /// </summary>
    class AfmView : Control
    {
        const float Blank = -1e30f;
        const int Paper = 0xf6f9fc, Outline = 0x335066;

        readonly AfmModel model;
        readonly Font small = new Font("Malgun Gothic", 8.5f);
        double middle, explode, zoom = 1, offsetX, offsetY, radius = 1;
        readonly double[] center = new double[3];
        /// <summary>AFM axes to the screen: rows are right, down and towards the viewer.</summary>
        readonly double[][] turn = { new double[3], new double[3], new double[3] };
        bool moving, dragged;
        Point start;
        float[] depth;
        int[] pixels, owners;
        int bufferWidth, bufferSamples;

        public bool MeshLines = true, PartColors;
        /// <summary>Pale placements get no mesh lines.</summary>
        public bool PlainPale;
        /// <summary>0 is the real position. Larger values move the parts apart along the AFM's Z axis only.</summary>
        public double Explode
        {
            get { return explode; }
            set
            {
                explode = value;
                if (zoom == 1 && offsetX == 0 && offsetY == 0)
                    Fit();
                Invalidate();
            }
        }
        /// <summary>The other placements are drawn pale. Empty means that nothing is selected.</summary>
        public HashSet<Place> Selected = new HashSet<Place>();
        public event Action<Place> Picked = delegate { };
        /// <summary>The user or Fit changed the camera.</summary>
        public event Action Moved = delegate { };

        public AfmView(AfmModel model)
        {
            this.model = model;
            DoubleBuffered = ResizeRedraw = true;
            BackColor = Color.FromArgb(246, 249, 252);
            MouseDown += (o, e) => {
                Focus();
                Capture = true;
                start = e.Location;
                // A second button makes it a drag, not a click.
                dragged = MouseButtons != MouseButtons.None && MouseButtons != e.Button;
            };
            MouseCaptureChanged += (o, e) => { if (!Capture) Rest(); };
            MouseMove += Drag;
            MouseUp += (o, e) => {
                bool click = !dragged && e.Button == MouseButtons.Left;
                Capture = false;
                Rest();
                if (click)
                    Picked(At(e.X, e.Y));
            };
            // Forward zooms in, the default since NX 10.
            MouseWheel += (o, e) => Zoom(e.X, e.Y, Math.Pow(1.18, e.Delta / 120.0));
            MouseDoubleClick += (o, e) => { if (e.Button == MouseButtons.Left) Fit(); };
            KeyDown += (o, e) => { if (e.Control && e.KeyCode == Keys.F) Fit(); };
            Look(.505, .85);
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
                small.Dispose();
            base.Dispose(disposing);
        }

        /// <summary>Back to the full quality after a drag.</summary>
        void Rest()
        {
            if (!moving)
                return;
            moving = false;
            Invalidate();
            Moved();
        }

        /// <summary>The point under the cursor stays where it is.</summary>
        void Zoom(int x, int y, double factor)
        {
            double next = Math.Max(.05, Math.Min(150, zoom * factor));
            offsetX += (x - Width * .5 - offsetX) * (1 - next / zoom);
            offsetY += (y - Height * .5 - offsetY) * (1 - next / zoom);
            zoom = next;
            Invalidate();
            Moved();
        }

        /// <summary>Turns about a screen axis: 0 moves the front to the right, 1 moves it down.</summary>
        void Turn(int row, double angle)
        {
            double c = Math.Cos(angle), s = Math.Sin(angle);
            for (int i = 0; i < 3; i++)
            {
                double side = turn[row][i], front = turn[2][i];
                turn[row][i] = c * side + s * front;
                turn[2][i] = c * front - s * side;
            }
        }

        /// <summary>
        /// As in NX: middle rotates, Shift + middle or middle + right moves, Ctrl + middle or left + middle zooms.
        /// </summary>
        void Drag(object sender, MouseEventArgs e)
        {
            if ((e.Button & MouseButtons.Middle) == 0)
            {
                Rest(); // The button was released outside the window.
                return;
            }
            int dx = e.X - start.X, dy = e.Y - start.Y;
            // A few pixels of movement still count as a click.
            if (!moving && Math.Abs(dx) + Math.Abs(dy) < 4)
                return;
            dragged = moving = true;
            if ((e.Button & MouseButtons.Right) != 0 || (ModifierKeys & Keys.Shift) != 0)
            {
                offsetX += dx;
                offsetY += dy;
            }
            else if ((e.Button & MouseButtons.Left) != 0 || (ModifierKeys & Keys.Control) != 0)
                Zoom(Width / 2, Height / 2, Math.Exp(-dy * .006));
            else
            {
                Turn(0, dx * .009);
                Turn(1, dy * .009);
            }
            start = e.Location;
            Invalidate();
            Moved();
        }

        public void Look(double yaw, double elevation)
        {
            double cy = Math.Cos(yaw), sy = Math.Sin(yaw), ce = Math.Cos(elevation), se = Math.Sin(elevation);
            turn[0] = new[] { cy, sy, 0 };
            turn[1] = new[] { se * sy, -se * cy, -ce };
            turn[2] = new[] { ce * sy, -ce * cy, se };
            Fit();
        }

        IEnumerable<Place> Drawn { get { return model.Places.Where(p => p.Shape != null && p.Visible); } }

        /// <summary>Fits what is visible.</summary>
        public void Fit()
        {
            // The parts move away from the middle of the real position, so that comes first.
            if (Extent(0))
                Extent(explode);
            Moved();
        }

        /// <summary>Fits more parts, unless the user has moved or zoomed.</summary>
        public void FitUntouched()
        {
            if (!moving && zoom == 1 && offsetX == 0 && offsetY == 0)
                Fit();
        }

        /// <summary>Takes over the camera of another view of the same assembly.</summary>
        public void Follow(AfmView other)
        {
            for (int i = 0; i < 3; i++)
                other.turn[i].CopyTo(turn[i], 0);
            other.center.CopyTo(center, 0);
            middle = other.middle;
            radius = other.radius;
            zoom = other.zoom;
            offsetX = other.offsetX;
            offsetY = other.offsetY;
            moving = other.moving;
            Invalidate();
        }

        bool Extent(double spread)
        {
            double[] low = { 1e30, 1e30, 1e30 }, high = { -1e30, -1e30, -1e30 };
            foreach (Place place in Drawn)
                for (int corner = 0; corner < 8; corner++)
                {
                    Shape s = place.Shape;
                    double[] p = place.World((corner & 1) == 0 ? s.Low[0] : s.High[0], (corner & 2) == 0 ? s.Low[1] : s.High[1],
                                             (corner & 4) == 0 ? s.Low[2] : s.High[2]);
                    for (int i = 0; i < 3; i++)
                    {
                        double v = p[i] + (i == 2 ? (place.Center[2] - middle) * spread : 0);
                        low[i] = Math.Min(low[i], v);
                        high[i] = Math.Max(high[i], v);
                    }
                }
            if (low[0] > high[0])
                return false;
            double sum = 0;
            for (int i = 0; i < 3; i++)
            {
                center[i] = (low[i] + high[i]) / 2;
                sum += (high[i] - low[i]) * (high[i] - low[i]);
            }
            if (spread == 0)
                middle = center[2];
            radius = Math.Max(1e-5, Math.Sqrt(sum) / 2);
            offsetX = offsetY = 0;
            zoom = 1;
            Invalidate();
            return true;
        }

        Place At(int x, int y)
        {
            int i = (y * bufferWidth + x) * bufferSamples;
            return owners == null || x < 0 || y < 0 || x >= Width || y >= Height || i >= owners.Length || owners[i] < 0 ? null : model.Places[owners[i]];
        }

        /// <summary>Distinct colours for parts whose CAD colours are the same.</summary>
        public static int PartColor(string fem)
        {
            int hash = 17;
            foreach (char c in fem.ToUpperInvariant())
                hash = unchecked(hash * 31 + c);
            double hue = (hash & 0x7fffffff) % 360 / 60.0;
            Func<double, int> channel = shift => {
                double k = (shift + hue) % 6;
                return (int)(225 - 120 * Math.Max(0, Math.Min(1, Math.Min(k, 4 - k))));
            };
            return channel(5) << 16 | channel(3) << 8 | channel(1);
        }

        static int Pale(int rgb)
        {
            int grey = ((rgb >> 16) + (rgb >> 8 & 255) + (rgb & 255)) / 3;
            int value = 214 + grey / 12;
            return value << 16 | value << 8 | value;
        }

        double scale;

        void DrawModel(Graphics g)
        {
            int samples = moving || Width * Height > 1450000 ? 1 : 2, w = Width * samples, h = Height * samples;
            if (depth == null || depth.Length != w * h)
            {
                depth = new float[w * h];
                pixels = new int[w * h];
                owners = new int[w * h];
            }
            bufferWidth = w;
            bufferSamples = samples;
            for (int i = 0; i < depth.Length; i++)
            {
                depth[i] = Blank;
                owners[i] = -1;
            }
            double s = scale * samples, ox = (Width * .5 + offsetX) * samples, oy = (Height * .5 + offsetY) * samples;
            for (int index = 0; index < model.Places.Count; index++)
            {
                Place place = model.Places[index];
                if (place.Shape == null || !place.Visible)
                    continue;
                // Rows of the matrix from FEM coordinates to the screen.
                double[] m = place.Matrix;
                var t = new double[12];
                for (int column = 0; column < 4; column++)
                {
                    double x = m[column], y = m[4 + column], z = m[8 + column];
                    if (column == 3)
                    {
                        x -= center[0];
                        y -= center[1];
                        z += (place.Center[2] - middle) * Explode - center[2];
                    }
                    for (int row = 0; row < 3; row++)
                        t[4 * row + column] = (turn[row][0] * x + turn[row][1] * y + turn[row][2] * z) * s;
                }
                t[3] += ox;
                t[7] += oy;
                bool pale = Selected.Count > 0 && !Selected.Contains(place);
                // A selected part stays visible inside a closed box.
                if (Selected.Count > 0 && !pale)
                    t[11] += 8 * radius * s;
                foreach (var group in place.Shape.Groups)
                {
                    int color = PartColors && place.Coupling == null ? PartColor(place.Fem) : group.Key;
                    Fill(group.Value, t, pale ? Pale(color) : color, index, w, h, MeshLines && !moving && !(pale && PlainPale) ? .6 * samples : 0);
                }
            }
            Show(g, samples, w);
        }

        void Fill(float[] a, double[] t, int color, int owner, int w, int h, double line)
        {
            int red = color >> 16 & 255, green = color >> 8 & 255, blue = color & 255;
            for (int i = 0; i < a.Length; i += 9)
            {
                double ax = t[0] * a[i] + t[1] * a[i + 1] + t[2] * a[i + 2] + t[3], ay = t[4] * a[i] + t[5] * a[i + 1] + t[6] * a[i + 2] + t[7],
                       az = t[8] * a[i] + t[9] * a[i + 1] + t[10] * a[i + 2] + t[11],
                       bx = t[0] * a[i + 3] + t[1] * a[i + 4] + t[2] * a[i + 5] + t[3], by = t[4] * a[i + 3] + t[5] * a[i + 4] + t[6] * a[i + 5] + t[7],
                       bz = t[8] * a[i + 3] + t[9] * a[i + 4] + t[10] * a[i + 5] + t[11],
                       cx = t[0] * a[i + 6] + t[1] * a[i + 7] + t[2] * a[i + 8] + t[3], cy2 = t[4] * a[i + 6] + t[5] * a[i + 7] + t[6] * a[i + 8] + t[7],
                       cz = t[8] * a[i + 6] + t[9] * a[i + 7] + t[10] * a[i + 8] + t[11];
                double x = bx - ax, y = by - ay, z = bz - az, u = cx - ax, v = cy2 - ay, q3 = cz - az;
                double nx = y * q3 - z * v, ny = z * u - x * q3, nz = x * v - y * u;
                if (Math.Abs(nz) < 1e-8)
                    continue;
                int x0 = (int)Math.Max(0, Math.Min(w, Math.Ceiling(Math.Min(ax, Math.Min(bx, cx))))),
                    x1 = (int)Math.Min(w - 1, Math.Max(-1, Math.Max(ax, Math.Max(bx, cx)))),
                    y0 = (int)Math.Max(0, Math.Min(h, Math.Ceiling(Math.Min(ay, Math.Min(by, cy2))))),
                    y1 = (int)Math.Min(h - 1, Math.Max(-1, Math.Max(ay, Math.Max(by, cy2))));
                if (x0 > x1 || y0 > y1)
                    continue;
                double inv = (nz < 0 ? -1 : 1) / Math.Sqrt(nx * nx + ny * ny + nz * nz);
                double light = .5 + .28 * nz * inv + .3 * Math.Max(0, (-nx * .33 - ny * .68 + nz * .65) * inv);
                int rgb = Math.Min(255, (int)(red * light)) << 16 | Math.Min(255, (int)(green * light)) << 8 | Math.Min(255, (int)(blue * light));
                int edge = (rgb >> 1) & 0x7f7f7f;
                // Barycentric distance that equals the line width at each of the three sides.
                double area = Math.Abs(nz), lp = line * Math.Sqrt(u * u + v * v) / area, lq = line * Math.Sqrt(x * x + y * y) / area,
                       lr = line * Math.Sqrt((u - x) * (u - x) + (v - y) * (v - y)) / area;
                // Lines closer than a few pixels would only turn the part black.
                bool lines = line > 0 && lp + lq + lr < .55;
                double du = v / nz, dv = -y / nz;
                for (int row = y0; row <= y1; row++)
                {
                    double j = row - ay, p = (v * (x0 - ax) - u * j) / nz, q = (x * j - y * (x0 - ax)) / nz;
                    int k = row * w + x0;
                    for (int col = x0; col <= x1; col++, k++, p += du, q += dv)
                    {
                        if (p < -1e-7 || q < -1e-7 || p + q > 1.0000001)
                            continue;
                        float d = (float)(az + z * p + q3 * q);
                        if (d <= depth[k])
                            continue;
                        depth[k] = d;
                        owners[k] = owner;
                        pixels[k] = lines && (p < lp || q < lq || 1 - p - q < lr) ? edge : rgb;
                    }
                }
            }
        }

        int Pixel(int i, int w)
        {
            float z = depth[i];
            if (z == Blank)
                return Paper;
            int id = owners[i];
            // A step in depth. A steep flat face changes evenly from pixel to pixel and is no outline.
            if (i >= w && i < depth.Length - w &&
                (z - depth[i - 1] + (z - depth[i + 1]) > 3 || z - depth[i - w] + (z - depth[i + w]) > 3 || id != owners[i + 1] || id != owners[i + w]))
                return Selected.Count > 0 && !Selected.Contains(model.Places[id]) ? 0xb4bec8 : Outline;
            return pixels[i];
        }

        void Show(Graphics g, int samples, int w)
        {
            var buffer = new int[Width * Height];
            for (int y = 0; y < Height; y++)
                for (int x = 0; x < Width; x++)
                {
                    int k = samples * (w * y + x), rgb = Pixel(k, w);
                    if (samples == 2)
                    {
                        int b = Pixel(k + 1, w), c = Pixel(k + w, w), d = Pixel(k + w + 1, w);
                        rgb = ((((rgb & 0xff00ff) + (b & 0xff00ff) + (c & 0xff00ff) + (d & 0xff00ff)) >> 2) & 0xff00ff) |
                              ((((rgb & 0xff00) + (b & 0xff00) + (c & 0xff00) + (d & 0xff00)) >> 2) & 0xff00);
                    }
                    buffer[y * Width + x] = rgb | unchecked((int)0xff000000);
                }
            using (var image = new Bitmap(Width, Height, PixelFormat.Format32bppRgb))
            {
                var data = image.LockBits(new Rectangle(0, 0, Width, Height), ImageLockMode.WriteOnly, image.PixelFormat);
                try { Marshal.Copy(buffer, 0, data.Scan0, buffer.Length); }
                finally { image.UnlockBits(data); }
                g.DrawImageUnscaled(image, 0, 0);
            }
        }

        void Axis(Graphics g, double x, double y, Color color, string text)
        {
            float ax = 46, ay = Height - 44;
            using (var pen = new Pen(color, 2))
            using (var brush = new SolidBrush(color))
            {
                g.DrawLine(pen, ax, ay, ax + (float)x * 27, ay + (float)y * 27);
                g.DrawString(text, small, brush, ax + (float)x * 37 - 5, ay + (float)y * 37 - 8);
            }
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            if (Width < 10 || Height < 10)
                return;
            Graphics g = e.Graphics;
            scale = .465 * Math.Min(Width, Height * 1.14) / radius * zoom;
            DrawModel(g);
            g.SmoothingMode = SmoothingMode.AntiAlias;
            Axis(g, turn[0][0], turn[1][0], Color.IndianRed, "X");
            Axis(g, turn[0][1], turn[1][1], Color.FromArgb(0, 122, 112), "Y");
            Axis(g, turn[0][2], turn[1][2], Color.FromArgb(38, 98, 186), "Z");
            TextRenderer.DrawText(g, Width < 560 ? "휠 누르고 드래그: 회전   |   휠: 확대/축소" : "휠 누르고 드래그: 회전   |   Shift+휠 버튼: 이동   |   휠: 확대/축소   |   더블클릭: 맞춤", small,
                                  new Rectangle(90, Height - 28, Width - 100, 22), Color.FromArgb(94, 110, 128),
                                  TextFormatFlags.Right | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
        }
    }
}
