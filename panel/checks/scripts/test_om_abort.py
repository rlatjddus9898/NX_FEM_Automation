"""Fatal OM errors in the upper shell must stop before further edits or Save.

Use the unchanged coat journal against test_layer_names' three-collector model.
COAT_SOURCE may point to the journal extracted from the release EXE.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

source = Path(__file__).with_name('test_layer_names.py')
setup = source.read_text(encoding='utf-8').split("\nswap('// CHECK_BODY', journal)", 1)[0]
exec(compile(setup, str(source), 'exec'))

swap('class NXException:Exception{', r'''
class NXException:Exception{
 public const string MessageText="A pointer to an invalid OM data structure was found.";
 public NXException():base(MessageText){}
''')
swap(' public static bool reading;', ' public static bool reading=false;')
swap(' public static int readWrites;', r'''
 public static int readWrites;
 static int injected,continued;
 public static void Touch(PropertyTable table,string operation){
    if(phase!="Properties")return;
    if(injected!=0)continued++;
    if(mode==operation && table==Layer(1)){
       injected++;
       throw new NXException();
    }
 }
''')
swap('if(this is MeshCollector && Harness.mode=="ignored"', r'''
    if(this is MeshCollector)Harness.Touch(((MeshCollector)this).ElementPropertyTable,"rename");
    if(this is MeshCollector && Harness.mode=="ignored"''')
swap('public PropertyTable settings;', '')
swap('return c.settings==null?null:new MeshCollectorBuilder{PropertyTable=c.settings};', r'''
    Harness.Touch(c.ElementPropertyTable,"open");
    return new MeshCollectorBuilder{PropertyTable=c.ElementPropertyTable};
''')
swap('public void Commit(){}\n public bool Validate(){return true;}', r'''
 public void Commit(){Harness.Touch(PropertyTable,"commit");}
 public bool Validate(){return true;}
''')
swap('    slots[k]=n;', r'''
    Harness.Touch(this,"optical");
    slots[k]=n;
''')
shim = shim[:shim.index(' if(mode.StartsWith("different")||mode=="ignored"){')] + r'''
 Need(injected==1,"did not inject exactly one UPPER failure");
 Need(failure!=null && failure.ToString().Contains(NXException.MessageText),"OM error lost");
 Need(continued==0 && Layer(2).mat==null,"continued to edit after fatal OM error");
 Need(!File.Exists("optics.bin")&&!File.Exists("coatcheck.result"),"saved after failure");
 foreach(string path in new[]{"panel-issues.txt","coat-om.txt"}){
    Need(File.Exists(path),"missing "+path);
    string text=File.ReadAllText(path);
    foreach(string value in new[]{"UPPER","NX 1",NXException.MessageText})
       Need(text.Contains(value),path+" missing "+value);
 }
 Console.WriteLine("PASS OM abort "+mode);
 }
}
'''
swap('// CHECK_BODY', journal)
shim += '\nnamespace PanelCore {\n' + geometry[geometry.index('public struct P'):geometry.index('public class Frame')] + '\n}\n'
shim += nx[nx.index('// NX compiles this journal'):]

available = ['rename', 'commit', 'optical']
modes = sys.argv[1:] or available
if set(modes) - set(available):
    sys.exit('Unknown OM abort fixture')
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
