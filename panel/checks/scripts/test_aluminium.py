"""Check shell optical model naming, sharing and persistence using an NX test double."""
from pathlib import Path
import subprocess
import sys
import tempfile

source = Path(__file__).with_name("test_shell_optics.py")
setup = source.read_text(encoding="utf-8").split("swap('// CHECK_BODY', journal)", 1)[0]
exec(compile(setup, str(source), "exec"))

# Only the synthetic builder and serialization are instrumented here.
swap("public void SetName(string value){Name=value;}", r"""
 public void SetName(string value){
    if(Harness.reading)throw new Exception("rename during readback");
    if(this is NamedPropertyTable && Harness.mode=="ignoredName"){
       Harness.dropped=true;return;
    }
    Name=value;
 }
""")
swap("    return Harness.TypedCard(desc);", r"""
    if(Harness.reading)throw new Exception("creation during readback");
    var fresh=Harness.TypedCard(desc);
    fresh.Name=name;
    Harness.created.Add(fresh);
    return fresh;
""")
swap(" static string Val(string s){", r"""
 static string Val(string s){
    if(s=="Name1"||s=="Name2")return "AL2024-T3";
    if(s=="Layer1")return "1,2780,875,121,121,121,0.13,0.03";
    if(s=="Layer2")return "1,2780,875,121,121,121,"+(Solar()?"0.44":"0.13")+","+(IR()?"0.72":"0.03");
""")
# Use the saved identity to restore shared links, independent of equal names.
swap('w.Write(kv.Value.Name??"");', 'w.Write(kv.Value.Tag);w.Write(kv.Value.Name??"");')
swap(" static void Reopen(){", """ static void Reopen(){
    var restored=new Dictionary<int,ModelingObjectPropertyTable>();
""")
swap("             ModelingObjectPropertyTable item=null;", "             int id=-1;ModelingObjectPropertyTable item=null;")
swap("string savedName=r.ReadString();", "id=r.ReadInt32();string savedName=r.ReadString();")
swap("             t.Link(k,desc,item);", """
             if(item!=null){
                if(restored.ContainsKey(id))item=restored[id];
                else restored.Add(id,item);
             }
             t.Link(k,desc,item);
""")
i = shim.index(" static void Setup(){")
j = shim.index(" static readonly string[] scalars=", i)
shim = shim[:i] + r'''
 public static bool reading;
 public static List<ModelingObjectPropertyTable> created=new List<ModelingObjectPropertyTable>();
 static bool Solar(){return mode=="differentSolar" || mode=="ignoredName" || mode=="differentBoth";}
 static bool IR(){return mode=="differentIR" || mode=="differentBoth";}
 static void Setup(){
    for(int side=1;side<=2;side++){
       var t=Layer(side);
       t.keys.Remove(Alpha);t.keys.Remove(Eps);
       t.Link(Top,Advanced,null);
       var back=TypedCard(Advanced);back.Name="Unchanged";
       t.Link(Bottom,Advanced,back);
    }
 }
''' + shim[j:]
i = shim.index(" static void Verify(bool reopened){")
j = shim.index(" // CHECK_BODY", i)
shim = shim[:i] + r'''
 static void Verify(){
    bool shared=!Solar() && !IR();
    Need(created.Count==(shared?1:2),"wrong number of fresh optical models");
    Need((Layer(1).slots[Top].Tag==Layer(2).slots[Top].Tag)==shared,"incorrect model sharing");
    for(int side=1;side<=2;side++){
       var card=Layer(side).slots[Top];
       Need(card.Name=="Aluminium","optical model name");
       Need(Layer(side).slots[Bottom].Name=="Unchanged","inward model renamed");
       Need(card.PropertyTable.GetDoublePropertyValue(Alpha)==(side==2 && Solar()?0.44:0.13),"solar");
       Need(card.PropertyTable.GetDoublePropertyValue(Eps)==(side==2 && IR()?0.72:0.03),"IR");
    }
 }
''' + shim[j:]
shim = shim[:shim.index(' phase="Properties";', shim.index(' static void Main('))] + r'''
 phase="Properties";Setup();
 if(mode=="ignoredName"){
    bool rejected=false;
    try{Coating(false);}catch(Exception){rejected=true;}
    Need(dropped && rejected && !File.Exists("optics.bin"),"ignored optical rename committed");
 }else{
    Coating(false);Verify();
    Reopen();Verify();reading=true;
    if(mode=="lostName"){
       Layer(2).slots[Top].Name="Aluminum";
       bool rejected=false;
       try{Coating(true);}catch(Exception){rejected=true;}
       Need(rejected && !File.Exists("coatcheck.result"),"corrupted name accepted");
    }else{
       Coating(true);Verify();
       Need(File.ReadAllText("coatcheck.result")=="PASS|1|1|1|3","incomplete result");
       var proofRows=File.ReadAllLines("optical-names-readback.tsv");
       Need(proofRows.Length==3 && proofRows[1]=="LOWER\tAluminium\t"+Top &&
            proofRows[2]=="UPPER\tAluminium\t"+Top,"missing model proof");
    }
 }
 Console.WriteLine("PASS Aluminium "+mode);
 }
}
'''
swap('// CHECK_BODY', journal)
shim += '\nnamespace PanelCore {\n' + geometry[geometry.index('public struct P'):geometry.index('public class Frame')] + '\n}\n'
shim += nx[nx.index('// NX compiles this journal'):]
available = ['same', 'differentSolar', 'differentIR', 'differentBoth', 'ignoredName', 'lostName']
modes = sys.argv[1:] or available
if set(modes) - set(available):
    sys.exit('Unknown Aluminium fixture')
with tempfile.TemporaryDirectory() as directory:
    src = Path(directory) / 'Aluminium.cs'
    src.write_text(shim, encoding='utf-8')
    exe = str(src.with_suffix('.exe'))
    subprocess.run(['mcs', '-langversion:5', '-define:PANEL_LAYERS', '-out:' + exe, str(src)], check=True)
    for mode in modes:
        work = Path(directory) / mode
        work.mkdir()
        subprocess.run(['mono', exe, mode], cwd=work, timeout=60, check=True)
