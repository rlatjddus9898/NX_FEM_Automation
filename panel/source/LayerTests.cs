using System;
using System.IO;
using System.Linq;
namespace PanelCore
{
static class LayerTests
{
    static void SimulateNullOptics(string folder,string act,string src,string plus,string fault)
    {
        Tests.Assert((act=="coat" || act=="coatcheck") && File.ReadAllText(src).Contains("#NULL") &&
              File.Exists(Path.Combine(folder,"sweep-template.txt")),"optics only after VB surface creation");
        var args=plus.Split(new[]{'\r','\n'},StringSplitOptions.RemoveEmptyEntries);
        string alpha=args.First(s=>s.StartsWith("NullAlpha=")).Substring(10);
        string ir=args.First(s=>s.StartsWith("NullEmissivity=")).Substring(15);
        bool check=act=="coatcheck";
        string line="NULL\tTOP\t"+alpha+"\t"+ir+"\t1\t10\tAluminium";
        if(check && fault=="nullBottom")line=line.Replace("TOP","BOTTOM");
        if(check && fault=="nullStale")line=line.Replace(alpha,"0.77");
        if(check && fault=="nullType")line=line.Replace("\t1\t10","\t0\t10");
        if(check && fault=="nullSave")File.AppendAllText(src,"unexpected change");
        if(check && fault=="nullMissing")return;
        File.WriteAllText(Path.Combine(folder,check?"null-optics-readback.tsv":"null-optics-updated.tsv"),line);
    }
    class OnlyCoat:Flow
    {
        public string fault="";
        public int runs;
        public OnlyCoat():base(new Settings(),delegate{}){}
        public override void Run(string folder,string act,string src,string dst,bool direct=false,string plus="")
        {
            if(plus.Contains("LayerPhase=NullOptics")){SimulateNullOptics(folder,act,src,plus,fault);return;}
            bool verify=plus.Contains("NullReadback=True");
            Tests.Assert(direct && act=="nullcoat" && plus.Contains("NullOnly=True") &&
                !plus.Contains("LayerPhase=") && File.ReadAllText(Path.Combine(folder,"nullcoat.input"))==src &&
                verify==(++runs%2==0),"VB coat-only journal / independent readback");
            var plan=File.ReadAllLines(Path.Combine(folder,"null-plan.tsv"));
            Tests.Assert(plan.Length==10 && plan.Distinct().Count()==10 && plan.All(p=>p.Split(',').All(n=>int.Parse(n)%10==0)),
                "native labels, mated interface exclusion");
            File.WriteAllLines(Path.Combine(folder,verify?"null-shell-readback.tsv":"null-shell-updated.tsv"),
                new[]{"type\tfaces\tmeshes\tcollectors","2D Null Shell\t10\t1\t1"});
            if(!verify)
            {
                if(!File.ReadAllText(src).Contains("#NULL"))File.AppendAllText(src,"#NULL");
                return;
            }
            var rows=plan.Select((p,i)=>(500+i)+","+p).ToArray();
            if(fault=="partial")rows=rows.Take(9).ToArray();
            if(fault=="node")rows[0]="500,10,20,30,999";
            if(fault=="dup")rows[0]=rows[1];
            if(fault=="changed")File.AppendAllText(src,"BAD");
            File.WriteAllLines(Path.Combine(folder,"null-quads.csv"),rows);
        }
    }
    class PanelTestFlow:Flow
    {
        internal bool missing,wrong,unchanged,bad,failedDetach,partialOptics,lostOptics;
        internal string opticalFault="";
        internal string cardStatus="";
        internal string nullFault="";
        internal string callsLog="";
        internal bool retryWorks,joint;
        internal PanelTestFlow():base(new Settings(),delegate{}){}
        public override void Run(string folder,string act,string src,string dst,bool direct=false,string plus="")
        {
            if(plus.Contains("LayerPhase=NullOptics"))
            {
                callsLog+=act=="coat"?"top ":"topcheck ";
                SimulateNullOptics(folder,act,src,plus,nullFault);
                if(joint && act=="coat")
                {
                    File.WriteAllText(Path.Combine(folder,"null-names-updated.tsv"),"typed");
                    File.WriteAllText(Path.Combine(folder,"null-radiation-updated.tsv"),"NULL\tTOP");
                }
                return;
            }
            callsLog+=act+(plus.Contains("LayerPhase=Sheets")?"(2D)":plus.Contains("CoatProfile=Isolated")?"(retry)":"")+" ";
            if(retryWorks && plus.Contains("CoatProfile=Isolated"))opticalFault="";
            bool nullShell=plus.Split(new[]{'\r','\n'},StringSplitOptions.RemoveEmptyEntries).Contains("NullShell=True");
            Tests.Assert(nullShell==(IncludeNullShell && plus.Contains("LayerPhase=Properties")),"Null Shell은 물성 단계에서만 생성");
            if(plus.Contains("LayerPhase=Properties"))
            {
                if(nullShell && act!="coat")
                {
                    bool readback=act=="coatcheck";
                    if(readback && plus.Contains("CheckNullOptics=True"))
                        SimulateNullOptics(folder,act,src,plus,nullFault);
                    string kind=nullFault=="tri"?"TRI Null Shell":nullFault=="thin"?"QUAD Thin Shell":
                        nullFault=="swap" && readback?"2D Null Shell":"QUAD Null Shell";
                    string counts=nullFault=="mated"?"12\t1\t1":readback && nullFault=="missingFace"?"9\t1\t1":
                        readback && nullFault=="mesh"?"10\t2\t1":readback && nullFault=="collector"?"10\t1\t2":"10\t1\t1";
                    if(!readback || nullFault!="missing")
                        File.WriteAllText(Path.Combine(folder,readback?"null-shell-readback.tsv":"null-shell-updated.tsv"),
                            "type\tfaces\tmeshes\tcollectors\n"+kind+"\t"+counts+"\n");
                }
                if(act=="nullcoat")
                {
                    Tests.Assert(nullShell && File.ReadAllText(Path.Combine(folder,"nullcoat.input"))==Path.GetFullPath(src) &&
                        File.ReadAllText(src).StartsWith("3D+2D/") && File.ReadAllText(InstallJournal(folder,act)).Contains("CreateSurfaceCoatBuilder"),
                        "저장된 물성 사본만 독립 VB.NET 저널로 전달");
                    if(nullFault=="vb")throw new Exception("Invalid signature found");
                    if(nullFault!="noSave")File.AppendAllText(src,"#NULL");
                    return;
                }
                var rows=plus.Split(new[]{'\r','\n'},StringSplitOptions.RemoveEmptyEntries);
                string tsv="header\n",names="layer\tmaterial\tcollector\n";
                File.WriteAllText(Path.Combine(folder,"core-radiation.tsv"),partialOptics?"NOT_EXPOSED\t":"OFF\tCollector/Radiation");
                File.WriteAllText(Path.Combine(folder,"shell-radiation.tsv"),"UPPER\tTOP\tCollector/Radiation\nLOWER\t"+
                    (opticalFault=="both"?"BOTH":opticalFault=="unexposed"?"NOT_EXPOSED":"TOP")+"\tCollector/Radiation");
                if(opticalFault=="type1")File.WriteAllText(Path.Combine(folder,"shell-radiation.tsv"),
                    "UPPER\tTOP\tCollector/radiation type=1\nLOWER\tTOP\tBuilder/Radiation Type=1 | Collector/radiation type=1");
                string optical="layer\tcollectorTag\tmeshTag\tface\tsolar\tIR\tmissingMask\tlinks\n";
                for(int i=0;i<3;i++)
                {
                    if(missing && act=="coatcheck" && i==2)continue;
                    string label=new[]{"CORE","UPPER","LOWER"}[i];
                    string name=rows.First(v=>v.StartsWith("Name"+i+"=")).Substring(6);
                    string title=i==0?name:i==1?"facesheet_upper":"facesheet_lower";
                    if(opticalFault=="name" && act=="coatcheck" && i==2)title="facesheet_upper";
                    names+=label+"\t"+name+"\t"+title+"\n";
                    var a=rows.First(v=>v.StartsWith("Layer"+i+"=")).Substring(7).Split(',');
                    if(wrong && i==0 && act=="coatcheck")a[5]="0.01";
                    tsv+=label+"\tC"+i+"\tM"+i+"\t"+name+"\t"+String.Join("\t",a.Take(6))+"\t0\tCollector/Material\n";
                    if(i==0)continue;
                    bool test=act=="coatcheck" && i==2;
                    if(test && opticalFault=="missing")continue;
                    string values=a[6]+"\t"+a[7]+"\t0";
                    if(test && opticalFault=="wrong")values="0.2\t0.8\t0";
                    if(test && opticalFault=="nan")values=a[6]+"\tNaN\t0";
                    if(i==2 && (opticalFault=="partial" || test && opticalFault=="mask"))values="-\t"+a[7]+"\t1";
                    if(opticalFault=="all")values=i==1?"-\t"+a[7]+"\t1":a[6]+"\t-\t2";
                    string row=label+"\tC"+i+"\tM"+i+"\tTOP\t"+values+"\tCollector/Optical\n";
                    if(test && opticalFault=="face")row=row.Replace("TOP","BOTTOM");
                    if(test && opticalFault=="id")row=row.Replace("C2","C1");
                    if(test && opticalFault=="link")row=row.Replace("Collector/Optical","");
                    if(act=="coat" && i==1 && opticalFault=="updated")row=row.Replace("TOP","BOTTOM");
                    optical+=row;
                    if(test && opticalFault=="duplicate")optical+=row;
                }
                File.WriteAllText(Path.Combine(folder,act=="coatcheck"?"layer-names-readback.tsv":"layer-names-updated.tsv"),names);
                File.WriteAllText(Path.Combine(folder,act=="coatcheck"?"material-readback.tsv":"material-updated.tsv"),tsv);
                File.WriteAllText(Path.Combine(folder,act=="coatcheck"?"shell-optics-readback.tsv":"shell-optics-updated.tsv"),optical);
            }
            string journal=File.ReadAllText(InstallJournal(folder,act));
            Tests.Assert(journal.Contains("CreateSurfaceCoatBuilder") && journal.Contains("SetPhysicalMaterialPropertyValue") &&
                journal.Contains("GetPhysicalMaterialPropertyValue") && !journal.Contains("CreateElement(") &&
                !journal.Contains("CreateNode(") && plus.Contains("LayerGap=2"),"NX 패널 전용 명령");
            if(plus.Contains("LayerPhase=Sheets") && act=="coat")
            {
                Tests.Assert(File.ReadAllText(src)=="3D","기존 3D 스냅샷 사용");
                if(failedDetach && plus.Contains("DetachMode=explicit"))
                {
                    File.AppendAllText(src,"invalid");
                    File.WriteAllText(Path.Combine(folder,"detach.failed"),"stuck");
                    throw new Exception("test detach");
                }
                if(failedDetach)Tests.Assert(plus.Contains("DetachMode=copy"),"독립 사본 재시도");
                Tests.Assert(!plus.Contains("Layer1="),"물성 없이 메시 생성");
                File.AppendAllText(src,"+2D");
            }
            else if(plus.Contains("LayerPhase=Sheets") && act=="coatcheck")
            {
                File.WriteAllText(Path.Combine(folder,"sheets.result"),bad?"PASS|2|1|2|3":"PASS|2|2|2|3");
            }
            else if(act=="coat")
            {
                Tests.Assert(File.ReadAllText(src)=="3D+2D" && plus.Contains("LayerPhase=Properties"),"2D 저장 후 Coat");
                if(cardStatus!="")
                {
                    File.WriteAllText(Path.Combine(folder,"optical-catalog-code.txt"),"MISSING");
                    File.WriteAllText(Path.Combine(folder,"optical-native-code.txt"),cardStatus=="first"?"READY":"EMPTY");
                    File.WriteAllText(Path.Combine(folder,"optical-card-status.tsv"),
                        "layer\tcode\tnxError\tattempts\n"+(cardStatus=="first"?
                        "CORE\tOFF\t-\t0\nUPPER\tCREATE\t12345\t4\nLOWER\tSLOT\t-\t0\n":
                        cardStatus=="copy"?"UPPER\tCOPY\t-\t1\nLOWER\tSLOT\t-\t0\n":
                        "CORE\tOFF\t-\t0\nUPPER\tDISCOVERY\t-\t0\nLOWER\tCREATE\tprivate\t0\n"));
                }
                File.WriteAllText(Path.Combine(folder,"optics-set.txt"),opticalFault=="all"?"0,1,2":opticalFault=="partial"?"0,0,1":"0,0,0");
                if(!unchanged)File.AppendAllText(src,"/"+plus.Split(new[]{"Layer1="},StringSplitOptions.None)[1]);
                if(nullShell && nullFault!="noPlan")File.WriteAllLines(Path.Combine(folder,"null-plan.tsv"),
                    Enumerable.Range(1,nullFault=="badPlan"?9:10).Select(k=>k+",31,32,33"));
            }
            else if(act=="coatcheck")
            {
                File.WriteAllText(Path.Combine(folder,"optics-read.txt"),lostOptics?"0,3,0":opticalFault=="all"?"0,1,2":opticalFault=="partial"?"0,0,1":"0,0,0");
                File.WriteAllText(Path.Combine(folder,"coatcheck.result"),bad?"PASS|2|1|2|3":opticalFault=="all"||opticalFault=="partial"?"PARTIAL|2|2|2|3|OPTICS_PENDING":"PASS|2|2|2|3");
                if(opticalFault=="all")
                    File.WriteAllLines(Path.Combine(folder,"optical-diagnostics.tsv"),new[]{
                        "layer\tcollectorTag\tmeshTag\tmask\tcode\tdetail",
                        "CORE\tC0\tM0\t0\tOFF\tprivate detail",
                        "UPPER\tC1\tM1\t1\t"+(cardStatus==""?"CONTROL":"CARD")+"\tprivate detail",
                        "LOWER\tC2\tM2\t2\tCARD\tprivate detail"});
            }
            else throw new Exception("잘못된 적층 명령");
        }
    }
    // A failed journal can leave a damaged staging file, even on reopen.
    // Keep the normal property and optical receipts for the replacement process.
    sealed class RecoveryFlow:PanelTestFlow
    {
        internal string firstFolder="",retryFolder="",calls="",fault;
        internal const string Om="NXOpen.NXException: A pointer to an invalid OM data structure was found.";
        public override void Run(string folder,string act,string src,string dst,bool direct=false,string plus="")
        {
            if(act=="nullcoat" || plus.Contains("LayerPhase=NullOptics")){base.Run(folder,act,src,dst,direct,plus);return;}
            bool isolated=plus.Split(new[]{'\r','\n'},StringSplitOptions.RemoveEmptyEntries).Contains("CoatProfile=Isolated");
            bool check=act=="coatcheck";
            calls+=isolated?(check?"R":"W"):(check?"r":"w");
            Tests.Assert(plus.Contains("LayerPhase=Properties"),"OM 복구 중 셸 재생성 금지");
            if(!check)
            {
                if(isolated)retryFolder=folder;else firstFolder=folder;
                Tests.Assert(File.ReadAllText(src)=="3D+2D","검증된 셸 사본에서 다시 시작");
            }
            else Tests.Assert(folder==(isolated?retryFolder:firstFolder),"적용과 재열기 작업 폴더 일치");
            if(!isolated && (fault=="reopen")==check || isolated && fault=="repeat")
            {
                File.AppendAllText(src,"/INVALID");
                if(fault=="cancel")throw new OperationCanceledException(Om);
                if(fault=="name")throw new Exception("광학 카드 이름 처리 실패 · duplicate");
                if(fault=="nameLog")File.WriteAllText(Path.Combine(folder,"panel-issues.txt"),"UPPER | 광학 물성명 재확인 실패 · COPY");
                if(fault=="nameLog")throw new Exception("journal failed");
                if(fault=="badLink")throw new Exception("셸 광학 카드 연결 실패");
                throw new Exception(fault=="other"?"NX unrelated error":Om);
            }
            if(isolated && fault=="partial")opticalFault="partial";
            base.Run(folder,act,src,dst,direct,plus);
        }
    }
    static void CheckRecovery(Job job,Action<string> log)
    {
        var spec=LayerSpec.Defaults();
        foreach(var fault in new[]{"apply","reopen","other","cancel","repeat","partial","name","nameLog","badLink"})
        {
            var run=new RecoveryFlow{fault=fault};
            string previous=File.ReadAllText(job.Fem),hash=job.FemHash;
            spec.Upper.Thickness+=.125;
            if(fault=="apply" || fault=="reopen" || fault=="name" || fault=="nameLog")
            {
                string path=run.ApplyPanel(job,spec);
                Tests.Assert(run.calls==(fault=="reopen"?"wrWR":"wWR") && run.ShellOpticsVerified &&
                    run.firstFolder!=run.retryFolder && path==run.retryFolder &&
                    File.ReadAllText(Path.Combine(path,"previous.fem.bak"))==previous &&
                    File.ReadAllText(Path.Combine(path,"coat-recovery.txt")).Contains(run.firstFolder) &&
                    File.ReadAllText(Path.Combine(path,"panel-status.txt")).Contains("호환"),
                    "OM 오류 후 새 사본으로 재시도 및 재열기 · "+fault);
            }
            else
            {
                Tests.Refuse(()=>run.ApplyPanel(job,spec));
                string expected=fault=="repeat"?"wW":fault=="partial"?"wWR":"w";
                Tests.Assert(run.calls==expected && !run.ShellOpticsVerified && hash==job.FemHash &&
                    File.ReadAllText(job.Fem)==previous,"재시도 제한 및 기존 물성 보존 · "+fault);
            }
            job.CheckMesh();
        }
        log("PASS  Retry facesheet display-name failure from clean snapshot, reject broken optical link");
        log("PASS  Coat OM recovery on write and reopen, no retry on cancel or unrelated failure, reject repeated OM and partial optics");
    }
    public static void Run(string dir,Action<string> log)
    {
        string folder=Directory.CreateDirectory(Path.Combine(dir,"sandwich")).FullName;
        SweepFlowTests.Cells(folder,2,1);
        File.WriteAllLines(Path.Combine(folder,"sweep-labels.csv"),Enumerable.Range(1,16).Select(i=>"N,"+i+","+(10*i)).Concat(new[]{"E,1,99","E,2,199"}));
        Func<double,LayerMaterial> sheet=t=>new LayerMaterial{Name="Test",Thickness=t,Rho=2700,Cp=900,Kx=167,Alpha=.2,Emissivity=.8};
        var a=new LayerSpec{Upper=sheet(.4),Lower=sheet(.6),Core=new LayerMaterial{Name="Core",Rho=50,Cp=850,Kx=1,Ky=2,Kz=3}};
        var m=FaceLayers.Build(folder,new Frame{h=1},a);
        Tests.Assert(m.cells.Count==6 && m.points.Count==32 && m.links.Count==16 && m.area[1]==2 && m.area[2]==2 &&
            m.links.All(l=>m.points[l[2]].z==(l[0]==1?3:-2)) && m.labels[16]==161 && m.elem[2]==200,"양면 2 mm, 코어 보존, 번호 대응");
        m.Export(folder);
        var saved=LayerSpec.Read(Path.Combine(folder,"properties.xml"));
        Tests.Assert(saved.Lower.Thickness==.6 && saved.Core.Ky==2 && saved.Upper.Emissivity==.8 && saved.Upper.Ky==167 &&
            File.ReadAllText(Path.Combine(folder,"sandwich.vtk")).Contains("CELLS 6 38") &&
            !File.ReadAllText(Path.Combine(folder,"facesheets.unv")).Contains("PANEL_CORE"),"물성 및 메시 저장");
        string part=Path.Combine(folder,"core_i.prt"),file=Path.Combine(folder,"core_thermal.fem");
        File.WriteAllText(part,"part");File.WriteAllText(file,"3D");
        File.WriteAllText(Path.Combine(folder,"nx-mating.txt"),"SINGLE|0|test");
        var job=Job.New(part,true);
        job.Folder=folder;job.Fem=file;job.FemHash=Job.Version(file);job.QuickGeometry="NativeSweep=True";
        var view=new PanelDisplay(PanelDisplay.VerifiedCore(job),new Frame{h=1});
        var real=view.View(1,2);
        var split=view.View(0,2);
        Tests.Assert(real.Vertices.SequenceEqual(m.points) && real.Faces.Count(f=>f.Tint==1)==2 &&
            real.Faces.Count(f=>f.Tint==2)==2 && real.HexCount==2 &&
            split.Vertices.Max(v=>v.z)>real.Vertices.Max(v=>v.z) &&
            real.Vertices.Max(v=>v.z)==3 && real.Vertices.Min(v=>v.z)==-2,
            "화면 표시와 실제 표피의 절점 좌표 일치");
        Tests.Assert(view.View(2,2.625).Vertices.All(v=>v.z==3.625) &&
            view.View(4,2.625).Vertices.All(v=>v.z==-2.625) &&
            view.View(3,2.625).Vertices.SequenceEqual(view.Core.Vertices) && Job.Version(file)==job.FemHash,
            "오프셋 실시간 표시와 FEM 보존");
        Tests.Refuse(()=>view.View(0,0));
        Tests.Refuse(()=>view.View(1,double.NaN));
        log("PASS  Facesheet views · 2 mm exact node correspondence, exploded layers, upper/core/lower, 2.625 mm and unchanged FEM");
        var flow=new PanelTestFlow{bad=true};
        Tests.Refuse(()=>flow.ApplyPanel(job,a));
        job.CheckMesh();
        Tests.Assert(File.ReadAllText(file)=="3D","재열기 불일치 시 원본 보존");
        flow.bad=false;flow.failedDetach=true;
        var sheets=flow.PrepareSheets(job,2);
        job.CheckMesh();
        Tests.Assert(File.ReadAllText(file)=="3D+2D" && !File.Exists(Path.Combine(sheets,"properties.xml")),"2D 독립 저장");
        flow.bad=true;
        Tests.Refuse(()=>flow.ApplyPanel(job,a));job.CheckMesh();
        Tests.Assert(File.ReadAllText(file)=="3D+2D","Coat 오류 시 2D 보존");
        log("PASS  3D -> QUAD4 save/reopen -> Coat failure retains both sheets");
        flow.bad=false;
        flow.missing=true;Tests.Refuse(()=>flow.ApplyPanel(job,a));flow.missing=false;
        flow.wrong=true;Tests.Refuse(()=>flow.ApplyPanel(job,a));flow.wrong=false;
        flow.unchanged=true;Tests.Refuse(()=>flow.ApplyPanel(job,a));flow.unchanged=false;
        job.CheckMesh();Tests.Assert(File.ReadAllText(file)=="3D+2D","검증 누락 시 양면 메시 보존");
        log("PASS  missing layer, wrong core Kz and unchanged staged FEM rejected");
        a.Lower.Alpha=.4;a.Lower.Emissivity=.7;
        foreach(string fault in new[]{"missing","wrong","nan","mask","face","id","link","duplicate","updated"})
        {
            flow.opticalFault=fault;
            Tests.Refuse(()=>flow.ApplyPanel(job,a));job.CheckMesh();
            Tests.Assert(!flow.ShellOpticsVerified && File.ReadAllText(file)=="3D+2D","광학 검증 오류 시 기존 FEM 보존 · "+fault);
        }
        flow.opticalFault="";
        var path=flow.ApplyPanel(job,a);
        job.CheckMesh();
        Tests.Assert(flow.ShellOpticsVerified && flow.OpticalWarning=="","양쪽 셸 광학 검증 성공");
        log("PASS  shell optics update/readback, independent TOP values, 9 invalid proofs rejected");
        Tests.Assert(File.ReadAllText(Path.Combine(path,"previous.fem.bak"))=="3D+2D" &&
            LayerSpec.Read(Path.Combine(path,"properties.xml")).FemHash==job.FemHash,"동일 경로 교체 및 물성 보존");
        flow.failedDetach=false;
        // Simulate a pre-free-face receipt with an already populated sandwich.
        string legacy=Path.Combine(path,"sheets.txt");
        File.WriteAllLines(legacy,File.ReadAllLines(legacy).Take(2).ToArray());
        string previous=File.ReadAllText(file);
        flow.opticalFault="wrong";
        Tests.Refuse(()=>flow.ApplyPanel(job,a));job.CheckMesh();
        Tests.Assert(previous==File.ReadAllText(file) &&
            Directory.GetFiles(file+".layers","staged-sheets.txt",SearchOption.AllDirectories).Length==1,
            "기존 재료가 있는 FEM은 새 표피와 광학값 검증 전까지 유지");
        flow.opticalFault="";
        a.Upper.Thickness=.75;var upgraded=flow.ApplyPanel(job,a);job.CheckMesh();
        Tests.Assert(File.ReadAllLines(Path.Combine(upgraded,"sheets.txt")).Length==3 &&
            File.ReadAllText(Path.Combine(upgraded,"previous.fem.bak"))==previous,"새 자유면 처리로 이전 표피 갱신");
        log("PASS  old sheet receipt refresh, failed property check retains prior FEM");
        Tests.Assert(File.ReadAllText(file).StartsWith("3D+2D/0.75"),"표피 중복 없이 재설정");
        log("PASS  NX 패널 작업 사본 검증 실패 보존 / 교체 / 반복 적용 (모의 실행)");
        var preset=LayerSpec.Defaults();preset.Check();
        Tests.Assert(preset.Core.Rho==200 && preset.Core.Kx==2 && preset.Core.Ky==2 && preset.Core.Kz==3 &&
          preset.Upper.Thickness==1 && preset.Lower.Thickness==1 && preset.Offset==2 && preset.Core.Cp==900 && preset.Upper.Rho==2780 && preset.Upper.Cp==875 && preset.Lower.Kx==121 &&
          preset.Core.Name=="Honeycomb_CORE_AL" && preset.Upper.Name=="AL2024-T3" && preset.Lower.Name==preset.Upper.Name && preset.Upper!=preset.Lower && preset.Core.Alpha==.13 && preset.Upper.Emissivity==.03,"패널 기본값");
        flow.lostOptics=true;string prior=job.FemHash;
        Tests.Refuse(()=>flow.ApplyPanel(job,preset));job.CheckMesh();
        Tests.Assert(job.FemHash==prior,"광학 카드 유실 시 기존 파일 보존");
        flow.lostOptics=false;flow.partialOptics=true;
        path=flow.ApplyPanel(job,preset);job.CheckMesh();
        Tests.Assert(flow.ShellOpticsVerified && flow.OpticalWarning=="" && !File.Exists(Path.Combine(path,"optics-requested.csv")) &&
            flow.RadiationStatus.Contains("OFF 0/1") && flow.RadiationStatus.Contains("TOP 2/2"),"미노출 코어는 광학 경고 제외");
        Tests.Assert(flow.CollectorWarning=="" && flow.RadiationStatus.Contains("컬렉터명 확인 3/3"),"실제 이름과 개수 확인");
        flow.opticalFault="name";Tests.Refuse(()=>flow.ApplyPanel(job,preset));job.CheckMesh();
        flow.opticalFault="unexposed";flow.ApplyPanel(job,preset);job.CheckMesh();
        Tests.Assert(flow.CollectorWarning.Contains("LOWER") && flow.RadiationStatus.Contains("TOP 1/2"),"미노출을 TOP으로 간주하지 않음");
        flow.opticalFault="type1";path=flow.ApplyPanel(job,preset);job.CheckMesh();
        Tests.Assert(flow.CollectorWarning=="" && File.ReadAllText(Path.Combine(path,"panel-status.txt")).Contains("Radiation Type=1 확인 2/2"),
            "빌더 및 컬렉터에서 동시에 확인해도 셸당 한 번만 집계");
        flow.opticalFault="both";Tests.Refuse(()=>flow.ApplyPanel(job,preset));job.CheckMesh();
        log("PASS  3D Radiation OFF / both 2D TOP only / reject BOTH / no optical warning for core");
        flow.partialOptics=false;flow.opticalFault="partial";
        path=flow.ApplyPanel(job,preset);job.CheckMesh();
        Tests.Assert(!flow.ShellOpticsVerified && flow.OpticalWarning.Contains("하부 흡수율"),"하부 흡수율 미적용 구분");
        Tests.Assert(flow.OpticalWarning.Contains("[PARTIAL]") && !flow.OpticalWarning.Contains("상부"),"이전 진단 파일 없이 미확인 구분");
        flow.opticalFault="all";
        path=flow.ApplyPanel(job,preset);job.CheckMesh();
        var affected=flow.OpticalWarning.Split(new[]{Environment.NewLine},StringSplitOptions.None);
        Tests.Assert(!flow.ShellOpticsVerified && affected.Length==2 &&
            affected[0].Contains("상부 흡수율") && affected[0].Contains("[CONTROL]") &&
            affected[1].Contains("하부 방사율") && affected[1].Contains("[CARD]") &&
            affected.All(x=>x.Contains("메시 1/1개") && !x.Contains("private")) &&
            File.ReadAllText(Path.Combine(path,"panel-status.txt")).Contains(flow.OpticalWarning),
            "층별 진단 코드 및 미확인 메시 수 표시");
        log("PASS  optical diagnostics per layer, verified mesh counts, private details hidden, legacy fallback");
        flow.cardStatus="first";
        path=flow.ApplyPanel(job,preset);job.CheckMesh();
        var detail=flow.OpticalWarning;
        Tests.Assert(!flow.ShellOpticsVerified && detail.Contains("[CREATE]") && detail.Contains("NX 12345") &&
            detail.Contains("4회 시도") && detail.Contains("[SLOT]") &&
            !detail.Contains("[CARD]") && !detail.Contains("private") && !detail.Contains("조회 실패") &&
            detail.Contains("설치 카탈로그 없음") && detail.Contains("NX에서 카드 형식 확인") &&
            File.ReadAllText(Path.Combine(path,"panel-status.txt")).Contains(detail),"광학 카드별 상세 코드 및 NX 오류 표시");
        flow.cardStatus="copy";
        flow.ApplyPanel(job,preset);job.CheckMesh();Tests.Assert(flow.OpticalWarning.Contains("[COPY]"),"복제 실패 표시");
        flow.cardStatus="second";
        path=flow.ApplyPanel(job,preset);job.CheckMesh();
        detail=flow.OpticalWarning;
        Tests.Assert(!flow.ShellOpticsVerified && detail.Contains("[DISCOVERY]") && !detail.Contains("private") &&
            detail.Contains("호환 형식을 찾지 못함") && detail.Split(new[]{"[CARD]"},StringSplitOptions.None).Length==2,
            "광학 카드 형식 누락 및 진단 파일 오류 시 미적용 유지");
        flow.opticalFault="";
        path=flow.ApplyPanel(job,preset);job.CheckMesh();
        Tests.Assert(flow.ShellOpticsVerified && flow.OpticalWarning=="","확인된 값에 대해 탐색 경고 표시 금지");
        log("PASS  card discovery, creation, copy, link and NX error codes, measured results take precedence");
        log("PASS  AL2024-T3, 코어 기본값 / 광학 미적용 구분 / 재열기 유실 차단");
        // The two adjacent HEX solids have separate node labels at their
        // coincident interface. Only ten external faces may be coated.
        Tests.Assert(flow.RadiationStatus.Contains("Null Shell 자유면 10개") &&
            File.ReadAllText(Path.Combine(path,"panel-status.txt")).Contains("Null Shell 자유면 10개") &&
            File.ReadAllText(Path.Combine(path,"sheets.bak"))=="3D+2D","접합면 제외 및 기존 표피 사본 보존");
        flow.IncludeNullShell=false;
        path=flow.ApplyPanel(job,preset);job.CheckMesh();
        Tests.Assert(!File.ReadAllText(file).Contains("#NULL") && !flow.RadiationStatus.Contains("Null Shell") &&
            !File.Exists(Path.Combine(path,"null-shell-readback.tsv")),"Null Shell 해제 시 기존 3층만 저장");
        flow.IncludeNullShell=true;
        foreach(string fault in new[]{"missing","missingFace","mated","mesh","collector","thin","tri","swap","noPlan","badPlan","noSave","vb"})
        {
            flow.nullFault=fault;
            string original=File.ReadAllText(file),originalHash=job.FemHash;
            Tests.Refuse(()=>flow.ApplyPanel(job,preset));job.CheckMesh();
            Tests.Assert(originalHash==job.FemHash && original==File.ReadAllText(file),
                "Null Shell 검사 오류 시 FEM 보존 · "+fault);
        }
        flow.nullFault="";
        for(int attempt=0;attempt<2;attempt++)
        {
            path=flow.ApplyPanel(job,preset);job.CheckMesh();
            Tests.Assert(File.ReadAllText(file).Split(new[]{"#NULL"},StringSplitOptions.None).Length==2 &&
                File.ReadAllText(Path.Combine(path,"sheets.bak"))=="3D+2D","Null Shell 재적용 시 중복 방지");
        }
        log("PASS  Null Shell 10 free faces, disabled mode, 8 invalid proofs rejected, repeat from clean sheets");
        CheckRecovery(job,log);
        // A saved 0.58 snapshot may already have two skins. Reuse those instead of re-meshing.
        var batch=new PanelTestFlow();
        var sequence=new System.Collections.Generic.List<string>();
        batch.LayerProgress=sequence.Add;
        string initial=job.Fem;
        string done=batch.FinishPanel(job,LayerSpec.Defaults());
        job.CheckMesh();
        Tests.Assert(batch.callsLog=="coat nullcoat top topcheck coatcheck " && batch.NullShellFaces==10 && batch.ShellOpticsVerified &&
            batch.LastPanelFolder==done && File.ReadAllText(Path.Combine(done,"applied.txt"))==batch.PanelSummary &&
            !batch.RetriedOptics && job.Fem==initial && sequence.Any(t=>t.Contains("Surface Coat")) &&
            sequence.Any(t=>t.Contains("Optical Property")),"기존 FEM 표피 재사용 후 열물성, 광학, Null Shell 확인");
        var info=LayerWindow.Values(LayerSpec.Defaults());
        var alpha=LayerWindow.InputIndex(1,7);
        var epsilon=LayerWindow.InputIndex(1,8);
        Tests.Assert(alpha==28 && epsilon==29 && LayerWindow.InputIndex(0,7)==7 &&
                LayerWindow.InputIndex(2,8)==26 && info[alpha]=="0.13" && info[epsilon]=="0.03","광학값 위치");
        info[alpha]="0.22";info[epsilon]="0.54";
        var changed=new PanelTestFlow{joint=true};
        var phases=new System.Collections.Generic.List<int>();
        changed.LayerProgress=phaseName=>phases.Add(changed.LayerPercent);
        var changedSpec=LayerWindow.ReadInputs(info,changed);
        Tests.Assert(changed.IncludeNullShell && changedSpec.NullAlpha==.22 && changedSpec.NullEmissivity==.54 &&
            changedSpec.Core.Alpha==.13 && changedSpec.Upper.Alpha==.13 && changedSpec.Lower.Emissivity==.03,
            "코어 열 입력은 자유면에만 전달");
        string props=changed.FinishPanel(job,changedSpec);
        job.CheckMesh();
        Tests.Assert(changed.callsLog=="coat nullcoat top coatcheck ","신규 단일 재열기 검증");
        var checkedHash=job.FemHash;
        foreach(var fault in new[]{"nullMissing","nullStale","nullSave","nullBottom","nullType"})
        {
            var reject=new PanelTestFlow{joint=true,nullFault=fault};
            Tests.Refuse(()=>reject.FinishPanel(job,changedSpec));
            job.CheckMesh();
            Tests.Assert(job.FemHash==checkedHash,"단일 재열기 실패 시 직전 FEM 보존");
        }
        log("PASS  Combined reopen: 5 to 4 host journal steps, stale/missing/changed/bottom/type rejected");
        var restored=LayerWindow.Values(LayerSpec.Read(Path.Combine(props,"properties.xml")));
        Tests.Assert(changed.NullShellFaces==10 && restored[alpha]=="0.22" && restored[epsilon]=="0.54" &&
            File.ReadAllText(Path.Combine(props,"null-optics-readback.tsv")).Contains("NULL\tTOP\t0.22\t0.54") &&
            changed.RadiationStatus.Contains("OFF 1/1") && changed.RadiationStatus.Contains("TOP 2/2"),
            "자동 Null Shell Top 저장 및 3D Radiation OFF");
        Tests.Assert(new[]{5,40,58,68,80,90}.All(n=>phases.Contains(n)) &&
            phases.SequenceEqual(phases.OrderBy(n=>n)),"물성 진행 단계");
        info[alpha]=" ";
        Tests.Refuse(()=>LayerWindow.ReadInputs(info,changed));
        info[epsilon]="";
        Tests.Assert(LayerWindow.ReadInputs(info,changed)!=null && !changed.IncludeNullShell,"두 칸을 비우면 제외");
        info[alpha]="0";info[epsilon]="1";
        Tests.Assert(LayerWindow.ReadInputs(info,changed).NullAlpha==0 && changed.IncludeNullShell,"0,1 유효");
        info[epsilon]="";
        Tests.Refuse(()=>LayerWindow.ReadInputs(info,changed));
        log("PASS  Core column drives free-face Null Shell Top · independent values / blank pair / partial pair / endpoints / readback / progress");
        // A second press after a partially populated optical table must reconstruct from clean skins.
        foreach(bool retryWorks in new[]{true,false})
        {
            var second=new PanelTestFlow{opticalFault="partial",retryWorks=retryWorks};
            string output=second.FinishPanel(job,LayerSpec.Defaults());
            job.CheckMesh();
            Tests.Assert(second.callsLog=="coat nullcoat top topcheck coatcheck coat(retry) nullcoat(retry) top topcheck coatcheck(retry) " &&
                second.RetriedOptics && second.ShellOpticsVerified==retryWorks && (second.OpticalWarning=="")==retryWorks &&
                second.NullShellFaces==10 && File.Exists(Path.Combine(output,"optics-retry.txt"))!=retryWorks &&
                File.ReadAllText(file).Split(new[]{"#NULL"},StringSplitOptions.None).Length==2,
                "광학 카드 분리 재시도 성공 또는 기존 확인 결과 보존");
        }
        ResultPaths.Start();
        try
        {
            var session=new PanelTestFlow();
            string src=Path.Combine(folder,"Panel.prt");File.WriteAllText(src,"source");
            var root=Job.New(src,false);
            ResultPaths.Begin(root);
            ResultPaths.Export(root,src,part);
            var runtime=Job.New(part,true);
            runtime.Folder=folder;runtime.QuickGeometry="NativeSweep=True";
            runtime.Fem=Path.Combine(ResultPaths.Root(root),"Panel_i.fem");
            File.WriteAllText(runtime.Fem,"3D");runtime.FemHash=Job.Version(runtime.Fem);
            session.FinishPanel(runtime,LayerSpec.Defaults());runtime.CheckMesh();
            session.FinishPanel(runtime,LayerSpec.Defaults());runtime.CheckMesh();
            var shown=PanelDisplay.Read(runtime);
            Tests.Assert(shown.View(1,2).Faces.Count(f=>f.Tint==1 || f.Tint==2)==4 && shown.Core.HexCount==2,
                "물성 적용 후 FEM 표시");
            Tests.Assert(session.ShellOpticsVerified && session.NullShellFaces==10 &&
                Directory.GetFileSystemEntries(ResultPaths.Root(root)).Length==3 &&
                !Directory.Exists(runtime.Fem+".layers") && File.ReadAllText(Path.Combine(ResultPaths.Root(root),"Panel.log")).Contains("물성 적용 완료"),
                "물성 재적용 후 세 파일만 유지");
            log("PASS  Panel 0.99.4 two full property passes, verified optics and Null Shell, no output sidecars");
        }
        finally{ResultPaths.End();}
        var bare=new PanelTestFlow();
        string bareFile=Path.Combine(folder,"new_FEM_thermal.fem");
        File.WriteAllText(bareFile,"3D");
        var raw=Job.New(part,true);
        raw.Folder=folder;raw.Fem=bareFile;raw.FemHash=Job.Version(bareFile);raw.QuickGeometry="NativeSweep=True";
        bare.FinishPanel(raw,LayerSpec.Defaults());raw.CheckMesh();
        Tests.Assert(bare.callsLog=="coat(2D) coatcheck(2D) coat nullcoat top topcheck coatcheck " &&
            bare.NullShellFaces==10 && bare.ShellOpticsVerified && !bare.RetriedOptics,
            "3D만 있는 FEM에서 상하 셸 생성, 물성, 광학, Null Shell 순서");
        bare.callsLog="";bare.IncludeNullShell=false;
        bare.FinishPanel(raw,LayerSpec.Defaults());raw.CheckMesh();
        Tests.Assert(bare.callsLog=="coat coatcheck " && bare.NullShellFaces==0 && bare.ShellOpticsVerified &&
            !File.ReadAllText(raw.Fem).Contains("#NULL"),"Null Shell 선택 해제 및 재생성 방지");
        string old=raw.FemHash;
        bare.IncludeNullShell=true;bare.nullFault="vb";
        Tests.Refuse(()=>bare.FinishPanel(raw,LayerSpec.Defaults()));raw.CheckMesh();
        Tests.Assert(old==raw.FemHash && bare.NullShellFaces==0 && !bare.ShellOpticsVerified,"실패 후 이전 성공 표시 제거");
        log("PASS  One-click FEM, existing skins and bare HEX8, both optical retries, no duplicated coat, rollback");

        string beforeSurface=File.ReadAllText(raw.Fem);
        foreach(string fault in new[]{"partial","node","dup","changed"})
        {
            var broken=new OnlyCoat{fault=fault};
            Tests.Refuse(()=>broken.EnsureCoreSurface(raw));raw.CheckMesh();
            Tests.Assert(broken.runs==2 && broken.NullShellFaces==0 && raw.FemHash==old && File.ReadAllText(raw.Fem)==beforeSurface,
                "bad readback kept previous coated FEM · "+fault);
        }
        foreach(string fault in new[]{"nullBottom","nullStale","nullType","nullSave","nullMissing"})
        {
            var broken=new OnlyCoat{fault=fault};
            Tests.Refuse(()=>broken.EnsureCoreSurface(raw,.23,.48));raw.CheckMesh();
            Tests.Assert(broken.runs==1 && broken.NullShellFaces==0 && raw.FemHash==old &&
                File.ReadAllText(raw.Fem)==beforeSurface,"failed optical re-open kept FEM · "+fault);
            var automatic=new PanelTestFlow{nullFault=fault};
            Tests.Refuse(()=>automatic.FinishPanel(raw,LayerSpec.Defaults()));raw.CheckMesh();
            Tests.Assert(raw.FemHash==old && File.ReadAllText(raw.Fem)==beforeSurface,"one click optical failure · "+fault);
        }
        var draft=LayerWindow.Values(LayerSpec.Defaults());
        Tests.Assert(draft.Length==30 && draft[28]=="0.13" && draft[29]=="0.03","Null default alpha and IR");
        draft[28]="0.24";draft[29]="0.65";draft[7]="0.36";draft[26]="0.40";
        var custom=LayerWindow.Parse(draft,true);
        Tests.Assert(custom.NullAlpha==.24 && custom.NullEmissivity==.65 && custom.Upper.Alpha==.36 &&
            custom.Lower.Emissivity==.4 && custom.Core.Alpha==.13,"independent input");
        foreach(string badValue in new[]{"-0.01","1.3","NaN","x",""})
        {
            draft[28]=badValue;
            Tests.Refuse(()=>LayerWindow.Parse(draft,true));
            LayerWindow.Parse(draft,false);
        }
        var only=new OnlyCoat();
        string outputDir=only.EnsureCoreSurface(raw,.42,.71);
        var savedShell=LayerSpec.Read(Path.Combine(outputDir,"properties.xml"));
        Tests.Assert(savedShell.NullAlpha==.42 && savedShell.NullEmissivity==.71 &&
            savedShell.Upper.Alpha==.13 && savedShell.Lower.Emissivity==.03,"dedicated fields persist");
        log("PASS  Independent Null Shell inputs and 10 optical rollback paths");
        string savedVersion=raw.FemHash;
        var display=CoreSurface.Load(raw,outputDir);
        Tests.Assert(only.NullShellFaces==10 && display.HexCount==0 && display.Faces.Length==10 &&
            File.ReadAllText(raw.Fem)==beforeSurface+"#NULL" && LayerSpec.Read(Path.Combine(outputDir,"properties.xml")).FemHash==savedVersion,
            "coat adds QUAD4 only, preserving materials");
        only.EnsureCoreSurface(raw,.42,.71);
        Tests.Assert(raw.FemHash==savedVersion && only.runs==4 && File.ReadAllText(raw.Fem)==beforeSurface+"#NULL",
            "no duplicate, no rewrite on repeat");
        var afterOnly=new PanelTestFlow();
        afterOnly.FinishPanel(raw,LayerSpec.Defaults());raw.CheckMesh();
        Tests.Assert(afterOnly.callsLog=="coat nullcoat top topcheck coatcheck " && File.ReadAllText(raw.Fem).Split(new[]{"#NULL"},StringSplitOptions.None).Length==2,
            "verified sheet snapshot reuse after direct Surface Coat");
        log("PASS  Standalone VB routing, existing properties, QUAD4 readback, reapply and four rollback cases");

        foreach(double bad in new[]{-1,1.1,double.NaN})
        {
            bool failed=false;
            try{a.Core.Alpha=bad;a.Check();}catch(InvalidDataException){failed=true;}
            Tests.Assert(failed,"광학 물성 범위 검사");
        }
        log("PASS · 표피 2D / 코어 3D / 표피 2D · 오프셋, 대응 번호, 광학 및 직교 물성, UNV, VTK");
    }
}
}
