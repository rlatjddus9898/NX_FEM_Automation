"""Check visible material and collector names on a mock sandwich after re-open.

The NX journal is injected unchanged. The test fixture tracks physical material
creation and round-trips collector names, material references and optical cards.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

source = Path(__file__).with_name("test_shell_optics.py")
setup = source.read_text(encoding="utf-8").split("swap('// CHECK_BODY', journal)", 1)[0]
exec(compile(setup, str(source), 'exec'))


def section(start, end, text):
    global shim
    i = shim.index(start)
    j = shim.index(end, i)
    shim = shim[:i] + text + shim[j:]


section(' if(s=="Name0")', ' if(s=="LayerPhase")', r'''
 if(s=="Name0")return mode=="custom"?"Core User":"Honeycomb_CORE_AL";
 if(s=="Name1")return mode=="custom"?"Upper User":"AL2024-T3";
 if(s=="Name2")return mode=="custom"?"Lower User":"AL2024-T3";
''')
section(' if(s=="Layer0" && mode=="scalar")', ' if(s=="WorkPart")', r'''
 if(s=="Layer0")return "0,200,900,2,2,3,0.13,0.03";
 if(s=="Layer1")return mode=="defaults"?"1,2780,875,121,121,121,0.13,0.03":"0.4,2780,875,121,121,121,0.2,0.8";
 if(s=="Layer2"){
    if(mode=="defaults")return "1,2780,875,121,121,121,0.13,0.03";
    if(mode=="custom")return "0.6,2700,900,123,123,123,0.4,0.7";
    if(mode=="differentDensity")return "0.6,2781,875,121,121,121,0.4,0.7";
    if(mode=="differentHeat")return "0.6,2780,874,121,121,121,0.4,0.7";
    if(mode=="differentK")return "0.6,2780,875,120,120,120,0.4,0.7";
    return "0.6,2780,875,121,121,121,0.4,0.7";
 }
''')
swap('public void SetName(string value){Name=value;}', r'''
 public void SetName(string name){
    if(Harness.reading){Harness.readWrites++;throw new Exception("renamed during readback");}
    if(this is MeshCollector && Harness.mode=="ignored"&&Name=="original_2"){Harness.dropped=true;return;}
    Name=name;
 }''')
swap('public object Commit(){return new PhysicalMaterial{Name=ItemName,table=ItemPropertyTable};}', r'''
 public object Commit(){
    if(Harness.reading){Harness.readWrites++;throw new Exception("created material during readback");}
    var mat=new PhysicalMaterial{Name=ItemName,table=ItemPropertyTable};
    Harness.materials.Add(mat);
    return mat;
 }''')
section(' static void Setup(){', ' static readonly string[] scalars=', r'''
 public static List<PhysicalMaterial> materials=new List<PhysicalMaterial>();
 public static bool reading;
 public static int readWrites;
 static MeshCollector Collector(int i){return MeshManager.items[i].Mesh.MeshCollector;}
 static string ExpectedCollector(int i){
    return new[]{Val("Name0"),"facesheet_upper","facesheet_lower"}[i];
 }
 static void Setup(){
    for(int i=0;i<=2;i++)Collector(i).Name="original_"+i;
    for(int i=1;i<=2;i++){
       var t=Layer(i);
       t.keys.Remove(Alpha);t.keys.Remove(Eps);
       t.keys.Add("Radiation");
       var back=Card();bottomTags[i]=back.Tag;
       t.Link(Top,Desc,Card());t.Link(Bottom,Desc,back);
    }
 }
''')
swap('    using(var w=new BinaryWriter(File.Create("optics.bin"))){', r'''
    using(var w=new BinaryWriter(File.Create("optics.bin"))){
       for(int i=0;i<=2;i++){
          w.Write(Collector(i).Name);
          w.Write(materials.IndexOf(Layer(i).mat.Material));
          w.Write(Layer(i).mat.Material.Name);
       }''')
swap('    using(var r=new BinaryReader(File.OpenRead("optics.bin"))){', r'''
    using(var r=new BinaryReader(File.OpenRead("optics.bin"))){
       // Fresh collectors protect against tests accidentally relying on original tags.
       for(int i=0;i<=2;i++){
          var t=Layer(i);
          MeshManager.items[i].Mesh.MeshCollector=new MeshCollector{Name=r.ReadString(),ElementPropertyTable=t};
          t.mat.Material=materials[r.ReadInt32()];
          t.mat.Material.Name=r.ReadString();
       }''')
section(' static void Verify(bool reopened){', ' // CHECK_BODY', r'''
 static void Verify(bool reopened){
    bool same=mode!="custom";
    Need(materials.Count==(same?2:3),"wrong physical material count");
    Need(Collector(1)!=Collector(2) && Collector(1)!=Collector(0) && Collector(2)!=Collector(0),
         "name collision merged collectors");
    Need((Layer(1).mat.Material==Layer(2).mat.Material)==same,"wrong sheet material identity");
    Need(Layer(0).mat.Material!=Layer(1).mat.Material,"shared with core");
    for(int i=0;i<=2;i++){
       string name=Val("Name"+i);
       var t=Layer(i);
       Need(Collector(i).Name==ExpectedCollector(i) && t.mat.Material.Name==name,"material or collector name "+i);
       var a=Val("Layer"+i).Split(',').Select(r=>double.Parse(r)).ToArray();
       var m=t.mat.Material.table;
       Need(m.GetDoublePropertyValue("MassDensity")==a[1] && m.GetDoublePropertyValue("SpecificHeat")==a[2],"rho or heat");
       if(i==0){
          Need(m.GetDoublePropertyValue("KX")==2 && m.GetDoublePropertyValue("KY")==2 &&
               m.GetDoublePropertyValue("KZ")==3,"core conductivity");
          continue;
       }
       Need(m.GetDoublePropertyValue("ThermalConductivity")==a[3],"shell conductivity");
       Need(t.GetDoublePropertyValue("Thickness")==a[0],"thickness shared");
       Need(t.GetStringPropertyValue("Radiation")=="Top","outward selection");
       Need(t.slots[Top].Name=="Aluminium","wrong optical card name");
       if(mode!="defaults")Need(t.slots[Top].Tag!=Layer(3-i).slots[Top].Tag,"shared optical card");
       var face=t.slots[Top].PropertyTable;
       Need(face.GetDoublePropertyValue(Alpha)==a[6] && face.GetDoublePropertyValue(Eps)==a[7],"wrong optical pair");
       var back=t.slots[Bottom];
       Need((reopened||bottomTags[i]==back.Tag) && back.PropertyTable.GetDoublePropertyValue(Alpha)==0.91 &&
            back.PropertyTable.GetDoublePropertyValue(Eps)==0.92,"inward face changed");
    }
 }
''')
shim = shim[:shim.index(' phase="Properties";', shim.index(' static void Main('))] + r'''
 phase="Properties";Setup();
 Exception failure=null;
 try{Coating(false);}catch(Exception ex){failure=ex;}
 if(mode.StartsWith("different")||mode=="ignored"){
    Need(failure!=null&&!File.Exists("optics.bin"),"unsafe model saved");
    if(mode=="ignored")Need(dropped,"missing collector write attempt");
 }else{
    if(failure!=null)throw failure;
    Verify(false);Reopen();Verify(true);
    if(mode=="corruptCollector")Collector(2).Name+=" (1)";
    if(mode=="corruptMaterial")Layer(0).mat.Material.Name="PL_CORE_Honeycomb_CORE_AL";
    reading=true;
    try{Coating(true);}catch(Exception ex){failure=ex;}
    Need(readWrites==0,"unexpected readback repair");
    if(mode.StartsWith("corrupt")){
       Need(failure!=null&&!File.Exists("coatcheck.result"),"incorrect persisted name accepted");
    }else{
       if(failure!=null)throw failure;
       Verify(true);
       Need(File.ReadAllText("coatcheck.result")=="PASS|1|1|1|3","failed readback proof");
       var rows=File.ReadAllLines("material-readback.tsv");
       Need(rows.Length==4,"wrong mesh count");
       var names=File.ReadAllLines("layer-names-readback.tsv");
       Need(names.Length==4 && File.ReadAllText("layer-names-readback.tsv")==File.ReadAllText("layer-names-updated.tsv"),
            "collector/material report changed");
       for(int i=0;i<=2;i++){
          string name=Val("Name"+i),layer=new[]{"CORE","UPPER","LOWER"}[i];
          Need(rows[i+1].Split('\t')[3]==name,"material report name");
          Need(names[i+1]==layer+"\t"+name+"\t"+ExpectedCollector(i),"collector report name");
       }
    }
 }
 Console.WriteLine("PASS layer names "+mode);
 }
}
'''
swap('// CHECK_BODY', journal)
shim += '\nnamespace PanelCore {\n' + geometry[geometry.index('public struct P'):geometry.index('public class Frame')] + '\n}\n'
shim += nx[nx.index('// NX compiles this journal'):]
available = ['defaults', 'independent', 'custom', 'differentDensity', 'differentHeat',
             'differentK', 'ignored', 'corruptCollector', 'corruptMaterial']
modes = sys.argv[1:] or available
if set(modes) - set(available):
    sys.exit('Unknown layer name fixture')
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
