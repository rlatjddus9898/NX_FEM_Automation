"""Exercise the C# half of the production PANEL_NATIVE journal handoff.

Use the same two HEXA8 solids and ThinShell integer switch as the VB tests.
Simulate only the saved VB output here. The production C# journal itself
creates the offset skins, applies material properties, plans and verifies.
"""
from pathlib import Path
import vb_type_fixture

source = Path(__file__).with_name("test_null_shell.py")
setup = source.read_text(encoding="utf-8").split('swap("// CHECK_BODY", journal)', 1)[0]
exec(compile(setup, str(source), "exec"))
shim = vb_type_fixture.thin(vb_type_fixture.selection(shim, True))

# In this process there is never a Surface Coat creation in Properties.
swap('MonitorCoat.built!=1||MonitorCoat.committed!=1||MonitorCoat.destroyed!=1||',
     '!Harness.readingType||MonitorCoat.built!=0||MonitorCoat.committed!=0||')
swap('if(s=="NullShell")return phase=="Properties"?"True":"False";',
     'if(s=="NullShell")return phase=="Properties" && mode!="disabled"?"True":"False";')
swap('if(phase=="Properties")MonitorCoat.saved++;', r'''
 if(phase=="Properties"){
    Need(MeshManager.items.Count==6 && MonitorCoat.output==null,"inline core coat");
    Need(File.Exists("null-plan.tsv")==(mode!="disabled"),"plan not ready at FEM save");
    Need(MeshManager.items.All(e=>e.Mesh.ElementPropertyTable.mat!=null),"missing material at save");
    MonitorCoat.saved++;
 }
''')
start = shim.index('static void VerifyNull(){')
end = shim.index('static void Reopen(){', start)
shim = shim[:start] + r'''
static string Proof(int count){
 return "type\tfaces\tmeshes\tcollectors"+Environment.NewLine+"2D Null Shell\t"+count+"\t1\t1";
}
static void SavedVbOutput(){
 // Independently derive the exact external faces. Face indices 3 and 5 are
 // glued together even in the variant with distinct mating node labels.
 var faces=new Dictionary<string,Node[]>();
 foreach(var e in MeshManager.items.Where(e=>e.Shape=="Hex"))
    for(int i=0;i<6;i++){
       if(e.Label==1 && i==3 || e.Label==2 && i==5)continue;
       var face=e.GetCornerNodesOnFace(i);
       faces.Add(FaceKey(face),face);
    }
 var rows=File.ReadAllLines("null-plan.tsv",Encoding.UTF8);
 var expected=faces.Keys.ToArray();Array.Sort(expected,StringComparer.Ordinal);
 Need(rows.Length==10 && String.Join("|",rows)==String.Join("|",expected),
      "wrong, unsorted or duplicate face keys");
 Need(File.ReadAllBytes("null-plan.tsv")[0]!=(byte)0xef,"unexpected plan BOM");

 var shell=MonitorCoat.output=new Mesh{Name="Null Shell",savedType="QUAD Thin Shell",savedExport=true};
 shell.MeshCollector.Name="Null Shell";
 shell.MeshCollector.CollectorNeutralType="ThinShell";
 shell.MeshCollector.stored=1;
 foreach(string row in rows)
    MeshManager.items.Add(new FEElement{Label=MeshManager.next++,Shape="Quad",Mesh=shell,nodes=faces[row]});
 if(mode!="noReceipt")
    File.WriteAllText("null-shell-updated.tsv",Proof(mode=="badReceipt"?9:10),Encoding.UTF8);
 Reopen();
 if(mode=="badMaterial")
    MeshManager.items[0].Mesh.ElementPropertyTable.mat.Material.table.data["KZ"].RightHandSide="42";
}
''' + shim[end:]
save_types = shim[shim.index("namespace NXOpen {\n    public class BasePart"):]
shim = shim[:shim.index(' phase="Properties";\n bool onReopen=')] + r'''
 phase="Properties";
 Coating(false);
 Need(MonitorCoat.saved==1 && MonitorCoat.built==0 && MonitorCoat.committed==0 &&
      MonitorCoat.writes==0 && MonitorCoat.typeEdits==0 && MonitorCoat.preCreate==0,"invalid property stage");
 Need(File.ReadAllText("optics-set.txt")=="0,0,0" && !File.Exists("coatcheck.result") &&
      !File.Exists("null-shell-updated.tsv") && !File.Exists("null-shell-readback.tsv"),"premature proof");
 if(mode!="disabled")SavedVbOutput();
 bool accept=mode=="valid" || mode=="mated" || mode=="upperKey" || mode=="hiddenKey" || mode=="disabled";
 Exception failure=null;
 try{Coating(true);}catch(Exception ex){failure=ex;}
 Need(MonitorCoat.saved==1 && MonitorCoat.built==0 && MonitorCoat.committed==0 &&
      MonitorCoat.writes==0 && MonitorCoat.commits==0 && MonitorCoat.preCreate==0 &&
      MonitorCoat.unexpected==0,"readback changed FEM or used incorrect editor");
 Need(MonitorCoat.editors==MonitorCoat.disposed && MonitorCoat.typeEdits==MonitorCoat.typeClosed,"editor leak");
 if(accept){
    if(failure!=null)throw failure;
    Need(File.ReadAllText("coatcheck.result")=="PASS|2|2|2|3" &&
         File.ReadAllText("optics-read.txt")=="0,0,0","missing material proof");
    if(mode=="disabled"){
       Need(!File.Exists("null-plan.tsv") && !File.Exists("null-shell-readback.tsv") &&
            MonitorCoat.editors==0 && MonitorCoat.typeEdits==0 && MeshManager.items.Count==6,"coat was not disabled");
    }else{
       Need(File.ReadAllText("null-shell-readback.tsv")==Proof(10) && MonitorCoat.editors==1 &&
            MonitorCoat.typeEdits==1 && MeshManager.items.Count==16,"missing reopened coat proof");
       Need(MonitorCoat.output.ElementPropertyTable.mat==null,"core material assigned to Null Shell");
    }
 }else{
    Need(failure!=null && !File.Exists("coatcheck.result") && !File.Exists("null-shell-readback.tsv"),
         "invalid saved FEM accepted");
    if(mode=="reloadType" || mode=="reloadTwo" || mode=="reloadNoRead" || mode=="duplicateKey")
        Need(MonitorCoat.typeEdits==1 && MonitorCoat.editors==0,"did not inspect saved ThinShell type");
 }
 Console.WriteLine("PASS native handoff "+mode);
 }
}
'''
shim += save_types
swap("// CHECK_BODY", journal)
shim += "\nnamespace PanelCore {\n" + geometry[geometry.index("public struct P"):geometry.index("public class Frame")] + "\n}\n"
shim += nx[nx.index("// NX compiles this journal"):]
available = ["valid", "mated", "upperKey", "hiddenKey", "disabled", "reloadType", "reloadTwo",
             "reloadNoRead", "duplicateKey", "reloadMissing", "reloadDuplicate", "reloadDetached",
             "reloadExport", "reloadBadShape", "reloadShared", "badReceipt", "noReceipt", "badMaterial"]
modes = sys.argv[1:] or available
if set(modes) - set(available):
    sys.exit("Unknown native handoff fixture")
with tempfile.TemporaryDirectory() as directory:
    src = Path(directory) / "Probe.cs"
    src.write_text(shim, encoding="utf-8")
    exe = str(src.with_suffix(".exe"))
    subprocess.run(["mcs", "-langversion:5", "-define:PANEL_NATIVE,PANEL_LAYERS", "-out:" + exe, str(src)], check=True)
    for mode in modes:
        work = Path(directory) / mode
        work.mkdir()
        subprocess.run(["mono", exe, mode], cwd=work, check=True, timeout=60)
