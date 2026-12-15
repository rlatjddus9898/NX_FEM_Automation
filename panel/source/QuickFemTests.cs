using System;
using System.IO;

namespace PanelCore
{
internal static class QuickFemTests
{
    // Stub only the NX process. Use the real geometry, mesh, thermal export and job lifecycle.
    sealed class Simulation : Flow
    {
        public string Parent, Calls = "";
        public bool FailVerify, SkipMaterial;
        public Simulation(Settings options, string parent) : base(options, delegate {}) { Parent = parent; }
        public override void Run(string folder, string act, string src, string dst, bool direct = false, string plus = "")
        {
            Tests.Assert(plus.StartsWith("ReferenceDir=" + Parent + "\r\n"), "입력별 참조 폴더");
            Calls += act + " ";
            switch (act)
            {
                case "split":
                    File.WriteAllText(dst, "split");
                    File.WriteAllText(Path.Combine(folder, "split.bodies"), "B5");
                    break;
                case "read":
                    Fixtures.Make(1).Write(Path.Combine(folder, "read.boundary"));
                    break;
                case "derive":
                    File.WriteAllText(dst, "layers");
                    break;
                case "fem":
                    bool first = plus.Contains("MeshOnly=True\r\n");
                    Tests.Assert(first != File.Exists(Path.Combine(folder, "thermal.bdf")) &&
                                 File.Exists(Path.Combine(folder, "nodes.csv")) && !File.Exists(dst),
                                 "분리된 출력 및 기존 FEM 보호");
                    File.WriteAllText(dst, first ? "mesh" : "material");
                    if (!first && !SkipMaterial)
                        File.WriteAllText(Path.Combine(folder, "materials.applied"), "OK");
                    break;
                case "verify":
                    Tests.Assert(plus.Contains("WorkPart=") && plus.EndsWith("_layers.prt"), "FEM 연결 경로 전달");
                    if (FailVerify || !File.Exists(src)) throw new Exception("모의 재확인 실패");
                    break;
                default: throw new Exception(act);
            }
        }
    }

    public static void Run(string folder, Action<string> log)
    {
        Tests.Assert(Flow.RetryLoad("Direct", "Nested", false) && Flow.RetryLoad("Nested", "AsSaved", false)
                     && Flow.RetryLoad("Direct", "Previous", false) && !Flow.RetryLoad("AsSaved", "Nested", false)
                     && !Flow.RetryLoad("Nested", "Nested", false) && !Flow.RetryLoad("Direct", "Nested", true)
                     && !Flow.RetryLoad("Direct", "Unknown", false) && !Flow.RetryLoad("Previous", "AsSaved", false),
                     "로드 재시도 순서와 기존 파일 보호");
        log("PASS  로드 재시도 · 하위 폴더 / 저장 경로 / 중복 실행 차단 / 출력 보호");
        string a = Directory.CreateDirectory(Path.Combine(folder, "첫 패널")).FullName;
        string b = Directory.CreateDirectory(Path.Combine(folder, "두 번째")).FullName;
        string input = Path.Combine(a, "part_i.prt");
        File.WriteAllText(input, "source");
        Job j = Job.New(input, true);
        var cfg = new Settings { Bodies = "B1" };
        var flow = new Simulation(cfg, a);
        flow.QuickFem(j);
        string first = j.Fem, hash = j.FemHash;
        Tests.Assert(first == Path.Combine(a, "part_i.fem") && j.HasQuickMesh && !j.Approved &&
                     flow.Calls == "split read derive fem verify " && flow.s.Serialize() == cfg.Serialize() &&
                     Settings.Parse(j.QuickGeometry).Bodies == "B1" && !File.Exists(Path.Combine(j.Folder, "approved.txt")),
                     "승인 또는 물성 입력 없이 I_PRT에서 바로 생성");
        var mat = Settings.Sample();
        flow.SkipMaterial = true;
        Tests.Refuse(() => flow.QuickFem(j, mat));
        Tests.Assert(j.Fem == first && j.FemHash == hash, "물성 미적용 시 기존 FEM 보존");
        flow.SkipMaterial = false;
        flow.QuickFem(j, mat);
        Tests.Assert(j.Fem != first && Job.Version(first) == hash && j.HasQuickMesh &&
                     File.Exists(Path.Combine(j.Folder, "thermal.bdf")) && Settings.Parse(j.FEMConfig).Up == 1,
                     "물성 적용본 분리");
        string applied = j.Fem;
        flow.FailVerify = true;
        Tests.Refuse(() => flow.QuickFem(j));
        Tests.Assert(j.Fem == applied && Job.Version(first) == hash, "저장 검증 실패 시 기존 연결 유지");
        flow.FailVerify = false;
        File.AppendAllText(j.Fem, "changed");
        Tests.Refuse(() => flow.QuickFem(j, mat));
        flow.QuickFem(j);
        Tests.Assert(j.Fem != first && Job.Version(first) == hash, "기존 파일명 충돌 방지");
        File.AppendAllText(input, "changed");
        Tests.Refuse(() => flow.QuickFem(j));
        string source = Path.Combine(a, "panel.prt");
        File.WriteAllText(source, "master");
        j = Job.New(source, false);
        j.MasterHash = Job.Version(source);
        string other = Path.Combine(b, "part_i.prt");
        File.WriteAllText(other, "ideal");
        Tests.Assert(Flow.AssemblyIdeals(b).Length == 1, "단일 결과 자동 선택");
        File.WriteAllText(Path.Combine(b, "part.prt"), "original");
        File.WriteAllText(Path.Combine(b, "next_i.prt"), "next");
        File.WriteAllText(Path.Combine(b, "empty_i.prt"), "");
        Tests.Assert(Flow.AssemblyIdeals(b).Length == 2, "원본 사본과 빈 파일 제외");
        j.Attach(other);
        flow.Parent = b;
        flow.QuickFem(j);
        Tests.Assert(j.Fem == Path.Combine(b, "part_i.fem") && !j.Approved, "이상화 결과 폴더 변경");
        File.AppendAllText(source, "changed");
        Tests.Refuse(() => flow.QuickFem(j));
        log("PASS  FEM 생성 · NX 모의 실행 / 직접 및 이상화 입력 / 저장 검증 / 물성 적용 / 기존 결과 보존");
    }
}
}
