using System;
using System.Collections.Generic;
using System.Linq;

namespace PanelCore
{
internal static class PartitionTests
{
    static void Check(bool ok, string detail)
    {
        if (!ok) throw new Exception("분할 계획 검사 실패 · " + detail);
    }
    static List<Cut> Verify(Region source, int count)
    {
        double original = source.Area;
        string shape = String.Join("|", source.Select(loop => loop.ToString()).ToArray());
        var plans = Cut.Alternatives(source, 20, .2, 8, true, true, "", null);
        var cells = Cut.Predict(source, 20, .2, 8, true, true, "", null);
        Check(plans.Count > 0 && plans.Count <= 3, source.id + " 대안 수");
        Check(cells.All(z => z.Count == 1 && Cut.LogicalSides(z[0]) == 4 && z[0].Signed > 0),
              source.id + " 모든 영역에 논리 경계 4개");
        Check(Math.Abs(cells.Sum(z => z.Area) - original) < original * 1e-7, source.id + " 면적 보존");
        Check(shape == String.Join("|", source.Select(loop => loop.ToString()).ToArray()), "원본 보존");
        Check(count == 0 || cells.Count == count, source.id + " 영역 수");
        foreach (var trial in plans)
            foreach (var cut in trial)
                Check(Math.Abs(cut.d.Len-1) < 1e-8 &&
                      (cut.path == null || cut.path.Count >= 2 && cut.path.Count <= 3),
                      "단위 벡터 및 연속 시트 경로");
        return plans[0];
    }
    static Patch Plane(double z, double sign, Ring baseRing)
    {
        return new Patch { n = new P(0,0,sign), p = new P(0,0,z), area = baseRing.Area,
                           vertices = baseRing.Select(v => v + new P(0,0,z)).ToList() };
    }
    static void ReferencePlanes()
    {
        var full = Ring.Rect(400,300,800,600);
        var left = Ring.Rect(200,300,400,600);
        var right = Ring.Rect(600,300,400,600);
        var layered = new List<Patch> {
            Plane(0,-1,left), Plane(0,-1,right), Plane(1,1,full), Plane(1,-1,full),
            Plane(29,1,full), Plane(29,-1,full), Plane(30,1,full)
        };
        Frame f = Axis.Detect(layered);
        Check(Math.Abs(f.h - 30) < 1e-7, "접촉 계면과 분리된 외측 기준면");
        Check(Math.Abs(Axis.Detect(layered,true).z.Dot(f.z) + 1) < 1e-7, "두께 방향 반전");
        var step = new List<Patch> { Plane(0,-1,full), Plane(28,-1,full), Plane(30,1,full) };
        // The middle patch points outward to the bottom, so its pair with
        // z=0 must not win solely through proximity and shared side faces.
        step[0].side.Add("shared");
        step[1].side.Add("shared");
        step[2] = Plane(30,1,Ring.Rect(400,300,750,600));
        Frame pair = Axis.Detect(step);
        Check(Math.Abs(pair.o.z + pair.h - 30) < 1e-7, "동일 법선의 평행면 제외");
        Ring lower = new Ring { new P(),new P(100,0),new P(0,100) },
             upper = new Ring { new P(100,100),new P(100,10),new P(10,100) };
        bool rejected = false;
        try { Axis.Detect(new List<Patch> { Plane(0,-1,lower),Plane(10,1,upper) }); }
        catch (Exception error) { rejected = error.Message.Contains("평행 기준면"); }
        Check(rejected, "경계 상자만 겹치는 분리된 삼각형");
    }
    public static void Run()
    {
        ReferencePlanes();
        var outline = Ring.Rect(400,300,800,600);
        var aligned = new Region("aligned", new[] { outline, Ring.Rect(200,300,120,120),
                                                    Ring.Rect(550,300,120,120) });
        var shared = Verify(aligned,13);
        Check(shared.Count == 6 && shared.All(c => c.path == null && c.why == "opening") &&
              shared.All(c => shared.Count(t => Math.Abs(t.d.Det(c.d)) < 1e-7 && Math.Abs(t.Side(c.p)) < .001) == 1),
              "정렬된 개구부의 공통 벽 2개와 개별 벽 4개를 중복 없이 전체 분할");
        var plane = new Cut { p = new P(400,0), d = new P(0,1) };
        var reopened = new Design();
        reopened.zones.Add(new Region { Ring.Rect(200,150,400,300) });
        reopened.zones.Add(new Region { Ring.Rect(600,150,400,300) });
        Check(plane.SharedBoundary(reopened), "분할면 양쪽의 공통 경계 확인");
        reopened.zones.Add(new Region { Ring.Rect(400,450,800,300) });
        Check(!plane.SharedBoundary(reopened), "인접 Solid에 분할이 누락된 부분 경계 차단");
        var trapezoid = new Ring {new P(), new P(380,0), new P(800,0), new P(650,600), new P(50,600)};
        Check(Verify(new Region("trapezoid",new[] { trapezoid }),1).Count == 0,
              "동일 직선의 중간점과 사다리꼴 보존");
        var triangle = new Ring { new P(-17,6), new P(200,23), new P(22,141) };
        var fan = Verify(new Region("triangle",new[] { triangle }),3);
        Check(fan.Count == 2 && fan[0].path.Count == 3 && fan[1].path.Count == 2 &&
              fan[1].path[1].Key == fan[0].path[1].Key, "삼각형 내부 접점");
        foreach (int samples in new[] { 24,25,32,65 })
        {
            var circle = new Region("circle",new[] { outline,Ring.Circle(467,355,50,samples) });
            var grid = Verify(circle,12);
            Check(grid.Count == 6 && grid.Count(c => c.why == "O-grid sectors" && c.path != null) == 2,
                  "원형 개구부 방사형 절단");
            var trials = Cut.Alternatives(circle,20,.2,8,true,true,"",null);
            Check(trials.Count >= 2 && trials[0][0].p.Key != trials[1][0].p.Key, "O-grid 재분할 위치");
        }
        var regular = Ring.Circle(400,300,120,12);
        regular.linearOnly = true;
        Check(regular.Shape != "Circle" && Cut.LogicalSides(regular.Clean()) == 12, "정다각형 판정");
        Verify(new Region("pentagon",new[] { Ring.Circle(400,300,220,5) }),2);
        Verify(new Region("pentagonal hole",new[] { outline,Ring.Circle(400,300,220,5) }),0);
        Verify(new Region("hexagonal hole",new[] { outline,Ring.Circle(400,300,170,6) }),0);
        var multi = Verify(Fixtures.Make(5).zones[0],0);
        Check(multi.Any(c => c.why == "opening gap") && multi.Any(c => c.why == "O-grid sectors"),
              "복수 개구부 간격 및 원형 반영");
        var close = Verify(new Region("diagonal", new[] { outline, Ring.Circle(185,180,60,24),
                                                          Ring.Circle(285,280,65,24) }),0);
        Check(close.Count(c => c.why == "O-grid sectors") == 4 &&
              close.Any(c => c.why == "opening gap" && Math.Abs(c.d.x*c.d.y) > .1),
              "두 기본축에 투영 시 겹치는 원형 개구부");
        Verify(Fixtures.Make(6).zones[0],3);
        var plain = new Region("manual",new[] { outline });
        Check(Cut.Plan(plain,20,false,false,"400,0 0,1;400,100 0,-1",null).Count == 1,
              "중복 수동선 병합");
        bool blocked = false;
        try { Cut.Plan(plain,20,false,false,"0.05,0 0,1",null); }
        catch (InvalidOperationException) { blocked = true; }
        Check(blocked, "외곽에 근접한 미세 분할 차단");
        Check(Cut.Plan(new Region("disabled",new[] { outline,regular }),20,false,false,"",null).Count == 0,
              "자동 분할 해제");
    }
}
}
