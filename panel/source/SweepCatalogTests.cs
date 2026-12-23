using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Xml.Serialization;

namespace PanelCore
{
internal static class SweepCatalogTests
{
    static string Write(string dir, string name)
    {
        Directory.CreateDirectory(dir);
        string path=Path.Combine(dir,name);
        File.WriteAllText(path,name);
        return path;
    }

    static string Panel(string dir)
    {
        string file=Write(dir,"panel_i.prt");
        string boundary=Write(dir,"panel_i.prt.panel-boundary");
        File.WriteAllLines(file+".panel-ok",new[]{Job.Version(file),"B1,B2",Job.Version(boundary)});
        return file;
    }
    static string Row(int id,int parent,string source,string output,string first="")
    {
        return String.Join(",",new[]{id.ToString(),parent.ToString(),"1","top","instance","slot"+id,
            Path.GetFileName(source),"일반",source,"완료",first,"0","0","0",output,"",""});
    }
    static Job OpenAgain(Job job)
    {
        var xml=new XmlSerializer(typeof(Job));
        using (var buffer=new MemoryStream())
        {
            xml.Serialize(buffer,job);
            buffer.Position=0;
            return (Job)xml.Deserialize(buffer);
        }
    }
    internal static void Run(string root,Action<string> log)
    {
        var dir=Flow.Fresh(root,"FEM목록");
        string a=Path.Combine(dir,"A"), b=Path.Combine(dir,"B");
        string master=Write(dir,"SCP_ASSY.prt");
        string sub=Write(dir,"sub.prt"), plateA=Write(a,"panel.prt"), plateB=Write(b,"panel.prt");
        string oa=Panel(a), ob=Panel(b), na=Write(a,"BRACKET_i.prt"), nb=Write(b,"unverified_i.prt");
        string mystery=Panel(Path.Combine(dir,"unrelated"));
        string cad=Write(b,"cad_i.prt");
        File.WriteAllText(na+".panel-nonpanel","");
        File.WriteAllText(nb+".panel-pending","");
        File.WriteAllText(cad+".panel-cad-only","소형 바디");
        var owner=Job.New(master,false);
        owner.AssemblyOutput=dir;
        Tests.Assert(!SweepCatalog.HasReady(new Job[0]) && !SweepCatalog.HasReady(new[]{owner}),
                     "원본과 빈 결과 폴더만 있으면 FEM 비활성");
        Tests.Assert(!SweepCatalog.HasReady(new[]{Job.New(nb,true),Job.New(na,true),Job.New(cad,true)}),
                     "제외, 검증 대기, CAD 보존본만 있는 경우 FEM 비활성");
        var priorJob=Job.New(Write(dir,"직접추가_i.prt"),true);
        Tests.Assert(SweepCatalog.HasReady(new[]{priorJob}),"직접 연 I_PRT 활성");
        File.Delete(priorJob.Ideal);
        Tests.Assert(!SweepCatalog.HasReady(new[]{priorJob}),"사라진 I_PRT 차단");
        owner.Comparison=Write(b,"review.nxcmp");
        owner.Review=Path.Combine(dir,"summary.csv");
        File.WriteAllLines(owner.Review,new[]{
            Row(1,0,master,""), Row(2,1,sub,""), Row(3,2,plateA,""), Row(4,2,plateA,"","3"),
            Row(5,1,plateB,ob),Row(6,1,Write(a,"BRACKET.prt"),na),
            Row(7,1,Write(b,"unverified.prt"),nb),Row(8,1,Write(b,"cad.prt"),cad)
        },Encoding.UTF8);
        string previous=Write(a,"review.nxcmp");
        owner.StoredParts.Add(new PartResult37 {
            Source=plateA, Output=oa, Panel=Job.New(oa,true), Comparison=previous
        });
        Tests.Assert(SweepCatalog.HasReady(new[]{owner}),"다른 부품을 선택해도 가능한 결과 유지");
        Job direct=Job.New(Write(dir,"기존 결과.prt"),true);
        var duplicate=Job.New(ob,true);
        var all=SweepCatalog.Collect(new[]{owner,direct,duplicate,Job.New(plateA,true),Job.New(master,true)});
        var aa=all.Single(i=>i.Ideal==oa);
        var bb=all.Single(i=>i.Ideal==ob);
        Tests.Assert(all.Count==6 && all.Count(i=>i.Blocked=="")==3 && !all.Any(i=>i.Ideal==mystery) &&
                     all.Any(i=>i.Target==direct && i.Blocked=="") && aa.Target==owner.StoredParts[0].Panel &&
                     aa.Source==plateA && aa.Comparison==previous && bb.Owner==owner && bb.Source==plateB &&
                     bb.Comparison==owner.Comparison && bb.Target.OriginalFolder==b,
                     "I_PRT 목록에서 전체 경로와 이전 실행을 보존하고 다른 파일을 제거");
        Tests.Assert(all.Single(i=>i.Ideal==na).Blocked.Contains("패널 외") &&
                     all.Single(i=>i.Ideal==nb).Blocked.Contains("미완료") &&
                     all.Single(i=>i.Ideal==cad).Blocked.Contains("분할") &&
                     owner.StoredParts.Count==1 && owner.GeneratedPanels.Count==0,
                     "부속품, 검증 미완료 및 CAD 보존본 구분과 조회 시 등록 상태 보존");
        bool caught=false;
        try { SweepCatalog.Sync(bb); } catch (InvalidOperationException) { caught=true; }
        Tests.Assert(caught && owner.GeneratedPanels.Count==0,"생성 이전에 일시적인 대상을 등록하지 않음");
        bb.Target.Fem=Write(b,"panel_i.fem");
        bb.Target.FemHash=Job.Version(bb.Target.Fem);
        bb.Target.QuickGeometry=new Settings().Serialize();
        SweepCatalog.Sync(bb);
        SweepCatalog.Sync(bb);
        Tests.Assert(duplicate.HasQuickMesh && duplicate.Fem==bb.Target.Fem && duplicate.Source==ob &&
                     owner.GeneratedPanels.Count==1 && owner.StoredParts.Count==2 &&
                     owner.StoredParts.Single(s=>s.Source==plateB).Panel.Fem==bb.Target.Fem,
                     "새 FEM의 저장 결과만 중복 없이 부품 작업에 연결");
        var again=OpenAgain(owner);
        var tree=PartResults37.Tree(again,again.Review,again.Comparison);
        var subRow=tree.Children.First();
        again.HiddenParts=subRow.Children[0].Key(subRow.Key(""));
        var rows=SweepCatalog.Collect(new[]{again});
        Tests.Assert(rows.Any(i=>i.Ideal==oa) && rows.Single(i=>i.Ideal==ob).Target.HasQuickMesh,
                    "다른 배치가 표시된 원본과 저장된 FEM 유지");
        again.HiddenParts=subRow.Key("");
        Tests.Assert(!SweepCatalog.Collect(new[]{again}).Any(i=>i.Ideal==oa),"숨긴 가지 안의 결과 제외");
        PartResults37.Forget(again,plateB);
        Tests.Assert(!SweepCatalog.Collect(new[]{again}).Any(i=>i.Ideal==ob),"원본 복원 후 원장의 이전 FEM 제외");
        Tests.Assert(!SweepCatalog.HasReady(new[]{again}),"숨김, 복원, 제외 후 남은 대상 없음");
        log("PASS  FEM button eligibility · empty / original / blocked / direct / missing / assembly / hidden");
        File.AppendAllText(oa,"changed");
        Tests.Assert(SweepCatalog.Collect(new[]{owner}).Single(i=>i.Ideal==oa).Blocked!="","변경된 I_PRT 제외");
        log("PASS  FEM 대상 목록 · 기존 I_PRT, 개별 실행, 동명 파일, 숨김·복원, 검증과 재시작");
    }
}
}
