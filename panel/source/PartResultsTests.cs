using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Xml.Serialization;

namespace PanelCore
{
static class PartResultsTests
{
    // The real occurrence ledger, comparison and stage result are independent.
    // Two different prototypes share a filename; the first is placed twice.
    static string Make(string dir, string name)
    {
        Directory.CreateDirectory(dir);
        string file = Path.Combine(dir,name);
        File.WriteAllText(file,file);
        return file;
    }

    static string Row(int id, int parent, string path, string status, string output = "", string first = "")
    {
        return String.Join(",",new[]{id.ToString(),parent.ToString(),parent==1 ? "1":"2","top",
            Path.GetFileNameWithoutExtension(path),"slot_"+id,Path.GetFileName(path),"일반",
            path,status,first,"0","0","0",output,output=="" ? "" : output+".csv",status});
    }

    static void WriteLedger(Job job, string branch, string a, string b, string selected, string output,
                            bool failed=false)
    {
        bool scan = selected=="";
        string other = scan ? "미리보기" : "미선택", status = failed ? "실패" : "완료";
        string report = scan ? job.PreviewReport : job.Review;
        string index = scan ? job.LastPreview : job.Comparison;
        File.WriteAllLines(report,new[]{
            "1,,0,,,,,,"+job.Source+",하위 부품만 처리,,,,,,,",
            Row(scan ? 3 : 2,1,branch,"하위 부품만 처리"),
            Row(scan ? 2 : 3,1,b,selected==b ? status : other,selected==b ? output : ""),
            Row(4,scan ? 3 : 2,a,selected==a ? status : other,selected==a ? output : ""),
            Row(5,scan ? 3 : 2,a,"중복","","4")
        },Encoding.UTF8);
        File.WriteAllLines(index,new[]{scan ? "NXCM1\t1" : "NXCM1\t0",
            "1\t"+(selected==a ? "ok":"preview")+"\t0\t0\t0\t0\tpanel.prt\t\t"+a,
            "2\t"+(selected==b ? "ok":"preview")+"\t0\t0\t0\t0\tpanel.prt\t\t"+b,
            "END\tok"},Encoding.UTF8);
        if (!scan)
            File.WriteAllText(Path.Combine(Path.GetDirectoryName(report),"panel-stage.csv"),
                selected+","+output+","+(failed ? "검증 실패,":"검증 완료,1")+",work,검사\n",Encoding.UTF8);
    }

    static string Apply(Job job, string branch, string a, string b, string selected, bool failed=false)
    {
        PartResults37.Sync(job);
        string dir = ResultPaths.Cad(job,false);
        job.Folder = dir;
        job.Review = Path.Combine(dir,"summary.csv");
        job.Comparison = Path.Combine(dir,"review.nxcmp");
        job.Reset("Rework","선택 이상화");
        job.Ideal = job.Hash = job.MasterHash = "";
        string output = Make(dir,"panel_i.prt");
        Make(dir,"panel_i.prt.csv");
        WriteLedger(job,branch,a,b,selected,output,failed);
        if (failed)
        {
            File.WriteAllText(output+".panel-pending","");
            job.Status="Failed";
            job.Result="CAD 실패";
        }
        else
        {
            string boundary=output+".panel-boundary";
            Fixtures.Make(1).Write(boundary);
            File.WriteAllLines(output+".panel-ok",new[]{Job.Version(output),"B1",Job.Version(boundary)});
            job.Attach(output);
            job.MasterHash=Job.Version(job.Source);
            job.OriginalFolder=Path.GetDirectoryName(selected);
            job.Result="I_PRT 분할 및 재열기 확인";
            PartResults37.Capture(job);
            job.Status="Mesh Verified";
            job.Result="FEM 생성 완료";
            job.Fem=Make(dir,"panel_mesh.fem");
            job.FemHash=Job.Version(job.Fem);
            job.QuickGeometry=new Settings().Serialize();
        }
        if (failed) PartResults37.Capture(job);
        else PartResults37.Sync(job);
        return output;
    }

    static void Check(Job job, PartRow37 row, string output, string comparison, bool failed=false)
    {
        Tests.Assert(row.Output==output && row.Comparison==comparison &&
                     row.Report==output+".csv" &&
                     (failed ? row.Stage=="이전 결과" && row.StageNote.Contains("실패") :
                               row.Stage.StartsWith("검증 완료")),
                     "검증한 원본 경로별 I_PRT, 비교 및 처리 기록 보존");
        var panel=PartResults37.ForPanel(job,row);
        Tests.Assert(panel!=null && panel.Ideal==output && panel.HasQuickMesh &&
                     Path.GetDirectoryName(panel.Fem)==Path.GetDirectoryName(output),
                     "선택한 원본과 같은 실행의 FEM 연결");
        panel.CheckMesh();
    }

    static Job Reopen(Job job)
    {
        using (var file=new MemoryStream())
        {
            var xml=new XmlSerializer(typeof(Job));
            xml.Serialize(file,job);
            file.Position=0;
            return (Job)xml.Deserialize(file);
        }
    }

    static void CheckCadOnly(string dir)
    {
        var job=Job.New(Make(dir,"assembly.prt"),false);
        string bracket=Make(dir,"bracket.prt"), plate=Make(dir,"plate.prt");
        string run=ResultPaths.Cad(job,false);
        string accessory=Make(run,"bracket_i.prt"), copy=Make(run,"plate_i.prt");
        Make(run,"bracket_i.prt.panel-nonpanel");
        Make(run,"plate_i.prt.panel-cad-only");
        job.Review=Path.Combine(run,"summary.csv");
        File.WriteAllLines(job.Review,new[]{
            "1,,0,,,,,,"+job.Source+",하위 부품만 처리,,,,,,,",
            Row(2,1,bracket,"완료",accessory),Row(3,1,plate,"완료",copy)
        },Encoding.UTF8);
        File.WriteAllLines(Path.Combine(run,"panel-stage.csv"),new[]{
            bracket+","+accessory+",제외,,work,부속품",
            plate+","+copy+",CAD 저장 · FEM 제외,,work,검토"
        },Encoding.UTF8);
        PartResults37.Capture(job);
        job.Reset("Rework","다음 패널");
        var tree=PartResults37.Tree(job,"","");
        Tests.Assert(job.StoredParts.Count==2 && tree.Children.Count==2 &&
                     tree.Children[0].Output==accessory && tree.Children[1].Output==copy &&
                     tree.Children.All(row=>PartResults37.ForPanel(job,row)==null),
                     "부속품과 CAD 보존본은 원본에 연결하고 FEM에서는 제외");
    }

    static void Triangle(string folder, int id, string side, float x)
    {
        using(var w=new BinaryWriter(File.Create(Path.Combine(folder,id.ToString("D8")+"."+side))))
            foreach(float v in new[]{x,0,0,x+1,0,0,x,1,0})w.Write(v);
    }
    static Scene37 PickSource(Job job,PartRow37 row,Scene37 prior)
    {
        var index=new Index37(row.Prototype.Comparison);
        index.Refresh();
        int i=row.Find(index.Parts);
        var choice=job.SourceViews.Resolve(row,i<0 ? null : index.Parts[i]);
        return choice==null ? null : new Scene37(choice,index.Preview,prior,false);
    }
    static void TestSourceViews(string dir,Action<string> log)
    {
        var job=Job.New(Make(dir,"1_SCP_Assy.prt"),false);
        string branch=Make(dir,"scp_con_bkt.prt");
        string a=Make(Path.Combine(dir,"A"),"side_closure_panel.prt");
        string b=Make(Path.Combine(dir,"B"),"side_closure_panel.prt");
        string scan=Path.Combine(dir,"scan.nxcmp");
        File.WriteAllLines(scan,new[]{"NXCM1\t1",
            "1\tpreview\t0\t0\t0\t1\tA\t\t"+a,
            "2\tpreview\t0\t0\t0\t1\tB\t\t"+b,
            "3\tpreview\t0\t0\t0\t1\tbkt\t\t"+branch,
            "4\tpreview\t0\t0\t0\t1\tassy\t\t"+job.Source,"END\tpreview"});
        for(int i=1;i<=4;i++)Triangle(dir,i,"a",i*10);
        job.SourceViews.Refresh(scan,log);
        Apply(job,branch,a,b,a);
        // In a scoped journal B and the bracket have no comparison row.
        string one=job.Comparison;
        File.WriteAllLines(one,new[]{"NXCM1\t0","1\tok\t0\t0\t0\t3\tA\t\t"+a,"END\tok"});
        Triangle(job.Folder,1,"a",10);
        Triangle(job.Folder,1,"b",11);
        var tree=PartResults37.Tree(job,job.Review,one);
        var br=tree.Children.Single(x=>x.Source==branch);
        var other=tree.Children.Single(x=>x.Source==b);
        var current=PickSource(job,br.Children[0],null);
        Tests.Assert(current.Before[0]==10 && current.After[0]==11,"선택한 부품의 원본과 결과");
        current=PickSource(job,other,current);
        Tests.Assert(current!=null && current.Before[0]==20 && current.After==null &&
            PartResults37.ForPanel(job,other)==null,"다른 폴더의 동명 미선택 PRT에는 원본만 표시");
        current=PickSource(job,br,current);
        Tests.Assert(current.Before[0]==30 && current.After==null,"미선택 브래킷의 원본 표시");
        current=PickSource(job,tree,current);
        Tests.Assert(current.Before[0]==40 && current.After==null,"조립품 루트 원본");
        Apply(job,branch,a,b,b);
        // The second run renumbers B as #1 and contains only its after mesh.
        File.WriteAllLines(job.Comparison,new[]{"NXCM1\t0","1\tok\t0\t0\t0\t2\tB\t\t"+b,"END\tok"});
        Triangle(job.Folder,1,"b",22);
        tree=PartResults37.Tree(job,job.Review,job.Comparison);
        br=tree.Children.Single(x=>x.Source==branch);
        other=tree.Children.Single(x=>x.Source==b);
        for(int i=0;i<4;i++)
        {
            current=PickSource(job,other,current);
            Tests.Assert(current.Before[0]==20 && current.After[0]==22,"다른 번호의 원본과 최신 결과 결합");
            current=PickSource(job,br.Children[1],current);
            Tests.Assert(current.Before[0]==10 && current.After[0]==11,"반복 배치와 이전 결과 유지");
        }
        var isolated=Job.New(job.Source,false);
        Tests.Assert(isolated.SourceViews.Resolve(br,null)==null,"입력별 형상 격리");
        Triangle(dir,3,"a",33);
        job.SourceViews.Refresh(scan,log);
        Tests.Assert(PickSource(job,br,current).Before[0]==33,"목록 갱신 후 원본 다시 읽기");
        File.Delete(Path.Combine(dir,"00000003.a"));
        Tests.Assert(PickSource(job,br,current)==null,"표시 자료가 없을 때 이전 부품을 대신 표시하지 않음");
        log("PASS  Original tree geometry after scoped CAD, skipped siblings, repeated clicks, same names, split source/result, refresh and missing data");
    }
    internal static void Run(string folder, Action<string> log)
    {
        foreach(bool auto in new[]{true,false})
        {
            var cfg=new Settings { Size=12.75, LargestMesh=auto };
            var update=cfg.WithIdealOptions("bolt,washer",HoleSelection.Through," 100,0 0,1 ",false,true);
            Tests.Assert(update.Size==12.75 && update.LargestMesh==auto && update.HoleMode==HoleSelection.Through &&
                !update.AllFaces && update.CutOutline && update.Lines=="100,0 0,1" && update.Exclusions=="bolt,washer" &&
                !update.AutoFem && update.KeepFaces=="" && update.RemoveFaces=="" && cfg.AllFaces,
                "이상화 설정 적용 시 FEM 탭 메시 크기 유지");
        }
        log("PASS  CAD dialog preserves automatic and manual FEM sizing");
        TestSourceViews(Path.Combine(folder,"views37"),log);
        string dir=Path.Combine(folder,"panel-results");
        var job=Job.New(Make(dir,"root.prt"),false);
        string branch=Make(dir,"sub.prt"), a=Make(Path.Combine(dir,"A"),"panel.prt"),
               b=Make(Path.Combine(dir,"B"),"panel.prt");
        string first=Apply(job,branch,a,b,a), firstBook=job.Comparison, firstFem=job.Fem;
        Tests.Assert(job.StoredParts.Count==1 && job.StoredParts.Single().Source==a,"중복 배치 결과 한 번만 보관");
        string second=Apply(job,branch,a,b,b), secondBook=job.Comparison;
        var root=PartResults37.Tree(job,job.Review,job.Comparison);
        var sub=root.Children.Single(x=>x.Source==branch);
        Tests.Assert(root.Children.Count==2 && sub.Children.Count==2 &&
                     sub.Children[1].Prototype==sub.Children[0] && job.StoredParts.Count==2,
                     "동명 PRT 경로 구분 및 실제 하위 배치 유지");
        Check(job,sub.Children[1].Prototype,first,firstBook);
        Check(job,root.Children.Single(x=>x.Source==b),second,secondBook);
        log("PASS  개별 이상화 · 연속 선택 / 동명 PRT / 중복 배치 / 비교와 FEM 연결");

        // The newest run still points at B. An explicit restore must
        // mask the saved output in that run's ledger as well.
        Job reset=Reopen(job);
        PartResults37.Forget(reset,b);
        reset=Reopen(reset);
        root=PartResults37.Tree(reset,reset.Review,reset.Comparison);
        var restored=root.Children.Single(x=>x.Source==b);
        Tests.Assert(restored.Restored && restored.Output=="" && !reset.CanGenerate &&
                     PartResults37.ForPanel(reset,restored)==null && File.Exists(second) && File.Exists(job.Fem),
                     "가장 최근 실행 부품을 복원해도 원장에 남은 예전 결과를 다시 활성화하지 않음");
        Check(reset,root.Children.Single(x=>x.Source==branch).Children[0],first,firstBook);

        Apply(job,branch,a,b,a,true);
        root=PartResults37.Tree(job,job.Review,job.Comparison);
        Check(job,root.Children.Single(x=>x.Source==branch).Children[0],first,firstBook,true);
        job=Reopen(job);
        job.LastPreview=Path.Combine(dir,"scan.nxcmp");
        job.PreviewReport=Path.Combine(dir,"summary.csv");
        WriteLedger(job,branch,a,b,"","");
        root=PartResults37.Tree(job,job.PreviewReport,job.LastPreview);
        Check(job,root.Children.Single(x=>x.Source==branch).Children[0],first,firstBook);
        Check(job,root.Children.Single(x=>x.Source==b),second,secondBook);
        PartResults37.Forget(job,a);
        root=PartResults37.Tree(job,job.PreviewReport,job.LastPreview);
        sub=root.Children.Single(x=>x.Source==branch);
        Tests.Assert(sub.Children.All(x=>String.IsNullOrEmpty(x.Prototype.Output)) &&
                     PartResults37.ForPanel(job,sub.Children[0])==null &&
                     File.Exists(first) && File.Exists(firstFem) && File.Exists(a),
                     "선택한 부품만 원본 표시로 복원하고 파일 보존");
        Check(job,root.Children.Single(x=>x.Source==b),second,secondBook);
        log("PASS  이상화 결과 유지 · 실패 / 재시작 / F5 / 선택 복원 / 다른 부품 보존");

        var lone=Job.New(a,false);
        var flat=PartResults37.Tree(lone,"",firstBook);
        Tests.Assert(flat.Children.Count==0,"비교 파일의 다른 레코드를 하위 PRT로 만들지 않음");
        File.WriteAllText(job.PreviewReport,"1,,0,,,,,,"+a+",완료,,,,,,,\n",Encoding.UTF8);
        File.WriteAllText(job.LastPreview,"NXCM1\t0\n1\tok\t0\t0\t0\t0\t[a_].prt\t\t"+first+"\nEND\tok\n");
        Tests.Assert(PartResults37.Tree(lone,job.PreviewReport,job.LastPreview).Children.Count==0,
                     "단일 원본 밑에 결과 I_PRT를 추가하지 않음");
        CheckCadOnly(dir);
        log("PASS  NX 원본 트리 · 가상 하위 항목 차단 / 부속품과 CAD 저장본 유지 / 잘못된 FEM 연결 차단");
    }
}
}
