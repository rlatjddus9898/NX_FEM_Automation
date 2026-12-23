// Test doubles for the journal's NX-specific FEM calls. The on-disk format
// is a private fixture for a second process, never a usable Siemens FEM.
using System;
using System.IO;
using System.Collections.Generic;
using NXOpen;
using NXOpen.CAE;
using PanelCore;

static class TestFem
{
    public static Part Master;
    public static FemPart Current;
    public static int Active, Maps;
    public static bool Closed, MatingTried, Working, Marked;
    public static bool UsedTemplate, Configured, Recreated, Scanned;
    public static int Purged, Validated;
    public static bool Dirty { get {return Fault=="dirty" || Fault.StartsWith("purge-");} }
    public static int Solids { get {return Fault=="single" ? 1 : Fault=="no-solids" ? 0 : 3;} }
    public static int Attempts, Undos;
    public static double LastSize;
    public const double Largest = 12.35;
    public const string ThermalSolver = "NX SPACE SYSTEMS THERMAL";
    public static Body[] Geometry()
    {
        var bodies = new List<Body>();
        for (int i=0; i<Solids; ++i)
            bodies.Add(new Body { Tag=(Tag)(11+i), Name="ZONE "+(i+1), IsSolidBody=true, IsBlanked=i==1 });
        // Deliberately mix solids, sheets and a nested occurrence. The native
        // selection must include the hidden local volume exactly once.
        bodies.Insert(0,new Body { Tag=(Tag)20, Name="sheet", IsSheetBody=true });
        bodies.Add(new Body { Tag=(Tag)21, Name="occurrence", IsOccurrence=true, IsSolidBody=true });
        return bodies.ToArray();
    }
    public static void Attach(FemPart fem)
    {
        for(int i=0;i<Solids;i++)
            fem.Bodies.Add(new CAEBody { Tag=(Tag)(111+i) });
    }
    public static string Fault;
    public static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException("shim: " + message);
    }
    public static void Check(string stage)
    {
        if (Fault == stage) throw new NXException();
    }
    public static void CheckSelection(Tag[] tags)
    {
        Require(Solids>0 && tags.Length==Solids, "all local solids");
        for(int i=0; i<Solids;i++)
            Require(Array.IndexOf(tags,(Tag)(11+i))>=0,"missing local solid "+i);
    }
    public static FemPart Create(string path)
    {
        Require(UsedTemplate && Master != null && Current == null && !File.Exists(path), "wrong creation target");
        Current = new FemPart { FullPath = path, Tag = (Tag)8 };
        return Current;
    }
    public static void Finish(string path, string solver, string analysis)
    {
        Check("creation");
        Require(path == Master.FullPath && solver == ThermalSolver && analysis == "Thermal",
                "creation parameters");
        Require(Current.AssociatedCadPart == null,"finalized twice");
        Current.AssociatedCadPart = Master;
        Current.Solver=solver;
        Current.Analysis=analysis;
        Attach(Current);
        if (Fault=="wrong-solver") Current.Solver="NX NASTRAN";
        if (Fault=="wrong-units") Current.PartUnits=BasePart.Units.Inches;
        if (Fault=="wrong-analysis") Current.Analysis="Static";
        if (Dirty)
        {
            // Existing meshes belong only to this newly created FEM.
            var model=Current.BaseFEModel;
            for (int i=0; i<2; ++i)
            {
                var mesh=new Mesh { Name="old mesh "+i };
                model.MeshManager.All.Add(mesh);
                model.Grid.Nodes.Add(i,new FENode { Label=i });
                model.Grid.Elements.Add(i,new FEElement { Label=i, Mesh=mesh });
            }
        }
    }
    public static void Write(FemPart fem)
    {
        Require(Active==0 && fem == Current && fem.BaseFEModel.Updated && fem.AssociatedCadPart==Master,
                "save before commit, update, or association");
        Require(Attempts>0 && (Fault=="validate-3520035" ? Validated==0 : Attempts==Validated) && !Marked && UsedTemplate && Recreated && Scanned &&
                Purged==(Dirty?2:0) && fem.BaseFEModel.MeshControls.Mates.Count==Solids-1,
                "3D swept output required");
        Check("save");
        using (var f = new BinaryWriter(File.Open(fem.FullPath,FileMode.CreateNew,FileAccess.Write)))
        {
            f.Write(Master.FullPath);
            f.Write(fem.Solver); f.Write(fem.Analysis);
            f.Write((int)fem.PolygonGeometryMgr.GetPolygonBodyResolutionOnFemBodies());
            f.Write(fem.BaseFEModel.MeshControls.Mates.Count);
            var m = fem.BaseFEModel.Grid;
            f.Write(m.Nodes.Count);
            foreach (var n in m.Nodes.Values)
            {
                f.Write(n.Label);
                f.Write(n.Coordinates.X); f.Write(n.Coordinates.Y); f.Write(n.Coordinates.Z);
            }
            f.Write(m.Elements.Count);
            foreach (var e in m.Elements.Values)
            {
                f.Write(e.Label); f.Write(e.Zone); f.Write(e.Nodes.Length);
                foreach (var n in e.Nodes) f.Write(n.Label);
            }
            f.Write(12345678);
        }
    }
    public static FemPart Read(string path)
    {
        Require(Current==null,"must verify in a fresh process");
        var fem = new FemPart { FullPath=path };
        var m = fem.BaseFEModel.Grid;
        using (var f = new BinaryReader(File.OpenRead(path)))
        {
            string work = f.ReadString();
            fem.AssociatedCadPart = new Part { FullPath=Fault=="link" ? work+".other" : work };
            fem.Solver=f.ReadString(); fem.Analysis=f.ReadString();
            fem.PolygonGeometryMgr.Level=(PolygonGeometryManager.PolygonBodyResolutionType)f.ReadInt32();
            if(Fault=="wrong-template") fem.Solver="NX NASTRAN";
            if(Fault=="lost-polygon") fem.PolygonGeometryMgr.Level=PolygonGeometryManager.PolygonBodyResolutionType.Low;
            fem.AssociatedCadPart.Bodies=new List<Body>(Geometry());
            Attach(fem);
            int mates=f.ReadInt32();
            for (int i=0;i<mates;i++)
                if (Fault!="lost-mate" || i>0) fem.BaseFEModel.MeshControls.Mates.Add(new MeshMate());
            int n = f.ReadInt32();
            for(int j=0;j<n;j++)
            {
                int id=f.ReadInt32();
                var p=new Point3d(f.ReadDouble(),f.ReadDouble(),f.ReadDouble());
                if (j==0 && Fault=="node") p.X += 1;
                m.Nodes.Add(id,new FENode { Label=id, Coordinates=p });
            }
            int k=f.ReadInt32();
            for(int j=0;j<k;j++)
            {
                int id=f.ReadInt32();
                int zone=f.ReadInt32();
                var nodes=new FENode[f.ReadInt32()];
                for(int i=0;i<nodes.Length;i++) nodes[i]=m.Nodes[f.ReadInt32()];
                if(j==0 && Fault=="cell") Array.Reverse(nodes);
                if (Fault=="lost-zone" && zone==Solids-1) zone=0;
                m.Elements.Add(id,new FEElement { Label=id,Zone=zone,Nodes=nodes });
            }
            if (f.ReadInt32()!=12345678) throw new NXException();
        }
        return Current=fem;
    }
}
namespace NXOpen
{
    public enum Tag { Null }
    public class NXException : Exception
    {
        public int ErrorCode=906;
        public NXException(int code) : base("NOT YET IMPLEMENTED") { ErrorCode=code; }
        public NXException(string text) : base(text) { ErrorCode=102001; }
        public NXException() : base("Invalid trailer found in Storage Manager block") {}
    }
    public class PartSaveStatus : IDisposable
    {
        public int NumberUnsavedParts, NumberUnsavedObjects;
        public void Dispose() {}
    }
    public class PartLoadStatus : IDisposable
    {
        public static int Active;
        readonly string[] names;
        public PartLoadStatus(params string[] parts) { names=parts; Active++; }
        public int NumberUnloadedParts { get { return names.Length; } }
        public int GetStatus(int index) { return TestFem.Fault=="damaged" && index==1 ? 906 : 641044; }
        public string GetPartName(int index) { return names[index]; }
        public string GetStatusDescription(int index) { return GetStatus(index)==906 ? "damaged" : "missing"; }
        public void Dispose() { Active--; }
        public static PartLoadStatus Report(string file)
        {
            switch(TestFem.Fault)
            {
                case "hardware": case "damaged": return new PartLoadStatus(@"D:\old\INSERT.PRT","M3x8");
                case "children": case "incomplete": return new PartLoadStatus("INSERT", "M3.prt", @"D:\old\SUB Plate.PRT");
                case "master-missing": return new PartLoadStatus("INSERT","SIDE_CLOSURE PANEL.prt");
                case "source-missing": return new PartLoadStatus("M3",file);
                case "link-missing": return new PartLoadStatus("M3","WAVE_M3.PRT");
                case "foreign": return new PartLoadStatus("M3","SIBLING.prt");
                case "unknown": return new PartLoadStatus("INSERT","");
                case "work-missing": return new PartLoadStatus("M3","선택한 패널_i.prt");
            }
            return null;
        }
    }
    public struct Point3d
    {
        public double X,Y,Z;
        public Point3d(double x,double y,double z) { X=x; Y=y; Z=z; }
    }
    public class Body
    {
        public Tag Tag;
        public string Name = "";
        public bool IsSolidBody, IsSheetBody, IsBlanked, IsOccurrence;
    }
    public class Unit { public UnitCollection Owner; public string Measure; public string TypeName; }
    public class UnitCollection
    {
        public Unit GetBase(string measure)
        {
            TestFem.Require(measure=="Length" || measure=="Area","unexpected unit");
            return new Unit { Owner=this, Measure=measure, TypeName=measure=="Length" ? "MilliMeter" : "SquareMilliMeter" };
        }
    }
    public class BasePart
    {
        public UnitCollection UnitCollection = new UnitCollection();
        public enum Units { Millimeters, Inches }
        public enum SaveComponents { False, True }
        public enum CloseAfterSave { False, True }
        public Tag Tag;
        public string FullPath;
        public Units PartUnits = Units.Millimeters;
        public bool IsFullyLoaded=true;
        public PartLoadStatus LoadFully() { throw new NotSupportedException(); }
        public PartSaveStatus Save(SaveComponents components, CloseAfterSave close)
        {
            TestFem.Require(components == SaveComponents.False, "master save requested");
            TestFem.Write((FemPart)this);
            TestFem.Closed = close == CloseAfterSave.True;
            return new PartSaveStatus { NumberUnsavedObjects = TestFem.Fault=="unsaved" ? 1 : 0 };
        }
    }
    public class Part : BasePart
    {
        public PartLoadStatus LoadThisPartFully()
        {
            IsFullyLoaded=TestFem.Fault!="incomplete";
            return new PartLoadStatus("M3","SUB PLATE");
        }
        public new enum Units { Inches=11, Millimeters=12 }
        public List<Body> Bodies = new List<Body>();
    }
    public class TaggedObject { public Tag Tag { get; set; } }
    public class NXObject : TaggedObject {}
    public class Update
    {
        readonly List<TaggedObject> queue=new List<TaggedObject>();
        public void ClearDeleteList() { queue.Clear(); }
        public void ClearErrorList() {}
        public TaggedObject[] GetObjectsOnDeleteList()
        {
            if (TestFem.Fault=="purge-unrelated") return new TaggedObject[] {new TaggedObject()};
            return queue.ToArray();
        }
        public int AddObjectsToDeleteList(TaggedObject[] objects)
        {
            var model=TestFem.Current.BaseFEModel;
            TestFem.Require(TestFem.Marked && TestFem.Working && TestFem.Configured && !TestFem.MatingTried &&
                            TestFem.Attempts==0 && objects.Length==model.MeshManager.All.Count && objects.Length>0,
                            "incorrect FEM mesh purge sequence");
            foreach (var obj in objects)
            {
                TestFem.Require(obj is Mesh && model.MeshManager.All.Contains((Mesh)obj) && !queue.Contains(obj),
                                "purge must be scoped to work FEM");
                queue.Add(obj);
            }
            return TestFem.Fault=="purge-add" ? 1 : 0;
        }
        public int DoUpdate(Session.UndoMarkId mark)
        {
            if (queue.Count==0) return 0;
            TestFem.Require(TestFem.Marked,"purge without undo mark");
            if(TestFem.Fault=="purge-update") return 1;
            TestFem.Check("purge-906");
            var model=TestFem.Current.BaseFEModel;
            if (TestFem.Fault!="purge-noop")
            {
                foreach (var obj in queue) model.MeshManager.All.Remove((Mesh)obj);
                TestFem.Purged+=queue.Count;
                model.Grid.Elements.Clear();
                if (TestFem.Fault!="purge-orphans") model.Grid.Nodes.Clear();
            }
            queue.Clear();
            return 0;
        }
    }
    public class Session
    {
        public PartCollection Parts = new PartCollection();
        public Update UpdateManager = new Update();
        public enum MarkVisibility { Invisible }
        public struct UndoMarkId { public int Mates; }
        public UndoMarkId SetUndoMark(MarkVisibility visibility,string name)
        {
            TestFem.Require(TestFem.Working && !TestFem.Marked,"undo mark before FEM work part");
            TestFem.Marked=true;
            return new UndoMarkId { Mates=TestFem.Current.BaseFEModel.MeshControls.Mates.Count };
        }
        public void UndoToMark(UndoMarkId mark,string name)
        {
            TestFem.Require(TestFem.Marked && TestFem.Active==0,"invalid rollback");
            if (TestFem.Fault=="rollback-fail") throw new InvalidOperationException("undo failed");
            var model=TestFem.Current.BaseFEModel;
            var mates=model.MeshControls.Mates;
            mates.RemoveRange(mark.Mates,mates.Count-mark.Mates);
            if (TestFem.Attempts>0)
            {
                TestFem.Undos++;
                model.Grid.Nodes.Clear();
                model.Grid.Elements.Clear();
                model.MeshManager.All.Clear();
                model.Updated=false;
            }
        }
        public void DeleteUndoMark(UndoMarkId mark,string name)
        {
            TestFem.Require(TestFem.Marked,"missing mark");
            TestFem.Marked=false;
        }
    }
    public class TemplateEntry : IDisposable
    {
        string name;
        bool blank;
        Part.Units units;
        public TemplateEntry(string label,bool empty=false,Part.Units system=Part.Units.Millimeters)
        {
            name=label; blank=empty; units=system;
            TestFem.Active++;
        }
        public string GetName() {return name;}
        public Part.Units GetUnits() {return units;}
        public bool IsBlank() {return blank;}
        public void Dispose() {TestFem.Active--;}
    }
    public class FileNew
    {
        const string Title="Space Systems Thermal";
        const string FileTitle="Space Systems Thermal.fem";
        public string ApplicationName {get;set;}
        public string TemplateFileName {get;set;}
        public string TemplatePresentationName {get;set;}
        public string NewFileName {get;set;}
        public Part.Units Units {get;set;}
        public bool UseBlankTemplate {get;set;}
        public bool MakeDisplayedPart {get;set;}
        bool headless;
        public void AllowTemplatePostPartCreationAction(bool allow)
        {
            headless=!allow;
            TestFem.Require(headless,"template post-action in headless mode");
        }
        public FileNew()
        {
            TestFem.Active++;
            Units=Part.Units.Inches; UseBlankTemplate=true;
        }
        public string[] GetApplicationNames() { return new[]{"Modeling","FemTemplate","Simulation"}; }
        public TemplateEntry[] GetTemplates()
        {
            TestFem.Require(ApplicationName=="FemTemplate","wrong NX template family");
            var choices=new List<TemplateEntry> {new TemplateEntry("NX Nastran Thermal"),
                new TemplateEntry("Other "+Title), new TemplateEntry(Title+" copy"), new TemplateEntry(Title+".sim"),
                new TemplateEntry(Title+" Blank",true),new TemplateEntry(Title+" Inch",false,Part.Units.Inches)};
            if (TestFem.Fault!="no-template" && TestFem.Fault!="pax" && !TestFem.Fault.StartsWith("nxroot"))
                choices.Add(new TemplateEntry(TestFem.Fault=="filename" ? FileTitle : Title));
            return choices.ToArray();
        }
        public FemPart Commit()
        {
            const string leaf="femspacesysthermalmetric.fem";
            bool byName=TemplateFileName==leaf;
            bool byPath=!String.IsNullOrEmpty(TemplateFileName) && Path.IsPathRooted(TemplateFileName) &&
                Path.GetFileName(TemplateFileName)==leaf && File.ReadAllText(TemplateFileName)=="template";
            bool label=TemplatePresentationName==Title && TemplateFileName==null;
            bool native=String.IsNullOrEmpty(ApplicationName);
            if(TestFem.Fault=="missing-selection" ||
               (TestFem.Fault=="name-only" && !byName) ||
               (TestFem.Fault=="native-only" && !(native && byName)) ||
               (TestFem.Fault=="palette-only" && !label) ||
               (TestFem.Fault=="absolute-only" && !byPath))
                throw new NXException("The selected template does not exist");
            bool choice=(byName || byPath || label) && !UseBlankTemplate;
            TestFem.Require(headless && Units==Part.Units.Millimeters && !UseBlankTemplate && MakeDisplayedPart && choice,
                            "wrong thermal template or display units");
            TestFem.Check("template-906");
            TestFem.UsedTemplate=true;
            return TestFem.Create(NewFileName);
        }
        public void Destroy() {TestFem.Active--;}
    }
    public class PartCollection
    {
        public FileNew FileNew() { return new FileNew(); }
        public Part OpenDisplay(string path,out PartLoadStatus status)
        {
            TestFem.Check("master");
            TestFem.Require(File.ReadAllText(path)=="I_PRT","master path");
            status=PartLoadStatus.Report(path);
            TestFem.Master=new Part { Tag=(Tag)1, FullPath=TestFem.Fault=="redirect" ? path+".other" : path,
                IsFullyLoaded=TestFem.Fault!="children" && TestFem.Fault!="incomplete" };
            TestFem.Master.Bodies=new List<Body>(TestFem.Geometry());
            return TestFem.Master;
        }
        public BasePart OpenBaseDisplay(string path,out PartLoadStatus status)
        {
            status=PartLoadStatus.Report(path);
            return TestFem.Read(path);
        }
    }
}
namespace NXOpen.Utilities
{
    public static class NXObjectManager
    {
        public static object Get(Tag tag)
        {
            TestFem.Require(tag==TestFem.Current.Tag,"wrong FEM handle");
            return TestFem.Current;
        }
    }
}
namespace NXOpen.UF
{
    public class UFSession
    {
        public UFModl Modl = new UFModl();
    }
    public class UFModl
    {
        public void AskBoundingBox(Tag body, double[] box)
        {
            int index=(int)body-11;
            TestFem.Require(index>=0 && index<TestFem.Solids && box.Length==6,"unexpected CAD solid");
            Array.Copy(new double[] {20*index,0,0,20*(index+1),20,10},box,6);
            if(TestFem.Fault=="fractional-bound")box[5]=11;
            if(TestFem.Fault=="tiny-bound")Array.Copy(new double[]{0,0,0,.5,.5,.1},box,6);
        }
    }
}
namespace NXOpen.CAE
{
    public enum Type { TestOnly }
    public class BaseFemPart : BasePart { public enum AxisymAbstractionType { None } }
    public class FemPart : BaseFemPart
    {
        public string Solver, Analysis;
        public void GetSolverAndAnalysisType(out string solver,out string analysis)
        {
            solver=Solver; analysis=Analysis;
        }
        public Part AssociatedCadPart;
        public List<CAEBody> Bodies = new List<CAEBody>();
        public string FullPathForAssociatedCadPart {get {return AssociatedCadPart.FullPath;}}
        public Model BaseFEModel = new Model();
        public SmartSelectionManager SmartSelectionMgr = new SmartSelectionManager();
        public PolygonGeometryManager PolygonGeometryMgr = new PolygonGeometryManager();
        public FemCreationOptions NewFemCreationOptions() { return new FemCreationOptions(); }
        public FemSynchronizeOptions NewFemSynchronizeOptions() { return new FemSynchronizeOptions(); }
        public void FinalizeCreation(FemCreationOptions opt)
        {
            TestFem.Require(opt.Sync!=null && !opt.Sync.Disposed, "lost synchronize options");
            TestFem.Finish(opt.Cad.FullPath,opt.Solver,opt.Analysis);
        }
        public void SetFemAsWork() { TestFem.Require(AssociatedCadPart!=null,"missing CAD link"); TestFem.Working=true; }
    }
    public class PolygonGeometryManager
    {
        public enum PolygonBodyResolutionType { Low, Medium, High }
        internal PolygonBodyResolutionType Level=PolygonBodyResolutionType.Low;
        public void SetPolygonBodyResolutionOnFemBodies(PolygonBodyResolutionType level)
        {
            TestFem.Require(TestFem.Working && TestFem.UsedTemplate && !TestFem.MatingTried &&
                            TestFem.Attempts==0 && level==PolygonBodyResolutionType.High,
                            "polygon resolution must precede mating and mesh");
            TestFem.Configured=true;
            TestFem.Check("polygon-906");
            if (TestFem.Fault!="polygon-ignored") Level=level;
        }
        public PolygonBodyResolutionType GetPolygonBodyResolutionOnFemBodies() { return Level; }
        public CAEBody[] SetPolygonBodyResolutionWithRecreate(PolygonBodyResolutionType level,CAEBody[] bodies)
        {
            var fem=TestFem.Current;
            TestFem.Require(TestFem.Configured && TestFem.Scanned && !TestFem.MatingTried &&
                            level==PolygonBodyResolutionType.High && bodies.Length==TestFem.Solids &&
                            fem.BaseFEModel.MeshManager.All.Count==0,"rebuild before purge or incomplete selection");
            foreach(var b in fem.Bodies) TestFem.Require(Array.IndexOf(bodies,b)>=0,"polygon body selection");
            TestFem.Recreated=true;
            if (TestFem.Fault=="short-recreate") return new CAEBody[0];
            TestFem.Check("recreate-906");
            if (TestFem.Fault=="bad-recreate") Level=PolygonBodyResolutionType.Low;
            fem.Bodies.Clear();
            TestFem.Attach(fem); // force reacquisition of CAE bodies after rebuild
            return fem.Bodies.ToArray();
        }
    }
    public class FemSynchronizeOptions : IDisposable
    {
        public bool Disposed;
        public void SetAllSynchronizeFlags(bool enabled) {}
        public void Dispose() { Disposed=true; }
    }
    public class FemCreationOptions : IDisposable
    {
        public enum UseBodiesOption { VisibleBodies, SelectedBodies }
        public Part Cad;
        public string Solver,Analysis;
        public FemSynchronizeOptions Sync;
        public void SetGeometryOptions(UseBodiesOption mode,Body[] bodies,FemSynchronizeOptions sync)
        {
            TestFem.Require(mode==UseBodiesOption.SelectedBodies,"body selection missing");
            TestFem.CheckSelection(Array.ConvertAll(bodies,b=>b.Tag));
            Sync=sync;
        }
        public void SetAutoGenIdeal(bool flag) {TestFem.Require(!flag,"extra ideal part");}
        public void SetCadData(Part p,string path) {Cad=p; TestFem.Require(String.IsNullOrEmpty(path),"extra part");}
        public void SetSolverOptions(string s,string a,BaseFemPart.AxisymAbstractionType type) {Solver=s; Analysis=a;}
        public void SetDescription(string[] lines) {}
        public void Dispose() { TestFem.Require(Sync==null || !Sync.Disposed,"sync disposed before options"); }
    }
    public class CAEBody { public Tag Tag {get; set;} public bool IsSheetBody {get; set;} }
    public class SmartSelectionManager
    {
        public RelatedElemMethod CreateRelatedElemMethod(CAEBody[] bodies,bool includeAdjacent)
        {
            TestFem.Require(!includeAdjacent && bodies.Length==1 && TestFem.Current.Bodies.Contains(bodies[0]),
                            "body mesh check must be per selected CAE solid");
            return new RelatedElemMethod((int)bodies[0].Tag-111);
        }
    }
    public class RelatedElemMethod : IDisposable
    {
        int zone;
        public RelatedElemMethod(int index) { zone=index; TestFem.Maps++; }
        public FEElement[] GetElements()
        {
            var cells=new List<FEElement>();
            foreach(var e in TestFem.Current.BaseFEModel.Grid.Elements.Values)
                if (e.Zone==zone) cells.Add(e);
            return cells.ToArray();
        }
        public void Dispose() { TestFem.Maps--; }
    }
    public class MeshControl {}
    public class MeshMate : MeshControl {}
    public class MeshControlCollection
    {
        public List<MeshMate> Mates = new List<MeshMate>();
        public MMCCreateBuilder CreateMmcCreateBuilder(MeshMate mate)
        {
            TestFem.Require(mate==null && TestFem.Marked && !TestFem.MatingTried && TestFem.Recreated &&
                TestFem.Current.BaseFEModel.Grid.Nodes.Count==0,"late or repeated MMC creation");
            TestFem.MatingTried=true;
            if (TestFem.Fault=="unsupported") throw new NotSupportedException("MMC license unavailable");
            TestFem.Active++;
            return new MMCCreateBuilder();
        }
        public MeshControl[] ToArray()
        {
            var controls=new List<MeshControl>(Mates);
            controls.Add(new MeshControl()); // Exclude controls unrelated to mating.
            return controls.ToArray();
        }
    }
    public class AutoBodies
    {
        List<CAEBody> items=new List<CAEBody>();
        public int Size { get {return items.Count;} }
        public bool Contains(CAEBody item) { return items.Contains(item); }
        public bool Add(CAEBody body)
        {
            if (!TestFem.Current.Bodies.Contains(body) || items.Contains(body)) return false;
            TestFem.Require(!body.IsSheetBody,"non-solid selection");
            items.Add(body);
            return true;
        }
    }
    public class MMCCreateBuilder
    {
        public enum Types { Manual, AutoCreate }
        public enum MeshMatingType { FreeCoincident, GlueCoincident }
        public enum FaceSearchType { IdenticalPairsOnly, AllPairs }
        public class Distance { public string RightHandSide; }
        public Types Type;
        public MeshMatingType MeshMatingOption;
        public FaceSearchType FaceSearchOption;
        public AutoBodies AutoSelection=new AutoBodies();
        public Distance DistTolerance=new Distance();
        MeshMate[] Create()
        {
            TestFem.Require(Type==Types.AutoCreate && MeshMatingOption==MeshMatingType.GlueCoincident &&
                FaceSearchOption==FaceSearchType.AllPairs &&
                AutoSelection.Size==TestFem.Current.Bodies.Count &&
                DistTolerance.RightHandSide=="0.0001","wrong mating options");
            var mates=TestFem.Current.BaseFEModel.MeshControls.Mates;
            if(TestFem.Fault!="empty")
                for(int i=1;i<TestFem.Solids;i++) mates.Add(new MeshMate());
            TestFem.Check("mating-906");
            return mates.ToArray();
        }
        public MeshMate[] CommitMmcs() {return Create();}
#if !LEGACY_MATING
        public MeshMate[] CommitMmcsAndReturnStatus(out bool noSkippedFacePairs)
        {
            noSkippedFacePairs=TestFem.Fault!="partial" && TestFem.Fault!="rollback-fail";
            return Create();
        }
#endif
        public void Destroy() { TestFem.Active--; }
    }
    public class Model
    {
        public MeshManager MeshManager { get; private set; }
        public Model() { MeshManager=new MeshManager(); }
        public MeshControlCollection MeshControls = new MeshControlCollection();
        internal GridData Grid = new GridData();
        public bool Updated;
        public void UpdateFemodel()
        {
            if (Grid.Nodes.Count==0) return;
            TestFem.Check("update");
            Updated=true;
        }
        public FENodeLabelMap FenodeLabelMap { get { return new FENodeLabelMap(Grid.Nodes); } }
        public FEElementLabelMap FeelementLabelMap { get { return new FEElementLabelMap(Grid.Elements); } }
    }
    public class FENode { public int Label {get; set;} public Point3d Coordinates {get; set;} }
    public class FEElement
    {
        public int Zone;
        public int Label {get; set;}
        public enum Shapes { Hex, Tet, Quad }
        public Shapes Shape { get {return Nodes.Length==8 && TestFem.Fault!="wrong-shape" ? Shapes.Hex : Shapes.Quad;} }
        public Mesh Mesh;
        public FENode[] Nodes;
        public FENode[] GetNodes() { return Nodes; }
    }
    public class FENodeLabelMap : IDisposable
    {
        Dictionary<int,FENode> data;
        public FENodeLabelMap(Dictionary<int,FENode> nodes) { data=nodes; TestFem.Maps++; }
        public int NumNodes { get {return data.Count;} }
        public int AskNextNodeLabel(int label)
        {
            int next=0;
            foreach(var key in data.Keys) if(key>label && (next==0 || key<next)) next=key;
            return next;
        }
        public FENode GetNode(int label)
        {
            FENode n;
            return data.TryGetValue(label,out n) ? n : null;
        }
        public void Dispose() { data=null; TestFem.Maps--; }
    }
    public class FEElementLabelMap : IDisposable
    {
        Dictionary<int,FEElement> data;
        public FEElementLabelMap(Dictionary<int,FEElement> elements) { data=elements; TestFem.Maps++; }
        public int NumElements { get {return data.Count;} }
        public int AskNextElementLabel(int label)
        {
            int next=0;
            foreach(var key in data.Keys) if(key>label && (next==0 || key<next)) next=key;
            return next;
        }
        public FEElement GetElement(int label)
        {
            FEElement e;
            return data.TryGetValue(label,out e) ? e : null;
        }
        public void Dispose() { data=null; TestFem.Maps--; }
    }
    public class IMeshCollector { public string Name; }
    public class MeshCollector : IMeshCollector {}
    public class Mesh : NXObject
    {
        public string Name;
        public IMeshCollector MeshCollector;
        public bool IsValid { get {if(TestFem.Fault=="valid-3520035") throw new NXException(3520035); return TestFem.Fault!="invalid-mesh";} }
    }
    public class BasePropertyTable
    {
        public enum BasePropertyType { Unknown, Boolean, Integer, String, Double }
        readonly List<string> keys=new List<string>();
        readonly Dictionary<string,object> values=new Dictionary<string,object>();
        readonly Dictionary<string,BasePropertyType> types=new Dictionary<string,BasePropertyType>();
        readonly List<string> assigned=new List<string>();
        readonly Dictionary<string,Unit> units=new Dictionary<string,Unit>();
        const string Automatic="automatic size option bool", Factor="automatic element size factor";
        const string Split="split poor quads bool", Midnodes="midnodes", Suppress="suppress hole option bool";
        const string TextKey="template display name", Successful="successful element size";
        const string Extra="template edge distribution";
        readonly string SizeKey;
        public BasePropertyTable()
        {
            SizeKey=TestFem.Fault=="source-size" ? "source element size" :
                    TestFem.Fault=="element-size" ? "element size" : "quad mesh overall edge size";
            var mm=TestFem.Current.UnitCollection.GetBase("Length");
            Add(Automatic,BasePropertyType.Boolean,true);
            Add(Factor,BasePropertyType.Double,1.25);
            Add(Midnodes,BasePropertyType.Integer,2);
            Add(Split,BasePropertyType.Boolean,true);
            if (TestFem.Fault!="missing-size") Add(SizeKey,BasePropertyType.Double,2.5,mm);
            Add(Suppress,BasePropertyType.Boolean,true);
            Add(TextKey,BasePropertyType.String,"Template-default");
            if (TestFem.Fault=="complex" || TestFem.Fault=="copy-fail")
                Add(Extra,BasePropertyType.Unknown,new int[]{2,4,6});
            Add(Successful,BasePropertyType.Double,0.0,mm);
        }
        void Add(string key,BasePropertyType type,object value,Unit unit=null)
        {
            keys.Add(key); values.Add(key,value); types.Add(key,type); units.Add(key,unit);
        }
        public int GetPropertyCount() { return keys.Count; }
        public string GetPropertyNameByIndex(int i) { return keys[i]; }
        public BasePropertyType GetBasePropertyType(string key) { return types[key]; }
        void Store(string key,object value,BasePropertyType type)
        {
            TestFem.Require(key!=Successful,"output-only property was overwritten");
            TestFem.Require(types[key]==type,"wrong property type: "+key);
            TestFem.Check("property-906");
            if(!assigned.Contains(key)) assigned.Add(key);
            if (TestFem.Fault=="ignored-bool" && key==Automatic) return;
            values[key]=value;
        }
        public void SetBooleanPropertyValue(string key,bool value) { Store(key,value,BasePropertyType.Boolean); }
        public bool GetBooleanPropertyValue(string key) { return (bool)values[key]; }
        public void SetIntegerPropertyValue(string key,int value) { Store(key,value,BasePropertyType.Integer); }
        public int GetIntegerPropertyValue(string key) { return (int)values[key]; }
        public void SetStringPropertyValue(string key,string value) { Store(key,value,BasePropertyType.String); }
        public string GetStringPropertyValue(string key) { return (string)values[key]; }
        public void SetDoublePropertyValue(string key,double value)
        {
            TestFem.Require(units[key]==null,"dimensional property without units: "+key);
            Store(key,value,BasePropertyType.Double);
        }
        public double GetDoublePropertyValue(string key)
        {
            if(units[key]!=null) throw new InvalidOperationException("dimensional value");
            return (double)values[key];
        }
        public void SetBaseScalarWithDataPropertyValue(string key,double value,Unit unit)
        {
            if(key==SizeKey) TestFem.Require(value>0 && unit!=null && unit.TypeName=="MilliMeter" &&
                               unit.Owner==TestFem.Current.UnitCollection,"3D Swept size requires FEM millimeters");
            if(key==Factor) TestFem.Require(unit==null,"factor must be unitless");
            Store(key,value,BasePropertyType.Double);
            units[key]=unit;
        }
        public void GetBaseScalarWithDataPropertyValue(string key,out double value,out Unit unit)
        {
            value=(double)values[key];
            unit=units[key];
            if(key==SizeKey && TestFem.Fault=="ignored-size" && assigned.Contains(key)) value+=1;
        }
        public void CopyProperty(string key,BasePropertyTable source)
        {
            TestFem.Require(key==Extra && source!=this && source.assigned.Count==0,
                            "non-scalar must come from an uncommitted default builder");
            if(TestFem.Fault=="copy-fail") throw new InvalidOperationException("copy refused");
            Store(key,source.values[key],BasePropertyType.Unknown);
        }
        public double Size {get {return (double)values[SizeKey];}}
        internal void Complete()
        {
            foreach(string key in keys)
                TestFem.Require(key==Successful ? !assigned.Contains(key) : assigned.Contains(key),
                    "not explicitly set: "+key);
            TestFem.Require(!GetBooleanPropertyValue(Automatic) && GetDoublePropertyValue(Factor)==1.0 &&
                GetIntegerPropertyValue(Midnodes)==0 && !GetBooleanPropertyValue(Split) &&
                !GetBooleanPropertyValue(Suppress) && GetStringPropertyValue(TextKey)=="Template-default",
                "incorrect 3D Swept descriptor values");
        }
    }
    public class PropertyTable : BasePropertyTable {}
    public class MeshManager
    {
        internal List<Mesh> All = new List<Mesh>();
        public Mesh[] GetMeshes()
        {
            TestFem.Scanned=true;
            return All.ToArray();
        }
        public Mesh3dHexBuilder CreateMesh3dHexBuilder(Mesh previous)
        {
            var model=TestFem.Current.BaseFEModel;
            bool next=TestFem.Fault=="multi-3520035" && TestFem.Undos==1 &&
                      All.Count>0 && All.Count<TestFem.Solids;
            TestFem.Require(previous==null && TestFem.Working && TestFem.Marked && TestFem.Active<2 &&
                            TestFem.Recreated && TestFem.Scanned && (All.Count==0 || next),
                "3D Sweep must be an isolated work FEM operation");
            TestFem.Require(model.MeshControls.Mates.Count==TestFem.Solids-1 &&
                (TestFem.Solids==1 || TestFem.MatingTried),"missing preliminary mating");
            TestFem.Require(next || (model.Grid.Nodes.Count==0 && model.Grid.Elements.Count==0),
                "pre-existing 2D mesh or failed sweep not rolled back");
            TestFem.Active++;
            return new Mesh3dHexBuilder();
        }
    }
    public class Mesh3dHexBuilder
    {
        public enum Type {Unset,Automatic,AutomaticMultipleBody}
        public Type CreationType { get; set; }
        public AutoBodies SelectionList = new AutoBodies();
        public ElementTypeBuilder ElementType = new ElementTypeBuilder();
        public PropertyTable PropertyTable = new PropertyTable();
        bool validated;
        public bool Validate()
        {
            PropertyTable.Complete();
            TestFem.Check("validate-906");
            if(TestFem.Fault=="invalid-builder") return false;
            if(TestFem.Fault=="validate-3520035") throw new NXException(3520035);
            TestFem.Validated++; validated=true;
            return true;
        }
        public void Destroy(){ TestFem.Active--; TestFem.Check("destroy"); }
        static int Id(int x,int y,int z) { return 101+3*(x+120*(y+120*z)); }
        // Make a small structured grid for each selected solid. Shared boundary
        // nodes use sparse labels, which must survive sorting and renumbering.
        static FENode Corner(GridData mgr,int x,int y,int z,int n,int k)
        {
            int label=Id(x,y,z);
            FENode node;
            if (!mgr.Nodes.TryGetValue(label,out node))
            {
                node = new FENode {Label=label,Coordinates=new Point3d(x*20.0/n,y*20.0/n,z*10.0/k)};
                mgr.Nodes.Add(label,node);
            }
            return node;
        }
        public Mesh[] CommitMesh()
        {
            var fem=TestFem.Current;
            var mgr=fem.BaseFEModel.Grid;
            TestFem.Require(validated || TestFem.Fault=="validate-3520035","unvalidated sweep");
            bool single=CreationType==Type.Automatic &&
                (TestFem.Fault=="multi-3520035" || TestFem.Fault=="commit-3520035");
            TestFem.Require(single || CreationType==Type.AutomaticMultipleBody ||
                            (TestFem.Solids==1 && CreationType==Type.Automatic),
                            "invalid automatic mode");
            TestFem.Require(SelectionList.Size==(single?1:TestFem.Solids),"incomplete solid selection");
            if(single) TestFem.Require(SelectionList.Contains(fem.Bodies[fem.BaseFEModel.MeshManager.All.Count]),"wrong individual body");
            else foreach (var body in fem.Bodies) TestFem.Require(SelectionList.Contains(body),"CAD or missing CAE body");
            TestFem.Require(ElementType.Solid && ElementType.DestinationCollector.AutomaticMode &&
                ElementType.ElementOrder==ElementTypeBuilder.ElementOrderType.Linear &&
                ElementType.ElementTypeName=="HEX8","automatic 3D HEX8 selection required");
            double size=PropertyTable.Size;
            TestFem.Require(size>0 && !Double.IsInfinity(size),"missing or infinite sweep size");
            TestFem.Attempts++;
            TestFem.LastSize=size;
            TestFem.Check("sweep-906");
            if((TestFem.Fault=="multi-3520035" && !single) || TestFem.Fault=="commit-3520035")
            {
                Corner(mgr,0,0,0,1,1);
                throw new NXException(3520035);
            }
            if (TestFem.Fault=="no-size" || TestFem.Fault=="refine" && size>TestFem.Largest ||
                TestFem.Fault=="fine-limit" && size>6.8 || TestFem.Fault=="min-limit" && size>1)
            {
                // A partial commit must be undone without undoing Mesh Mating.
                Corner(mgr,0,0,0,1,1);
                throw new InvalidOperationException("size rejected by simulated 3D sweep");
            }
            var meshes=new List<Mesh>();
            int n=(int)Math.Ceiling(20/size), k=(int)Math.Ceiling(10/size);
            TestFem.Require(n>0 && n<30,"fixture sweep size out of test range");
            for (int b=0;b<TestFem.Solids;b++)
            {
                if(single && !SelectionList.Contains(fem.Bodies[b])) continue;
                var mesh=new Mesh {Name="zone"+b};
                meshes.Add(mesh);
                fem.BaseFEModel.MeshManager.All.Add(mesh);
                if (TestFem.Fault=="missing-zone" && b==1) continue;
                for(int z=0;z<k;z++)
                for(int y=0;y<n;y++)
                for(int x=b*n;x<(b+1)*n;x++)
                {
                    var nodes=new[] {Corner(mgr,x,y,z,n,k),Corner(mgr,x+1,y,z,n,k),
                        Corner(mgr,x+1,y+1,z,n,k),Corner(mgr,x,y+1,z,n,k),
                        Corner(mgr,x,y,z+1,n,k),Corner(mgr,x+1,y,z+1,n,k),
                        Corner(mgr,x+1,y+1,z+1,n,k),Corner(mgr,x,y+1,z+1,n,k)};
                    if(TestFem.Fault=="inverted") Array.Reverse(nodes,0,4);
                    if(TestFem.Fault=="collapsed") nodes[7]=nodes[6];
                    int id=301+7*mgr.Elements.Count;
                    mgr.Elements.Add(id,new FEElement { Label=id, Mesh=mesh, Nodes=nodes, Zone=b });
                }
            }
            return meshes.ToArray();
        }
    }
    // Private simulation storage. There is intentionally no direct FE
    // creation API for the journal to call, even on recovery.
    internal class GridData
    {
        internal Dictionary<int,FENode> Nodes=new Dictionary<int,FENode>();
        internal Dictionary<int,FEElement> Elements=new Dictionary<int,FEElement>();
    }
    public class DestinationCollectorBuilder
    {
        public bool AutomaticMode { get; set; }
        public MeshCollector ElementContainer;
    }
    public class ElementTypeBuilder
    {
        public enum ElementType { Unset, SweepSolid, QuadShell }
        public enum ElementOrderType { Unset, Linear }
        public ElementType ElementDimension { get; set; }
        public ElementOrderType ElementOrder { get; set; }
        public string ElementTypeName { get; set; }
        public DestinationCollectorBuilder DestinationCollector { get; private set; }
        public ElementTypeBuilder()
        {
            ElementTypeName=TestFem.Fault=="list-3520035"?"HEX8":"NEUTRAL";
            DestinationCollector=new DestinationCollectorBuilder();
        }
        public string[] GetElementTypeNames()
        {
            TestFem.Check("type-list");
            if(TestFem.Fault=="list-3520035" || TestFem.Fault=="unknown-3520035") throw new NXException(3520035);
            return new[] {"HEX20","CHEXA8_EXTRA","QUAD4","HEX8"};
        }
        public bool Solid { get {return ElementDimension==ElementType.SweepSolid;} }
    }
}
