// NXOpen test double for PartFem.cs and panel's PanelAssembly.vb. No Siemens file is read or written.
// Parts are the JSON files of mocknx.py. The keys "solids", "units", "crash", "slow" (ms), "storage", "tetmax" and
// "badmate" describe how the simulated NX behaves on that part.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Web.Script.Serialization;
using NXOpen.Assemblies;
using NXOpen.CAE;

static class Sim
{
    public static int Builders;
    public static Dictionary<string, object> Read(string file)
    {
        return new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(file));
    }
    public static T Get<T>(Dictionary<string, object> data, string key, T fallback)
    {
        return data.ContainsKey(key) ? (T)Convert.ChangeType(data[key], typeof(T)) : fallback;
    }
    public static void Need(bool ok, string why) { if (!ok) throw new InvalidOperationException("shim: " + why); }
}
namespace NXOpen
{
    public enum Tag { Null }
    public class NXException : Exception
    {
        public int ErrorCode;
        public NXException(int code, string text) : base(text) { ErrorCode = code; }
    }
    public class PartLoadStatus : IDisposable
    {
        public List<string> Lost = new List<string>();
        public int NumberUnloadedParts { get { return Lost.Count; } }
        public int GetStatus(int i) { return 641044; }
        public string GetPartName(int i) { return Lost[i]; }
        public string GetStatusDescription(int i) { return "not found"; }
        public void Dispose() { }
    }
    public class PartSaveStatus : IDisposable
    {
        public int NumberUnsavedParts = 0, NumberUnsavedObjects = 0;
        public void Dispose() { }
    }
    public class PartCloseResponses { }
    public class LoadOptions
    {
        public enum LoadMethod { AsSaved, SearchDirectories }
        public enum LoadComponents { None, All }
        public enum LoadOption { Default, FullyLoad }
        public bool AbortOnFailure = true, AllowSubstitution = true;
        public LoadMethod ComponentLoadMethod;
        public LoadComponents ComponentsToLoad;
        public LoadOption PartLoadOption;
        public string[] Search = new string[0];
        public void SetSearchDirectories(string[] paths, bool[] deep) { Search = paths; }
        public void GetSearchDirectories(out string[] paths, out bool[] deep) { paths = Search; deep = new bool[paths.Length]; }
    }
    public class NXObject { }
    public class Session
    {
        public enum MarkVisibility { Invisible }
        static readonly Session current = new Session();
        public PartCollection Parts = new PartCollection();
        public Update UpdateManager = new Update();
        public static Session GetSession() { return current; }
        public int SetUndoMark(MarkVisibility v, string name) { return 1; }
        public void UndoToMark(int mark, string name) { Parts.Fem.Reset(); }
        public void DeleteUndoMark(int mark, string name) { }
    }
    public class Update
    {
        public int AddObjectsToDeleteList(NXObject[] items) { Session.GetSession().Parts.Fem.BaseFEModel.MeshManager.Template = false; return 0; }
        public int DoUpdate(int mark) { return 0; }
    }
    public class Unit { }
    public class UnitCollection { public Unit GetBase(string name) { Sim.Need(name == "Length", "unit"); return new Unit(); } }
    public class Body { public Tag Tag; public bool IsSolidBody, IsOccurrence; }
    public class BasePart : NXObject
    {
        public enum Units { Millimeters, Inches }
        public enum SaveComponents { False, True }
        public enum CloseAfterSave { False, True }
        public enum CloseModified { CloseModified, DontCloseModified }
        public string FullPath;
        public Units PartUnits;
        public bool IsFullyLoaded = true;
        public UnitCollection UnitCollection = new UnitCollection();
        public PartLoadStatus LoadFully() { return null; }
    }
    public class Part : BasePart
    {
        public ComponentAssembly ComponentAssembly = new ComponentAssembly();
        public List<Body> Bodies = new List<Body>();
        public PartLoadStatus LoadThisPartFully() { return null; }
    }
    public class FileNew
    {
        public string ApplicationName, TemplateFileName, TemplatePresentationName, NewFileName;
        public bool UseBlankTemplate = true, MakeDisplayedPart;
        public BasePart.Units Units = BasePart.Units.Inches;
        public FileNew() { Sim.Builders++; }
        public void AllowTemplatePostPartCreationAction(bool allow) { }
        public NXObject Commit()
        {
            // Only the full path is accepted here, so the fallback order is exercised.
            if (TemplateFileName == null || !Path.IsPathRooted(TemplateFileName)) throw new NXException(1, "template does not exist");
            Sim.Need(File.Exists(TemplateFileName) && !UseBlankTemplate && Units == BasePart.Units.Millimeters, "template");
            Sim.Need(!File.Exists(NewFileName), "overwrite");
            Sim.Need(Path.GetFileNameWithoutExtension(NewFileName) != Path.GetFileNameWithoutExtension(Session.GetSession().Parts.Cad.FullPath), "same base name");
            return Session.GetSession().Parts.Fem = new FemPart { FullPath = NewFileName };
        }
        public void Destroy() { Sim.Builders--; }
    }
    public class PartCollection
    {
        public LoadOptions LoadOptions = new LoadOptions();
        public Part Cad;
        public FemPart Fem;
        public FileNew FileNew() { return new FileNew(); }
        public void CloseAll(BasePart.CloseModified mode, PartCloseResponses r)
        {
            Sim.Need(Sim.Builders == 0, "builder left open");
            Cad = null;
            Fem = null;
        }
        Part Load(string file, PartLoadStatus info)
        {
            var data = Sim.Read(file);
            if (Sim.Get(data, "crash", false)) Environment.Exit(3);
            System.Threading.Thread.Sleep(Sim.Get(data, "slow", 0));
            var part = new Part { FullPath = file, PartUnits = Sim.Get(data, "units", "mm") == "mm" ? BasePart.Units.Millimeters : BasePart.Units.Inches };
            int solids = Sim.Get(data, "solid", true) ? Sim.Get(data, "solids", 1) : 0;
            for (int i = 0; i < solids; i++) part.Bodies.Add(new Body { Tag = (Tag)(i + 1), IsSolidBody = true });
            part.Bodies.Add(new Body { IsOccurrence = true, IsSolidBody = true });
            if (data.ContainsKey("children"))
            {
                var off = Sim.Get(data, "suppressed", "").Split('|');
                part.ComponentAssembly.RootComponent = new Component { Prototype = part, Children = ((System.Collections.ArrayList)data["children"]).Cast<string>().Select(name => {
                    string leaf = Path.GetFileName(name);
                    string found = LoadOptions.Search.Select(d => Path.Combine(d, leaf)).FirstOrDefault(File.Exists);
                    if (found == null) info.Lost.Add(leaf);
                    Part child = found == null ? null : Load(found, info);
                    return new Component { DisplayName = Path.GetFileNameWithoutExtension(leaf), Prototype = child, IsSuppressed = off.Contains(leaf),
                                           Children = child == null || child.ComponentAssembly.RootComponent == null ? new Component[0] : child.ComponentAssembly.RootComponent.Children };
                }).ToArray() };
            }
            return part;
        }
        FemPart LoadFem(string file)
        {
            var data = Sim.Read(file);
            var fem = new FemPart { FullPath = file, Finalized = true, Size = Sim.Get(data, "size", 0.0), AssociatedCadPart = Load((string)data["cad"], new PartLoadStatus()) };
            fem.Attach();
            return fem;
        }
        public BasePart OpenBase(string file, out PartLoadStatus info) { info = null; return LoadFem(file); }
        public BasePart OpenBaseDisplay(string file, out PartLoadStatus info)
        {
            info = new PartLoadStatus();
            if (file.EndsWith(".fem")) return Fem = LoadFem(file);
            if (!file.EndsWith(".afm")) return Cad = Load(file, info);
            var afm = new AssyFemPart { FullPath = file, MasterCadPart = Cad };
            var places = Walk(Cad.ComponentAssembly.RootComponent).ToList();
            foreach (string[] row in File.ReadAllLines(file).Select(x => x.Split('|'))) afm.Model.Add(places[Int32.Parse(row[0])], LoadFem(row[1]));
            return afm;
        }
        public static IEnumerable<Component> Walk(Component c) { return new[] { c }.Concat(c.Children.SelectMany(Walk)); }
        public BasePart NewBaseDisplay(string file, BasePart.Units units) { return new AssyFemPart { FullPath = file }; }
    }
}
namespace NXOpen.UF
{
    public class UFSession { public UFModl Modl = new UFModl(); public static UFSession GetUFSession() { return new UFSession(); } }
    public class UFModl { public void AskBoundingBox(Tag body, double[] box) { box[3] = 300; box[4] = 400; } }
}
namespace NXOpen.Assemblies
{
    public class ComponentAssembly { public Component RootComponent; }
    public class Component
    {
        static int next;
        public int Tag = ++next;
        public object Prototype;
        public string DisplayName;
        public bool IsSuppressed;
        public Component[] Children = new Component[0];
        public Component[] GetChildren() { return Children; }
    }
}
namespace NXOpen.CAE
{
    public enum Type { TestOnly }
    public class BaseFemPart : BasePart
    {
        public enum AxisymAbstractionType { None }
        public void GetSolverAndAnalysisType(out string solver, out string analysis) { solver = "NX SPACE SYSTEMS THERMAL"; analysis = "Thermal"; }
    }
    public class FemPart : BaseFemPart
    {
        public Part AssociatedCadPart;
        public string FullPathForAssociatedCadPart { get { return AssociatedCadPart.FullPath; } }
        public List<CAEBody> Bodies = new List<CAEBody>();
        public FEModel BaseFEModel = new FEModel();
        public PolygonGeometryManager PolygonGeometryMgr = new PolygonGeometryManager();
        public SmartSelectionManager SmartSelectionMgr = new SmartSelectionManager();
        public double Size;
        public bool Finalized;
        public Dictionary<string, object> Data { get { return Sim.Read(AssociatedCadPart.FullPath); } }
        public void Reset() { Size = 0; }
        public void Attach() { Bodies = AssociatedCadPart.Bodies.Where(b => !b.IsOccurrence).Select(b => new CAEBody { Tag = b.Tag }).ToList(); }
        public FemSynchronizeOptions NewFemSynchronizeOptions() { return new FemSynchronizeOptions(); }
        public FemCreationOptions NewFemCreationOptions() { return new FemCreationOptions(); }
        public void FinalizeCreation(FemCreationOptions o)
        {
            AssociatedCadPart = o.Cad;
            Sim.Need(!Finalized && o.Bodies.Length == o.Cad.Bodies.Count - 1, "solid selection");
            Finalized = true;
            Attach();
        }
        public void SetFemAsWork() { }
        public PartSaveStatus Save(SaveComponents c, CloseAfterSave a)
        {
            Sim.Need(Size > 0 && Sim.Builders == 0 && PolygonGeometryMgr.High, "unfinished FEM");
            File.WriteAllText(FullPath, new JavaScriptSerializer().Serialize(new { cad = AssociatedCadPart.FullPath, size = Size, mates = BaseFEModel.MeshControls.Mates.Count }));
            return null;
        }
    }
    public class FemSynchronizeOptions : IDisposable { public void SetAllSynchronizeFlags(bool on) { } public void Dispose() { } }
    public class FemCreationOptions : IDisposable
    {
        public enum UseBodiesOption { VisibleBodies, SelectedBodies }
        public Part Cad;
        public Body[] Bodies;
        public void SetAutoGenIdeal(bool on) { Sim.Need(!on, "extra ideal part"); }
        public void SetCadData(Part part, string path) { Cad = part; }
        public void SetGeometryOptions(UseBodiesOption use, Body[] bodies, FemSynchronizeOptions sync) { Bodies = bodies; }
        public void SetSolverOptions(string s, string a, BaseFemPart.AxisymAbstractionType t) { Sim.Need(s == "NX SPACE SYSTEMS THERMAL" && a == "Thermal", "solver"); }
        public void SetDescription(string[] text) { }
        public void Dispose() { }
    }
    public class CAEBody { public Tag Tag; }
    public class PolygonGeometryManager
    {
        public enum PolygonBodyResolutionType { Low, High }
        public bool High;
        public void SetPolygonBodyResolutionOnFemBodies(PolygonBodyResolutionType level) { High = level == PolygonBodyResolutionType.High; }
        public CAEBody[] SetPolygonBodyResolutionWithRecreate(PolygonBodyResolutionType level, CAEBody[] bodies)
        {
            var fem = Session.GetSession().Parts.Fem;
            Sim.Need(!fem.BaseFEModel.MeshManager.Template, "template mesh left");
            fem.Attach(); // Old CAE bodies become invalid.
            return fem.Bodies.ToArray();
        }
    }
    public class MeshControl { }
    public class MeshMate : MeshControl { }
    public class MeshControlCollection
    {
        public List<MeshControl> Mates = new List<MeshControl>();
        public MeshControl[] ToArray() { return Mates.ToArray(); }
        public MMCCreateBuilder CreateMmcCreateBuilder(MeshMate old) { return new MMCCreateBuilder(); }
    }
    public class BodyList
    {
        public List<CAEBody> Items = new List<CAEBody>();
        public bool Add(CAEBody body) { Items.Add(body); return Session.GetSession().Parts.Fem.Bodies.Contains(body); }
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
        public BodyList AutoSelection = new BodyList();
        public Distance DistTolerance = new Distance();
        public MMCCreateBuilder() { Sim.Builders++; }
        public MeshMate[] CommitMmcs()
        {
            var fem = Session.GetSession().Parts.Fem;
            Sim.Need(Type == Types.AutoCreate && MeshMatingOption == MeshMatingType.GlueCoincident && AutoSelection.Items.Count == fem.Bodies.Count, "mating");
            if (Sim.Get(fem.Data, "badmate", false)) throw new NXException(5, "mating failed");
            for (int i = 1; i < fem.Bodies.Count; i++) fem.BaseFEModel.MeshControls.Mates.Add(new MeshMate());
            return new MeshMate[0];
        }
        public void Destroy() { Sim.Builders--; }
    }
    public class FEModel
    {
        public MeshManager MeshManager = new MeshManager();
        public MeshControlCollection MeshControls = new MeshControlCollection();
        public void UpdateFemodel() { }
    }
    public class Mesh : NXObject { }
    public class MeshManager
    {
        public bool Template = true;
        public Mesh[] GetMeshes() { return Template ? new[] { new Mesh() } : new Mesh[0]; }
        public Mesh3dTetBuilder CreateMesh3dTetBuilder(Mesh old) { return new Mesh3dTetBuilder(); }
    }
    public class DestinationCollectorBuilder { public bool AutomaticMode; }
    public class ElementTypeBuilder
    {
        public enum ElementType { Unset, SweepSolid, FreeSolid }
        public enum ElementOrderType { Any, Linear, Parabolic }
        public ElementType ElementDimension;
        public ElementOrderType ElementOrder;
        public string ElementTypeName = "";
        public DestinationCollectorBuilder DestinationCollector = new DestinationCollectorBuilder();
        public string[] GetElementTypeNames() { return new[] { "Tetrahedron 10", "Tetrahedron 4" }; }
    }
    public class BasePropertyTable
    {
        readonly string[] names = { "midnodes", "surface mesh size variation", "quad mesh overall edge size" };
        public int Midnodes = 1;
        public double Size = 5;
        public int GetPropertyCount() { return names.Length; }
        public string GetPropertyNameByIndex(int i) { return names[i]; }
        public void SetIntegerPropertyValue(string name, int value) { Sim.Need(name == names[0], name); Midnodes = value; }
        public void SetBaseScalarWithDataPropertyValue(string name, double value, Unit unit) { Sim.Need(name == names[2] && unit != null, name); Size = value; }
        public void GetBaseScalarWithDataPropertyValue(string name, out double value, out Unit unit) { value = Size; unit = new Unit(); }
    }
    public class PropertyTable : BasePropertyTable { }
    public class Mesh3dTetBuilder
    {
        public BodyList SelectionList = new BodyList();
        public ElementTypeBuilder ElementType = new ElementTypeBuilder();
        public PropertyTable PropertyTable = new PropertyTable();
        public Mesh3dTetBuilder() { Sim.Builders++; }
        public Mesh[] CommitMesh()
        {
            var fem = Session.GetSession().Parts.Fem;
            Sim.Need(fem.Size == 0 && SelectionList.Items.Count == fem.Bodies.Count && PropertyTable.Midnodes == 0 &&
                     ElementType.ElementDimension == ElementTypeBuilder.ElementType.FreeSolid && ElementType.ElementTypeName == "Tetrahedron 4" &&
                     ElementType.ElementOrder == ElementTypeBuilder.ElementOrderType.Linear && ElementType.DestinationCollector.AutomaticMode, "tet options");
            if (Sim.Get(fem.Data, "storage", false)) throw new NXException(906, "storage");
            fem.Size = PropertyTable.Size;
            if (PropertyTable.Size > Sim.Get(fem.Data, "tetmax", 1e9)) throw new NXException(7, "mesh failed");
            return new[] { new Mesh() };
        }
        public void Destroy() { Sim.Builders--; }
    }
    public class SmartSelectionManager { public RelatedElemMethod CreateRelatedElemMethod(CAEBody[] b, bool adjacent) { return new RelatedElemMethod(); } }
    public class RelatedElemMethod : IDisposable
    {
        public FEElement[] GetElements() { return Enumerable.Range(1, 10).Select(i => new FEElement { Label = i }).ToArray(); }
        public void Dispose() { }
    }
    public class FENode { }
    public class FEElement
    {
        public enum Shapes { Hex, Tet }
        public Shapes Shape = Shapes.Tet;
        public int Label;
        public FENode[] GetNodes() { return new FENode[4]; }
    }
    // ---- Assembly FEM ----
    public class AssyFemPart : BaseFemPart
    {
        public Part MasterCadPart;
        public AssyFEModel Model = new AssyFEModel();
        public AssyFEModel BaseFEModel { get { return Model; } }
        public void FinalizeCreation(Part part, string s, string a, AxisymAbstractionType t, string[] d, bool cyclic, object axis) { MasterCadPart = part; }
        public PartSaveStatus Save(SaveComponents c, CloseAfterSave a)
        {
            var places = PartCollection.Walk(MasterCadPart.ComponentAssembly.RootComponent).ToList();
            File.WriteAllLines(FullPath, Model.GetChildren().Select(o => places.IndexOf(o.Source) + "|" + ((FemPart)o.Target.Prototype).FullPath));
            return null;
        }
    }
    public class FEModelOccurrence { public Component Source, Target; public Component GetComponent() { return Target; } }
    public class AssyFEModel
    {
        readonly Dictionary<int, FEModelOccurrence> items = new Dictionary<int, FEModelOccurrence>();
        public FEModelOccurrence[] GetChildren() { return items.Values.ToArray(); }
        public FEModelOccurrence Add(Component c, FemPart f) { return items[c.Tag] = new FEModelOccurrence { Source = c, Target = new Component { Prototype = f } }; }
        public FEModelOccurrence MapFemToAssemblyComponent(BaseFemPart fem, Component c, bool layer)
        {
            if (Environment.GetEnvironmentVariable("MOCK_MAP_FAIL") != null) throw new NXException(9, "map failed");
            return Add(c, (FemPart)fem);
        }
        public FEModelOccurrence GetMappedFemOccForAssemblyComponent(Component c) { return items[c.Tag]; }
        public Component GetAssemblyComponentForMappedFemOcc(FEModelOccurrence o) { return o.Source; }
    }
}
