using System;
using System.Collections.Generic;
using System.Linq;

namespace PanelCore
{
internal static class MappedTests
{
    static void Require(bool ok, string detail)
    {
        if (!ok) throw new Exception("Mapped QUAD 검증 실패 · " + detail);
    }
    static P Polar(double degrees, double radius)
    {
        double a = degrees * Math.PI / 180;
        return new P(radius * Math.Cos(a), radius * Math.Sin(a));
    }
    static Design OGrid(int chords, double tilt)
    {
        var d = new Design();
        d.f.h = 12;
        for (int i = 0; i < 4; i++)
        {
            double a = tilt + 90 * i;
            var ring = new Ring { Polar(a, 90 * Math.Sqrt(2)), Polar(a + 90, 90 * Math.Sqrt(2)) };
            for (int j = chords; j >= 0; j--)
                ring.Add(Polar(a + 90.0 * j / chords, 40));
            // NX can start a loop on any of the sampled arc points.
            int start = (2 + i) % ring.Count;
            ring = new Ring(ring.Skip(start).Concat(ring.Take(start)));
            d.zones.Add(new Region("sector" + i, new[] { ring }));
        }
        return d;
    }
    public static void Run(Action<string> log)
    {
        var s = new Settings();
        foreach (int chords in new[] { 6, 12, 24 })
        {
            var d = OGrid(chords, -28);
            Net n = Net.Build(d, s, log, true);
            double area = 180 * 180 - Ring.Circle(0, 0, 40, 4 * chords).Area;
            Require(n.method == "Mapped" && Math.Abs(n.area - area) < 1e-5, "원형 개구부와 면적");
            Require(n.shared == 4 * Math.Ceiling((90 * Math.Sqrt(2) - 40) / s.Local), "반경 방향 계면");
            Require(n.owner.Distinct().Count() == 4 && n.minJac > s.Jac, "모든 영역의 요소 품질");
            var keys = new HashSet<string>(n.pts.Select(p => p.Key));
            Require(d.zones.All(r => r[0].All(p => keys.Contains(p.Key))), "원호 현 끝점 유지");
        }
        // The left side has one continuous straight edge. Its neighbours
        // terminate at y = 38, which is not on a uniform seed of that side.
        Design t = new Design();
        t.f.h = 8;
        t.zones.Add(new Region("left", new[] { Ring.Rect(20, 50, 40, 100) }));
        t.zones.Add(new Region("right-a", new[] { Ring.Rect(60, 19, 40, 38) }));
        t.zones.Add(new Region("right-b", new[] { Ring.Rect(60, 69, 40, 62) }));
        Net joined = Net.Build(t, s, log, true);
        Require(joined.method == "Mapped" && joined.shared == 4 + 6 + 4 &&
                Math.Abs(joined.area - 8000) < 1e-6, "비대칭 T 접합의 공통 절점");
        // Use the same planner as the NX adapter for integrated numerical
        // checks. These validate predicted sections, not kernel operations.
        foreach (int test in new[] { 3, 4, 5, 6, 11, 12 })
        {
            var d = Fixtures.Make(test <= 6 ? test : 1);
            if (test == 11)
                d.zones[0] = new Region("circle", new[] { d.zones[0][0], Ring.Circle(400, 300, 60, 24) });
            if (test == 12)
                d.zones[0][0] = new Ring { new P(-17, 6), new P(200, 23), new P(22, 141) };
            double expected = d.Area;
            d.zones = Cut.Predict(d.zones[0], s.Size, s.MinSize, s.QuadAR, true, true, "", delegate {});
            Net mapped = Net.Build(d, s, delegate {}, true);
            Require(mapped.method == "Mapped" && mapped.shared > 0 && mapped.owner.Distinct().Count() == d.zones.Count &&
                    Math.Abs(expected - mapped.area) < expected * 1e-6, "분할 계획과 연결된 메시 " + test);
            if (test == 12) Require(d.zones.Count == 3, "삼각형 3영역");
        }
        var ordinary = OGrid(6, -45);
        ordinary.zones[0][0].linearOnly = true;
        Require(!new Net { g = ordinary, s = s }.Mapped(), "다각형 모서리 보존");
        log("PASS  곡선 경계 Mapped QUAD · 회전 O-grid 3종, 비대칭 T 접합, 분할 계획 연계 6종");
    }
}
}
