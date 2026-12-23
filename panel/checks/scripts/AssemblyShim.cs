// Independent NXOpen test double. No PRT, FEM or AFM format code.
using System;
using System.Linq;
using System.IO;
using System.Reflection;
using System.Collections.Generic;
using NXOpen.CAE;
using NXOpen.Assemblies;
class TestAssembly
{
    public static string Fault, Master, Root;
    public static int Creates, Saves, Maps, Updates, Reads;
    public static void Need(bool condition){if(!condition)throw new Exception("fixture assertion");}
    public static int Main(string[] args)
    {
        Master=args[1];Root=Path.GetDirectoryName(Master);Fault=args[2];
        Assembly.LoadFile(args[0]).GetType("PanelAssembly").GetMethod("Main").Invoke(null,null);
        var opts=NXOpen.Session.GetSession().Parts.LoadOptions;
        Need(opts.AbortOnFailure && opts.AllowSubstitution && opts.ComponentsToLoad==NXOpen.LoadOptions.LoadComponents.None &&
             opts.PartLoadOption==NXOpen.LoadOptions.LoadOption.Default && opts.ComponentLoadMethod==NXOpen.LoadOptions.LoadMethod.AsSaved);
        if(Fault=="ok")Need(Creates==1 && Saves==1 && Maps==3 && Updates==1 && Reads==0);
        if(Fault=="verify")Need(Creates==0 && Saves==0 && Maps==0 && Updates==0 && Reads==1);
        Console.WriteLine("Counts "+Creates+"/"+Saves+"/"+Maps+"/"+Updates+"/"+Reads);
        return 0;
    }
}
namespace NXOpen
{
 public class NXException:Exception{public int ErrorCode=906;}
 public class PartLoadStatus:IDisposable
 {
    public int NumberUnloadedParts {get{return 1;}}
    public int GetStatus(int i){return TestAssembly.Fault=="corrupt"?906:641044;}
    public string GetPartName(int i){return "INSERT.prt";}
    public string GetStatusDescription(int i){return "load";}
    public void Dispose(){}
 }
 public class PartSaveStatus:IDisposable
 {
    public int NumberUnsavedParts=0,NumberUnsavedObjects=TestAssembly.Fault=="unsaved"?1:0;
    public void Dispose(){}
 }
 public class LoadOptions
 {
    public enum LoadMethod{AsSaved,SearchDirectories}
    public enum LoadComponents{None,All}
    public enum LoadOption{Default,FullyLoad}
    public bool AbortOnFailure=true,AllowSubstitution=true;
    public LoadMethod ComponentLoadMethod;
    public LoadComponents ComponentsToLoad;
    public LoadOption PartLoadOption;
    string[] search=new string[0];
    public void SetSearchDirectories(string[] paths,bool[] deep){search=paths;}
    public void GetSearchDirectories(out string[] paths,out bool[] deep){paths=search;deep=new bool[paths.Length];}
    public void Verify(){
        TestAssembly.Need(search.Length==1 && search[0]==TestAssembly.Root && !AbortOnFailure && !AllowSubstitution &&
            ComponentLoadMethod==LoadMethod.SearchDirectories && ComponentsToLoad==LoadComponents.All && PartLoadOption==LoadOption.FullyLoad);
    }
 }
 public class Session
 {
    public enum MarkVisibility{Invisible}
    public PartCollection Parts=new PartCollection();
    public Update UpdateManager=new Update();
    static Session current=new Session();
    public static Session GetSession(){return current;}
    public int SetUndoMark(MarkVisibility m,string s){return 93;}
 }
 public class Update{public int DoUpdate(int mark){TestAssembly.Need(mark==93);TestAssembly.Updates++;return TestAssembly.Fault=="update"?1:0;}}
 public class BasePart
 {
    public enum Units{Millimeters,Inches}
    public enum SaveComponents{False,True}
    public enum CloseAfterSave{False,True}
    public string FullPath;
    public Units PartUnits=Units.Millimeters;
 }
 public class Part:BasePart {public ComponentAssembly ComponentAssembly=new ComponentAssembly();}
 public class PartCollection
 {
    public LoadOptions LoadOptions=new LoadOptions();
    public Part Cad;
    string Local(string f){return Path.Combine(TestAssembly.Root,f);}
    Component Place(int tag,string n,params Component[] children)
    {
        return new Component{Tag=tag,DisplayName=n,Prototype=n=="INSERT"?null:new Part{FullPath=Local(n+".prt")},Children=children};
    }
    public BasePart NewBaseDisplay(string file,BasePart.Units u)
    {
        TestAssembly.Need(!File.Exists(file)&&Path.GetExtension(file)==".afm" && u==BasePart.Units.Millimeters);
        TestAssembly.Creates++;
        return new AssyFemPart{FullPath=file};
    }
    public BasePart OpenBaseDisplay(string file,out PartLoadStatus info)
    {
        info=new PartLoadStatus();LoadOptions.Verify();
        if(file==TestAssembly.Master)
        {
            Cad=new Part{FullPath=file};
            Cad.ComponentAssembly.RootComponent=Place(1,"SCP_ASSY",Place(2,"sub",Place(3,"A")),Place(4,"sub",Place(5,"A")),
                Place(6,"배열 deck"),Place(7,"INSERT"),new Component{Tag=8,IsSuppressed=true});
            return Cad;
        }
        TestAssembly.Reads++;
        var a=new AssyFemPart{FullPath=file,MasterCadPart=Cad};
        if(TestAssembly.Fault=="master")a.MasterCadPart=new Part{FullPath="other.prt"};
        var nodes=Cad.ComponentAssembly.RootComponent.Children;
        var places=new[]{nodes[0].Children[0],nodes[1].Children[0],nodes[2]};
        foreach(var link in File.ReadAllLines(file))
        {
            var pair=link.Split('|');
            int tag=Int32.Parse(pair[0]);
            var c=places.Single(x=>x.Tag==tag);
            string fem=TestAssembly.Fault=="swapped" && tag==3?Local("배열 deck_i_thermal.fem"):pair[1];
            if(TestAssembly.Fault=="lost" && tag==5)continue;
            a.BaseFEModel.Add(c,Child(fem));
        }
        return a;
    }
    public BasePart OpenBase(string file,out PartLoadStatus info){info=null;return Child(file);}
    FemPart Child(string f)
    {
        var n=Path.GetFileNameWithoutExtension(f).Replace("_thermal","");
        var fem=new FemPart{FullPath=f,AssociatedCadPart=new Part{FullPath=Local(n+".prt")}};
        if(TestAssembly.Fault=="badcad")fem.AssociatedCadPart.FullPath=Local("wrong_i.prt");
        if(TestAssembly.Fault=="inch")fem.PartUnits=BasePart.Units.Inches;
        return fem;
    }
 }
}
namespace NXOpen.Assemblies
{
 public class ComponentAssembly{public Component RootComponent;}
 public class Component
 {
    public int Tag;
    public object Prototype;
    public string DisplayName;
    public bool IsSuppressed;
    public Component[] Children=new Component[0];
    public Component[] GetChildren(){return Children;}
 }
}
namespace NXOpen.CAE
{
 public class Type{}
 public class BaseFemPart:BasePart
 {
    public enum AxisymAbstractionType{None}
    public AssyFEModel BaseFEModel=new AssyFEModel();
    public void GetSolverAndAnalysisType(out string solver,out string analysis)
    {
        solver=TestAssembly.Fault=="solver"?"NX NASTRAN":"NX SPACE SYSTEMS THERMAL";
        analysis=(this is AssyFemPart && TestAssembly.Fault=="analysis")?"Structural":"Thermal";
    }
 }
 public class FemPart:BaseFemPart{public Part AssociatedCadPart;public string FullPathForAssociatedCadPart;}
 public class AssyFemPart:BaseFemPart
 {
    public Part MasterCadPart;
    public void FinalizeCreation(Part part,string solver,string analysis,AxisymAbstractionType mode,string[] d,bool cyc,object coord)
    {
        TestAssembly.Need(part.FullPath==TestAssembly.Master && solver=="NX SPACE SYSTEMS THERMAL" && analysis=="Thermal" && !cyc);
        MasterCadPart=part;
    }
    public PartSaveStatus Save(SaveComponents comps,CloseAfterSave after)
    {
        TestAssembly.Need(comps==SaveComponents.False && after==CloseAfterSave.False);
        TestAssembly.Saves++;
        File.WriteAllLines(FullPath,BaseFEModel.GetChildren().Select(x=>x.Source.Tag+"|"+((FemPart)x.GetComponent().Prototype).FullPath));
        return new PartSaveStatus();
    }
 }
 public class FEModelOccurrence{public Component Source,Target; public Component GetComponent(){return Target;}}
 public class AssyFEModel
 {
    readonly Dictionary<int,FEModelOccurrence> items=new Dictionary<int,FEModelOccurrence>();
    public FEModelOccurrence[] GetChildren(){return items.Values.ToArray();}
    public FEModelOccurrence Add(Component c,FemPart f)
    {
        var occ=new FEModelOccurrence{Source=c,Target=new Component{Prototype=f}};
        items.Add(c.Tag,occ);return occ;
    }
    public FEModelOccurrence MapFemToAssemblyComponent(BaseFemPart doc,Component c,bool layer)
    {
        TestAssembly.Maps++;
        if(TestAssembly.Fault=="map")throw new NXException();
        return Add(c,(FemPart)doc);
    }
    public FEModelOccurrence GetMappedFemOccForAssemblyComponent(Component c){return items[c.Tag];}
    public Component GetAssemblyComponentForMappedFemOcc(FEModelOccurrence occ)
    {return TestAssembly.Fault=="reverse"?new Component():occ.Source;}
 }
}
