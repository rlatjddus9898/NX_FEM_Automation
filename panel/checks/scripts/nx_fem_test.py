"""Exercise the actual C# mesh journal across create/reopen processes.

The small NX API double stores labels, coordinates and connectivity in
a private test fixture. This is not a Siemens file writer or solver test.
"""
from pathlib import Path
import csv
import math
import os
import re
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1] / "source"

HARNESS = '''
    static void Statistics()
    {
        Console.WriteLine("attempts="+TestFem.Attempts+" undos="+TestFem.Undos+
            " size="+TestFem.LastSize.ToString("R")+" template="+TestFem.UsedTemplate+
            " polygon="+TestFem.Recreated+" purged="+TestFem.Purged+" validated="+TestFem.Validated);
    }
    public static int Main(string[] args)
    {
        System.Threading.Thread.CurrentThread.CurrentCulture=CultureInfo.InvariantCulture;
        dir=args[0];
        bool verify=args[1]=="verify";
        TestFem.Fault=args[3];
        cfg["Action"]=args[1];
        if(TestFem.Fault!="env-only") cfg["NxInstallRoot"]=FileAt("Program Files/Siemens/NX2007");
        cfg["NativeSweep"]="True";
        cfg["WorkPart"]=FileAt("선택한 패널_i.prt");
        cfg["MasterPath"]=FileAt("SIDE_CLOSURE PANEL.PRT");
        // A mistaken child alias can never waive the master, I_PRT or FEM.
        cfg["ChildParts"]="SUB PLATE|SIDE_CLOSURE PANEL|선택한 패널_i|stage.fem";
        cfg["Output"]=verify?"":FileAt("stage.fem");
        if(TestFem.Fault=="same-base") cfg["Output"]=FileAt("선택한 패널_i.fem");
        cfg["Source"]=verify?FileAt("stage.fem"):cfg["WorkPart"];
        cfg["MeshOnly"]="True";
        cfg["Mating"]=(TestFem.Fault!="disabled").ToString();
        cfg["Solver"]=TestFem.ThermalSolver;
        cfg["Analysis"]="Thermal";
        cfg["SweepAuto"]=(args[2]=="sweep-auto").ToString();
        cfg["SweepSize"]=args[4];
        cfg["SweepMin"]="0";
        cfg["SweepHint"]=Environment.GetEnvironmentVariable("SIM_WARM_SIZE")??"";
        session=new Session(); uf=new UFSession();
        try
        {
            if (verify) Verify();
            else
            {
                Fem();
                TestFem.Require(TestFem.Closed && TestFem.UsedTemplate,"new thermal template FEM must be saved and closed");
            }
            TestFem.Require(TestFem.Active==0 && TestFem.Maps==0 && PartLoadStatus.Active==0 && !TestFem.Marked,
                            "leaked builder, undo mark, label map or load status");
            Console.WriteLine("OK nodes="+TestFem.Current.BaseFEModel.Grid.Nodes.Count+
                " elements="+TestFem.Current.BaseFEModel.Grid.Elements.Count);
            Statistics();
            return 0;
        }
        catch(Exception e)
        {
            var cause=e.GetBaseException();
            NXException nx=cause as NXException;
            Console.WriteLine((TestFem.Active==0 && TestFem.Maps==0 && PartLoadStatus.Active==0 &&
                               !TestFem.Marked?"STOP ":"LEAK ")+
                (nx==null?"":"NX "+nx.ErrorCode+" ")+e.Message+" | "+cause.Message+" | "+femStage);
            Statistics();
            return 1;
        }
    }
'''


def compile_journal(work, legacy=False):
    src = (SRC / 'Nx.cs').read_text(encoding='utf-8-sig')

    def section(start, end):
        i = src.index(start)
        return src[i:src.index(end, i)]

    # Compile all production FEM code against a double that exposes mesh
    # builders and label maps, but no manual node or element creation APIs.
    journal = ('#define PANEL_FEM\n#define PANEL_SWEEP\n' +
               section('using System;', '    static Body BodyOf(') +
               section('    static void Save(', '    static double Area(') +
               section('    static void StopIfRequested()', '    static bool Crosses(') +
               section('    static int[] Integers(', '    static void SearchFolders(') +
               HARNESS +
               '}\n' + src[src.index('// NX compiles this journal'):] + '\n' +
               re.sub(r'(?m)^using [^;]+;', '', (SRC/'Geometry.cs').read_text(encoding='utf-8-sig')))
    journal = re.sub(r'(?m)^using NXOpen\.(?:Assemblies|Features);', '', journal)
    for forbidden in ('NodeElementManager', 'NodeElementMgr', 'CreateMultipleNodeCreateBuilder',
                      'CreateMultipleElementCreateBuilder', 'CreateElementCreateBuilder',
                      'NewBaseDisplay(', '.Sf.CreateFem('):
        assert forbidden not in journal, ('disallowed FEM creation path',forbidden)
    for required in ('CreateMesh3dHexBuilder(', '.CommitMesh()', 'SetPolygonBodyResolutionOnFemBodies',
                     'GetMeshes()', 'AddObjectsToDeleteList('):
        assert required in journal, ('missing CAE operation',required)
    cs = work/'Journal.cs'
    cs.write_text(journal, encoding='utf-8')
    refs = Path(os.environ["PANEL_NET48_REF"])
    exe = work/('LegacyFem.exe' if legacy else 'TestFem.exe')
    subprocess.run(['mcs', '-langversion:5', '-nostdlib', '-noconfig',
                    *(['-define:LEGACY_MATING'] if legacy else []),
                    '-r:'+str(refs/'mscorlib.dll'), '-r:'+str(refs/'System.dll'),
                    '-out:'+str(exe), str(cs), str(HERE/'NxFemShim.cs')], check=True)
    return exe


def sweep_grid(work, solids, expected_size=None):
    """Cross-check the journal's actual mesh readback, not the simulated NX inputs."""
    def rows(file):
        return (work/file).read_text(encoding="utf-8-sig").splitlines()
    value,nb,nn,ne=rows("sweep-result.txt")[0].split("|")
    size=float(value)
    if expected_size is not None:
        assert abs(size-expected_size)<1e-6,(size,expected_size)
    n,k=math.ceil(20/size),math.ceil(10/size)
    assert (int(nb),int(nn),int(ne))==(solids,(solids*n+1)*(n+1)*(k+1),solids*n*n*k)
    assert not rows("lower.csv") and not rows("upper.csv")
    nodes={}
    for i,line in enumerate(rows("nodes.csv"),1):
        key,x,y,z=line.split(',')
        assert int(key)==i
        nodes[i]=(float(x),float(y),float(z))
    assert len(nodes)==int(nn)
    cells=rows("core.csv")
    assert len(cells)==int(ne)
    volumes=[0.]*solids
    for i,line in enumerate(cells,1):
        key,*corner=map(int,line.split(','))
        assert key==i and len(corner)==8 and len(set(corner))==8
        points=[nodes[node] for node in corner]
        coords=[sorted(set(axis)) for axis in zip(*points)]
        assert all(len(axis)==2 for axis in coords)
        (x0,x1),(y0,y1),(z0,z1)=coords
        assert points==[(x0,y0,z0),(x1,y0,z0),(x1,y1,z0),(x0,y1,z0),
                        (x0,y0,z1),(x1,y0,z1),(x1,y1,z1),(x0,y1,z1)]
        volumes[int((x0+x1)/40)]+=(x1-x0)*(y1-y0)*(z1-z0)
    assert all(abs(v-4000)<.00001 for v in volumes),volumes
    trace=list(csv.DictReader(rows("sweep-properties.csv")))
    assert trace and all(r["status"] in ("VERIFIED","COPIED","OUTPUT") for r in trace)
    assert rows("sweep-attempts.csv")
    assert rows("sweep-template.txt")==["NX SPACE SYSTEMS THERMAL|Thermal"]
    labels=rows("sweep-labels.csv")
    assert len(labels)==int(nn)+int(ne) and labels[0]=="N,1,101" and labels[int(nn)]=="E,1,301"
    assert "MinScaledJacobian=1" in rows("sweep-quality.txt")
    return size


def sweep_cases(root,exe,alternate):
    # Native mode receives just an I_PRT. No derive.geometry, layer files,
    # prepared connectivity or precomputed mesh are available to the journal.
    def prepare(name):
        work=root/("3D Sweep "+name)
        work.mkdir()
        (work/"선택한 패널_i.prt").write_text("I_PRT")
        home=work/"Program Files/Siemens/NX2007/SIMULATION/templates"
        home.mkdir(parents=True)
        alt=work/"NX templates"
        alt.mkdir()
        for folder in (home,alt):
            for wrong in ("femnastranmetric.fem","femspacesysthermalenglish.fem","NX_Space_Systems_Thermal_mm.fem"):
                (folder/wrong).write_text("reject")
            if name=="palette-only":
                (folder/"fem.pax").write_text('<PaletteEntry><Presentation name="Space Systems Thermal"/><Units>Metric</Units><Filename>femspacesysthermalmetric.fem</Filename></PaletteEntry>')
            (folder/"thermal.pax").write_text("<PaletteEntry><Filename>femnastranmetric.fem</Filename></PaletteEntry>")
            if name!="no-template":
                (folder/"femspacesysthermalmetric.fem").write_text("template" if name!="empty-template" else "")
        return work

    def run(work,action,fault="",size=0,auto=False,fail=False,reason="",tool=None,hint=None):
        mode="sweep-auto" if auto else "sweep"
        env={k:v for k,v in os.environ.items() if not k.startswith('UGII_')}
        env["SIM_WARM_SIZE"]="" if hint is None else str(hint)
        if fault in ("env-only","priority","no-template","empty-template"):
            env["UGII_TEMPLATE_DIR"]=str(work/"NX templates")
        output=work/"stage.fem"
        saved=output.read_bytes() if output.exists() else None
        audit_path=work/"sweep-properties.csv"
        prior=audit_path.read_text(encoding="utf-8-sig") if audit_path.exists() else ""
        # Minimum grid writes and reopens 12,000 HEXA8 cells even on shared CI hosts.
        limit_seconds = 120 if fault == "min-limit" else 18
        p=subprocess.run(["mono",str(tool or exe),str(work),action,mode,fault,str(size)],
                         stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=limit_seconds,env=env)
        text=p.stdout.strip()
        if action=="verify":
            assert saved and output.read_bytes()==saved, "verification changed the FEM"
            assert "purged=0" in text and "attempts=0" in text,text
        if reason:
            assert reason in text,(reason,text)
        assert "shim:" not in text and "LEAK " not in text,text
        assert (work/"선택한 패널_i.prt").read_text()=="I_PRT"
        assert not (work/"panel_layers.prt").exists()
        if fail:
            assert p.returncode==1 and "STOP " in text,text
            if action=="fem" and fault!="unsaved":
                assert not output.exists(),text
        else:
            assert p.returncode==0 and "OK nodes=" in text,text
            if action=="fem":
                assert "template=True polygon=True" in text,text
                assert ("purged=2" if fault=="dirty" else "purged=0") in text,text
                assert "validated="+str(0 if fault=="validate-3520035" else attempts(text)[0]) in text,text
                template=(work/"sweep-cae-template.txt").read_text(encoding="utf-8-sig").strip()
                trace=(work/"template-search.txt").read_text(encoding="utf-8-sig")
                for label,mode,trials in [("name-only","filename",1),("absolute-only","absolute",2),
                                          ("native-only","native-filename",3),("palette-only","presentation",5)]:
                    if fault==label:
                        assert trace.count("시도 · ")==trials and "선택 완료 · "+mode+" · " in trace,trace
                assert template.startswith(("NX default" if fault=="native-only" else "FemTemplate")+"|Millimeters|"),template
                home=work/("NX templates" if fault=="env-only" else "Program Files/Siemens/NX2007/SIMULATION/templates")
                target=home/"femspacesysthermalmetric.fem"
                assert template.split("|")[-1]==str(target) and target.read_text()=="template",template
                assert "nastran" not in (work/"template-search.txt").read_text(encoding="utf-8-sig").lower()
                audit=audit_path.read_text(encoding="utf-8-sig")
                props=list(csv.DictReader(audit.splitlines()))
                # A clean NX retry in the same directory can retain the first
                # session's diagnostic rows. Check each new attempt exactly once.
                if prior and len(audit)>len(prior) and audit.startswith(prior):
                    props=props[len(list(csv.DictReader(prior.splitlines()))):]
                fields={"automatic size option bool":"False","automatic element size factor":"1",
                        "split poor quads bool":"False","suppress hole option bool":"False","midnodes":"0",
                        "template display name":"Template-default","successful element size":"NX output"}
                if fault=="complex":
                    fields["template edge distribution"]="CAE template"
                size_key={"element-size":"element size","source-size":"source element size"}.get(
                    fault,"quad mesh overall edge size")
                width=len(fields)+1
                assert len(props)==width*attempts(text)[0],audit
                for start in range(0,len(props),width):
                    trial=props[start:start+width]
                    mm=trial[0]["size_mm"]
                    assert all(row["size_mm"]==mm for row in trial)
                    assert {row["property"]:row["value"] for row in trial}==dict(fields,**{size_key:mm+" MilliMeter"}),trial
                    for row in trial:
                        state={"successful element size":"OUTPUT","template edge distribution":"COPIED"}.get(
                            row["property"],"VERIFIED")
                        assert row["status"]==state,row
            else:
                stamp=(work/"sweep-verified.txt").read_text(encoding="utf-8-sig").strip()
                result=(work/"sweep-result.txt").read_text(encoding="utf-8-sig").strip()
                assert stamp=="CAE|High|CommitMesh|"+result
            assert (work/"stage.fem").is_file()
            mating=(work/"nx-mating.txt").read_text(encoding="utf-8-sig")
            prefix="SINGLE|0|" if fault=="single" else ("CREATED|2|" if action=="fem" else "VERIFIED|2|")
            assert mating.startswith(prefix),mating
        print('PASS native',mode,action,fault or "normal",text.splitlines()[-1],flush=True)
        return text

    def attempts(text):
        m=re.search(r'attempts=(\d+) undos=(\d+)',text)
        assert m,text
        return tuple(map(int,m.groups()))

    for name,size in [("large-grid",2),("coarse",20),("fine",5),("fractional",12.345)]:
        work=prepare(name)
        report=run(work,"fem",size=size)
        assert attempts(report)==(1,0),report
        sweep_grid(work,3,size)
        run(work,"verify",size=size)
        sweep_grid(work,3,size)
    for fault in ("link","wrong-template","lost-mate","node","cell","lost-zone","lost-polygon"):
        run(work,"verify",fault,size=size,fail=True)

    proof=work/"sweep-cae-template.txt"
    original=proof.read_bytes()
    proof.write_text("FemTemplate|Millimeters|femnastranmetric.fem")
    run(work,"verify","wrong-seed",size=size,fail=True,reason="기록")
    proof.write_bytes(original)
    for evidence in ("sweep-cae-template.txt","sweep-properties.csv"):
        path=work/evidence
        saved=path.read_bytes()
        path.unlink()
        run(work,"verify","missing-"+evidence,size=size,fail=True,reason="기록")
        path.write_bytes(saved)

    for fault in ("name-only","absolute-only","native-only","palette-only","nxroot","env-only","filename","dirty","priority","source-size","element-size","complex"):
        work=prepare(fault)
        run(work,"fem",fault,size=10)
        run(work,"verify",fault,size=10)
        sweep_grid(work,3,10)

    for fault in ("validate-3520035","valid-3520035","list-3520035","multi-3520035"):
        work=prepare(fault)
        report=run(work,"fem",fault,auto=True)
        assert attempts(report)==((4,1) if fault=="multi-3520035" else (1,0)),report
        run(work,"verify",fault,auto=True)
        sweep_grid(work,3,30)
        assert "3520035" in (work/"nx.log").read_text(encoding="utf-8-sig")
    for fault,call,expected in (("commit-3520035","CommitMesh.Automatic",(2,2)),
                                ("unknown-3520035","GetElementTypeNames",(0,0))):
        work=prepare(fault)
        report=run(work,"fem",fault,auto=True,fail=True,reason=call)
        assert attempts(report)==expected and "3520035" in report,report
        assert len((work/"sweep-attempts.csv").read_text(encoding="utf-8-sig").splitlines())<=3
    work=prepare("single")
    run(work,"fem","single",size=10)
    run(work,"verify","single",size=10)
    sweep_grid(work,1,10)

    # A zero auto input is the actual window command. NX must derive
    # the search ceiling from the largest 20 x 20 x 10 solid diagonal.
    work=prepare("auto-bound")
    report=run(work,"fem",auto=True)
    assert attempts(report)==(1,0),report
    sweep_grid(work,3,30)
    run(work,"verify",auto=True)
    work=prepare("auto")
    report=run(work,"fem","refine",auto=True)
    trials,undos=attempts(report)
    assert trials>2 and trials-1==undos,report
    accepted=sweep_grid(work,3)
    assert accepted==12 and trials==6,accepted
    trace=(work/"sweep-attempts.csv").read_text(encoding="utf-8-sig").splitlines()[1:]
    assert [float(t.split(',')[0]) for t in trace]==[30,15,7,11,13,12],trace
    assert len(trace)==trials and trace[0].startswith('30,FAIL,') and ',COMMIT,' in trace[-1],trace
    assert all((float(line.split(',')[0])>12.35)==(',FAIL,' in line) for line in trace)
    run(work,"verify","refine",auto=True)
    sweep_grid(work,3,accepted)

    original=[(work/n).read_bytes() for n in ("core.csv","sweep-result.txt","sweep-verified.txt")]
    warm=prepare("warm")
    reused=run(warm,"fem","refine",auto=True,hint=accepted)
    assert attempts(reused)==(1,0),reused
    run(warm,"verify","refine",auto=True,hint=accepted)
    sweep_grid(warm,3,accepted)
    assert original==[(warm/n).read_bytes() for n in ("core.csv","sweep-result.txt","sweep-verified.txt")]
    print('PASS cold',trials,'warm 1 at',accepted,'mm, identical connectivity and readback',flush=True)
    bad=prepare("bad-hint")
    retry=run(bad,"fem","refine",auto=True,hint=13)
    assert attempts(retry)[0]==trials+1,retry
    run(bad,"verify","refine",auto=True,hint=13)
    assert original==[(bad/n).read_bytes() for n in ("core.csv","sweep-result.txt","sweep-verified.txt")]
    print("PASS rejected hint, original automatic search and reopen",flush=True)
    for fault,expect in (("min-limit",1),("fine-limit",6),("fractional-bound",30),("refine",12)):
        fresh=prepare("integer-"+fault)
        report=run(fresh,"fem",fault,auto=True,hint=5.125)
        sizes=[float(t.split(',')[0]) for t in (fresh/"sweep-attempts.csv").read_text(encoding="utf-8-sig").splitlines()[1:]]
        assert sizes and all(v>=1 and v.is_integer() for v in sizes) and sizes[-1]==expect,sizes
        assert sizes[0]==30 and attempts(report)[0]==len(sizes),sizes
        run(fresh,"verify",fault,auto=True)
        sweep_grid(fresh,3,expect)
        print('PASS integer candidates',fault,sizes,flush=True)
    tiny=prepare("tiny")
    report=run(tiny,"fem","tiny-bound",auto=True,fail=True,reason="소수 크기")
    assert attempts(report)[0]==0
    work=prepare("manual-rejected")
    report=run(work,"fem","refine",size=13,fail=True,hint=accepted)
    assert attempts(report)[0]==1,report
    work=prepare("none")
    report=run(work,"fem","no-size",auto=True,fail=True)
    assert attempts(report)[0]==5,report
    for fault in ("no-solids","missing-zone","wrong-shape","collapsed","inverted","invalid-mesh","ignored-size",
                  "template-906","mating-906","sweep-906"):
        work=prepare(fault)
        report=run(work,"fem",fault,size=10,fail=True)
        if fault.endswith("-906"):
            assert "906" in report and attempts(report)[0]==int(fault=="sweep-906"),report

    # Dirty templates contain two pre-existing meshes and stale nodes. Purge
    # all of them before mating and meshing; never ignore a failed deletion.
    for fault in ("same-base","missing-selection","no-template","empty-template","wrong-solver","wrong-analysis","wrong-units",
                  "polygon-ignored","bad-recreate","polygon-906","recreate-906",
                  "purge-add","purge-update","purge-unrelated","purge-noop","purge-orphans","purge-906",
                  "short-recreate","copy-fail","missing-size","ignored-bool","property-906",
                  "invalid-builder","validate-906","unsupported","disabled","partial","empty","rollback-fail"):
        work=prepare(fault)
        report=run(work,"fem",fault,size=10,fail=True)
        assert attempts(report)[0]==0,report
        if fault=="same-base":
            assert "같은 기본 이름" in report and not (work/"선택한 패널_i.fem").exists()
        if fault=="missing-selection":
            trace=(work/"template-search.txt").read_text(encoding="utf-8-sig")
            assert trace.count("시도 · ")==4 and "selected template" in report and "template=False" in report,report
        if fault=="no-template":
            trace=(work/'template-search.txt').read_text(encoding="utf-8-sig")
            assert "femspacesysthermalmetric.fem" in trace and "nastran" not in trace.lower()
            assert 'template=False' in report and 'Space Systems Thermal' in report,report
        if fault.endswith("-906"):
            assert "906" in report,report

    work=prepare("legacy-mating")
    run(work,"fem",size=10,tool=alternate)
    run(work,"verify",size=10,tool=alternate)
    assert '미제공' in (work/'nx-mating.txt').read_text(encoding='utf-8-sig')

    # Opening and reference classification remains shared by CAD and FEM.
    for fault in ('hardware','children'):
        work=prepare(fault)
        run(work,'fem',fault,size=10)
        run(work,'verify',fault,size=10)
        log=(work/'nx.log').read_text(encoding='utf-8-sig')
        assert log.count('하위 파일 없음 · 건너뜀')==(4 if fault=='hardware' else 8),log
        if fault=='children':
            assert '자체 형상 로드' in log
            run(work,'verify','work-missing',size=10,fail=True,reason='641044')
            run(work,'verify','source-missing',size=10,fail=True,reason='641044')
    for fault,reason in [('incomplete','부분 로드'),('foreign','SIBLING.prt'),
                         ('master-missing','SIDE_CLOSURE PANEL.prt'),('link-missing','WAVE_M3.PRT'),
                         ('source-missing','641044'),('unknown','파일명 없음'),
                         ('damaged','NX 906'),('redirect','요청한 파일')]:
        run(prepare(fault),'fem',fault,size=10,fail=True,reason=reason)

    for fault in ('master','creation','update','save','unsaved','stop','type-list','destroy'):
        work=prepare(fault)
        if fault=='stop':
            (work/'fem.stop').write_text('stop')
        run(work,'fem',fault,size=10,fail=True,
            reason={'unsaved':'Save','stop':'중지'}.get(fault,'Invalid trailer'))

    # Direct FE creation must never be used to recover from NX 906.
    work=prepare("retry-clean-session")
    run(work,'fem','sweep-906',size=10,fail=True,reason='906')
    run(work,'fem',size=10)
    run(work,'verify',size=10)
    sweep_grid(work,3,10)
    path=work/'stage.fem'
    data=path.read_bytes()
    path.write_bytes(data[:-4]+bytes(4))
    run(work,'verify','trailer',size=10,fail=True,reason='906')


def main():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        sweep_cases(root,compile_journal(root),compile_journal(root,legacy=True))


if __name__ == '__main__':
    main()
