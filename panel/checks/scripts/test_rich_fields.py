"""Synthetic NX table stress cases. Compile the actual panel journal with a test shim.

Keys carry literal controls and percent sequences. The mock rejects normalized keys,
and independent value checks detect writes to unrelated fields. No NX runtime needed.
"""
from pathlib import Path
import os
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]

def read(file):
    return (root / file).read_text(encoding="utf-8-sig")

def replace_once(text, old, new):
    if text.count(old) != 1:
        raise RuntimeError("Unexpected shim anchor: " + old[:60])
    return text.replace(old, new, 1)

def generate():
    shim = read("checks/scripts/CoatShim.cs")
    source = read(os.environ.get("COAT_SOURCE", "source/PanelCoat.txt"))
    geometry = read("source/Geometry.cs")
    nx = read("source/Nx.cs")
    # Use the regular two-sheet fixture and its mesh creation and load checks.
    # Replace only the mock properties, material factory and independent assertions.
    shim = replace_once(shim, " static void Main(string[] args){", " static void Main(string[] args){Environment.CurrentDirectory=args[1];")
    shim = shim[:shim.index(' phase="Properties";', shim.index(" static void Main("))]
    shim = replace_once(shim, ' public void SetBaseScalarWithDataPropertyValue(string k,double v,Unit u){',
                         ' public void SetBaseScalarWithDataPropertyValue(string k,double v,Unit u){if(!keys.Contains(k))throw new Exception("unknown key: "+k);')
    shim = replace_once(shim, 'k=="Material"?"PhysicalMaterial"', 'k==Harness.LinkKey?"PhysicalMaterial"')
    shim = replace_once(shim, 'public string GetPropertyDescriptorName(string k){return k;}',
                         r'''public string GetPropertyDescriptorName(string k){
        return Harness.mode=="descriptor"?"모델\tkey%09\r\nline 2\u0001\u2028\u2029":k;}''')
    shim = replace_once(shim, ' public void SetPhysicalMaterialPropertyValue(string k,Options opt){',
                         ' public void SetPhysicalMaterialPropertyValue(string k,Options opt){if(!keys.Contains(k))throw new Exception("unknown link");')
    start = shim.index(' t.keys.AddRange(new[]{"Thickness"')
    end = shim.index(' class MeshManager:', start)
    old_end = shim.index(' class Node{',start,end)
    shim = shim[:start] + r'''
 t.keys.AddRange(new[]{Harness.ThicknessKey,Harness.LinkKey,"MaterialCSYS","Solar Absorptivity","IR Emissivity"});
 if(Harness.mode=="descriptor")t.DescriptorNeutralName="shell\t3%0A\r\n새 줄";
 if(Harness.mode=="sameKey")t.keys.AddRange(t.keys.ToArray());
 if(Harness.Near){
   foreach(string name in new[]{"Coating Thickness","Insulation Thickness","Thickness Offset"}){
     t.keys.Add(name);Harness.Seed(t,name,"Length");
   }
 }
 if(Harness.Optics){
   foreach(string name in new[]{"Absorptivity","Emissivity"}){
     t.keys.Add(name);Harness.Seed(t,name,"");
   }
 }
 if(Harness.Reversed)t.keys.Reverse();
 }
 }
''' + shim[old_end:]
    start = shim.index(' var b=new MatBuilder();')
    end = shim.index(' return b;}',start)
    shim = shim[:start] + r'''
 var b=new MatBuilder();var t=b.ItemPropertyTable;
 bool core=k==PhysicalMaterial.Type.Orthotropic;
 t.keys.Add(Harness.CpKey);
 if(Harness.Tie){
   t.keys.AddRange(new[]{"Density A","Density B"});
   Harness.Seed(t,"Density A","Mass Density"); Harness.Seed(t,"Density B","Mass Density");
 }else t.keys.Add("MassDensity");
 t.keys.Add("ThermalConductivity");
 if(core)t.keys.AddRange(new[]{"ThermalConductivity2","ThermalConductivity3"});
 if(Harness.mode=="sameKey")t.keys.AddRange(t.keys.ToArray());
 if(Harness.mode=="descriptor"){
    t.DescriptorNeutralName="table\trow\r\n\u0007";
    Harness.Seed(t,Harness.CpKey,"Specific\tHeat\r\nJ/(kg*K) %09");
 }
 if(Harness.Noisy){
   // A large family of unrelated fields shares the same dimensions. None of
   // these are the material density, specific heat or principal conductivities.
   string[] measures={"Mass Density","Specific Heat","Thermal Conductivity"};
   for(int i=0;i<186;i++){
     string key="aux_"+i+"_entry";
     t.keys.Add(key);Harness.Seed(t,key,measures[i%3]);
   }
 }
 if(Harness.Reversed)t.keys.Reverse();
''' + shim[end:]
    shim = replace_once(shim, 'class Harness{', r'''class Harness{
 public static bool Near{get{return mode.StartsWith("shell");}}
 public static bool Noisy{get{return mode.StartsWith("units");}}
 public static bool Optics{get{return mode.StartsWith("optics");}}
 public static bool Tie{get{return mode.StartsWith("tie");}}
 public static bool Reversed{get{return mode.EndsWith("Reverse");}}
 public static string LinkKey{get{return mode=="link"?"Material\tSlot\r\n%0D":"Material";}}
 public static string ThicknessKey{get{return Near?"Shell Thickness":"Thickness";}}
 public static string CpKey{get{return mode=="key"?"Specific\tHeat\r\n":"SpecificHeat";}}
 public static void Seed(BasePropertyTable t,string key,string measure){
   t.data[key]=new Expression{RightHandSide="9876",Units=new Unit{Measure=measure}};
 }
 static int saves;
''')
    shim = replace_once(shim, ' static void Save(FemPart f){}', ' static void Save(FemPart f){if(phase=="Properties")saves++;}')
    shim += r'''
 phase="Properties";
 if(Tie){
   bool stopped=false;
   try{Coating(false);}catch(Exception){stopped=true;}
   Need(stopped && saves==0 && !File.Exists("coatcheck.result"),"unsafe ambiguous write");
   foreach(var e in MeshManager.items)Need(e.Mesh.ElementPropertyTable.mat==null,"density tie assigned");
   Need(File.Exists("panel-issues.txt"),"no ambiguity diagnostic");
   Console.WriteLine("PASS "+mode+" ambiguous density blocked without saving");return;
 }
 Coating(false);Coating(true);
 Need(saves==1 && File.ReadAllText("coatcheck.result")=="PASS|1|1|1|3","valid stage did not persist");
 int side=0;
 foreach(var e in MeshManager.items){
    var mesh=e.Mesh.ElementPropertyTable;
    Need(mesh.mat!=null && mesh.mat.Material!=null,"unbound");
    var t=mesh.mat.Material.table;
    Need(t.GetDoublePropertyValue("MassDensity")==new double[]{50,2700,2750}[side],"density");
    Need(t.GetDoublePropertyValue(CpKey)==new double[]{880,900,890}[side],"specific heat");
    Need(t.GetDoublePropertyValue("ThermalConductivity")==new double[]{1,167,123}[side],"K1");
    if(side==0){
       Need(t.GetDoublePropertyValue("ThermalConductivity2")==2 && t.GetDoublePropertyValue("ThermalConductivity3")==3,"K2/K3");
    }else{
       Need(mesh.GetDoublePropertyValue(ThicknessKey)==(side==1?.4:.6),"shell thickness");
    }
    if(Optics){
      Need(mesh.GetDoublePropertyValue("Absorptivity")==9876 && mesh.GetDoublePropertyValue("Emissivity")==9876,"wrong optical target");
      if(side==0)Need(!mesh.data.ContainsKey("Solar Absorptivity")&&!mesh.data.ContainsKey("IR Emissivity"),"unexpected core optics");
      else {
      Need(mesh.GetDoublePropertyValue("Solar Absorptivity")==new double[]{.3,.2,.4}[side],"solar alpha");
      Need(mesh.GetDoublePropertyValue("IR Emissivity")==new double[]{.5,.8,.7}[side],"IR emissivity");
      }
    }
    if(Near)foreach(string k in new[]{"Coating Thickness","Insulation Thickness","Thickness Offset"})
       Need(mesh.GetDoublePropertyValue(k)==9876,"wrote unrelated thickness: "+k);
    if(Noisy)for(int i=0;i<186;i++)Need(t.GetDoublePropertyValue("aux_"+i+"_entry")==9876,"changed an auxiliary scalar");
    side++;
 }
 Need(side==3,"all layers");
 Console.WriteLine("PASS "+mode+" exact target values and unmodified neighbors");
 }
}
'''
    shim = replace_once(shim, '// CHECK_BODY', source)
    shim += '\nnamespace PanelCore {\n' + geometry[geometry.index('public struct P'):geometry.index('public class Frame')] + '\n}\n'
    return shim + nx[nx.index('// NX compiles this journal'):]

def validate(folder, mode):
    for filename, width in (("thermal-fields.txt",8), ("thermal-fields-read.txt",8),
                            ("material-updated.tsv",12), ("material-readback.tsv",12)):
        rows=(folder / filename).read_text(encoding="utf-8-sig").splitlines()
        assert rows and all(len(row.split('\t'))==width for row in rows), "malformed "+filename
        assert not any(ord(c)<32 and c!='\t' for row in rows for c in row), "unescaped control in "+filename
        if filename.startswith('material-'):
            assert len(rows)==4, "missing mesh audit rows"
        if mode=='descriptor' and filename.startswith('thermal-'):
            payload='\n'.join(rows).upper()
            assert all(x in payload for x in ("%09","%0D","%0A","%2509","%U2028","%U2029")), "lossy field encoding"

def main():
    modes=('descriptor','key','link','sameKey','shell','shellReverse',
           'units','unitsReverse','optics','opticsReverse','tie','tieReverse')
    failures=[]
    with tempfile.TemporaryDirectory() as temp:
        temp=Path(temp)
        cs=temp / 'Rich.cs'
        exe=cs.with_suffix('.exe')
        cs.write_text(generate(),encoding='utf-8')
        subprocess.run(['mcs','-define:PANEL_LAYERS','-out:'+str(exe),str(cs)],check=True)
        for mode in modes:
            folder=temp/mode
            folder.mkdir()
            p=subprocess.run(['mono',str(exe),mode,str(folder.resolve())],cwd=folder,stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT,text=True,timeout=60)
            try:
                if p.returncode:
                    raise RuntimeError(p.stdout.split('Unhandled Exception:')[-1].split('  at ')[0].strip()[:600])
                if not mode.startswith('tie'):
                    validate(folder,mode)
                print(p.stdout.strip().splitlines()[-1],flush=True)
            except (AssertionError, RuntimeError, OSError) as e:
                print("FAIL",mode,e,flush=True)
                failures.append(mode)
    if failures:
        raise SystemExit("Failed fixtures: "+", ".join(failures))

if __name__=="__main__":
    main()
