using System;
using System.IO;
using System.Linq;

namespace PanelCore
{
internal static class MeshOnlyTests
{
    static string Export(string folder, string name, Net n)
    {
        string dir = Path.Combine(folder, name);
        Directory.CreateDirectory(dir);
        Thermal.ExportMesh(n, dir);
        Tests.Assert(!File.Exists(Path.Combine(dir, "thermal.bdf")) &&
                     !File.Exists(Path.Combine(dir, "transient.csv")), "물성 입력 전 열해석 파일 생성 차단");
        Tests.Assert(File.ReadLines(Path.Combine(dir, "nodes.csv")).Count() == n.Count &&
                     File.ReadLines(Path.Combine(dir, "core.csv")).Count() == n.quads.Count * n.L &&
                     File.ReadLines(Path.Combine(dir, "upper.csv")).Count() == n.quads.Count &&
                     File.ReadLines(Path.Combine(dir, "lower.csv")).Count() == n.quads.Count &&
                     new FileInfo(Path.Combine(dir, "mesh.vtk")).Length > 0, "메시 절점과 요소 내보내기");
        string report = File.ReadAllText(Path.Combine(dir, "quality.txt"));
        Tests.Assert(report.Contains("물성 미입력") && report.Contains("HEXA8") &&
                     !report.Contains("열용량"), "메시 품질 보고서");
        return report;
    }

    public static void Run(string folder, Action<string> log)
    {
        Action<string> quiet = delegate {};
        var input = new Settings();
        Design flat = Fixtures.Make(1);
        Net full = Net.Build(flat, input, quiet, true);
        Tests.Assert(input.Core == 0 && full.s.Up == 0 && full.s.Down == 0 && full.s.Core == flat.f.h &&
                     full.Common && full.Position(full.Skin(0, false)).z == 0 &&
                     full.Position(full.Skin(0, true)).z == flat.f.h, "단일 솔리드 양면과 전체 두께");
        Tests.Assert(Export(folder, "full_depth", full).Contains("표피 두께 미반영"), "임시 메시 안내");
        Tests.Refuse(() => Net.Build(flat, input, quiet));
        Tests.Refuse(() => Net.Build(flat, new Settings { Up = 1 }, quiet, true));
        Tests.Refuse(() => Net.Build(flat, new Settings { Core = 28 }, quiet, true));
        Tests.Refuse(() => Net.Build(flat, new Settings { Up = 20, Down = 10 }, quiet, true));
        Tests.Refuse(() => Net.Build(flat, new Settings { Layers = 0 }, quiet, true));
        Tests.Refuse(() => Net.Build(flat, new Settings { Size = Double.NaN }, quiet, true));

        Design layered = Fixtures.Make(9);
        layered.upper = 2;
        Net detected = Net.Build(layered, input, quiet, true);
        Tests.Assert(detected.s.Up == 2 && detected.s.Down == 1 && detected.s.Core == 27 &&
                     detected.Position(detected.Skin(0, false)).z == 1 &&
                     detected.Position(detected.Skin(0, true)).z == 28, "비대칭 PRT 적층 두께");
        Tests.Assert(Export(folder, "detected", detected).Contains("PRT에서 감지"), "적층 감지 안내");
        Tests.Refuse(() => Net.Build(layered, input, quiet));

        var old = Settings.Sample();
        old.Perfect = false;
        old.Glue = .1;
        old.Kg = .2;
        old.Angle = "invalid";
        Net separated = Net.Build(flat, old, quiet, true);
        Tests.Assert(!separated.Common && Math.Abs(separated.s.Core - 27.8) < 1e-8 &&
                     separated.s.Kg == 0 && separated.s.Upper == "" && separated.s.Kz == 0 &&
                     old.Kg == .2 && old.Kz > 0, "재료값 격리 및 원래 설정 보존");
        Export(folder, "separated", separated);
        var pairs = File.ReadLines(Path.Combine(folder, "separated", "interfaces.csv")).Skip(1).ToArray();
        Tests.Assert(pairs.Length == separated.N * 2 &&
                     pairs.All(row => row.Contains(",DEFERRED,") && row.EndsWith(",")), "계면 열컨덕턴스 미지정");
        Tests.Refuse(() => Net.Build(flat, old, quiet));
        var saved = Settings.Sample();
        saved.Up = saved.Down = 0;
        saved.Upper = "test=A";
        Settings restored = Settings.Parse("\uFEFF" + saved.Serialize());
        Tests.Assert(restored.Serialize() == saved.Serialize(), "저장된 FEM 설정 복원");
        restored.CheckMaterials();
        Tests.Refuse(() => restored.Check(flat));
        Tests.Refuse(() => input.CheckMaterials());
        restored.Kx = Double.NaN;
        Tests.Refuse(() => restored.CheckMaterials());
        log("PASS  물성 분리 · 전체 두께 / 적층 감지 / 형상 범위 / 메시 내보내기 / 열해석 입력 분리");
    }
}
}
