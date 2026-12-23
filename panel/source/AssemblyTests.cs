using System;
using System.Text;
using System.IO;
using System.Linq;
namespace PanelCore
{
internal static class AssemblyTests
{
    sealed class Sim:Flow
    {
        internal string calls="",fault="";
        internal Sim():base(new Settings(),delegate{}){}
        public override void Run(string folder,string act,string src,string dst,bool direct=false,string plus="")
        {
            calls+=act+" ";
            var script=File.ReadAllText(InstallJournal(folder,act));
            Tests.Assert(script.Contains("MapFemToAssemblyComponent") && script.Contains("AssemblyComponentForMappedFemOcc") &&
                script.Contains("AssyFemPart") && script.Contains("GetSolverAndAnalysisType") &&
                !script.Contains("__PANEL_RUN_DIRECTORY__") && !script.Contains("__ACTION__"),"VB 설치");
            var lines=File.ReadAllLines(Path.Combine(folder,"assembly.tsv"));
            Tests.Assert(lines.Length==2 && lines.Contains("A.prt\tA_i.fem\t2") && lines.Contains("deck.prt\tdeck_i_thermal.fem\t1"),"하위 FEM 매핑 명단");
            if(act=="afm")
            {
                Tests.Assert(plus.Contains("AssemblyMaster="+src+"\r\n") && Path.GetFileName(src)=="SCP_ASSY.prt" &&
                    Path.GetFileName(Path.GetDirectoryName(src))=="SCP_ASSY_i" && Path.GetFileName(dst)=="SCP_ASSY_i.afm" && !File.Exists(dst),"조립품 사본 연결");
                if(fault=="create")throw new IOException("creation");
                File.WriteAllText(dst,"mapped-" + fault);
            }
            else
            {
                Tests.Assert(act=="afmcheck" && Path.GetFileName(src)=="SCP_ASSY_i.afm" && Path.GetFileName(Path.GetDirectoryName(src))=="SCP_ASSY_i" && File.ReadAllText(src)=="mapped-"+fault,"최종 저장 경로에서만 재열기");
                if(fault=="reopen")throw new IOException("reopen");
                if(fault=="cancel")throw new OperationCanceledException();
                if(fault=="missing")lines=lines.Take(1).ToArray();
                if(fault=="wrong")lines[0]+="xxx";
            }
            File.WriteAllLines(Path.Combine(folder,act+".mapped"),lines);
        }
    }
    static string Row(int id,int parent,string part,string label="",string first="")
    {
        return String.Join(",",new[]{id.ToString(),parent.ToString(),"1","","","","","",part,label,first,"","","","","",""})+"\n";
    }
    internal static void Run(string root,Action<string> log)
    {
        var dir=Flow.Fresh(root,"SCP");
        var nested=Directory.CreateDirectory(Path.Combine(dir,"sub")).FullName;
        var top=Path.Combine(dir,"SCP_ASSY.prt");
        var sub=Path.Combine(nested,"B_Assy.prt");
        var a=Path.Combine(nested,"A.prt");
        var deck=Path.Combine(dir,"deck.prt");
        var bolt=Path.Combine(nested,"M3_bolt.prt");
        var skip=Path.Combine(dir,"other.prt");
        foreach(var f in new[]{top,sub,a,deck,bolt,skip})File.WriteAllText(f,"original "+f);
        var owner=Job.New(top,false);
        string ledger=owner.TreeLedger=Path.Combine(dir,"summary.csv");
        string csv=Row(1,0,top)+Row(2,1,sub)+Row(3,2,a)+Row(4,1,sub,"","2")+Row(5,1,deck)+Row(6,2,bolt,"제외")+
            Row(7,2,Path.Combine(dir,"INSERT.prt"),"하위 파일 없음");
        File.WriteAllText(ledger,csv);
        ResultPaths.Start();
        try
        {
            foreach(var stem in new[]{"1_SCP_Assy","패널 A.01 [1.2]","New_assembly","SCP_ASSY_i"})
            {
                string src=Path.Combine(dir,stem+".PRT");
                File.WriteAllText(src,"assembly");
                var sample=Job.New(src,false);
                File.WriteAllText(ledger,Row(1,0,src)+Row(2,1,a));
                var saved=AssemblyPlan.Read(sample,ledger);
                Tests.Assert(saved.Output==Path.Combine(dir,stem+"_i",stem+"_i.afm"),"조립품명 보존 · "+stem);
            }
            File.WriteAllText(ledger,csv);
            var transforms=Path.Combine(dir,"assembly-display.tsv");
            var legacy=AssemblyPlan.Read(owner,ledger);
            Tests.Assert(legacy.Members.All(x=>x.Poses.Count==0),"이전 목록의 좌표 추정 금지");
            File.WriteAllLines(transforms,new[]{
                "2\t100\t0\t0\t0\t1\t0\t-1\t0\t0\t0\t0\t1",
                "3\t2\t3\t4\t1\t0\t0\t0\t1\t0\t0\t0\t1",
                "4\t-50\t0\t0\t1\t0\t0\t0\t1\t0\t0\t0\t1",
                "5\t0\t0\t0\t1\t0\t0\t0\t1\t0\t0\t0\t1",
                "6\tNaN\t0\t0\t1\t0\t0\t0\t1\t0\t0\t0\t1"});
            var group=AssemblyPlan.Read(owner,ledger);
            var poses=group.Members.Single(x=>x.Source==a).Poses;
            Tests.Assert(poses.Count==2 && (poses[0].o-new P(97,2,4)).Len<1e-7 &&
                (poses[0].x-new P(0,1)).Len<1e-7 && (poses[1].o-new P(-48,3,4)).Len<1e-7 &&
                group.Members.Single(x=>x.Source==bolt).Poses.Count==0,"중첩 조립품 회전과 평행이동");
            
            Tests.Assert(group.Members.Count==4 && group.Missing.Contains("INSERT.prt") && group.Members.Single(x=>x.Source==a).Count==2,"중첩 조립품 중복 배치");
            group.CopyParts(delegate{},delegate{});
            string d=group.Folder;
            Tests.Assert(group.Output==Path.Combine(dir,"SCP_ASSY_i","SCP_ASSY_i.afm"),"최상위 조립품 이름과 AFM");
            string oldName=Path.Combine(d,"New_assembly.afm");
            File.WriteAllText(oldName,"legacy");
            Tests.Assert(Directory.GetFiles(d,"*.prt").Length==5 && File.Exists(Path.Combine(d,"M3_bolt.prt")) &&
                !File.Exists(Path.Combine(d,"other.prt")) && File.Exists(group.Master),"조립품, 하위 부품, 제외 부품만 복사");
            File.WriteAllText(Path.Combine(d,"A_i.fem"),"existing");
            File.WriteAllText(Path.Combine(d,"deck_i_thermal.fem"),"current");
            File.WriteAllText(Path.Combine(d,"B_Assy_other_i.fem"),"unrelated");
            group.Match();
            var grid=SweepSurface.FromCells(new[]{new P(0,0),new P(10,0),new P(10,15),new P(0,15),new P(0,0,1),
                new P(10,0,1),new P(10,15,1),new P(0,15,1)},new[]{new[]{0,1,2,3,4,5,6,7}});
            var display=AssemblyDisplay.Whole(group,x=>grid,()=>false);
            Tests.Assert(display.HexCount==3 && display.Vertices.Length==24 && display.Faces.Length==18 &&
                (display.Vertices[1]-new P(97,12,4)).Len<1e-7 &&
                (display.Vertices[9]-new P(-38,3,4)).Len<1e-7 &&
                display.Caption.Contains("3/3") && display.Vertices[16].Len==0,
                "조립품 표시 대상과 배치 수");
            Tests.Assert(AssemblyDisplay.Whole(group,x=>x.Source==a?grid:null,()=>false).Caption.Contains("2/3") &&
                AssemblyDisplay.Whole(group,x=>null,()=>false)==null,"일부 표시 수량과 빈 화면");
            Tests.Refuse(()=>AssemblyDisplay.Whole(group,x=>grid,()=>true));
            log("PASS  Assembly display · rotated nested placements, repeated components, partial data and no invented poses");
            var sim=new Sim();
            Tests.Assert(group.Mapped.Count()==2 && group.Mapped.Sum(x=>x.Count)==3,"정확한 이름 매핑");
            sim.fault="missing";Tests.Refuse(()=>sim.CreateAssembly(group));
            Tests.Assert(!File.Exists(group.Output),"최초 저장 검증 실패 철회");
            sim=new Sim();sim.CreateAssembly(group);
            Tests.Assert(sim.calls=="afm afmcheck " && File.ReadAllText(group.Output)=="mapped-","AFM 생성 및 재열기");
            foreach(var fault in new[]{"create","reopen","wrong","missing","cancel"})
            {
                sim.fault=fault;
                Tests.Refuse(()=>sim.CreateAssembly(group));
                Tests.Assert(File.ReadAllText(group.Output)=="mapped-","실패 시 이전 AFM 유지 · "+fault);
            }
            sim.fault="second";sim.CreateAssembly(group);
            Tests.Assert(File.ReadAllText(group.Output)=="mapped-second","재생성 교체");
            File.WriteAllText(Path.Combine(d,"A_i_thermal.fem"),"unknown");
            group.Match();group.Validate();
            Tests.Assert(group.Members.Single(x=>x.Source==a).Fem==Path.Combine(d,"A_i.fem"),"현재 이름 우선");
            sim.CreateAssembly(group);
            string more=Path.Combine(dir,"A.prt");
            File.WriteAllText(more,"wrong");
            File.WriteAllText(ledger,csv+Row(8,1,more));
            Tests.Refuse(()=>AssemblyPlan.Read(owner,ledger));
            File.WriteAllText(Path.Combine(d,"A.prt"),"user edit");
            Tests.Refuse(()=>group.CopyParts(delegate{},delegate{}));
            Tests.Assert(File.ReadAllText(Path.Combine(d,"A.prt"))=="user edit" &&
                File.ReadAllText(a)=="original "+a,"사용자 파일 보호");
            Tests.Assert(File.ReadAllText(oldName)=="legacy","이전 버전 AFM 보호");
            log("PASS  Assembly-derived AFM path, mixed case, Korean, spaces, dots, brackets, previous AFM preserved");
            log("PASS  Assembly PRT copy incl. hidden hardware, nested occurrences, exact FEM mapping, _i.fem priority, duplicate PRT rejection, AFM verification and rollback");
        }
        finally{ResultPaths.End();}
    }
}
}
