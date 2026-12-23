"""Exercise native optical-card factory recovery with the unmodified NX journal.

All card IDs, language names and limitations here are synthetic fault injection.
The mock binary reload checks links and saved values, not NX FEM serialization.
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


swap('class ModelingObjectPropertyTable:NamedPropertyTable{}', r'''
 class ModelingObjectPropertyTable:NamedPropertyTable{
   public string DescriptorType{get;set;}
   public string LanguageName{get;set;}
   public string SolverName{get;set;}
   public int Label{get;set;}
 }''')
section(' public ModelingObjectPropertyTable[] ToArray(){', ' public NamedPropertyTable CreatePhysicalPropertyTable(', r'''
 public List<ModelingObjectPropertyTable> objects=new List<ModelingObjectPropertyTable>();
 public ModelingObjectPropertyTable[] ToArray(){return objects.ToArray();}
 public ModelingObjectPropertyTable Register(ModelingObjectPropertyTable card,string name,int label){
    if(String.IsNullOrWhiteSpace(name))throw new NXException();
    if(label==0){
       label=1;
       while(objects.Any(c=>c.Label==label))label++;
    }
    if(label<1 || objects.Any(c=>c.Label==label || c.Name==name))throw new NXException();
    card.Name=name;card.Label=label;objects.Add(card);return card;
 }
 public ModelingObjectPropertyTable CreateModelingObjectPropertyTable(string desc,string language,string solver,string name,int label){
    var mode=Harness.mode;
    if(mode=="cloneTemplate" || mode=="unrecoverable")throw new NXException();
    if(mode=="shortName" && (name.Length>16 || name.Any(c=>c>127)))throw new NXException();
    if(mode=="positiveLabel" && label==0)throw new NXException();
    if(mode=="shadow" || mode=="dormant"){
       if(desc!=Harness.Advanced)throw new NXException();
    }else if(desc!=Harness.Native || language!=Harness.Lang || solver!=Harness.Solver)throw new NXException();
    return Register(Harness.Prototype(),name,label);
 }
 public ModelingObjectPropertyTable CopyModelingObjectPropertyTable(ModelingObjectPropertyTable src){
    if(Harness.mode!="cloneTemplate" || !objects.Contains(src) || src.DescriptorType!=Harness.Native)throw new NXException();
    var clone=Harness.Prototype();
    foreach(var key in src.PropertyTable.keys)
       clone.PropertyTable.SetDoublePropertyValue(key,src.PropertyTable.GetDoublePropertyValue(key));
    return Register(clone,"Clone"+objects.Count,0);
 }
''')
swap('    if(!slots.ContainsKey(k))throw new Exception("unknown slot "+k);',r'''
    if(!slots.ContainsKey(k))throw new Exception("unknown slot "+k);
    if(k=="Bottom Optical Property" || k=="Optical Property")throw new Exception("inactive or inward link changed");
    if(n==null || n.PropertyTable.DescriptorNeutralName!=Harness.Advanced)throw new Exception("incompatible card");
''')
section(' static void Setup(){', ' static readonly string[] scalars=',r'''
 public const string Native="mobj_7051",Lang="lang_x4",Solver="NX SPACE SYSTEMS THERMAL";
 static ModelingObjectPropertyTable prototype;
 public static ModelingObjectPropertyTable Prototype(){
    var card=TypedCard(Advanced);
    card.DescriptorType=Native;card.LanguageName=Lang;card.SolverName=Solver;
    return card;
 }
 static void Setup(){
    string valid=Native+"\t"+Lang+"\t"+Solver+"\t3\n";
    if(mode=="sameType")File.WriteAllText("optical-types.tsv",valid+Native+"\tlegacy\t"+Solver+"\t3\n",Encoding.UTF8);
    if(mode=="secondType")File.WriteAllText("optical-types.tsv","mobj_0058\t"+Lang+"\t"+Solver+"\t3\n"+valid,Encoding.UTF8);
    if(mode=="shortName" || mode=="positiveLabel")File.WriteAllText("optical-types.tsv",valid,Encoding.UTF8);
    if(mode=="positiveLabel"){
       for(int i=1;i<=2;i++){
          var occupied=new ModelingObjectPropertyTable{DescriptorType="other",LanguageName=Lang,SolverName=Solver};
          occupied.PropertyTable.DescriptorNeutralName="Unrelated";
          part.Register(occupied,"Other"+i,i);
       }
    }
    prototype=Prototype();
    if(mode=="cloneTemplate" || mode=="templateLanguage")part.Register(prototype,"Preset",12);
    if(mode=="attachedTriple"){prototype.Label=18;prototype.Name="Attached";}
    for(int side=1;side<=2;side++){
       var t=Layer(side);t.keys.Remove(Alpha);t.keys.Remove(Eps);
       if(mode=="shadow"||mode=="dormant"){
          t.Link(Slot,mode=="dormant"?"":"generic_slot",null);
          t.Link(Top,Advanced,null);
       }else t.Link(Top,"slot_957",mode=="attachedTriple"?prototype:null);
       t.Link(Bottom,"slot_958",TypedCard(Advanced));
       bottomTags[side]=t.slots[Bottom].Tag;
    }
 }
''')
section(' static void Verify(bool reopened){',' // CHECK_BODY',r'''
 static void Verify(bool reopened){
    Need(Layer(0).mat.Material!=null && !Layer(0).data.ContainsKey(Alpha) &&
         !Layer(0).data.ContainsKey(Eps) && Layer(0).slots.Count==0,"core optics written");
    Need(prototype.PropertyTable.GetDoublePropertyValue(Alpha)==0.91 &&
         prototype.PropertyTable.GetDoublePropertyValue(Eps)==0.92,"prototype modified");
    for(int side=1;side<=2;side++){
       var t=Layer(side);var card=t.slots[Top];var back=t.slots[Bottom];
       Need(t.mat.Material!=null && t.GetDoublePropertyValue("Thickness")==(side==1?0.4:0.6),"thermal or section lost");
       Need(back!=null && (reopened||back.Tag==bottomTags[side]) &&
            back.PropertyTable.GetDoublePropertyValue(Alpha)==0.91 && back.PropertyTable.GetDoublePropertyValue(Eps)==0.92,"inward changes");
       if(t.slots.ContainsKey(Slot))Need(t.slots[Slot]==null,"shadow slot modified");
       if(mode=="unrecoverable"){Need(card==null,"fabricated card");continue;}
       Need(card!=null && card.Tag!=prototype.Tag && Layer(3-side).slots[Top]!=null &&
            card.Tag!=Layer(3-side).slots[Top].Tag,"missing or shared optical card");
       Need(card.Name=="Aluminium" && card.PropertyTable.DescriptorNeutralName==Advanced,"wrong optical name or type");
       Need(card.PropertyTable.GetDoublePropertyValue(Alpha)==(side==1?0.2:0.4) &&
            card.PropertyTable.GetDoublePropertyValue(Eps)==(side==1?0.8:0.7),"incorrect optical scalars");
    }
 }
''')
shim = shim[:shim.index(' phase="Properties";', shim.index(' static void Main('))] + r'''
 phase="Properties";Setup();
 Coating(false);Verify(false);
 Reopen();Verify(true);
 Coating(true);Verify(true);
 bool absent=mode=="unrecoverable";
 string mask=absent?"0,3,3":"0,0,0";
 Need(File.ReadAllText("optics-set.txt")==mask && File.ReadAllText("optics-read.txt")==mask,"incorrect mask");
 Need(File.ReadAllText("coatcheck.result").StartsWith(absent?"PARTIAL|":"PASS|"),"incorrect status");
 var diags=File.ReadAllLines("optical-diagnostics.tsv");
 Need(diags.Length==4,"missing layer diagnostics");
 var core=diags[1].Split('\t');
 Need(core.Length==6 && core[0]=="CORE" && core[3]=="0" && core[4]=="NOT_EXPOSED","unexpected core diagnosis");
 for(int i=2;i<=3;i++){
    var row=diags[i].Split('\t');
    Need(row.Length==6 && row[3]==(absent?"3":"0") && (absent?row[4]!=""&&row[4]!="OK":row[4]=="OK"),"incorrect detail");
 }
 Console.WriteLine("PASS card recovery "+mode);
 }
}
'''
swap('// CHECK_BODY', journal)
shim += '\nnamespace PanelCore {\n' + geometry[geometry.index('public struct P'):geometry.index('public class Frame')] + '\n}\n'
shim += nx[nx.index('// NX compiles this journal'):]
available = ['cloneTemplate','templateLanguage','attachedTriple','sameType','secondType',
             'shortName','positiveLabel','unrecoverable','dormant','shadow']
modes = sys.argv[1:] or available
if set(modes) - set(available):
    sys.exit('Unknown card recovery fixture')
failed = []
with tempfile.TemporaryDirectory() as directory:
    src = Path(directory) / 'CardRecovery.cs'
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
