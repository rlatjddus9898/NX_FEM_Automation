// Mock NX API for the production C# journal; the output marker is not an NX FEM.
using System;
using System.IO;
using System.Collections.Generic;
using NXOpen;
using NXOpen.CAE;
class Harness {
    public static string Mode;
    public static int CommitCount,FinalCount,Alive;
    public static void Check(bool test){if(!test)throw new Exception("Fixture assertion");}
    public static void Main(string[] args){
        string root=args[0],templates=Path.Combine(root,"SIMULATION","templates");
        Directory.CreateDirectory(templates);
        File.WriteAllText(Path.Combine(templates,"femspacesysthermalmetric.fem"),"template");
        File.WriteAllText(Path.Combine(templates,"metric.pax"),"<PaletteEntry><Presentation name='Space Systems Thermal'/><Filename>femspacesysthermalmetric.fem</Filename><Units>Metric</Units></PaletteEntry>");
        foreach(string mode in new[]{"filename","absolute","native-filename","native-absolute","presentation","catalog","missing","storage"}){
            Mode=mode;CommitCount=FinalCount=Alive=0;
            string path=Path.Combine(root,"nxm_"+mode+".fem");
            string ok=Path.Combine(root,"complete.txt"),error=Path.Combine(root,"failure.txt");
            File.Delete(ok);File.Delete(error);File.Delete(path);
            File.WriteAllText(Path.Combine(root,"job.ini"),"NxInstallRoot="+root+"\nWorkPart="+Path.Combine(root,"BOX_i.prt")+"\nOutput="+path+"\nNonce=checked\nSolver=NX SPACE SYSTEMS THERMAL\nAnalysis=Thermal\n");
            ModuleThermalJournal.Main(new string[0]);
            bool success=mode!="storage"&&mode!="missing";
            Console.WriteLine(mode+" Commit="+CommitCount+" Finalize="+FinalCount+" "+(File.Exists(error)?File.ReadAllText(error):"OK"));
            Check(success==File.Exists(ok)&&success==File.Exists(path)&&success!=File.Exists(error));
            Check(Alive==0&&FinalCount==(success?1:0));
            if(mode=="storage")Check(CommitCount==1);
            if(mode=="missing")Check(CommitCount==6);
            Console.WriteLine("PASS "+mode);
        }
    }
}
namespace NXOpen {
    public class NXException:Exception{public int ErrorCode;public NXException(int code):base("NX "+code){ErrorCode=code;}}
    public class Session{
        public static Session GetSession(){return new Session();}
        public PartCollection Parts=new PartCollection();
    }
    public class PartCollection{
        public Part OpenDisplay(string file,out PartLoadStatus s){s=new PartLoadStatus();return new Part{FullPath=file};}
        public FileNew FileNew(){return new FileNew();}
    }
    public class BasePart {
        public string FullPath;
        public enum Units{Millimeters} public Units PartUnits;
        public enum SaveComponents{False} public enum CloseAfterSave{True}
        public bool IsFullyLoaded=true;
    }
    public class Part:BasePart{
        public new enum Units{Inches,Millimeters}
        public List<Body> Bodies=new List<Body>{new Body(),new Body(),new Body{IsOccurrence=true}};
    }
    public class Body{public bool IsSolidBody=true,IsOccurrence;}
    public class PartLoadStatus:IDisposable{public int NumberUnloadedParts;public void Dispose(){}}
    public class PartSaveStatus:IDisposable{public int NumberUnsavedObjects,NumberUnsavedParts;public void Dispose(){}}
    public class Entry:IDisposable{
        public string GetName(){return "NX Space Systems Thermal";}
        public Part.Units GetUnits(){return Part.Units.Millimeters;}
        public bool IsBlank(){return false;} public void Dispose(){}
    }
    public class FileNew {
        public string ApplicationName,TemplateFileName,TemplatePresentationName,NewFileName;
        public Part.Units Units; public bool UseBlankTemplate=true,MakeDisplayedPart;
        bool post=true;
        public void AllowTemplatePostPartCreationAction(bool enabled){post=enabled;}
        public FileNew(){Harness.Alive++;}
        public void Destroy(){Harness.Alive--;}
        public Entry[] GetTemplates(){return new Entry[]{new Entry()};}
        public FemPart Commit(){
            Harness.CommitCount++;
            Harness.Check(!post&&!UseBlankTemplate&&MakeDisplayedPart&&Units==Part.Units.Millimeters);
            if(Harness.Mode=="storage")throw new NXException(906);
            string selected=TemplatePresentationName=="NX Space Systems Thermal"?"catalog":
                TemplatePresentationName=="Space Systems Thermal"?"presentation":
                (ApplicationName=="FemTemplate"?"":"native-")+(Path.IsPathRooted(TemplateFileName)?"absolute":"filename");
            if(Harness.Mode!=selected)throw new NXException(3815003);
            return new FemPart{FullPath=NewFileName};
        }
    }
}
namespace NXOpen.CAE {
    public class FemSynchronizeOptions:IDisposable{
        public bool Set;
        public void SetAllSynchronizeFlags(bool enabled){Set=!enabled;} public void Dispose(){}
    }
    public class FemCreationOptions:IDisposable{
        public enum UseBodiesOption{SelectedBodies}
        public int Step;
        public void SetAutoGenIdeal(bool b){Harness.Check(!b&&Step++==0);}
        public void SetCadData(Part part,string label){Harness.Check(Step++==1&&part.FullPath.EndsWith("_i.prt"));}
        public void SetGeometryOptions(UseBodiesOption op,Body[] bodies,FemSynchronizeOptions sync){Harness.Check(Step++==2&&bodies.Length==2&&sync.Set);}
        public void SetSolverOptions(string solver,string analysis,BaseFemPart.AxisymAbstractionType axial){Harness.Check(Step++==3&&solver=="NX SPACE SYSTEMS THERMAL"&&analysis=="Thermal");}
        public void SetDescription(string[] values){Harness.Check(Step++==4&&values.Length==0);}
        public void Dispose(){}
    }
    public class BaseFemPart:BasePart{public enum AxisymAbstractionType{None}}
    public class FemPart:BaseFemPart{
        public void GetSolverAndAnalysisType(out string s,out string a){s="NX SPACE SYSTEMS THERMAL";a="Thermal";}
        public FemCreationOptions NewFemCreationOptions(){return new FemCreationOptions();}
        public FemSynchronizeOptions NewFemSynchronizeOptions(){return new FemSynchronizeOptions();}
        public void FinalizeCreation(FemCreationOptions opt){Harness.Check(opt.Step==5);Harness.FinalCount++;}
        public void SetFemAsWork(){}
        public PartSaveStatus Save(SaveComponents s,CloseAfterSave c){File.WriteAllText(FullPath,"TEST ONLY");return new PartSaveStatus();}
    }
}
