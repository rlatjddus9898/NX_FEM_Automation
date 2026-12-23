"""Test the unmodified coating journal with mock Space Systems Thermal tables.

The collector fixture uses a disposable editor. Only Commit persists changes.
All tests run without Siemens NX and operate on synthetic HEXA8 / QUAD4 meshes.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

base = Path(__file__).resolve().parents[2]
shim = Path(os.environ.get("COAT_SHIM", base / "checks/scripts/CoatShim.cs")).read_text(encoding="utf-8-sig")
journal = Path(os.environ.get("COAT_SOURCE", base / "source/PanelCoat.txt")).read_text(encoding="utf-8-sig")
geometry = (base / "source/Geometry.cs").read_text(encoding="utf-8-sig")
nx = (base / "source/Nx.cs").read_text(encoding="utf-8-sig")


def swap(old, new):
    global shim
    if shim.count(old) != 1:
        raise ValueError("fixture anchor mismatch: " + old)
    shim = shim.replace(old, new)


# Start directly at the end of the standard mesh-generation fixture.
shim = shim[:shim.index(' phase="Properties";', shim.index(" static void Main("))]
swap(' bool gate;int control;', r'''
 public static bool reading;
 public static int writes,opticalWrites,commits,saves;
 public bool core,enabled;
 public string radio,kind;
 public void Configure(string key,string type,bool on){
    core=true;radio=key;kind=type;enabled=on;
    if(key!=null)keys.Add(key);
 }
 void SetRadio(bool on){
    writes++;
    if(reading)throw new Exception("attempt to repair on read");
    if(on)throw new Exception("attempt to enable core radiation");
    if(Harness.mode!="ignored")enabled=on;
 }
 public string[] GetStringArrayPropertyValueChoices(string k){
    if(k!=radio||kind=="Boolean")throw new ArgumentException(k);
    return kind=="String"?new[]{"On","Off"}:new[]{"Enabled","Disabled"};
 }
 public string GetStringPropertyValue(string k){
    if(k!=radio||kind!="String")throw new ArgumentException(k);
    return enabled?"On":"Off";
 }
 public void SetStringPropertyValue(string k,string value){
    if(k!=radio||kind!="String"||value!="Off")throw new ArgumentException(k);
    SetRadio(false);
 }
 bool gate;int control;
''')
swap('GetBooleanPropertyValue(string k){return gate;',
     'GetBooleanPropertyValue(string k){return k==radio?enabled:gate;')
swap('SetBooleanPropertyValue(string k,bool v){gate=v;',
     'SetBooleanPropertyValue(string k,bool v){if(k==radio){SetRadio(v);return;}gate=v;')
swap('GetIntegerPropertyValue(string k){return control;',
     'GetIntegerPropertyValue(string k){return k==radio?(enabled?0:1):control;')
swap('SetIntegerPropertyValue(string k,int v){control=v;',
     'SetIntegerPropertyValue(string k,int v){if(k==radio){if(v!=1)throw new ArgumentException(k);SetRadio(false);return;}control=v;')
for method in ("GetPropertyType", "GetBasePropertyType"):
    anchor = method + "(string k){return "
    swap(anchor, anchor + "k==radio?kind:")
swap('SetBaseScalarWithDataPropertyValue(string k,double v,Unit u){data[k]=', r'''
 SetBaseScalarWithDataPropertyValue(string k,double v,Unit u){
    if(core && (k=="Solar Absorptivity"||k=="IR Emissivity")){
       opticalWrites++;
       throw new Exception("core optical write");
    }
    data[k]=''')
swap('SetNamedPropertyTablePropertyValue(string k,NamedPropertyTable n){throw new Exception();}',
     'SetNamedPropertyTablePropertyValue(string k,NamedPropertyTable n){opticalWrites++;throw new Exception("core optical link");}')
swap('CreateModelingObjectPropertyTable(string a,string b,string c,string d,int i){throw new Exception();}',
     'CreateModelingObjectPropertyTable(string a,string b,string c,string d,int i){BasePropertyTable.opticalWrites++;throw new Exception("unexpected optical creation");}')
swap('if(k==PhysicalMaterial.Type.Orthotropic){', r'''
 if(k==PhysicalMaterial.Type.Orthotropic){
    var bulk=b.ItemPropertyTable;
    bulk.Configure(Harness.mode=="material"?"Enable Radiation":null,"Boolean",true);
    bulk.keys.AddRange(new[]{"IR Emissivity","Solar Absorptivity"});
''')
swap(' public PropertyTable PropertyTable;\n public void Commit(){}', r'''
 public PropertyTable PropertyTable,original;
 public void Commit(){
    if(BasePropertyTable.reading)throw new Exception("readback committed");
    BasePropertyTable.commits++;
    original.enabled=PropertyTable.enabled;
 }
''')
swap('return c.settings==null?null:new MeshCollectorBuilder{PropertyTable=c.settings};', r'''
    if(c.settings==null)return null;
    var copy=new PropertyTable();
    copy.Configure(c.settings.radio,c.settings.kind,c.settings.enabled);
    return new MeshCollectorBuilder{PropertyTable=copy,original=c.settings};
''')
swap('static void Save(FemPart f){}',
     'static void Save(FemPart f){if(phase=="Properties")BasePropertyTable.saves++;}')
shim += r'''
 phase="Properties";
 var m=MeshManager.items;
 var collector=m[0].Mesh.MeshCollector;
 var core=m[0].Mesh.ElementPropertyTable;
 bool editor=mode=="editor"||mode=="both";
 bool on=mode!="alreadyOff";
 bool direct=mode!="editor"&&mode!="absent"&&mode!="material";
 string kind=mode=="integer"?"Integer":mode=="string"?"String":"Boolean";
 string key=mode=="enable"?"Enable Radiation":"Radiation";
 core.Configure(direct?key:null,kind,on);
 if(editor){
    collector.settings=new PropertyTable();
    collector.settings.Configure("Enable Radiation","Boolean",true);
 }
 // Existing inactive values must survive; deactivation must never zero them.
 core.data["Solar Absorptivity"]=new Expression{RightHandSide="0.75"};
 core.data["IR Emissivity"]=new Expression{RightHandSide="0.85"};
 core.keys.Add("Optical Property");core.nestedKind="NamedPropertyTable";
 if(mode=="existingLink"){
    core.nested=new NamedPropertyTable();
    var t=core.nested.PropertyTable;t.core=true;
    t.keys.AddRange(new[]{"Solar Absorptivity","IR Emissivity"});
 }
 var link=core.nested;
 Exception failure=null;
 try{Coating(false);}catch(Exception e){failure=e;}
 if(mode=="ignored"){
    Need(failure!=null && BasePropertyTable.writes>0 && BasePropertyTable.saves==0 &&
         BasePropertyTable.opticalWrites==0 && core.enabled,"ignored write accepted");
 }else{
    if(failure!=null)throw failure;
    Need(!direct || !core.enabled,"core enabled");
    if(editor)Need(BasePropertyTable.commits==1 && !collector.settings.enabled,"editor change not committed");
    Need(BasePropertyTable.saves==1,"wrong save count");
    Need(core.nested==link && core.GetDoublePropertyValue("Solar Absorptivity")==0.75 &&
         core.GetDoublePropertyValue("IR Emissivity")==0.85 && BasePropertyTable.opticalWrites==0,"core optics changed");
    var mat=core.mat.Material.table;
    Need(mat.GetDoublePropertyValue("KX")==1&&mat.GetDoublePropertyValue("KY")==2&&mat.GetDoublePropertyValue("KZ")==3&&
         mat.GetDoublePropertyValue("MassDensity")==50&&mat.GetDoublePropertyValue("SpecificHeat")==880,"thermal properties");
    if(mode=="material")Need(!mat.enabled,"material control not disabled");
    for(int side=1;side<=2;side++){
       var t=m[side].Mesh.ElementPropertyTable;
       Need(t.GetDoublePropertyValue("Thickness")== (side==1?0.4:0.6) &&
            t.GetDoublePropertyValue("Solar Absorptivity")== (side==1?0.2:0.4) &&
            t.GetDoublePropertyValue("IR Emissivity")== (side==1?0.8:0.7),"lost shell "+side);
    }
    Need(File.ReadAllLines("offset-check.txt")[1]=="1|1|1|2" && m.Count==3,"changed 2 mm sandwich");
    int before=BasePropertyTable.writes;
    BasePropertyTable.reading=true;
    if(mode=="reverted")core.enabled=true;
    try{Coating(true);}catch(Exception e){failure=e;}
    Need(BasePropertyTable.writes==before && BasePropertyTable.saves==1,"readback mutation");
    if(mode=="reverted")Need(failure!=null&&!File.Exists("coatcheck.result"),"re-enabled core accepted");
    else{
       if(failure!=null)throw failure;
       if(mode=="absent")Need(before==0,"attempted to write missing control");
       Need(File.ReadAllText("coatcheck.result")=="PASS|1|1|1|3" &&
            File.ReadAllText("optics-set.txt")=="0,0,0" &&
            File.ReadAllText("optics-read.txt")=="0,0,0","unexpected optical warning");
       foreach(string path in new[]{"optical-diagnostics-updated.tsv","optical-diagnostics.tsv"}){
          string[] rows=File.ReadAllLines(path);
          Need(rows.Length==4,"wrong row count");
          var row=rows[1].Split('\t');
          Need(row[0]=="CORE" && row[3]=="0" && row[4]==(mode=="absent"?"NOT_EXPOSED":"OFF"),"wrong core status "+rows[1]);
          for(int side=2;side<=3;side++)Need(rows[side].Split('\t')[4]=="OK","wrong shell status");
       }
    }
 }
 Console.WriteLine("PASS core radiation "+mode);
 }
}
'''
swap("// CHECK_BODY", journal)
shim += "\nnamespace PanelCore {\n" + geometry[geometry.index("public struct P"):geometry.index("public class Frame")] + "\n}\n"
shim += nx[nx.index("// NX compiles this journal"):]
available = ["boolean", "enable", "alreadyOff", "editor", "both", "existingLink", "material",
             "string", "integer", "absent", "ignored", "reverted"]
modes = sys.argv[1:] or available
if set(modes) - set(available):
    sys.exit("Unknown core radiation fixture")
failed = []
with tempfile.TemporaryDirectory() as directory:
    src = Path(directory) / "Probe.cs"
    src.write_text(shim, encoding="utf-8")
    exe = str(src.with_suffix(".exe"))
    subprocess.run(["mcs", "-langversion:5", "-define:PANEL_LAYERS", "-out:" + exe, str(src)], check=True)
    for mode in modes:
        work = Path(directory) / mode
        work.mkdir()
        run = subprocess.run(["mono", exe, mode], cwd=work, timeout=60, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if run.returncode:
            failed.append(mode)
            print("FAIL", mode, run.stdout.split("Unhandled Exception:")[-1].split("  at ")[0].strip(), flush=True)
        else:
            print(run.stdout.strip().splitlines()[-1], flush=True)
if failed:
    sys.exit("Failed fixtures: " + ", ".join(failed))
