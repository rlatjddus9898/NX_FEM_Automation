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
public class Settings
{
    const string A = "01  CAD · 형상 정리", B = "02  CAD · 분할 및 대상", C = "03  적층 구조  |  mm",
                 D = "04  메시  |  mm", E = "05  품질 허용치", F = "06  상부 Facesheet", G = "07  하부 Facesheet",
                 H = "08  Core · 등가 물성", I = "09  계면 · 각 접합면 기준", J = "10  실행 환경";
    [Category(A), DisplayName("NX ASSY 3.7.7 사용"),
     Description("NX Open Python에서 원본 연결과 형상 변경을 검증합니다. 끄면 이전 C# 방식으로 실행합니다.")]
    public bool UseAssy37 { get; set; }
    [Category(A), DisplayName("체결 홀 메우기"),
     Description("체결 이름 또는 직접 지정한 홀을 처리합니다. ASSY에서는 카운터보어와 카운터싱크의 최대 지름을 검사합니다.")]
    public bool Holes { get; set; }
    [Category(A), DisplayName("미지정 원형 관통 홀도 메우기"),
     Description("NX ASSY 전용. 기본값은 보존입니다. 켜기 전에 장착부와 열전달부의 보호 면 ID를 지정하세요.")]
    public bool AutoRoundHoles { get; set; }
    [Category(A), DisplayName("최대 홀 직경 (mm)")]
    public double MaxHole { get; set; }
    [Category(A), DisplayName("블렌드 / 필렛 제거")]
    public bool Blends { get; set; }
    [Category(A), DisplayName("최대 필렛 반경 (mm)")]
    public double MaxBlend { get; set; }
    [Category(A), DisplayName("각인 제거"),
     Description("NX ASSY는 같은 평면의 음각 문자군을 검사합니다. 단독 가는 홈은 이름 또는 각인 면 ID가 필요합니다.")]
    public bool Engrave { get; set; }
    [Category(A), DisplayName("최대 음각 깊이 (mm)"), Description("NX ASSY 전용. 기본값 0.6 mm입니다.")]
    public double MaxEngrave { get; set; }
    [Category(A), DisplayName("조립 단차 통합")]
    public bool Steps { get; set; }
    [Category(A), DisplayName("최대 단차 (mm)")]
    public double MaxStep { get; set; }
    [Category(A), DisplayName("제거할 면 ID"),
     Description("분석 로그의 B1F5,B1F6 형식으로 입력합니다. 위 기능별 허용 범위를 지킵니다.")]
    public string Remove { get; set; }
    [Category(A), DisplayName("각인 면 ID"), Description("작은 각인의 밑면과 벽을 모두 선택합니다. 예시 B1F10,B1F11")]
    public string Marks { get; set; }
    [Category(A), DisplayName("보호할 면 ID")]
    public string Keep { get; set; }
    [Category(B), DisplayName("개구부 자동 분할")]
    public bool CutHoles { get; set; }
    [Category(B), DisplayName("외곽 자동 분할")]
    public bool CutOutline { get; set; }
    [Category(B), DisplayName("수동 분할선"),
     Description("로컬 시작점과 방향. 예시 100,0 0,1;0,80 1,0  |  자동 분할을 꺼서 교체할 수 있습니다.")]
    public string Lines { get; set; }
    [Category(B), DisplayName("대상 Body ID"),
     Description("공란은 자동 선택. 입력 예 B1,B2,B3. 직접 가져온 I_PRT에서는 분할된 전체 Body를 선택합니다.")]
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
    [Category(D), DisplayName("목표 크기")]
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
    [Category(D), DisplayName("Mesh Mating"),
     Description("공통 노드로 구현하며 꺼진 경우에는 분리된 다중 영역을 차단합니다.")]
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
    [Category(J), DisplayName("결과 폴더")]
    public string Folder { get; set; }
    [Category(J), DisplayName("NX Solver")]
    public string Solver { get; set; }
    [Category(J), DisplayName("NX Analysis")]
    public string Analysis { get; set; }
    public Settings()
    {
        UseAssy37 = Holes = Blends = Engrave = Steps = CutHoles = CutOutline = Mating = Perfect = true;
        MaxEngrave = .6;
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
        MaxHole = 25;
        MaxStep = 5;
        MaxBlend = 2;
        Upper = Lower = Lines = Bodies = Remove = Keep = Marks = Angle = Sites = Runner = Viewer = "";
        Solver = "NX NASTRAN";
        Analysis = "Thermal";
        Folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "PanelLab");
    }
    public static Settings Sample()
    {
        return new Settings { Upper = "Al demo", Lower = "Al demo", Up = 1,    Down = 1,   RhoU = 2700, RhoL = 2700,
                              Ku = 167,          Kl = 167,          CpU = 900, CpL = 900,  Rho = 50,    Cp = 900,
                              Kx = 1.2,          Ky = .8,           Kz = 2.5,  Angle = "0" };
    }
    public Settings Copy()
    {
        return (Settings)MemberwiseClone();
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
        Settings s = new Settings();
        if (File.Exists(path))
            foreach (string l in File.ReadAllLines(path))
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
        return s;
    }
    public void CheckCad()
    {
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
        if (Size <= 0 || MinSize <= 0 || Size < MinSize || (Holes && MaxHole <= 0) ||
            (Steps && MaxStep <= 0) || (UseAssy37 && Engrave && MaxEngrave <= 0) || (Blends && MaxBlend <= 0))
            throw new Exception("목표 크기와 사용 중인 형상 정리 항목의 상한은 양수여야 합니다.");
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
    public void Check(Design d)
    {
        CheckCad();
        if (d.upper > 0)
        {
            Up = d.upper;
            Down = d.lower;
            if (Glue > 0)
                throw new Exception("분리형 Body의 접합부에 추가 접착층 공간이 없습니다.");
        }
        if (Up <= 0 || Down <= 0)
            throw new Exception("단일 Body는 상부·하부 Facesheet 두께를 직접 입력해야 합니다.");
        double h = d.f.h - Up - Down - 2 * Glue;
        if (h <= 0 || (Core > 0 && Math.Abs(Core - h) > .0001))
            throw new Exception("전체 두께와 Shell + Core + 2 × 접착층 두께가 일치하지 않습니다.");
        Core = h;
        if (Perfect && (Glue > 0 || Hc > 0 || Rc > 0))
            throw new Exception("완전 접촉과 유한 열저항을 중복 지정할 수 없습니다.");
        if (!Perfect && ((Glue > 0 && Kg <= 0) || Resistance() <= 0))
            throw new Exception("접착층 열전도율과 계면 열저항을 확인하십시오.");
        if (new[] { RhoU, RhoL, Rho, CpU, CpL, Cp, Ku, Kl, Kx, Ky, Kz }.Min() <= 0 ||
            String.IsNullOrWhiteSpace(Upper) || String.IsNullOrWhiteSpace(Lower))
            throw new Exception("상·하부 재료와 Core 등가 물성을 빠짐없이 입력하십시오.");
        Radians();
        if (Layers < 1 || Layers > 200 || Growth <= 1 || Local < MinSize || Mount < MinSize || Jac > 1 || QuadAR < 1 ||
            HexAR < 1 || Skew > 90)
            throw new Exception("메시 설정 / 품질 기준 범위 오류");
        if (!Mating && d.zones.Count > 1)
            throw new Exception("분리된 영역 간 Mesh Mating을 켜십시오.");
    }
}
}
