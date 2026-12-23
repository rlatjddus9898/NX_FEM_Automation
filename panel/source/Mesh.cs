using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
namespace PanelCore
{
public partial class Net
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
    // Actual in-plane dimensions in mm, independent of the requested seed.
    public double[] ZoneMaxEdges { get; private set; }
    public double MaximumEdge { get; private set; }
    public double AreaEquivalent { get { return quads.Count == 0 ? 0 : Math.Sqrt(area / quads.Count); } }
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
    // Keep each CAD chord intact. One seed count is shared by both directions
    // of an interface, even if it represents only part of a logical side.
    class SpanSeed
    {
        public P a, b;
        public int n;
        public double length;
        public double[] parameters = null;
        public P At(int k)
        {
            if (k == 0) return a;
            if (k == n) return b;
            return a + (b - a) * (parameters == null ? k / (double)n : parameters[k]);
        }
    }
    class Side
    {
        public List<SpanSeed> spans = new List<SpanSeed>();
        public List<bool> forward = new List<bool>();
        public int Count { get { return spans.Sum(e => e.n); } }
        public void Include(P a, P b, double size, Dictionary<string, SpanSeed> table)
        {
            string key = Edge(a, b);
            SpanSeed e;
            if (!table.TryGetValue(key, out e))
            {
                double length = (b - a).Len;
                if (a.Key == b.Key || length / size > 500000)
                    throw new Exception("분할 경계 시드 수 또는 길이 오류");
                e = new SpanSeed { a = a, b = b, length = length,
                                   n = Math.Max(1, (int)Math.Ceiling(length / size - 1e-8)) };
                table.Add(key, e);
            }
            spans.Add(e);
            forward.Add(a.Key == e.a.Key);
        }
        public void Raise(int count)
        {
            // Allocate by length, preserving counts already imposed by a
            // neighbour. The most densely seeded segments set lower bounds.
            double length = spans.Sum(e => e.length);
            foreach (SpanSeed e in spans.OrderBy(e => e.length / e.n))
            {
                e.n = Math.Max(e.n, (int)Math.Round(count * e.length / length));
                count -= e.n;
                length -= e.length;
            }
        }
        public P[] Points()
        {
            P[] a = new P[Count + 1];
            int offset = 0;
            for (int i = 0; i < spans.Count; i++)
            {
                var e = spans[i];
                for (int k = 0; k <= e.n; k++)
                    a[offset + k] = e.At(forward[i] ? k : e.n - k);
                offset += e.n;
            }
            return a;
        }
    }
    // Restrict point-to-segment checks to vertices in the shorter sorted
    // interval. A dense arc elsewhere on the panel should not be scanned
    // in full for every linear side.
    class Breakpoints
    {
        readonly P[] x, y;
        public Breakpoints(IEnumerable<Ring> rings)
        {
            var a = rings.SelectMany(r => r).GroupBy(p => p.Key).Select(h => h.First()).ToArray();
            x = a.OrderBy(p => p.x).ToArray();
            y = a.OrderBy(p => p.y).ToArray();
        }
        static int Lower(P[] a, bool useX, double value)
        {
            int lo = 0, hi = a.Length;
            while (lo < hi)
            {
                int mid = (lo + hi) / 2;
                if ((useX ? a[mid].x : a[mid].y) < value) lo = mid + 1;
                else hi = mid;
            }
            return lo;
        }
        public IEnumerable<P> Inside(P u, P v)
        {
            const double eps = 1e-6;
            int i = Lower(x, true, Math.Min(u.x, v.x) - eps), j = Lower(x, true, Math.Max(u.x, v.x) + eps);
            int k = Lower(y, false, Math.Min(u.y, v.y) - eps), l = Lower(y, false, Math.Max(u.y, v.y) + eps);
            P[] a = x;
            if (l - k < j - i) { a = y; i = k; j = l; }
            for (; i < j; i++)
            {
                P p = a[i];
                if (p.Dist(u, v) < eps && (p-u).Len > eps && (p-v).Len > eps)
                    yield return p;
            }
        }
    }
    public bool Mapped()
    {
        double size = sites.Count > 0 ? Math.Min(s.Mount, s.Size) : s.Size;
        if (g.zones.Count > 1) size = Math.Min(size, s.Local);
        var groups = SeedSides(size);
        if (groups == null || !MatchSides(groups)) return false;
        EmitMapped(groups);
        return true;
    }
    List<Side[]> SeedSides(double size)
    {
        var loops = new List<Ring>();
        var corners = new List<List<int>>();
        foreach (Region r in g.zones)
        {
            if (r.Count != 1) return null;
            Ring a = r[0];
            List<int> k = Cut.Corners(a);
            if (k.Count != 4 || k.Any(i => (a[i] - a.At(i - 1)).Det(a.At(i + 1) - a[i]) <= 1e-10))
                return null;
            loops.Add(a);
            corners.Add(k);
        }
        var points = new Breakpoints(loops);
        var table = new Dictionary<string, SpanSeed>();
        var groups = new List<Side[]>();
        for (int z = 0; z < loops.Count; z++)
        {
            Ring a = loops[z];
            var k = corners[z];
            Side[] sides = new Side[4];
            for (int i = 0; i < 4; i++)
            {
                var side = sides[i] = new Side();
                for (int j = k[i]; j != k[(i + 1) % 4]; j = (j + 1) % a.Count)
                {
                    P u = a[j], v = a.At(j + 1), d = v - u;
                    // NX can trim a long straight side into two neighbours.
                    // Reinsert their seam endpoints after logical simplification.
                    P from = u;
                    foreach (P q in points.Inside(u, v).OrderBy(p => (p - u).Dot(d)))
                    {
                        side.Include(from, q, size, table);
                        from = q;
                    }
                    side.Include(from, v, size, table);
                }
            }
            groups.Add(sides);
        }
        return groups;
    }
    static bool MatchSides(List<Side[]> groups)
    {
        // Seed propagation is monotone; incompatible cyclic T-junctions
        // must go through the conforming fallback instead of looping.
        for (int pass = 0; ; pass++)
        {
            bool changed = false;
            foreach (Side[] sides in groups)
                for (int i = 0; i < 2; i++)
                {
                    Side a = sides[i], b = sides[i + 2];
                    int n = a.Count, m = b.Count;
                    if (Math.Max(n, m) > 500000) return false;
                    if (n == m) continue;
                    if (n < m) a.Raise(m);
                    else b.Raise(n);
                    changed = true;
                }
            if (!changed) break;
            if (pass > 2 * groups.Count + 8) return false;
        }
        return groups.Sum(sides => (long)sides[0].Count * sides[1].Count) <= 500000;
    }
    void EmitMapped(List<Side[]> groups)
    {
        for (zone = 0; zone < groups.Count; zone++)
        {
            Side[] sides = groups[zone];
            P[] bottom = sides[0].Points(), right = sides[1].Points(),
                top = sides[2].Points(), left = sides[3].Points();
            int n = bottom.Length - 1, m = right.Length - 1;
            // Coons interpolation reproduces all four boundary polylines.
            // Return shared samples directly to avoid rounding at seams.
            Func<int, int, P> at = (i, j) =>
            {
                if (j == 0) return bottom[i];
                if (j == m) return top[n - i];
                if (i == 0) return left[m - j];
                if (i == n) return right[j];
                double u = i / (double)n, v = j / (double)m;
                P basePoint = (bottom[0] * (1 - u) + bottom[n] * u) * (1 - v) +
                              (top[n] * (1 - u) + top[0] * u) * v;
                return bottom[i] * (1 - v) + top[n - i] * v +
                       left[m - j] * (1 - u) + right[j] * u - basePoint;
            };
            for (int j = 0; j < m; j++)
                for (int i = 0; i < n; i++)
                    Q(at(i, j), at(i + 1, j), at(i + 1, j + 1), at(i, j + 1));
        }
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
    static Settings CheckInput(Design d, Settings input, Action<string> log, bool meshOnly)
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
        return s;
    }
    static Net NewMesh(Design d, Settings s)
    {
        Net n = new Net { g = d, s = s };
        foreach (string token in (s.Sites ?? "").Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries))
            n.sites.Add(P.Parse(token));
        return n;
    }
    public static Net Build(Design d, Settings input, Action<string> log, bool meshOnly = false)
    {
        return BuildChecked(d, CheckInput(d, input, log, meshOnly), log);
    }
    static Net BuildChecked(Design d, Settings s, Action<string> log)
    {
        Exception last = null;
        string mappedFailure = "";
        for (int attempt = 0; attempt < 3; attempt++)
        {
            Net n = NewMesh(d, s);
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
                if (n.method == "Mapped") mappedFailure = "Mapped · " + ex.Message + Environment.NewLine;
                log("Seed " + (attempt + 1) + " / " + ex.Message);
            }
        }
        throw new Exception("QUAD / HEXA 실패. 승인 CAD 변경 없이 중단. " + mappedFailure + last.Message);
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
        ZoneMaxEdges = new double[g.zones.Count];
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
                if (Double.IsNaN(det) || Double.IsInfinity(det) || det <= 1e-10)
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
                    int[] neighbour = quads[other];
                    if (neighbour[(Array.IndexOf(neighbour, v) + 1) % 4] != u)
                        throw new Exception("동일 방향으로 겹친 요소 경계 " + pts[u]);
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
            ZoneMaxEdges[owner[k]] = Math.Max(ZoneMaxEdges[owner[k]], longest);
            MaximumEdge = Math.Max(MaximumEdge, longest);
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
            {
                string hint = "";
                if (dz / shortest > s.HexAR + 1e-7)
                {
                    double needed = Math.Ceiling(s.Core / (s.HexAR * shortest));
                    if (needed <= 200 && s.Core / needed >= s.MinSize)
                        hint = " · 이 요소의 두께 방향 층 수는 최소 " + needed + "개가 필요합니다.";
                }
                throw new Exception(String.Format("{0} Q{1} @ {2}  min={3:F3} AR={4:F2}/{5:F2} J={6:F3} Skew={7:F2}",
                                                  g.zones[owner[k]].id, k + 1, pts[q[0]], min, ar, hr, jmin, sk) + hint);
            }
        }
        for (int j = 0; j < surf.Length; j++)
            if (surf[j] <= 0 || Math.Abs(surf[j] - g.zones[j].Area) > 1e-6 * g.zones[j].Area)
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
