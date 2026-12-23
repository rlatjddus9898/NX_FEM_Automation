using System;
using System.IO;

namespace PanelCore
{
internal static class QuickFemTests
{
    // Replace only run_journal. Native creation must begin with an I_PRT,
    // never a prepared node/element table or a derived layered part.
    sealed class Simulation : Flow
    {
        public string Parent, Calls = "";
        public bool FailVerify, CorruptDuringCheck;
        public Action DuringVerify;
        public string MatingResult = "VERIFIED|3|저장 및 재열기";
        public int TrailerCount;
        public string FaultStage = "fem", FailedTarget, FailedRun;
        public Simulation(Settings options, string parent) : base(options, delegate {}) { Parent = parent; }
        public override void Run(string folder, string act, string src, string dst, bool direct = false, string plus = "")
        {
            Tests.Assert(direct && plus.StartsWith("ReferenceDir=" + Parent + "\r\n"), "입력별 참조 폴더");
            Calls += act + " ";
            if (act=="read")
            {
                Tests.Assert(dst=="" && File.Exists(src),"BDF 전용 형상 조회");
                Fixtures.Make(1).Write(Path.Combine(folder,"read.boundary"));
                return;
            }
            Tests.Assert((act=="fem" || act=="verify") && plus.Contains("NativeSweep=True\r\n") &&
                plus.Contains("MeshOnly=True\r\n") && !plus.Contains("FemRecovery=") &&
                s.Mating && s.Solver==SweepSolver && s.Bodies=="" && s.Upper=="",
                "전체 Solid용 3D Swept Mesh 전용 설정");
            if (act=="fem")
            {
                Tests.Assert(File.Exists(src) && plus.Contains("WorkPart="+src+"\r\n") &&
                    Path.GetDirectoryName(src)==Path.GetDirectoryName(dst) && !File.Exists(dst) &&
                    !File.Exists(Path.Combine(folder,"nodes.csv")) && !File.Exists(Path.Combine(folder,"core.csv")) &&
                    !File.Exists(Path.Combine(folder,"thermal.bdf")) && !File.Exists(Path.Combine(folder,"stale.txt")),
                    "NX 생성 전 파일 격리 및 I_PRT 옆 출력");
                File.WriteAllText(dst,"swept mesh");
            }
            if (act==FaultStage && TrailerCount>0)
            {
                --TrailerCount;
                FailedTarget=act=="verify" ? src : dst;
                FailedRun=folder;
                File.WriteAllText(Path.Combine(folder,"stale.txt"),"previous attempt");
                throw new Exception(act=="fem" ? "3D Swept Mesh · NX 906" :
                    "NX 905 · Invalid trailer found in Storage Manager block");
            }
            if (act=="fem")
            {
                SweepFlowTests.Cells(folder,3,s.LargestMesh ? 40 : s.Size);
                return;
            }
            Tests.Assert(File.Exists(src) && dst=="","FEM 저장 후 검증");
            if (MatingResult!=null) File.WriteAllText(Path.Combine(folder,"nx-mating.txt"),MatingResult);
            if (CorruptDuringCheck) File.AppendAllText(src,"unexpected");
            if (DuringVerify!=null) DuringVerify();
            if (FailVerify) throw new Exception("모의 재확인 실패");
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
        string a=Directory.CreateDirectory(Path.Combine(folder,"첫 패널")).FullName;
        string b=Directory.CreateDirectory(Path.Combine(folder,"두 번째")).FullName;
        string input=Path.Combine(a,"part_i.prt");
        File.WriteAllText(input,"source");
        Job j=Job.New(input,true);
        var cfg=Settings.Sample();
        cfg.Bodies="B1";
        var flow=new Simulation(cfg,a);
        Tests.Refuse(()=>flow.Fem(j,true));
        Tests.Refuse(()=>flow.Fem(j,false));
        Tests.Assert(flow.Calls=="","승인 없는 일괄 작업 차단");
        flow.QuickFem(j);
        string first=j.Fem, hash=j.FemHash;
        Tests.Assert(first==Path.Combine(a,"part_i_thermal.fem") && j.HasQuickMesh && !j.Approved &&
                     flow.Calls=="fem verify " && flow.s.Serialize()==cfg.Serialize() &&
                     Settings.Parse(j.QuickGeometry).Bodies=="" && j.FEMConfig.Contains("NativeSweep=True"),
                     "I_PRT에서 직접 전체 Solid 3D Swept Mesh 생성");
        Tests.Assert(j.MatingState=="VERIFIED" && File.ReadAllText(j.Report).Contains("Mesh Mating 3개"),
                     "NX 접합 재검증");
        foreach (var incomplete in new string[]{null,"CREATED|1|미검증","VERIFIED|0|누락","DISABLED|0|꺼짐","FALLBACK|0|오류"})
        {
            flow.MatingResult=incomplete;
            Tests.Refuse(()=>flow.QuickFem(j));
            Tests.Assert(j.Fem==first && j.FemHash==hash,"미검증 접합 결과 격리");
        }
        flow.MatingResult="VERIFIED|3|저장 및 재열기";
        flow.Calls="";
        Tests.Refuse(()=>flow.ExportMaterials(j,new Settings()));
        Tests.Assert(flow.Calls=="" && j.Fem==first && j.FemHash==hash,"불완전한 물성 입력 차단");
        string oldFolder=j.Folder, oldReport=j.Report, oldSettings=j.FEMConfig;
        string export=flow.ExportMaterials(j,Settings.Sample());
        Tests.Assert(flow.Calls=="read " && File.Exists(Path.Combine(export,"thermal.bdf")) &&
                     Settings.Load(Path.Combine(export,"materials.txt")).Up==1 &&
                     Directory.GetFiles(export,"*.fem").Length==0 && oldSettings==j.FEMConfig &&
                     j.Fem==first && Job.Version(first)==hash && j.Folder==oldFolder && j.Report==oldReport,
                     "물성 파일 독립 계산 및 NX FEM 연결 보존");
        j.CheckMesh();
        j.Approve(cfg);
        Fixtures.Make(1).Write(input+".panel-boundary");
        File.WriteAllLines(input+".panel-ok",new[]{Job.Version(input),"B1",Job.Version(input+".panel-boundary")});
        flow.Calls="";
        flow.Fem(j,false);
        Tests.Assert(flow.Calls=="" && j.Approved && j.Fem==first && j.Folder==oldFolder &&
                     Directory.GetDirectories(a,"Thermal_BDF_*").Length==2,"저장된 경계의 BDF 검증은 NX 호출 없음");
        flow.DuringVerify=delegate { j.Approval=""; };
        Tests.Refuse(()=>flow.Fem(j,true));
        Tests.Assert(flow.Calls=="fem verify " && j.Fem==first && Job.Version(first)==hash,"처리 중 승인 취소 시 새 결과 연결 차단");
        j.Approve(cfg);
        flow.DuringVerify=null;
        flow.Calls="";
        flow.Fem(j,true);
        Tests.Assert(flow.Calls=="fem verify " && j.Approved && j.Fem!=first && Job.Version(first)==hash,
                     "승인된 입력의 일괄 처리도 같은 Swept Mesh 경로 사용");
        string applied=j.Fem;
        flow.FailVerify=true;
        Tests.Refuse(()=>flow.QuickFem(j));
        Tests.Assert(j.Fem==applied && Job.Version(first)==hash,"저장 검증 실패 시 기존 연결 유지");
        flow.FailVerify=false;
        File.AppendAllText(j.Fem,"changed");
        Tests.Refuse(()=>flow.ExportMaterials(j,Settings.Sample()));
        flow.QuickFem(j);
        Tests.Assert(j.Fem!=first && j.Fem!=applied && Job.Version(first)==hash,"기존 파일명 충돌 방지");
        File.AppendAllText(input,"changed");
        Tests.Refuse(()=>flow.QuickFem(j));
        string source=Path.Combine(a,"panel.prt");
        File.WriteAllText(source,"master");
        j=Job.New(source,false);
        j.MasterHash=Job.Version(source);
        string other=Path.Combine(b,"part_i.prt");
        File.WriteAllText(other,"ideal");
        Tests.Assert(Flow.AssemblyIdeals(b).Length==1,"단일 결과 자동 선택");
        File.WriteAllText(Path.Combine(b,"part.prt"),"original");
        File.WriteAllText(Path.Combine(b,"next_i.prt"),"next");
        File.WriteAllText(Path.Combine(b,"empty_i.prt"),"");
        Tests.Assert(Flow.AssemblyIdeals(b).Length==2,"원본 사본과 빈 파일 제외");
        j.Attach(other);
        flow.Parent=b;
        flow.QuickFem(j);
        Tests.Assert(j.Fem==Path.Combine(b,"part_i_thermal.fem") && !j.Approved,"이상화 결과 폴더 변경");
        Tests.Assert(Flow.StorageTrailer("invalid trailer found in storage manger block") &&
                     Flow.StorageTrailer("PANEL_CORE 요소 생성 1–128/1360 · NX 906") &&
                     !Flow.StorageTrailer("NX 9061") && !Flow.StorageTrailer("EID=906") &&
                     !Flow.StorageTrailer("License is not available"),"Storage Manager 재시도 판정");
        foreach (string stage in new[]{"fem","verify"})
        {
            flow.FaultStage=stage;
            flow.TrailerCount=1;
            flow.Calls="";
            flow.QuickFem(j);
            Tests.Assert(flow.Calls=="fem "+(stage=="verify" ? "verify " : "")+"fem verify " &&
                File.Exists(j.Fem) && File.Exists(flow.FailedTarget+".incomplete") && !File.Exists(flow.FailedTarget) &&
                File.Exists(Path.Combine(flow.FailedRun,"failure.txt")) && j.Folder!=flow.FailedRun && j.HasQuickMesh &&
                !File.Exists(Path.Combine(j.Folder,"panel_mesh.unv")),
                "최초 실패 FEM 분리 · 새 NX 세션에서 동일한 빌더로 재생성");
        }
        string previous=j.Fem;
        string h=j.FemHash;
        flow.FaultStage="fem";
        flow.TrailerCount=2;
        flow.Calls="";
        Tests.Refuse(()=>flow.QuickFem(j));
        Tests.Assert(flow.Calls=="fem fem " && j.Fem==previous && Job.Version(j.Fem)==h &&
                     File.ReadAllText(Path.Combine(j.LastFemFolder,"failure.txt")).Contains("NX 906") &&
                     !File.Exists(Path.Combine(j.LastFemFolder,"panel_mesh.unv")),
                     "저장 오류 반복 시 한 번만 재시도 · 기존 결과 유지");
        flow.CorruptDuringCheck=true;
        flow.Calls="";
        Tests.Refuse(()=>flow.QuickFem(j));
        Tests.Assert(flow.Calls=="fem verify " && j.Fem==previous && Job.Version(previous)==h,
                     "재열기 중 파일 변경 차단");
        flow.CorruptDuringCheck=false;
        log("PASS  Storage Manager 오류 모의 시험 · 생성 / 재열기 / 새 NX 세션 재시도 / 실패 결과 격리");
        File.AppendAllText(source,"changed");
        Tests.Refuse(()=>flow.QuickFem(j));
        log("PASS  FEM 생성 · 직접 입력 및 승인 일괄 처리 / NX Swept Mesh / 별도 열해석 BDF / 기존 결과 보존");
    }
}
}
