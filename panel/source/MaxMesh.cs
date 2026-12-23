using System;
using System.Collections.Generic;
using System.Linq;

namespace PanelCore
{
public partial class Net
{
    // A QUAD edge cannot exceed dz * HexAR. Begin with the fewest
    // intervals compatible with that bound and the actual CAD vertices.
    // Raise only a failing direction, then propagate shared span counts.
    static Net LargestMapped(Design d, Settings settings)
    {
        var s = settings.Copy();
        Net n = NewMesh(d, s);
        double bound = s.Core / s.Layers * s.HexAR;
        var groups = n.SeedSides(bound);
        if (groups == null) return null;
        // A specified mounting area remains a local target. Do not apply
        // Mount to the far side of a panel solely because a site exists.
        var limits = Enumerable.Repeat(bound, groups.Count).ToArray();
        for (int z = 0; z < groups.Count; z++)
            foreach (P site in n.sites)
            {
                Ring ring = d.zones[z][0];
                double distance = ring.Inside(site.Flat) ? 0 : ring.Distance(site.Flat);
                limits[z] = Math.Min(limits[z], s.Mount + Math.Max(0, distance-site.z) * (s.Growth-1));
            }
        for (int pass = 0; pass < 32 && MatchSides(groups); pass++)
        {
            AlignJunctions(groups);
            if (pass != 0) n = NewMesh(d, s);
            n.method = "Mapped";
            n.EmitMapped(groups);
            n.MatchThickness();
            if (!n.RefineLongEdges(groups, limits))
            {
                n.Check();
                return n;
            }
        }
        throw new Exception("분할 영역의 공통 시드가 수렴하지 않습니다.");
    }

    // An off-centre junction constrains spacing as well as edge count.
    // Propagate its fractions along a strip of straight, unbroken opposite
    // spans, without moving a CAD vertex or duplicating an interface node.
    static void AlignJunctions(List<Side[]> groups)
    {
        var pending = new Queue<Tuple<Side, Side>>();
        var links = new Dictionary<SpanSeed, List<Tuple<Side, Side>>>();
        foreach (Side[] sides in groups)
            for (int i = 0; i < 4; i++)
            {
                Side from = sides[i], to = sides[(i+2)%4];
                if (to.spans.Count != 1) continue;
                to.spans[0].parameters = null;
                var link = Tuple.Create(from, to);
                if (from.spans.Count > 1) pending.Enqueue(link);
                else
                {
                    List<Tuple<Side,Side>> list;
                    if (!links.TryGetValue(from.spans[0], out list))
                        links.Add(from.spans[0], list = new List<Tuple<Side,Side>>());
                    list.Add(link);
                }
            }
        while (pending.Count > 0)
        {
            var link = pending.Dequeue();
            Side from = link.Item1, to = link.Item2;
            SpanSeed span = to.spans[0];
            if (span.parameters != null || span.n < 2) continue;
            P[] p = from.Points();
            double length = (p[span.n] - p[0]).Len;
            if (length <= 1e-8 || from.spans.Sum(e => e.length) > length + 1e-6) continue;
            span.parameters = new double[span.n+1];
            for (int i = 1; i < span.n; i++)
            {
                double f = (p[i] - p[0]).Len / length;
                if (to.forward[0]) span.parameters[span.n-i] = 1-f;
                else span.parameters[i] = f;
            }
            List<Tuple<Side,Side>> neighbours;
            if (links.TryGetValue(span, out neighbours))
                foreach (var next in neighbours) pending.Enqueue(next);
        }
    }

    // More in-plane cuts cannot repair a short edge relative to the
    // through-thickness length. A shared layer count keeps all seams mated.
    void MatchThickness()
    {
        double shortest = Double.MaxValue;
        foreach (int[] q in quads)
            for (int i = 0; i < 4; i++)
                shortest = Math.Min(shortest, (pts[q[i]] - pts[q[(i+1)%4]]).Len);
        if (shortest <= 0 || shortest < s.MinSize - 1e-7)
            throw new Exception("최소 모서리 길이 미달");
        double needed = Math.Ceiling(s.Core / (shortest * (s.HexAR + 1e-7)));
        if (needed > 200 || s.Core / needed < s.MinSize - 1e-7)
            throw new Exception("HEXA 종횡비와 최소 모서리 길이를 만족하는 층 수가 없습니다.");
        s.Layers = Math.Max(s.Layers, (int)needed);
    }

    // Measure both ends of each Coons cell, including interior lines of
    // tapered panels. Never base an aspect ratio on the bounding rectangle.
    bool RefineLongEdges(List<Side[]> groups, double[] limits)
    {
        var ratios = groups.Select(a => new[] { new double[a[0].Count], new double[a[1].Count] }).ToArray();
        int start = 0;
        double dz = s.Core / L;
        double planeAR = Math.Min(s.QuadAR, s.HexAR);
        for (int k = 0; k < quads.Count; k++)
        {
            int[] q = quads[k];
            P a = pts[q[0]], b = pts[q[1]], c = pts[q[2]], d = pts[q[3]];
            double ab = (b-a).Len, bc = (c-b).Len, cd = (d-c).Len, da = (a-d).Len;
            double small = Math.Min(Math.Min(ab, cd), Math.Min(bc, da));
            int z = owner[k];
            if (k > 0 && owner[k-1] != z) start = k;
            double limit = Math.Min(limits[z], Math.Min(dz * s.HexAR, small * planeAR));
            // EmitMapped orders cells by row. A long interval at one end
            // of a T-junction need not refine the shorter intervals.
            double[] x = ratios[z][0], y = ratios[z][1];
            int col = (k-start) % x.Length, row = (k-start) / x.Length;
            x[col] = Math.Max(x[col], Math.Max(ab, cd) / limit);
            y[row] = Math.Max(y[row], Math.Max(bc, da) / limit);
        }
        // Apply all increases against the same snapshot. Altering one span
        // during the measurement would refine its neighbour twice.
        var targets = new Dictionary<Side, int>();
        for (int z = 0; z < groups.Count; z++)
            for (int axis = 0; axis < 2; axis++)
            {
                double[] weights = ratios[z][axis];
                if (weights.All(v => v <= 1 + 1e-9)) continue;
                Side side = groups[z][axis];
                double target = Math.Ceiling(weights.Sum(v => Math.Max(1, v)) - 1e-9);
                if (target > 500000) throw new Exception("분할 경계 시드 수 초과");
                targets.Add(side, (int)target);
            }
        foreach (var item in targets)
            if (item.Key.Count < item.Value) item.Key.Raise(item.Value);
        return targets.Count != 0;
    }

    static Net Coarser(Net a, Net b)
    {
        if (a == null) return b;
        if (b == null) return a;
        int diff = a.quads.Count * a.L - b.quads.Count * b.L;
        return diff < 0 || (diff == 0 && a.quads.Count <= b.quads.Count) ? a : b;
    }

    static Net TryPaved(Design d, Settings settings, double size, ref string last, List<P> local = null)
    {
        var trial = settings.Copy();
        trial.Size = trial.Local = size;
        Net n = NewMesh(d, trial);
        if (local != null)
        {
            n.sites.AddRange(local);
            trial.Mount = settings.Size;
        }
        n.method = "Conforming quadrilateral";
        try
        {
            n.Pave(1);
            n.MatchThickness();
            n.Check();
            trial.Size = settings.Size;
            trial.Local = settings.Local;
            trial.Mount = settings.Mount;
            if (local != null) n.sites.RemoveRange(n.sites.Count-local.Count, local.Count);
            return n;
        }
        catch (OutOfMemoryException) { throw; }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex) { last = ex.Message; return null; }
    }

    // The number of triangles after boundary recovery is non-monotone.
    // Sample between the first passing seed and its coarser neighbour,
    // then compare actual HEXA counts with the validated fixed-size mesh.
    static Net LargestPaved(Design d, Settings settings, Action<string> log)
    {
        var points = d.zones.SelectMany(r => r).SelectMany(loop => loop).ToList();
        double dx = points.Max(p => p.x) - points.Min(p => p.x);
        double dy = points.Max(p => p.y) - points.Min(p => p.y);
        double size = Math.Min(Math.Sqrt(dx*dx + dy*dy), 2 * settings.Core / settings.Layers * settings.HexAR);
        string last = "";
        Net best = null;
        const double step = .72;
        for (int i = 0; i < 16 && size >= settings.MinSize && dx*dy / (size*size) <= 450000; i++, size *= step)
        {
            best = TryPaved(d, settings, size, ref last);
            if (best == null) continue;
            if (i > 0)
                for (int j = 1; j < 8; j++)
                    best = Coarser(best, TryPaved(d, settings, size / Math.Pow(step, j/8.0), ref last));
            // Short chords can constrain a whole uniform mesh. Keep the
            // configured target near those chords and grow into open areas
            // using the same local size field as mounting surfaces.
            if (String.IsNullOrWhiteSpace(settings.Sites) && size * 2 > settings.Size)
            {
                var local = new List<P>();
                foreach (Ring r in d.zones.SelectMany(region => region))
                    for (int k = 0; k < r.Count; k++)
                        if ((r[k] - r.At(k+1)).Len < settings.Size)
                            local.Add(new P(r[k].x, r[k].y, 3*settings.Size));
                if (local.Count > 0 && local.Count <= 256)
                    foreach (double scale in new[] { 2.0, 1.5 })
                        best = Coarser(best, TryPaved(d, settings, size * scale, ref last, local));
            }
            break;
        }
        if (best == null)
        {
            log("자동 시드 후보 없음 · 입력 크기로 다시 검증합니다. " + last);
            return BuildChecked(d, settings, log);
        }
        try { return Coarser(best, BuildChecked(d, settings, delegate {})); }
        catch (OutOfMemoryException) { throw; }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex)
        {
            log("입력 크기 비교 후보 제외 · " + ex.Message);
            return best;
        }
    }

    public static Net BuildLargest(Design d, Settings input, Action<string> log, bool meshOnly = false)
    {
        Settings s = CheckInput(d, input, log, meshOnly);
        if (d.zones.Count == 0 || d.Area <= 0)
            throw new Exception("패널 분할 영역이 비어 있습니다.");
        if (s.Core / s.Layers < s.MinSize - 1e-7)
            throw new Exception("두께 방향 한 층이 최소 모서리 길이보다 작습니다.");
        Net n = null;
        try { n = LargestMapped(d, s); }
        catch (OutOfMemoryException) { throw; }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex) { log("Mapped 품질 검증 실패 · " + ex.Message); }
        if (n == null) n = LargestPaved(d, s, log);
        if (n.L > s.Layers)
            log("HEXA 종횡비를 만족하도록 공통 두께 방향 층 수 변경 · " + s.Layers + " → " + n.L);
        log(String.Format("{0} · QUAD4 {1} / HEXA8 {2} · 공통 경계 변 {3} · 면내 최대 변 {4:F3} mm · 평균 면적 환산 {5:F3} mm",
                          n.method, n.quads.Count * 2, n.quads.Count * n.L, n.shared, n.MaximumEdge, n.AreaEquivalent));
        return n;
    }
}
}
