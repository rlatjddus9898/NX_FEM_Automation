"""Round-trip a separate NX Surface Coat on the HEX collector.

Uses a synthetic NX implementation, never a licensed solver. The panel has two
adjacent HEX8 elements, two detached offset skins and ten free core faces.
The two coincident interior faces must not be selected.
"""
from pathlib import Path

source = Path(__file__).with_name("test_free_coat.py")
fixture = source.read_text(encoding="utf-8")
exec(compile(fixture.split("# Instrument only", 1)[0], str(source), "exec"))

# Type name is a native mesh property in the mock. Mesh names alone must not
# permit a mesh of the wrong solver type to pass validation.
swap('public int ErrorCode{get{return 1;}}', 'public int ErrorCode{get{return Harness.mode=="fallback"?3520035:1;}}')
swap(" class Mesh:Obj{", r"""
 class Mesh:Obj{
 public string savedType; public bool savedExport;
""")
swap(" class FEElement{", r"""
 static class MonitorCoat{
 public static int built,destroyed,selected,updated,committed,saved,related,editors,disposed;
 public static Mesh output;
 public static bool byCollector{get{return Harness.mode=="collector" || Harness.mode=="lostCollector" || Harness.mode=="collectorWrong";}}
 public const string nullType="2D Null Shell";
 public static string solverType{get{return byCollector?"QUAD Thin Shell":"QUAD Null Shell";}}
 public static string receiptType{get{return byCollector?nullType:solverType;}}
 public static MeshCollector created;
 }
 class FEElement{

""")
swap(" public ElementTypeBuilder DestinationCollector", """
 public MeshCollector ElementContainer{get;set;}
 public ElementTypeBuilder DestinationCollector""")
swap(" public PropertyTable PropertyTable;\n public void Commit(){}", """
 public PropertyTable PropertyTable;
 public MeshCollector owner;
 public string CollectorName{get;set;}
 public MeshCollector Commit(){
    if(owner==null){
       if(!MonitorCoat.byCollector||MonitorCoat.created!=null)throw new Exception("unexpected collector creation");
       owner=MonitorCoat.created=new MeshCollector{CollectorNeutralType=MonitorCoat.nullType};
    }
    owner.Name=CollectorName;return owner;
 }
""")
swap('return c.settings==null?null:new MeshCollectorBuilder{PropertyTable=c.settings};', """
 if(c==null){
    if(!MonitorCoat.byCollector || type!=MonitorCoat.nullType)throw new NotSupportedException(type);
    return new MeshCollectorBuilder();
 }
 return new MeshCollectorBuilder{owner=c,CollectorName=c.Name,PropertyTable=c.settings};
""")
swap(' if(s=="LayerPhase")return phase;', '''
 if(s=="NullScope")return "All";
 if(s=="NullShell")return phase=="Properties"?"True":"False";
 if(s=="LayerPhase")return phase;''')
swap(' if(s=="DetachMode")return mode;', ' if(s=="DetachMode")return "explicit";')
swap(' static string phase="Sheets";',' public static string phase="Sheets";')
swap("public enum SelectionMethod{ElementFreeFace}",
     "public enum SelectionMethod{Unset,ElementFreeFace,ElementFace}")
swap('return new[]{"QUAD4"};', '''
 if(MonitorCoat.byCollector || Harness.mode=="unsupported" || ElementDimension!=ElementType.Shell)
     return new[]{"QUAD Thin Shell","TRI Null Shell","QUAD4"};
 return new[]{"QUAD Thin Shell","TRI Null Shell","QUAD4",MonitorCoat.solverType};
''')
swap('if(visible)throw new Exception("visible only");', '''
 if(visible || meshes.Length!=2 || !meshes.All(m=>MeshManager.items.Any(e=>e.Shape=="Hex" && e.Mesh==m)))
    throw new Exception("selection must span both HEX meshes only");
 if(Harness.phase=="Properties"){
    MonitorCoat.related++;
    if(Harness.mode=="fallback")throw new NXException();
 }
''')
swap("return faces.Values.Where(f=>f!=null).ToArray();}", '''
 var free=faces.Values.Where(f=>f!=null).ToList();
 if(free.Count!=(Harness.mode=="mated"?12:10))throw new Exception("wrong native free face count");
 if(Harness.phase=="Properties"){
    if(Harness.mode=="incomplete")free.RemoveAt(0);
    if(Harness.mode=="duplicate")free[1]=free[0];
    if(Harness.mode=="interior")free[4]=elements[0].GetElemFace(3);
 }
 free.Reverse();
 return free.ToArray();}
''')
swap("public bool Add(FEElemFace f){", '''
public bool Add(FEElemFace f){
 if(Harness.phase=="Properties"){
    if(f.owner.Shape!="Hex" || (f.owner.Label==1 && f.index==3) || (f.owner.Label==2 && f.index==5))
       throw new Exception("unsupported source or interior face");
    if(MonitorCoat.updated!=0)throw new Exception("selection after update");
    MonitorCoat.selected++;
 }
''')
swap("public int DoUpdate(int i){", '''
public int DoUpdate(int i){
 if(Harness.phase=="Properties" && MonitorCoat.selected>0 && MonitorCoat.committed==0){
    if(MonitorCoat.selected!=10)throw new Exception("partial selection before update");
    MonitorCoat.updated++;
    if(Harness.mode=="failedUpdate")return 1;
 }
''')
swap("CreateSurfaceCoatBuilder(object arg){return new SurfaceCoatBuilder();}", '''
CreateSurfaceCoatBuilder(object arg){
 if(arg!=null){
   var current=arg as Mesh;
   if(current!=MonitorCoat.output || current==null)throw new Exception("unexpected edit");
   MonitorCoat.editors++;
   var b=new SurfaceCoatBuilder{reading=true,ExportToSolver=current.savedExport};
   b.ElementType.ElementDimension=ElementTypeBuilder.ElementType.Shell;
   b.ElementType.ElementTypeName=current.savedType;
   return b;
 }
 if(Harness.phase=="Properties")MonitorCoat.built++;
 return new SurfaceCoatBuilder();}
''')
swap("public void Destroy(){}\n public Mesh CommitMesh(){\n var mesh=new Mesh();", r'''
public bool reading;
 public void Destroy(){if(reading)MonitorCoat.disposed++;else if(Harness.phase=="Properties")MonitorCoat.destroyed++;}
 public Mesh CommitMesh(){
 if(reading)throw new Exception("committed read-only editor");
 var mesh=new Mesh{savedType=ElementType.ElementTypeName,savedExport=ExportToSolver};
 if(Harness.phase=="Properties"){
    if((SelectionMethodType!=SelectionMethod.ElementFreeFace && SelectionMethodType!=SelectionMethod.ElementFace) ||
       !ExportToSolver || ElementType.DestinationCollector.AutomaticMode==MonitorCoat.byCollector)
       throw new Exception("surface coat settings");
    if(ElementType.ElementDimension!=ElementTypeBuilder.ElementType.Shell ||
       ElementType.ElementOrder!=ElementTypeBuilder.ElementOrderType.Linear ||
       ElementType.ElementTypeName!=MonitorCoat.solverType)
       throw new Exception("wrong solver type");
    if(selected.Count!=10 || MonitorCoat.updated!=1)throw new Exception("commit before DoUpdate");
    MonitorCoat.committed++;
    MonitorCoat.output=mesh;
    mesh.Name="Null Shell";mesh.MeshCollector.Name="Null Shell";
    if(MonitorCoat.byCollector){
       if(MonitorCoat.created==null || ElementType.DestinationCollector.ElementContainer!=MonitorCoat.created)
          throw new Exception("missing null-shell collector assignment");
       mesh.MeshCollector=MonitorCoat.created;
       if(Harness.mode=="collectorWrong")mesh.MeshCollector.CollectorNeutralType="2D Thin Shell";
    }else mesh.MeshCollector.CollectorNeutralType=MonitorCoat.solverType;
    if(Harness.mode=="wrongType"){
       mesh.savedType="QUAD Thin Shell";
       mesh.MeshCollector.CollectorNeutralType=mesh.savedType;
    }
    if(Harness.mode=="detached"){
       var n=selected[0][0];selected[0][0]=new Node{Label=n.Label+50000,Coordinates=n.Coordinates};
    }
    if(Harness.mode=="reversed")Array.Reverse(selected[0]);
    if(Harness.mode=="lostFace")selected.RemoveAt(0);
    if(Harness.mode=="duplicateFace")selected[1]=selected[0];
 }
''')
swap("CreateElementTranslateBuilder(){return", '''
CreateElementTranslateBuilder(){
 if(Harness.phase=="Properties")throw new Exception("translated Null Shell");
 return''')
swap("CreateElementDetachBuilder(){return", '''
CreateElementDetachBuilder(){
 if(Harness.phase=="Properties")throw new Exception("detached Null Shell");
 return''')
swap("static void Save(FemPart f){}", r'''
static void Save(FemPart f){
 if(phase=="Properties")MonitorCoat.saved++;
}
static string FaceKey(Node[] nodes){
 var ids=nodes.Select(n=>n.Label).ToArray();Array.Sort(ids);return String.Join(",",ids);
}
static void VerifyNull(){
 var shell=MonitorCoat.output;
 Need(shell!=null && MonitorCoat.committed==1 && MonitorCoat.selected==10 && MonitorCoat.saved==1,"missing or duplicate Null Shell");
 Need(MonitorCoat.built==(MonitorCoat.byCollector?2:1) && MonitorCoat.destroyed==MonitorCoat.built,"builder lifetime");
 Need(MonitorCoat.related>0,"expected selection from the 3D meshes");
 if(MonitorCoat.byCollector)Need(shell.MeshCollector.CollectorNeutralType==MonitorCoat.nullType,"not a null collector");
 Need(shell.savedType==MonitorCoat.solverType,"incorrect null element type");
 Need(shell.ElementPropertyTable.mat==null && shell.ElementPropertyTable.data.Count==0,"Null Shell inherited a sheet or core material");
 var pending=new Dictionary<string,Node[]>();
 foreach(var e in MeshManager.items)if(e.Shape=="Hex")for(int i=0;i<6;i++){
    if(e.Label==1 && i==3 || e.Label==2 && i==5)continue;
    var face=e.GetCornerNodesOnFace(i);
    pending.Add(FaceKey(face),face);
 }
 int sheets=0;
 foreach(var e in MeshManager.items){
    if(e.Mesh!=shell){
       Need(e.Mesh.MeshCollector!=shell.MeshCollector,"collector reused");
       if(e.Shape=="Quad"){
           sheets++;Need(e.nodes.All(n=>n.Coordinates.x==-2 || n.Coordinates.x==32),"offset skin moved");
       }
       continue;
    }
    Node[] face;string key=FaceKey(e.nodes);
    Need(e.Shape=="Quad" && pending.TryGetValue(key,out face),"duplicate or unexpected face");
    face=pending[key];pending.Remove(key);
    for(int i=0;i<4;i++)Need(face[i]==e.nodes[i],"expected shared nodes and outward normal");
 }
 Need(sheets==4 && pending.Count==0 && MeshManager.items.Count==16,"core or sheet count");
}
static void Reopen(){
 var old=MonitorCoat.output;
 var fresh=new Mesh{Name=old.Name,savedType=old.savedType,savedExport=old.savedExport};
 fresh.MeshCollector.Name=old.MeshCollector.Name;
 fresh.MeshCollector.CollectorNeutralType=old.MeshCollector.CollectorNeutralType;
 var quads=MeshManager.items.Where(e=>e.Mesh==old).ToArray();
 foreach(var q in quads)q.Mesh=fresh;
 MonitorCoat.output=fresh;
 if(mode=="lostCollector")fresh.MeshCollector.CollectorNeutralType="2D Thin Shell";
 if(mode=="reloadMissing")MeshManager.items.Remove(quads[0]);
 if(mode=="reloadDuplicate")quads[0].nodes=quads[1].nodes;
 if(mode=="reloadType")fresh.MeshCollector.CollectorNeutralType=fresh.savedType="QUAD Thin Shell";
 if(mode=="reloadExport")fresh.savedExport=false;
 if(mode=="reloadShared")fresh.MeshCollector=MeshManager.items[2].Mesh.MeshCollector;
 if(mode=="reloadDetached"){
    var n=quads[0].nodes[0];
    quads[0].nodes[0]=new Node{Label=n.Label+50000,Coordinates=n.Coordinates};
 }
}
''')

# Reuse the actual (two mesh) test_free_coat geometry and setup.
start = fixture.index(" for(int i=0;i<4;i++){")
end = fixture.index(" bool fail=", start)
shim = shim[:shim.index(' lines.AddRange(new[]{"0,1,')] + fixture[start:end] + r'''
 Coating(false);Coating(true);
 Need(File.ReadAllText("sheets.result")=="PASS|2|2|2|3" && MeshManager.items.Count==6,"incorrect skins");
 phase="Properties";
 bool onReopen=mode.StartsWith("reload") || mode=="lostCollector";
 bool reject=mode!="valid" && mode!="collector" && mode!="mated" && mode!="fallback" && !onReopen;
 Exception error=null;
 try{Coating(false);}catch(Exception ex){error=ex;}
 Need(MonitorCoat.built==MonitorCoat.destroyed,"leaked builder");
 if(reject){
    Need(error!=null && MonitorCoat.saved==0,"bad stage accepted");
    if(mode=="unsupported"||mode=="incomplete"||mode=="duplicate"||mode=="interior"||mode=="failedUpdate")
       Need(MonitorCoat.committed==0,"committed invalid selection");
    else Need(MonitorCoat.committed==1,"did not exercise post-commit failure");
 }else{
    if(error!=null)throw error;
    VerifyNull();Reopen();
    try{Coating(true);}catch(Exception ex){error=ex;}
    if(onReopen){
       Need(error!=null && !File.Exists("coatcheck.result"),"corrupt reopen accepted");
       Need(MonitorCoat.committed==1 && MonitorCoat.saved==1,"mutation during readback");
    }else{
       if(error!=null)throw error;
       VerifyNull();
       Need(MonitorCoat.editors>=2 && MonitorCoat.disposed==MonitorCoat.editors,"missing type readback or leaked editor");
       foreach(string receipt in new[]{"null-shell-updated.tsv","null-shell-readback.tsv"}){
           var rows=File.ReadAllLines(receipt);
           Need(rows.Length==2 && rows[0]=="type\tfaces\tmeshes\tcollectors" && rows[1]==MonitorCoat.receiptType+"\t10\t1\t1","wrong proof "+receipt);
       }
       Need(File.ReadAllText("coatcheck.result")=="PASS|2|2|2|3","material proof mismatch");
    }
 }
 Need(MonitorCoat.disposed==MonitorCoat.editors,"leaked readback editor");
 Console.WriteLine("PASS null shell "+mode);
 }
}
'''
# A split body may have coincident, opposed interior faces with no shared
# node labels. NX then offers twelve faces while ten are actually exposed.
swap(' MeshManager.items.Add(new FEElement{Shape="Hex",Label=2,Mesh=new Mesh(),nodes=second});', r'''
 if(mode=="mated"){
    int next=13;
    foreach(int idx in new[]{0,3,4,7}){
        var clone=new Node{Label=next++,Coordinates=second[idx].Coordinates};
        second[idx]=clone;lines.Add("N,"+clone.Label+","+clone.Coordinates);
    }
 }
 MeshManager.items.Add(new FEElement{Shape="Hex",Label=2,Mesh=new Mesh(),nodes=second});
''')
swap(' File.WriteAllLines("panel.csv",lines);', r'''
 if(mode=="mated"){
    lines[lines.Count-5]="0,2,13,9,10,14,15,11,12,16";
    lines[lines.Count-3]="1,4,15,11,12,16";
    lines[lines.Count-1]="2,6,14,10,9,13";
 }
 File.WriteAllLines("panel.csv",lines);
''')
swap("// CHECK_BODY", journal)
shim += "\nnamespace PanelCore {\n" + geometry[geometry.index("public struct P"):geometry.index("public class Frame")] + "\n}\n"
shim += nx[nx.index("// NX compiles this journal"):]
available = ["valid", "mated", "fallback", "collector", "lostCollector", "collectorWrong", "unsupported", "incomplete", "duplicate", "interior", "failedUpdate",
             "wrongType", "detached", "reversed", "lostFace", "duplicateFace", "reloadMissing",
             "reloadDuplicate", "reloadType", "reloadShared", "reloadDetached", "reloadExport"]
modes = sys.argv[1:] or available
if set(modes) - set(available):
    sys.exit("Unknown Null Shell fixture")
with tempfile.TemporaryDirectory() as directory:
    src = Path(directory) / "Probe.cs"
    src.write_text(shim, encoding="utf-8")
    exe = str(src.with_suffix(".exe"))
    subprocess.run(["mcs", "-langversion:5", "-define:PANEL_LAYERS", "-out:" + exe, str(src)], check=True)
    for mode in modes:
        work = Path(directory) / mode
        work.mkdir()
        subprocess.run(["mono", exe, mode], cwd=work, check=True, timeout=60)
