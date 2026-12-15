using System;
using System.IO;
using System.Collections.Generic;
using System.Linq;
using System.Globalization;
using System.Text;

namespace PanelCore
{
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
        double[] a = s.Split(',').Select(t => double.Parse(t, CultureInfo.InvariantCulture)).ToArray();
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
public class Ring : List<P>
{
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
        Ring r = new Ring(this);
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
    public string Shape
    {
        get {
            P c = Center;
            double r = (c - this[0]).Len;
            if (Count >= 8 && this.All(p => Math.Abs((p - c).Len - r) < Math.Max(.002, r * .0005)))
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
        return new Ring { p - u - v, p + u - v, p + u + v, p - u + v };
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
                    w.WriteLine(a);
            }
        }
    }
    public static Design Read(string path)
    {
        string[] lines = File.ReadAllLines(path), v = lines[0].Split(' ');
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
                g.zones.Last().Add(new Ring(s.Split(' ').Select(P.Parse)));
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
        foreach (Patch a in faces.OrderByDescending(t => t.area))
        {
            P n = a.n.Unit.Canon;
            var pool = faces.Where(b => Math.Abs(n.Dot(b.n)) > .999999).ToList();
            var planes = pool.GroupBy(b => Math.Round(n.Dot(b.p), 4))
                             .Select(g => new { z = g.First().p.Dot(n), s = g.Sum(t => t.area),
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
                    double overlap = 1;
                    foreach (P w in new P[] { u, v })
                    {
                        double a1 = lo.pts.Min(t => w.Dot(t)), a2 = lo.pts.Max(t => w.Dot(t)),
                               b1 = hi.pts.Min(t => w.Dot(t)), b2 = hi.pts.Max(t => w.Dot(t));
                        overlap *= Math.Max(0, Math.Min(a2, b2) - Math.Max(a1, b1)) /
                                   Math.Max(.00001, Math.Max(a2, b2) - Math.Min(a1, b1));
                    }
                    double m = Math.Min(lo.s, hi.s), adj = lo.sides.Keys.Any(id => hi.sides.ContainsKey(id)) ? 1.15 : 1;
                    double score = m * overlap * adj * Math.Sqrt(m / Math.Max(lo.s, hi.s)) / (1 + h / Math.Sqrt(m));
                    if (score > best)
                    {
                        best = score;
                        P z = reverse ? n * (-1) : n, y = z.Cross(u);
                        f = new Frame { x = u, y = y, z = z, h = h,
                                        o = n * (reverse ? hi.z : lo.z) + u * lo.pts.Min(t => t.Dot(u)) +
                                            y * lo.pts.Min(t => t.Dot(y)) };
                    }
                }
            if (f != null && a.area < best * .05)
                break;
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
    public double Side(P q)
    {
        return d.Det(q - p);
    }
    public override string ToString()
    {
        return p + " " + d + " " + why;
    }
    public static List<Cut> Plan(Region r, double size, bool holes, bool outside, string manual, Action<string> log)
    {
        List<Cut> list = new List<Cut>();
        Action<P, P, string> add = (p, d, why) =>
        {
            d = d.Unit.Canon;
            Cut c = new Cut { p = p, d = d, why = why };
            if (list.Any(e => Math.Abs(e.d.Det(d)) < .0001 && Math.Abs(e.Side(p)) < Math.Max(.001, size * .35)))
                return;
            if (r[0].Max(q => c.Side(q)) < .001 || r[0].Min(q => c.Side(q)) > -.001)
                return;
            double gap = Math.Max(.01, size * .22);
            if (why != "manual" && (r.Any(a => a.Any(q => Math.Abs(c.Side(q)) > .001 && Math.Abs(c.Side(q)) < gap)) ||
                                    list.Any(t => Math.Abs(t.d.Det(c.d)) > .001 && Math.Abs(t.d.Det(c.d)) < .15)))
            {
                log("SKIP sliver " + c);
                return;
            }
            if (why != "manual" && r.Count > 2 &&
                r.Skip(1).Any(a => a.Min(q => c.Side(q)) < -.001 && a.Max(q => c.Side(q)) > .001))
            {
                log("SKIP adjacent opening " + c);
                return;
            }
            list.Add(c);
        };
        if (manual != null)
            foreach (string s in manual.Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries))
            {
                string[] parts = s.Trim().Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries);
                if (parts.Length != 2)
                    throw new Exception("Split 예시: 0,100 1,0");
                add(P.Parse(parts[0]).Flat, P.Parse(parts[1]).Flat, "manual");
            }
        if (holes)
            foreach (Ring h in r.Skip(1).OrderByDescending(t => t.Area))
            {
                if (h.Shape == "Circle")
                {
                    P c = h.Center;
                    double a = (c - h[0]).Len;
                    foreach (P d in new[] { new P(1, 0), new P(0, 1) })
                        foreach (int k in new[] { -1, 1 })
                            add(c + new P(-d.y, d.x) * (k * (a + Math.Max(size, a * .3))), d, "ring");
                }
                else
                    foreach (int j in Enumerable.Range(0, h.Count)
                                 .OrderByDescending(i => (h[i] - h.At(i + 1)).Len)
                                 .Take(h.Count == 4 ? 4 : 6))
                        if ((h[j] - h.At(j + 1)).Len > size * .35)
                            add(h[j], h.At(j + 1) - h[j], "opening");
            }
        if (outside)
        {
            Ring a = r[0];
            for (int i = 0; i < a.Count; i++)
                if ((a[i] - a.At(i - 1)).Det(a.At(i + 1) - a[i]) < -.001)
                {
                    add(a[i], a[i] - a.At(i - 1), "notch");
                    add(a[i], a.At(i + 1) - a[i], "notch");
                }
            if (a.Count == 3)
                add((a[0] + a[1]) / 2, a[2] - (a[0] + a[1]) / 2, "triangle");
            else if (a.Count > 4 && list.Count == 0)
                add(a.Center, new P(1, 0), "polygon");
        }
        return list;
    }
}
}
namespace PanelCore
{
public class Rules
{
    public static bool Protected(string name)
    {
        string v = (name ?? "").ToUpperInvariant();
        return new[] { "PROTECT", "KEEP",  "THERM", "MOUNT", "HEAT",   "PIPE", "EQUIP",
                       "RIBBON",  "REINF", "COUPL", "장착",  "열전달", "보강", "유지" }
            .Any(q => v.Contains(q));
    }
    public static bool Step(string name, bool chosen, bool keep, double diff, double max)
    {
        string v = (name ?? "").ToUpperInvariant();
        return diff > .0001 && diff <= max + .0001 && !keep && !Protected(v) &&
               (chosen || v.Contains("ASSEMBLY_STEP") || v.Contains("조립단차"));
    }
    public static bool Bolt(string name, bool chosen, bool keep, double diam, double max, bool through)
    {
        string v = (name ?? "").ToUpperInvariant();
        return !keep && !Protected(v) && through && diam <= max + .0001 &&
               (chosen || v.Contains("BOLT") || v.Contains("FASTENER") || v.Contains("체결"));
    }
    public static string Role(string a)
    {
        a = a.ToUpperInvariant();
        string[] list = { "INSERT",   "BOLT",   "WASHER", "BRACKET", "HARDWARE", "HEAT PIPE", "HEATPIPE",
                          "REINFORC", "인서트", "볼트",   "와셔",    "브래킷",   "보강" };
        foreach (string k in list)
            if (a.Contains(k))
                return k;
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
