"""Test the real native wizard, status and reopen path on a copy-only mock."""
import sys,subprocess,tempfile
from pathlib import Path
here=Path(__file__).resolve().parent
f=here/'test_hidden_optics.py'
src=f.read_text().rsplit("swap('// CHECK_BODY', journal)",1)[0]
outer={'__file__':str(f),'__name__':'__main__'}
exec(compile(src,str(f),'exec'),outer)
t=outer['shim']
journal=outer['journal']
def swap(a,b):
 global t
 assert t.count(a)==1,a
 t=t.replace(a,b)
swap('throw new Exception("unexpected card descriptor, solver or name");','throw new NXException();')
swap('t.topValue=mode=="enumOpaque"?0:mode=="enumTwo"?2:3;',r'''
          t.topValue=mode=="enumTwo"?2:mode=="enumThree"?3:side==1?2:3;
          t.SetIntegerPropertyValue("Radiation",5-t.topValue);
          t.slots[PropertyTable.TopName]=TypedCard(Advanced);
          t.slots[PropertyTable.BottomName]=TypedCard(Advanced);
''')
swap('    if(controlKind!="Integer" || value<0 || value>3)throw new NXException();',r'''
    if(controlKind!="Integer" || value<0 || value>3)throw new NXException();
    if(Harness.guard){
       Harness.writes++;
       if(Harness.recheck || value!=topValue)throw new Exception("unsafe live trial or readback write");
    }
''')
swap(' public static bool applying;', ' public static bool applying,guard,recheck;public static int writes;')
swap(' static void Log(string m){}',' static void Log(string m){Console.WriteLine(m);}')
swap('          WriteScalars(w,t);w.Write(t.slots.Count);','          if(i!=0)w.Write(t.GetIntegerPropertyValue("Radiation"));\n          WriteScalars(w,t);w.Write(t.slots.Count);')
swap('          ReadScalars(r,t);','          if(i!=0)Need(r.ReadInt32()==t.GetIntegerPropertyValue("Radiation"),"integer changed across save");\n          ReadScalars(r,t);')
swap(' Setup();applying=true;\n Coating(false);\n applying=false;Verify();',r'''
 Setup();
 for(int i=1;i<=2;i++)Need(Layer(i).slots.Count==2,"expected both initial slots");
 Directory.CreateDirectory("optnative");
 File.Copy("panel.csv","optnative/panel.csv",true);
 var wd=Directory.GetCurrentDirectory();
 phase="NativeOptics";
 try{Directory.SetCurrentDirectory(Path.Combine(wd,"optnative"));Coating(false);}
 finally{Directory.SetCurrentDirectory(wd);}
 Need(!File.Exists("optnative/optics.bin"),"native probe saved a FEM");
 var path="optnative/radiation-top.tsv";
 Need(File.Exists(path),"missing probe output");
 string[] observations=File.ReadAllLines(path);
 Need(observations.Length==2,"expected an observation per layer");
 for(int i=1;i<=2;i++){
    string[] cols=observations[i-1].Split('\t');
    Console.WriteLine("OBS "+observations[i-1]);
    Need(cols.Length==6 && cols[0]==(i==1?"UPPER":"LOWER") &&
         cols[2]=="Radiation" && cols[3]==(5-Layer(i).topValue).ToString() &&
         cols[4]=="3" && cols[5]==Layer(i).topValue.ToString(),"wrong probe row");
    MeshManager.items[i].Mesh=new Mesh();
 }
 phase="Properties";part=new FemPart();Setup();
 for(int i=1;i<=2;i++)Need(Layer(i).slots.Count==2,"real slot initially wrong");
 if(mode!="enumMissingOk")File.WriteAllText("optnative/coat.ok","OK");
 if(mode=="enumWrongKey")File.WriteAllText(path,File.ReadAllText(path).Replace("Radiation","Different"));
 if(mode=="enumWrongState")File.WriteAllText(path,File.ReadAllText(path).Replace("Radiation\t3\t3","Radiation\t1\t3").Replace("Radiation\t2\t3","Radiation\t1\t3"));
 if(mode=="enumConflict")File.AppendAllText(path,observations[0].Substring(0,observations[0].Length-1)+"1"+Environment.NewLine);
 guard=true;applying=true;
 bool negative=mode=="enumMissingOk"||mode=="enumWrongKey"||mode=="enumWrongState"||mode=="enumConflict";
 try{Coating(false);}catch(Exception ex){
    Console.WriteLine("Rejected "+ex.Message);
    if(!negative)throw;
    Need(!File.Exists("optics.bin"),"saved after exception");
    if(mode!="enumConflict")Need(writes==0,"used invalid evidence");
    Console.WriteLine("PASS rejected invalid evidence "+mode);return;
 }
 if(negative){
    Need(mode!="enumConflict"&&writes==0,"used invalid or conflicting evidence");
    Need(File.ReadAllText("optics-set.txt")!="0,0,0","missing observed probe accepted as success");
    Console.WriteLine("PASS ignored invalid evidence "+mode);return;
 }
 Need(writes==2,"expected exactly 2 confirmed integer changes on actual copy");
 applying=false;recheck=true;Verify();
''')
swap(' Coating(true);Verify();\n string mask=',r'''
 Coating(true);Verify();
 string[] proof=File.ReadAllLines("shell-radiation.tsv");
 Need(proof.Length==2 && proof[0].Contains("\tTOP\t") && proof[1].Contains("\tTOP\t"),"radiation proof missing");
 foreach(string line in proof)Console.WriteLine("READ "+line);
 string mask=''')
g=outer['geometry']
nx=outer['nx']
t=t.replace('// CHECK_BODY',journal)
assert journal in t
t+='\nnamespace PanelCore {\n'+g[g.index('public struct P'):g.index('public class Frame')]+'\n}\n'
t+=nx[nx.index('// NX compiles this journal'):]
cases=['enumTwo','enumThree','enumPair','enumMissingOk','enumWrongState','enumWrongKey','enumConflict']
with tempfile.TemporaryDirectory() as path:
    work=Path(path)
    cs=work/'active_probe.cs'
    cs.write_text(t,encoding="utf-8")
    exe=str(cs.with_suffix('.exe'))
    subprocess.run(['mcs','-langversion:5','-define:PANEL_LAYERS','-out:'+exe,str(cs)],check=True)
    for mode in sys.argv[1:] or cases:
        if mode not in cases:
            sys.exit("Unknown numeric Radiation scenario")
        case=work/mode
        case.mkdir()
        r=subprocess.run(['mono',exe,mode],cwd=case,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=45)
        if r.returncode:
            sys.exit(mode+" failed "+r.stdout[-1600:])
        print('PASS numeric Radiation',mode,flush=True)
