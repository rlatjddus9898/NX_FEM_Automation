"""Round-trip actual collector editor state independently of mesh optical data.

The builder is disposable. Only Commit publishes its CollectorName and Radiation
selection. A Top optical card or a mesh selector alone cannot prove collector
settings. COAT_SOURCE can supply a journal extracted from the Windows package.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

source = Path(__file__).with_name('test_om_recovery.py')
setup = source.read_text(encoding='utf-8').split("\nshim += r'''", 1)[0]
exec(compile(setup, str(source), 'exec'))

# Require the live editor even where the generic collector name raises NX OM.
swap('if(s=="CoatProfile")return "Isolated";',
     'if(s=="CoatProfile")return Isolated?"Isolated":"";')
swap('if(this is MeshCollector || this is NamedPropertyTable)throw new NXException();',
     'if(this is MeshCollector || (Harness.Isolated && this is NamedPropertyTable))throw new NXException();')
swap('public static Obj Get(Tag id){throw new NXException();}', '''
 public static Obj Get(Tag id){
    if(Harness.Isolated)throw new NXException();
    Obj value;return Obj.live.TryGetValue(id,out value)?value:null;
 }''')
swap(' public static bool reading;', r'''
 public static bool Isolated{get{return mode!="standard" && mode!="lostStandardName";}}
 public const string Group="Thermo-Optical Properties";
 public static bool Grouped{get{return mode=="grouped" || mode=="lostGroupedBoth";}}
 public static string EditorKey{
    get{return mode=="plain" || Grouped?"Radiation":Group+" - Radiation";}
 }
 public static int nameWrites,sideWrites;
 public static bool reading;''')

# Every builder gets a fresh editor table. No choices API is available for
# this scalar selector. Both sides are active initially, including on the
# lower shell whose geometric normal points in the opposite direction.
swap(' public PropertyTable settings;', '''
 public string CommittedSide;
''')
swap('return c.settings==null?null:new MeshCollectorBuilder{PropertyTable=c.settings};',
     'return new MeshCollectorBuilder(c);')
section(' class MeshCollectorBuilder{', ' class Mesh:Obj{', r'''
 class MeshCollectorBuilder{
    readonly MeshCollector owner;
    readonly PropertyTable selector;
    bool destroyed;
    string pending;
    public PropertyTable PropertyTable;
    public MeshCollectorBuilder(MeshCollector input){
       owner=input;pending=owner.StoredName;
       selector=new PropertyTable{editor=true,pendingSide=owner.CommittedSide};
       if(owner.CommittedSide!=null)selector.keys.Add(Harness.EditorKey);
       if(Harness.Grouped && owner.CommittedSide!=null){
          // The group is a container for settings. It must not be replaced
          // by a newly created optical material card.
          PropertyTable=new PropertyTable();
          PropertyTable.Link(Harness.Group,Harness.Group,new NamedPropertyTable{PropertyTable=selector});
       }else PropertyTable=selector;
    }
    void Live(){if(destroyed)throw new NXException();}
    public string CollectorName{
       get{Live();return pending;}
       set{
          Live();if(Harness.reading)Harness.readWrites++;
          Harness.nameWrites++;pending=value;
       }
    }
    public void Commit(){
       Live();if(Harness.reading)Harness.readWrites++;
       owner.StoredName=pending;
       if(PropertyTable!=selector && PropertyTable.slots[Harness.Group].PropertyTable!=selector)
          throw new Exception("replaced the thermo-optical settings group");
       owner.CommittedSide=selector.pendingSide;
    }
    public bool Validate(){Live();return true;}
    public void Destroy(){Live();destroyed=true;}
 }
''')
swap(' string radiation="None";', r'''
 public bool editor;
 public string pendingSide;
 public string GetExtMenuPropertyValue(string key){
    if(!editor || key!=Harness.EditorKey || Harness.mode=="string")throw new ArgumentException(key);
    return pendingSide;
 }
 public void SetExtMenuPropertyValue(string key,string value){
    GetExtMenuPropertyValue(key);SetSide(value);
 }
 void SetSide(string value){
    if(Harness.reading)Harness.readWrites++;
    if(value!="Top")throw new Exception("wrong side: "+value);
    Harness.sideWrites++;pendingSide=value;
 }
 string radiation="None";''')
swap(' public string[] GetStringArrayPropertyValueChoices(string key){',
     ' public string[] GetStringArrayPropertyValueChoices(string key){if(editor)return Harness.mode=="mixed"?new[]{"None","Top","Bottom","TOP AND BOTTOM"}:new string[0];')
swap(' public string GetStringPropertyValue(string key){', '''
 public string GetStringPropertyValue(string key){
    if(editor && key==Harness.EditorKey && Harness.mode=="string")return pendingSide;
''')
swap(' public void SetStringPropertyValue(string key,string value){', '''
 public void SetStringPropertyValue(string key,string value){
    if(editor && key==Harness.EditorKey && Harness.mode=="string"){SetSide(value);return;}
''')
swap('GetPropertyType(string k){return ', '''
 GetPropertyType(string k){
    if(editor && k==Harness.EditorKey)
       return Harness.mode=="string"?"String":Harness.mode=="unknown"?"Unknown":"ExtMenu";
    return ''')
swap('GetBasePropertyType(string k){return ', '''
 GetBasePropertyType(string k){
    if(this is PropertyTable && ((PropertyTable)this).editor && k==Harness.EditorKey)
       return Harness.mode=="string"?"String":Harness.mode=="integerBase"?"Integer":"ExtMenu";
    return ''')
swap('       var t=Layer(i);\n       t.keys.Remove(Alpha);',
     '       Collector(i).CommittedSide=mode=="mixed"?"TOP AND BOTTOM":mode=="existing"?"Top":mode=="upperSet"&&i==1?"Top":"Top and Bottom";\n       var t=Layer(i);\n       t.keys.Remove(Alpha);')
swap('w.Write(Collector(i).StoredName);',
     'w.Write(Collector(i).StoredName);if(i!=0)w.Write(Collector(i).CommittedSide);')
swap('t.mat.Material=materials[r.ReadInt32()];',
     'if(i!=0)Collector(i).CommittedSide=r.ReadString();t.mat.Material=materials[r.ReadInt32()];')
swap('Need(Collector(i).StoredName=="original_"+i && t.mat.Material.Name==name,',
     'Need(Collector(i).StoredName==ExpectedCollector(i) && t.mat.Material.Name==name,')
swap('Need(t.GetStringPropertyValue("Radiation")=="Top","outward selection");', '''
 Need(t.GetStringPropertyValue("Radiation")=="Top","outward selection");
 Need(Collector(i).CommittedSide=="Top","collector left at Top and Bottom");
 if(!Isolated)Need(t.slots[Top].Name=="Aluminium","wrong optical card name");
''')
shim += r'''
 phase="Properties";Setup();
 Coating(false);Verify(false);
 Need(Collector(0).StoredName==Layer(0).mat.Material.Name,"3D name differs from core material");
 Need(Collector(1).StoredName=="facesheet_upper" && Collector(2).StoredName=="facesheet_lower","2D names");
 Need(nameWrites>=3 && sideWrites==(mode=="existing"?0:mode=="upperSet"?1:2),"collector editors not written or unexpectedly modified");
 Reopen();Verify(true);
 if(mode=="lostName" || mode=="lostStandardName")Collector(2).StoredName="facesheet_upper";
 if(mode=="lostBoth" || mode=="lostGroupedBoth")Collector(1).CommittedSide="Top and Bottom";
 if(mode=="lostCore")Collector(0).StoredName="Unrelated";
 reading=true;
 Exception failure=null;
 try{Coating(true);}catch(Exception ex){failure=ex;}
 Need(blocked==0,"unsafe OM calls suppressed");
 Need(readWrites==0,"unexpected repair during verification");
 if(mode.StartsWith("lost")){
    Need(failure!=null && !File.Exists("coatcheck.result"),"corrupt collector accepted");
 }else{
    if(failure!=null)throw failure;
    Verify(true);
    Need(File.ReadAllText("coatcheck.result")=="PASS|1|1|1|3","missing full result");
    var names=File.ReadAllLines("layer-names-readback.tsv");
    Need(names.Length==4,"missing layer names");
    for(int i=0;i<3;i++){
       var row=names[i+1].Split('\t');
       Need(row[1]==Val("Name"+i) && row[2]==ExpectedCollector(i),"wrong name receipt");
    }
    var sides=File.ReadAllLines("shell-radiation.tsv");
    Need(sides.Length==2,"missing collector radiation proof");
    foreach(string line in sides){
       var row=line.Split('\t');
       string path="Builder/"+(Grouped?Group+"/":"")+EditorKey;
       Need(row[1]=="TOP" && row[2].Contains(path),"editor TOP not confirmed");
    }
 }
 Console.WriteLine("PASS collector top "+mode);
 }
}
'''
swap('// CHECK_BODY', journal)
shim += '\nnamespace PanelCore {\n' + geometry[geometry.index('public struct P'):geometry.index('public class Frame')] + '\n}\n'
shim += nx[nx.index('// NX compiles this journal'):]
available = ['defaults', 'custom', 'standard', 'plain', 'unknown', 'integerBase', 'string', 'grouped', 'mixed', 'existing', 'upperSet',
             'lostGroupedBoth', 'lostName', 'lostStandardName', 'lostBoth', 'lostCore']
modes = sys.argv[1:] or available
if set(modes) - set(available):
    sys.exit('Unknown collector fixture')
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
