"""Test collector creation when SST requires a named shell property.

Reuse the two-HEXA8 fixture. The journal is loaded unchanged from the source
or COAT_SOURCE. Only the simulated NX API and assertions differ here.
"""
from pathlib import Path

source=Path(__file__).with_name("test_null_shell.py")
setup=source.read_text(encoding="utf-8").split('swap("// CHECK_BODY", journal)',1)[0]
exec(compile(setup,str(source),"exec"))


def section(start, end, replacement):
    global shim
    i=shim.index(start)
    j=shim.index(end,i)
    shim=shim[:i]+replacement+shim[j:]


section(' public static bool byCollector', ' public const string nullType=',r'''
 public static bool byCollector{get{return true;}}
 public static int live,bindings,cardCount,lookups,collectorCommits,violations;
 public static bool reading;
 public const string slot="Shell Property",desc="SST_NULL_SECTION";
 public static string input{
    get{
       switch(Harness.mode){
          case "thin":case "reloadThin":return "ThinShell";
          case "required":case "commitObjects":case "ignored":return nullType;
          default:return "sst_84";
       }
    }
 }
 public static PropertyTable FreshTable(){
    var t=new PropertyTable{DescriptorNeutralName=input,DescriptorSpecificName=input};
    t.keys.Add(slot);
    return t;
 }
 public static PhysicalPropertyTable Card(bool wrong){
    var p=new PhysicalPropertyTable{Name="Null Shell"};
    p.PropertyTable.DescriptorNeutralName=wrong?"SST_THIN_SECTION":desc;
    p.PropertyTable.DescriptorSpecificName=wrong?"Thin Shell":"Null Shell";
    return p;
 }
 public static void Check(bool ok,string message){
    if(!ok){violations++;throw new Exception(message);}
 }
''')
swap('class PhysicalPropertyTable:NamedPropertyTable{}',r'''
class PhysicalPropertyTable:NamedPropertyTable{
 public string DescriptorType{get{return PropertyTable.DescriptorNeutralName;}}
 public string LanguageName{get{return "NX SPACE SYSTEMS THERMAL";}}
 public string SolverName{get{return LanguageName;}}
}
''')
swap('public string GetPropertyType(string k){return ',r'''
public string GetPropertyType(string k){
 if(k==MonitorCoat.slot)return "NamedPropertyTable";
 return ''')
swap('public string GetPropertyDescriptorName(string k){return k;}',r'''
public string GetPropertyDescriptorName(string k){
 if(k==MonitorCoat.slot)return MonitorCoat.input==MonitorCoat.nullType?MonitorCoat.desc:"ShellProperty";
 return k;
}
''')
swap('public void SetNamedPropertyTablePropertyValue(string k,NamedPropertyTable n){throw new Exception();}',r'''
public void SetNamedPropertyTablePropertyValue(string k,NamedPropertyTable n){
 MonitorCoat.Check(!MonitorCoat.reading && k==MonitorCoat.slot && keys.Contains(k)
    && n is PhysicalPropertyTable,"wrong property target or mutation during readback");
 if(Harness.mode=="ignored")return;
 MonitorCoat.bindings++;
 nested=n;
}
''')
swap('public NamedPropertyTable CreatePhysicalPropertyTable(string a,string b,string c,string d,int i){throw new Exception();}',r'''
public PhysicalPropertyTable CreatePhysicalPropertyTable(string a,string b,string c,string d,int i){
 MonitorCoat.Check(!MonitorCoat.reading,"created a new property in verification");
 if(a!=MonitorCoat.desc || b!="NX SPACE SYSTEMS THERMAL" || c!=b || i!=0)throw new NXException();
 MonitorCoat.cardCount++;
 return MonitorCoat.Card(Harness.mode=="badHint");
}
''')
section(" class MeshCollectorBuilder{"," class Mesh:Obj{",r'''
 class MeshCollectorBuilder{
 public MeshCollector owner;
 public string CollectorName{get;set;}
 public PropertyTable PropertyTable;
 public bool creating;
 public bool Validate(){return !creating || PropertyTable.nested is PhysicalPropertyTable;}
 public MeshCollector Commit(){
    if(!creating){owner.Name=CollectorName;return owner;}
    MonitorCoat.Check(!MonitorCoat.reading && Validate() && MonitorCoat.created==null,
       "collector commit before physical card binding or duplicate");
    owner=MonitorCoat.created=new MeshCollector{
       Name="Customer label",CollectorNeutralType=MonitorCoat.input,
       ElementPropertyTable=PropertyTable,settings=PropertyTable};
    MonitorCoat.collectorCommits++;
    if(Harness.mode=="commitObjects")return null;
    return owner;
 }
 public Obj[] GetCommittedObjects(){
    MonitorCoat.lookups++;
    return owner==null?new Obj[0]:new Obj[]{owner};
 }
 public void Destroy(){if(creating)MonitorCoat.live--;}
 }
''')
section('public MeshCollectorBuilder CreateCollectorBuilder(MeshCollector c,string type){',' public static int next=',r'''
public MeshCollectorBuilder CreateCollectorBuilder(MeshCollector c,string type){
 if(c==null){
    MonitorCoat.Check(MonitorCoat.built==MonitorCoat.destroyed && MonitorCoat.live==0 &&
           !MonitorCoat.reading,"nested collector or attempted creation on reopen");
    if(type!=MonitorCoat.input)throw new NotSupportedException(type);
    MonitorCoat.live++;
    return new MeshCollectorBuilder{creating=true,PropertyTable=MonitorCoat.FreshTable()};
 }
 return new MeshCollectorBuilder{owner=c,CollectorName=c.Name,PropertyTable=c.settings};
}
''')
swap('class FEElemFace:Obj{','class FEElemFace:Obj{public int generation=MonitorCoat.collectorCommits;')
swap('    MonitorCoat.selected++;',r'''
    MonitorCoat.Check(f.generation==1 && MonitorCoat.live==0,"stale element face after collector commit");
    MonitorCoat.selected++;
''')
swap('CreateSurfaceCoatBuilder(object arg){',r'''
CreateSurfaceCoatBuilder(object arg){
 MonitorCoat.Check(MonitorCoat.live==0,"collector builder is still open");
''')
section(' Need(MonitorCoat.built==',' Need(shell.savedType==',r'''
 Need(MonitorCoat.built==2 && MonitorCoat.destroyed==2 && MonitorCoat.live==0 &&
      MonitorCoat.violations==0,"builder lifetime or unsafe operation");
 Need(MonitorCoat.related>0 && MonitorCoat.collectorCommits==1,"missing native selection or duplicate collector");
 Need(MonitorCoat.bindings>=1 && MonitorCoat.cardCount==1,"wrong card count or no binding");
 if(mode=="commitObjects")Need(MonitorCoat.lookups>0,"GetCommittedObjects not consulted");
 var actual=shell.MeshCollector.ElementPropertyTable.GetNamedPropertyTablePropertyValue(MonitorCoat.slot);
 Need(actual is PhysicalPropertyTable && actual.PropertyTable.DescriptorSpecificName=="Null Shell",
      "missing physical null shell property");
''')
swap(' MonitorCoat.output=fresh;',r'''
 MonitorCoat.output=fresh;
 MonitorCoat.reading=true;
 fresh.MeshCollector.Name="Null Shell";
 var table=MonitorCoat.FreshTable();
 if(mode!="reloadMissingCard")table.nested=MonitorCoat.Card(mode=="reloadCard"||mode=="reloadThin");
 fresh.MeshCollector.settings=fresh.MeshCollector.ElementPropertyTable=table;
''')
section(' phase="Properties";\n bool onReopen=', ' Exception error=null;',r'''
 phase="Properties";
 if(MonitorCoat.input!=MonitorCoat.nullType)
    File.WriteAllText("null-shell-descriptors.tsv","kind\tkey\n"+
        (MonitorCoat.input=="ThinShell"?"":"collector\tsst_84\n")+
        "physical\tSST_NULL_SECTION\n",Encoding.UTF8);
 bool onReopen=mode.StartsWith("reload");
 bool reject=mode=="ignored" || mode=="badHint";
''')
section('    if(mode=="unsupported"||mode=="incomplete"', '    if(error!=null)throw error;',r'''
    Need(MonitorCoat.violations==0 && MonitorCoat.live==0,"unsafe operation or builder leak");
    Need(MonitorCoat.committed==0 && MonitorCoat.cardCount>0,"wrong card accepted or physical property path not tested");
 }else{
''')
swap(' Console.WriteLine("PASS null shell "+mode);',r'''
 Need(MonitorCoat.violations==0 && MonitorCoat.live==0,"unsafe mutation or builder leak");
 Console.WriteLine("PASS null binding "+mode);
''')
swap("// CHECK_BODY",journal)
shim+="\nnamespace PanelCore {\n"+geometry[geometry.index("public struct P"):geometry.index("public class Frame")]+"\n}\n"
shim+=nx[nx.index("// NX compiles this journal"):]
available=["required","opaque","thin","commitObjects","reloadCard","reloadThin",
           "reloadMissingCard","ignored","badHint"]
modes=sys.argv[1:] or available
if set(modes)-set(available):
    sys.exit("Unknown Null Shell physical property test")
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
            msg=result.stdout.split("Unhandled Exception:")[-1].split("  at ")[0]
            print("FAIL",mode,msg.strip()[:480],flush=True)
        else:
            print(result.stdout.strip().splitlines()[-1],flush=True)
    if failed:
        sys.exit("Failed Null Shell physical property test " + ", ".join(failed))
