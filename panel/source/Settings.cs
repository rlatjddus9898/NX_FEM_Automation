using System;
using System.ComponentModel;
using System.IO;
using System.Linq;
using System.Text;
using System.Globalization;
using System.Reflection;
namespace PanelCore
{
public enum Reference
{
    Inner,
    Mid,
    Outer
}
public enum HoleSelection
{
    Closed,
    Through,
    AllDrills,
    Fasteners
}
public class Settings
{
    const string A = "01  CAD · 형상 정리", B = "02  I_PRT · 분할 및 대상", C = "03  적층 구조  |  mm",
                 D = "04  메시  |  mm", E = "05  품질 허용치", F = "06  상부 Facesheet", G = "07  하부 Facesheet",
                 H = "08  Core · 등가 물성", I = "09  계면 · 각 접합면 기준", J = "10  실행 환경";
    [Category(A), DisplayName("홀 최대 지름·폭 (mm)")]
    public double AssyHole { get; set; }
    [Category(A), DisplayName("홀 메우기 범위"), Description("Closed는 B-Spline과 연결 평면을 포함한 닫힌 홀 전체, Through는 원형 관통 홀, AllDrills는 막힌 홀과 측면 홀 포함, Fasteners는 체결 표기·배열이 있는 관통 홀만 메웁니다.")]
    public HoleSelection HoleMode { get; set; }
    [Category(A), DisplayName("음각 최대 깊이 (mm)")]
    public double AssyText { get; set; }
    [Category(A), DisplayName("단차 최대 높이 (mm)"), Description("패널의 평행면에 적용합니다. 0이면 해제합니다. 창 사이의 면내 거리 제한 없이 내벽의 연장 평면 사이 수직거리를 비교합니다. 두 창은 유지합니다.")]
    public double AssyStep { get; set; }
    [Browsable(false), Category(A)]
    public string KeepFaces { get; set; }
    [Browsable(false), Category(A)]
    public string RemoveFaces { get; set; }
    [Category(A), DisplayName("원본 PRT Promote")]
    public bool Promote { get; set; }
    [Category(A), DisplayName("제외할 이름")]
    public string Exclusions { get; set; }
    [Category(B), DisplayName("외곽·단차 등 모든 면도 분할 도구로 사용")]
    public bool AllFaces { get; set; }
    [Browsable(false), Category(B), DisplayName("기존 I_PRT 개구부 분할")]
    public bool CutHoles { get; set; }
    [Category(B), DisplayName("외곽 자동 분할")]
    public bool CutOutline { get; set; }
    [Category(B), DisplayName("수동 분할선"),
     Description("로컬 시작점과 방향. 예시 100,0 0,1;0,80 1,0  |  전체 면 옵션을 끄면 내벽 분할에 추가합니다.")]
    public string Lines { get; set; }
    [Category(B), DisplayName("대상 Body ID"),
     Description("FEM 기준 Body를 지정합니다. 입력 예 B1,B2,B3. Split은 모든 Solid를 선택합니다.")]
    public string Bodies { get; set; }
    [Category(B), DisplayName("상하 방향 전환")]
    public bool Flip { get; set; }
    [Category(C), DisplayName("상부 두께"), Description("0은 실제 분리된 Body에서만 자동 인식합니다.")]
    public double Up { get; set; }
    [Category(C), DisplayName("하부 두께")]
    public double Down { get; set; }
    [Category(C), DisplayName("Core 두께 (0 자동)")]
    public double Core { get; set; }
    [Category(C), DisplayName("Shell 기준면")]
    public Reference Surface { get; set; }
    [Browsable(false), Category(D)]
    public double Size { get; set; }
    [Category(D), DisplayName("두께 방향 층 수")]
    public int Layers { get; set; }
    [Category(D), DisplayName("개구부 주변 크기")]
    public double Local { get; set; }
    [Category(D), DisplayName("장착면 크기")]
    public double Mount { get; set; }
    [Category(D), DisplayName("장착면 중심 및 반경"), Description("로컬 좌표 x,y,r 예시 100,200,50;300,200,30")]
    public string Sites { get; set; }
    [Category(D), DisplayName("성장률 (>1)")]
    public double Growth { get; set; }
    [Category(D), DisplayName("최소 모서리 길이")]
    public double MinSize { get; set; }
    [Category(D), DisplayName("분할 후 FEM 자동 생성")]
    public bool AutoFem { get; set; }
    [Browsable(false), Category(D)]
    public bool LargestMesh { get; set; }
    [Category(D), DisplayName("Mesh Mating"),
     Description("FEM 생성 시 NX Mesh Mating을 실행합니다. 빠른 FEM 생성에서는 항상 켭니다.")]
    public bool Mating { get; set; }
    [Category(E), DisplayName("QUAD 종횡비 상한")]
    public double QuadAR { get; set; }
    [Category(E), DisplayName("HEXA 종횡비 상한")]
    public double HexAR { get; set; }
    [Category(E), DisplayName("최소 scaled Jacobian")]
    public double Jac { get; set; }
    [Category(E), DisplayName("Skew 상한 (°)")]
    public double Skew { get; set; }
    [Category(E), DisplayName("Warpage 상한 (°)")]
    public double Warp { get; set; }
    [Category(F), DisplayName("재료명")]
    public string Upper { get; set; }
    [Category(F), DisplayName("밀도 (kg/m³)")]
    public double RhoU { get; set; }
    [Category(F), DisplayName("비열 (J/kg·K)")]
    public double CpU { get; set; }
    [Category(F), DisplayName("열전도율 (W/m·K)")]
    public double Ku { get; set; }
    [Category(G), DisplayName("재료명")]
    public string Lower { get; set; }
    [Category(G), DisplayName("밀도 (kg/m³)")]
    public double RhoL { get; set; }
    [Category(G), DisplayName("비열 (J/kg·K)")]
    public double CpL { get; set; }
    [Category(G), DisplayName("열전도율 (W/m·K)")]
    public double Kl { get; set; }
    [Category(H), DisplayName("등가 밀도 (kg/m³)")]
    public double Rho { get; set; }
    [Category(H), DisplayName("비열 (J/kg·K)")]
    public double Cp { get; set; }
    [Category(H), DisplayName("Kx · Ribbon (W/m·K)")]
    public double Kx { get; set; }
    [Category(H), DisplayName("Ky · Transverse (W/m·K)")]
    public double Ky { get; set; }
    [Category(H), DisplayName("Kz · 두께 (W/m·K)")]
    public double Kz { get; set; }
    [Category(H), DisplayName("Ribbon 각도 (°)"),
     Description("로컬 X에서 Z축 양의 방향으로 회전. 0도인 경우에도 직접 0을 입력하세요.")]
    public string Angle { get; set; }
    [Category(I), DisplayName("완전 열접촉")]
    public bool Perfect { get; set; }
    [Category(I), DisplayName("접착층 두께 (mm)")]
    public double Glue { get; set; }
    [Category(I), DisplayName("접착층 k (W/m·K)")]
    public double Kg { get; set; }
    [Category(I), DisplayName("추가 h (W/m²·K)")]
    public double Hc { get; set; }
    [Category(I), DisplayName("추가 R (m²·K/W)"), Description("h와 R을 모두 넣으면 각각의 저항을 직렬로 더합니다.")]
    public double Rc { get; set; }
    [Category(J), DisplayName("run_journal.exe 경로")]
    public string Runner { get; set; }
    [Category(J), DisplayName("ugraf.exe 경로")]
    public string Viewer { get; set; }
    [Browsable(false), Category(J), DisplayName("이전 버전 저장 폴더")]
    public string Folder { get; set; }
    internal const string ThermalSolver = "NX SPACE SYSTEMS THERMAL";
    // Consume legacy settings without allowing stale values to affect any job.
    [Category(J), DisplayName("NX Solver"), ReadOnly(true)]
    public string Solver { get { return ThermalSolver; } set {} }
    [Category(J), DisplayName("NX Analysis"), ReadOnly(true)]
    public string Analysis { get { return "Thermal"; } set {} }
    public Settings()
    {
        AutoFem = false;
        LargestMesh = AllFaces = Promote = CutHoles = CutOutline = Mating = Perfect = true;
        AssyHole = 25;
        HoleMode = HoleSelection.Closed;
        AssyText = .6;
        AssyStep = 10;
        Exclusions = "insert, 인서트, hscs, m3, m4, m5, m6, m7, m8, m9, m10, m11, m12, washer";
        Size = 20;
        Local = Mount = 12;
        MinSize = .2;
        Growth = 1.35;
        Layers = 1;
        QuadAR = 8;
        HexAR = 18;
        Jac = .15;
        Warp = 5;
        Skew = 75;
        KeepFaces = RemoveFaces = Upper = Lower = Lines = Bodies = Angle = Sites = Runner = Viewer = "";

        Folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "PanelLab");
    }
#if PANEL_TESTS
    public static Settings Sample()
    {
        return new Settings { Upper = "Al demo", Lower = "Al demo", Up = 1,    Down = 1,   RhoU = 2700, RhoL = 2700,
                              Ku = 167,          Kl = 167,          CpU = 900, CpL = 900,  Rho = 50,    Cp = 900,
                              Kx = 1.2,          Ky = .8,           Kz = 2.5,  Angle = "0" };
    }
#endif
    public static string HoleScopeLabel(HoleSelection mode)
    {
        switch (mode)
        {
            case HoleSelection.Closed: return "닫힌 홀 전체 (B-Spline·평면 포함)";
            case HoleSelection.Through: return "원형 관통 홀";
            case HoleSelection.AllDrills: return "원형 관통 홀 + 막힌 홀·측면 홀";
            case HoleSelection.Fasteners: return "체결 표기·배열이 있는 관통 홀만";
            default: throw new ArgumentOutOfRangeException("mode");
        }
    }
    public Settings Copy()
    {
        return (Settings)MemberwiseClone();
    }
    // Only the FEM tab owns mesh sizing. Keep the previous FEM choices
    // when applying CAD settings, including when the manual line is disabled.
    internal Settings WithIdealOptions(string exclusions,HoleSelection mode,string lines,bool allFaces,bool outline)
    {
        var updated=Copy();
        updated.Exclusions=exclusions;
        updated.HoleMode=mode;
        updated.Lines=lines.Trim();
        updated.AllFaces=allFaces;
        updated.CutHoles=true;
        updated.CutOutline=outline;
        updated.AutoFem=false;
        updated.CheckCad();
        return updated;
    }
    // Legacy CutHoles is retained for settings compatibility only.
    public Settings ForIdealization()
    {
        Settings copy = Copy();
        copy.CutHoles = true;
        return copy;
    }
    // Preserve dimensions and node topology, but never reuse thermal data in a mesh-only job.
    public Settings ForMesh()
    {
        Settings copy = Copy();
        copy.Upper = copy.Lower = copy.Angle = "";
        copy.RhoU = copy.RhoL = copy.Rho = copy.CpU = copy.CpL = copy.Cp = 0;
        copy.Ku = copy.Kl = copy.Kx = copy.Ky = copy.Kz = copy.Kg = copy.Hc = copy.Rc = 0;
        return copy;
    }
    public string Serialize(bool cad = false)
    {
        StringBuilder b = new StringBuilder();
        foreach (var p in GetType().GetProperties())
        {
            var c = (CategoryAttribute)Attribute.GetCustomAttribute(p, typeof(CategoryAttribute));
            if (cad && c.Category != A && c.Category != B)
                continue;
            b.AppendLine(p.Name + "=" + Convert.ToString(p.GetValue(this, null), CultureInfo.InvariantCulture));
        }
        return b.ToString();
    }
    public static Settings Load(string path)
    {
        return File.Exists(path) ? Parse(File.ReadAllText(path)) : new Settings();
    }
    public static Settings Parse(string text)
    {
        Settings s = new Settings();
        using (var reader = new StringReader((text ?? "").TrimStart(new[] { '\uFEFF' })))
        {
            string l;
            while ((l = reader.ReadLine()) != null)
            {
                int j = l.IndexOf('=');
                if (j < 1)
                    continue;
                var p = typeof(Settings).GetProperty(l.Substring(0, j));
                if (p != null)
                    p.SetValue(
                        s, TypeDescriptor.GetConverter(p.PropertyType).ConvertFromInvariantString(l.Substring(j + 1)),
                        null);
            }
        }
        return s;
    }
    public void CheckCad()
    {
        if (!Enum.IsDefined(typeof(HoleSelection), HoleMode))
            throw new Exception("홀 메우기 범위를 확인하세요.");
        foreach (var p in GetType().GetProperties().Where(t => t.PropertyType == typeof(string)))
            if (((string)p.GetValue(this, null) ?? "").IndexOfAny(new[] { '\r', '\n', '\0' }) >= 0)
                throw new Exception("설정은 한 줄로 입력하십시오. " + p.Name);
        foreach (var p in GetType().GetProperties())
            if (p.PropertyType == typeof(double))
            {
                double n = (double)p.GetValue(this, null);
                if (double.IsNaN(n) || double.IsInfinity(n) || n < 0)
                    throw new Exception("유효하지 않은 수치: " + p.Name);
            }

    }
    public double Resistance()
    {
        return (Glue > 0 ? Glue * .001 / Kg : 0) + (Hc > 0 ? 1 / Hc : 0) + Rc;
    }
    public double Radians()
    {
        double a;
        if (!double.TryParse(Angle, NumberStyles.Float, CultureInfo.InvariantCulture, out a) || double.IsInfinity(a) ||
            double.IsNaN(a))
            throw new Exception("Core Ribbon 각도를 직접 입력하십시오.");
        return a * Math.PI / 180;
    }
    internal void CheckGeometry(Design d, bool allowFullDepth)
    {
        CheckCad();
        if (Size <= 0 || MinSize <= 0 || Size < MinSize)
            throw new Exception("메시 크기를 확인하십시오.");
        d.f.Validate();
        if (new[] { d.f.h, d.upper, d.lower }.Any(v => Double.IsNaN(v) || Double.IsInfinity(v) || v < 0) ||
            (d.upper > 0) != (d.lower > 0))
            throw new Exception("패널 전체 두께와 상·하부 적층 형상을 확인하십시오.");
        if (d.upper > 0)
        {
            Up = d.upper;
            Down = d.lower;
            if (Glue > 0)
                throw new Exception("분리형 Body의 접합부에 추가 접착층 공간이 없습니다.");
        }
        // A monolithic part has no measurable skin thickness. The first mesh
        // spans both outer faces, without interpreting the skins as physical layers.
        bool fullDepth = allowFullDepth && Up == 0 && Down == 0 && Core == 0 && Glue == 0;
        if (!fullDepth && (Up <= 0 || Down <= 0))
            throw new Exception("단일 Body는 상부·하부 Facesheet 두께를 직접 입력해야 합니다.");
        double h = d.f.h - Up - Down - 2 * Glue;
        if (h <= 0 || (Core > 0 && Math.Abs(Core - h) > .0001))
            throw new Exception("전체 두께와 Shell + Core + 2 × 접착층 두께가 일치하지 않습니다.");
        Core = h;
        if (Perfect && Glue > 0)
            throw new Exception("접착층 두께가 있는 경우 완전 접촉을 해제하십시오.");
        if (!Enum.IsDefined(typeof(Reference), Surface) || Layers < 1 || Layers > 200 || Growth <= 1 ||
            Local < MinSize || Mount < MinSize || Jac > 1 || QuadAR < 1 || HexAR < 1 || Skew > 90)
            throw new Exception("메시 설정 / 품질 기준 범위 오류");
        if (!Mating && d.zones.Count > 1)
            throw new Exception("분리된 영역 간 Mesh Mating을 켜십시오.");
    }
    public void Check(Design d)
    {
        CheckGeometry(d, false);
        CheckMaterials();
    }
    public void CheckMaterials()
    {
        foreach (string field in new[] { Upper, Lower, Angle })
            if ((field ?? "").IndexOfAny(new[] { '\r', '\n', '\0' }) >= 0)
                throw new Exception("재료명과 각도는 한 줄로 입력하십시오.");
        if (new[] { Glue, Kg, Hc, Rc }.Any(v => Double.IsNaN(v) || Double.IsInfinity(v) || v < 0))
            throw new Exception("접착층과 계면에는 0 이상의 유효한 값을 입력하십시오.");
        if (Perfect && (Glue > 0 || Hc > 0 || Rc > 0))
            throw new Exception("완전 접촉과 유한 열저항을 중복 지정할 수 없습니다.");
        if (!Perfect && ((Glue > 0 && Kg <= 0) || Resistance() <= 0 || Double.IsInfinity(Resistance())))
            throw new Exception("접착층 열전도율과 계면 열저항을 확인하십시오.");
        if (new[] { RhoU, RhoL, Rho, CpU, CpL, Cp, Ku, Kl, Kx, Ky, Kz }
                .Any(v => Double.IsNaN(v) || Double.IsInfinity(v) || v <= 0) ||
            String.IsNullOrWhiteSpace(Upper) || String.IsNullOrWhiteSpace(Lower))
            throw new Exception("상·하부 재료와 Core 등가 물성을 빠짐없이 입력하십시오.");
        Radians();
    }
}
}
