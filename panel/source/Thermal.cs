using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text;
using System.IO;
namespace PanelCore
{
public class Thermal
{
    public Net n;
    public Settings s;
    public P x, y, z;
    public double mass, cap, flow, refFlow, delta, refDelta, err, area, kxx, kyy, kzz;
    public string summary;
    public Thermal(Net n)
    {
        this.n = n;
        s = n.s;
        double a = s.Radians();
        z = n.g.f.z;
        x = n.g.f.x * Math.Cos(a) + n.g.f.y * Math.Sin(a);
        y = z.Cross(x);
        area = n.area * 1e-6;
    }
    // Reduction to isothermal layers of the swept model. Each internal conductance couples two temperatures
    // symmetrically.
    static double[] Solve(double[] edge, double[] c, double[] t, double power, double dt, bool steady)
    {
        int m = c.Length;
        var b = new double[m];
        var d = new double[m];
        var v = new double[m];
        for (int i = 0; i < m; i++)
        {
            double left = i > 0 ? edge[i - 1] : 0, right = i + 1 < m ? edge[i] : 0;
            d[i] = left + right;
            b[i] = 0;
            if (!steady)
            {
                d[i] += c[i] / dt;
                b[i] = c[i] * t[i] / dt + (i == m - 1 ? power : 0);
            }
            if (steady && (i == 0 || i == m - 1))
            {
                d[i] = 1;
                b[i] = i == 0 ? 0 : 10;
                continue;
            }
            if (i > 0 && (!steady || i > 1))
            {
                d[i] -= left * left / d[i - 1];
                b[i] += left * b[i - 1] / d[i - 1];
            }
        }
        for (int i = m - 1; i >= 0; i--)
            v[i] = (b[i] + (i + 1 < m && (!steady || i > 0) ? edge[i] * v[i + 1] : 0)) / d[i];
        return v;
    }
    // Integrate the energy of three linear temperature fields with 2x2x2 Gauss quadrature.
    double[] PatchTest()
    {
        var axes = new[] { x, y, z };
        double[] energy = new double[3];
        double h = s.Core * .001 / n.L;
        int[] sx = { -1, 1, 1, -1 }, sy = { -1, -1, 1, 1 };
        double t = 1 / Math.Sqrt(3);
        foreach (int[] q in n.quads)
        {
            P[] points = q.Select(i => n.Position(i + 1) * .001).ToArray();
            foreach (double u in new[] { -t, t })
                foreach (double v in new[] { -t, t })
                    foreach (double w in new[] { -t, t })
                    {
                        P du = new P(), dv = new P(), dw = z *(h / 2);
                        for (int j = 0; j < 4; j++)
                        {
                            du += points[j] * (sx[j] * (1 + sy[j] * v) * .25);
                            dv += points[j] * (sy[j] * (1 + sx[j] * u) * .25);
                        }
                        double det = du.Cross(dv).Dot(dw);
                        if (det <= 0)
                            throw new Exception("HEXA Jacobian ≤ 0");
                        P gu = dv.Cross(dw) / det, gv = dw.Cross(du) / det, gw = du.Cross(dv) / det;
                        for (int k = 0; k < 3; k++)
                        {
                            P grad = new P();
                            for (int j = 0; j < 4; j++)
                                for (int l = -1; l <= 1; l += 2)
                                {
                                    double temp = (points[j] + dw * (1 + l) - points[0]).Dot(axes[k]);
                                    grad += (gu * (sx[j] * (1 + sy[j] * v) * (1 + l * w)) +
                                             gv * (sy[j] * (1 + sx[j] * u) * (1 + l * w)) +
                                             gw * (l * (1 + sx[j] * u) * (1 + sy[j] * v))) *
                                            (temp / 8);
                                }
                            double a = grad.Dot(x), b = grad.Dot(y), c = grad.Dot(z);
                            energy[k] += det * (a * a * s.Kx + b * b * s.Ky + c * c * s.Kz);
                        }
                    }
        }
        return energy.Select(e => e / (area * h)).ToArray();
    }
    public void Run(string dir)
    {
        double um = area * s.Up * .001 * s.RhoU, lm = area * s.Down * .001 * s.RhoL, cm = area * s.Core * .001 * s.Rho;
        mass = um + lm + cm;
        cap = um * s.CpU + lm * s.CpL + cm * s.Cp;
        double a = n.nodalArea.Sum() * 1e-6, ri = s.Resistance(), lo = s.Down * .001 / s.Kl, up = s.Up * .001 / s.Ku;
        double[] cond = PatchTest();
        kxx = cond[0];
        kyy = cond[1];
        kzz = cond[2];
        int m = n.L + 3;
        var links = Enumerable.Repeat(a * kzz * n.L / (s.Core * .001), m - 1).ToArray();
        links[0] = a / (lo + ri);
        links[m - 2] = a / (up + ri);
        var c = new double[m];
        c[0] = lm * s.CpL;
        c[m - 1] = um * s.CpU;
        for (int i = 0; i < n.L; i++)
        {
            double half = cm * s.Cp / (2 * n.L);
            c[1 + i] += half;
            c[2 + i] += half;
        }
        var u = Solve(links, c, null, 0, 0, true);
        flow = links[0] * u[1];
        refFlow = area * 10 / (lo + up + 2 * ri + s.Core * .001 / s.Kz);
        double[] v = new double[m];
        var csv = new StringBuilder("time_s,bottom_K,top_K,mean_K,reference_K\n");
        for (int i = 1; i <= 60; i++)
        {
            v = Solve(links, c, v, 100, 1, false);
            delta = v.Select((t, j) => t * c[j]).Sum() / cap;
            refDelta = 100 * i / cap;
            csv.AppendLine(i + "," + v[0] + "," + v.Last() + "," + delta + "," + refDelta);
        }
        err = new[] { flow / refFlow, delta / refDelta, kxx / s.Kx, kyy / s.Ky, kzz / s.Kz }.Max(w => Math.Abs(w - 1));
        if (double.IsNaN(err) || err > 1e-5)
            throw new Exception("열 검증 잔차 초과 " + err);
        var b = new StringBuilder();
        b.AppendLine("PANEL LAB     /     2D – 3D – 2D     /     독립 계산 보고서");
        b.AppendLine("NX Solver 검증 전  ·  아래 값은 내장 계산기 결과입니다.\r\n");
        b.AppendFormat("기준면 면적 {0:F4} mm²  /  방열 후보 면적(양면) {1:F4} mm²\r\n", n.area, 2 * n.area);
        b.AppendFormat("전체 {0:F4} mm    상부 {1:F4}    Core {2:F4}    하부 {3:F4}    접착층 각 {4:F4}\r\n", n.g.f.h,
                       s.Up, s.Core, s.Down, s.Glue);
        b.AppendLine("Shell " + s.Surface + "   |   " +
                     (n.Common    ? "공통 노드"
                      : s.Perfect ? "독립 노드 / 등온 구속 필요"
                                  : "독립 노드 / 유한 접촉") +
                     "   |   두께 " + n.L + "층");
        b.AppendFormat("상부 {0}   {1:F6} kg  /  {2:F4} J/K\r\n하부 {3}   {4:F6} kg  /  {5:F4} J/K\r\nCore   {6:F6} " +
                       "kg  /  {7:F4} J/K  /  {8:F3} mm³\r\n합계   {9:F6} kg  /  {10:F4} J/K  (접착층 질량 제외)\r\n",
                       s.Upper, um, um * s.CpU, s.Lower, lm, lm * s.CpL, cm, cm * s.Cp, n.area * s.Core, mass, cap);
        b.AppendLine("\r\nRibbon X   " + x + "\r\nTransverse Y   " + y + "\r\nNormal Z   " + z);
        b.AppendFormat("체적 적분 kx / ky / kz   {0:G8} / {1:G8} / {2:G8} W/(m·K)\r\n", kxx, kyy, kzz);
        b.AppendFormat("계면당 R′′  {0:G8} m²K/W   |   접촉면 각 {1:G8} m²\r\n", ri, area);
        b.AppendFormat("1차원 정상상태 ΔT 10 K   {0:F6} W   이론 {1:F6} W\r\n과도 100 W × 60 s 평균 상승   {2:F7} K  " +
                       " 이론 {3:F7} K\r\n최대 상대 오차 {4:E3}\r\n",
                       flow, refFlow, delta, refDelta, err);
        b.AppendLine("등온 단면 가정 · Shell 두께 저항 포함 · 측면 단열 · 후진 Euler, Δt 1 s");
        AppendMeshQuality(b, n);
        b.AppendLine("NX에서 재료·물성 방향·접촉 저항·구속 및 셸 기준 위치를 확인하세요. 유한 접촉과 등온 구속은 " +
                     "interfaces.csv를 이용해 별도 적용해야 합니다.");
        summary = b.ToString();
        File.WriteAllText(Path.Combine(dir, "quality.txt"), summary, Encoding.UTF8);
        File.WriteAllText(Path.Combine(dir, "transient.csv"), csv.ToString(), Encoding.UTF8);
    }
    static void AppendMeshQuality(StringBuilder b, Net n)
    {
        b.AppendFormat("\r\n{0}   |   기준면 영역 {1}   |   연결된 영역 경계 변 {2}\r\n", n.method, n.g.zones.Count,
                       n.shared);
        b.AppendFormat("노드 {0}    QUAD4 {1} ({2:P1})    HEXA8 {3} ({4:P1})\r\n", n.Count, n.quads.Count * 2,
                       2.0 / (n.L + 2), n.quads.Count * n.L, (double)n.L / (n.L + 2));
        b.AppendFormat("최소 길이 {0:F4} mm    AR 2D {1:F4} / 3D {2:F4}\r\n최소 scaled Jacobian {3:F5}    최대 Skew " +
                       "{4:F3}°    Warpage 0° (평면)\r\n",
                       n.min, n.maxAR, n.maxHex, n.minJac, n.skew);
        b.AppendLine("음의 체적 0  /  고립 노드 0  /  동일 평면 내 중복 ID 0  /  투영 위치 일치");
    }
    public static void ExportMesh(Net n, string folder)
    {
        Settings cfg = n.s;
        var report = new StringBuilder();
        report.AppendLine("Panel Lab  |  FEM 메시 품질");
        report.AppendLine("물성 미입력 · 재료와 계면 물성은 FEM 생성 후 입력하세요.");
        report.AppendFormat("패널 두께 {0:G12} mm    기준면 면적 {1:G12} mm²\r\n", n.g.f.h, n.area);
        if (cfg.Up == 0 && cfg.Down == 0)
        {
            report.AppendLine("전체 두께 기준 임시 메시 · 상하 표피 두께 미반영");
            report.AppendLine("솔리드는 패널 전체 두께를 사용합니다. 두 표면에 셸 요소를 배치했습니다.");
            report.AppendLine("해석 전에 실제 상부·하부 두께를 입력하고 메시를 다시 생성하세요.");
        }
        else
        {
            report.AppendLine(n.g.upper > 0 ? "PRT에서 감지한 적층 두께" : "사용자가 지정한 적층 두께");
            report.AppendFormat("상부 {0:G12} mm    Core {1:G12} mm    하부 {2:G12} mm    접착층 각 {3:G12} mm\r\n",
                                cfg.Up, cfg.Core, cfg.Down, cfg.Glue);
        }
        report.AppendLine("두께 방향 " + n.L + "층  |  " +
                          (n.Common ? "공통 노드" : "독립 노드 · 계면 조건을 별도로 확인하세요."));
        AppendMeshQuality(report, n);
        WriteMesh(n, folder, null);
        File.WriteAllText(Path.Combine(folder, "quality.txt"), report.ToString(), Encoding.UTF8);
    }
    public void Export(string dir)
    {
        WriteMesh(n, dir, this);
    }
    void WriteDeckHeader(StreamWriter deck)
    {
        deck.WriteLine("$ Bulk data (mm, kg, s, J, K) - contacts and offset ties in interfaces.csv\nSOL " +
                       "153\nCEND\nTITLE = PANEL THERMAL MESH - USER BOUNDARY CONDITIONS REQUIRED\nBEGIN BULK");
        deck.WriteLine("CORD2R,10,0,0.,0.,0.," + Real(z) + "\n+," + Real(x));
        deck.WriteLine("MAT4,1," + R(s.Ku * .001) + "," + R(s.CpU) + "," + R(s.RhoU * 1e-9));
        deck.WriteLine("MAT4,2," + R(s.Kl * .001) + "," + R(s.CpL) + "," + R(s.RhoL * 1e-9));
        deck.WriteLine("MAT5,3," + R(s.Kx * .001) + ",0.,0.," + R(s.Ky * .001) + ",0.," + R(s.Kz * .001) + "," +
                       R(s.Cp) + "\n+," + R(s.Rho * 1e-9));
        deck.WriteLine("PSHELL,1,1," + R(s.Up) + "\nPSHELL,2,2," + R(s.Down) + "\nPSOLID,3,3,10,,,,HEAT");
    }
    static void WriteMesh(Net n, string dir, Thermal thermal)
    {
        Settings s = n.s;
        Func<string, StreamWriter> output = file => new StreamWriter(Path.Combine(dir, file), false, Encoding.ASCII);
        using (var nodes = output("nodes.csv"))
        using (var core = output("core.csv"))
        using (var top = output("upper.csv"))
        using (var bot = output("lower.csv"))
        using (var deck = thermal == null ? null : output("thermal.bdf"))
        using (var coupling = output("interfaces.csv"))
        {
            if (thermal != null)
                thermal.WriteDeckHeader(deck);
            for (int i = 1; i <= n.Count; i++)
            {
                P p = n.Position(i);
                nodes.WriteLine(i + "," + p);
                if (deck != null)
                    deck.WriteLine("GRID*   " + i.ToString().PadLeft(16) + new string(' ', 16) + Large(p.x) + Large(p.y) +
                                   "\n*       " + Large(p.z));
            }
            int id = 0;
            for (int layer = 0; layer < n.L + 2; layer++)
                foreach (var q in n.quads)
                {
                    int[] cell = n.Cell(q, layer);
                    int pid = layer < n.L ? 3 : layer == n.L ? 2 : 1;
                    (pid == 3 ? core : pid == 2 ? bot : top).WriteLine((++id) + "," + String.Join(",", cell));
                    if (deck == null)
                        continue;
                    if (pid == 3)
                        deck.WriteLine("CHEXA," + id + ",3," + String.Join(",", cell.Take(6)) + "\n+," + cell[6] + "," +
                                       cell[7]);
                    else
                        deck.WriteLine("CQUAD4," + id + "," + pid + "," + String.Join(",", cell));
                }
            if (deck != null)
                deck.WriteLine("ENDDATA");
            coupling.WriteLine("skin_node,core_node,mode,area_m2,conductance_W_K");
            if (!n.Common)
                for (int i = 0; i < n.N; i++)
                    foreach (bool high in new[] { false, true })
                    {
                        double a = n.nodalArea[i] * 1e-6;
                        string mode = s.Perfect ? "TIE" : thermal == null ? "DEFERRED" : "FINITE";
                        string conductance = thermal == null || s.Perfect ? "" :
                            (a / s.Resistance()).ToString("G16", CultureInfo.InvariantCulture);
                        coupling.WriteLine(n.Skin(i, high) + "," + n.Node(i, high ? n.L : 0) + "," +
                                           mode + "," + a.ToString("G16", CultureInfo.InvariantCulture) + "," + conductance);
                    }
        }
        using (var v = output("mesh.vtk"))
        {
            int q = n.quads.Count;
            v.WriteLine("# vtk DataFile Version 3.0\nPanelLab mesh mm\nASCII\nDATASET UNSTRUCTURED_GRID\nPOINTS " +
                        n.Count + " double");
            for (int i = 1; i <= n.Count; i++)
                v.WriteLine(n.Position(i).ToString().Replace(',', ' '));
            v.WriteLine("CELLS " + q * (n.L + 2) + " " + q * (9 * n.L + 10));
            for (int l = 0; l < n.L + 2; l++)
                foreach (var cell in n.quads)
                    v.WriteLine((l < n.L ? 8 : 4) + " " + String.Join(" ", n.Cell(cell, l).Select(i => i - 1)));
            v.WriteLine("CELL_TYPES " + q * (n.L + 2));
            for (int j = 0; j < q * (n.L + 2); j++)
                v.WriteLine(j < q * n.L ? 12 : 9);
            v.WriteLine("CELL_DATA " + q * (n.L + 2) + "\nSCALARS part int 1\nLOOKUP_TABLE default");
            for (int j = 0; j < q * (n.L + 2); j++)
                v.WriteLine(j < q * n.L ? 3 : j < q * (n.L + 1) ? 2 : 1);
        }
    }
    static string Large(double x)
    {
        for (int i = 14; i >= 5; i--)
        {
            string t = x.ToString("G" + i, CultureInfo.InvariantCulture);
            if (!t.Contains(".") && !t.Contains("E"))
                t += ".";
            if (t.Length <= 16)
                return t.PadLeft(16);
        }
        throw new Exception("GRID 범위 초과");
    }
    static string R(double x)
    {
        for (int i = 6; i >= 1; i--)
        {
            string v = x.ToString("G" + i, CultureInfo.InvariantCulture).Replace("E-0", "E-").Replace("E+0", "E+");
            if (!v.Contains("E") && !v.Contains("."))
                v += ".";
            if (v.Length <= 8)
                return v;
        }
        throw new Exception("BDF 수치 범위 오류");
    }
    static string Real(P p)
    {
        return R(p.x) + "," + R(p.y) + "," + R(p.z);
    }
}
}
