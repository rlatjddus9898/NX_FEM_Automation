"""Run an isolated optical type probe followed by normal coating and re-open.

This uses synthetic NX property tables without a preinstalled XML catalog.
Depending on the fixture, the live model accepts an opaque ID, the original
factory input or only the single prototype exported from the disposable FEM.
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


swap('class NamedPropertyTable:Obj{public PropertyTable PropertyTable=new PropertyTable();}', r'''
 class NamedPropertyTable:Obj{
    public PropertyTable PropertyTable=new PropertyTable();
    public string DescriptorType{get;set;}
    public string LanguageName{get;set;}
    public string SolverName{get;set;}
    public int Label{get;set;}
 }''')
section(' public ModelingObjectPropertyTable[] ToArray(){',
        ' public NamedPropertyTable CreatePhysicalPropertyTable(', r'''
 public bool disposable;
 public int imports,copies,attempts;
 public List<NamedPropertyTable> registry=new List<NamedPropertyTable>();
 public NamedPropertyTable[] ToArray(){return registry.ToArray();}
 public FemPart NewThermoOpticalPropMgr(){return this;}
 public void Destroy(){}
 public void Export(string path,NamedPropertyTable[] items){
    if(!disposable||items.Length!=1||!registry.Contains(items[0])||items[0].DescriptorType!=Harness.Native)
       throw new Exception("wrong prototype export");
    if(Harness.mode=="nativeSeed")File.WriteAllText(path,"mock");
 }
 public void ImportFromXml(string path){
    if(disposable||Harness.readOnly||Harness.mode!="nativeSeed"||File.ReadAllText(path)!="mock"||
       registry.Count!=0||attempts==0)throw new Exception("invalid prototype import");
    imports++;
    Seed();
 }
 ModelingObjectPropertyTable Seed(){
    var c=Harness.TypedCard(Harness.Advanced);
    c.DescriptorType=Harness.Native;c.LanguageName=Harness.Language;c.SolverName=Harness.Solver;
    registry.Add(c);
    return c;
 }
 public ModelingObjectPropertyTable CopyModelingObjectPropertyTable(ModelingObjectPropertyTable source){
    if(Harness.readOnly)throw new Exception("copy during readback");
    if(Harness.mode=="nativeSeed"&&registry.Contains(source)){copies++;return Seed();}
    throw new NXException();
 }
 public ModelingObjectPropertyTable CreateModelingObjectPropertyTable(
    string d,string language,string solver,string name,int label){
    if(Harness.readOnly)throw new Exception("creation during readback");
    if(language!=Harness.Language||solver!=Harness.Solver)throw new NXException();
    bool irOnly=disposable && Harness.mode=="nativeIRFilter" && d==Harness.Compact;
    if(!disposable){attempts++;if(Harness.mode=="nativeSeed")throw new NXException();}
    if(!irOnly && d!=((disposable||Harness.mode=="nativeAlias")?Harness.TrialName():Harness.Native))throw new NXException();
    var card=Harness.TypedCard(irOnly?Harness.Basic:Harness.Advanced);
    card.Name=name;
    card.DescriptorType=irOnly?"ir_unsupported":Harness.Native;
    card.LanguageName=language;card.SolverName=solver;card.Label=label;
    registry.Add(card);
    return card;
 }
''')
swap('    if(!slots.ContainsKey(k))throw new Exception("unknown slot "+k);', r'''
    if(Harness.readOnly)throw new Exception("slot written during readback");
    if(!slots.ContainsKey(k)||k!="Top Optical Property")throw new Exception("wrong surface");
    if(n==null || n.DescriptorType!=Harness.Native)throw new Exception("wrong card identity");
''')
swap('if(Harness.mode=="dropValue" && k=="IR Emissivity" && v==0.7){',r'''
    if(Harness.readOnly)throw new Exception("scalar written during readback");
    if(Harness.mode=="dropValue" && k=="IR Emissivity" && v==0.7){
''')
section(' static void Setup(){', ' static readonly string[] scalars=', r'''
 public const string Native="native_x4",Language="language_q7",Solver="NX SPACE SYSTEMS THERMAL";
 public const string Compact="Thermo-Optical Properties-Advanced";
 const string XmlHint="catalog_type_092",SlotHint="table_4208";
 public static bool readOnly;
 static string CoreKey(){return mode=="elementCore"?"Element Optical Property":Slot;}
 public static string TrialName(){
    if(mode=="nativeCompact")return Compact;
    if(mode=="nativeXmlHint")return XmlHint;
    if(mode=="nativeSlot")return SlotHint;
    return Advanced;
 }
 static void Setup(){
    for(int side=0;side<=2;side++){
       var t=Layer(side);
       t.keys.Remove(Alpha);t.keys.Remove(Eps);
       t.Link(side==0?CoreKey():Top,side==0?"core_slot":SlotHint,null);
       if(side!=0)t.Link(Bottom,"inward_slot",TypedCard(Advanced));
    }
    if(mode=="nativeXmlHint")
       File.WriteAllLines("optical-descriptors.txt",new[]{"unusable_hint",XmlHint},Encoding.UTF8);
 }
 static void Trial(){
    var test=new FemPart{disposable=true};
    test.PhysicalPropertyTables=new FemPart();
    test.PhysicalPropertyTables.registry.Add(new PhysicalPropertyTable{
       DescriptorType="Thin Shell",LanguageName=Language,SolverName=Solver,Label=1});
    Need(!File.Exists("optical-types.tsv") && !File.Exists("optical_prop.xml"),"unexpected incoming metadata");
    new LaminateRun{fem=test}.ProbeNative();
    var lines=File.ReadAllLines("optical-types.tsv",Encoding.UTF8);
    Need(lines.Length==1 && lines[0]==Native+"\t"+Language+"\t"+Solver+"\t3","probe did not emit verified tuple");
    var factory=File.ReadAllLines("optical-factory.tsv",Encoding.UTF8);
    Need(factory.Length==1 && factory[0]==TrialName()+"\t"+Language+"\t"+Solver+"\t3","lost original factory tuple");
    Need(File.Exists("optical-seed.xml")== (mode=="nativeSeed"),"incorrect seed output");
    Need(test.registry.Any(o=>o.DescriptorType==Native),"missing disposable trial");
    if(mode=="nativeIRFilter")
       Need(test.registry.Any(o=>o.DescriptorType=="ir_unsupported"),"missing IR-only trial");
    for(int side=0;side<=2;side++)
       Need(Layer(side).slots[side==0?CoreKey():Top]==null,"probe attached a live card");
    Need(!File.Exists("optics.bin") && part.registry.Count==0,"probe leaked into live FEM");
    Need(!File.Exists("optical_prop.xml"),"unexpected XML catalog");
 }
''')
# Round-trip both shell links and the untouched, unassigned core slot.
assert shim.count('for(int i=1;i<=2;i++){') == 3
shim = shim.replace('for(int i=1;i<=2;i++){','for(int i=0;i<=2;i++){',2)
swap('w.Write(kv.Value.PropertyTable.DescriptorNeutralName);',r'''
                w.Write(kv.Value.PropertyTable.DescriptorNeutralName);
                w.Write(kv.Value.DescriptorType??"");
''')
swap('             if(item!=null)ReadScalars(r,item.PropertyTable);',r'''
             if(item!=null){item.DescriptorType=r.ReadString();ReadScalars(r,item.PropertyTable);}
''')
section(' static void Verify(bool reopened){',' // CHECK_BODY',r'''
 static void Verify(){
    var tags=new List<int>();
    for(int side=0;side<=2;side++){
       var t=Layer(side);
       Need(t.mat.Material!=null,"lost thermal material");
       if(side==0){
          Need(t.slots.Count==1 && t.slots[CoreKey()]==null && !t.data.ContainsKey(Alpha) &&
               !t.data.ContainsKey(Eps),"3D core optical card or scalar assigned");
          continue;
       }
       Need(t.GetDoublePropertyValue("Thickness")== (side==1?0.4:0.6),"shell thickness");
       var b=t.slots[Bottom].PropertyTable;
       Need(b.GetDoublePropertyValue(Alpha)==0.91 && b.GetDoublePropertyValue(Eps)==0.92,"inward modification");
       var link=t.slots[Top];
       Need(link!=null && link.Name=="Aluminium" && link.DescriptorType==Native &&
            !tags.Contains(link.Tag),"invalid, misnamed or shared card "+side);
       tags.Add(link.Tag);
       var values=link.PropertyTable;
       Need(values.GetDoublePropertyValue(Alpha)==new[]{0.3,0.2,0.4}[side],"solar value "+side);
       Need(values.GetDoublePropertyValue(Eps)==new[]{0.5,0.8,0.7}[side],"IR value "+side);
    }
 }
''')
shim = shim[:shim.index(' phase="Properties";', shim.index(' static void Main('))] + r'''
 phase="Properties";Setup();Trial();
 Coating(false);Verify();
 Need(part.registry.Count==2,"expected one optical card per shell only");
 Need(part.imports==(mode=="nativeSeed"?1:0)&&part.copies==(mode=="nativeSeed"?1:0),"wrong seed or copy count");
 File.Delete("optical-types.tsv");
 File.Delete("optical-factory.tsv");
 File.Delete("optical-seed.xml");
 if(File.Exists("optical-descriptors.txt"))File.Delete("optical-descriptors.txt");
 Reopen();Verify();
 readOnly=true;Coating(true);Verify();
 Need(File.ReadAllText("coatcheck.result")=="PASS|1|1|1|3","wrong final status");
 Need(File.ReadAllText("optics-set.txt")=="0,0,0" && File.ReadAllText("optics-read.txt")=="0,0,0","incomplete verification");
 var diagnostics=File.ReadAllLines("optical-diagnostics.tsv");
 Need(diagnostics.Length==4,"diagnostic count");
 for(int i=1;i<=3;i++){
    var row=diagnostics[i].Split('\t');
    Need(row.Length==6 && row[0]==new[]{"CORE","UPPER","LOWER"}[i-1] &&
         row[3]=="0" && row[4]==(i==1?"NOT_EXPOSED":"OK"),"diagnostic status");
 }
 Console.WriteLine("PASS native optics "+mode);
 }
}
'''
swap('// CHECK_BODY', journal)
shim += '\nnamespace PanelCore {\n' + geometry[geometry.index('public struct P'):geometry.index('public class Frame')] + '\n}\n'
shim += nx[nx.index('// NX compiles this journal'):]
available = ['nativePublished','nativeCompact','nativeXmlHint','nativeSlot','nativeIRFilter','elementCore',
             'nativeAlias','nativeSeed']
modes = sys.argv[1:] or available
if set(modes) - set(available):
    sys.exit('Unknown native optics fixture')
failed = []
with tempfile.TemporaryDirectory() as directory:
    src = Path(directory) / 'NativeOptics.cs'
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
