"""Compile the actual ModuleCoat journal against PanelLab 0.54's NX doubles."""
from pathlib import Path
import subprocess,tempfile,sys,importlib.util
root=Path(__file__).resolve().parent
base=root/'reference'
# Reuse the original PanelLab synthetic optics APIs, setup and serialization.
fixture=(base/'test_shell_optics.py').read_text()
shim=(base/'CoatShim.cs').read_text()
def swap(a,b):
    global shim
    assert shim.count(a)==1,a
    shim=shim.replace(a,b)
exec(fixture[fixture.index('swap(" class PropertyTable'):fixture.index("shim = shim[:shim.index(")])
shim=shim[:shim.index(' static void Reject(')]
swap('class Session{','class SessionDummy{')
shim=shim.replace('public Session UpdateManager','public SessionDummy UpdateManager').replace('static Session session=new Session();','static SessionDummy session=new SessionDummy();')
swap('static FemPart part=new FemPart();','public static FemPart part=new FemPart();')
swap('static void Save(FemPart f)','public static void Save(FemPart f)')
swap('class FemPart{','''class FemPart{
 public bool IsFullyLoaded=true;
 public NXOpen.PartLoadStatus LoadFully(){return null;}
 public NXOpen.PartSaveStatus Save(NXOpen.BasePart.SaveComponents a,NXOpen.BasePart.CloseAfterSave b){
     Harness.Save(this);return null;
 }''')
swap('public static int next=100000;', '''public MeshCollector MeshCollectorClone(MeshCollector c){return new MeshCollector();}
 public void MoveMeshToNewCollector(Mesh m,bool b,MeshCollector old,MeshCollector dest){m.MeshCollector=dest;}
 public static int next=100000;''')
swap('Layer(0).mat.Material!=null','Layer(0).mat==null')
shim=shim.replace('k=="Enable Radiation"?"Boolean":','k=="Radiation Type"?"Integer":k=="Enable Radiation"?"Boolean":')
shim=shim.replace('if(k=="Radiation"){\n       if(v==1','if(k=="Radiation"||k=="Radiation Type"){\n       if(v==1')
shim=shim.replace('public void Commit(){}','public void Commit(){if(Harness.mode=="resetNested474")MeshManager.items[1].Mesh.MeshCollector.ElementPropertyTable.slots["Thermo-Optical Properties"].PropertyTable.SetIntegerPropertyValue("Radiation Type",3);if(Harness.mode=="reset472")MeshManager.items[1].Mesh.MeshCollector.ElementPropertyTable.SetIntegerPropertyValue("Radiation Type",3);}',1)

# Re-open nested thermo-optical setting groups with fresh NX-style tags.
swap('WriteScalars(w,kv.Value.PropertyTable);',r'''WriteScalars(w,kv.Value.PropertyTable);
                if(kv.Key==ControlGroup){
                    var child=kv.Value.PropertyTable;
                    w.Write(child.GetIntegerPropertyValue("Radiation Type"));
                    foreach(string name in new[]{Top,Bottom}){
                        var opt=child.slots[name];
                        w.Write(opt!=null);
                        if(opt!=null){w.Write(opt.Name??"");WriteScalars(w,opt.PropertyTable);}
                    }
                }''')
swap('t.Link(k,desc,item);',r'''if(k==ControlGroup && item!=null){
                var child=item.PropertyTable;
                child.keys.Add("Radiation Type");
                child.SetIntegerPropertyValue("Radiation Type",r.ReadInt32());
                foreach(string name in new[]{Top,Bottom}){
                    if(!child.slots.ContainsKey(name))child.Link(name,Advanced,null);
                    if(r.ReadBoolean()){
                        var opt=TypedCard(Advanced);opt.Name=r.ReadString();
                        ReadScalars(r,opt.PropertyTable);child.slots[name]=opt;
                    }
                }
             }
             t.Link(k,desc,item);''')
shim=shim.replace('Harness.mode=="unknownRad"||Harness.mode=="radIndex"','Harness.mode=="unknownRad"||Harness.mode=="radIndex"||Harness.mode=="opaque474"')
swap('if(key!="Radiation" || Harness.mode=="unknownRad")','if(key!="Radiation" || Harness.mode=="unknownRad" || Harness.mode=="opaque474")')
swap('if(k=="Radiation"||k=="Radiation Type"){',r'''if(k=="Radiation" && Harness.mode=="opaque474"){
        var t=(PropertyTable)this;
        t.descriptors["Top Optical Property"]=v==3||v==2?Harness.Advanced:"";
        t.descriptors["Bottom Optical Property"]=v==3||v==1?Harness.Advanced:"";
        return;
    }
    if(k=="Radiation"||k=="Radiation Type"){''')
swap('throw new Exception("unexpected card descriptor, solver or name");','throw new NXException();')
shim+=r'''
 const string ControlGroup="Thermo-Optical Properties";
 static string scope="Thermal";
 static bool Run(string phaseName){
    File.Delete(phaseName+".ok");File.Delete(phaseName+".error");
    File.WriteAllLines("job.ini",new[]{"Phase="+phaseName,"Target=T.fem","WorkPart=cad","Nonce=OK",
    "Layer0="+Val("Layer0"),"Layer1="+Val("Layer1"),"Layer2="+Val("Layer2"),"Name0=NONE","Name1="+Val("Name1"),"Name2="+Val("Name2")});
    if(mode=="sameAl")
       File.WriteAllLines("job.ini",new[]{"Phase="+phaseName,"Target=T.fem","WorkPart=cad","Nonce=OK","Layer0="+Val("Layer0"),"Layer1=1,2700,896,167,167,167,0.2,0.05","Layer2=1,2700,896,167,167,167,0.2,0.05","Name0=","Name1=AL6061-T6","Name2=AL6061-T6"});
    File.AppendAllText("job.ini","Scope="+scope+Environment.NewLine);
    ModuleCoat.Main(new string[0]);
    if(File.Exists(phaseName+".error")){
       Console.WriteLine(File.ReadAllText(phaseName+".error"));return false;
    }
    return File.Exists(phaseName+".ok");
 }
 static void Main(string[] args){
    Environment.CurrentDirectory=args[1];string test=args[0];mode=test;
    if(test=="bottom")mode="directSides";
    if(test=="one"||test=="mixed"||test=="rType"||test=="twoRoots"||test=="lostAlpha")mode="direct";
    bool nested=test=="resetNested474"||test=="nested474"||test=="lostNested474";
    bool opaque=test=="numeric474"||test=="wrongProof474"||test=="noMarker474";
    if(nested||opaque||test=="both475")mode="direct";
    for(int i=0;i<3;i++)MeshManager.items.Add(new FEElement{Label=i+1,Mesh=new Mesh(),Shape="Quad"});
    phase="Properties";Setup();
    var labels=new List<string>{"2\tBOX\t"+(test=="bottom"?"BOTTOM":"TOP")};
    if(test!="one")labels.Add("3\tFOOT\tTOP");
    if(test=="mixed"){
       var c=MeshManager.items[1].Mesh.MeshCollector;
       c.ElementPropertyTable=new PropertyTable();MeshManager.items[2].Mesh.MeshCollector=c;
    }
    if(test=="twoRoots"||test=="rType"){
       var m=MeshManager.items[1].Mesh;
       var c=m.MeshCollector;
       var b=c.settings=new PropertyTable();
       var t=Layer(1);t.keys.Remove(Alpha);t.keys.Remove(Eps);
       if(test=="rType")b.keys.Add("Radiation Type");
       else {b.Link(Infrared,Desc,Card(Eps));t.Link(Sun,Desc,Card(Alpha));}
    }
    if(test=="reset472"){
       var c=MeshManager.items[1].Mesh.MeshCollector;
       c.settings=new PropertyTable();
       c.settings.keys.Add("Radiation Type");
       c.ElementPropertyTable.keys.Add("Radiation Type");
    }
    if(nested||opaque)for(int i=1;i<=2;i++){
        var t=Layer(i);
        t.keys.Remove(Alpha);t.keys.Remove(Eps);
        if(nested){
            var container=new ModelingObjectPropertyTable();
            container.Name="preserve";
            var child=container.PropertyTable;
            child.DescriptorNeutralName=ControlGroup;
            child.keys.Add("Radiation Type");
            child.SetIntegerPropertyValue("Radiation Type",3);
            child.Link(Top,Advanced,null);
            child.Link(Bottom,Advanced,Card());
            t.Link(ControlGroup,ControlGroup,container);
        }else{
            mode="opaque474";
            t.keys.Add("Radiation");
            t.Link(Top,Advanced,null);
            t.Link(Bottom,Advanced,Card());
            t.SetIntegerPropertyValue("Radiation",3);
        }
    }
    if(test=="resetNested474"){
        mode=test;
        var editor=MeshManager.items[1].Mesh.MeshCollector.settings=new PropertyTable();
        editor.keys.Add("Radiation Type");
    }
    if(test=="both475"){
       labels[0]="2\tBOX\tMIXED";labels[1]="3\tFOOT\tBOTTOM";
       for(int i=1;i<=2;i++){
          var t=Layer(i);t.keys.Add("Radiation Type");t.SetIntegerPropertyValue("Radiation Type",3);
       }
    }
    File.WriteAllLines("module-labels.tsv",labels);
    if(opaque){
       string wd=Directory.GetCurrentDirectory();
       Directory.CreateDirectory("optnative");
       File.Copy("module-labels.tsv","optnative/module-labels.tsv");
       try{
           Directory.SetCurrentDirectory(Path.Combine(wd,"optnative"));
           Need(Run("Native"),"native probe failed");
           string file="radiation-top.tsv";
           Need(File.Exists(file),"no side proof "+File.ReadAllText("nx.log"));
           string obs=File.ReadAllText(file);
           Need(obs.Contains("BOX\t") && obs.Contains("FOOT\t"),"missing region "+obs+" "+File.ReadAllText("nx.log"));
           if(test=="wrongProof474")File.WriteAllText(file,obs.Replace("Radiation","Missing"));
           if(test=="noMarker474")File.Delete("Native.ok");
       }finally{Directory.SetCurrentDirectory(wd);}
       for(int j=1;j<=2;j++)Layer(j).SetIntegerPropertyValue("Radiation",3);
    }
    bool ok=Run("Apply");
    if(test=="uncloneable"||test=="dropLink"||test=="dropValue"){
       Need(!ok,"accepted dropped write");
       if(test.StartsWith("drop"))Need(dropped,"did not reach write");
    }else{
       Need(ok,"apply failed");
       if(test=="wrongProof474"||test=="noMarker474"||test=="materialOnly"||test=="uncloneable"||test=="basicOnly"||test=="unknownRad"){
          Need(File.ReadAllText("optics-set.txt")!="0,0,0","missing not reported");
       }else if(test=="bottom"){
          Need(Layer(1).GetDoublePropertyValue("Top "+Alpha)==0.2 && Layer(1).GetDoublePropertyValue("Bottom "+Alpha)==0.91,"negative normal");
       }else if(test=="mixed"){
          Need(MeshManager.items[1].Mesh.MeshCollector.Tag!=MeshManager.items[2].Mesh.MeshCollector.Tag,"not separated");
       }else if(test=="twoRoots"){
          Need(Layer(1).slots[Sun].PropertyTable.GetDoublePropertyValue(Alpha)==0.2,"collector solar missing");
          Need(MeshManager.items[1].Mesh.MeshCollector.settings.slots[Infrared].PropertyTable.GetDoublePropertyValue(Eps)==0.8,"builder IR missing");
       }else if(test=="rType"){
          var b=MeshManager.items[1].Mesh.MeshCollector.settings;
          Need(b.GetIntegerPropertyValue("Radiation Type")==1 && b.slots[Top].PropertyTable.GetDoublePropertyValue(Alpha)==0.2,"type 1");
       }else if(test=="both475"){
          for(int i=1;i<=2;i++)Need(Layer(i).GetIntegerPropertyValue("Radiation Type")==1 && Layer(i).slots[Top].Name=="Aluminium","Top link");
       }else if(test=="one"){
          Need(Layer(1).GetDoublePropertyValue(Alpha)==0.2 && Layer(2).mat==null,"box only");
       }else if(test=="reset472"){
          Need(Layer(1).GetIntegerPropertyValue("Radiation Type")==1,"collector reset after commit");
       }else if(test=="sameAl"){
          Need(Layer(1).mat.Material.Tag==Layer(2).mat.Material.Tag,"material duplication");
          Need(Layer(1).slots[Slot].Tag!=Layer(2).slots[Slot].Tag,"optical cards shared");
       }else if(nested){
          for(int i=1;i<=2;i++){
              var group=Layer(i).slots[ControlGroup];
              Need(group.Name=="preserve","lost settings group");
              var child=group.PropertyTable;
              Need(child.GetIntegerPropertyValue("Radiation Type")==1,"group side");
              Need(child.slots[Top].Name=="Aluminium","wrong linked name");
              Need(child.slots[Bottom].PropertyTable.GetDoublePropertyValue(Alpha)==.91,"inward edited");
          }
       }else if(opaque){
          Need(Layer(1).GetIntegerPropertyValue("Radiation")==2,"generic menu must use observed 2");
          Need(Layer(1).slots[Top].PropertyTable.GetDoublePropertyValue(Alpha)==.2,"outer reference missing");
       }else Verify(false);
       Reopen();
       if(test=="lostNested474")Layer(2).slots[ControlGroup].PropertyTable.slots[Top]=null;
       bool bad=test=="reset472"||test=="lostNested474"||test=="corrupt"||test=="lostLink"||test=="lostAlpha";
       if(test=="corrupt")Layer(2).slots[Slot].PropertyTable.SetDoublePropertyValue(Eps,0.111);
       if(test=="lostAlpha")Layer(1).SetDoublePropertyValue(Alpha,0.19);
       if(test=="lostLink")Layer(2).slots[Slot]=null;
       Need(Run("Check")!=bad,"readback result");
       if(test=="reset472")Need(File.ReadAllText("Check.error").Contains("광학 카드 연결 경로 변경"),"changed path not detected");
    }
    Console.WriteLine("PASS "+test);
 }
}
namespace NXOpen{
 class BasePart{public enum SaveComponents{False} public enum CloseAfterSave{False}}
 class PartLoadStatus:IDisposable{public void Dispose(){}}
 class PartSaveStatus:IDisposable{public int NumberUnsavedParts=0,NumberUnsavedObjects=0;public void Dispose(){}}
 class Session{
    public static Session GetSession(){return new Session();}
    public Session Parts{get{return this;}}
    public object OpenBaseDisplay(string p,out PartLoadStatus status){
       status=null;Harness.part.FullPath=p;Harness.part.AssociatedCadPart=null;return Harness.part;
    }
 }
}
'''
shim+='\nnamespace PanelCore {\n'+(base/'P.inc').read_text()+'\n}\n'
modes='direct linked split empty shared directLinked directEmpty twoSided emptyTop dropLink corrupt directSides sharedSides lostLink dropValue materialOnly activate upgrade basicOnly unknownRad booleanRad uncloneable catalog radIndex bottom one mixed rType twoRoots lostAlpha sameAl reset472 both475 nested474 lostNested474 numeric474 wrongProof474 noMarker474'.split()
failed=[]
spec=importlib.util.spec_from_file_location("nx",root/"source/NX_Module.py")
nx=importlib.util.module_from_spec(spec);spec.loader.exec_module(nx)
assert nx._PANEL_COAT==(root/"source/ModuleCoat.cs").read_text()
with tempfile.TemporaryDirectory() as d:
    d=Path(d)
    (d/'Shim.cs').write_text(shim)
    (d/'Journal.cs').write_text('using Tag=System.Int32;\n'+(root/'source/ModuleCoat.cs').read_text().replace('__MODULE_JOB__','.'))
    exe=str(d/'Check.exe')
    subprocess.run(['mcs','-main:Harness','-out:'+exe,str(d/'Shim.cs'),str(d/'Journal.cs')],check=True)
    for test in sys.argv[1:] or modes:
        t=d/test;t.mkdir()
        p=subprocess.run(['mono',exe,test,str(t)],cwd=t,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=20)
        if p.returncode:
            print('FAIL',test,p.stdout[:750]);failed.append(test)
        else:
            if test=='sameAl':
                config={z:dict(name='AL6061-T6',t=1,rho=2700,cp=896,k=167,alpha=.2,epsilon=.05) for z in ['BOX','FOOT']}
                result=nx._panel_readback(t,{2:('BOX','TOP'),3:('FOOT','TOP')},config)
                assert len(result.splitlines())==3 and result.count('AL6061-T6')==2
            print('PASS',test)
if failed:sys.exit('failed '+str(failed))
