"""Exercise the production Surface Coat journal against synthetic NX selection objects.

Two adjacent HEX meshes share one side. The ten free faces include six walls
that must never be coated. This fixture does not load Siemens NX.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

base = Path(__file__).resolve().parents[2]
shim = Path(os.environ.get("COAT_SHIM", base / "checks/scripts/CoatShim.cs")).read_text(encoding="utf-8-sig")
journal = Path(os.environ.get("COAT_SOURCE", base / "source/PanelCoat.txt")).read_text(encoding="utf-8-sig")
geometry = (base / "source/Geometry.cs").read_text(encoding="utf-8-sig")
nx = (base / "source/Nx.cs").read_text(encoding="utf-8-sig")


def swap(old, new):
    global shim
    if shim.count(old) != 1:
        raise ValueError("fixture anchor mismatch: " + old)
    shim = shim.replace(old, new)


# Instrument only the test double. Never modify the injected journal.
swap('public int ErrorCode{get{return 1;}}',
     'public int ErrorCode{get{return Harness.mode=="nx3520035"?3520035:906;}}')
swap(" class FEElemFace:Obj{", """
 static class TraceCoat{
 public static int related,free,reads,adds,updates,commits,saves,built,destroyed;
 public static int relDisposed,freeDisposed;
 }
 class FEElemFace:Obj{
 public bool selectedByNX;
""")
swap("public FEElement[] GetElements(){return elements;}", """
public FEElement[] GetElements(){
 TraceCoat.reads++;
 if(elements.Length!=2||elements[0].Label!=1||elements[1].Label!=2)
    throw new Exception("selection must include both HEX meshes and no prior coat");
 return elements;
}""")
swap("public void Dispose(){}\n }\n class FreeElemFaceMethod", """
public void Dispose(){TraceCoat.relDisposed++;}
 }
 class FreeElemFaceMethod""")
swap("public void Dispose(){}\n }\n class SmartSelectionManager", """
public void Dispose(){TraceCoat.freeDisposed++;}
 }
 class SmartSelectionManager""")
swap('if(visible)throw new Exception("visible only");', """
 TraceCoat.related++;
 if(Harness.mode=="unavailable")throw new NotSupportedException();
 if(Harness.mode=="nx3520035"||Harness.mode=="nx906")throw new NXException();
 if(visible||meshes.Length!=2)throw new Exception("incorrect source mesh selection");
""")
swap("return faces.Values.Where(f=>f!=null).ToArray();}", """
 TraceCoat.free++;
 var result=faces.Values.Where(f=>f!=null).ToList();
 if(result.Count!=10)throw new Exception("shared interior face");
 foreach(var f in result)f.selectedByNX=true;
 if(Harness.mode=="incomplete")result.RemoveAll(f=>f.owner.Label==2 && f.index==1);
 if(Harness.mode=="duplicate")result.Add(result.FirstOrDefault(f=>f.index==1));
 result.Reverse();
 return result.ToArray();}
""")
swap('return new[]{"QUAD4"};', """
 if(Harness.mode=="legacyType"||ElementDimension!=ElementType.Shell)return new[]{"QUAD4"};
 return new[]{"QUAD4","QUAD Thin Shell"};
""")
swap("public enum SelectionMethod{ElementFreeFace}", "public enum SelectionMethod{Unset,ElementFreeFace}")
swap("public bool Add(FEElemFace f){", """
public bool Add(FEElemFace f){
 if(f.index>1)throw new Exception("wall coat");
 if((Harness.mode!="unavailable" && Harness.mode!="nx3520035")!=f.selectedByNX)throw new Exception("wrong face source");
 if(TraceCoat.updates!=TraceCoat.commits)throw new Exception("selection after DoUpdate");
 TraceCoat.adds++;
""")
swap("public void Destroy(){}\n public Mesh CommitMesh(){", """
public void Destroy(){TraceCoat.destroyed++;}
 public Mesh CommitMesh(){
 if(SelectionMethodType!=SelectionMethod.ElementFreeFace || !ExportToSolver ||
    !ElementType.DestinationCollector.AutomaticMode)throw new Exception("coat options");
 if(Harness.mode!="legacyType" && (ElementType.ElementDimension!=ElementTypeBuilder.ElementType.Shell ||
    ElementType.ElementTypeName!="QUAD Thin Shell"))throw new Exception("expected QUAD Thin Shell");
 if(Harness.mode=="legacyType" && ElementType.ElementTypeName!="QUAD4")throw new Exception("legacy QUAD4");
 if(selected.Count!=2 || TraceCoat.updates!=TraceCoat.commits+1)throw new Exception("commit before update");
 TraceCoat.commits++;
""")
swap("public int DoUpdate(int i){", """
public int DoUpdate(int i){
 if(i!=1 || TraceCoat.adds!=2*(TraceCoat.commits+1))throw new Exception("DoUpdate before selection");
 TraceCoat.updates++;
 if(Harness.mode=="failedUpdate")return 1;
""")
swap("CreateSurfaceCoatBuilder(object arg){return new SurfaceCoatBuilder();}", """
CreateSurfaceCoatBuilder(object arg){
 if(arg!=null)throw new Exception("expected new coat");
 TraceCoat.built++;return new SurfaceCoatBuilder();}
""")
swap("static void Save(FemPart f){}", """
static void Save(FemPart f){
 Need(f==part && TraceCoat.commits==2,"save before both coats");
 TraceCoat.saves++;
}""")
shim = shim[:shim.index(" lines.AddRange(new[]{\"0,1,")] + r'''
 for(int i=0;i<4;i++){
    var p=new P((i/2)*30,100,(i%2)*75);
    nodes.Add(new Node{Label=i+9,Coordinates=p});lines.Add("N,"+(i+9)+","+p);
 }
 var second=new[]{2,9,10,3,6,11,12,7}.Select(k=>nodes[k-1]).ToArray();
 MeshManager.items.Add(new FEElement{Shape="Hex",Label=2,Mesh=new Mesh(),nodes=second});
 lines.AddRange(new[]{"0,1,1,2,3,4,5,6,7,8","0,2,2,9,10,3,6,11,12,7",
    "1,3,5,6,7,8","1,4,6,11,12,7","2,5,4,3,2,1","2,6,3,10,9,2"});
 File.WriteAllLines("panel.csv",lines);
 bool fail=mode=="incomplete"||mode=="failedUpdate"||mode=="duplicate"||mode=="nx906";
 Exception error=null;
 try{Coating(false);}catch(Exception ex){error=ex;}
 if(!fail && error!=null)throw error;
 Need(TraceCoat.built==TraceCoat.destroyed,"coat builder leak");
 Need(TraceCoat.related>0,"smart selection never attempted");
 if(mode!="unavailable"&&mode!="nx3520035"&&mode!="nx906"){
    Need(TraceCoat.reads==TraceCoat.related && TraceCoat.free==TraceCoat.related,"missing smart selection stage");
    Need(TraceCoat.relDisposed==TraceCoat.related && TraceCoat.freeDisposed==TraceCoat.free,"selection method leak");
 }
 if(fail){
    Need(error!=null && TraceCoat.commits==0 && TraceCoat.saves==0 && MeshManager.items.Count==2,"unsafe failed operation");
    Need(TraceCoat.updates==(mode=="failedUpdate"?1:0),"wrong failure stage");
    Need(TraceCoat.adds==(mode=="failedUpdate"?2:0),"unsafe partial or fallback selection");
    if(mode=="nx906")Need(error is NXException && ((NXException)error).ErrorCode==906,"lost NX storage error");
 }else{
    Coating(true);
    Need(File.ReadAllText("sheets.result")=="PASS|2|2|2|3" &&
       File.ReadAllLines("offset-check.txt")[1]=="2|2|2|2","recheck lost coats");
    Need(TraceCoat.adds==4 && TraceCoat.updates==2 && TraceCoat.commits==2 &&
       TraceCoat.saves==1 && TraceCoat.built==2,"invalid coat order, counts or readback mutation");
 }
 Console.WriteLine("PASS free coat "+mode);
 }
}
'''
swap("// CHECK_BODY", journal)
shim += "\nnamespace PanelCore {\n" + geometry[geometry.index("public struct P"):geometry.index("public class Frame")] + "\n}\n"
shim += nx[nx.index("// NX compiles this journal"):]
available = ["thinShell", "legacyType", "unavailable", "nx3520035", "nx906",
             "incomplete", "duplicate", "failedUpdate"]
modes = sys.argv[1:] or available
if set(modes) - set(available):
    sys.exit("Unknown free coat fixture")
with tempfile.TemporaryDirectory() as directory:
    src = Path(directory) / "Probe.cs"
    src.write_text(shim, encoding="utf-8")
    exe = str(src.with_suffix(".exe"))
    subprocess.run(["mcs", "-langversion:5", "-define:PANEL_LAYERS", "-out:" + exe, str(src)], check=True)
    for mode in modes:
        work = Path(directory) / mode
        work.mkdir()
        subprocess.run(["mono", exe, mode], cwd=work, check=True, timeout=60)
