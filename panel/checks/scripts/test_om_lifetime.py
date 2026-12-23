"""Exercise collector editing with replaceable NX mesh wrappers.

The synthetic model retains element labels, tags and all physical/optical data.
After each edit, accessing any previous mesh's tables or collector is an error.
The journal itself is unmodified. COAT_SOURCE can select an alternate journal.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

# Keep the same three-layer models, serialization and verification as the
# naming tests, but expose a live editor for each collector, including on read.
source = Path(__file__).with_name('test_layer_names.py')
setup = source.read_text(encoding='utf-8').split("\nswap('// CHECK_BODY', journal)", 1)[0]
exec(compile(setup, str(source), 'exec'))

swap('public void SetMeshCollectorName(MeshCollector c,string name){c.SetName(name);}', '')
swap('public PropertyTable settings;', '')
# Model two references shared between upper and lower layers. The FEM keeps
# the same IDs when an editor commit invalidates a client-side wrapper.
swap('if(mode=="defaults")return "1,2780', 'if(mode=="defaults" || mode=="material" || mode=="optical")return "1,2780')
swap('return mode=="defaults"?"1,2780', 'return (mode=="defaults" || mode=="material" || mode=="optical")?"1,2780')
swap('if(mode!="defaults")Need(t.slots[Top]', 'if(mode!="defaults" && mode!="material" && mode!="optical")Need(t.slots[Top]')
swap('t.Link(Top,Desc,Card());', 't.Link(Top,Desc,mode=="optical" && i==2?Layer(1).slots[Top]:Card());')
swap('public string Name{get;set;}', r'''
 string name;
 public string Name{get{RequireCurrent();return name;}set{RequireCurrent();name=value;}}
 public void RequireCurrent(){if(live[Tag]!=this){MeshManager.invalid++;throw new NXException();}}
 public Obj Renew(){RequireCurrent();return live[Tag]=(Obj)MemberwiseClone();}
''')
swap('SetMaterialPropertyValue(string k,bool inherited,PhysicalMaterial mat){throw new NotSupportedException();}',
     'SetMaterialPropertyValue(string k,bool inherited,PhysicalMaterial mat){if(mat!=null)mat.RequireCurrent();throw new NotSupportedException();}')
swap('SetPhysicalMaterialPropertyValue(string k,Options opt){mat=opt;',
     'SetPhysicalMaterialPropertyValue(string k,Options opt){opt.Material.RequireCurrent();mat=opt;')
swap('slots[k]=n;', 'if(n!=null)n.RequireCurrent();slots[k]=n;')
swap('public static bool reading;', r'''
 public static bool reading,renewed;
 public static void AfterCommit(){
    var upper=Layer(1);
    if(renewed || upper.mat==null)return;
    if(mode=="material"){
       var old=upper.mat.Material;
       var current=(PhysicalMaterial)old.Renew();
       materials[materials.IndexOf(old)]=current;
       upper.mat.Material=current;
       renewed=true;
    }
    if(mode=="optical"){
       upper.slots[Top]=(NamedPropertyTable)upper.slots[Top].Renew();
       renewed=true;
    }
 }
''')
swap('Verify(false);Reopen();Verify(true);', r'''
    Verify(false);
    if(mode=="optical")Need(Layer(1).slots[Top]==Layer(2).slots[Top],"shared optical link was not exercised");
    Reopen();Verify(true);
''')
swap('class NXException:Exception{', r'''
class NXException:Exception{
 public NXException():base("A pointer to an invalid OM data structure was found."){}
''')
swap('public MeshCollector MeshCollector=new MeshCollector();\n public PropertyTable ElementPropertyTable=new PropertyTable();', r'''
 bool expired;
 MeshCollector collector=new MeshCollector();
 PropertyTable table=new PropertyTable();
 public MeshCollector MeshCollector{
    get{CheckLive();return collector;}
    set{CheckLive();collector=value;}
 }
 public PropertyTable ElementPropertyTable{get{CheckLive();return table;}}
 void CheckLive(){
    if(expired){MeshManager.invalid++;throw new NXException();}
 }
 public Mesh ReplaceWrapper(){
    CheckLive();
    var next=(Mesh)MemberwiseClone();
    Obj.live[Tag]=next;
    expired=true;
    return next;
 }
''')
swap('public void Commit(){}\n public bool Validate(){return true;}\n public void Destroy(){}', r'''
 bool committed;
 public void Commit(){
    committed=true;
    Harness.AfterCommit();
    if(Harness.mode=="defaults")MeshManager.ReplaceAll();
 }
 public bool Validate(){return true;}
 public void Destroy(){
    if(committed && Harness.mode=="independent")MeshManager.ReplaceAll();
 }
''')
swap('return c.settings==null?null:new MeshCollectorBuilder{PropertyTable=c.settings};', r'''
    return new MeshCollectorBuilder{PropertyTable=c.ElementPropertyTable};
 }
 public static int replacements,renamed,invalid;
 public static void ReplaceAll(){
    replacements++;
    foreach(var e in items)e.Mesh=e.Mesh.ReplaceWrapper();
 }
 public void SetMeshCollectorName(MeshCollector c,string name){
    if(Harness.reading){Harness.readWrites++;throw new Exception("renamed on reopen");}
    if(!items.Any(e=>e.Mesh.MeshCollector==c))throw new Exception("wrong collector");
    c.Name=name;
    renamed++;
''')
swap('if(this is MeshCollector && Harness.mode=="ignored"', r'''
    if(this is MeshCollector && Harness.mode=="custom"){
       MeshManager.invalid++;throw new NXException();
    }
    if(this is MeshCollector && Harness.mode=="ignored"''')
swap('Console.WriteLine("PASS layer names "+mode);', r'''
 Need(MeshManager.invalid==0,"invalid OM access suppressed");
 if(mode=="custom")Need(MeshManager.renamed==3,"manager rename not exercised");
 else if(mode=="material" || mode=="optical")Need(renewed,"shared wrapper not renewed");
 else Need(MeshManager.replacements==3,"editor not committed for all three layers");
 Console.WriteLine("PASS OM lifetime "+mode);
''')
swap('// CHECK_BODY', journal)
shim += '\nnamespace PanelCore {\n' + geometry[geometry.index('public struct P'):geometry.index('public class Frame')] + '\n}\n'
shim += nx[nx.index('// NX compiles this journal'):]

available = ['defaults', 'independent', 'custom', 'material', 'optical']
modes = sys.argv[1:] or available
if set(modes) - set(available):
    sys.exit('Unknown OM lifetime fixture')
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
