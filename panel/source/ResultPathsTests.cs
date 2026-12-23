using System;
using System.IO;
using System.Linq;
namespace PanelCore
{
static class ResultPathsTests
{
    static void TestLegacy(Job job,string root)
    {
        string parent=Path.GetDirectoryName(job.Source);
        string legacy=Path.Combine(parent,"1_SCP_Assy_idealization");
        string other=Path.Combine(parent,"Other_idealization");
        string copy=Path.Combine(parent,"1_SCP_Assy_idealization.bak");
        foreach(string d in new[]{other,copy})
            File.WriteAllText(Path.Combine(Directory.CreateDirectory(d).FullName,"keep_i.prt"),"safe");
        string old=Directory.CreateDirectory(Path.Combine(legacy,"run_002","FEM_001")).FullName;
        File.WriteAllText(Path.Combine(legacy,".panellab-output"),"Panel Lab");
        string model=Path.Combine(legacy,"old_i.prt");
        File.WriteAllText(model,"old");
        File.SetAttributes(model,File.GetAttributes(model)|FileAttributes.ReadOnly);
        File.WriteAllText(Path.Combine(old,"old.fem"),"old");
        File.WriteAllText(Path.Combine(old,"fields.txt"),"log");
        string msg="";
        Action<string> report=s=>msg=s;
        var active=new[]{job.Source};
        ResultPaths.OnInput(Job.New(job.Source,true),active,report);
        Tests.Assert(msg=="" && File.Exists(model),"직접 입력은 정리 대상에서 제외");
        ResultPaths.OnInput(job,new[]{job.Source,model},report);
        Tests.Assert(msg.Contains("미완료") && File.Exists(model),"동시 입력 보호");
        ResultPaths.OnInput(job,active,report);
        Tests.Assert(msg.Contains("삭제 완료") && !Directory.Exists(legacy),"이전 결과 전체 삭제");
        msg="";
        ResultPaths.OnInput(job,active,report);
        Tests.Assert(msg=="" && !Directory.Exists(legacy),"반복 시 이전 폴더 재생성 없음");
        Directory.CreateDirectory(legacy);
        ResultPaths.OnInput(job,active,report);
        Tests.Assert(!Directory.Exists(legacy),"빈 폴더 정리");
        Directory.CreateDirectory(legacy);
        File.WriteAllText(Path.Combine(legacy,"design.prt"),"source");
        ResultPaths.OnInput(job,active,report);
        Tests.Assert(File.Exists(Path.Combine(legacy,"design.prt")) && msg.Contains("미완료"),"일치하는 이름의 다른 자료 보호");
        File.Delete(Path.Combine(legacy,"design.prt"));
        File.WriteAllText(Path.Combine(legacy,"panel_i.PRT"),"earlier version");
        ResultPaths.OnInput(job,active,report);
        Tests.Assert(!Directory.Exists(legacy) && File.ReadAllText(job.Source)=="assembly" &&
            File.ReadAllText(Path.Combine(other,"keep_i.prt"))=="safe" &&
            File.ReadAllText(Path.Combine(copy,"keep_i.prt"))=="safe","이전 I_PRT 정리와 다른 폴더 보존");
        if(Directory.Exists(root))Tests.Assert(File.ReadAllText(Path.Combine(root,"side_closure_panel_i.prt"))=="CAD1" &&
            File.ReadAllText(Path.Combine(root,"side_closure_panel_i.fem"))=="FEM" &&
            File.Exists(Path.Combine(root,"Panel.log")),"현재 결과 보존");
    }
    internal static void Run(string folder, Action<string> log)
    {
        string a=Directory.CreateDirectory(Path.Combine(folder,"출력 [1.2]")).FullName;
        string src=Path.Combine(a,"1_SCP_Assy.prt"), child=Path.Combine(a,"side_closure_panel.prt");
        File.WriteAllText(src,"assembly");File.WriteAllText(child,"unchanged");
        string root=Path.Combine(a,"1_SCP_Assy_i");
        string prt=Path.Combine(root,"side_closure_panel_i.prt"),fem=Path.Combine(root,"side_closure_panel_i.fem");
        string old=DataStore.PathName;
        for(int i=1;i<=2;i++)
        {
            ResultPaths.Start();
            string work="";
            try
            {
                var data=new DataStore();
                Tests.Assert(!data.Config.AutoFem && data.Config.LargestMesh && data.Jobs.Count==0,"새 세션의 자동 탐색 및 초기화");
                Job j=Job.New(src,false);
                TestLegacy(j,root);
                data.Jobs.Add(j);data.Save();
                Tests.Assert(!File.Exists(DataStore.PathName) && ResultPaths.Root(j)==root,"세션 상태 비저장");
                work=ResultPaths.Cad(j,true);
                Tests.Assert(!work.StartsWith(root) && (i>1 || !Directory.Exists(root)),"불러오기 결과 폴더 분리");
                ResultPaths.Begin(j);
                string scratch=Path.Combine(ResultPaths.Cad(j,false),"side_closure_panel_i.prt");
                File.WriteAllText(scratch,"CAD"+i);
                ResultPaths.Export(j,child,scratch);
                Tests.Assert(File.ReadAllText(prt)=="CAD"+i && (i>1 || !File.Exists(fem)),"이상화와 FEM 저장 분리");
                var target=Job.New(scratch,true);
                var flow=new SweepFlowTests.Sim{Work=prt};
                var r=flow.NativeSweep(target,true,0,false);
                Tests.Assert(!flow.Options.Contains("SweepHint="),"최초 생성 힌트 없음");
                Tests.Assert(r.FileName==fem && target.Fem==fem && r.Size==57 && !File.Exists(Path.ChangeExtension(prt,null)+"_thermal.fem") && ResultPaths.WorkingFem(target)!=Path.GetFileName(target.Fem),"실제 I_PRT 연결과 최대 크기");
                string saved=Path.Combine(ResultPaths.Layers(fem),"edited.fem");
                Directory.CreateDirectory(Path.GetDirectoryName(saved));
                File.WriteAllText(saved,"coated");
                string backup=saved+".bak";
                ResultPaths.Replace(saved,fem,backup);
                Tests.Assert(File.ReadAllText(backup)=="FEM" && File.ReadAllText(fem)=="coated","물성 저장과 임시 백업");
                flow.Fault="verify";
                Tests.Refuse(()=>flow.NativeSweep(target,true,0,false));
                Tests.Assert(File.ReadAllText(fem)=="coated","재열기 실패 시 이전 FEM 보존");
                flow.Fault="";
                flow.NativeSweep(target,true,0,false);
                Tests.Assert(flow.Options.Contains("SweepHint=57\r\n"),"검증된 최대 크기 재사용");
                target.CheckMesh();
                flow.NativeSweep(target,false,9.25,false);
                Tests.Assert(!flow.Options.Contains("SweepHint="),"수동 입력 우선");
                flow.NativeSweep(target,true,0,false);
                Tests.Assert(flow.Options.Contains("SweepHint=57\r\n"),"수동 크기를 자동 최댓값으로 사용하지 않음");
                var check=Path.Combine(work,"zero.tmp");
                File.WriteAllText(check,"");
                Tests.Refuse(()=>ResultPaths.Replace(check,fem,check+".bak"));
                target.CheckMesh();
                Tests.Assert(File.ReadAllText(fem)=="FEM" && File.ReadAllText(child)=="unchanged" &&
                  File.ReadAllText(src)=="assembly" && Directory.GetFileSystemEntries(root).Length==3 &&
                  File.Exists(Path.Combine(root,"Panel.log")),"실행 폴더 없이 고정 결과 덮어쓰기");
            }
            finally {ResultPaths.End();}
            Tests.Assert(!Directory.Exists(work) && File.Exists(prt) && File.Exists(fem) && old==DataStore.PathName,"임시 폴더 정리 및 결과 유지");
        }
        log("PASS  Legacy cleanup on source import, nested and read-only outputs, empty and unmarked folders, active inputs, unrelated and current outputs");
        log("PASS  Same-session verified auto hint, manual isolation, empty-stage refusal and atomic rollback");
        log("PASS  Panel 0.99.4 session reset, CAD only, separate maximum sweep, replacement, rollback and three output files");
    }
}
}
