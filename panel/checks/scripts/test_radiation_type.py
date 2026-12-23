"""NX 2007 collector Radiation Type must be the literal integer 1.

The simulated collector and mesh expose independent property tables. No menu
choices, Top/Bottom links or string values reveal the integer mapping.
COAT_SOURCE can point to the unmodified journal extracted from the release.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

source = Path(__file__).with_name('test_collector_top.py')
setup = source.read_text(encoding='utf-8').split("\nshim += r'''", 1)[0]
exec(compile(setup, str(source), 'exec'))

section(' public static string EditorKey{',' public static int nameWrites',r'''
 public static bool BuilderOnly{get{return mode=="builder"||mode=="lostBuilder"||Grouped;}}
 public static bool HasBuilder{get{return BuilderOnly||mode=="dual";}}
 public static int resets;
 public static string EditorKey{
    get{return mode=="descriptor"?"field 017":mode=="lower"?"radiation type":
       mode=="prefix"?Group+" - Radiation Type":"Radiation Type";}
 }
 public static int invalidWrites;
''')
# A typed setter which has no effect must not be accepted as confirmation.
swap('       owner.StoredName=pending;', r"""
       if(Harness.mode=="reset" && owner.ElementPropertyTable.shell){
           owner.ElementPropertyTable.selection=3;
           Harness.resets++;
       }
       owner.StoredName=pending;
""")
swap('public int GetIntegerPropertyValue(string k){return control;}', r'''
 public int selection=3;
 public bool shell;
 public int GetIntegerPropertyValue(string k){
    if(k!=Harness.EditorKey)return control;
    if(!keys.Contains(k))throw new ArgumentException(k);
    var t=(PropertyTable)this;
    return t.editor?int.Parse(t.pendingSide):selection;
 }
''')
swap(' SetIntegerPropertyValue(string k,int v){', r'''
 SetIntegerPropertyValue(string k,int v){
    if(k==Harness.EditorKey){
       var t=(PropertyTable)this;
       if(Harness.reading)Harness.readWrites++;
       if(!keys.Contains(k)||!(shell||t.editor)||v!=1){
          Harness.invalidWrites++;throw new Exception("unsafe Radiation Type write");
       }
       Harness.sideWrites++;
       if(Harness.mode=="ignored")return;
       if(t.editor)t.pendingSide=v.ToString();else selection=v;
       return;
    }
''')
for fn in ('GetPropertyType','GetBasePropertyType'):
    swap(fn+'(string k){',fn+'(string k){if(k==Harness.EditorKey)return "Integer";')
swap('GetPropertyDescriptorName(string k){',
     'GetPropertyDescriptorName(string k){if(k==Harness.EditorKey)return "Radiation Type";')
swap('GetExtMenuPropertyValue(string key){',
     'GetExtMenuPropertyValue(string key){if(key==Harness.EditorKey)throw new ArgumentException(key);')
swap('GetStringArrayPropertyValueChoices(string key){',
     'GetStringArrayPropertyValueChoices(string key){if(key==Harness.EditorKey)return new string[0];')
swap('static PropertyTable Layer(int side){return MeshManager.items[side].Mesh.ElementPropertyTable;}',
     'static PropertyTable Layer(int side){return Collector(side).ElementPropertyTable;}')
section(' static void Setup(){',' static readonly string[] scalars=',r'''
 static void Setup(){
    Layer(0).keys.Add("Enable Radiation");
    Layer(0).SetBooleanPropertyValue("Enable Radiation",true);
    for(int i=0;i<=2;i++){
       Collector(i).StoredName="original_"+i;
       var t=Layer(i);
       // Mesh-only lookalike must be left alone even if its value is 3.
       var mesh=new PropertyTable();
       mesh.keys.Add(EditorKey);MeshManager.items[i].Mesh.ElementPropertyTable=mesh;
       t.shell=i!=0;
       t.selection=i!=0 && mode=="already"?1:3;
       if(i==0 || !BuilderOnly)t.keys.Add(EditorKey);
       if(i!=0 && HasBuilder)Collector(i).CommittedSide="3";
    }
 }
''')
swap('          else w.Write(Layer(i).GetStringPropertyValue("Radiation"));',
     '          w.Write(Layer(i).selection);')
swap('if(i!=0)w.Write(Collector(i).CommittedSide);',
     'if(i!=0 && HasBuilder)w.Write(Collector(i).CommittedSide);')
swap('          else t.SetStringPropertyValue("Radiation",r.ReadString());',
     '          t.selection=r.ReadInt32();')
swap('if(i!=0)Collector(i).CommittedSide=r.ReadString();',
     'if(i!=0 && HasBuilder)Collector(i).CommittedSide=r.ReadString();')
section(' Need(t.GetStringPropertyValue("Radiation")=="Top"', ' // CHECK_BODY', r'''
       if(HasBuilder)Need(int.Parse(Collector(i).CommittedSide)==1,"Radiation Type not 1 on builder "+i);
       if(!BuilderOnly)Need(t.selection==1,"Radiation Type not 1 on shell "+i);
       Need(t.GetDoublePropertyValue(Alpha)==a[6] && t.GetDoublePropertyValue(Eps)==a[7],
            "optical coefficients changed");
    }
    Need(Layer(0).selection==3 && invalidWrites==0,"core or unsupported selection modified");
    for(int i=0;i<=2;i++)Need(MeshManager.items[i].Mesh.ElementPropertyTable.selection==3,
        "mesh override modified");
 }
''')
shim += r'''
 phase="Properties";Setup();
 Exception failure=null;
 try{Coating(false);}catch(Exception ex){failure=ex;}
 Need(invalidWrites==0,"invalid Radiation Type writes");
 if(mode=="ignored"){
   Need(failure!=null && sideWrites>0 && !File.Exists("optics.bin"),"ignored selector accepted");
   Console.WriteLine("PASS Radiation Type "+mode);return;
 }
 if(failure!=null)throw failure;
 Verify(false);Reopen();Verify(true);
 if(mode=="reset")Need(resets==2,"collector commit did not reset both selectors");
 if(mode.StartsWith("lost")){
    if(BuilderOnly)Collector(2).CommittedSide="3";else Layer(2).selection=3;
 }
 reading=true;
 try{Coating(true);}catch(Exception ex){failure=ex;}
 Need(invalidWrites==0 && readWrites==0 && blocked==0,"reopen wrote a value or used unsafe OM API");
 if(mode.StartsWith("lost")){
    Need(failure!=null && !File.Exists("coatcheck.result"),"corrupt Radiation Type accepted");
 }else{
    if(failure!=null)throw failure;
    Verify(true);
    Need(File.ReadAllText("coatcheck.result")=="PASS|1|1|1|3","unexpected partial result");
    var proof=File.ReadAllLines("shell-radiation.tsv");
    if(mode=="dual")Need(proof.All(row=>row.Contains("Builder/"+EditorKey+"=1")),"missing builder proof");
    string path=(BuilderOnly?"Builder/":"Collector/")+(Grouped?Group+"/":"")+EditorKey+"=1";
    Need(proof.Length==2 && proof.Any(line=>line.StartsWith("UPPER\tTOP\t") && line.Contains(path)) &&
        proof.Any(line=>line.StartsWith("LOWER\tTOP\t") && line.Contains(path)),"missing integer selector proof");
 }
 Console.WriteLine("PASS Radiation Type "+mode);
 }
}
'''
swap('// CHECK_BODY', journal)
shim += '\nnamespace PanelCore {\n' + geometry[geometry.index('public struct P'):geometry.index('public class Frame')] + '\n}\n'
shim += nx[nx.index('// NX compiles this journal'):]
available = ['collector','standard','lower','prefix','descriptor','already','builder','grouped',
             'ignored','lostCollector','lostBuilder','reset','dual']
modes = sys.argv[1:] or available
if set(modes) - set(available):
    sys.exit('Unknown Radiation Type fixture')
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
