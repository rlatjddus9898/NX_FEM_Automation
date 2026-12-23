using System;
using System.Collections.Generic;
using System.IO;

namespace PanelCore
{
// Shared edges of the *reopened* solids only. Neither the proposed cutter
// planes nor the display STL are a reliable source of internal boundaries.
internal sealed class SplitOverlay
{
    internal struct Edge
    {
        internal P A, B;
        internal Edge(P a, P b) { A = a; B = b; }
    }
    struct End
    {
        internal double At;
        internal int Change, Balance;
        internal End(double at, int change, int balance)
        {
            At = at; Change = change; Balance = balance;
        }
    }
    internal readonly List<Edge> Rims = new List<Edge>(), Seams = new List<Edge>();
    internal readonly List<P> Ends = new List<P>();
    internal readonly Frame Frame;
    internal readonly int Count, InnerLoops;
    internal readonly float[] Bounds = { 1e9f, 1e9f, 1e9f, -1e9f, -1e9f, -1e9f };
    const double Tol = 1e-5;

    void Extend(P p)
    {
        if (!(Math.Abs(p.x) <= 1e8 && Math.Abs(p.y) <= 1e8 && Math.Abs(p.z) <= 1e8))
            throw new InvalidDataException("패널 경계 좌표 오류");
        Bounds[0] = Math.Min(Bounds[0], (float)p.x);
        Bounds[1] = Math.Min(Bounds[1], (float)p.y);
        Bounds[2] = Math.Min(Bounds[2], (float)p.z);
        Bounds[3] = Math.Max(Bounds[3], (float)p.x);
        Bounds[4] = Math.Max(Bounds[4], (float)p.y);
        Bounds[5] = Math.Max(Bounds[5], (float)p.z);
    }
    SplitOverlay(Design design)
    {
        Frame = design.f;
        Count = design.zones.Count;
        var lines = new Dictionary<string, List<Edge>>();
        foreach (Region zone in design.zones)
        {
            InnerLoops += Math.Max(0, zone.Count - 1);
            foreach (Ring ring in zone)
                for (int i = 0; i < ring.Count; ++i)
                {
                    P a = ring[i].Flat, b = ring.At(i + 1).Flat, delta = b - a;
                    Extend(Frame.World(a, 0));
                    Extend(Frame.World(a, Frame.h));
                    if (delta.Len <= Tol) continue;
                    P u = delta.Unit;
                    if ((Math.Abs(u.x) > 1e-8 ? u.x : u.y) < 0) u = u * -1;
                    // Group collinear fragments even when a neighbouring loop has
                    // cleaned away an intermediate vertex at a T junction.
                    string key = new P(u.x * 1e3, u.y * 1e3, u.Det(a)).Key;
                    List<Edge> list;
                    if (!lines.TryGetValue(key, out list)) lines.Add(key, list = new List<Edge>());
                    list.Add(new Edge(a, b));
                }
        }
        if (lines.Count == 0) throw new InvalidDataException("패널 경계 누락");
        foreach (var line in lines.Values)
        {
            if (line.Count == 1) { Rims.Add(line[0]); continue; }
            var ends = new List<End>();
            P origin = line[0].A, u = (line[0].B - origin).Unit;
            foreach (Edge piece in line)
            {
                double a = (piece.A - origin).Dot(u), b = (piece.B - origin).Dot(u);
                int sign = a < b ? 1 : -1;
                ends.Add(new End(Math.Min(a, b), 1, sign));
                ends.Add(new End(Math.Max(a, b), -1, -sign));
            }
            ends.Sort((a, b) => a.At.CompareTo(b.At));
            int coverage = 0, orientation = 0;
            double last = ends[0].At;
            foreach (End end in ends)
            {
                if (end.At - last > Tol && coverage > 0)
                {
                    var piece = new Edge(origin + u * last, origin + u * end.At);
                    if (coverage == 2 && orientation == 0) Seams.Add(piece);
                    else Rims.Add(piece);
                }
                coverage += end.Change;
                orientation += end.Balance;
                last = end.At;
            }
        }
        // Only draw vertical seams on an exterior wall or opening. The end
        // shared by four adjacent bodies is buried inside the solid.
        var perimeter = new HashSet<string>();
        foreach (var edge in Rims)
        {
            perimeter.Add(edge.A.Key);
            perimeter.Add(edge.B.Key);
        }
        foreach (var edge in Seams)
        {
            if (perimeter.Remove(edge.A.Key)) Ends.Add(edge.A);
            if (perimeter.Remove(edge.B.Key)) Ends.Add(edge.B);
        }
    }
    bool Fits(float[] mesh)
    {
        if (mesh == null) return true;
        // Both streams use work-part ABS in mm. Suppress the overlay if a
        // failed WCS conversion put the STL outside that coordinate system.
        for (int i = 0; i < 3; ++i)
        {
            double lo = Double.MaxValue, hi = Double.MinValue;
            for (int k = i; k < mesh.Length; k += 3)
            {
                lo = Math.Min(lo, mesh[k]);
                hi = Math.Max(hi, mesh[k]);
            }
            double tol = Math.Max(.5, (hi - lo) * .002);
            if (Bounds[i] < lo - tol || Bounds[i + 3] > hi + tol) return false;
        }
        return true;
    }
    internal static SplitOverlay Load(string part, float[] mesh)
    {
        if (String.IsNullOrWhiteSpace(part)) return null;
        string file = part + ".panel-boundary", ok = part + ".panel-ok";
        if (!File.Exists(part) || !File.Exists(file) || !File.Exists(ok)) return null;
        if (new FileInfo(file).Length > 16 * 1024 * 1024 || new FileInfo(ok).Length > 65536) return null;
        if (!Flow.IsVerifiedPanel(part)) return null;
        var result = new SplitOverlay(Design.Read(file));
        return result.Fits(mesh) ? result : null;
    }

#if PANEL_TESTS
    internal static void Test()
    {
        var d = new Design();
        d.f.z = new P(1, 0, 0);
        d.f.x = new P(0, 1, 0);
        d.f.y = new P(0, 0, 1);
        d.f.o = new P(3, 5, 7);
        d.f.h = 2;
        d.zones.Add(new Region("a", new[] { Ring.Rect(5, 5, 10, 10) }));
        d.zones.Add(new Region("b", new[] { Ring.Rect(15, 2.5, 10, 5) }));
        d.zones.Add(new Region("c", new[] { Ring.Rect(15, 7.5, 10, 5) }));
        var a = new SplitOverlay(d);
        if (a.Seams.Count != 3 || a.Ends.Count != 3 || a.Bounds[3] != 5 ||
            a.Bounds[4] != 25 || a.Bounds[5] != 17 || a.Fits(new float[] { 0, 0, 0, 1, 1, 1 }))
            throw new Exception("분할 경계 표시 오류");
        var opening = new Design { f = d.f };
        opening.zones.Add(new Region("panel", new[] { Ring.Rect(0, 0, 90, 75), Ring.Rect(0, 0, 30, 25) }));
        var uncut = new SplitOverlay(opening);
        if (uncut.Count != 1 || uncut.InnerLoops != 1 || uncut.Seams.Count != 0)
            throw new Exception("개구부 테두리를 분할선으로 표시했습니다.");
        opening.zones.Clear();
        for (int i = -1; i <= 1; ++i)
            for (int j = -1; j <= 1; ++j)
                if (i != 0 || j != 0)
                    opening.zones.Add(new Region("cell", new[] { Ring.Rect(i * 30, j * 25, 30, 25) }));
        var cut = new SplitOverlay(opening);
        if (cut.Count != 8 || cut.InnerLoops != 0 || cut.Seams.Count != 8)
            throw new Exception("개구부 주변 8영역의 공유 분할선 표시 오류");
        string part = Path.Combine(Path.GetTempPath(), "PanelOverlay_" + Guid.NewGuid().ToString("N") + ".prt");
        string file = part + ".panel-boundary", ok = part + ".panel-ok";
        try
        {
            File.WriteAllText(part, "test");
            d.Write(file);
            File.WriteAllLines(ok, new[] { Job.Version(part), "B1,B2,B3", Job.Version(file) });
            if (Load(part, null) == null) throw new Exception("경계선 보기 오류");
            File.AppendAllText(file, "stale");
            if (Load(part, null) != null) throw new Exception("변경된 경계선 표시 오류");
        }
        finally { File.Delete(part); File.Delete(file); File.Delete(ok); }
    }
#endif
}
}
