"""Synthetic NX tables with hidden or nonstandard radiation controls.

Use the same production journal and binary slot round trip as test_shell_optics.
The in-memory doubles do not test the Siemens runtime or the native FEM format.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

# Reuse only fixture construction. The production journal is inserted unchanged
# after these test-double modifications, never searched or patched itself.
source = Path(__file__).with_name("test_shell_optics.py")
setup = source.read_text(encoding="utf-8").split("swap('// CHECK_BODY', journal)", 1)[0]
exec(compile(setup, str(source), 'exec'))


def section(start, end, text):
    global shim
    i = shim.index(start)
    j = shim.index(end, i)
    shim = shim[:i] + text + shim[j:]


section(' string radiation="None";', ' public Dictionary<string,NamedPropertyTable> slots=', r'''
 public string controlKind="";
 public int topValue;
 public const string TopName="Top Radiation Property",BottomName="Bottom Radiation Property";
 string[] selection={"None"};
 public string[] GetStringArrayPropertyValueChoices(string key){
    if(controlKind!="StringArray" || key!="Radiation")throw new NXException();
    return new[]{"Bottom","None","Top and Bottom","Top"};
 }
 public string[] GetStringArrayPropertyValue(string key){
    if(controlKind!="StringArray" || key!="Radiation")throw new NXException();
    return (string[])selection.Clone();
 }
 public void SetStringArrayPropertyValue(string key,string[] value){
    if(value==null || value.Length!=1 || Array.IndexOf(GetStringArrayPropertyValueChoices(key),value[0])<0)throw new NXException();
    selection=(string[])value.Clone();
    if(value[0]=="Top" && !slots.ContainsKey("Top Optical Property"))
       Link("Top Optical Property",Harness.Advanced,null);
 }
 public void SelectInteger(int value){
    if(controlKind!="Integer" || value<0 || value>3)throw new NXException();
    if(value==GetIntegerPropertyValue("Radiation"))return;
    string front=Harness.mode=="plainSlot"?"Top":TopName;
    string rear=Harness.mode=="plainSlot"?"Bottom":BottomName;
    string descriptor=Harness.mode=="plainSlot"?"carrier_7201":Harness.Advanced;
    foreach(string name in new[]{front,rear}){
       keys.Remove(name);descriptors.Remove(name);slots.Remove(name);
    }
    if(topValue==0 || value==0)return;
    if(value!=1)Link(front,descriptor,null);
    if(value!=topValue)Link(rear,descriptor,null);
 }
 public void GetReferencePropertyValueArray(string k,out Obj[] values){
    if(!slots.ContainsKey(k)||controlKind!="ReferenceArray")throw new NXException();
    values=slots[k]==null?new Obj[0]:new Obj[]{slots[k]};
 }
 public void SetReferencePropertyValueArray(string k,Obj[] values){
    if(controlKind!="ReferenceArray"||values.Length!=1)throw new NXException();
    Assign(k,(NamedPropertyTable)values[0]);
 }
 public void SetReferencePropertyValue(string k,Obj value){
    if(controlKind!="Reference")throw new NXException();
    Assign(k,(NamedPropertyTable)value);
 }
 void Assign(string k,NamedPropertyTable value){
    if(!slots.ContainsKey(k) || k==BottomName || k=="Bottom" ||
       (controlKind=="Integer" && GetIntegerPropertyValue("Radiation")!=topValue) ||
       (controlKind=="StringArray" && selection[0]!="Top"))
       throw new Exception("inactive or inward card write");
    slots[k]=value;
 }
''')

swap('public object GetReferencePropertyValue(string key){return nested;}',
     'public Obj GetReferencePropertyValue(string key){if(controlKind!="Reference")throw new NXException();return slots[key];}')
swap('GetNamedPropertyTablePropertyValue(string k){return slots[k];}',
     'GetNamedPropertyTablePropertyValue(string k){if(controlKind.StartsWith("Reference"))throw new NXException();return slots[k];}')
section(' SetNamedPropertyTablePropertyValue(string k,NamedPropertyTable n){', '\n }\n class MeshCollector:', '''
 SetNamedPropertyTablePropertyValue(string k,NamedPropertyTable n){
    if(controlKind.StartsWith("Reference"))throw new NXException();
    Assign(k,n);
 }''')
swap('Harness.mode=="catalog"?new[]{Harness.TypedCard(Harness.Advanced)}',
     '(Harness.mode=="blankRef"||Harness.mode=="plainSlot")?new[]{Harness.TypedCard(Harness.Advanced)}')
swap(control_type + 'slots.ContainsKey(k)?"NamedPropertyTable":',
     '''(k=="Radiation"||k=="Enable Radiation"||IsWrapped(k))?GetBasePropertyType(k):
        slots.ContainsKey(k)?(controlKind.StartsWith("Reference")?controlKind:"NamedPropertyTable"):''')
swap('public string GetBasePropertyType(string k){return ' + control_type, '''
 public bool IsWrapped(string k){return (Harness.mode.StartsWith("field") || Harness.mode=="allHidden") &&
    DescriptorNeutralName==Harness.Advanced && (k=="IR Emissivity"||k=="Solar Absorptivity");}
 public string GetBasePropertyType(string k){return k=="Enable Radiation"?"Boolean":k=="Radiation"?
    ((PropertyTable)this).controlKind:IsWrapped(k)?(Harness.mode=="fieldExpr"?"FieldExpression":"FieldWrapper"):''')
section(' SetIntegerPropertyValue(string k,int v){', 'if(v==1 && !keys.Contains("xyZ 701"))', '''
 SetIntegerPropertyValue(string k,int v){
    if(k=="Radiation")((PropertyTable)this).SelectInteger(v);
    control=v;
    if(k=="Radiation")return;
    ''')
section('    if(k=="Enable Radiation"){','if(v && !keys.Contains("specific heat - activation switch"))','''
    if(k=="Enable Radiation"){
       if(v && !keys.Contains("Optical Property"))((PropertyTable)this).Link("Optical Property",Harness.Advanced,null);
       return;
    }
    ''')
swap('if(Harness.mode=="dropValue" && k=="IR Emissivity" && v==0.7){', '''
    if(IsWrapped(k) && Harness.applying)throw new Exception("expected typed field setter");
    if(Harness.mode=="dropValue" && k=="IR Emissivity" && v==0.7){''')
swap('if(Harness.mode=="realUnits")throw new Exception("wrong expression replaced");data[k]=x;',
     '''if(IsWrapped(k) && x.Units!=null)throw new Exception("optical value has units");
        data[k]=x;''')
# FieldExpression and native FieldWrapper cards do not expose scalar wrappers.
swap('class BasePropertyTable:Obj{', '''
class Field{}
class FieldExpression:Field{
 public string text;
 public string GetFieldExpressionString(){return text;}
}
class FieldWrapper{
 public Field field;
 public Field GetField(){return field;}
}
class BasePropertyTable:Obj{
 public bool NativeField(string k){
    return IsWrapped(k) && (Harness.mode=="fieldNative" || Harness.mode=="fieldExpr");
 }
 FieldExpression ReadField(string k,string mode){
    if(Harness.mode!=mode || !NativeField(k))throw new NXException();
    return new FieldExpression{text=data[k].RightHandSide};
 }
 void WriteField(string k,string mode,FieldExpression expr){
    if(Harness.mode!=mode || !NativeField(k))throw new NXException();
    if(!Harness.applying)throw new Exception("field write during readback");
    data[k]=new Expression{RightHandSide=expr.GetFieldExpressionString()};
 }
 public FieldWrapper GetFieldWrapperPropertyValue(string k){
    return new FieldWrapper{field=ReadField(k,"fieldNative")};
 }
 public void SetFieldWrapperPropertyValue(string k,FieldWrapper wrapper){
    WriteField(k,"fieldNative",(FieldExpression)wrapper.GetField());
 }
 public FieldExpression GetBaseScalarFieldPropertyValue(string k){return ReadField(k,"fieldExpr");}
 public void SetBaseScalarFieldPropertyValue(string k,FieldExpression value){WriteField(k,"fieldExpr",value);}
''')
swap(' class PropertyTable:BasePropertyTable{', '''
 class PropertyTable:BasePropertyTable{
 public FieldExpression GetScalarFieldPropertyValue(string k){return GetBaseScalarFieldPropertyValue(k);}
 public void SetScalarFieldPropertyValue(string k,FieldExpression expr){SetBaseScalarFieldPropertyValue(k,expr);}
''')
swap(' class FemPart{','''
 class FemPart{
 public FieldExpression CreateFieldExpression(string text,Unit u){
    if(u!=null)throw new Exception("optical field must be dimensionless");
    return new FieldExpression{text=text};
 }
 public FieldWrapper CreateFieldWrapper(Field f){return new FieldWrapper{field=f};}
''')
swap('GetScalarFieldWrapperPropertyValue(string k){return data[k];}',
     'GetScalarFieldWrapperPropertyValue(string k){if(NativeField(k))throw new NXException();return data[k];}')
swap('SetScalarFieldWrapperPropertyValue(string k,Expression x){',
     'SetScalarFieldWrapperPropertyValue(string k,Expression x){if(NativeField(k))throw new NXException();')
section(' static void Setup(){',' static readonly string[] scalars=',r'''
 public static bool applying;
 static void Setup(){
    for(int side=0;side<3;side++){
       var t=Layer(side);
       if(side==0 && mode!="coreEnabled" && mode!="allHidden")continue;
       if(side!=0 && mode=="coreEnabled")continue;
       if(mode!="enumOpaque"){t.keys.Remove(Alpha);t.keys.Remove(Eps);}
       if(side==0){
          t.keys.Add("Enable Radiation");
          // An initially checked control exposes a dormant, empty card slot.
          if(mode=="coreEnabled")t.SetBooleanPropertyValue("Enable Radiation",true);
          continue;
       }
       if(mode=="stringArray" || (mode=="allHidden" && side==1)){
          t.controlKind="StringArray";t.keys.Add("Radiation");
       }else if(mode.StartsWith("enum") || mode=="allHidden" || mode=="plainSlot"){
          t.controlKind="Integer";t.keys.Add("Radiation");
          t.topValue=mode=="enumOpaque"?0:mode=="enumTwo"?2:3;
          if(mode=="enumOpaque")t.SetIntegerPropertyValue("Radiation",2);
       }else if(mode=="refArray"){
          t.controlKind="ReferenceArray";t.Link(Top,Advanced,null);
       }else if(mode=="blankRef"){
          t.controlKind="Reference";t.Link("TOP Thermo-Optical Properties","",null);
       }else t.Link(Top,Advanced,null);
    }
 }
''')
# Serialize the checkbox too. Its value must survive a fresh read without
# any attempt by the verification run to reactivate radiation.
swap('          WriteScalars(w,t);w.Write(t.slots.Count);',
     '          if(i==0 && t.keys.Contains("Enable Radiation"))w.Write(t.GetBooleanPropertyValue("Enable Radiation"));\n          WriteScalars(w,t);w.Write(t.slots.Count);')
swap('          ReadScalars(r,t);',
     '          if(i==0 && t.keys.Contains("Enable Radiation"))t.SetBooleanPropertyValue("Enable Radiation",r.ReadBoolean());\n          ReadScalars(r,t);')
assert shim.count("for(int i=1;i<=2;i++){")==3
shim=shim.replace('for(int i=1;i<=2;i++){','for(int i=0;i<=2;i++){',2)
section(' static void Verify(bool reopened){',' // CHECK_BODY',r'''
 static void Verify(){
    int previous=-1;
    for(int i=0;i<=2;i++){
       var t=Layer(i);
       Need(t.mat.Material!=null,"thermal link lost");
       if(i==0){
          if(mode=="coreEnabled" || mode=="allHidden")
             Need(!t.GetBooleanPropertyValue("Enable Radiation"),"3D Radiation still enabled");
          Need(!t.data.ContainsKey(Alpha) && !t.data.ContainsKey(Eps),"3D optical scalars written");
          if(mode=="coreEnabled")Need(t.slots.Count==1 && t.slots[Slot]==null,"inactive 3D slot changed");
          else Need(t.slots.Count==0,"3D optical link activated");
          continue;
       }
       Need(t.GetDoublePropertyValue("Thickness")==(i==1?0.4:0.6),"wrong thickness");
       bool direct=mode=="coreEnabled";
       if(mode=="enumOpaque"){
          Need(t.GetIntegerPropertyValue("Radiation")==2,"unidentified menu not restored");
          Need(!t.data.ContainsKey(Alpha) && !t.data.ContainsKey(Eps),"disabled fields overwritten");
          continue;
       }
       var dest=t;
       if(!direct){
          if(t.controlKind=="StringArray")Need(t.GetStringArrayPropertyValue("Radiation")[0]=="Top","wrong side");
          if(t.controlKind=="Integer")Need(t.GetIntegerPropertyValue("Radiation")==t.topValue,"wrong enum option");
          Need(t.slots.Count==1 && !t.slots.ContainsKey("Bottom") && !t.slots.ContainsKey(PropertyTable.BottomName),"missing Top or unexpected Bottom");
          foreach(var kv in t.slots){
             Need(kv.Value!=null && previous!=kv.Value.Tag,"missing or shared card");
             previous=kv.Value.Tag;
             dest=kv.Value.PropertyTable;
             Need(dest.DescriptorNeutralName==Advanced,"wrong card type");
          }
       }
       Need(dest.GetDoublePropertyValue(Alpha)==new[]{0.3,0.2,0.4}[i],"wrong solar value");
       Need(dest.GetDoublePropertyValue(Eps)==new[]{0.5,0.8,0.7}[i],"wrong IR value");
    }
 }
''')
shim=shim[:shim.index(' phase="Properties";',shim.index(' static void Main('))]+r'''
 phase="Properties";
 Setup();applying=true;
 Coating(false);
 applying=false;Verify();
 Reopen();Verify();
 Coating(true);Verify();
 string mask=mode=="enumOpaque"?"0,3,3":"0,0,0";
 Need(File.ReadAllText("optics-set.txt")==mask && File.ReadAllText("optics-read.txt")==mask,"wrong masks");
 Need(File.ReadAllText("coatcheck.result").StartsWith(mode=="enumOpaque"?"PARTIAL|":"PASS|"),"wrong overall status");
 var diagnostics=File.ReadAllLines("optical-diagnostics.tsv");
 Need(diagnostics.Length==4,"missing layer diagnostics");
 for(int i=1;i<=3;i++){
    var row=diagnostics[i].Split('\t');
    string core=(mode=="coreEnabled" || mode=="allHidden")?"OFF":"NOT_EXPOSED";
    Need(row.Length==6 && row[0]==new[]{"CORE","UPPER","LOWER"}[i-1] &&
         row[3]==(mode=="enumOpaque" && i>1?"3":"0") &&
         row[4]==(i==1?core:mode=="enumOpaque"?"CONTROL":"OK"),"bad optical diagnostic");
 }
 Console.WriteLine("PASS hidden optics "+mode);
 }
}
'''
swap('// CHECK_BODY', journal)
shim += '\nnamespace PanelCore {\n' + geometry[geometry.index('public struct P'):geometry.index('public class Frame')] + '\n}\n'
shim += nx[nx.index('// NX compiles this journal'):]
available = ['stringArray','enumTwo','enumThree','enumOpaque','fieldWrapper','refArray','blankRef','coreEnabled','allHidden',
             'plainSlot','fieldNative','fieldExpr']
modes = sys.argv[1:] or available
if set(modes) - set(available):
    sys.exit('Unknown hidden optics fixture')
failed = []
with tempfile.TemporaryDirectory() as directory:
    src = Path(directory) / 'Hidden.cs'
    src.write_text(shim, encoding='utf-8')
    exe = str(src.with_suffix('.exe'))
    subprocess.run(['mcs', '-define:PANEL_LAYERS', '-out:' + exe, str(src)], check=True)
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
