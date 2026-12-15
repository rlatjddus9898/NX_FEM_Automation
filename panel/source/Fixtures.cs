using System;
using System.IO;
using System.Collections.Generic;
using System.Linq;
namespace PanelCore
{
public class Fixtures
{
    public static string[] Names = { "",
                                     "기본 직사각형",
                                     "사다리꼴",
                                     "사각 관통구",
                                     "회전 관통구",
                                     "다중 개구부",
                                     "비대칭 노치",
                                     "조립 단차",
                                     "기울어진 패널",
                                     "분리형 적층 및 Insert",
                                     "유한 열접촉" };
    public static Design Make(int id)
    {
        Design g = new Design();
        g.f.h = 30;
        Ring r = Ring.Rect(400, 300, 800, 600);
        var holes = new List<Ring>();
        if (id == 2)
            r = new Ring { new P(), new P(800, 0), new P(650, 600), new P(50, 600) };
        if (id == 3 || id == 4)
            holes.Add(Ring.Rect(400, 300, 200, 120, id == 3 ? 0 : 19));
        if (id == 5)
        {
            holes.Add(Ring.Rect(200, 180, 120, 120));
            holes.Add(Ring.Rect(350, 450, 140, 80));
            holes.Add(Ring.Circle(620, 240, 60, 24));
        }
        if (id == 6)
            r = new Ring { new P(),         new P(800, 0),   new P(800, 240), new P(640, 240),
                           new P(640, 360), new P(800, 360), new P(680, 600), new P(0, 600) };
        if (id == 8)
        {
            g.f.o = new P(-34, 108, 60);
            g.f.x = new P(4, 3).Unit;
            g.f.z = new P(3, -4, 12).Unit;
            g.f.y = g.f.z.Cross(g.f.x);
        }
        if (id == 9)
            g.upper = g.lower = 1;
        g.zones.Add(new Region("B1", new[] { r }.Concat(holes)));
        return g;
    }
    public static List<Patch> Faces(Design d)
    {
        Region r = d.zones[0];
        Frame f = d.f;
        var a = new List<Patch>();
        foreach (int l in new[] { 0, 1 })
        {
            var p = new Patch { n = f.z * (l * 2 - 1), area = r.Area, p = f.World(new P(), l * f.h),
                                vertices = r[0].Select(q => f.World(q, l * f.h)).ToList() };
            p.side.Add("wall");
            a.Add(p);
        }
        for (int i = 0; i < r[0].Count; i++)
        {
            P u = r[0][i], v = r[0].At(i + 1);
            a.Add(new Patch { n = (f.World(v) - f.World(u)).Unit.Cross(f.z), p = f.World(u), area = f.h * (u - v).Len,
                              vertices = new List<P> { f.World(u), f.World(v), f.World(v, f.h), f.World(u, f.h) } });
        }
        return a;
    }
    public static Ring Clip(Ring r, Cut c, int sign)
    {
        Ring a = new Ring();
        for (int i = 0; i < r.Count; i++)
        {
            P u = r[i], v = r.At(i + 1);
            double x = c.Side(u) * sign, y = c.Side(v) * sign;
            if (x >= -1e-7)
                a.Add(u);
            if (x * y < 0 && Math.Min(Math.Abs(x), Math.Abs(y)) > 1e-7)
                a.Add(u + (v - u) * (x / (x - y)));
        }
        return a;
    }
    public static void Blocks(Design g, List<Cut> cuts)
    {
        Region origin = g.zones[0];
        var cells = new List<Ring> { origin[0] };
        foreach (Cut c in cuts)
        {
            var n = new List<Ring>();
            foreach (Ring a in cells)
                foreach (int k in new[] { 1, -1 })
                {
                    Ring b = Clip(a, c, k);
                    if (b.Area > 1e-5)
                        n.Add(b.Clean());
                }
            cells = n;
        }
        g.zones = cells.Where(a => origin.ContainsPoint(a.Center))
                      .Select((a, i) => new Region("B" + (i + 1), new[] { a }))
                      .ToList();
    }
}
}
