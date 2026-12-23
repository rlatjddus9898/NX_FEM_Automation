"""Check isolated Coat recovery against NX objects that reject name and tag access.

Only the test double is modified. COAT_SOURCE can select the journal extracted
from the release executable. The native FEM session is simulated by serializing
and restoring the sheet data and material references.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

source = Path(__file__).with_name('test_layer_names.py')
setup = source.read_text(encoding='utf-8').split("\nswap('// CHECK_BODY', journal)", 1)[0]
exec(compile(setup, str(source), 'exec'))
shim = shim[:shim.index(' phase="Properties";', shim.index(' static void Main('))]

swap(' static string Val(string s){', '''
 static string Val(string s){
    if(s=="CoatProfile")return "Isolated";
''')
swap('class NXException:Exception{', '''
class NXException:Exception{
 public NXException():base("A pointer to an invalid OM data structure was found."){Harness.blocked++;}
''')
swap('public static Obj Get(Tag id){Obj obj;return Obj.live.TryGetValue(id,out obj)?obj:null;}',
     'public static Obj Get(Tag id){throw new NXException();}')
# The serializer and the model generator have raw name access, but the
# production journal may only use the normal name API for physical materials.
swap('public string Name{get;set;}', '''
 public string StoredName;
 void Guard(){if(this is MeshCollector || this is NamedPropertyTable)throw new NXException();}
 public string Name{get{Guard();return StoredName;}set{Guard();StoredName=value;}}
''')
swap('public void SetName(string name){', 'public void SetName(string name){Guard();')
swap('public static bool reading;', 'public static bool reading;public static int blocked,enumerations;')
swap('Collector(i).Name="original_"+i;', 'Collector(i).StoredName="original_"+i;')
swap('w.Write(Collector(i).Name);', 'w.Write(Collector(i).StoredName);')
swap('w.Write(kv.Value.Name??"");', 'w.Write(kv.Value.StoredName??"");')
swap('new MeshCollector{Name=r.ReadString()', 'new MeshCollector{StoredName=r.ReadString()')
swap('item.Name=savedName;', 'item.StoredName=savedName;')
swap('return Harness.TypedCard(desc);',
     'var card=Harness.TypedCard(desc);card.StoredName=name;return card;')
swap('Need(Collector(i).Name==ExpectedCollector(i) && t.mat.Material.Name==name,',
     'Need(Collector(i).StoredName=="original_"+i && t.mat.Material.Name==name,')
swap('Need(t.slots[Top].Name=="Aluminium","wrong optical card name");', '')
swap('if(mode!="defaults")Need(t.slots[Top].Tag', 'Need(t.slots[Top].Tag')

# Keep the material collection separate from the model-card collection.
swap('public FemPart MaterialManager,PhysicalMaterials,Expressions,', '''
 public class Materials{
    readonly FemPart fem;
    public Materials(FemPart f){fem=f;}
    public MatBuilder CreatePhysicalMaterialBuilder(PhysicalMaterial.Type k){
       return fem.CreatePhysicalMaterialBuilder(k);
    }
    public PhysicalMaterial[] ToArray(){Harness.enumerations++;return Harness.materials.ToArray();}
 }
 public Materials PhysicalMaterials;
 public FemPart MaterialManager,Expressions,''')
swap('MaterialManager=PhysicalMaterials=Expressions=',
     'PhysicalMaterials=new Materials(this);MaterialManager=Expressions=')

# Start from an enabled core and a shared TOP reference, or two empty slots.
swap(' static void Setup(){', '''
 static void Setup(){
    Layer(0).keys.Add("Enable Radiation");
    Layer(0).SetBooleanPropertyValue("Enable Radiation",true);
    var original=mode=="empty"?null:Card();
''')
swap('t.Link(Top,Desc,Card());', '''
       t.SetStringPropertyValue("Radiation",i==1?"Bottom":"Top and Bottom");
       t.Link(Top,Desc,original);''')
swap('w.Write(Collector(i).StoredName);', '''
          if(i==0)w.Write(Layer(i).GetBooleanPropertyValue("Enable Radiation"));
          else w.Write(Layer(i).GetStringPropertyValue("Radiation"));
          w.Write(Collector(i).StoredName);''')
swap('MeshManager.items[i].Mesh.MeshCollector=new MeshCollector', '''
          if(i==0)t.SetBooleanPropertyValue("Enable Radiation",r.ReadBoolean());
          else t.SetStringPropertyValue("Radiation",r.ReadString());
          MeshManager.items[i].Mesh.MeshCollector=new MeshCollector''')
swap('    bool same=mode!="custom";', '''
    Need(!Layer(0).GetBooleanPropertyValue("Enable Radiation"),"core Radiation on");
    bool same=mode!="custom";''')
shim += r'''
 phase="Properties";Setup();
 Coating(false);Verify(false);Reopen();Verify(true);
 if(mode=="lostIR")Layer(2).slots[Top].PropertyTable.SetDoublePropertyValue(Eps,0.05);
 if(mode=="lostSolar")Layer(1).slots[Top].PropertyTable.SetDoublePropertyValue(Alpha,0.43);
 if(mode=="lostDensity")Layer(0).mat.Material.table.SetDoublePropertyValue("MassDensity",123);
 reading=true;
 Exception failure=null;
 try{Coating(true);}catch(Exception ex){failure=ex;}
 Need(blocked==0,"unsafe OM calls suppressed");
 Need(readWrites==0,"unexpected repair on reopen");
 if(mode.StartsWith("lost")){
    Need(failure!=null && !File.Exists("coatcheck.result"),"corrupt values accepted");
 }else{
    if(failure!=null)throw failure;
    Verify(true);
    Need(File.ReadAllText("coatcheck.result")=="PASS|1|1|1|3","missing full proof");
    Need(File.ReadAllText("core-radiation.tsv").StartsWith("OFF\t"),"core OFF unverified");
    var names=File.ReadAllLines("material-readback.tsv");
    Need(names.Length==4,"missing material reports");
    for(int i=0;i<=2;i++)Need(names[i+1].Split('\t')[3]==Val("Name"+i),"material name");
    Need(enumerations>0,"material collection not consulted for the second shell");
    var collectors=File.ReadAllLines("layer-names-readback.tsv");
    var optics=File.ReadAllLines("optical-names-readback.tsv");
    Need(collectors.Length==4 && optics.Length==3,"missing compatibility reports");
    for(int i=1;i<=3;i++)Need(collectors[i].Split('\t')[2]=="NOT_CHECKED","collector name asserted");
    for(int i=1;i<=2;i++)Need(optics[i].Split('\t')[1]=="NOT_CHECKED","optical name asserted");
    var rows=File.ReadAllLines("shell-optics-readback.tsv");
    Need(rows.Length==3,"missing shell reports");
    for(int i=1;i<=2;i++){
       var row=rows[i].Split('\t');
       var a=Val("Layer"+i).Split(',');
       Need(row[3]=="TOP" && row[4]==a[6] && row[5]==a[7] && row[6]=="0","wrong optical proof");
    }
 }
 Console.WriteLine("PASS OM recovery "+mode);
 }
}
'''
swap('// CHECK_BODY', journal)
shim += '\nnamespace PanelCore {\n' + geometry[geometry.index('public struct P'):geometry.index('public class Frame')] + '\n}\n'
shim += nx[nx.index('// NX compiles this journal'):]

available = ['defaults', 'independent', 'empty', 'lostSolar', 'lostIR', 'lostDensity']
modes = sys.argv[1:] or available
if set(modes) - set(available):
    sys.exit('Unknown OM recovery fixture')
failed = []
with tempfile.TemporaryDirectory() as directory:
    src = Path(directory) / 'Probe.cs'
    src.write_text(shim, encoding='utf-8')
    exe = str(src.with_suffix('.exe'))
    subprocess.run(['mcs', '-langversion:5', '-define:PANEL_LAYERS', '-out:' + exe, str(src)], check=True)
    for mode in modes:
        work = Path(directory) / mode
        work.mkdir()
        proc = subprocess.run(['mono', exe, mode], cwd=work, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, timeout=60)
        if proc.returncode:
            failed.append(mode)
            print('FAIL', mode, proc.stdout.split('Unhandled Exception:')[-1].split('  at ')[0].strip(), flush=True)
        else:
            print(proc.stdout.strip().splitlines()[-1], flush=True)
if failed:
    sys.exit('Failed fixtures: ' + ', '.join(failed))
