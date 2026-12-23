using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Globalization;

namespace PanelCore
{
public partial class Flow
{
    // Exercise the real coordinator and boundary serialization. Only the NX
    // process is simulated. Actual kernel tests are separate in checks/scripts.
    sealed class StageSimulation : Flow
    {
        public string calls = "";
        public string childCalls = "";
        public string mating = "VERIFIED|2|접합 재확인";
        public int failVerify;
        public StageSimulation() : base(new Settings(),delegate {}) {}
        public override void Run(string folder,string act,string src,string dst,bool direct=false,string plus="")
        {
            calls += act + " ";
            if (plus.Contains("ChildParts="))
            {
                Tests.Assert(plus.Contains("ChildParts=INSERT|M3|SUB PLATE\r\n"),
                             "현재 상위 PRT의 하위 파일명만 전달 · 형제 부품과 상위 원본 제외");
                childCalls += act + " ";
            }
            if (act == "ideal")
            {
                Tests.Assert(s.CutHoles && src==dst && plus.Contains("FreshIdeal=True") && plus.Contains("MasterPath=") &&
                             File.Exists(src + ".panel-pending"),"I_PRT 전용 저장");
                if (Path.GetFileName(src).StartsWith("washer"))
                {
                    File.WriteAllText(Path.Combine(folder,"ideal.status"),"skip");
                    return;
                }
                File.AppendAllText(dst,"edited");
                if (Path.GetFileName(src).StartsWith("cad_"))
                {
                    File.WriteAllText(Path.Combine(folder,"ideal.status"),"cad_only");
                    File.WriteAllText(Path.Combine(folder,"ideal.stock"),"7,12000");
                    File.WriteAllText(Path.Combine(folder,"ideal.warnings.txt"),"Face 105 미분할 · FEM 확인 필요");
                    return;
                }
                File.WriteAllText(Path.Combine(folder,"ideal.bodies"),"B1,B2,B3,B4,B5,B6,B7,B8");
                File.WriteAllText(Path.Combine(folder,"ideal.status"),"ok");
            }
            else if (act == "stock")
            {
                Tests.Assert(dst=="" && direct && File.ReadAllText(src)=="copyedited" &&
                    File.Exists(src+".panel-pending") && !File.Exists(src+".panel-ok") &&
                    plus.Contains("MasterPath="),"CAD 보존본의 전체 Solid 읽기");
                string file=Path.GetFileName(src);
                if (file.StartsWith("cad_changed")) File.AppendAllText(src,"unexpected");
                File.WriteAllText(Path.Combine(folder,"stock.stock"),
                    file.StartsWith("cad_count") ? "6,12000" : file.StartsWith("cad_volume") ? "7,11800" : "7,12000");
                return;
            }
            else if (act == "split")
            {
                Tests.Assert(src!=dst && !File.Exists(dst) && s.CutHoles && s.Lines=="" &&
                    plus.Contains("OpeningsOnly=True") && plus.Contains("FrameFile="),"기존 개구면 사본만 분할");
                File.WriteAllText(dst,"cut");
                File.WriteAllText(Path.Combine(folder,"split.bodies"),"B1,B2,B3,B4,B5,B6,B7,B8");
            }
            else if (act == "read")
            {
                Tests.Assert(plus.Contains("FrameFile=") && s.Bodies.Split(',').Length == 8,"분할 영역 재열기");
            }
            else if (act == "fem")
            {
                Tests.Assert(s.Mating && s.Bodies=="" && File.Exists(src) && direct &&
                             plus.Contains("MeshOnly=True") && plus.Contains("NativeSweep=True") &&
                             plus.Contains("WorkPart="+src+"\r\n") && Path.GetDirectoryName(dst)==Path.GetDirectoryName(src),
                             "I_PRT와 전체 Solid로 NX 3D Swept Mesh 요청");
                SweepFlowTests.Cells(folder,8,s.LargestMesh ? 30 : s.Size);
                File.WriteAllText(Path.Combine(folder,"nx-mating.txt"),
                                  mating.Replace("VERIFIED|","CREATED|"),Encoding.UTF8);
                File.WriteAllText(dst,"test");
                return;
            }
            else if (act == "verify")
            {
                Tests.Assert(File.Exists(src) && direct && plus.Contains("NativeSweep=True"),"FEM 저장 후 접합 재검사");
                if (failVerify>0) { --failVerify; throw new IOException("FEM 재열기 실패 모의 시험"); }
                File.WriteAllText(Path.Combine(folder,"nx-mating.txt"),mating,Encoding.UTF8);
                return;
            }
            else throw new Exception("불필요한 재분할 또는 작업 " + act);
            var d = Fixtures.Make(4);
            var tools = Cut.Plan(d.zones[0],20,true,true,"",delegate {});
            Fixtures.Blocks(d,tools);
            if (act!="read")
            {
                File.WriteAllText(Path.Combine(folder,act+".openings"),"1,0,1,8");
                File.WriteAllLines(Path.Combine(folder,act+".walls"),
                      tools.Select(t=>t.p + " " + t.d).ToArray());
            }
            d.Write(Path.Combine(folder,act+".boundary"));
            bool invalid = act=="read" && Path.GetFileName(src).StartsWith("bad");
            File.WriteAllText(Path.Combine(folder,act+".validation"), String.Format(CultureInfo.InvariantCulture,
                "{0},{1:R},{2:R},{3:R}",invalid?7:8,d.Area*d.f.h,d.Area,d.f.h));
        }
    }

    static void TestPanelStage(string folder,Action<string> log)
    {
        Tests.Assert(PanelRulesForSource(Path.Combine(folder,"side_closurePaNeL.prt")) &&
                     PanelRulesForSource(Path.Combine(folder,"UPPER_deck01.PRT")) &&
                     new[]{"tcp_new.prt","tcp_6.prt","ob_new.prt","원판.PRT"}.All(n=>PanelRulesForSource(Path.Combine(folder,n))) &&
                     !PanelRulesForSource(Path.Combine(folder,"PANEL_DECK","SCP1_CON BRACKET.prt")) &&
                     !PanelRulesForSource(Path.Combine(folder,"INSERT_2.prt")),
                     "TCP 및 OB 형상 검사 진입, 브래킷과 체결류 구분");
        string src = Path.Combine(folder,"panel_master.prt");
        File.WriteAllText(src,"master");
        var j = Job.New(src,false);
        var flow = new StageSimulation();
        string fresh = Fresh(folder, "stage");
        string file = Path.Combine(fresh,"panel_i.prt");
        File.WriteAllText(file,"copy");
        string note = "";
        var result = new Reply37{output=file,status="ok"};
        string hash = Job.Version(src);
        flow.s.CutHoles = false;
        Tests.Assert(flow.FinishPanels(j,src,hash,fresh,result,ref note)==file && IsVerifiedPanel(file) &&
                     flow.calls=="ideal read " && Job.Version(src)==hash,"분할·재열기 확인 및 원본 보존");
        Tests.Assert(!flow.s.CutHoles,"기존 I_PRT 설정과 새 이상화 분할 구분");
        flow.s.CutHoles = true;
        j.Attach(file);
        flow.QuickFem(j);
        Tests.Assert(flow.calls=="ideal read fem verify " && j.HasQuickMesh,"재분할 없이 FEM 생성");
        Tests.Refuse(()=>flow.SplitOnly(j));
        string old = Path.Combine(folder,"old_i.prt");
        File.WriteAllText(old,"unpartitioned");
        Fixtures.Make(4).Write(old+".panel-boundary");
        File.WriteAllLines(old+".panel-ok",new[]{Job.Version(old),"B1",Job.Version(old+".panel-boundary")});
        var preserved = Job.New(old,true);
        var again = new StageSimulation();
        again.s.CutHoles = false;
        again.s.Lines = "0,0 0,1";
        string config = again.s.Serialize();
        string copy = again.SplitOnly(preserved);
        Tests.Assert(again.calls=="split read " && IsVerifiedPanel(copy) && copy!=old &&
            Job.Version(old)==preserved.Hash && again.s.Serialize()==config && IsVerifiedPanel(old),
            "개구면만 재분할 · 원본 및 설정 보존");
        string work = Path.GetDirectoryName(copy);
        File.AppendAllText(Path.Combine(work,"split.walls"),"-100,0,0 0,1,0"+Environment.NewLine);
        Tests.Refuse(()=>CheckReopen(work,"split",true));
        var reuse = new StageSimulation();
        reuse.QuickFem(preserved);
        Tests.Assert(reuse.calls=="fem verify " && preserved.HasQuickMesh &&
            IsVerifiedPanel(old),"기존 I_PRT에 직접 연결하고 재분할하지 않음");
        log("PASS  개구면 분할 · 사본 저장 / 원본 보존 / 재열기 후 분할선 누락 차단 / 기존 I_PRT 분할 (NX 모의 실행)");
        File.AppendAllText(file,"modified");
        Tests.Assert(!IsVerifiedPanel(file),"변경된 I_PRT 검증 취소");
        Tests.Refuse(()=>flow.FinishPanels(j,src,hash,fresh,new Reply37{output=src,status="ok"},ref note));
        string root = Fresh(folder,"assy");
        string parts = Directory.CreateDirectory(Path.Combine(root,"assembly_parts")).FullName;
        string summary = Path.Combine(parts,"summary.csv");
        File.WriteAllText(summary,"header\n1,,0,,,,,,"+src+",조립품,,,,,,,\n",Encoding.UTF8);
        int id = 1;
        foreach (var name in new[]{"good","bad","washer","cad_partial"})
        {
            string output = Path.Combine(parts,name+"_i.prt");
            string original = Path.Combine(folder,(name.StartsWith("washer") ? name : (name=="good" || name=="second" ? "upper_DeCk_" : "PaNeL_")+name)+".prt");
            File.WriteAllText(original,"master");
            File.WriteAllText(output,"copy");
            File.AppendAllText(summary,(++id)+",1,1,top,"+name+",x,x,일반,"+original+",완료,,0,0,0,"+output+",log,ok\n");
        }
        File.AppendAllText(summary,
            "6,2,2,good,INSERT,a,D:\\old\\INSERT.PRT,일반,,제외,,,,,,,체결품\n"+
            "7,2,2,good,M3,b,,일반,,제외,,,,,,,체결품\n"+
            "8,2,2,good,SUB PLATE,c,SUB PLATE.prt,일반,,하위 파일 없음 · 건너뜀,,,,,,,파일 없음\n"+
            "9,1,1,top,other,d,other.prt,일반,,하위 파일 없음 · 건너뜀,,,,,,,다른 분기\n"+
            "10,2,2,good,wave,e,wave.prt,일반,,참조 미해결,,,,,,,모호한 경로\n"+
            "11,2,2,good,good,z,good.prt,일반,,순환 참조,,,,,,,상위 경로\n",Encoding.UTF8);
        result = new Reply37{output=parts,report=summary,status="ok"};
        string beforeScope = flow.calls;
        Tests.Refuse(()=>flow.FinishPanels(j,src,hash,root,result,ref note,new[]{Path.Combine(folder,"upper_DeCk_good.prt")}));
        Tests.Assert(beforeScope == flow.calls && !File.Exists(Path.Combine(parts,"panel-stage.csv")),
                     "선택하지 않은 PRT의 분할 요청 차단");
        string verified=flow.FinishPanels(j,src,hash,root,result,ref note);
        Tests.Assert(result.status=="partial" && Path.GetFileName(verified)=="good_i.prt" &&
                     AssemblyIdeals(parts).Length==1 && IsVerifiedPanel(verified),"조립품 중 실패 및 부속품 제외");
        Tests.Assert(j.OriginalFolder == Path.GetDirectoryName(src) && AssemblyIdeal(parts, verified) &&
                     !AssemblyIdeal(root, verified), "선택한 조립품의 검증 결과와 원본 참조 폴더");
        Tests.Assert(flow.childCalls=="ideal read ","다른 분기에는 누락된 하위 부품을 전달하지 않음");
        flow.QuickFem(Job.New(verified,true));
        Tests.Assert(flow.childCalls=="ideal read fem verify ",
                     "I_PRT 직접 재입력 시에도 검증한 하위 부품 정보 전달");
        log("PASS  누락 하위 PRT · INSERT, M3, 일반 부품, 다른 분기 격리, 분할·재열기·FEM 전달");
        Tests.Refuse(()=>flow.QuickFem(Job.New(Path.Combine(parts,"bad_i.prt"),true)));
        string savedCad = Path.Combine(parts,"cad_partial_i.prt");
        Tests.Assert(File.ReadAllText(savedCad+".panel-cad-only").Contains("Face 105") &&
                     !File.Exists(savedCad+".panel-ok") && !File.Exists(savedCad+".panel-pending") &&
                     !AssemblyIdeal(parts,savedCad) && File.ReadAllText(Path.Combine(parts,"panel-stage.csv")).Contains("Face 105"),
                     "조립품에서 부분 분할 결과와 FEM용 패널 분리");
        var partial = new StageSimulation();
        string onlyRoot=Fresh(folder,"partial");
        string only=Path.Combine(onlyRoot,"cad_partial_i.prt");
        File.WriteAllText(only,"copy");
        var onlyResult=new Reply37{output=only,status="ok"};
        Tests.Assert(partial.FinishPanels(j,src,hash,onlyRoot,onlyResult,ref note)=="" &&
                     onlyResult.status=="cad_partial" && partial.calls=="ideal stock " && note.Contains("Face 105") &&
                     File.ReadAllText(only)=="copyedited" && File.Exists(only+".panel-cad-only") &&
                     !File.Exists(only+".panel-ok") && !File.Exists(only+".panel-pending") &&
                     !IsVerifiedPanel(only) && !AssemblyIdeal(onlyRoot,only),"CAD 부분 저장 · FEM 검증과 분리");
        Tests.Refuse(()=>partial.QuickFem(Job.New(only,true)));
        Tests.Assert(partial.calls=="ideal stock ","CAD 보존본 직접 입력 시 FEM 저널 차단");
        // Even matching old approval sidecars cannot override the CAD-only marker.
        Fixtures.Make(4).Write(only+".panel-boundary");
        File.WriteAllLines(only+".panel-ok",new[]{Job.Version(only),"B1",Job.Version(only+".panel-boundary")});
        Tests.Assert(!IsVerifiedPanel(only) && !AssemblyIdeal(onlyRoot,only),"CAD 보존본의 이전 검증 기록 무시");
        foreach (string problem in new[]{"count","volume","changed"})
        {
            string invalidRoot=Fresh(folder,"cad_invalid");
            string invalidFile=Path.Combine(invalidRoot,"cad_"+problem+"_i.prt");
            File.WriteAllText(invalidFile,"copy");
            Tests.Refuse(()=>partial.FinishPanels(j,src,hash,invalidRoot,
                new Reply37{output=invalidFile,status="ok"},ref note));
            Tests.Assert(File.Exists(invalidFile+".panel-pending") && !File.Exists(invalidFile+".panel-cad-only") &&
                         !File.Exists(invalidFile+".panel-ok"),"CAD 재열기 시 개수·체적·파일 변경 차단");
        }
        log("PASS  CAD 부분 저장 · 전체 Solid 수와 체적 재검사 / 실패 면 기록 / FEM 제외");
        string cadRoot=Fresh(folder,"cadonly");
        string bracket=Path.Combine(cadRoot,"washer_bracket_i.prt");
        File.WriteAllText(bracket,"ideal");
        var cadResult=new Reply37{output=bracket,status="ok"};
        Tests.Assert(flow.FinishPanels(j,src,hash,cadRoot,cadResult,ref note)=="" &&
                     cadResult.status=="cad_only" && File.Exists(bracket+".panel-nonpanel") &&
                     !File.Exists(bracket+".panel-pending") && !IsVerifiedPanel(bracket),
                     "부속품만 선택한 경우 이상화 결과와 패널 분할을 구분");
        Tests.Refuse(()=>flow.QuickFem(Job.New(bracket,true)));
        Tests.Assert(Job.Version(src)==hash,"원본 보존");
        log("PASS  패널 저장 순서 · 분할 후 재열기 / 원본 보존 / 재분할 방지 / 불일치 차단 / 부속품 제외 (NX 모의 실행)");
        TestAutoFem(folder,log);
        TestDesktopPanel(folder,log);
    }

    static void TestDesktopPanel(string folder,Action<string> log)
    {
        var home=Fresh(folder,"assembly");
        string src=Path.Combine(home,"1_SCP_Assy.prt"),master=Path.Combine(home,"side_closure_panel.prt"),
            bracket=Path.Combine(home,"scp_con_bkt.prt");
        foreach(var p in new[]{src,master,bracket})File.WriteAllText(p,"original");
        ResultPaths.Start();
        try
        {
            var owner=Job.New(src,false);
            var flow=new StageSimulation();
            var root=ResultPaths.Root(owner);
            ResultPaths.Begin(owner);
            string fresh=ResultPaths.Cad(owner,false),dir=Directory.CreateDirectory(Path.Combine(fresh,"parts")).FullName;
            string file=Path.Combine(dir,"side_closure_panel_i.prt"),report=Path.Combine(dir,"summary.csv");
            File.WriteAllText(file,"copy");
            File.WriteAllText(report,"header\n1,,0,,,,,,"+src+",미선택,,,,,,,\n"+
                "2,1,1,top,bracket,x,x,일반,"+bracket+",미선택,,,,,,,\n"+
                "3,1,1,top,panel,x,x,일반,"+master+",완료,,0,0,0,"+file+",log,ok\n",Encoding.UTF8);
            var reply=new Reply37{output=dir,report=report,status="ok"};
            string note="";
            owner.Review=report;
            var output=flow.FinishPanels(owner,src,Job.Version(src),fresh,reply,ref note,new[]{master});
            owner.Attach(output);PartResults37.Capture(owner);
            var catalog=SweepCatalog.Collect(new[]{owner});
            Tests.Assert(catalog.Count==1 && catalog[0].Blocked=="" && catalog[0].Source==master &&
                 flow.calls=="ideal read " && Directory.GetFileSystemEntries(root).Length==2,"전체 이상화 후 패널 하나만 FEM 목록에 추가");
            var part=catalog[0];
            var solver=new SweepFlowTests.Sim{Work=Path.Combine(root,"side_closure_panel_i.prt")};
            var mesh=solver.NativeSweep(part.Target,true,0,false);
            SweepCatalog.Sync(part);
            Tests.Assert(File.Exists(mesh.FileName) && Directory.GetFileSystemEntries(root).Length==3 &&
                SweepCatalog.Collect(new[]{owner}).Single().Target.HasQuickMesh,"FEM 탭에서 별도 저장 및 다시 조회");
            log("PASS  Panel 0.99.4 assembly ledger to split, catalog and public FEM link");
        }
        finally{ResultPaths.End();}
    }
    static void TestAutoFem(string folder,Action<string> log)
    {
        string src = Path.Combine(folder,"automatic_PANEL.prt");
        File.WriteAllText(src,"master");
        string hash = Job.Version(src);
        var flow = new StageSimulation();
        var job = Job.New(src,false);
        Tests.Assert(!flow.s.AutoFem,"새 FEM 창에서 I_PRT 선택 기본값");
        flow.s.AutoFem=true;
        flow.AutoFemAfterSplit(job);
        Tests.Assert(flow.calls=="" && !job.HasQuickMesh,"결과 없는 입력의 자동 FEM 차단");
        string dir = ResultPaths.Cad(job,false);
        string file = Path.Combine(dir,"automatic_i.prt");
        File.WriteAllText(file,"copy");
        string note = "";
        var reply = new Reply37{output=file,status="ok"};
        job.Folder = dir;
        job.MasterHash = hash;
        job.Attach(flow.FinishPanels(job,src,hash,dir,reply,ref note));
        job.Boundary = file+".panel-boundary";
        flow.AutoFemAfterSplit(Job.New(file,true));
        flow.s.AutoFem = false;
        flow.AutoFemAfterSplit(job);
        Tests.Assert(flow.calls=="ideal read " && !job.HasQuickMesh,"직접 불러오기와 자동 실행 해제 시 FEM 대기");
        flow.s.AutoFem = true;
        flow.AutoFemAfterSplit(job);
        Tests.Assert(flow.calls=="ideal read fem verify " && job.HasQuickMesh && job.MatingState=="VERIFIED" &&
                     !job.PartialCad && IsVerifiedPanel(file) && File.ReadAllText(job.Report).Contains("Mesh Mating"),
                     "검증된 단일 I_PRT를 재분할 없이 자동 FEM으로 연결");
        job.CheckMesh();
        log("PASS  자동 FEM · 단일 패널 / 직접 불러오기 / 수동 전환 / 저장된 접합 기록 (NX 모의 실행)");

        // Split three good panels, one accessory and one failed CAD check.
        // The first FEM must fail independently, with the two following FEMs preserved.
        job = Job.New(src,false);
        dir = ResultPaths.Cad(job,false);
        string parts = Directory.CreateDirectory(Path.Combine(dir,"assembly_parts")).FullName;
        string summary = Path.Combine(parts,"summary.csv");
        File.WriteAllText(summary,"header\n1,,0,,,,,,"+src+",조립품,,,,,,,\n",Encoding.UTF8);
        int index=1;
        foreach (string name in new[]{"first","second","third","bad_check","washer_skip"})
        {
            string output = Path.Combine(parts,name+"_i.prt");
            string original = Path.Combine(folder,(name.StartsWith("washer") ? name : (name=="good" || name=="second" ? "upper_DeCk_" : "PaNeL_")+name)+".prt");
            File.WriteAllText(original,"master");
            File.WriteAllText(output,"copy");
            File.AppendAllText(summary,(++index)+",1,1,top,"+name+",x,x,일반,"+original+",완료,,0,0,0,"+output+",log,ok\n");
        }
        reply = new Reply37{output=parts,report=summary,status="ok"};
        job.Folder = dir;
        job.Review = summary;
        job.AssemblyOutput = flow.FinishPanels(job,src,hash,dir,reply,ref note);
        Tests.Assert(job.AssemblyOutput==parts && AssemblyIdeals(parts).Length==3,"조립품의 적합 패널 분리");
        string first=Path.Combine(parts,"first_i.prt");
        // A valid-looking file outside the current assembly ledger must never be sent to NX.
        string stray=Path.Combine(parts,"stray_i.prt");
        File.Copy(first,stray);
        File.Copy(first+".panel-boundary",stray+".panel-boundary");
        File.WriteAllLines(stray+".panel-ok",new[]{Job.Version(stray),"B1,B2,B3,B4,B5,B6,B7,B8",Job.Version(stray+".panel-boundary")});
        Tests.Assert(IsVerifiedPanel(stray),"조립품 외 패널 시험 준비");
        flow.calls="";
        flow.failVerify=1;
        flow.AutoFemAfterSplit(job);
        Tests.Assert(flow.calls=="fem verify fem verify fem verify " &&
                     job.GeneratedPanels.Count==2 && job.PartialCad && !job.CanGenerate &&
                     job.GeneratedPanels.All(p=>p.HasQuickMesh && IsVerifiedPanel(p.Ideal)) &&
                     job.GeneratedPanels.Any(p=>Path.GetFileName(p.Ideal)=="second_i.prt") &&
                     job.GeneratedPanels.Any(p=>Path.GetFileName(p.Ideal)=="third_i.prt") && IsVerifiedPanel(first),
                     "실패한 FEM의 CAD 보존 및 다음 패널 자동 생성");
        string ledger=File.ReadAllText(Path.Combine(parts,"panel-fem.csv"));
        Tests.Assert(ledger.Contains("first_i.prt") && !ledger.Contains("stray_i.prt") &&
                     job.GeneratedPanels.All(p=>ledger.Contains(p.Fem)) && Job.Version(src)==hash,
                     "선택된 검증 패널의 FEM 결과 경로와 실패 기록");
        using (var saved = new MemoryStream())
        {
            var xml = new System.Xml.Serialization.XmlSerializer(typeof(Job));
            xml.Serialize(saved,job);
            saved.Position=0;
            var reopened = (Job)xml.Deserialize(saved);
            Tests.Assert(reopened.GeneratedPanels.Count==2 &&
                         reopened.GeneratedPanels.All(p=>p.HasQuickMesh && p.MatingState=="VERIFIED"),
                         "다시 시작한 조립품의 패널별 FEM 연결 보존");
            reopened.Reset("Rework","다시 실행");
            Tests.Assert(reopened.GeneratedPanels.Count==0 && job.GeneratedPanels.All(p=>File.Exists(p.Fem)),
                         "재실행 시 이전 패널 연결만 해제하고 기존 FEM을 보존");
        }
        log("PASS  자동 FEM · 조립품 일부 실패 후 계속 / 미선택·부속품·검증 실패 제외 / 결과 CSV (NX 모의 실행)");

        job=Job.New(src,false);
        dir=ResultPaths.Cad(job,false);
        file=Path.Combine(dir,"fallback_i.prt");
        File.WriteAllText(file,"copy");
        job.Folder=dir;
        job.Attach(flow.FinishPanels(job,src,hash,dir,new Reply37{output=file,status="ok"},ref note));
        flow.mating="FALLBACK|0|접합 기능 사용 불가";
        flow.AutoFemAfterSplit(job);
        Tests.Assert(job.PartialCad && !job.HasQuickMesh && File.Exists(file) &&
                     File.ReadAllText(Path.Combine(dir,"panel-fem.csv")).Contains("접합 기능 사용 불가"),
                     "접합 실패한 다중 바디를 성공으로 등록하지 않음");
        log("PASS  자동 FEM · NX Mesh Mating 검증 실패 시 원본 보존 및 오류 기록");
    }
}
}
