"""Run the production coat journal with synthetic NX shell optical slots.

This fixture round-trips optical links and scalar values, not an NX FEM file.
The independent material/section database fixture is test_persistence.py.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

base = Path(__file__).resolve().parents[2]


def read(path, override=None):
    source = Path(os.environ[override]) if override and override in os.environ else base / path
    return source.read_text(encoding="utf-8-sig")


def swap(anchor, replacement):
    global shim
    if shim.count(anchor) != 1:
        raise ValueError("CoatShim fixture anchor mismatch: " + anchor)
    shim = shim.replace(anchor, replacement)


shim = read("checks/scripts/CoatShim.cs", "COAT_SHIM")
journal = read("source/PanelCoat.txt", "COAT_SOURCE")
geometry = read("source/Geometry.cs")
nx = read("source/Nx.cs")
swap(" class PropertyTable:BasePropertyTable{", r"""
 class ModelingObjectPropertyTable:NamedPropertyTable{}
 class PropertyTable:BasePropertyTable{
 string radiation="None";
 public string[] GetStringArrayPropertyValueChoices(string key){
    if(key!="Radiation" || Harness.mode=="unknownRad")throw new ArgumentException(key);
    return new[]{"None","Top","Bottom","Top and Bottom"};
 }
 public string GetStringPropertyValue(string key){
    if(key!="Radiation")throw new ArgumentException(key);
    return radiation;
 }
 public void SetStringPropertyValue(string key,string value){
    if(key!="Radiation" || Array.IndexOf(GetStringArrayPropertyValueChoices(key),value)<0)throw new ArgumentException(value);
    radiation=value;
    if(value=="Top" && !slots.ContainsKey("Top Optical Property"))
       Link("Top Optical Property",Harness.Desc,null);
 }
 public Dictionary<string,NamedPropertyTable> slots=new Dictionary<string,NamedPropertyTable>();
 public Dictionary<string,string> descriptors=new Dictionary<string,string>();
 public void Link(string key,string desc,NamedPropertyTable table){
    keys.Add(key);descriptors[key]=desc;slots[key]=table;
 }
""")
control_type = 'k=="Enable Radiation"?"Boolean":k=="Radiation"?((Harness.mode=="unknownRad"||Harness.mode=="radIndex")?"Integer":"String"):'
swap('k=="Optical Property"?nestedKind:', control_type + 'slots.ContainsKey(k)?"NamedPropertyTable":')
swap('GetBasePropertyType(string k){return ', 'GetBasePropertyType(string k){return ' + control_type)
swap('SetIntegerPropertyValue(string k,int v){control=v;', """
 SetIntegerPropertyValue(string k,int v){
    control=v;
    if(k=="Radiation"){
       if(v==1 && !keys.Contains("Top Optical Property"))((PropertyTable)this).Link("Top Optical Property",Harness.Advanced,null);
       return;
    }
""")
swap('SetBooleanPropertyValue(string k,bool v){gate=v;', '''
 SetBooleanPropertyValue(string k,bool v){
    gate=v;
    if(k=="Enable Radiation"){
       if(v && !keys.Contains("Top Optical Property"))
          ((PropertyTable)this).Link("Top Optical Property",Harness.Advanced,null);
       return;
    }
''')
swap('SetBaseScalarWithDataPropertyValue(string k,double v,Unit u){data[k]=', '''
 SetBaseScalarWithDataPropertyValue(string k,double v,Unit u){
    if(Harness.mode=="dropValue" && k=="IR Emissivity" && v==0.7){
       Harness.dropped=true;return;
    }
    data[k]=''')
swap('var b=new MatBuilder();', '''
 var b=new MatBuilder();
 if(Harness.mode=="materialOnly" && k==PhysicalMaterial.Type.Isotropic)
    b.ItemPropertyTable.keys.AddRange(new[]{"Solar Absorptivity","IR Emissivity"});
''')
swap('GetPropertyDescriptorName(string k){return k;}',
     'GetPropertyDescriptorName(string k){return slots.ContainsKey(k)?descriptors[k]:k;}')
swap('GetNamedPropertyTablePropertyValue(string k){return nested;}',
     'GetNamedPropertyTablePropertyValue(string k){return slots[k];}')
swap('SetNamedPropertyTablePropertyValue(string k,NamedPropertyTable n){throw new Exception();}', r'''
 SetNamedPropertyTablePropertyValue(string k,NamedPropertyTable n){
    if(Harness.mode=="dropLink"){Harness.dropped=true;return;}
    if(!slots.ContainsKey(k))throw new Exception("unknown slot "+k);
    slots[k]=n;
 }''')
swap('public NamedPropertyTable CreateModelingObjectPropertyTable(string a,string b,string c,string d,int i){throw new Exception();}', r'''
 public ModelingObjectPropertyTable[] ToArray(){
    return Harness.mode=="catalog"?new[]{Harness.TypedCard(Harness.Advanced)}:new ModelingObjectPropertyTable[0];
 }
 public ModelingObjectPropertyTable CreateModelingObjectPropertyTable(string desc,string b,string c,string name,int i){
    if(Harness.mode=="uncloneable" || (Harness.mode=="basicOnly" && desc!=Harness.Basic))throw new NXException();
    if(b!="NX SPACE SYSTEMS THERMAL" || String.IsNullOrEmpty(name))
       throw new Exception("unexpected card descriptor, solver or name");
    if(desc!=Harness.Desc && desc!=Harness.Basic && desc!=Harness.Advanced)throw new NXException();
    return Harness.TypedCard(desc);
 }
 public ModelingObjectPropertyTable CopyModelingObjectPropertyTable(ModelingObjectPropertyTable original){
    if(Harness.mode=="uncloneable")throw new NXException();
    var clone=Harness.Card(original.PropertyTable.keys.ToArray());
    clone.PropertyTable.DescriptorNeutralName=original.PropertyTable.DescriptorNeutralName;
    clone.PropertyTable.DescriptorSpecificName=original.PropertyTable.DescriptorSpecificName;
    foreach(var kv in original.PropertyTable.data)
       clone.PropertyTable.SetDoublePropertyValue(kv.Key,original.PropertyTable.GetDoublePropertyValue(kv.Key));
    return clone;
 }''')
swap(' static void Save(FemPart f){}', r'''
 public const string Desc="Thermo-Optical Property";
 public const string Basic="Thermo-Optical Properties - Basic",Advanced="Thermo-Optical Properties - Advanced";
 const string Alpha="Solar Absorptivity", Eps="IR Emissivity", Slot="Optical Property";
 const string Top="Top Optical Property",Bottom="Bottom Optical Property";
 const string Sun="Solar Optical Property",Infrared="IR Optical Property";
 static int[] bottomTags=new int[3];
 public static bool dropped;
 static PropertyTable Layer(int side){return MeshManager.items[side].Mesh.ElementPropertyTable;}
 public static ModelingObjectPropertyTable TypedCard(string desc){
    var card=desc==Basic?Card(Eps):Card();
    card.PropertyTable.DescriptorNeutralName=card.PropertyTable.DescriptorSpecificName=desc;
    return card;
 }
 public static ModelingObjectPropertyTable Card(params string[] fields){
    var card=new ModelingObjectPropertyTable();
    var t=card.PropertyTable;
    t.DescriptorNeutralName=t.DescriptorSpecificName=Desc;
    if(fields.Length==0)fields=new[]{Alpha,Eps};
    foreach(string k in fields){t.keys.Add(k);t.SetDoublePropertyValue(k,k==Alpha?0.91:0.92);}
    return card;
 }
 static void Setup(){
    // Existing scalar values on the 3D mesh are not shell radiation targets.
    Layer(0).SetDoublePropertyValue(Alpha,0.57);
    Layer(0).SetDoublePropertyValue(Eps,0.63);
    var shared=Card();
    for(int side=1;side<=2;side++){
       var t=Layer(side);
       if(mode=="direct")continue;
       if(mode=="unknownRad"){t.keys.Add("Radiation");continue;}
       if(mode=="upgrade" || mode=="basicOnly"){
          t.Link(Slot,mode=="upgrade"?Advanced:Basic,TypedCard(Basic));
          t.SetDoublePropertyValue(Alpha,0.61);t.SetDoublePropertyValue(Eps,0.62);
          continue;
       }
       if(mode!="directLinked" && mode!="directEmpty" && mode!="lostLink"){
          t.keys.Remove(Alpha);t.keys.Remove(Eps);
       }
       switch(mode){
       case "twoSided":case "emptyTop":case "sharedSides":case "uncloneable":
          var back=Card();
          t.Link(Top,Desc,mode=="emptyTop"?null:(mode=="sharedSides" || mode=="uncloneable")?back:Card());
          t.Link(Bottom,Desc,back);bottomTags[side]=back.Tag;
          break;
       case "catalog":t.Link(Slot,Basic,TypedCard(Basic));break;
       case "radIndex":case "activate":t.keys.Add("Radiation");break;
       case "booleanRad":t.keys.Add("Enable Radiation");break;
       case "materialOnly":break;
       case "directSides":
          foreach(string k in new[]{Alpha,Eps})foreach(string prefix in new[]{"Top ","Bottom "}){
             t.keys.Add(prefix+k);t.SetDoublePropertyValue(prefix+k,k==Alpha?0.91:0.92);
          }
          break;
       case "split":
          t.Link(Sun,Desc,Card(Alpha));t.Link(Infrared,Desc,Card(Eps));
          break;
       case "empty":case "directEmpty":case "dropLink":
          t.Link(Slot,Desc,null);break;
       case "shared":
          t.Link(Slot,Desc,shared);break;
       default:t.Link(Slot,Desc,Card());break;
       }
    }
 }
 static readonly string[] scalars={Alpha,Eps,"Top "+Alpha,"Top "+Eps,"Bottom "+Alpha,"Bottom "+Eps};
 static void WriteScalars(BinaryWriter w,PropertyTable t){
    foreach(string k in scalars){
       w.Write(t.keys.Contains(k));
       if(t.keys.Contains(k)){
          w.Write(t.data.ContainsKey(k));
          if(t.data.ContainsKey(k))w.Write(t.GetDoublePropertyValue(k));
       }
    }
 }
 static void ReadScalars(BinaryReader r,PropertyTable t){
    foreach(string k in scalars){
       t.keys.Remove(k);t.data.Remove(k);
       if(r.ReadBoolean()){
          t.keys.Add(k);if(r.ReadBoolean())t.SetDoublePropertyValue(k,r.ReadDouble());
       }
    }
 }
 static void Save(FemPart f){
    if(phase!="Properties")return;
    using(var w=new BinaryWriter(File.Create("optics.bin"))){
       for(int i=1;i<=2;i++){
          var t=Layer(i);
          WriteScalars(w,t);w.Write(t.slots.Count);
          foreach(var kv in t.slots){
             w.Write(kv.Key);w.Write(t.descriptors[kv.Key]);w.Write(kv.Value!=null);
             if(kv.Value!=null){
                w.Write(kv.Value.Name??"");
                w.Write(kv.Value.PropertyTable.DescriptorNeutralName);
                WriteScalars(w,kv.Value.PropertyTable);
             }
          }
       }
    }
 }
 static void Reopen(){
    using(var r=new BinaryReader(File.OpenRead("optics.bin"))){
       for(int i=1;i<=2;i++){
          var t=Layer(i);
          foreach(string k in t.slots.Keys)t.keys.Remove(k);
          t.slots.Clear();t.descriptors.Clear();
          ReadScalars(r,t);
          int n=r.ReadInt32();
          for(int j=0;j<n;j++){
             string k=r.ReadString(),desc=r.ReadString();
             ModelingObjectPropertyTable item=null;
             if(r.ReadBoolean()){
                string savedName=r.ReadString();
                item=TypedCard(r.ReadString());item.Name=savedName;
             }
             if(item!=null)ReadScalars(r,item.PropertyTable);
             t.Link(k,desc,item);
          }
       }
    }
 }
 static void Verify(bool reopened){
    Need(Layer(0).mat.Material!=null && Layer(0).GetDoublePropertyValue(Alpha)==0.57 &&
         Layer(0).GetDoublePropertyValue(Eps)==0.63 && Layer(0).slots.Count==0,"core optics changed");
    for(int side=1;side<=2;side++){
       var t=Layer(side);
       Need(t.mat.Material!=null && t.GetDoublePropertyValue("Thickness")==(side==1?0.4:0.6),"shell section");
       if(mode=="activate")Need(t.GetStringPropertyValue("Radiation")=="Top","Radiation selection");
       if(mode=="unknownRad"){
          Need(t.GetIntegerPropertyValue("Radiation")==0 && !t.data.ContainsKey(Alpha) && !t.data.ContainsKey(Eps),"unknown Radiation touched");
          continue;
       }
       if(mode=="booleanRad")Need(t.GetBooleanPropertyValue("Enable Radiation"),"Radiation disabled");
       if(mode=="catalog" || mode=="upgrade" || mode=="booleanRad" || mode=="radIndex"){
          var advanced=t.slots[mode=="upgrade"||mode=="catalog"?Slot:Top];
          Need(advanced!=null && advanced.PropertyTable.DescriptorNeutralName==Advanced,"expected Advanced card");
       }
       if(mode=="basicOnly"){
          var basic=t.slots[Slot].PropertyTable;
          Need(basic.DescriptorNeutralName==Basic && !basic.keys.Contains(Alpha),"unexpected solar card");
          Need(basic.GetDoublePropertyValue(Eps)==(side==1?0.8:0.7),"IR value");
          continue;
       }
       if(mode=="materialOnly"){
          Need(!t.mat.Material.table.data.ContainsKey(Alpha) && !t.mat.Material.table.data.ContainsKey(Eps),"material optics written");
          continue;
       }
       foreach(string k in new[]{Alpha,Eps}){
          double value=k==Alpha?(side==1?0.2:0.4):(side==1?0.8:0.7);
          if(mode=="direct"){
             Need(t.GetDoublePropertyValue(k)==value,"direct value "+k);continue;
          }
          if(mode=="directSides"){
             Need(t.GetDoublePropertyValue("Top "+k)==value,"wrong outward scalar "+k);
             Need(t.GetDoublePropertyValue("Bottom "+k)==(k==Alpha?0.91:0.92),"inward scalar changed");
             continue;
          }
          string slot=t.slots.ContainsKey(Top)?Top:mode=="split"?(k==Alpha?Sun:Infrared):Slot;
          var card=t.slots[slot];
          Need(card!=null && card.Name=="Aluminium","unlinked or misnamed "+slot);
          Need(card.Tag!=Layer(3-side).slots[slot].Tag,"upper and lower still share "+slot);
          Need(card.PropertyTable.GetDoublePropertyValue(k)==value,"wrong "+slot+" "+k+" side "+side);
          if(t.slots.ContainsKey(Bottom)){
             var back=t.slots[Bottom];
             Need(reopened || back.Tag==bottomTags[side],"bottom link replaced");
             Need(back.PropertyTable.GetDoublePropertyValue(k)==(k==Alpha?0.91:0.92),"bottom value changed");
          }
       }
    }
 }
''')
shim = shim[:shim.index(' phase="Properties";', shim.index(' static void Main('))] + r'''
 phase="Properties";
 Setup();
 if(mode=="uncloneable"){
    bool rejected=false;
    try{Coating(false);Coating(true);}catch(Exception){rejected=true;}
    Need(rejected || File.ReadAllText("coatcheck.result").StartsWith("PARTIAL|"),"unsafe shared link accepted");
    for(int i=1;i<=2;i++){
       var back=Layer(i).slots[Bottom];
       Need(back.Tag==bottomTags[i] && back.PropertyTable.GetDoublePropertyValue(Alpha)==0.91 &&
            back.PropertyTable.GetDoublePropertyValue(Eps)==0.92,"uncloneable bottom changed");
    }
 }else if(mode=="dropLink" || mode=="dropValue"){
    bool rejected=false;
    try{Coating(false);}catch(Exception){rejected=true;}
    Need(dropped && rejected,"silently dropped optical write accepted");
 }else{
    Coating(false);
    Verify(false);
    Reopen();
    Verify(true);
    if(mode=="corrupt" || mode=="lostLink"){
       if(mode=="corrupt")Layer(2).slots[Slot].PropertyTable.SetDoublePropertyValue(Eps,0.111);
       else{
          Layer(2).slots[Slot]=null;
          Layer(2).SetDoublePropertyValue(Alpha,0.4);Layer(2).SetDoublePropertyValue(Eps,0.7);
       }
       bool rejected=false;
       try{Coating(true);}catch(Exception){rejected=true;}
       Need(rejected || File.ReadAllText("coatcheck.result").StartsWith("PARTIAL|"),"corrupt lower optical data accepted");
    }else if(mode=="materialOnly" || mode=="unknownRad" || mode=="basicOnly"){
       Coating(true);
       var mask=mode=="basicOnly"?"0,1,1":"0,3,3";
       Need(File.ReadAllText("coatcheck.result").StartsWith("PARTIAL|") &&
            File.ReadAllText("optics-read.txt")==mask && File.ReadAllText("optics-set.txt")==mask,"expected PARTIAL "+mask);
       Verify(true);
    }else{
       Coating(true);
       Need(File.ReadAllText("coatcheck.result")=="PASS|1|1|1|3","incomplete optical verification");
       Verify(true);
    }
 }
 Console.WriteLine("PASS shell optics "+mode);
 }
}
'''
swap('// CHECK_BODY', journal)
shim += '\nnamespace PanelCore {\n' + geometry[geometry.index('public struct P'):geometry.index('public class Frame')] + '\n}\n'
shim += nx[nx.index('// NX compiles this journal'):]
available = ['direct', 'linked', 'split', 'empty', 'shared', 'directLinked', 'directEmpty',
             'twoSided', 'emptyTop', 'dropLink', 'corrupt', 'directSides', 'sharedSides',
             'lostLink', 'dropValue', 'materialOnly', 'activate',
             'upgrade', 'basicOnly', 'unknownRad', 'booleanRad', 'uncloneable', 'catalog', 'radIndex']
modes = sys.argv[1:] or available
if set(modes) - set(available):
    sys.exit('Unknown shell optics fixture')
failed = []
with tempfile.TemporaryDirectory() as directory:
    src = Path(directory) / 'Probe.cs'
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
