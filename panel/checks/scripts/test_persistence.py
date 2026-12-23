"""Additional journal integration checks, no NX runtime required.
Run python3 checks/scripts/test_persistence.py with mcs and mono on PATH.
The fake database below models effective per-mesh override precedence, linked
collector tables and a disk round trip. It is not a reader/writer for actual FEM files.
"""
import os, subprocess, sys, tempfile
from pathlib import Path
here=Path(__file__).resolve().parent
base=here.parents[1] if (here.parents[1]/"source"/"PanelCoat.txt").exists() else here.parents[1]/"repo"/"panel"
def read(path):
    return (base/path).read_text(encoding="utf-8-sig")
j=read('source/Nx.cs')
g=read('source/Geometry.cs')
def getfile(key,path):
    return Path(os.environ[key]).read_text(encoding="utf-8-sig") if key in os.environ else read(path)
body=getfile("COAT_SOURCE","source/PanelCoat.txt")
h=getfile("COAT_SHIM","checks/scripts/CoatShim.cs")
def swap(a,b):
    global h
    if h.count(a)!=1:raise RuntimeError(f"fixture anchor did not match once: {a!r}")
    h=h.replace(a,b)
def section(a,b,txt):
    global h
    start=h.index(a)
    end=h.index(b,start)
    h=h[:start]+txt+h[end:]
# Model different tables for Collector and Mesh. The names below are synthetic.
# Assign a fresh material options object on each read to avoid aliasing.
section(' class PhysicalPropertyTable', ' class Node{',r'''
 class PhysicalPropertyTable:NamedPropertyTable{}
 class NamedPropertyTable:Obj{
  public PropertyTable PropertyTable=new PropertyTable();
  public static PhysicalPropertyTable Create(string descriptor){
    var item=new PhysicalPropertyTable();var t=item.PropertyTable;
    t.DescriptorNeutralName=descriptor;
    t.keys.AddRange(new[]{"Material","Solar Absorptivity","IR Emissivity"});
    if(descriptor=="Solid Section"){t.keys.Add("MaterialCSYS");}
    else if(descriptor=="Shell Section"){t.keys.Add("Shell Thickness");}
    else throw new Exception("Unrecognized test descriptor "+descriptor);
    return item;
  }
 }
 class PropertyTable:BasePropertyTable{
  public NamedPropertyTable nested;
  public string link="";
  public NamedPropertyTable[] GetNamedPropertyTableArrayPropertyValue(string key){return new[]{nested};}
  public object GetReferencePropertyValue(string key){return nested;}
  public string GetPropertyType(string k){
    if(!keys.Contains(k))throw new Exception("wrong table for "+k);
    if(link!="" && k=="Physical Property")return "NamedPropertyTable";
    if(k=="Material")return Harness.mode=="baseMaterial"&&DescriptorNeutralName.EndsWith("Section")?"Material":"PhysicalMaterial";
    if(k=="MaterialCSYS")return "CoordinateSystem";
    return GetBasePropertyType(k);
  }
  public Options mat=new Options{MaterialInherited=true}; public CS cs;
  public string GetPropertyDescriptorName(string k){return k=="Physical Property"?link:k;}
  public void SetPhysicalMaterialPropertyValue(string k,Options opt){
    if(Harness.mode=="getterFallback")throw new NXException();
    if(Harness.mode=="dropWrite"&&DescriptorNeutralName=="Solid Section")return;
    if(GetPropertyType(k)!="PhysicalMaterial")throw new Exception("invalid material assignment");
    mat=new Options{MaterialInherited=opt.MaterialInherited,Material=opt.Material};
  }
  public Options GetPhysicalMaterialPropertyValue(string k){
    if(Harness.mode=="getterFallback")throw new NXException();
    if(GetPropertyType(k)!="PhysicalMaterial")throw new Exception("invalid material read");
    return new Options{MaterialInherited=mat.MaterialInherited,Material=mat.Material};
  }
  public override void GetMaterialPropertyValue(string k,out bool inherited,out PhysicalMaterial value){
    if(Harness.mode!="getterFallback"&&GetPropertyType(k)!="Material")throw new Exception("wrong base material getter");
    inherited=mat.MaterialInherited;value=mat.Material;
  }
  public override void SetMaterialPropertyValue(string k,bool inherited,PhysicalMaterial value){
    if(Harness.mode!="getterFallback"&&GetPropertyType(k)!="Material")throw new Exception("wrong base material setter");
    mat=new Options{MaterialInherited=inherited,Material=value};
  }
  public CS GetCoordinateSystemPropertyValue(string k){return cs;}
  public void SetCoordinateSystemPropertyValue(string k,CS v){cs=v;}
  public NamedPropertyTable GetNamedPropertyTablePropertyValue(string k){return nested;}
  public void SetNamedPropertyTablePropertyValue(string k,NamedPropertyTable n){
    if(GetPropertyType(k)!="NamedPropertyTable" || n.PropertyTable.DescriptorNeutralName!=link)throw new Exception("invalid named table assignment");nested=n;
  }
 }
 class MeshCollector:Obj{
  public string CollectorNeutralType="mock";
  public PropertyTable ElementPropertyTable=new PropertyTable(),settings;
 }
 class MeshCollectorBuilder{
  public MeshCollector owner;
  public PropertyTable PropertyTable;
  public void Commit(){owner.settings=Harness.Copy(PropertyTable);}
  public bool Validate(){return true;}
  public void Destroy(){}
 }
 class Mesh:Obj{
  public MeshCollector MeshCollector=new MeshCollector();
  public PropertyTable ElementPropertyTable=new PropertyTable();
 }
''')
swap('public MeshCollectorBuilder CreateCollectorBuilder(MeshCollector c,string type){return c.settings==null?null:new MeshCollectorBuilder{PropertyTable=c.settings};}',
     'public MeshCollectorBuilder CreateCollectorBuilder(MeshCollector c,string type){return c.settings==null?null:new MeshCollectorBuilder{owner=c,PropertyTable=Harness.Copy(c.settings)};}')
swap('public PhysicalPropertyTable CopyPhysicalPropertyTable(PhysicalPropertyTable p){throw new NotSupportedException();}',
     'public PhysicalPropertyTable CopyPhysicalPropertyTable(PhysicalPropertyTable p){Harness.copies++;return new PhysicalPropertyTable{PropertyTable=Harness.Copy(p.PropertyTable)};}')
swap('public NamedPropertyTable CreatePhysicalPropertyTable(string a,string b,string c,string d,int i){throw new Exception();}',
     'public NamedPropertyTable CreatePhysicalPropertyTable(string a,string b,string c,string d,int i){return NamedPropertyTable.Create(a);}')
# Distinct material values for each side and isotropic versus orthotropic data.
section(' var b=new MatBuilder();',' return b;}',r'''
 var b=new MatBuilder();
 var t=b.ItemPropertyTable;t.DescriptorNeutralName=k.ToString();
 t.keys.AddRange(new[]{"MassDensity","SpecificHeat","ThermalConductivity"});
 if(k==PhysicalMaterial.Type.Orthotropic)t.keys.AddRange(new[]{"ThermalConductivityY","ThermalConductivityZ"});
''')
swap(' static void Save(FemPart f){}',r'''
 // Serialize to a test-only file and replace every material, mesh and collector
 // from scratch. Never serialize application-defined CLR objects or evaluate data.
 static void StoreBase(BinaryWriter w,BasePropertyTable t){
   w.Write(t.DescriptorNeutralName);
   w.Write(t.keys.Count);foreach(var k in t.keys)w.Write(k);
   w.Write(t.data.Count);
   foreach(var entry in t.data){
     w.Write(entry.Key);w.Write(entry.Value.RightHandSide);
     w.Write(entry.Value.Units==null?"":entry.Value.Units.TypeName);
   }
 }
 static void LoadBase(BinaryReader r,BasePropertyTable t){
   t.DescriptorNeutralName=r.ReadString();
   int n=r.ReadInt32();while(n-->0)t.keys.Add(r.ReadString());
   n=r.ReadInt32();while(n-->0){
     var key=r.ReadString();var v=r.ReadString();var u=r.ReadString();
     t.data.Add(key,new Expression{RightHandSide=v,Units=u==""?null:new Unit{TypeName=u}});
   }
 }
 static void Store(BinaryWriter w,PropertyTable t){
   StoreBase(w,t);w.Write(t.link);w.Write(t.mat.MaterialInherited);
   w.Write(t.mat.Material!=null);
   if(t.mat.Material!=null){w.Write(t.mat.Material.Name);StoreBase(w,t.mat.Material.table);}
   w.Write(t.cs!=null);if(t.cs!=null){w.Write(t.cs.Xx);w.Write(t.cs.Xy);w.Write(t.cs.Xz);w.Write(t.cs.Yx);w.Write(t.cs.Yy);w.Write(t.cs.Yz);}
   w.Write(t.nested!=null);if(t.nested!=null)Store(w,t.nested.PropertyTable);
 }
 static PropertyTable Load(BinaryReader r){
   var t=new PropertyTable();LoadBase(r,t);t.link=r.ReadString();t.mat.MaterialInherited=r.ReadBoolean();
   if(r.ReadBoolean()){
     var mat=new PhysicalMaterial{Name=r.ReadString(),table=new BasePropertyTable()};
     LoadBase(r,mat.table);t.mat.Material=mat;
   }
   if(r.ReadBoolean())t.cs=new CS{Xx=r.ReadDouble(),Xy=r.ReadDouble(),Xz=r.ReadDouble(),Yx=r.ReadDouble(),Yy=r.ReadDouble(),Yz=r.ReadDouble()};
   if(r.ReadBoolean())t.nested=new PhysicalPropertyTable{PropertyTable=Load(r)};
   return t;
 }
 public static int copies;
 public static PropertyTable Copy(PropertyTable t){
   using(var m=new MemoryStream()){
     var w=new BinaryWriter(m);Store(w,t);w.Flush();m.Position=0;
     using(var r=new BinaryReader(m))return Load(r);
   }
 }
 static void Save(FemPart f){
   if(phase!="Properties")return;
   using(var w=new BinaryWriter(File.Create("test-model.bin"))){
     foreach(var e in MeshManager.items){
       var c=e.Mesh.MeshCollector;Store(w,e.Mesh.ElementPropertyTable);Store(w,c.ElementPropertyTable);
       w.Write(c.CollectorNeutralType);w.Write(c.Name);w.Write(c.settings!=null);if(c.settings!=null)Store(w,c.settings);
     }
   }
 }
 static void Reopen(){
   part=new FemPart();
   using(var r=new BinaryReader(File.OpenRead("test-model.bin"))){
     foreach(var e in MeshManager.items){
       int before=e.Mesh.Tag;
       e.Mesh=new Mesh();
       e.Mesh.ElementPropertyTable=Load(r);e.Mesh.MeshCollector.ElementPropertyTable=Load(r);
       e.Mesh.MeshCollector.CollectorNeutralType=r.ReadString();e.Mesh.MeshCollector.Name=r.ReadString();
       if(r.ReadBoolean())e.Mesh.MeshCollector.settings=Load(r);
       Need(before!=e.Mesh.Tag,"fixture error, reused mesh");
     }
   }
 }
 static Options OldOverride(){
   return new Options{MaterialInherited=false,Material=new PhysicalMaterial{Name="STALE",table=new BasePropertyTable()}};
 }
 static void Setup(){
   int i=0;foreach(var e in MeshManager.items){
     var c=e.Mesh.MeshCollector;c.CollectorNeutralType=i==0?"Solid":"ThinShell";
     if(mode.StartsWith("builder")||mode=="baseMaterial")c.settings=new PropertyTable();
     var root=c.settings??c.ElementPropertyTable;
     var local=e.Mesh.ElementPropertyTable;
     root.DescriptorNeutralName="Collector";
     local.DescriptorNeutralName="Element";
     root.keys.Add("Physical Property");
     root.link=(i==0)?"Solid Section":"Shell Section";
     if(mode!="empty" && mode!="builderEmpty")root.nested=NamedPropertyTable.Create(root.link);
     if(mode=="shared" && i==2)root.nested=MeshManager.items[1].Mesh.MeshCollector.ElementPropertyTable.nested;
     local.keys.Add("Material");
     if(mode=="override"||mode=="builderOverride")local.mat=OldOverride();
     i++;
   }
 }
 static void IndependentlyVerify(){
   var owners=new Dictionary<Tag,bool>();
   string[] names={"CORE","UPPER","LOWER"};
   string[] collectorNames={Val("Name0"),"facesheet_upper","facesheet_lower"};
   int i=0;
   foreach(var e in MeshManager.items){
     var coll=e.Mesh.MeshCollector;owners.Add(coll.Tag,true);
     var root=coll.settings??coll.ElementPropertyTable;
     Need(root.nested!=null,"collector section absent "+names[i]);
     var t=root.nested.PropertyTable;
     var local=e.Mesh.ElementPropertyTable.mat;
     var parent=t.mat;
     var mat=local.MaterialInherited?parent.Material:local.Material;
     Need(coll.Name==collectorNames[i],"collector name stale "+names[i]);
     Need(mat!=null&&mat.Name==Val("Name"+i),"effective material stale "+names[i]);
     Need(parent.Material!=null&&!parent.MaterialInherited&&parent.Material.Name==mat.Name,"section material stale "+names[i]);
     var vals=Val("Layer"+i).Split(',');
     foreach(var link in new[]{parent.Material,mat}){
       var data=link.table;
       CheckScalar(data,"MassDensity",vals[1],true);CheckScalar(data,"SpecificHeat",vals[2],true);CheckScalar(data,"ThermalConductivity",vals[3],true);
       if(i==0){
         CheckScalar(data,"ThermalConductivityY",vals[4],true);CheckScalar(data,"ThermalConductivityZ",vals[5],true);
         Need(t.cs!=null&&t.cs.Xy==1&&t.cs.Yz==1,"rotated core orientation missing");
       }else CheckScalar(t,"Shell Thickness",vals[0],true);
     }
     if(i==0)Need(!t.data.ContainsKey("Solar Absorptivity")&&!t.data.ContainsKey("IR Emissivity"),"unexpected core optics");
     else{CheckScalar(t,"Solar Absorptivity",vals[6],false);CheckScalar(t,"IR Emissivity",vals[7],false);}
     i++;
   }
   Need(owners.Count==3,"unexpected collector count");
 }
 static void CheckScalar(BasePropertyTable t,string key,string value,bool unit){
   Need(t.data.ContainsKey(key)&&Math.Abs(double.Parse(t.data[key].RightHandSide)-double.Parse(value))<1e-10,"bad persisted value "+key);
   Need(!unit||t.data[key].Units!=null,"no persisted unit "+key);
 }
''')
# Override only the end of the original test harness.
h=h[:h.index(' phase="Properties";',h.index(' static void Main('))]+r'''
 phase="Properties";
 Setup();
 if(mode=="dropWrite"){
   try{Coating(false);}catch(Exception ex){
     Need(!File.Exists("test-model.bin")&&ex.Message.Contains("CORE"),"expected a core material error before Save");
     Console.WriteLine("PASS rejected silent collector write before save");return;
   }
   throw new Exception("dropped collector material saved");
 }
 Coating(false);
 if(mode=="shared"){
   Need(copies>0 && MeshManager.items[1].Mesh.MeshCollector.ElementPropertyTable.nested.Tag!=MeshManager.items[2].Mesh.MeshCollector.ElementPropertyTable.nested.Tag,"shared section not split");
 }
 Reopen();IndependentlyVerify();
 if(mode=="corruptThickness")MeshManager.items[2].Mesh.MeshCollector.ElementPropertyTable.nested.PropertyTable.data["Shell Thickness"].RightHandSide="7";
 if(mode=="corruptOverride")MeshManager.items[1].Mesh.ElementPropertyTable.mat=OldOverride();
 if(mode=="corruptKz")MeshManager.items[0].Mesh.MeshCollector.ElementPropertyTable.nested.PropertyTable.mat.Material.table.data["ThermalConductivityZ"].RightHandSide="88";
 if(mode.StartsWith("corrupt")){
   try{Coating(true);}catch(Exception ex){
     Need(!File.Exists("coatcheck.result"),"false success for corrupt save");
     Console.WriteLine("PASS rejected "+mode+" after fresh load: "+ex.Message.Split('\n')[0]);return;
   }
   throw new Exception("corrupt save accepted "+mode);
 }
 Coating(true);IndependentlyVerify();
 Need(File.ReadAllText("coatcheck.result")=="PASS|1|1|1|3","no verification result");
 Console.WriteLine("PASS independent round trip "+mode+" HEX+2 QUAD materials, axes, distinct thickness and optics");
 }
}
'''
swap('// CHECK_BODY',body)
h+='\nnamespace PanelCore {\n'+g[g.index('public struct P'):g.index('public class Frame')]+'\n}\n'
h+=j[j.index('// NX compiles this journal'):]
available=["inherited","override","empty","shared","builder","builderOverride","builderEmpty","baseMaterial","getterFallback","dropWrite","corruptThickness","corruptOverride","corruptKz"]
modes=sys.argv[1:] or available
if set(modes)-set(available):sys.exit("Unknown persistence test requested")
failed=[]
with tempfile.TemporaryDirectory(dir=here) as d:
    src=Path(d)/"Probe.cs"
    src.write_text(h)
    subprocess.run(['mcs','-define:PANEL_LAYERS','-out:'+str(src.with_suffix('.exe')),str(src)],check=True)
    for mode in modes:
        work=Path(d)/mode
        work.mkdir()
        proc=subprocess.run(['mono',str(src.with_suffix('.exe')),mode],cwd=work,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        if proc.returncode:
            failed.append(mode)
            print('FAIL',mode,proc.stdout.split("Unhandled Exception:")[-1].split("  at ")[0].strip(),flush=True)
        else:print(proc.stdout.strip().splitlines()[-1],flush=True)
if failed:sys.exit('Failed fixtures: '+', '.join(failed))
