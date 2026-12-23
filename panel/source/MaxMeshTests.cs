using System;
using System.Linq;

namespace PanelCore
{
internal static class MaxMeshTests
{
    static void Require(bool ok, string detail)
    {
        if (!ok) throw new Exception("최대 크기 메시 검증 실패 · " + detail);
    }
    static void Check(Net n)
    {
        Require(Math.Abs(n.area - n.g.Area) < n.g.Area * 1e-6 && n.owner.Distinct().Count() == n.g.zones.Count,
                "모든 영역 및 면적 유지");
        Require(n.min >= n.s.MinSize - 1e-7 && n.maxAR <= n.s.QuadAR + 1e-7 && n.maxHex <= n.s.HexAR + 1e-7 &&
                n.minJac >= n.s.Jac - 1e-7 && n.skew <= n.s.Skew + 1e-7, "기존 품질 기준 유지");
        Require(n.ZoneMaxEdges.Length == n.g.zones.Count && n.ZoneMaxEdges.All(x => x > 0) &&
                n.ZoneMaxEdges.Max() == n.MaximumEdge &&
                Math.Abs(n.AreaEquivalent - Math.Sqrt(n.area / n.quads.Count)) < 1e-7, "실제 요소 크기");
    }
    static void Refuse(Design d, Settings s)
    {
        try { Net.BuildLargest(d, s, delegate {}, true); }
        catch (Exception) { return; }
        throw new Exception("유효하지 않은 최대 크기 메시 허용");
    }
    public static void Run(Action<string> log)
    {
        Action<string> quiet = delegate {};
        var s = new Settings();
        Design flat = Fixtures.Make(8);
        Net n = Net.BuildLargest(flat, s, quiet, true);
        Check(n);
        // 800 x 600 x 30, HexAR=18. Both 800 and 600 exceed the
        // allowable 540 mm edge, so 2 x 2 is the coarsest valid grid.
        Require(n.method == "Mapped" && n.quads.Count == 4 && n.MaximumEdge == 400 &&
                n.quads.Count < Net.Build(flat, s, quiet, true).quads.Count, "회전 패널 최소 분할 수");
        Require(s.Core == 0 && s.Layers == 1 && s.Size == 20, "원본 설정 유지");
        var material = Settings.Sample();
        material.Layers = 2;
        n = Net.BuildLargest(flat, material, quiet);
        Check(n);
        Require(n.L == 2 && n.s.Core == 28 && n.s.Rho == material.Rho && n.quads.Count == 12,
                "물성, 코어 실제 두께 및 지정 층 수 반영");

        var strip = new Design();
        strip.f.h = 30;
        strip.zones.Add(new Region("thin", new[] { Ring.Rect(5, 500, 10, 1000, 0) }));
        strip.zones.Add(new Region("wide", new[] { Ring.Rect(110, 500, 200, 1000, 0) }));
        n = Net.BuildLargest(strip, s, quiet, true);
        Check(n);
        // A 10 mm strip requires ceil(1000 / (8 * 10)) = 13 intervals
        // only along its long edge. The wider neighbour shares them all.
        Require(n.quads.Count == 26 && n.shared == 13 && n.ZoneMaxEdges[1] == 200 &&
                Math.Abs(n.ZoneMaxEdges[0] - 1000.0/13) < 1e-7, "필요 방향만 시드 전파");
        Refuse(strip, new Settings { Mating = false });
        Refuse(strip, new Settings { Layers = 200, MinSize = .2 });

        var joint = new Design();
        joint.f.h = 8;
        joint.zones.Add(new Region("A", new[] { Ring.Rect(20, 50, 40, 100) }));
        joint.zones.Add(new Region("B", new[] { Ring.Rect(60, 19, 40, 38) }));
        joint.zones.Add(new Region("C", new[] { Ring.Rect(60, 69, 40, 62) }));
        n = Net.BuildLargest(joint, s, quiet, true);
        Check(n);
        Require(n.quads.Count == 4 && n.shared == 3 && n.pts.Count(p => p.Key == new P(40,38).Key) == 1,
                "비대칭 T 접합의 공통 절점");
        var offset = new Design();
        offset.f.h = 30;
        offset.zones.Add(new Region("A", new[] { Ring.Rect(5, 500, 10, 1000) }));
        offset.zones.Add(new Region("B", new[] { Ring.Rect(110, 25, 200, 50) }));
        offset.zones.Add(new Region("C", new[] { Ring.Rect(110, 525, 200, 950) }));
        n = Net.BuildLargest(offset, s, quiet, true);
        Check(n);
        Require(n.quads.Count == 26 && n.shared == 14 && n.pts.Any(p => p.Key == new P(0,50).Key),
                "치우친 T 접합의 간격 전파");

        var narrow = new Design();
        narrow.f.h = 30;
        narrow.zones.Add(new Region("thin", new[] { Ring.Rect(0, 0, 1, 8) }));
        n = Net.BuildLargest(narrow, s, quiet, true);
        Check(n);
        Require(n.L == 2 && s.Layers == 1 && n.quads.Count == 1, "짧은 변에 필요한 최소 두께 분할");

        foreach (int i in new[] { 2, 3, 4, 5, 6 })
        {
            Design d = Fixtures.Make(i);
            d.zones = Cut.Predict(d.zones[0], s.Size, s.MinSize, s.QuadAR, true, true, "", quiet);
            n = Net.BuildLargest(d, s, quiet, true);
            Check(n);
            Require(n.method == "Mapped" && (d.zones.Count == 1 || n.shared > 0), "형상별 공통 메시 " + i);
            if (i == 3 || i == 4)
                Require(n.quads.Count == d.zones.Count && n.shared == 8, "개구부 영역별 단일 요소 " + i);
        }

        n = Net.BuildLargest(Fixtures.Make(3), s, quiet, true);
        Check(n);
        Require(n.method == "Conforming quadrilateral" && n.quads.Count < 100, "비정형 대체 메시");
        log("PASS  최대 크기 메시 · 회전·적층, 길이비, T 접합, 두께 층 수, 개구부 5종 및 비정형 대체");
    }
}
}
