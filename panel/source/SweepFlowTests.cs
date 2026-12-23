using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Globalization;

namespace PanelCore
{
static class SweepFlowTests
{
    internal static void Cells(string folder,int count,double size)
    {
        var nodes=new StringBuilder();
        var cells=new StringBuilder();
        for(int i=0;i<count;i++)
        {
            cells.Append(i+1);
            for(int k=0;k<8;k++)
            {
                int id=i*8+k+1;
                nodes.AppendLine(id+","+(i+(k%4==1||k%4==2 ? 1 : 0))+","+((k/2)%2)+","+k/4);
                cells.Append(","+id);
            }
            cells.AppendLine();
        }
        File.WriteAllText(Path.Combine(folder,"nodes.csv"),nodes.ToString());
        File.WriteAllText(Path.Combine(folder,"core.csv"),cells.ToString());
        File.WriteAllText(Path.Combine(folder,"sweep-result.txt"),size.ToString("R",CultureInfo.InvariantCulture)+"|"+count+"|"+count*8+"|"+count);
        File.WriteAllText(Path.Combine(folder,"sweep-template.txt"),Flow.SweepSolver+"|Thermal");
        File.WriteAllText(Path.Combine(folder,"sweep-verified.txt"),"CAE|High|CommitMesh|"+
                          File.ReadAllText(Path.Combine(folder,"sweep-result.txt")));
    }
    internal sealed class Sim : Flow
    {
        public string Trace="", Fault="", Work="", Last="", Options="";
        public Sim() : base(new Settings { Bodies="B2", Mating=false, Solver="old" },delegate {}) {}
        public override void Run(string folder,string act,string src,string dst,bool direct=false,string plus="")
        {
            Trace+=act+" ";
            Tests.Assert(s.Bodies=="" && s.Mating && s.Solver==Flow.SweepSolver && s.Analysis=="Thermal" &&
                         direct && plus.Contains("NativeSweep=True") && plus.Contains("WorkPart="+Work+"\r\n"),"NX 3D 전체 바디 지정");
            if (act=="fem")
            {
                Options=plus;
                Tests.Assert(src==Work && !File.Exists(dst) && plus.Contains(s.LargestMesh ? "SweepSize=0\r\n" :
                    "SweepSize="+s.Size.ToString("R",CultureInfo.InvariantCulture)+"\r\n"),"I_PRT에 직접 연결");
                Tests.Assert(!String.Equals(Path.GetFileNameWithoutExtension(src),Path.GetFileNameWithoutExtension(dst),
                    StringComparison.OrdinalIgnoreCase),"I_PRT와 FEM의 기본 이름 분리");
                if (Fault=="base")
                {
                    Last=dst;
                    Fault="second";
                    throw new IOException("A part file with the same base name already exists");
                }
                if(Fault=="second")
                {
                    Tests.Assert(dst!=Last && Path.GetFileName(dst).StartsWith("PL_"),"NX 세션 기본 이름 충돌 회피");
                    Fault="";
                }
                Last=dst;
                File.WriteAllText(dst,"FEM");
                if (Fault=="906") { Fault=""; throw new IOException("NX 906"); }
                if (Fault=="stop") { stop=true; return; }
                Cells(folder,2,s.LargestMesh ? 57 : s.Size);
                return;
            }
            Tests.Assert(act=="verify" && src==Last && dst=="","독립 재열기");
            if (Fault=="verify") throw new Exception("재열기 오류");
            if (Fault=="signature") throw new Exception("Invalid signature found");
            if (Fault=="solver") File.WriteAllText(Path.Combine(folder,"sweep-template.txt"),"NX NASTRAN|Thermal");
            if (Fault=="elements") File.WriteAllText(Path.Combine(folder,"core.csv"),"");
            if (Fault=="size") Cells(folder,2,7.0);
            if (Fault=="fractional") Cells(folder,2,12.345);
            if (Fault=="proof") File.Delete(Path.Combine(folder,"sweep-verified.txt"));
            if (Fault=="stale") File.WriteAllText(Path.Combine(folder,"sweep-verified.txt"),"CAE|High|CommitMesh|20|5|40|5");
            File.WriteAllText(Path.Combine(folder,"nx-mating.txt"),Fault=="mate" ? "FALLBACK|0|err" : "VERIFIED|1|OK");
        }
    }
    public static void Run(string dir,Action<string> log)
    {
        string root=Directory.CreateDirectory(Path.Combine(dir,"swept")).FullName;
        string part=Path.Combine(root,"side 이력_i.prt"), first=Path.ChangeExtension(part,".fem");
        File.WriteAllText(part,"I_PRT");
        File.WriteAllText(first,"existing");
        string diagnostics=Directory.CreateDirectory(Path.Combine(root,"startup")).FullName;
        File.WriteAllText(Path.Combine(diagnostics,"fem.stdout.txt"),"NX Open\r\nInvalid signature found");
        string before=Flow.FailureDetail(diagnostics,"fem",1);
        Tests.Assert(before.Contains("시작 단계 기록 없음") && before.Contains("Invalid signature found") &&
                     !Flow.StorageTrailer(before) && !Flow.SameBaseNameError(before),"NX 시작 시 서명 오류 구분");
        File.WriteAllText(Path.Combine(diagnostics,"fem.stage"),"Session.GetSession");
        string during=Flow.FailureDetail(diagnostics,"fem",1);
        Tests.Assert(during.Contains("Session.GetSession") && !during.Contains("기록 없음") &&
                     Flow.SignatureError(during),"서명 오류의 실제 마지막 단계 보존");
        string snapshot=Path.Combine(diagnostics,"fem.stage");
        using(var monitor=Flow.OpenStage(snapshot))
        {
            File.WriteAllText(snapshot,"3D Swept Mesh · 바디별 연결과 HEXA8 품질 확인",Encoding.UTF8);
            Tests.Assert(Flow.ReadStage(snapshot).Contains("HEXA8"),"진행 표시 중 NX 갱신 허용");
        }
        using(var locked=new FileStream(snapshot,FileMode.Open,FileAccess.ReadWrite,FileShare.None))
        {
            Tests.Assert(Flow.ReadStage(snapshot)=="" &&
                Flow.FailureDetail(diagnostics,"fem",1).Contains("Invalid signature found"),"진행 표시 잠금 시 실제 실패 보존");
        }
        Tests.Assert(Flow.ReadStage(snapshot).Contains("HEXA8") &&
            Flow.ReadStage(Path.Combine(diagnostics,"missing.stage"))=="","잠금 해제 후 진행 표시 재개");
        log("PASS  Shared progress reader permits concurrent NX writes and preserves failure details under exclusive lock");
        var job=Job.New(part,true);
        var f=new Sim{Work=part};
        var check=f.NativeSweep(job,true,20,true);
        Tests.Assert(f.Trace=="fem verify " && check.Size==57 && check.Surface.HexCount==2 &&
                    !Directory.Exists(check.RunFolder) && job.Fem=="" && f.s.Solver==Flow.SweepSolver,"자동 NX 미리보기와 원본 분리");
        var result=f.NativeSweep(job,false,12.5,false);
        string saved=job.Fem;
        Tests.Assert(f.Trace=="fem verify fem verify " && result.Size==12.5 && saved!=first &&
                     File.ReadAllText(first)=="existing" && Path.GetDirectoryName(saved)==root &&
                     result.Surface.NodeCount==16 && job.MatingState=="VERIFIED","크기 조정 및 I_PRT 옆 저장");
        job.CheckMesh();
        foreach (string fault in new[]{"verify","signature","solver","elements","size","mate","stop","proof","stale"})
        {
            f.Fault=fault;
            Tests.Refuse(()=>f.NativeSweep(job,false,10,false));
            f.stop=false;
            Tests.Assert(job.Fem==saved && !File.Exists(f.Last) && File.Exists(f.Last+".incomplete"),"미검증 FEM 차단 · "+fault);
            job.CheckMesh();
        }
        f.Fault="fractional";
        Tests.Refuse(()=>f.NativeSweep(job,true,0,false));
        Tests.Assert(job.Fem==saved && !File.Exists(f.Last),"소수 자동 탐색 기록 거부와 이전 FEM 유지");
        f.Fault="906";
        f.Trace="";
        var next=f.NativeSweep(job,true,20,false);
        Tests.Assert(f.Trace=="fem fem verify " && job.Fem!=saved && File.Exists(saved) && next.Size==57,
                    "NX 906 새 세션 재시도 후 이전 결과 보존");
        string special=Path.Combine(root,"side_closure_panel_1[1.2]_i.prt");
        File.WriteAllText(special,"source");
        string prefix=Path.Combine(root,"side_closure_panel_1[1.2]_i_thermal");
        foreach(string ext in new[]{".PRT","_002.FEM","_003.sim","_004.afm","_005.fem.incomplete"})
            File.WriteAllText(prefix+ext,"keep");
        var alt=new Sim{Work=special};
        var other=Job.New(special,true);
        alt.NativeSweep(other,true,0,true);
        Tests.Assert(Path.GetFileName(alt.Last)==Path.GetFileName(prefix)+"_006.fem","미리보기 충돌 검사");
        alt.NativeSweep(other,true,0,false);
        Tests.Assert(other.Fem==prefix+"_006.fem" && File.ReadAllText(prefix+".PRT")=="keep" &&
            File.ReadAllText(prefix+"_002.FEM")=="keep","괄호와 소수점 유지 및 같은 이름 회피");
        alt.Trace="";alt.Fault="base";
        alt.NativeSweep(other,true,0,false);
        Tests.Assert(alt.Trace=="fem fem verify " && File.Exists(other.Fem),"로드된 NX 부품과 중복 시 새 이름 재실행");
        File.AppendAllText(part,"changed");
        f.Trace="";
        Tests.Refuse(()=>f.NativeSweep(job,true,1,false));
        Tests.Assert(f.Trace=="","변경된 I_PRT 차단");
        string native=File.ReadAllText(Flow.InstallJournal(root,"fem",true));
        Tests.Assert(native.StartsWith("#define PANEL_FEM\r\n#define PANEL_SWEEP\r\n"),"NX Swept 활성화");
        Tests.Assert(native.Contains("creator.UseBlankTemplate=false") && native.Contains("builder.CommitMesh()") &&
                     native.Contains("ConfigureSweepTable(fem,manager,builder,size)") &&
                     native.Contains("SetPolygonBodyResolutionOnFemBodies") && native.Contains("PurgeSweepMeshes(fem)") &&
                     !native.Contains("NodeElement"+ "Manager") && !native.Contains(".NodeElement"+"Mgr") &&
                     !native.Contains(".NewBase"+"Display(") && !native.Contains("uf.Sf."+"CreateFem("),
                     "FEM 저널은 CAE 템플릿, 폴리곤 재생성 및 형상 기반 CommitMesh만 사용");
        log("PASS  FEM 생성 창 · 임시 NX 결과 / 지정 크기 / 최대 자동 / 전체 바디 / 파일 보존 / 재열기 실패 및 906");
    }
}
}
