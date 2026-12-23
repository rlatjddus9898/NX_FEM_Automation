"""Run the CAD section of Nx.cs against independent OCC booleans via a test-only NX API shim.
Requires CadQuery + Mono and PANEL_NET48_REF (same reference folder as tools/build.py).
The harness does not test NX licensing, NX APIs, actual PRT I/O, or the FEM solver.
"""
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import cadquery as cq

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1] / "source"

SUPPORT = r'''
    static Body BodyOf(Tag t) { return new Body { Tag=t,IsSolidBody=false,IsSheetBody=true }; }
    static void Gather(Part c,List<Body> bs) { throw new Exception("Unexpected occurrence editing"); }
    static bool SamePath(string a,string b) { return a == b; }
    static void CheckUnits() {}
    static double Area(Face face) { return face.Area; }
    static Part Open(string path)
    {
        Need(path==TestCAD.Part.FullPath && File.Exists(path),"Wrong document opened");
        return TestCAD.Part;
    }
    static bool saved;
    static void Save(Part p)
    {
        TestCAD.CheckTarget();
        Need(!saved,"Duplicate save");
        // Test-only manifest of the OCC solids that the journal actually saved.
        File.WriteAllText(p.FullPath,String.Join(",",p.Bodies.Where(b=>b.IsSolidBody)
            .Select(b=>b.Tag.ToString()).ToArray()));
        saved=true;
    }
    static void Derived(Design d,List<Body> bodies) { throw new Exception("No derive tests"); }
    public static int Main(string[] args)
    {
        System.Threading.Thread.CurrentThread.CurrentCulture=CultureInfo.InvariantCulture;
        dir=args[0];
        session=new Session();uf=new UFSession();
        string action=args[1];
        cfg["Action"]=action;
        cfg["Source"]=TestCAD.Part.FullPath=FileAt("panel_i.prt");
        cfg["Output"]=TestCAD.Target=action=="split"?FileAt("panel_split.prt"):cfg["Source"];
        cfg["Size"]="20";cfg["MinSize"]="0.2";cfg["Local"]="12";cfg["QuadAR"]="8";
        cfg["CutHoles"]="True";cfg["CutOutline"]="True";
        if (Path.GetFileName(dir).StartsWith("stock_") || Path.GetFileName(dir)=="all_faces")
            cfg["AllFaces"]="True";
        if (Path.GetFileName(dir)=="all_faces")
        {
            cfg["AllFaces"]="True";
            cfg["Size"]="2500";cfg["MinSize"]="900";cfg["QuadAR"]="1.001";
            cfg["CutHoles"]="False";cfg["CutOutline"]="False";
        }
        if(action=="split") cfg["OpeningsOnly"]="True";
        TestCAD.ReadBodies();
        if(args.Length>2) TestCAD.Part.Bodies.Add(new Body
            { Tag=TestCAD.NewTag(), Name="sheet", IsSolidBody=false, IsSheetBody=true });
        try
        {
            CAD(action); Need(saved,"No save");
            Need(TestCAD.Part.Copies==(action=="split"?1:0),"SaveAs count");
            if (action=="ideal" && File.ReadAllText(FileAt("ideal.status")).Trim()=="cad_only")
            {
                cfg["Action"]="stock";cfg["Source"]=TestCAD.Target;cfg["Output"]="";
                cfg["Bodies"]="";cfg["FrameFile"]="";
                saved=false;
                CAD("stock"); Need(!saved,"stock audit incorrectly saved");
                Console.WriteLine("CAD_ONLY "+TestCAD.Part.Bodies.Where(b=>b.IsSolidBody).ToList().Count);
                return 0;
            }
            // Read the split solids through the original selection and validation
            // path, using the recorded frame. This reuses in-memory OCC bodies.
            cfg["Action"]="read";cfg["Source"]=TestCAD.Target;cfg["Output"]="";
            cfg["Bodies"]=File.ReadAllText(FileAt(action+".bodies"));
            cfg["FrameFile"]=FileAt(action+".boundary");
            saved=false;
            CAD("read"); Need(!saved,"read incorrectly saved");
            double[] old=File.ReadAllText(FileAt(action+".validation")).Split(',').Select(w=>Double.Parse(w)).ToArray();
            double[] check=File.ReadAllText(FileAt("read.validation")).Split(',').Select(w=>Double.Parse(w)).ToArray();
            for(int i=0;i<4;++i) Need(Math.Abs(old[i]-check[i])<Math.Max(.0001,old[i]*1e-6),"mismatch on read");
            Console.WriteLine("RESULT "+TestCAD.Part.Bodies.Where(b=>b.IsSolidBody).ToList().Count);
            return 0;
        }
        catch(Exception e) { Console.WriteLine((saved?"BAD_SAVE ":"STOP ")+e.Message);return 1; }
    }
'''


def compile_journal(work):
    source = (SRC / "Nx.cs").read_text(encoding="utf-8-sig")
    geometry = (SRC / "Geometry.cs").read_text(encoding="utf-8-sig")
    # Omit unrelated NX document-opening and CAE functions. Keep CAD
    # selection, sampling, guards, UF calls and post-cut checks unchanged.
    def section(a, b):
        return source[source.index(a):source.index(b)]
    journal = (section('using System;', '    static Body BodyOf(') + SUPPORT +
               section('    static Body Result(', '    static void Save(') +
               section('    static double Volume(', '    static void Gather(') +
               section('    static List<Body> Select(', '    static void Shift(') +
               section('    sealed class ExistingFace', '    static int[] Integers(') +
               '}\n' + source[source.index('// NX compiles this journal'):] + '\n' +
               re.sub(r'(?m)^using [^;]+;', '', geometry))
    journal = re.sub(r'(?m)^using NXOpen\.(?:Assemblies|Features|CAE|Utilities);','',journal)
    cs = work / "Journal.cs"
    cs.write_text(journal,encoding="utf-8")
    refs = Path(os.environ["PANEL_NET48_REF"])
    exe = work / "CAD.exe"
    subprocess.run(["mcs", "-langversion:5", "-nostdlib", "-noconfig", "-r:"+str(refs/"mscorlib.dll"),
                    "-r:"+str(refs/"System.dll"),"-out:"+str(exe),str(cs),str(HERE/"NxCadShim.cs")], check=True)
    return exe


def xyz(p):
    return ','.join(format(t,'.16g') for t in p.toTuple())


def send(solids, objects, proc, names=None):
    rows = [str(len(solids))]
    for index,solid in enumerate(solids):
        assert solid.isValid()
        uid = len(objects)+1
        objects[uid] = solid
        edges, faces = solid.Edges(), solid.Faces()
        # Deliberately drop body names on regenerated fragments. The journal
        # cannot determine panel ancestry solely by inspecting new names.
        name = names[index] if names else 'panel'
        rows.append(f"{uid} {solid.Volume()} {len(edges)} {len(faces)} {name}")
        lookup = {e.hashCode(): i for i,e in enumerate(edges)}
        for e in edges:
            a,b = e.startPoint(), e.endPoint()
            row = f"{xyz(a)} {xyz(b)} {e.Length()}"
            if e.geomType() == 'CIRCLE':
                c = e.arcCenter()
                normal = (a-c).cross(e.tangentAt(0)).normalized()
                row += f" {xyz(c)} {xyz(normal)}"
            rows.append(row)
        for f in faces:
            normal = xyz(f.normalAt()) if f.geomType()=='PLANE' else '0,0,0'
            bb=f.BoundingBox()
            rows.append(f"{f.Area()} {xyz(f.Center())} {normal} "
                        f"{bb.xmin},{bb.ymin},{bb.zmin} {bb.xmax},{bb.ymax},{bb.zmax} "+
                        ' '.join(str(lookup[e.hashCode()]) for e in f.Edges()))
    proc.stdin.write('\n'.join(rows)+'\n')
    proc.stdin.flush()


def cut(line, objects, partial=False):
    _, tags, kind, *points = line.split()
    vectors = [cq.Vector(*map(float,p.split(','))) for p in points]
    if kind=='PLANE':
        tool=cq.Face.makePlane(8000,8000,*vectors)
    else:
        vec,*path = vectors
        sheets = [cq.Face.makeFromWires(cq.Wire.makePolygon([a,b,b+vec,a+vec],close=True))
                  for a,b in zip(path,path[1:])]
        tool=sheets[0] if len(sheets)==1 else cq.Shell.makeShell(sheets)
    pieces, unchanged, missed = [], [], False
    for tag in map(int,tags.split(',')):
        original=objects[tag]
        parts=original.split(tool).Solids()
        assert parts
        # A kernel can split only some targets even when the total solid
        # count increases. Miss an actual crossing, not a tangent bystander.
        skip=(partial and not missed and len(parts)>1 and
              (partial!='aux' or original.Center().z>50 or original.Center().x>800))
        if skip: missed=True
        if len(parts)==1 or skip:
            unchanged.append(tag)
        else:
            pieces.extend(parts)
    if partial: assert missed, ("no crossing to skip", line)
    return pieces, unchanged


def face_calls(target, expected):
    """The mock rejects retired face tags, a non-live body or a partial collector."""
    records=[row.split() for row in Path(str(target)+'.face-calls').read_text().splitlines()]
    planar=[(int(face),int(selected),int(live)) for face,kind,selected,live in records if kind=='Planar']
    assert len(planar)==expected and len({tag for tag,n,total in planar})==expected, (target,planar)
    assert all(n==total and n>0 for _,n,total in planar), (target,planar)
    return [n for _,n,total in planar]


def check_window(source, pieces, target, radius):
    """Check the saved B-reps independently of the journal's reported cuts."""
    planes=[f for f in source.Faces() if f.geomType()=='PLANE']
    axis=max(planes,key=lambda f:f.Area()).normalAt()
    # On this fixture only the four inner side walls have these lengths.
    walls=[f for f in planes if abs(f.normalAt().dot(axis))<1.e-7
           and any(abs(f.Area()/30-(w-2*radius))<1.e-5 for w in (120,200))]
    assert len(walls)==4
    face_calls(target,4)
    sides=[]
    for solid in pieces:
        assert solid.isValid()
        caps=[]
        for face in solid.Faces():
            if face.geomType()!='PLANE': continue
            if abs(face.normalAt().dot(axis))>.999999:
                assert not face.innerWires(), 'Unsplit opening in saved solid'
                caps.append(face.Center().dot(axis))
            else:
                sides.append(face)
        assert abs(max(caps)-min(caps)-30)<1.e-5
    for wall in walls:
        n=wall.normalAt()
        # Keep the actual wall plane, including at a filleted window.
        # An R-offset tangent station cannot count as a successful cut.
        origin=wall.Center()
        tangent=axis.cross(n).normalized()
        extent=wall.Area()/60
        seen=set()
        for side in sides:
            sign=side.normalAt().dot(n)
            offset=side.Center()-origin
            if abs(sign)<.999999 or abs(offset.dot(n))>.0001: continue
            distance=offset.dot(tangent)
            if abs(distance)<=extent: continue
            heights=[vertex.Center().dot(axis) for vertex in side.Vertices()]
            if abs(max(heights)-min(heights)-30)<.0001:
                seen.add((distance>0,sign>0))
        # Opposing material faces on both extensions, each through the full
        # thickness. A 2D split or an unrelated cross cut cannot satisfy this.
        assert len(seen)==4, (origin,n,seen)


def run(exe, title, solids, check, inject=False, action='ideal', window_radius=None, verify=None,
        names=None, panel_count=None, panel_inputs=1):
    out=exe.parent/title
    out.mkdir()
    source=out/'panel_i.prt'
    original=b'input marker for the test API'
    source.write_bytes(original)
    target=out/'panel_split.prt' if action=='split' else source
    objects={}
    cmd=['mono',str(exe),str(out),action]+(['sheet'] if names else [])
    proc = subprocess.Popen(cmd, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    sent=0
    tools=[]
    partial_at=None
    live, calls = set(), []
    retry=None
    try:
        send(solids,objects,proc,names)
        status=''
        for line in proc.stdout:
            if line.startswith("LIVE "):
                live=set(map(int,line.split()[1].split(',')))
                continue
            if not line.startswith("CUT "):
                status = line.strip()
                break
            sent+=1
            kind=line.split()[2]
            selected=set(map(int,line.split()[1].split(',')))
            assert live and selected <= live, ("dead or unexpected tag", title, live, selected)
            if inject=='reject_multi':
                if kind=='PLANE':
                    assert not retry and selected==live, ("first call is not Ctrl+A",title,calls)
                    retry=None
                elif len(selected)>1:
                    assert not retry and selected==live, ("sheet retry omitted bodies",title,calls)
                    retry=live.copy()
                else:
                    assert retry and selected<=retry, ("duplicate or unexpected retry",title,selected)
                    retry.difference_update(selected)
            calls.append((kind,len(selected),len(live)))
            live=set()
            tools.append(kind)
            if inject=="noop" and kind=="PLANE":
                proc.stdin.write("NOOP\n")
                proc.stdin.flush()
            elif inject == "planes" or inject is True and sent==1 or inject=="reject_multi" and len(selected)>1 or (
                     inject=="one_missed" and tools.count("PLANE")==2 and
                     (kind=="PLANE" or len(selected)>1 or sent==4)) :
                proc.stdin.write("ERROR plane rejected\n")
                proc.stdin.flush()
            elif inject == "corrupt" and sent==1:
                # Valid solids, deliberately wrong volume. Reject them and
                # recover the initial stock before attempting a different plan.
                send([cq.Solid.makeBox(100,100,10), cq.Solid.makeBox(150,150,10,(160,160,0))],objects,proc)
            else:
                partial=False
                if inject in ("partial","partial_aux") and partial_at is None and kind=="PLANE" and len(selected)>1:
                    partial_at=sent
                    partial='aux' if inject=='partial_aux' else True
                pieces, untouched=cut(line,objects,partial)
                if untouched and inject in ("keep","reject_multi"):
                    if not pieces:
                        proc.stdin.write("NOOP\n")
                        proc.stdin.flush()
                        continue
                    proc.stdin.write("KEEP "+','.join(map(str,untouched))+"\n")
                else:
                    pieces.extend(objects[t] for t in untouched)
                send(pieces,objects,proc)
        proc.wait(timeout=10)
        log=(out/"nx.log").read_text(encoding="utf-8-sig")
        try:
            if action=='split':
                assert source.read_bytes()==original
                assert not (out/'ideal.status').exists()
            if isinstance(check, str) and action=='split':
                assert proc.returncode==1 and status.startswith("STOP ") and check in status
                assert not tools and not (out/"split.bodies").exists()
                assert not target.exists() or target.read_bytes()==original
            elif isinstance(check, str):
                assert proc.returncode==0 and status.startswith('CAD_ONLY '), (title,status)
                assert (out/"ideal.status").read_text(encoding='utf-8-sig').strip()=='cad_only'
                assert check in (out/"ideal.warnings.txt").read_text(encoding='utf-8-sig'), check
                pieces=[objects[int(tag)] for tag in target.read_text().split(',')]
                count=int(status.split()[1])
                assert count==len(pieces)
                volume=sum(s.Volume() for s in solids)
                assert abs(sum(s.Volume() for s in pieces)-volume)<.001
                for stage in ("ideal","stock"):
                    n,v=map(float,(out/(stage+".stock")).read_text(encoding='utf-8-sig').split(','))
                    assert n==count and abs(v-volume)<.001
                if title=='stock_stepped':
                    face_calls(target,8)
                    assert count==3 and all(len(x.Solids())==1 for x in pieces)
                if title=='all_tools_fail':
                    assert face_calls(target,4)==[1,1,1,1] and count==1
                    assert tools.count("SHEET")>=4, tools
                if title=='one_missed':
                    assert len(face_calls(target,4))==4 and count>2, (title,count)
                    assert sum(1 for kind,n,total in calls if kind=='PLANE' and n==total)==4
                if title=='blind':
                    face_calls(target,4)
                    assert count==9, count
                    # The four walls must penetrate the floor of the pocket.
                    for piece in pieces:
                        bb=piece.BoundingBox()
                        for x in (30,130): assert not bb.xmin+.0001<x<bb.xmax-.0001
                        for y in (50,130): assert not bb.ymin+.0001<y<bb.ymax-.0001
            else:
                assert proc.returncode==0 and status.startswith('RESULT ')
                count=int(status.split()[1])
                assert (count==check if isinstance(check,int) else check(count)), (title,count,check)
                if action=='ideal': assert (out/"ideal.status").read_text()=='ok'
                # The UF argument array must equal the set of every current
                # solid in the work part, even after earlier splits retire tags.
                if inject!="reject_multi":
                    assert all(n==total for _,n,total in calls), (title,"incomplete UF selection",calls)
                else:
                    assert sum(kind=="PLANE" and n==total for kind,n,total in calls)>=4,calls
                    assert not retry and any(n<total for _,n,total in calls), calls
                ids=(out/(action+".bodies")).read_text().split(',')
                assert len(ids)==(panel_count or count) and len(ids)==len(set(ids))
                pieces=[objects[int(tag)] for tag in target.read_text().split(',')]
                assert len(pieces)==count
                _,vol,_,h=map(float,(out/(action+".validation")).read_text().split(','))
                original_volume=sum(s.Volume() for s in solids)
                assert abs(sum(s.Volume() for s in pieces)-original_volume)<.001
                panel_volume=sum(s.Volume() for s in solids[:panel_inputs]) if panel_count else original_volume
                assert h>0 and abs(vol-panel_volume)<.001
                if panel_count:
                    for stage in (action,"read"):
                        n,v=map(float,(out/(stage+".stock")).read_text().split(','))
                        assert n==count and abs(v-original_volume)<.001
                    if panel_inputs==1:
                        check_window(solids[0],[pieces[int(b[1:])-1] for b in ids],target,0)
                if title=="ctrl_a_fresh":
                    counts=face_calls(target,4)
                    assert counts==[total for kind,n,total in calls if kind=="PLANE"], calls
                    assert counts[0]==4 and all(a<b for a,b in zip(counts,counts[1:])), counts
                if window_radius is not None:
                    counts=(out/(action+".openings")).read_text().split(',')
                    assert list(map(int,counts))==[1,0,1,count], counts
                    walls=(out/(action+".walls")).read_text(encoding="utf-8-sig").splitlines()
                    assert len(walls)==4, walls
                    check_window(solids[0],pieces,target,window_radius)
                if inject=="noop":
                    assert tools==['PLANE','SHEET']*4 and log.count("sheet cutter")==4, tools
                if inject == "corrupt":
                    assert "분할 취소" in log and sent>=2
                if inject is True:
                    assert "sheet cutter" in log and sent>=2
                if inject in ("partial","partial_aux"):
                    assert partial_at is not None and tools[partial_at:partial_at+1]==["SHEET"], tools
                if verify:
                    verify(pieces,out)
        except Exception:
            print(log[-3000:],status)
            raise
        detail = ""
        if panel_count:
            detail = " | initial plane target counts " + ",".join(
                f"{n}/{total}" for kind,n,total in calls if kind=='PLANE')
        print(f"PASS {title} | {status} | cuts {sent}{detail}")
    finally:
        if proc.poll() is None: proc.kill()
        proc.wait()


def check_plane_report(out, openings, planes, initial, count):
    stats=(out/'ideal.openings').read_text().split(',')
    assert list(map(int,stats))==[openings,0,initial,count], stats
    walls=(out/'ideal.walls').read_text(encoding='utf-8-sig').splitlines()
    # Exactly one unbounded plane per distinct wall position. A finite path
    # would add two further points to the row used by the reopen check.
    assert len(walls)==planes and all(len(row.split())==2 for row in walls), walls


def whole_panel(exe, sandwich=False):
    """A window in only one of four pre-split cells must cut both neighbours."""
    layers = [(0,1),(1,28),(29,1)] if sandwich else [(0,30)]
    angle = 37 if sandwich else 0
    def turn(s,a):
        return s.rotate((0,0,0),(1,2,3),a) if a else s
    solids, untouched, expected = [], [], []
    x,y = [0,300,500,800,1150], [0,240,360,600,840]
    for z,h in layers:
        # Put the opening last so any already visited neighbours must still
        # be reachable. No extension intersects the upper-right corner.
        corner=turn(cq.Solid.makeBox(350,240,h,(800,600,z)),angle)
        untouched.append(corner)
        plate=cq.Solid.makeBox(800,600,h,(0,0,z))
        window=cq.Solid.makeBox(200,120,40,(300,240,-5))
        solids.extend([corner,turn(cq.Solid.makeBox(350,600,h,(800,0,z)),angle),
                       turn(cq.Solid.makeBox(800,240,h,(0,600,z)),angle),
                       turn(plate.cut(window).Solids()[0],angle)])
        expected.extend((a,b,c,d,z,z+h) for a,b in zip(x,x[1:]) for c,d in zip(y,y[1:])
                        if (a,c)!=(300,240))

    def verify(pieces,out):
        check_plane_report(out,1,4,len(solids),len(pieces))
        for corner in untouched:
            assert any(piece is corner for piece in pieces), "Nonintersecting corner changed"
        actual=[]
        for s in pieces:
            bounds=turn(s,-angle).BoundingBox()
            assert abs(s.Volume()-bounds.xlen*bounds.ylen*bounds.zlen)<.01
            actual.append(tuple(round(v,4) for v in (bounds.xmin,bounds.xmax,bounds.ymin,
                                                     bounds.ymax,bounds.zmin,bounds.zmax)))
        assert sorted(actual)==sorted(expected), actual
    run(exe, 'whole_panel_layers' if sandwich else 'whole_panel', solids,len(expected),
        inject="partial" if sandwich else False,verify=verify)


def multiple_windows(exe, title, windows):
    """Every saved solid must stop at both windows' wall planes, including the gap."""
    plate=cq.Solid.makeBox(800,600,30)
    for a,b,c,d in windows:
        plate=plate.cut(cq.Solid.makeBox(b-a,d-c,40,(a,c,-5)))
    def verify(pieces,out):
        planes=len({v for w in windows for v in w[:2]})+len({v for w in windows for v in w[2:]})
        check_plane_report(out,len(windows),planes,1,len(pieces))
        if title=="nearby_walls":
            face_calls(out/"panel_i.prt",8)
            assert len(pieces)==23, len(pieces)
            assert sum(abs(s.BoundingBox().xlen-.05)<.0001 for s in pieces)==5
        for s in pieces:
            bb=s.BoundingBox()
            assert abs(bb.zlen-30)<.0001
            for a,b,c,d in windows:
                for x in (a,b):
                    assert not bb.xmin+.0001<x<bb.xmax-.0001, ("x",x,bb.xmin,bb.xmax)
                for y in (c,d):
                    assert not bb.ymin+.0001<y<bb.ymax-.0001, ("y",y,bb.ymin,bb.ymax)
    run(exe,title,plate.Solids(),lambda n:n>1,verify=verify)


def six_walls(exe):
    """All sides, including the last four once the opening is no longer closed."""
    plate=cq.Solid.makeBox(800,600,30)
    hole=cq.Workplane("XY").polygon(6,200).extrude(40).val().translate((400,300,-5))
    source=plate.cut(hole).Solids()[0].rotate((0,0,0),(1,2,3),37)
    walls=[f for f in source.Faces() if abs(f.Area()-3000)<.0001]
    assert len(walls)==6
    def verify(pieces,out):
        face_calls(out/"panel_i.prt",6)
        check_plane_report(out,1,6,1,len(pieces))
        # The B-rep, not just the log, must stop at every wall plane.
        for wall in walls:
            for piece in pieces:
                distances=[(v.Center()-wall.Center()).dot(wall.normalAt()) for v in piece.Vertices()]
                assert not (min(distances)<-.0001 and max(distances)>.0001), wall.Center()
    run(exe,"six_wall_planes",[source],18,verify=verify)


def all_faces(exe):
    """Even with no opening and oversized mesh limits, every support is tried."""
    big=cq.Solid.makeBox(800,600,30)
    small=cq.Solid.makeBox(200,100,30,(300,600,0))
    def verify(pieces,out):
        counts=face_calls(out/"panel_i.prt",9)
        assert counts[0]==2 and counts==sorted(counts), counts
        boxes=[]
        for piece in pieces:
            bb=piece.BoundingBox()
            boxes.append(tuple(round(v,4) for v in (bb.xmin,bb.xmax,bb.ymin,bb.ymax,bb.zmin,bb.zmax)))
        assert sorted(boxes)==[(0,300,0,600,0,30),(300,500,0,600,0,30),
                                (300,500,600,700,0,30),(500,800,0,600,0,30)], boxes
    run(exe,"all_faces",[big,small],4,verify=verify)


def ctrl_a(exe, inject=False):
    """One aperture supplies all four tools. Other bodies can be anywhere in Z."""
    panel=cq.Solid.makeBox(800,600,30).cut(cq.Solid.makeBox(200,120,40,(300,240,-5))).Solids()[0]
    raised=cq.Solid.makeBox(800,100,20,(0,700,70))
    side=cq.Solid.makeBox(100,600,30,(900,0,0))
    corner=cq.Solid.makeBox(100,100,20,(900,700,70))
    def verify(pieces,out):
        check_plane_report(out,1,4,1,8)
        assert any(s is corner for s in pieces)
        # Scalar volume alone cannot tell whether a bracket was cut. Check
        # every resulting closed solid's 3D bounds and ownership separately.
        boxes=[]
        for piece in pieces:
            bb=piece.BoundingBox()
            if bb.zmin>50 or bb.xmin>850:
                boxes.append(tuple(round(v,4) for v in (bb.xmin,bb.xmax,bb.ymin,bb.ymax,bb.zmin,bb.zmax)))
                assert abs(piece.Volume()-bb.xlen*bb.ylen*bb.zlen)<.001
        expected=[(a,b,700,800,70,90) for a,b in [(0,300),(300,500),(500,800)]]
        expected+=[(900,1000,a,b,0,30) for a,b in [(0,240),(240,360),(360,600)]]
        expected.append((900,1000,700,800,70,90))
        assert sorted(boxes)==sorted(expected), boxes
    run(exe, 'ctrl_a_'+str(inject or 'fresh'), [panel,raised,side,corner],15,
        names=['panel','' if inject=='unnamed' else 'BRACKET','BRACKET','WASHER'],
        panel_count=8,inject=inject,verify=verify)


def ctrl_a_touching(exe):
    """Untitled auxiliaries can touch a cap plane or overlap the panel's Z band."""
    delta=cq.Vector(120,-80,250)
    def turn(piece,angle):
        return piece.rotate((0,0,0),(1,2,3),angle)
    panel=cq.Solid.makeBox(800,600,30).cut(cq.Solid.makeBox(200,120,40,(300,240,-5))).Solids()[0]
    offsets=[(700,30),(850,-20),(1000,10)]
    solids=[panel]+[cq.Solid.makeBox(800,100,20,(0,y,z)) for y,z in offsets]
    expected=[(a,b,y,y+100,z,z+20) for y,z in offsets for a,b in ((0,300),(300,500),(500,800))]
    def verify(pieces,out):
        check_plane_report(out,1,4,1,8)
        actual=[]
        for piece in pieces:
            bb=turn(piece.translate(delta*-1),-37).BoundingBox()
            if bb.ymin>650:
                actual.append(tuple(round(v,4) for v in (bb.xmin,bb.xmax,bb.ymin,bb.ymax,bb.zmin,bb.zmax)))
        assert sorted(actual)==sorted(expected), actual
    run(exe,'ctrl_a_touching',[turn(s,37).translate(delta) for s in solids],17,
        names=['panel','','',''],panel_count=8,verify=verify)


def ctrl_a_mixed_stack(exe):
    """The only full-height body need not be the panel providing the aperture."""
    hole=cq.Solid.makeBox(200,120,40,(300,240,-5))
    stack=[(0,1),(1,29),(29,30)]
    slabs=[cq.Solid.makeBox(800,600,b-a,(0,0,a)).cut(hole).Solids()[0] for a,b in stack]
    bars=[(700,0),(850,10)]
    aux=[cq.Solid.makeBox(800,100,30-z,(0,y,z)) for y,z in bars]
    spans=((0,300),(300,500),(500,800))
    expected=[(a,b,c,d,z0,z1) for a,b in spans for c,d in ((0,240),(240,360),(360,600))
              for z0,z1 in stack if (a,c)!=(300,240)]
    expected+=[(a,b,y,y+100,z,30) for a,b in spans for y,z in bars]
    def verify(pieces,out):
        check_plane_report(out,1,4,3,24)
        panel_ids=set((out/'ideal.bodies').read_text().split(','))
        actual=[]
        for index,piece in enumerate(pieces,1):
            bb=piece.BoundingBox()
            assert (f"B{index}" in panel_ids)==(bb.ymax<650), ("wrong panel member",index)
            actual.append(tuple(round(v,4) for v in (bb.xmin,bb.xmax,bb.ymin,bb.ymax,bb.zmin,bb.zmax)))
        assert sorted(actual)==sorted(expected),actual
    run(exe,'ctrl_a_mixed_stack',slabs+aux,30,names=['panel']*3+['',''],
        panel_count=24,panel_inputs=3,verify=verify)


def main():
    box=cq.Solid.makeBox(800,600,30)
    hole=cq.Solid.makeBox(200,120,40,(300,240,-5))
    rect=box.cut(hole).Solids()[0]
    def poly(pts):
        return cq.Workplane("XY").polyline(pts).close().extrude(30).val()
    with TemporaryDirectory() as tmp:
        exe=compile_journal(Path(tmp))
        run(exe,'plate',[box],1)
        run(exe,'split_no_openings',[box],"남은 관통 개구부가 없습니다.",action='split')
        run(exe,'trapezoid',[poly([(0,0),(800,0),(650,600),(50,600)])],1)
        run(exe,'rectangular',[rect],8,True)
        tilted=box.cut(hole.rotate((400,300,0),(400,300,1),19)).Solids()[0].rotate((0,0,0),(1,2,3),37)
        run(exe,'rotated',[tilted],lambda n:n>=8)
        run(exe,'rotated_wall_extensions',[tilted],8,action='split',window_radius=0)
        run(exe,'noop_plane',[rect],8,'noop',action='split',window_radius=0)
        rounded=cq.Workplane('XY').box(200,120,40).edges('|Z').fillet(16).val().translate((400,300,15))
        rounded=box.cut(rounded.rotate((400,300,0),(400,300,1),19)).Solids()[0].rotate((0,0,0),(1,2,3),37)
        run(exe,'rounded_window',[rounded],12,action='split',window_radius=16)
        run(exe,'triangle',[poly([(0,0),(600,0),(300,520)])],3)
        run(exe,'notch',[poly([(0,0),(800,0),(800,240),(640,240),(640,360),(800,360),(680,600),(0,600)])],
            lambda n:n>1)
        circle=box.cut(cq.Solid.makeCylinder(60,40,(400,300,-5))).Solids()[0]
        run(exe,'circle',[circle],12)
        run(exe,'reject_corrupt',[circle],lambda n:n>=12,'corrupt')
        run(exe,'all_tools_fail',[rect],"분할 실패",'planes')
        run(exe,'one_missed',[rect],"분할 실패","one_missed")
        run(exe,'stock_rectangular',[rect],8,verify=lambda cells,out: face_calls(out/'panel_i.prt',10))
        run(exe,'stock_circle',[circle],12,verify=lambda cells,out: face_calls(out/'panel_i.prt',6))
        run(exe,'pre_split',[cq.Solid.makeBox(200,300,30,(x,y,0)) for x in (0,200) for y in (0,300)],4)
        shifted=box.cut(cq.Solid.makeCylinder(60,40,(400,300,-5)).rotate((400,300,0),(400,300,1),41))
        run(exe,'circle_seam',[shifted.Solids()[0]],12)
        many=box.cut(cq.Solid.makeBox(120,120,50,(140,120,-5)))
        many=many.cut(cq.Solid.makeBox(140,80,50,(280,410,-5))).cut(cq.Solid.makeCylinder(60,50,(620,240,-5)))
        run(exe,'three_openings',[many.Solids()[0]],lambda n:n>12)
        angled=box.cut(cq.Solid.makeCylinder(60,50,(185,180,-5))).cut(cq.Solid.makeCylinder(65,50,(285,280,-5)))
        run(exe,'pentagon',[poly([(0,0),(800,60),(700,550),(350,700),(30,400)])],lambda n:n>1)
        run(exe,'multi_zone',[rect,rect.translate((900,0,0))],16)
        run(exe,'three_layers',[cq.Solid.makeBox(800,600,h,(0,0,z)).cut(hole).Solids()[0]
                                 for z,h in [(0,1),(1,28),(29,1)]],24)
        whole_panel(exe)
        whole_panel(exe,sandwich=True)
        for mode in (False,"keep","partial_aux","reject_multi","unnamed","noop"):
            ctrl_a(exe,mode)
        ctrl_a_touching(exe)
        ctrl_a_mixed_stack(exe)
        multiple_windows(exe,'aligned_windows',[(140,260,240,360),(490,610,240,360)])
        multiple_windows(exe,'staggered_windows',[(130,290,100,230),(440,690,140,320)])
        multiple_windows(exe,'nearby_walls',[(140,260,120,220),(260.05,430,340,460)])
        six_walls(exe)
        all_faces(exe)
        blind=box.cut(cq.Solid.makeBox(100,80,8,(30,50,26))).Solids()[0]
        run(exe,'blind',[blind],"Blind Pocket")
        change=box.cut(cq.Solid.makeBox(100,602,20,(-10,-1,20))).Solids()[0]
        run(exe,'thickness',[change],"국부 두께 변화")
        run(exe,'stock_stepped',[change],"국부 두께 변화")
        run(exe,'diagonal_circles',[angled.Solids()[0]],lambda n:n>4)


if __name__ == '__main__':
    main()
