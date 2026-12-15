using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
namespace PanelCore
{
public class Net
{
    public Design g;
    public Settings s;
    public List<P> pts = new List<P>();
    public List<int[]> quads = new List<int[]>();
    public List<int> owner = new List<int>();
    Dictionary<string, int> ids = new Dictionary<string, int>();
    public List<P> sites = new List<P>();
    public int zone;
    public double min = 1e100, maxAR, maxHex, minJac = 1, skew, area;
    public int shared;
    public double[] nodalArea;
    public int Add(P p)
    {
        int i;
        if (!ids.TryGetValue(p.Key, out i))
        {
            ids[p.Key] = i = pts.Count;
            pts.Add(p);
            if (i > 500000)
                throw new Exception("기준면 노드 50만 개 초과. 목표 크기를 키우십시오.");
        }
        return i;
    }
    public void Q(P a, P b, P c, P d)
    {
        quads.Add(new[] { Add(a), Add(b), Add(c), Add(d) });
        owner.Add(zone);
    }
    public static string Edge(P p, P q)
    {
        return String.CompareOrdinal(p.Key, q.Key) < 0 ? p.Key + "|" + q.Key : q.Key + "|" + p.Key;
    }
    public double Goal(P p)
    {
        double v = s.Size;
        foreach (P t in sites)
            v = Math.Min(v, s.Mount + Math.Max(0, (t.Flat - p).Len - t.z) * (s.Growth - 1));
        foreach (Region r in g.zones)
            for (int i = 1; i < r.Count; i++)
                v = Math.Min(v, s.Local + r[i].Distance(p) * (s.Growth - 1));
        return v;
    }
    public bool Mapped()
    {
        if (g.zones.Any(
                r => r.Count != 1 || r[0].Count != 4 ||
                     Enumerable.Range(0, 4).Any(i => (r[0][i] - r[0].At(i - 1)).Det(r[0].At(i + 1) - r[0][i]) < 1e-7)))
            return false;
        var seeds = new Dictionary<string, int>();
        var groups = new List<string[]>();
        foreach (Region r in g.zones)
        {
            Ring a = r[0];
            string[] e = new string[4];
            groups.Add(e);
            for (int i = 0; i < 4; i++)
            {
                P u = a[i], v = a.At(i + 1);
                string k = e[i] = Edge(u, v);
                double size = sites.Count > 0 ? Math.Min(s.Mount, s.Size) : s.Size;
                if (g.zones.Count > 1)
                    size = Math.Min(size, s.Local);
                int n = Math.Max(1, (int)Math.Ceiling((u - v).Len / size - 1e-8));
                seeds[k] = n;
            }
        }
        bool more = true;
        while (more)
        {
            more = false;
            foreach (string[] e in groups)
                for (int i = 0; i < 2; i++)
                {
                    int n = seeds[e[i]], m = seeds[e[i + 2]];
                    if (n != m)
                    {
                        seeds[e[i]] = seeds[e[i + 2]] = Math.Max(n, m);
                        more = true;
                    }
                }
        }
        for (zone = 0; zone < groups.Count; zone++)
        {
            Ring a = g.zones[zone][0];
            int n = seeds[groups[zone][0]], m = seeds[groups[zone][1]];
            Func<int, int, P> at = (i, j) =>
            {
                double u = i / (double)n, v = j / (double)m;
                return (a[0] * (1 - u) + a[1] * u) * (1 - v) + (a[3] * (1 - u) + a[2] * u) * v;
            };
            for (int j = 0; j < m; j++)
                for (int i = 0; i < n; i++)
                    Q(at(i, j), at(i + 1, j), at(i + 1, j + 1), at(i, j + 1));
        }
        return true;
    }
    struct Tri
    {
        public int a, b, c;
        public P center;
        public double r2;
        public Tri(int ia, int ib, int ic, List<P> p)
        {
            a = ia;
            b = ib;
            c = ic;
            P u = p[b] - p[a], v = p[c] - p[a];
            double cross = u.Det(v);
            if (cross < 0)
            {
                b = ic;
                c = ib;
            }
            center = p[a] + new P(v.y * u.Dot(u) - u.y * v.Dot(v), u.x * v.Dot(v) - v.x * u.Dot(u)) / (2 * cross);
            P t = center - p[a];
            r2 = t.Dot(t);
        }
    }
    static long Pair(int a, int b)
    {
        return ((long)Math.Min(a, b) << 32) | (uint)Math.Max(a, b);
    }
    static List<Tri> DT(List<P> p)
    {
        double x = p.Min(t => t.x), y = p.Min(t => t.y), d = Math.Max(p.Max(t => t.x) - x, p.Max(t => t.y) - y) * 64;
        int l = p.Count;
        p.Add(new P(x - d, y - d));
        p.Add(new P(x + d, y - d));
        p.Add(new P(x, y + d));
        var active = new List<Tri> { new Tri(l, l + 1, l + 2, p) };
        var done = new List<Tri>();
        var front = new Dictionary<long, byte>();
        Action<int, int> edge = (i, j) =>
        {
            long k = Pair(i, j);
            if (!front.Remove(k))
                front.Add(k, 0);
        };
        foreach (int t in Enumerable.Range(0, l).OrderBy(k => p[k].x).ThenBy(k => p[k].y))
        {
            front.Clear();
            for (int k = active.Count - 1; k >= 0; k--)
            {
                Tri f = active[k];
                P v = p[t] - f.center;
                if (v.x > 0 && v.x * v.x > f.r2 + 1e-8)
                    done.Add(f);
                else if (v.Dot(v) <= f.r2 + 1e-9)
                {
                    edge(f.a, f.b);
                    edge(f.b, f.c);
                    edge(f.c, f.a);
                }
                else
                    continue;
                active[k] = active[active.Count - 1];
                active.RemoveAt(active.Count - 1);
            }
            foreach (long k in front.Keys)
            {
                int a = (int)(k >> 32), b = (int)k;
                if (Math.Abs((p[a] - p[t]).Det(p[b] - p[t])) > 1e-9)
                    active.Add(new Tri(a, b, t, p));
            }
        }
        done.AddRange(active);
        p.RemoveRange(l, 3);
        return done.Where(f => f.a < l && f.b < l && f.c < l).ToList();
    }
    void Pave(double scale)
    {
        var p = new List<P>();
        var lookup = new Dictionary<string, int>();
        Func<P, int> put = q =>
        {
            int i;
            if (!lookup.TryGetValue(q.Key, out i))
            {
                i = lookup[q.Key] = p.Count;
                p.Add(q);
            }
            return i;
        };
        var constraints = new Dictionary<long, byte>();
        var curves = g.zones.SelectMany(r => r).ToList();
        var corners = curves.SelectMany(a => a).ToList();
        foreach (Ring r in curves)
            for (int j = 0; j < r.Count; j++)
            {
                P a = r[j], b = r.At(j + 1), d = (b - a).Unit;
                var samples = corners.Where(v => v.Dist(a, b) < 1e-6).OrderBy(v => v.Dot(d)).ToList();
                for (int i = 1; i < samples.Count; i++)
                {
                    P u = samples[i - 1], v = samples[i];
                    if ((u - v).Len < 1e-6)
                        continue;
                    int n =
                        Math.Max(1, (int)Math.Ceiling((u - v).Len / (2 * scale * Math.Min(Goal(u), Goal(v))) - 1e-7));
                    int id = put(u);
                    for (int k = 1; k <= n; k++)
                    {
                        int next = put(u + (v - u) * (k / (double)n));
                        constraints[Pair(id, next)] = 0;
                        id = next;
                    }
                }
            }
        double x = corners.Min(q => q.x), y = corners.Min(q => q.y), w = corners.Max(q => q.x) - x,
               h = corners.Max(q => q.y) - y;
        if (w * h / (s.Size * s.Size) > 450000)
            throw new Exception("기준면 요소 수 제한. 목표 크기를 늘리십시오.");
        Action<P, double, int> fill = null;
        fill = (q, b, n) =>
        {
            if (p.Count > 120000 || n > 22)
                throw new Exception("비정형 영역 크기 또는 국부 시드 과다");
            if (q.x - b * .5 > x + w || q.y - b * .5 > y + h)
                return;
            double goal = Goal(q) * scale;
            if (b > goal * 2.45)
            {
                foreach (int i in new[] { -1, 1 })
                    foreach (int j in new[] { -1, 1 })
                        fill(q + new P(i, j) * (b * .25), b / 2, n + 1);
                return;
            }
            if (!g.zones.Any(r => r.ContainsPoint(q)) || curves.Min(r => r.Distance(q)) < b * .57)
                return;
            put(q);
        };
        double wide = Math.Max(w, h);
        fill(new P(x + wide / 2, y + wide / 2), wide, 0);
        List<Tri> tris = null;
        for (int it = 0; it < 12; it++)
        {
            tris = DT(p);
            var missing = new Dictionary<long, byte>(constraints);
            foreach (Tri t in tris)
            {
                missing.Remove(Pair(t.a, t.b));
                missing.Remove(Pair(t.b, t.c));
                missing.Remove(Pair(t.a, t.c));
            }
            if (missing.Count == 0)
                break;
            if (it == 11)
                throw new Exception("경계 복원 실패. Split 위치를 검토하십시오.");
            foreach (long k in missing.Keys)
            {
                int i = (int)(k >> 32), j = (int)k, m = put((p[i] + p[j]) / 2);
                constraints.Remove(k);
                constraints[Pair(i, m)] = 0;
                constraints[Pair(m, j)] = 0;
            }
        }
        foreach (Tri t in tris)
        {
            P a = p[t.a], b = p[t.b], c = p[t.c], m = (a + b + c) / 3;
            zone = g.zones.FindIndex(r => r.ContainsPoint(m));
            if (zone < 0)
                continue;
            P u = (a + b) / 2, v = (b + c) / 2, rp = (c + a) / 2;
            Q(a, u, m, rp);
            Q(b, v, m, u);
            Q(c, rp, m, v);
        }
    }
    public string method = "";
    public static Net Build(Design d, Settings input, Action<string> log, bool meshOnly = false)
    {
        Settings s = meshOnly ? input.ForMesh() : input.Copy();
        if (meshOnly)
        {
            s.CheckGeometry(d, true);
            if (s.Up == 0 && s.Down == 0)
                log("단일 바디 · 전체 두께 기준 임시 메시 · 상하 표피 두께 미반영");
        }
        else
            s.Check(d);
        Exception last = null;
        for (int attempt = 0; attempt < 3; attempt++)
        {
            Net n = new Net { g = d, s = s };
            foreach (string token in (s.Sites ?? "").Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries))
                n.sites.Add(P.Parse(token));
            try
            {
                if (attempt == 0 && n.Mapped())
                    n.method = "Mapped";
                else
                {
                    n.method = "Conforming quadrilateral";
                    n.Pave(new[] { 1.0, .8, 1.12 }[attempt]);
                }
                n.Check();
                log(n.method + " / QUAD4 " + n.quads.Count * 2 + " / HEXA8 " + n.quads.Count * s.Layers);
                return n;
            }
            catch (Exception ex)
            {
                last = ex;
                log("Seed " + (attempt + 1) + " / " + ex.Message);
            }
        }
        throw new Exception("QUAD / HEXA 실패. 승인 CAD 변경 없이 중단. " + last.Message);
    }
    public int N
    {
        get {
            return pts.Count;
        }
    }
    public int L
    {
        get {
            return s.Layers;
        }
    }
    public bool Common
    {
        get {
            return s.Perfect && s.Surface == Reference.Inner;
        }
    }
    public int Node(int i, int layer)
    {
        return i + 1 + layer * N;
    }
    public int Skin(int i, bool top)
    {
        return Node(i, Common ? (top ? L : 0) : (top ? L + 2 : L + 1));
    }
    public int Count
    {
        get {
            return N * (L + (Common ? 1 : 3));
        }
    }
    public P Position(int id)
    {
        int l = (id - 1) / N;
        double t = s.Surface == Reference.Inner ? 1 : s.Surface == Reference.Mid ? .5 : 0;
        return g.f.World(pts[(id - 1) % N], l <= L       ? s.Down + s.Glue + s.Core * l / L
                                            : l == L + 1 ? s.Down * t
                                                         : g.f.h - s.Up * t);
    }
    public int[] Cell(int[] q, int l)
    {
        if (l == L)
            return q.Reverse().Select(i => Skin(i, false)).ToArray();
        if (l == L + 1)
            return q.Select(i => Skin(i, true)).ToArray();
        return q.Select(i => Node(i, l)).Concat(q.Select(i => Node(i, l + 1))).ToArray();
    }
    void Check()
    {
        if (Count > 2500000 || quads.Count == 0)
            throw new Exception("노드 수 한계 또는 빈 기준면");
        var edges = new Dictionary<long, int>();
        var parent = Enumerable.Range(0, quads.Count).ToArray();
        Func<int, int> root = i =>
        {
            while (i != parent[i])
                i = parent[i] = parent[parent[i]];
            return i;
        };
        double dz = s.Core / L;
        nodalArea = new double[N];
        double[] surf = new double[g.zones.Count];
        for (int k = 0; k < quads.Count; k++)
        {
            int[] q = quads[k];
            double longest = 0, shortest = double.MaxValue, jmin = 1, qa = 0;
            for (int j = 0; j < 4; j++)
            {
                int u = q[j], v = q[(j + 1) % 4];
                P a = pts[v] - pts[u], b = pts[q[(j + 3) % 4]] - pts[u];
                double len = a.Len, det = a.Det(b);
                qa += det * .25;
                if (det <= 1e-10)
                    throw new Exception("음의 체적 / QUAD " + (k + 1) + " @ " + pts[u]);
                double jac = det / (len * b.Len);
                jmin = Math.Min(jmin, jac);
                shortest = Math.Min(shortest, len);
                longest = Math.Max(longest, len);
                long key = Pair(u, v);
                int other;
                if (edges.TryGetValue(key, out other))
                {
                    if (other < 0)
                        throw new Exception("비다양체 모서리 " + pts[u]);
                    parent[root(k)] = root(other);
                    if (owner[k] != owner[other])
                        shared++;
                    edges[key] = -1;
                }
                else
                    edges.Add(key, k);
            }
            area += qa;
            surf[owner[k]] += qa;
            for (int j = 0; j < 4; j++)
            {
                P u = pts[q[j]], v = pts[q[(j + 1) % 4]], w = pts[q[(j + 3) % 4]];
                double corner = (v - u).Det(w - u);
                nodalArea[q[j]] += (qa * 2 + corner) / 12;
            }
            double ar = longest / shortest, hr = Math.Max(dz, longest) / Math.Min(dz, shortest),
                   sk = Math.Acos(Math.Min(1, jmin)) * 180 / Math.PI;
            min = Math.Min(min, Math.Min(shortest, dz));
            minJac = Math.Min(minJac, jmin);
            maxAR = Math.Max(maxAR, ar);
            maxHex = Math.Max(maxHex, hr);
            skew = Math.Max(skew, sk);
            if (min < s.MinSize - 1e-7 || ar > s.QuadAR + 1e-7 || hr > s.HexAR + 1e-7 || sk > s.Skew + 1e-7 ||
                jmin < s.Jac - 1e-7)
                throw new Exception(String.Format("{0} Q{1} @ {2}  min={3:F3} AR={4:F2}/{5:F2} J={6:F3} Skew={7:F2}",
                                                  g.zones[owner[k]].id, k + 1, pts[q[0]], min, ar, hr, jmin, sk));
        }
        for (int j = 0; j < surf.Length; j++)
            if (Math.Abs(surf[j] - g.zones[j].Area) > 1e-6 * g.zones[j].Area)
                throw new Exception("영역 면적 불일치 " + g.zones[j].id);
        if (parent.Any(i => root(i) != root(0)) || nodalArea.Any(a => a <= 0))
            throw new Exception("분리된 영역 또는 고립 노드 발견");
        var borders = edges.Where(a => a.Value >= 0).Select(a => a.Key).ToList();
        var degree = new int[N];
        foreach (long e in borders)
        {
            int i = (int)(e >> 32), j = (int)e;
            degree[i]++;
            degree[j]++;
        }
        if (degree.Any(t => t != 0 && t != 2))
            throw new Exception("분할 경계의 중복 노드 또는 T 접합 발견");
    }
}
}
