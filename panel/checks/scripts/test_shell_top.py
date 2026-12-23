"""Verify TOP-only radiation on the two outward-facing shells.

Reuse the mock NX mesh and binary optical card round trip in test_shell_optics.
Only the test double changes; COAT_SOURCE may supply a released journal.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

source = Path(__file__).with_name("test_shell_optics.py")
setup = source.read_text(encoding="utf-8").split("swap('// CHECK_BODY', journal)", 1)[0]
exec(compile(setup, str(source), "exec"))


def section(start, end, text):
    global shim
    i = shim.index(start)
    j = shim.index(end, i)
    shim = shim[:i] + text + shim[j:]


# Keep both card descriptors visible even in Top-only mode. The Radiation
# selector is authoritative; a visible Bottom slot must never be written.
section(' string radiation="None";', ' public Dictionary<string,NamedPropertyTable> slots=', r'''
 public static bool reading;
 public static int writes,readWrites,bottomWrites;
 public static string Kind{
    get{
       if(Harness.mode.StartsWith("array"))return "StringArray";
       if(Harness.mode.StartsWith("integer"))return "Integer";
       if(Harness.mode.StartsWith("boolean"))return "Boolean";
       return "String";
    }
 }
 public string[] selected;
 public bool front,rear;
 public int side;
 public void Update(string[] next){
    if(reading){readWrites++;throw new Exception("write during verification");}
    writes++;
    if(side==2 && Harness.mode.EndsWith("Ignored"))return;
    selected=next;
 }
 public void Switch(string k,bool value){
    if(reading){readWrites++;throw new Exception("switch during verification");}
    writes++;
    if(side==2 && Harness.mode.EndsWith("Ignored"))return;
    if(k=="Top Radiation")front=value;
    else if(k=="Bottom Radiation")rear=value;
    else throw new ArgumentException(k);
 }
 public string[] GetStringArrayPropertyValueChoices(string k){
    if(k!="Radiation")throw new ArgumentException(k);
    return new[]{"None","Both","Bottom","Top","Top and Bottom"};
 }
 public string GetStringPropertyValue(string k){
    if(k!="Radiation"||Kind!="String")throw new ArgumentException(k);
    return selected[0];
 }
 public void SetStringPropertyValue(string k,string value){
    if(Kind!="String"||Array.IndexOf(GetStringArrayPropertyValueChoices(k),value)<0)throw new ArgumentException(value);
    Update(new[]{value});
 }
 public string[] GetStringArrayPropertyValue(string k){
    if(k!="Radiation"||Kind!="StringArray")throw new ArgumentException(k);
    return (string[])selected.Clone();
 }
 public void SetStringArrayPropertyValue(string k,string[] values){
    if(Kind!="StringArray" || values.Any(v=>Array.IndexOf(GetStringArrayPropertyValueChoices(k),v)<0))
       throw new ArgumentException(k);
    Update((string[])values.Clone());
 }
''')
old = 'k=="Enable Radiation"?"Boolean":k=="Radiation"?((Harness.mode=="unknownRad"||Harness.mode=="radIndex")?"Integer":"String"):'
assert shim.count(old)==2
shim = shim.replace(old, '(k=="Top Radiation"||k=="Bottom Radiation")?"Boolean":k=="Radiation"?PropertyTable.Kind:')
swap('GetIntegerPropertyValue(string k){return control;', r'''
 GetIntegerPropertyValue(string k){
    if(k=="Radiation"){
       var t=(PropertyTable)this;
       return Array.IndexOf(t.GetStringArrayPropertyValueChoices(k),t.selected[0]);
    }
    return control;
''')
section(' SetIntegerPropertyValue(string k,int v){', 'if(v==1 && !keys.Contains("xyZ 701"))', r'''
 SetIntegerPropertyValue(string k,int v){
    if(k=="Radiation"){
       var t=(PropertyTable)this;
       t.Update(new[]{t.GetStringArrayPropertyValueChoices(k)[v]});return;
    }
    control=v;
''')
swap('GetBooleanPropertyValue(string k){return gate;', r'''
 GetBooleanPropertyValue(string k){
    if(k=="Top Radiation")return ((PropertyTable)this).front;
    if(k=="Bottom Radiation")return ((PropertyTable)this).rear;
    return gate;
''')
section(' SetBooleanPropertyValue(string k,bool v){', 'if(v && !keys.Contains("specific heat - activation switch"))', r'''
 SetBooleanPropertyValue(string k,bool v){
    if(k=="Top Radiation"||k=="Bottom Radiation"){((PropertyTable)this).Switch(k,v);return;}
    gate=v;
''')
swap('    if(!slots.ContainsKey(k))throw new Exception("unknown slot "+k);', r'''
    if(k=="Bottom Optical Property"){bottomWrites++;throw new Exception("inner link edited");}
    if(!slots.ContainsKey(k))throw new Exception("unknown slot "+k);
''')
swap('    if(Harness.mode=="dropValue" && k=="IR Emissivity" && v==0.7){', r'''
    if(this is PropertyTable && ((PropertyTable)this).side==-1){
       PropertyTable.bottomWrites++;
       throw new Exception("inner coefficient edited");
    }
    if(Harness.mode=="dropValue" && k=="IR Emissivity" && v==0.7){
''')
section(' static void Setup(){', ' static readonly string[] scalars=', r'''
 static void Setup(){
    for(int i=1;i<=2;i++){
       var t=Layer(i);t.side=i;
       t.keys.Remove(Alpha);t.keys.Remove(Eps);
       bool single=mode=="alreadyTop";
       if(PropertyTable.Kind=="Boolean"){
          t.keys.AddRange(new[]{"Top Radiation","Bottom Radiation"});
          t.front=mode!="booleanBottom";t.rear=true;
       }else t.keys.Add("Radiation");
       t.selected=PropertyTable.Kind=="StringArray"?new[]{"Top","Bottom"}:
          new[]{single?"Top":mode=="topAndBottom"?"Top and Bottom":mode=="bottom"?"Bottom":"Both"};
       var back=Card();
       t.Link(Top,Desc,Card());
       t.Link(Bottom,Desc,back);
       bottomTags[i]=back.Tag;
       back.PropertyTable.side=-1;
    }
 }
''')
swap('          WriteScalars(w,t);w.Write(t.slots.Count);', r'''
          w.Write(t.front);w.Write(t.rear);w.Write(t.selected.Length);
          foreach(string item in t.selected)w.Write(item);
          WriteScalars(w,t);w.Write(t.slots.Count);
''')
swap('          ReadScalars(r,t);', r'''
          t.front=r.ReadBoolean();t.rear=r.ReadBoolean();
          t.selected=new string[r.ReadInt32()];
          for(int j=0;j<t.selected.Length;j++)t.selected[j]=r.ReadString();
          ReadScalars(r,t);
''')
swap('             t.Link(k,desc,item);', r'''
             t.Link(k,desc,item);
             if(k==Bottom)item.PropertyTable.side=-1;
''')
section(' static void Verify(bool reopened){', ' // CHECK_BODY', r'''
 static void CheckBack(bool reopened){
    Need(PropertyTable.bottomWrites==0,"inner surface edited");
    for(int side=1;side<=2;side++){
       var item=Layer(side).slots[Bottom];
       Need(reopened||item.Tag==bottomTags[side],"inner card replaced");
       Need(item.PropertyTable.GetDoublePropertyValue(Alpha)==0.91 &&
            item.PropertyTable.GetDoublePropertyValue(Eps)==0.92,"inner coefficients changed");
    }
 }
 static void Verify(bool reopened){
    CheckBack(reopened);
    for(int side=1;side<=2;side++){
       var t=Layer(side);
       var points=MeshManager.items[side].GetNodes().Select(n=>n.Coordinates).ToArray();
       var normal=(points[2]-points[0]).Cross(points[3]-points[1]);
       Need(normal.x*(side==1?1:-1)>0,"fixture shell normal");
       bool top=PropertyTable.Kind=="Boolean"?t.front&&!t.rear:
          t.selected.Length==1 && t.selected[0]=="Top";
       Need(top,"wrong selection on "+side);
       Need(t.mat.Material!=null && t.GetDoublePropertyValue("Thickness")== (side==1?0.4:0.6),"shell section");
       var outer=t.slots[Top].PropertyTable;
       Need(outer.GetDoublePropertyValue(Alpha)==(side==1?0.2:0.4) &&
            outer.GetDoublePropertyValue(Eps)==(side==1?0.8:0.7),"outer coefficients changed");
    }
 }
''')
shim = shim[:shim.index(' phase="Properties";', shim.index(' static void Main('))] + r'''
 phase="Properties";Setup();
 bool ignored=mode.EndsWith("Ignored"),lost=mode.EndsWith("Lost");
 Exception error=null;
 try{Coating(false);}catch(Exception ex){error=ex;}
 CheckBack(false);
 if(ignored){
    Need(PropertyTable.writes>0,"selector not targeted");
    Need(error!=null||File.ReadAllText("optics-set.txt")!="0,0,0","ignored write accepted");
 }else{
    if(error!=null)throw error;
    Verify(false);
    Reopen();
    Verify(true);
    if(lost){
       var lower=Layer(2);
       lower.rear=true;
       lower.selected=PropertyTable.Kind=="StringArray"?new[]{"Top","Bottom"}:new[]{"Both"};
    }
    PropertyTable.reading=true;
    try{Coating(true);}catch(Exception ex){error=ex;}
    Need(PropertyTable.readWrites==0,"unexpected readback repair");
    CheckBack(true);
    if(lost){
       Need(error!=null||File.ReadAllText("coatcheck.result").StartsWith("PARTIAL|"),"lost Top-only mode accepted");
    }else{
       if(error!=null)throw error;
       Verify(true);
       Need(File.ReadAllText("coatcheck.result")=="PASS|1|1|1|3","unexpected partial verification");
       var proof=File.ReadAllLines("shell-radiation.tsv");
       string selector=PropertyTable.Kind=="Boolean"?"/Top Radiation":"/Radiation";
       Need(proof.Length==2 && proof.Any(line=>line.StartsWith("UPPER\tTOP\t") && line.Contains(selector)) &&
            proof.Any(line=>line.StartsWith("LOWER\tTOP\t") && line.Contains(selector)),"missing TOP selector proof");
       var rows=File.ReadAllLines("shell-optics-readback.tsv");
       Need(rows.Length==3 && rows[1].Contains("\tTOP\t0.2\t0.8\t0\t") &&
            rows[2].Contains("\tTOP\t0.4\t0.7\t0\t"),"wrong exported values");
    }
 }
 Console.WriteLine("PASS shell top "+mode);
 }
}
'''
swap('// CHECK_BODY', journal)
shim += '\nnamespace PanelCore {\n' + geometry[geometry.index('public struct P'):geometry.index('public class Frame')] + '\n}\n'
shim += nx[nx.index('// NX compiles this journal'):]
available = ['both', 'topAndBottom', 'bottom', 'alreadyTop', 'arrayBoth', 'integerBoth',
             'booleanBoth', 'booleanBottom', 'stringIgnored', 'arrayIgnored', 'booleanIgnored',
             'stringLost', 'arrayLost', 'integerLost', 'booleanLost']
modes = sys.argv[1:] or available
if set(modes) - set(available):
    sys.exit('Unknown shell TOP fixture')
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
