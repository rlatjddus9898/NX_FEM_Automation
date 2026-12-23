using System;
using System.IO;
using System.Collections.Generic;
using System.Linq;
using System.Globalization;
using System.Text;

namespace PanelCore
{
    using System.Text.RegularExpressions;
// This helper is compiled both into the UI and into the standalone NX journal.
// NX load diagnostics can use a leaf name, a path or a name without ".prt".
internal static class ComponentName
{
    // Processing exclusions can also mean "no local panel solid". Only a
    // fastener designation in the part name identifies a hidden tree item.
    // Use the leaf, never a parent folder, NX instance number or stage result.
    const RegexOptions NameOptions = RegexOptions.IgnoreCase | RegexOptions.CultureInvariant;
    static readonly Regex Hardware = new Regex(
        @"(?<![\p{L}\d])(?:(?:WASHER|BOLT|INSERT|SCREW|NUT|SHCS|HSCS|HARDWARE|" +
        @"(?:평|스프링)?와[셔샤]|(?:육각)?볼트|인서트|나사|너트)(?:\d+|[A-Z])?|" +
        @"M[1-9]\d?(?:[.,]\d+)?(?:\s*[X×*]\s*\d+(?:[.,]\d+)?L?)*)(?![\p{L}\d]|[.,]\d)", NameOptions);
    // Structural components may describe a bolt hole or insert in their name.
    static readonly Regex Structure = new Regex(
        @"PANEL|PLATE|BRACK(?:ET|TE)|(?<![A-Z])BKT|FRAME|SUPPORT|LONGERON|STIFFENER|REINFORC|" +
        @"HOLDER|HOLE|HEAT[ _-]*PIPE|패널|판넬|브래킷|브라켓|보강|지지대|구멍|홀", NameOptions);
    internal static bool HardwareOnly(string name)
    {
        return Hardware.IsMatch(name) && !Structure.IsMatch(name);
    }
    internal static bool HardwareReference(string key)
    {
        return HardwareOnly(key) && !Regex.IsMatch(key,@"(?:^|[^A-Z])(WAVE|LINK|MASTER)(?![A-Z])",NameOptions);
    }
    internal static string Key(string name)
    {
        string s=(name ?? "").Trim().Replace('\\','/');
        s=s.Substring(s.LastIndexOf('/')+1);
        if (s.EndsWith(".prt",StringComparison.OrdinalIgnoreCase)) s=s.Substring(0,s.Length-4);
        if (s.IndexOfAny(new[]{'|','\r','\n','\0'})>=0 || s=="." || s=="..") return "";
        return s.Trim();
    }
}

public struct P
{
    public double x, y, z;
    public P(double x, double y, double z = 0)
    {
        this.x = x;
        this.y = y;
        this.z = z;
    }
    public static P operator +(P a, P b)
    {
        return new P(a.x + b.x, a.y + b.y, a.z + b.z);
    }
    public static P operator -(P a, P b)
    {
        return new P(a.x - b.x, a.y - b.y, a.z - b.z);
    }
    public static P operator *(P a, double b)
    {
        return new P(a.x * b, a.y * b, a.z * b);
    }
    public static P operator /(P a, double b)
    {
        return a * (1 / b);
    }
    public double Dot(P b)
    {
        return x * b.x + y * b.y + z * b.z;
    }
    public P Cross(P b)
    {
        return new P(y * b.z - z * b.y, z * b.x - x * b.z, x * b.y - y * b.x);
    }
    public double Det(P b)
    {
        return x * b.y - y * b.x;
    }
    public double Len
    {
        get {
            return Math.Sqrt(Dot(this));
        }
    }
    public P Unit
    {
        get {
            if (Len < 1e-10)
                throw new Exception("방향 벡터의 길이가 0입니다.");
            return this / Len;
        }
    }
    public P Flat
    {
        get {
            return new P(x, y);
        }
    }
    public P Canon
    {
        get {
            double a = Math.Abs(x), b = Math.Abs(y), c = Math.Abs(z);
            return (c >= b && c >= a ? z : b >= a ? y : x) < 0 ? this * (-1) : this;
        }
    }
    public string Key
    {
        get {
            return Math.Round(x * 1e5) + "," + Math.Round(y * 1e5) + "," + Math.Round(z * 1e5);
        }
    }
    public static P Parse(string s)
    {
        double[] a = s.Split(new[] { ',' }).Select(t => double.Parse(t, CultureInfo.InvariantCulture)).ToArray();
        return new P(a[0], a[1], a.Length > 2 ? a[2] : 0);
    }
    public override string ToString()
    {
        return String.Format(CultureInfo.InvariantCulture, "{0:G16},{1:G16},{2:G16}", x, y, z);
    }
    public double Dist(P a, P b)
    {
        P d = b - a;
        double l = d.Dot(d);
        return (this - a - d * (l < 1e-20 ? 0 : Math.Min(1, Math.Max(0, (this - a).Dot(d) / l)))).Len;
    }
}
public class Frame
{
    public P o, x = new P(1, 0), y = new P(0, 1), z = new P(0, 0, 1);
    public double h;
    public P Local(P a)
    {
        a = a - o;
        return new P(x.Dot(a), y.Dot(a), z.Dot(a));
    }
    public P World(P a)
    {
        return o + x * a.x + y * a.y + z * a.z;
    }
    public P World(P a, double w)
    {
        return World(new P(a.x, a.y, w));
    }
    public void Validate()
    {
        if (h <= 0 || Math.Abs(x.Len - 1) > 1e-7 || Math.Abs(y.Len - 1) > 1e-7 || (x.Cross(y) - z).Len > 1e-7 ||
            Math.Abs(z.Len - 1) > 1e-7)
            throw new Exception("로컬 축 또는 두께 오류");
    }
}
// NX provenance for a straight portion of an internal cap loop. The normal
// comes from the adjacent wall, independently of edge order and global axes.
public class Wall
{
    public P a, b, along;
    public string face;
}
public class Ring : List<P>
{
    // A sampled arc and a regular polygon can otherwise have identical vertices.
    public bool linearOnly;
    public List<Wall> walls;
    public Ring() {}
    public Ring(IEnumerable<P> pts) : base(pts) {}
    public P At(int i)
    {
        return this[(i + Count) % Count];
    }
    public double Signed
    {
        get {
            double r = 0;
            for (int i = 0; i < Count; i++)
                r += this[i].Det(At(i + 1));
            return .5 * r;
        }
    }
    public double Area
    {
        get {
            return Math.Abs(Signed);
        }
    }
    public P Center
    {
        get {
            P sum = new P();
            foreach (P p in this)
                sum = sum + p;
            return sum / Count;
        }
    }
    public bool Inside(P p)
    {
        bool hit = false;
        for (int i = 0; i < Count; i++)
        {
            P a = this[i], b = At(i + 1);
            if ((a.y > p.y) != (b.y > p.y) && p.x < (b.x - a.x) * (p.y - a.y) / (b.y - a.y) + a.x)
                hit = !hit;
        }
        return hit;
    }
    public double Distance(P p)
    {
        double d = double.MaxValue;
        for (int i = 0; i < Count; i++)
            d = Math.Min(d, p.Dist(this[i], At(i + 1)));
        return d;
    }
    public Ring Clean(double tol = 1e-5)
    {
        Ring r = new Ring(this) { linearOnly = linearOnly, walls = walls };
        bool change = true;
        while (change && r.Count > 2)
        {
            change = false;
            for (int i = r.Count - 1; i >= 0 && r.Count > 2; i--)
                if (r[i].Dist(r.At(i - 1), r.At(i + 1)) < tol)
                {
                    r.RemoveAt(i);
                    change = true;
                }
        }
        if (r.Count < 3 || r.Area < 1e-7)
            throw new Exception("면적이 없거나 닫히지 않은 경계");
        return r;
    }
    public bool TryCircle(out P center, out double radius)
    {
        center = new P();
        radius = 0;
        if (linearOnly || Count < 8) return false;
        P p = this[0], u = new P(), v = new P();
        foreach (var point in this)
            if ((point-p).Len > u.Len) u = point-p;
        foreach (var point in this)
            if (Math.Abs(u.Det(point-p)) > Math.Abs(u.Det(v))) v = point-p;
        double den = 2*u.Det(v);
        if (Math.Abs(den) < 1e-10) return false;
        center = p + new P(u.Dot(u)*v.y-v.Dot(v)*u.y, v.Dot(v)*u.x-u.Dot(u)*v.x) / den;
        radius = (center-p).Len;
        if (!Inside(center)) return false;
        foreach (var point in this)
            if (Math.Abs((point-center).Len-radius) > Math.Max(.002,radius*.0005)) return false;
        return true;
    }
    public string Shape
    {
        get {
            P c;
            double r;
            if (TryCircle(out c, out r))
                return "Circle";
            if (Count == 4 && Enumerable.Range(0, 4).All(
                                  i => Math.Abs((At(i) - At(i - 1)).Unit.Dot((At(i + 1) - At(i)).Unit)) < .001))
                return "Rectangle";
            return Count < 12 ? "Polygon" : "Irregular";
        }
    }
    public static Ring Rect(double x, double y, double a, double b, double deg = 0)
    {
        double r = deg * Math.PI / 180;
        P u = new P(Math.Cos(r), Math.Sin(r)) * (a / 2), v = new P(-Math.Sin(r), Math.Cos(r)) * (b / 2),
          p = new P(x, y);
        var ring = new Ring { p - u - v, p + u - v, p + u + v, p - u + v };
        ring.linearOnly = true;
        return ring;
    }
    public static Ring Circle(double x, double y, double r, int n = 32)
    {
        return new Ring(Enumerable.Range(0, n).Select(
            i => new P(x + r * Math.Cos(i * 2 * Math.PI / n), y + r * Math.Sin(i * 2 * Math.PI / n))));
    }
    public override string ToString()
    {
        return String.Join(" ", this.Select(p => p.ToString()).ToArray());
    }
}
public class Region : List<Ring>
{
    public string id = "";
    public Region() {}
    public Region(string id, IEnumerable<Ring> loops)
    {
        this.id = id;
        AddRange(loops.OrderByDescending(r => r.Area));
        if (Count == 0)
            throw new Exception(id + " 경계 없음");
        for (int i = 0; i < Count; i++)
            if ((this[i].Signed > 0) != (i == 0))
                this[i].Reverse();
    }
    public double Area
    {
        get {
            return this.Sum(r => r.Signed);
        }
    }
    public bool ContainsPoint(P p)
    {
        return this[0].Inside(p) && this.Skip(1).All(h => !h.Inside(p));
    }
}
public class Design
{
    public Frame f = new Frame();
    public double upper, lower;
    public List<Region> zones = new List<Region>();
    public double Area
    {
        get {
            return zones.Sum(r => r.Area);
        }
    }
    public void Write(string path)
    {
        using (StreamWriter w = new StreamWriter(path, false, Encoding.UTF8))
        {
            w.WriteLine("PANEL2 " + f.o + " " + f.x + " " + f.y + " " + f.z + " " + f.h.ToString("R") + " " +
                        upper.ToString("R") + " " + lower.ToString("R"));
            foreach (Region r in zones)
            {
                w.WriteLine("@" + r.id);
                foreach (Ring a in r)
                    w.WriteLine((a.linearOnly ? "L " : "") + a);
            }
        }
    }
    public static Design Read(string path)
    {
        string[] lines = File.ReadAllLines(path), v = lines[0].Split(new[] { ' ' });
        if (v[0] != "PANEL2")
            throw new Exception("경계 데이터 형식 오류");
        Design g = new Design();
        g.f.o = P.Parse(v[1]);
        g.f.x = P.Parse(v[2]);
        g.f.y = P.Parse(v[3]);
        g.f.z = P.Parse(v[4]);
        g.f.h = double.Parse(v[5]);
        g.upper = double.Parse(v[6]);
        g.lower = double.Parse(v[7]);
        g.f.Validate();
        foreach (string s in lines.Skip(1))
        {
            if (s.StartsWith("@"))
                g.zones.Add(new Region { id = s.Substring(1) });
            else
            {
                bool linear = s.StartsWith("L ", StringComparison.Ordinal);
                g.zones.Last().Add(new Ring((linear ? s.Substring(2) : s).Split(new[] { ' ' }).Select(P.Parse))
                                    { linearOnly = linear });
            }
        }
        if (g.Area <= 0)
            throw new Exception("패널 면적 오류");
        return g;
    }
}
public class Patch
{
    public P n, p;
    public double area;
    public string id;
    public List<P> vertices = new List<P>(), dirs = new List<P>();
    public List<string> side = new List<string>();
}
public class Axis
{
    // Face vertex lists from NX are unordered and can include repeated edge
    // endpoints. Form one projected hull per plane to measure support, including
    // triangular and rotated caps whose bounding rectangles overlap spuriously.
    static Ring Hull(List<P> points, P origin, P x, P y)
    {
        var xy = points.ConvertAll(t => new P((t-origin).Dot(x), (t-origin).Dot(y)));
        xy.Sort((a, b) => a.x == b.x ? a.y.CompareTo(b.y) : a.x.CompareTo(b.x));
        Ring boundary = new Ring();
        for (int side = 0; side < 2; ++side)
        {
            int start = boundary.Count;
            foreach (P q in xy)
            {
                while (boundary.Count >= start + 2)
                {
                    int last = boundary.Count - 1;
                    P prev = boundary[last-1], curr = boundary[last];
                    if ((curr - prev).Det(q - curr) > 1e-10) break;
                    boundary.RemoveAt(last);
                }
                boundary.Add(q);
            }
            if (boundary.Count > start) boundary.RemoveAt(boundary.Count-1);
            xy.Reverse();
        }
        return boundary;
    }
    static double Support(Ring a, Ring b)
    {
        if (a.Count < 3 || b.Count < 3 || a.Area < 1e-8 || b.Area < 1e-8) return 0;
        Ring clipped = a;
        for (int i = 0; i < b.Count && clipped.Count >= 3; ++i)
        {
            Ring next = new Ring();
            P p = b[i], d = b.At(i+1) - p;
            for (int j = 0; j < clipped.Count; ++j)
            {
                P q = clipped[j], r = clipped.At(j+1);
                double u = d.Det(q-p), v = d.Det(r-p);
                if (u >= 0) next.Add(q);
                if (u * v < 0) next.Add(q + (r-q)*(u/(u-v)));
            }
            clipped = next;
        }
        return Math.Min(1, clipped.Area / Math.Max(a.Area,b.Area));
    }
    static Dictionary<string, byte> SideIndex(IEnumerable<Patch> patches)
    {
        var index = new Dictionary<string, byte>();
        foreach (Patch patch in patches)
            foreach (string id in patch.side)
                index[id] = 0;
        return index;
    }
    public static Frame Detect(List<Patch> faces, bool reverse = false)
    {
        double best = 0;
        Frame f = null;
        var tested = new List<P>();
        foreach (Patch a in faces.OrderByDescending(t => t.area))
        {
            P n = a.n.Unit.Canon;
            if (tested.Any(axis => Math.Abs(axis.Dot(n)) > 1 - 1e-12)) continue;
            tested.Add(n);
            var pool = faces.Where(b => Math.Abs(n.Dot(b.n)) > .999999).ToList();
            var planes = pool.GroupBy(b => Math.Round(n.Dot(b.p), 4))
                             .Select(g => new { z = g.First().p.Dot(n), s = g.Sum(t => t.area),
                                                orientation = g.Sum(t => t.area * t.n.Dot(n)),
                                                pts = g.SelectMany(t => t.vertices).ToList(),
                                                dirs = g.SelectMany(t => t.dirs).ToList(),
                                                sides = SideIndex(g) })
                             .Where(g => g.pts.Count >= 3)
                             .OrderBy(g => g.z)
                             .ToList();
            foreach (var lo in planes)
                foreach (var hi in planes)
                {
                    double h = hi.z - lo.z;
                    if (h < .001 || Math.Min(lo.s, hi.s) < best * .20)
                        continue;
                    P u = new P();
                    double len = 0;
                    for (int i = 0; i < (lo.dirs.Count > 0 ? lo.dirs.Count : lo.pts.Count); i++)
                    {
                        P d = lo.dirs.Count > 0 ? lo.dirs[i] : lo.pts[(i + 1) % lo.pts.Count] - lo.pts[i];
                        d = d - n * n.Dot(d);
                        if (d.Len > len + .0001)
                        {
                            len = d.Len;
                            u = d.Unit.Canon;
                        }
                    }
                    if (len < .001)
                        continue;
                    P v = n.Cross(u);
                    double overlap = Support(Hull(lo.pts,lo.pts[0],u,v), Hull(hi.pts,lo.pts[0],u,v));
                    if (overlap < 1e-7) continue;
                    double m = Math.Min(lo.s, hi.s), adj = lo.sides.Keys.Any(id => hi.sides.ContainsKey(id)) ? 1.15 : 1;
                    // Shared interfaces contribute opposite normals and cancel.
                    // Prefer genuinely outward pairs over a large same-sided step.
                    double facing = Math.Max(0, -lo.orientation/lo.s) * Math.Max(0, hi.orientation/hi.s);
                    double score = m * overlap * adj * (.02 + .98 * facing) *
                                   Math.Sqrt(m / Math.Max(lo.s, hi.s)) / (1 + h / Math.Sqrt(m));
                    if (score > best)
                    {
                        best = score;
                        P z = reverse ? n * (-1) : n, y = z.Cross(u);
                        f = new Frame { x = u, y = y, z = z, h = h,
                                        o = n * (reverse ? hi.z : lo.z) + u * lo.pts.Min(t => t.Dot(u)) +
                                            y * lo.pts.Min(t => t.Dot(y)) };
                    }
                }
        }
        if (f == null)
            throw new Exception("겹치는 평행 기준면을 찾지 못했습니다.");
        f.Validate();
        return f;
    }
}
public class Cut
{
    public P p, d;
    public string why;
    // null = unbounded plane. Otherwise extrude the connected path as a single sheet.
    public List<P> path;
    public static int LogicalSides(Ring ring) { return Corners(ring).Count; }

    // Keep real corners, but treat runs of three or more co-circular chords as one side.
    // Testing four samples (rather than just the turning angle) preserves shallow kinks.
    public static List<int> Corners(Ring ring)
    {
        int n = ring.Count;
        var curved = new bool[n];
        if (!ring.linearOnly && n >= 4)
            for (int i = 0; i < n; ++i)
            {
                P a = ring.At(i - 1), b = ring[i], c = ring.At(i + 1), e = ring.At(i + 2);
                P u = b - a, v = c - a, w = c - b, z = e - c;
                double den = 2 * u.Det(v);
                if (Math.Abs(den) < 1e-10 || u.Dot(w) < .85 * u.Len * w.Len ||
                    w.Dot(z) < .85 * w.Len * z.Len || den * w.Det(z) <= 0) continue;
                P off = new P(u.Dot(u) * v.y - v.Dot(v) * u.y, v.Dot(v) * u.x - u.Dot(u) * v.x) / den;
                if (Math.Abs((e - a - off).Len - off.Len) < Math.Max(1e-6, off.Len * 1e-8))
                    curved[i] = curved[(i + 1) % n] = true;
            }
        // A simulated plane can end inside the first or last chord of an arc.
        // The truncated chord is shorter, but its turn is still the same as
        // the adjoining arc samples. Do not count it as a new, very short edge.
        bool[] original = (bool[])curved.Clone();
        if (!ring.linearOnly && n >= 5)
            for (int i = 0; i < n; ++i)
            {
                if (original[i]) continue;
                for (int step = -1; step <= 1; step += 2)
                {
                    if (!original[(i + step + n) % n]) continue;
                    P a = ring[i] - ring.At(i - step), b = ring.At(i + step) - ring[i],
                      c = ring.At(i + step*2) - ring.At(i + step);
                    if (a.Len <= b.Len && a.Dot(b) > 0 && Math.Abs(a.Unit.Det(b.Unit)-b.Unit.Det(c.Unit)) < 1e-6)
                        curved[i] = true;
                }
            }
        var indices = new List<int>();
        for (int i = 0; i < n; ++i)
            if (!curved[i] && ring[i].Dist(ring.At(i - 1), ring.At(i + 1)) >= 1e-5)
                indices.Add(i);
        return indices;
    }
    public double Side(P q)
    {
        return d.Det(q - p);
    }
    public bool Straddles(Ring outer)
    {
        return outer.Any(q => Side(q) < -.001) && outer.Any(q => Side(q) > .001);
    }
    public bool SharedBoundary(Design shape)
    {
        const double tol = .0001;
        // A single shared segment cannot certify a panel-wide plane. This
        // check runs both in the CAD transaction and again after reopening.
        if (path == null && shape.zones.Any(r => Straddles(r[0]))) return false;
        var forward = new List<double[]>();
        var reverse = new List<double[]>();
        double lo = double.NegativeInfinity, hi = double.PositiveInfinity;
        if (path != null)
        {
            lo = path.Min(q => d.Dot(q-p));
            hi = path.Max(q => d.Dot(q-p));
        }
        foreach (Region region in shape.zones)
        {
            Ring loop = region[0];
            for (int i=0; i<loop.Count; ++i)
            {
                P a = loop[i], b = loop.At(i+1);
                if (Math.Abs(Side(a)) > tol || Math.Abs(Side(b)) > tol) continue;
                double x = d.Dot(a-p), y = d.Dot(b-p);
                double left = Math.Max(lo, Math.Min(x,y)), right = Math.Min(hi, Math.Max(x,y));
                if (right - left <= tol) continue;
                if ((x<y ? reverse : forward).Any(span =>
                    Math.Min(span[1],right)-Math.Max(span[0],left) > tol)) return true;
                (x<y ? forward : reverse).Add(new[]{left,right});
            }
        }
        return false;
    }
    public override string ToString()
    {
        return (path == null ? p + " " + d : "sheet " + new Ring(path)) + " " + why;
    }
    static Cut Plane(P start, P direction, string kind)
    {
        return new Cut { p = start, d = direction.Unit.Canon, why = kind };
    }
    static Cut Sheet(string kind, params P[] points)
    {
        var c = Plane(points[0], points[1] - points[0], kind);
        c.path = new List<P>(points);
        return c;
    }
    public static List<Cut> Plan(Region r, double size, bool holes, bool outside, string manual, Action<string> log)
    {
        return Alternatives(r, size, .2, 8, holes, outside, manual, log)[0];
    }

    // Nothing is committed to CAD here. Each trial starts from the original cap.
    // Alternate layouts are independent plans: never append one to a failed split.
    public static List<List<Cut>> Alternatives(Region r, double size, double minSize, double maxAR,
                                               bool holes, bool outside, string manual, Action<string> log)
    {
        var result = new List<List<Cut>>();
        foreach (var trial in Trials(r, size, minSize, maxAR, holes, outside, manual, log))
            result.Add(trial.cuts);
        return result;
    }
    internal static List<Region> Predict(Region r, double size, double minSize, double maxAR,
                                          bool holes, bool outside, string manual, Action<string> log)
    {
        return Trials(r, size, minSize, maxAR, holes, outside, manual, log)[0].cells;
    }
    static List<Trial> Trials(Region r, double size, double minSize, double maxAR, bool holes,
                               bool outside, string manual, Action<string> log)
    {
        if (r == null || r.Count == 0 || r.Area <= 0 || !(size >= minSize && minSize > 0 && maxAR >= 1))
            throw new ArgumentException("분할 경계 또는 메시 크기 오류");
        if (log == null) log = delegate {};
        var plans = new List<Trial>();
        var unique = new Dictionary<string, bool>();
        for (int mode = 0; mode < 3; ++mode)
        {
            var trial = new Trial(r, size, minSize, maxAR, mode);
            string error = trial.Run(holes, outside, manual);
            if (error != null)
            {
                log("SKIP plan " + (mode + 1) + " / " + error);
                continue;
            }
            string key = String.Join(";", trial.cuts.Select(c => c.ToString()).ToArray());
            if (unique.ContainsKey(key)) continue;
            unique.Add(key, true);
            log("Split plan " + (mode + 1) + " / cuts=" + trial.cuts.Count + " / regions=" +
                trial.cells.Count + " / non-mapped=" + trial.unmapped + " / score=" + trial.score);
            plans.Add(trial);
        }
        if (plans.Count == 0)
            throw new InvalidOperationException(r.id + " 안전한 분할 경로 없음. nx.log의 SKIP과 수동 분할선을 확인하세요.");
        return plans.OrderBy(t => t.score).ToList();
    }

    const double Eps = 1e-5;
    // Oriented edge graph for a half-plane. The material is on the left of each edge.
    // Unlike clipping a single polygon, this handles holes and disconnected pieces.
    class Graph
    {
        Dictionary<string, P> next = new Dictionary<string, P>();
        List<P> starts = new List<P>();
        public bool Link(P a, P b)
        {
            if ((a - b).Len < Eps || next.ContainsKey(a.Key)) return false;
            starts.Add(a);
            next.Add(a.Key, b);
            return true;
        }
        public bool Regions(List<Region> into, Region original)
        {
            var outer = new List<Region>();
            var holes = new List<Ring>();
            foreach (P start in starts)
            {
                if (!next.ContainsKey(start.Key)) continue;
                P current = start;
                Ring ring = new Ring { linearOnly = original.All(loop => loop.linearOnly) };
                do
                {
                    P end;
                    if (!next.TryGetValue(current.Key, out end)) return false;
                    next.Remove(current.Key);
                    ring.Add(current);
                    current = end;
                }
                while (current.Key != start.Key);
                if (ring.Count < 3 || ring.Area < Eps) return false;
                ring = ring.Clean();
                if (ring.Signed > 0) outer.Add(new Region { ring });
                else
                {
                    // Untouched openings keep their NX edge provenance even in a
                    // mixed panel with both planar polygons and sampled curves.
                    Ring source = original.Skip(1).FirstOrDefault(h => h[0].Key == start.Key && h.Count == ring.Count);
                    if (source != null)
                    {
                        ring.linearOnly = source.linearOnly;
                        ring.walls = source.walls;
                    }
                    holes.Add(ring);
                }
            }
            foreach (Ring hole in holes)
            {
                Region parent = outer.FirstOrDefault(z => z[0].Inside(hole[0]));
                if (parent == null) return false;
                parent.Add(hole);
            }
            into.AddRange(outer);
            return outer.Count > 0;
        }
    }
    static int Sign(double s) { return s > Eps ? 1 : s < -Eps ? -1 : 0; }
    // 0 = unchanged, -1 = ambiguous tangent or invalid topology, +1 = solid split.
    static int Slice(Region cell, Cut c, List<Region> parts, out int bridges)
    {
        bridges = 0;
        Ring outer = cell[0];
        if (outer.Max(q => c.Side(q)) <= Eps || outer.Min(q => c.Side(q)) >= -Eps) return 0;
        var hits = new List<P>();
        Graph pos = new Graph(), neg = new Graph();
        foreach (var loop in cell)
            for (int i = 0; i < loop.Count; ++i)
            {
                P a = loop[i], b = loop.At(i + 1);
                double sa = c.Side(a), sb = c.Side(b);
                int x = Sign(sa), y = Sign(sb);
                if (x == 0) hits.Add(a);
                if (x * y < 0)
                {
                    P meet = a + (b - a) * (sa / (sa - sb));
                    hits.Add(meet);
                    if (!(x > 0 ? pos : neg).Link(a, meet) || !(y > 0 ? pos : neg).Link(meet, b))
                        return -1;
                }
                else
                {
                    int side = x + y;
                    if (side == 0) side = Sign((b - a).Dot(c.d));
                    if (!(side > 0 ? pos : neg).Link(a, b)) return -1;
                }
            }
        hits.Sort((a, b) => a.Dot(c.d).CompareTo(b.Dot(c.d)));
        for (int i = 1; i < hits.Count; ++i)
        {
            P a = hits[i-1], b = hits[i], mid = (a + b) / 2;
            if (!cell.ContainsPoint(mid) || cell.Any(loop => loop.Distance(mid) < Eps)) continue;
            if (!pos.Link(a, b) || !neg.Link(b, a)) return -1;
            ++bridges;
        }
        if (bridges == 0 || !pos.Regions(parts, cell) || !neg.Regions(parts, cell)) return -1;
        return 1;
    }
    static bool Crossing(P a, P b, P c, P d)
    {
        P u = b - a, v = d - c;
        double den = u.Det(v);
        if (Math.Abs(den) < 1e-10) return false;
        double s = (c - a).Det(v) / den, t = (c - a).Det(u) / den;
        return s > Eps && s < 1 - Eps && t >= -Eps && t <= 1 + Eps;
    }

    class Trial
    {
        public List<Cut> cuts = new List<Cut>();
        public List<Region> cells;
        readonly List<Ring> openings;
        readonly double size, gap, ar, minimum, originalArea;
        readonly int mode;
        public double score;
        public int unmapped;
        public Trial(Region r, double size, double minSize, double maxAR, int mode)
        {
            this.size = size;
            this.mode = mode;
            ar = maxAR;
            minimum = minSize;
            gap = Math.Max(minimum, size * .12);
            var copy = new Region(r.id, r.Select(h => h.Clean()));
            openings = copy.Skip(1).ToList();
            originalArea = copy.Area;
            cells = new List<Region> { copy };
        }
        // Estimate in-plane seed lengths, conditioning and clearance, not the aspect
        // ratio of the entire region. Long rectangular panels need not be rejected.
        double Quality(Region cell)
        {
            Ring ring = cell[0];
            double perimeter = 0, penalty = 0;
            for (int i = 0; i < ring.Count; ++i)
                perimeter += (ring[i] - ring.At(i+1)).Len;
            if (cell.Area < gap * gap || 2 * cell.Area < perimeter * gap * .45)
                return double.PositiveInfinity;
            var corners = Corners(ring);
            for (int i = 0; i < corners.Count; ++i)
            {
                int k = corners[i], n = corners[(i+1)%corners.Count];
                P a = ring[k] - ring.At(k-1), b = ring.At(k+1) - ring[k];
                double sine = Math.Abs(a.Unit.Det(b.Unit));
                if (a.Dot(b) < 0 && sine < 1 / ar) return double.PositiveInfinity;
                double length = 0;
                for (int j = k; j != n; j = (j+1)%ring.Count)
                    length += (ring[j] - ring.At(j+1)).Len;
                if (length < gap) return double.PositiveInfinity;
                double seed = length / Math.Max(1, Math.Ceiling(length / size - 1e-8));
                double ratio = Math.Min(size, Math.Sqrt(cell.Area)) / Math.Max(Eps, seed);
                if (seed < minimum || ratio > ar + 1e-6) return double.PositiveInfinity;
                penalty += .01 * ratio + .04 * (1 - sine);
            }
            return penalty;
        }
        static bool Mappable(Region cell)
        {
            if (cell.Count != 1) return false;
            var k = Corners(cell[0]);
            if (k.Count != 4) return false;
            Ring ring = cell[0];
            foreach (int j in k)
                if ((ring[j] - ring.At(j-1)).Det(ring.At(j+1) - ring[j]) <= Eps) return false;
            return true;
        }
        bool Good(Region old, List<Region> next)
        {
            return next.Count > 1 && Math.Abs(next.Sum(z => z.Area) - old.Area) <= Math.Max(Eps, old.Area * 1e-7)
                   && next.All(z => !double.IsInfinity(Quality(z)));
        }
        // Limit a plane to the current host when it is isolated by an earlier cut.
        // No unrelated body is allowed inside the finite sheet's span.
        static Cut Bounded(Cut c, Ring host)
        {
            var contacts = new List<P>();
            for (int i = 0; i < host.Count; ++i)
            {
                P a = host[i], b = host.At(i+1);
                double sa = c.Side(a), sb = c.Side(b);
                if (Sign(sa) == 0) contacts.Add(a);
                if (Sign(sa) * Sign(sb) < 0) contacts.Add(a + (b-a) * (sa / (sa-sb)));
            }
            if (contacts.Count < 2) return null;
            contacts.Sort((a, b) => a.Dot(c.d).CompareTo(b.Dot(c.d)));
            return Sheet(c.why, contacts[0], contacts[contacts.Count-1]);
        }
        static bool Covers(Cut c, Ring outer)
        {
            if (c.path == null) return true;
            Cut span = Bounded(c, outer);
            if (span == null) return false;
            P a = c.path[0], b = c.path[1], u = (b - a).Unit;
            double s = (span.path[0] - a).Dot(u), t = (span.path[1] - a).Dot(u);
            return Math.Min(s,t) >= -Eps && Math.Max(s,t) <= (b - a).Len + Eps;
        }
        bool Apply(Cut c, bool crossHoles)
        {
            if (c == null) return false;
            var next = new List<Region>();
            int count = 0;
            foreach (Region cell in cells)
            {
                if (c.path != null && !Covers(c, cell[0]))
                {
                    P a = c.path[0], b = c.path[1];
                    if (cell.ContainsPoint((a+b)/2) &&
                        cell[0].Distance((a+b)/2) > Eps) return false;
                    for (int j = 0; j < cell[0].Count; ++j)
                        if (Crossing(a,b,cell[0][j],cell[0].At(j+1))) return false;
                    next.Add(cell);
                    continue;
                }
                if (!crossHoles && cell.Skip(1).Any(r => r.Min(q => c.Side(q)) < -Eps && r.Max(q => c.Side(q)) > Eps))
                    return false;
                var parts = new List<Region>();
                int bridges;
                int state = Slice(cell, c, parts, out bridges);
                if (state < 0 || state > 0 && !Good(cell, parts)) return false;
                if (state == 0) next.Add(cell);
                else
                {
                    next.AddRange(parts);
                    count += bridges;
                }
            }
            if (count == 0) return false;
            score += .04 * count;
            cuts.Add(c);
            cells = next;
            return true;
        }
        static P Major(Ring a)
        {
            P v = new P();
            for (int i = 0; i < a.Count; ++i)
                if ((a[i]-a.At(i+1)).Len > v.Len) v = a[i]-a.At(i+1);
            return v.Unit.Canon;
        }
        static P Left(P x) { return new P(-x.y, x.x); }
        // A gap must clear the projected EXTENTS of the openings, not just their
        // centroids. Prefer broad gaps that leave balanced groups on both sides.
        void Separate()
        {
            var todo = new Queue<Region>(cells);
            while (todo.Count > 0)
            {
                var host = todo.Dequeue();
                if (host.Count < 3) continue;
                P u = Major(host[0]);
                var axes = new List<P> {u, Left(u)};
                foreach (var h in host.Skip(1))
                {
                    P v = Major(h);
                    if (h.Shape == "Circle" || axes.Any(a => Math.Abs(a.Dot(v)) > .9999)) continue;
                    axes.Add(v);
                    axes.Add(Left(v));
                }
                var candidates = new List<Cut>();
                Action<P> search = axis =>
                {
                    var ordered = host.Skip(1).OrderBy(h => h.Min(p => p.Dot(axis))).ToList();
                    double hi = double.NegativeInfinity;
                    for (int i = 1; i < ordered.Count; ++i)
                    {
                        hi = Math.Max(hi, ordered[i-1].Max(p => p.Dot(axis)));
                        double lo = ordered[i].Min(p => p.Dot(axis));
                        if (lo-hi < 2 * gap) continue;
                        double t = mode == 1 ? .42 : .5;
                        Cut plane = Plane(axis * (lo*t + hi*(1-t)), Left(axis), "opening gap");
                        plane.rank = (lo - hi) * Math.Min(i, ordered.Count-i) / ordered.Count;
                        candidates.Add(plane);
                    }
                };
                foreach (P axis in axes) search(axis);
                // Diagonally adjacent holes may overlap in both principal
                // projections. Also test the directions between nearest centres.
                if (candidates.Count == 0)
                    foreach (var h in host.Skip(1))
                    {
                        P center = h.Center;
                        var adjacent = host.Skip(1).Where(k => k != h).OrderBy(k => (k.Center-center).Len);
                        foreach (var other in adjacent.Take(3))
                        {
                            P delta = other.Center - center;
                            if (delta.Len < Eps || axes.Any(v => Math.Abs(v.Dot(delta.Unit)) > .99999)) continue;
                            axes.Add(delta.Unit);
                            search(delta.Unit);
                        }
                    }
                foreach (var c in candidates.OrderByDescending(c => c.rank))
                {
                    int old = cells.Count;
                    if (!Apply(old == 1 ? c : Bounded(c,host[0]), false)) continue;
                    foreach (var child in cells)
                        if (child.Count > 2 && child.Count < host.Count &&
                            host.ContainsPoint(child[0][0] * .999 + child[0].Center * .001))
                            todo.Enqueue(child);
                    break;
                }
            }
        }
        Cut Tool(Cut c, Ring host, bool bounded) { return bounded ? Bounded(c, host) : c; }
        bool Grid(Ring h, Ring host, bool bounded)
        {
            P center;
            double radius;
            if (!h.TryCircle(out center,out radius)) return false;
            double width = radius + Math.Max(radius * (mode == 1 ? .25 : .55), size * (mode == 1 ? .60 : 1.1));
            double reach = host.Distance(center);
            P u = Major(host);
            if (reach < Math.Sqrt(2) * width + gap)
                for (int i = 0; i < host.Count; ++i)
                    if (center.Dist(host[i],host.At(i+1)) < reach + Eps)
                    {
                        u = (host.At(i+1)-host[i]).Unit.Canon;
                        break;
                    }
            if (mode == 2) u = (u + Left(u) * .25).Unit;
            P v = Left(u);
            // Keep the frame fitted to an off-centre hole; verify corners on
            // the actual panel contour instead of its bounding rectangle.
            for (int attempt = 0; attempt < 5; ++attempt)
            {
                double half = Math.Min(width, reach - gap);
                if (half - radius < gap) break;
                P a = center - (u+v)*half, b = center + (u-v)*half;
                P c = center + (u+v)*half, d = center + (v-u)*half;
                if (host.Inside(a) && host.Inside(b) && host.Inside(c) && host.Inside(d))
                {
                    var saved = cells;
                    int mark = cuts.Count;
                    double oldScore = score;
                    if (Apply(Tool(Plane(a,u,"O-grid frame"),host,bounded),false) &&
                        Apply(Tool(Plane(c,u,"O-grid frame"),host,bounded),false) &&
                        Apply(Tool(Plane(a,v,"O-grid frame"),host,bounded),false) &&
                        Apply(Tool(Plane(c,v,"O-grid frame"),host,bounded),false) &&
                        Apply(Sheet("O-grid sectors", a,c),true) &&
                        Apply(Sheet("O-grid sectors", b,d),true)) return true;
                    cells = saved;
                    score = oldScore;
                    cuts.RemoveRange(mark, cuts.Count-mark);
                }
                width = radius + (half-radius)*.7;
            }
            // Very tight opening: try four sectors across the original
            // quadrilateral without leaving a thin strip around the frame.
            if (host.Count != 4) return false;
            for (int i = 0; i < 2; ++i)
                if (center.Dist(host[i],host[i+2]) > radius * .4) return false;
            var prior = cells;
            int checkpoint = cuts.Count;
            double penalty = score;
            if (Apply(Sheet("O-grid direct", host[0],host[2]), true) &&
                Apply(Sheet("O-grid direct", host[1],host[3]), true)) return true;
            cells = prior;
            score = penalty;
            cuts.RemoveRange(checkpoint, cuts.Count - checkpoint);
            return false;
        }
        // Radius corners would leave four very small wedges if we extended
        // the tangent walls. Cut through the ends of the straight sections
        // instead. Opposite walls must agree on both stations.
        bool CornerPlanes(Ring h)
        {
            if (h.linearOnly || h.walls == null || h.walls.Count != 4) return false;
            var planes = new List<Cut>();
            foreach (Wall wall in h.walls)
            {
                if ((wall.b-wall.a).Len < gap) return false;
                foreach (P endpoint in new[] {wall.a,wall.b})
                {
                    Cut c = Plane(endpoint,Left(wall.along),"corner Face " + wall.face);
                    if (h.Min(q => c.Side(q)) > -gap || h.Max(q => c.Side(q)) < gap) return false;
                    if (!planes.Any(t => Math.Abs(t.d.Det(c.d)) < 1e-6 && Math.Abs(t.Side(c.p)) < Eps))
                        planes.Add(c);
                }
            }
            if (planes.Count != 4) return false;
            var saved = cells;
            int mark = cuts.Count;
            double prior = score;
            foreach (Cut c in planes)
            {
                if (Interferes(c,h) || !Apply(c,true))
                {
                    cells = saved;
                    score = prior;
                    cuts.RemoveRange(mark,cuts.Count-mark);
                    return false;
                }
            }
            return true;
        }
        bool Interferes(Cut c, Ring h, bool allowWindows = false)
        {
            // Previously opened loops have left the current cells. Continue
            // protecting them when extending a different wall across the part.
            return openings.Any(o => o.Distance(h[0]) > Eps && !(allowWindows && o.Shape == "Rectangle") &&
                o.Min(q => c.Side(q)) < -Eps && o.Max(q => c.Side(q)) > Eps);
        }
        bool Opening(Ring h, Ring host, bool bounded, bool opened)
        {
            bool circle = h.Shape == "Circle";
            if (circle && Grid(h,host,bounded)) return true;
            if (!circle && CornerPlanes(h)) return true;
            int start = cuts.Count;
            var edges = new List<Cut>();
            Action<P,P,double,string> add = (point,axis,length,label) =>
            {
                if (length < gap || circle) return;
                var c = Plane(point,axis,label);
                if (edges.Any(t => Math.Abs(t.d.Det(c.d)) < 1e-5 && Math.Abs(t.Side(c.p)) < gap)) return;
                c.rank = mode == 1 ? -length : mode == 2 ? Math.Abs(c.d.Dot(Major(host))) : length;
                edges.Add(c);
            };
            if (h.walls != null)
                foreach (Wall wall in h.walls)
                    add(wall.a,wall.along,(wall.b-wall.a).Len,"wall Face " + wall.face);
            // A sampled curved edge is not an NX planar wall. Use true straight
            // edges for imported polygons, and retain the geometric fixture path.
            if (h.walls == null || h.linearOnly)
                for (int i = 0; i < h.Count; ++i)
                {
                    P e = h.At(i+1) - h[i];
                    add(h[i],e,e.Len,"opening");
                }
            // A plane may cross a staggered rectangular window if the
            // simulated cells on both sides pass all quality checks. Preserve
            // other aperture layouts, especially circular O-grid sectors.
            bool windows = h.Shape == "Rectangle";
            foreach (var c in edges.OrderByDescending(c => c.rank))
            {
                if (h.Min(q => c.Side(q)) < -Eps && h.Max(q => c.Side(q)) > Eps) continue;
                // Wall extensions are planes across the entire panel, even if
                // a gap cutter previously separated the aperture from its peers.
                if (!Interferes(c,h,windows) && Apply(c,windows) && edges.Count > 4 && cuts.Count - start >= 2)
                    break;
            }
            if (opened || cuts.Count > start) return true;
            // No usable straight support. A chord through the void is permitted
            // only when the same host has no neighbouring uncut openings.
            if (cells.Any(z => z.Count > 2 && z[0].Inside(h[0]))) return false;
            P dir = Major(host);
            if (mode == 1) dir = Left(dir);
            if (mode == 2) dir = (dir + Left(dir)).Unit;
            return Apply(Tool(Plane(h.Center,dir,"opening chord"),host,bounded), true);
        }
        // For an isolated triangle, cut one bent connected sheet first. Its
        // junction is then on an existing wall for the second straight sheet.
        bool Triangle(Region z)
        {
            var r = z[0];
            P a = r[mode], b = r.At(mode+1), c = r.At(mode+2);
            P u = (a+b)/2, v = (b+c)/2, w = (c+a)/2;
            P m = r.Center;
            if (mode == 1)
            {
                double x = (b-c).Len, y = (a-c).Len, t = (a-b).Len;
                m = (a*x + b*y + c*t) / (x+y+t);
            }
            var pieces = new List<Region> {
                new Region { new Ring { a,u,m,w } },
                new Region { new Ring { b,v,m,u } },
                new Region { new Ring { c,w,m,v } }
            };
            if (!Good(z,pieces) || !pieces.All(t => Mappable(t))) return false;
            cuts.Add(Sheet("triangle junction",u,m,v));
            cuts.Add(Sheet("triangle spoke",w,m));
            cells.Remove(z);
            cells.AddRange(pieces);
            return true;
        }
        // Visible chords, including midpoint endpoints for odd polygons.
        // The two walks along the input ring retain its exact outer edges.
        bool Divide(Region z)
        {
            Ring r = z[0];
            int n = r.Count;
            if (z.Count != 1 || Mappable(z) || LogicalSides(r) != n) return false;
            if (n == 3) return Triangle(z);
            double best = double.PositiveInfinity;
            List<Region> chosen = null;
            Cut tool = null;
            for (int i = 0; i < n; ++i)
            {
                int start = (i + mode) % n;
                P a = r[start], prev = r.At(start-1), next = r.At(start+1);
                bool reflex = (a-prev).Det(next-a) < -Eps;
                Action<int, P, string> consider = (j, b, reason) =>
                {
                    if ((a-b).Len < gap || !r.Inside((a+b)/2)) return;
                    for (int k = 0; k < n; ++k)
                        if (Crossing(a,b,r[k],r.At(k+1))) return;
                    Ring left = new Ring { linearOnly = r.linearOnly }, right = new Ring { linearOnly = r.linearOnly };
                    for (int k = 0; k <= j; ++k) left.Add(r.At(start+k));
                    if ((left[left.Count-1]-b).Len > Eps) left.Add(b);
                    right.Add(b);
                    for (int k = j+1; k <= n; ++k) right.Add(r.At(start+k));
                    if (left.Count < 3 || right.Count < 3 || left.Signed < Eps || right.Signed < Eps) return;
                    var trial = new List<Region> { new Region { left.Clean() }, new Region { right.Clean() } };
                    if (trial.Any(t => t[0].Count >= n) || !Good(z,trial)) return;
                    double cost = trial.Sum(t => Quality(t) + (Mappable(t) ? 0 : t[0].Count == 3 ? 6 : 3)) +
                                  (a-b).Len / Math.Sqrt(z.Area) * .1;
                    if (reason == "notch") cost -= .35;
                    if (cost >= best) return;
                    best = cost;
                    chosen = trial;
                    tool = Sheet(reason,a,b);
                };
                if (reflex)
                {
                    foreach (P ray in new[] { a-prev, a-next })
                        for (int j = 1; j < n-1; ++j)
                        {
                            P q = r.At(start+j), edge = r.At(start+j+1)-q;
                            double det = ray.Det(edge);
                            if (Math.Abs(det) < 1e-10) continue;
                            double u = (q-a).Det(ray)/det;
                            if (u < -Eps || u >= 1 - Eps || (q-a).Det(edge)/det <= Eps) continue;
                            consider(j, q + edge*Math.Max(0,u), "notch");
                        }
                }
                if (n > 4) consider(3,r.At(start+3),"polygon diagonal");
                if (n % 2 == 1) consider(2,(r.At(start+2)+r.At(start+3))/2,"polygon midpoint");
                if (reflex || n == 4 || chosen == null) consider(2,r.At(start+2),"polygon ear");
            }
            if (chosen == null) return false;
            cells.Remove(z);
            cells.AddRange(chosen);
            cuts.Add(tool);
            return true;
        }
        public string Run(bool holes, bool outside, string manual)
        {
            foreach (string token in (manual ?? "").Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries))
            {
                var parts = token.Trim().Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries);
                if (parts.Length != 2) throw new Exception("Split 예시: 0,100 1,0");
                var c = Plane(P.Parse(parts[0]).Flat,P.Parse(parts[1]).Flat,"manual");
                if (cuts.Any(t => Math.Abs(t.d.Det(c.d)) < 1e-6 && Math.Abs(t.Side(c.p)) < Eps)) continue;
                if (!Apply(c,true)) return "수동선이 유효한 영역을 만들지 못함 " + c;
            }
            if (holes)
            {
                if (mode != 2) Separate();
                var sources = new List<Region>(cells);
                foreach (Region host in sources)
                    foreach (var h in host.Skip(1).OrderByDescending(a => a.Area))
                    {
                        bool opened = !cells.Any(z => z.Skip(1).Any(loop => loop.Distance(h[0]) < Eps));
                        // Aligned windows can share one wall plane. The second
                        // still has independent perpendicular walls to extend.
                        if (opened && !(h.linearOnly || h.Shape == "Rectangle")) continue;
                        if (!Opening(h,host[0],sources.Count > 1,opened))
                            return "개구부 간섭 또는 최소 크기 " + h.Shape + " @ " + h.Center;
                    }
                if (cells.Any(z => z.Count > 1)) return "분할되지 않은 내부 개구부";
            }
            if (outside || holes && cuts.Count > 0)
            {
                var todo = new Queue<Region>(cells);
                while (todo.Count > 0)
                {
                    Region current = todo.Dequeue();
                    int n = cells.Count;
                    if (!Divide(current)) continue;
                    for (int i = n-1; i < cells.Count; ++i) todo.Enqueue(cells[i]);
                }
            }
            if (outside && cuts.Count == 0 && cells[0].Count == 1 && !Mappable(cells[0]))
                return "외곽 분할 후보 없음";
            if (Math.Abs(cells.Sum(z => z.Area)-originalArea) > Math.Max(Eps,originalArea * 1e-7))
                return "예상 분할 면적 불일치";
            foreach (var zone in cells)
            {
                if (!Mappable(zone)) ++unmapped;
                if (cuts.Count > 0) score += Quality(zone);
            }
            score += cuts.Count + 100 * unmapped;
            return double.IsInfinity(score) ? "분할 품질 기준 미달" : null;
        }
    }
    double rank;
}
}
namespace PanelCore
{
public class Rules
{
    public static string Role(string a)
    {
        a = a.ToUpperInvariant();
        string[] list = { "INSERT",   "BOLT",   "WASHER", "BRACKET", "HARDWARE", "HEAT PIPE", "HEATPIPE",
                          "REINFORC", "인서트", "볼트",   "와셔",    "브래킷",   "보강" };
        // A panel test name can describe the bore it contains. Do not skip
        // that entire part during post-save validation. Retain hardware rules
        // for actual bolt names and all other accessory classifications.
        foreach (string k in list)
        {
            int pos = a.IndexOf(k, StringComparison.Ordinal);
            if (pos < 0) continue;
            if (k == "BOLT" || k == "볼트")
            {
                string prefix = a.Substring(0,pos);
                string suffix = a.Substring(pos + k.Length).TrimStart(' ', '_', '-');
                if (prefix.Contains("PANEL") || prefix.Contains("패널") ||
                    suffix.StartsWith("HOLE") || suffix.StartsWith("홀")) continue;
            }
            return k;
        }
        if (a.Contains("CORE"))
            return "Core";
        if (a.Contains("UPPER"))
            return "Upper";
        if (a.Contains("LOWER"))
            return "Lower";
        return "Panel";
    }
    public static bool PanelBody(string a)
    {
        return Array.IndexOf(new[] { "Panel", "Core", "Upper", "Lower" }, Role(a)) >= 0;
    }
    public static bool Layers(double[][] bands, out double up, out double down)
    {
        up = down = 0;
        var b = bands.OrderBy(t => t[0]).ToArray();
        if (b.Length != 3 || Math.Abs(b[0][1] - b[1][0]) > .001 || Math.Abs(b[1][1] - b[2][0]) > .001)
            return false;
        if (b.Any(t => t[1] <= t[0] || Math.Abs(t[2] / b[0][2] - 1) > .002))
            return false;
        up = b[2][1] - b[2][0];
        down = b[0][1] - b[0][0];
        return b[1][1] - b[1][0] > Math.Max(up, down);
    }
}
}
