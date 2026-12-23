"""SST fallback when creation by collector descriptor is unavailable.

Model an automatic QUAD coat in a new ThinShell collector. The coat may be
accepted only after a verified physical binding or a real Null Shell switch.
The previous collector membership includes unused collectors, not just meshes.
"""
from pathlib import Path

source=Path(__file__).with_name('test_null_binding.py')
setup=source.read_text(encoding="utf-8").split('swap("// CHECK_BODY",journal)',1)[0]
exec(compile(setup,str(source),"exec"))

swap('cardCount,lookups,collectorCommits','cardCount,collectorCommits')
section(' public static string input{',' public static PhysicalPropertyTable Card(bool wrong)',r'''
 public const string input="ThinShell",toggle="Use Null Shell";
 public static int attempts,snapshots;
 public static bool useSwitch{get{return Harness.mode.EndsWith("Switch");}}
 public static MeshCollector unused=new MeshCollector{Name="Null Shell",CollectorNeutralType=input};
 public static PropertyTable FreshTable(){
    var t=new PropertyTable{DescriptorNeutralName=input,DescriptorSpecificName=input};
    if(Harness.mode!="noSlot")t.keys.Add(useSwitch?toggle:slot);
    return t;
 }
''')
# Unlike a direct collector construction, automatic mode must first create the
# mesh. The physical property remains unset when the mesh builder is destroyed.
swap('public bool GetBooleanPropertyValue(string k){return gate;}',r'''
 public bool nullOption;
 public bool GetBooleanPropertyValue(string k){
    if(k==MonitorCoat.toggle)return nullOption;
    return gate;
 }
''')
swap('public void SetBooleanPropertyValue(string k,bool v){gate=v;',r'''
 public void SetBooleanPropertyValue(string k,bool v){
    if(k==MonitorCoat.toggle){
       MonitorCoat.Check(!MonitorCoat.reading && keys.Contains(k) && v && MonitorCoat.created!=null &&
             MonitorCoat.built==MonitorCoat.destroyed,"invalid null toggle");
       if(Harness.mode!="ignoredSwitch"){nullOption=true;MonitorCoat.bindings++;}
       return;
    }
    gate=v;''')
for method in ('GetBasePropertyType','GetPropertyType'):
    swap(method+'(string k){',method+'(string k){if(k==MonitorCoat.toggle)return "Boolean";')
swap('if(Harness.mode=="ignored")return;',r'''
 MonitorCoat.Check(MonitorCoat.created!=null && MonitorCoat.built==MonitorCoat.destroyed,
                   "active coat builder during binding");
 if(Harness.mode=="ignored")return;''')
section(' class MeshCollectorBuilder{',' class Mesh:Obj{',r'''
 class MeshCollectorBuilder{
    public MeshCollector owner;
    public string CollectorName{get;set;}
    public PropertyTable PropertyTable;
    public bool Validate(){return true;}
    public MeshCollector Commit(){
       if(owner!=MonitorCoat.created){
           MonitorCoat.Check(MonitorCoat.output==null || owner!=MonitorCoat.output.MeshCollector,
                      "previous collector modified");
           owner.Name=CollectorName;return owner;
       }
       MonitorCoat.Check(!MonitorCoat.reading && MonitorCoat.built==MonitorCoat.destroyed,
                      "late edit or live Surface Coat builder");
       owner.settings=owner.ElementPropertyTable=PropertyTable;
       owner.Name=CollectorName;
       MonitorCoat.collectorCommits++;
       return owner;
    }
    public void Destroy(){if(owner==MonitorCoat.created)MonitorCoat.live--;}
 }
''')
section('public MeshCollectorBuilder CreateCollectorBuilder(MeshCollector c,string type){',' public static int next=',r'''
public MeshCollector[] GetMeshCollectors(){
    var seen=new Dictionary<Tag,MeshCollector>();
    foreach(var e in items)seen[e.Mesh.MeshCollector.Tag]=e.Mesh.MeshCollector;
    seen[MonitorCoat.unused.Tag]=MonitorCoat.unused;
    if(MonitorCoat.committed==0)MonitorCoat.snapshots++;
    return seen.Values.ToArray();
}
public MeshCollectorBuilder CreateCollectorBuilder(MeshCollector c,string type){
 if(c==null){
    MonitorCoat.Check(MonitorCoat.built==MonitorCoat.destroyed && MonitorCoat.live==0 &&
           !MonitorCoat.reading,"nested collector or attempted creation on reopen");
    MonitorCoat.attempts++;
    throw new NotSupportedException(type);
 }
 if(c==MonitorCoat.created){
    MonitorCoat.Check(MonitorCoat.built==MonitorCoat.destroyed && MonitorCoat.live==0,"nested editor");
    MonitorCoat.live++;
    var table=MonitorCoat.FreshTable();
    table.nested=c.ElementPropertyTable.nested;table.nullOption=c.ElementPropertyTable.nullOption;
    return new MeshCollectorBuilder{owner=c,CollectorName=c.Name,PropertyTable=table};
 }
 return new MeshCollectorBuilder{owner=c,CollectorName=c.Name,PropertyTable=c.settings};
}
''')
swap('f.generation==1 && MonitorCoat.live==0','f.generation==0 && MonitorCoat.live==0')
swap('ElementType.DestinationCollector.AutomaticMode==MonitorCoat.byCollector',
     '!ElementType.DestinationCollector.AutomaticMode')
section('    if(MonitorCoat.byCollector){','    if(Harness.mode=="wrongType"){',r'''
    MonitorCoat.Check(MonitorCoat.snapshots>0 && (Harness.mode=="retry"?MonitorCoat.attempts==0:MonitorCoat.attempts>0),"no pre-commit collector inventory or no fallback");
    if(Harness.mode=="sharedSkin"){
       mesh.MeshCollector=MeshManager.items[2].Mesh.MeshCollector;
    }else if(Harness.mode=="unused"){
       mesh.MeshCollector=MonitorCoat.unused;
    }else{
       var holder=mesh.MeshCollector;
       holder.CollectorNeutralType=MonitorCoat.input;
       holder.ElementPropertyTable=holder.settings=MonitorCoat.FreshTable();
       MonitorCoat.created=holder;
    }
''')
section(' Need(MonitorCoat.built==',' Need(shell.savedType==',r'''
 Need(MonitorCoat.built==MonitorCoat.destroyed && MonitorCoat.live==0 &&
      MonitorCoat.violations==0,"builder lifetime or unsafe operation");
 Need(MonitorCoat.related>0 && MonitorCoat.bindings>0,"missing selection or binding");
 Need(shell.MeshCollector==MonitorCoat.created,"unrelated collector");
 var t=shell.MeshCollector.ElementPropertyTable;
 if(MonitorCoat.useSwitch)Need(t.nullOption,"Null Shell switch is off");
 else Need(t.nested is PhysicalPropertyTable && t.nested.PropertyTable.DescriptorSpecificName=="Null Shell",
      "physical Null Shell absent");
''')
section(' var table=MonitorCoat.FreshTable();\n if(mode!="reloadMissingCard")',' if(mode=="lostCollector")',r'''
 var table=MonitorCoat.FreshTable();
 MonitorCoat.created=fresh.MeshCollector;
 if(MonitorCoat.useSwitch)table.nullOption=mode!="reloadSwitch";
 else if(mode!="reloadMissingCard")table.nested=MonitorCoat.Card(mode=="reloadCard");
 fresh.MeshCollector.settings=fresh.MeshCollector.ElementPropertyTable=table;
''')
swap('if(MonitorCoat.input!=MonitorCoat.nullType)','if(!MonitorCoat.useSwitch)')
swap('bool reject=mode=="ignored" || mode=="badHint";',r'''
 bool reject=mode=="ignored" || mode=="ignoredSwitch" || mode=="noSlot" ||
        mode=="badHint" || mode=="sharedSkin" || mode=="unused";''')
swap('Need(MonitorCoat.committed==0 && MonitorCoat.cardCount>0,"wrong card accepted or physical property path not tested");',r'''
    Need(MonitorCoat.committed==1 && MonitorCoat.related>0,"did not test staged automatic creation");
    if(mode=="sharedSkin" || mode=="unused")Need(MonitorCoat.bindings==0,"existing collector edited");
''')
swap('PASS null binding','PASS null automatic')
swap(' if(s=="NullScope")return "All";','''
 if(mode=="retry" && s=="CoatProfile")return "Isolated";
 if(mode=="retry" && s=="NullAutoRetry")return "True";
 if(s=="NullScope")return "All";''')
swap("class FemPart{","class FemPart{public PhysicalMaterial[] ToArray(){var m=new List<PhysicalMaterial>();foreach(var o in Obj.live.Values)if(o is PhysicalMaterial)m.Add((PhysicalMaterial)o);return m.ToArray();}")
swap("// CHECK_BODY",journal)
shim+="\nnamespace PanelCore {\n"+geometry[geometry.index("public struct P"):geometry.index("public class Frame")]+"\n}\n"
shim+=nx[nx.index("// NX compiles this journal"):]
available=["retry","auto","nativeSwitch","reloadCard","reloadMissingCard","reloadSwitch","ignored",
           "ignoredSwitch","badHint","noSlot","sharedSkin","unused"]
modes=sys.argv[1:] or available
if set(modes)-set(available):
    sys.exit("Unknown automatic Null Shell fixture")
with tempfile.TemporaryDirectory() as directory:
    src=Path(directory)/"Probe.cs"
    src.write_text(shim,encoding="utf-8")
    exe=str(src.with_suffix(".exe"))
    subprocess.run(["mcs","-langversion:5","-define:PANEL_LAYERS","-out:"+exe,str(src)],check=True)
    failed=[]
    for mode in modes:
        work=Path(directory)/mode
        work.mkdir()
        result=subprocess.run(["mono",exe,mode],cwd=work,text=True,timeout=60,
                              stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        if result.returncode:
            failed.append(mode)
            print("FAIL",mode,result.stdout.split("Unhandled Exception:")[-1].split("  at ")[0].strip()[:460],flush=True)
        else:
            print(result.stdout.strip().splitlines()[-1],flush=True)
    if failed:
        sys.exit("Failed automatic Null Shell scenarios " + ", ".join(failed))
