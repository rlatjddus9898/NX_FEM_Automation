// NXOpen test double for PartFem.cs and panel's PanelAssembly.vb. No Siemens file is read or written.
// Parts are the JSON files of mocknx.py. The keys "solids", "units", "crash", "crashonce", "slow" (ms), "storage", "tetmax" and
// "badmate", "lostmaterial", "nocoat" (no surface coat), "boxes" ([x,y,z,dx,dy,dz] per solid), "colors" (per solid), "faces" (colours of the faces of
// every solid, the first one is the largest), "nocolor" and "at" (12 numbers per child, row by row) describe how the simulated NX behaves on that part.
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
    public static double[] Row(Dictionary<string, object> data, string key, int i, params double[] fallback)
    {
        if (!data.ContainsKey(key) || ((System.Collections.ArrayList)data[key]).Count <= i) return fallback;
        object item = ((System.Collections.ArrayList)data[key])[i];
        var list = item as System.Collections.ArrayList;
        return (list == null ? new[] { item } : list.ToArray()).Select(Convert.ToDouble).ToArray();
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
    public class TaggedObject { }
    public class NXObject : TaggedObject { }
    public class Builder : NXObject { public virtual NXObject Commit() { return null; } public virtual void Destroy() { } }
    public struct Point3d { public double X, Y, Z; }
    public class NXColor : NXObject
    {
        public struct Rgb { public double R, G, B; }
        public int Value;
        public Rgb GetRgb() { return new Rgb { R = Value * 37 % 256 / 255.0, G = Value * 91 % 256 / 255.0, B = Value * 151 % 256 / 255.0 }; }
    }
    // The colour table of a FEM is not the one of its PRT.
    public class ColorManager { public int Shift; public NXColor Find(int i) { Sim.Need(i > 0 && i <= 216, "color"); return new NXColor { Value = (i - 1 + Shift) % 216 + 1 }; } }
    public interface IParameterizedSurface { }
    public class Face : IParameterizedSurface { public int Color; public double Area; }
    public class MeasureFaces : IDisposable { public double Area; public void Dispose() { } }
    public class MeasureManager { public MeasureFaces NewFaceProperties(Unit a, Unit b, double c, IParameterizedSurface[] f) { return new MeasureFaces { Area = f.Cast<Face>().Sum(x => x.Area) }; } }
    public class Session
    {
        public enum MarkVisibility { Invisible }
        public enum UndoMarkId { None }
        static readonly Session current = new Session();
        public PartCollection Parts = new PartCollection();
        public Update UpdateManager = new Update();
        public static Session GetSession() { return current; }
        public UndoMarkId SetUndoMark(MarkVisibility v, string name) { return (UndoMarkId)1; }
        public void UndoToMark(UndoMarkId mark, string name) { if (name == "Surface Coat") Parts.Fem.BaseFEModel.MeshManager.DropCoats(); else Parts.Fem.Reset(); }
        public void DeleteUndoMark(UndoMarkId mark, string name) { }
    }
    public class Update
    {
        public int AddObjectsToDeleteList(NXObject[] items) { Session.GetSession().Parts.Fem.BaseFEModel.MeshManager.Template = false; return 0; }
        public int DoUpdate(Session.UndoMarkId mark) { return 0; }
    }
    public class Unit { public string TypeName = "", Abbreviation = ""; public double Factor = 1; }
    public class UnitCollection
    {
        static readonly Unit[] all = {
            new Unit { TypeName = "KilogramPerCubicMilliMeter", Factor = 1e9 }, new Unit { TypeName = "KilogramPerCubicMeter" },
            new Unit { TypeName = "Joule per kg K", Abbreviation = "J/kg-K" }, new Unit { TypeName = "Watt per m C", Abbreviation = "W/m-C" } };
        public Unit FindObject(string name) { return new Unit(); }
        public Unit GetBase(string name) { Sim.Need(name == "Length", "unit"); return new Unit(); }
        public Unit[] ToArray() { return all; }
        public double Convert(Unit from, Unit to, double value) { return value * from.Factor / to.Factor; }
    }
    // ---- Materials. Density is a plain scalar here and the other two are field wrappers, as both kinds exist in NX. ----
    public class Expression
    {
        public enum UnitsOption { Base, Expression }
        public double Value;
        public Unit Units;
        public double GetValueUsingUnits(UnitsOption o) { Sim.Need(o == UnitsOption.Expression, "units option"); return Value; }
    }
    public class ExpressionCollection
    {
        public Expression CreateSystemExpressionWithUnits(string value, Unit unit) { return new Expression { Value = Double.Parse(value, System.Globalization.CultureInfo.InvariantCulture), Units = unit }; }
    }
    public enum BasePropertyType { Unknown, Double, ScalarFieldWrapper }
    public class ScalarFieldWrapper { public Expression Inner; public Expression GetExpression() { return Inner; } }
    public class FieldManager { public ScalarFieldWrapper CreateScalarFieldWrapperWithExpression(Expression e) { return new ScalarFieldWrapper { Inner = e }; } }
    public class BasePropertyTable
    {
        readonly string[] names;
        public int Midnodes = 1;
        public double Size = 5;
        public Dictionary<string, Expression> Values = new Dictionary<string, Expression>();
        public BasePropertyTable(params string[] list) { names = list.Length > 0 ? list : new[] { "midnodes", "surface mesh size variation", "quad mesh overall edge size" }; }
        public int GetPropertyCount() { return names.Length; }
        public string GetPropertyNameByIndex(int i) { return names[i]; }
        public BasePropertyType GetBasePropertyType(string name) { return name == "SpecificHeat" || name == "ThermalConductivity" ? BasePropertyType.ScalarFieldWrapper : BasePropertyType.Double; }
        public ScalarFieldWrapper GetScalarFieldWrapperPropertyValue(string name) { return new ScalarFieldWrapper { Inner = Values[name] }; }
        public void SetScalarFieldWrapperPropertyValue(string name, ScalarFieldWrapper value) { Sim.Need(GetBasePropertyType(name) == BasePropertyType.ScalarFieldWrapper, name); Values[name] = value.Inner; }
        public virtual int GetIntegerPropertyValue(string name) { return Midnodes; }
        public virtual void SetIntegerPropertyValue(string name, int value) { Sim.Need(name == names[0], name); Midnodes = value; }
        public void SetBaseScalarWithDataPropertyValue(string name, double value, Unit unit)
        {
            Sim.Need(unit != null && GetBasePropertyType(name) == BasePropertyType.Double, name);
            // NX may store another unit than the one written.
            if (name == "MassDensity") Values[name] = new Expression { Value = value * unit.Factor / 1e9, Units = new Unit { Factor = 1e9 } };
            else { Sim.Need(name == "quad mesh overall edge size", name); Size = value; }
        }
        public void GetBaseScalarWithDataPropertyValue(string name, out double value, out Unit unit)
        {
            value = name == "MassDensity" ? Values[name].Value : Size;
            unit = name == "MassDensity" ? Values[name].Units : new Unit();
        }
    }
    public class PhysicalMaterial : NXObject
    {
        public enum Type { Isotropic, Orthotropic }
        public string Name;
        public BasePropertyTable Table = new BasePropertyTable("Reference Temperature", "MassDensity", "SpecificHeat", "ThermalConductivity");
        public BasePropertyTable GetPropTable() { return Table; }
    }
    public class PhysicalMaterialBuilder
    {
        readonly PhysicalMaterial made = new PhysicalMaterial();
        public string ItemName;
        public BasePropertyTable ItemPropertyTable { get { return made.Table; } }
        public PhysicalMaterialBuilder() { Sim.Builders++; }
        public NXObject Commit()
        {
            made.Name = ItemName;
            Sim.Need(!Session.GetSession().Parts.Fem.MaterialManager.PhysicalMaterials.Items.Any(m => m.Name == ItemName), "duplicate material");
            Session.GetSession().Parts.Fem.MaterialManager.PhysicalMaterials.Items.Add(made);
            return made;
        }
        public void Destroy() { Sim.Builders--; }
    }
    public class PhysicalMaterialCollection : System.Collections.IEnumerable
    {
        public List<PhysicalMaterial> Items = new List<PhysicalMaterial>();
        public System.Collections.IEnumerator GetEnumerator() { return Items.GetEnumerator(); }
        public PhysicalMaterialBuilder CreatePhysicalMaterialBuilder(PhysicalMaterial.Type type) { return new PhysicalMaterialBuilder(); }
    }
    public class MaterialManager { public PhysicalMaterialCollection PhysicalMaterials = new PhysicalMaterialCollection(); }
    public class Body
    {
        public Tag Tag;
        public bool IsSolidBody, IsOccurrence;
        public int Color;
        public double[] Box;
        public Face[] Faces = new Face[0];
        public Face[] GetFaces() { return Faces; }
    }
    public class BasePart : NXObject
    {
        public enum Units { Millimeters, Inches }
        public enum SaveComponents { False, True }
        public enum CloseAfterSave { False, True }
        public enum CloseModified { CloseModified, DontCloseModified }
        public string FullPath;
        public ColorManager Colors = new ColorManager();
        public MeasureManager MeasureManager = new MeasureManager();
        public Units PartUnits;
        public bool IsFullyLoaded = true, IsModified;
        public UnitCollection UnitCollection = new UnitCollection();
        public ExpressionCollection Expressions = new ExpressionCollection();
        public MaterialManager MaterialManager = new MaterialManager();
        public PartLoadStatus LoadFully() { return null; }
    }
    public class Part : BasePart
    {
        public ComponentAssembly ComponentAssembly = new ComponentAssembly();
        public List<Body> Bodies = new List<Body>();
        // An update while opening ("updates") lasts only if the part is saved.
        public PartSaveStatus Save(SaveComponents c, CloseAfterSave a)
        {
            Sim.Need(IsModified && FullPath.EndsWith("_i.prt"), "only an updated *_i.prt may be saved");
            var data = Sim.Read(FullPath);
            data["updates"] = false;
            File.WriteAllText(FullPath, new JavaScriptSerializer().Serialize(data));
            IsModified = false;
            return null;
        }
        public PartLoadStatus LoadThisPartFully() { IsFullyLoaded = Sim.Get(Sim.Read(FullPath), "partial", "") != "stuck"; return null; }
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
            if (Sim.Get(data, "crashonce", false) && file.EndsWith("_i.prt") && !File.Exists(file + ".crashed"))
            {
                File.WriteAllText(file + ".crashed", "");
                Environment.Exit(3);
            }
            System.Threading.Thread.Sleep(Sim.Get(data, "slow", 0));
            var part = new Part { FullPath = file, PartUnits = Sim.Get(data, "units", "mm") == "mm" ? BasePart.Units.Millimeters : BasePart.Units.Inches,
                                  IsModified = file.EndsWith("_i.prt") && Sim.Get(data, "updates", false) };
            int solids = Sim.Get(data, "solid", true) ? Sim.Get(data, "solids", 1) : 0;
            for (int i = 0; i < solids; i++) 
            {
                double[] at = Sim.Row(data, "boxes", i, 0, 0, 0, 300, 400, 0);
                int color = (int)Sim.Row(data, "colors", i, 130)[0];
                var faces = data.ContainsKey("faces") ? ((System.Collections.ArrayList)data["faces"]).Cast<int>().ToArray() : new[] { color };
                part.Bodies.Add(new Body { Tag = (Tag)(i + 1), IsSolidBody = true, Color = color, Box = new[] { at[0], at[1], at[2], at[0] + at[3], at[1] + at[4], at[2] + at[5] },
                                           Faces = faces.Select((c, k) => new Face { Color = c, Area = k == 0 ? 100 : 1 }).ToArray() });
            }
            part.Bodies.Add(new Body { IsOccurrence = true, IsSolidBody = true });
            if (data.ContainsKey("children"))
            {
                var off = Sim.Get(data, "suppressed", "").Split('|');
                part.ComponentAssembly.RootComponent = new Component { Prototype = part, Children = ((System.Collections.ArrayList)data["children"]).Cast<string>().Select((name, index) => {
                    string leaf = Path.GetFileName(name);
                    string found = LoadOptions.Search.Select(d => Path.Combine(d, leaf)).FirstOrDefault(File.Exists);
                    if (found == null) info.Lost.Add(leaf);
                    Part child = found == null ? null : Load(found, info);
                    return new Component { DisplayName = Path.GetFileNameWithoutExtension(leaf), Prototype = child, At = Sim.Row(data, "at", index, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0), IsSuppressed = off.Contains(leaf),
                                           Children = child == null || child.ComponentAssembly.RootComponent == null ? new Component[0] : child.ComponentAssembly.RootComponent.Children };
                }).ToArray() };
            }
            if (part.ComponentAssembly.RootComponent != null) part.ComponentAssembly.RootComponent.Locate(new Component().At);
            return part;
        }
        FemPart LoadFem(string file)
        {
            var data = Sim.Read(file);
            var fem = new FemPart { FullPath = file, Finalized = true, Size = Sim.Get(data, "size", 0.0), AssociatedCadPart = Load((string)data["cad"], new PartLoadStatus()) };
            fem.Stored = data["coat"];
            fem.BaseFEModel.Waiting = Sim.Get(data, "pending", false);
            fem.AssociatedCadPart.IsFullyLoaded = Sim.Get(fem.Data, "partial", "") == "";
            fem.Attach();
            var manager = fem.BaseFEModel.MeshManager;
            manager.Template = false;
            manager.Meshed = true;
            manager.Build(fem);
            if (((System.Collections.ArrayList)data["coat"]).Count > 0) manager.Coats.Add(new Mesh { MeshCollector = new MeshCollector { Tag = (Tag)77, CollectorNeutralType = "ThinShell" } });
            for (int i = 0; i < fem.Bodies.Count; i++) manager.Meshes[i].Shown.Value = (int)Sim.Row(data, "shown", i, 0)[0];
            fem.PolygonGeometryMgr.High = true;
            foreach (Dictionary<string, object> m in data.ContainsKey("materials") ? (System.Collections.ArrayList)data["materials"] : new System.Collections.ArrayList())
            {
                var material = new PhysicalMaterial { Name = (string)m["name"] };
                var v = ((System.Collections.ArrayList)m["values"]).Cast<object>().Select(Convert.ToDouble).ToArray();
                for (int i = 0; i < 3; i++) material.Table.Values[new[] { "MassDensity", "SpecificHeat", "ThermalConductivity" }[i]] = new Expression { Value = v[i], Units = new Unit() };
                fem.MaterialManager.PhysicalMaterials.Items.Add(material);
                if (Sim.Get(data, "lost", false) || material.Name != Sim.Get(data, "used", "")) continue;
                var card = new PhysicalPropertyTable();
                card.PropertyTable.Links["material"] = material;
                manager.Collector.ElementPropertyTable.Cards["Solid Property"] = card;
            }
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
            foreach (string[] row in File.ReadAllLines(file).Select(x => x.Split('|'))) { afm.Model.Add(places[Int32.Parse(row[0])], LoadFem(row[1])); afm.Basis = row[2]; }
            return afm;
        }
        public static IEnumerable<Component> Walk(Component c) { return new[] { c }.Concat(c.Children.SelectMany(Walk)); }
        public BasePart NewBaseDisplay(string file, BasePart.Units units) { return new AssyFemPart { FullPath = file }; }
    }
}
namespace NXOpen.UF
{
    public class UFSession { public UFModl Modl = new UFModl(); public UFAssem Assem = new UFAssem(); public static UFSession GetUFSession() { return new UFSession(); } }
    public class UFModl { public void AskBoundingBox(Tag body, double[] box) { Session.GetSession().Parts.Cad.Bodies.First(b => b.Tag == body).Box.CopyTo(box, 0); } }
    public class UFAssem
    {
        // Relative to the root part, also for a nested component.
        public void AskTransformOfOcc(Tag occurrence, double[,] m)
        {
            double[] t = Component.All[occurrence].World;
            for (int i = 0; i < 12; i++) m[i / 4, i % 4] = t[i];
            m[3, 3] = 1;
        }
    }
}
namespace NXOpen.Assemblies
{
    public class ComponentAssembly { public Component RootComponent; }
    public class Component
    {
        static int next;
        public static readonly Dictionary<Tag, Component> All = new Dictionary<Tag, Component>();
        public Tag Tag = (Tag)(++next);
        public Component() { All[Tag] = this; }
        public double[] At = { 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0 }, World;
        public void Locate(double[] parent)
        {
            World = new double[12];
            for (int r = 0; r < 3; r++)
                for (int c = 0; c < 4; c++)
                    World[r * 4 + c] = parent[r * 4] * At[c] + parent[r * 4 + 1] * At[4 + c] + parent[r * 4 + 2] * At[8 + c] + (c == 3 ? parent[r * 4 + 3] : 0);
            foreach (Component child in Children) child.Locate(World);
        }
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
        public FieldManager FieldManager = new FieldManager();
        public PhysicalPropertyTableCollection PhysicalPropertyTables = new PhysicalPropertyTableCollection();
        public Dictionary<string, object> Data { get { return Sim.Read(AssociatedCadPart.FullPath); } }
        public FemPart() { Colors.Shift = 7; }
        public void Reset() { Size = 0; }
        public void Attach() { Bodies = AssociatedCadPart.Bodies.Where(b => !b.IsOccurrence).Select(b => new CAEBody { Tag = b.Tag, Box = b.Box }).Reverse().ToList(); }
        public FemSynchronizeOptions NewFemSynchronizeOptions() { return new FemSynchronizeOptions(); }
        public FemCreationOptions NewFemCreationOptions() { return new FemCreationOptions(); }
        public void FinalizeCreation(FemCreationOptions o)
        {
            AssociatedCadPart = o.Cad;
            Sim.Need(!Finalized && o.Bodies.Length == o.Cad.Bodies.Count - 1, "solid selection");
            Finalized = true;
            Attach();
        }
        public object Stored;
        // Corner coordinates of every shell, for the Python stand-in.
        object CoatData()
        {
            return Stored ?? BaseFEModel.MeshManager.Coats.SelectMany(m => m.Shells).Select(e => e.Nodes.SelectMany(n => new[] { n.Coordinates.X, n.Coordinates.Y, n.Coordinates.Z }).ToArray()).ToArray();
        }
        static readonly Dictionary<string, int> corners = new Dictionary<string, int>();
        /// The triangles of the coat. A corner has the same label in all of them.
        public IEnumerable<FEElement> CoatElements()
        {
            int label = 162 * Bodies.Count;
            foreach (System.Collections.IEnumerable row in (System.Collections.IEnumerable)CoatData())
            {
                double[] v = row.Cast<object>().Select(x => Convert.ToDouble(x)).ToArray();
                var nodes = new List<FENode>();
                for (int i = 0; i < 9; i += 3)
                {
                    int number;
                    string key = v[i].ToString("R") + "|" + v[i + 1].ToString("R") + "|" + v[i + 2].ToString("R");
                    if (!corners.TryGetValue(key, out number)) corners.Add(key, number = 100001 + corners.Count);
                    nodes.Add(new FENode { Label = number, Coordinates = new Point3d { X = v[i], Y = v[i + 1], Z = v[i + 2] } });
                }
                yield return new FEElement { Shape = FEElement.Shapes.Tri, Label = ++label, Nodes = nodes.ToArray(), Mesh = BaseFEModel.MeshManager.Coats[0] };
            }
        }
        public int CoatCount { get { return ((System.Collections.ICollection)CoatData()).Count; } }
        public void SetFemAsWork() { }
        public PartSaveStatus Save(SaveComponents c, CloseAfterSave a)
        {
            Sim.Need(Size > 0 && Sim.Builders == 0 && PolygonGeometryMgr.High, "unfinished FEM");
            File.WriteAllText(FullPath, new JavaScriptSerializer().Serialize(new { cad = AssociatedCadPart.FullPath, pending = !Finalized ? false : Stored == null && Sim.Get(Data, "stale", false), size = Size, mates = BaseFEModel.MeshControls.Mates.Count,
                tets = 162 * Bodies.Count, coat = CoatData(), coats = BaseFEModel.MeshManager.Coats.Select(m => m.Name + "|" + ((MeshCollector)m.MeshCollector).Name + "|" + ((MeshCollector)m.MeshCollector).ThinShell.Kind + "|" + m.Shown.Value).ToArray(),
                used = BaseFEModel.MeshManager.Used, shown = BaseFEModel.MeshManager.Meshes.Select(m => m.Shown.Value).ToArray(), lost = Sim.Get(Data, "lostmaterial", false),
                materials = MaterialManager.PhysicalMaterials.Items.Select(m => new { name = m.Name, values = m.Table.Values.Values.Select(v => v.Value * v.Units.Factor).ToArray() }).ToArray() }));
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
    public class CAEBody { public Tag Tag; public double[] Box; }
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
        public FEElementLabelMap FeelementLabelMap { get { return new FEElementLabelMap(); } }
        public MeshManager MeshManager = new MeshManager();
        public MeshControlCollection MeshControls = new MeshControlCollection();
        public bool Waiting;
        public bool AskUpdatePending() { return Waiting; }
        public void UpdateFemodel()
        {
            var fem = Session.GetSession().Parts.Fem;
            if (Waiting) Sim.Need(fem.AssociatedCadPart.IsFullyLoaded, "Part has to be fully loaded for working on CAE model update");
            Waiting = false;
        }
    }
    public class MeshDisplaySettings : IDisposable
    {
        public Mesh Owner;
        public NXColor Color
        {
            get { return Owner.Shown; }
            set { if (!Sim.Get(Session.GetSession().Parts.Fem.Data, "nocolor", false)) Owner.Shown = value; }
        }
        public void Dispose() { }
    }
    public interface IMesh { }
    public class Mesh : NXObject, IMesh
    {
        static int next;
        public Tag Tag = (Tag)(++next);
        public NXColor Shown = new NXColor();
        public string Name = "";
        public FEElement[] Shells;
        public void SetName(string name) { Name = name; }
        public MeshCollector MeshCollector;
        public MeshDisplaySettings GetMeshDisplaySettings() { return new MeshDisplaySettings { Owner = this }; }
    }
    public class MeshManager
    {
        public bool Template = true;
        public bool Meshed;
        public MeshCollector Collector = new MeshCollector();
        public string Used { get { var t = Collector.ElementPropertyTable; return t.Cards.ContainsKey("Solid Property") ? t.Cards["Solid Property"].PropertyTable.Links["material"].Name : ""; } }
        public List<Mesh> Meshes = new List<Mesh>();
        public void Build(FemPart fem) { Meshes = fem.Bodies.Select(b => new Mesh { MeshCollector = Collector }).ToList(); }
        public Mesh[] GetMeshes() { return Template ? new[] { new Mesh() } : Meshes.Concat(Coats).ToArray(); }
        public List<Mesh> Coats = new List<Mesh>();
        public void DropCoats() { Coats.Clear(); }
        public MeshCollectorBuilder CreateCollectorBuilder(MeshCollector c, string type)
        {
            Sim.Need(type == "Solid" || type == "ThinShell", type);
            Sim.Need(c != null || type == "ThinShell", "collector");
            return new MeshCollectorBuilder(c ?? new MeshCollector { Tag = (Tag)77, CollectorNeutralType = "ThinShell" });
        }
        public SurfaceCoatBuilder CreateSurfaceCoatBuilder(Mesh old) { return new SurfaceCoatBuilder(); }
        public void MoveMeshToNewCollector(Mesh mesh, bool own, MeshCollector from, MeshCollector to) { Sim.Need(mesh.MeshCollector == from, "collector"); mesh.MeshCollector = to; }
        public void SetMeshCollectorName(MeshCollector c, string name) { c.Name = name; }
        public Mesh3dTetBuilder CreateMesh3dTetBuilder(Mesh old) { return new Mesh3dTetBuilder(); }
    }
    public class DestinationCollectorBuilder { public bool AutomaticMode; }
    public class ElementTypeBuilder
    {
        public enum ElementType { Unset, SweepSolid, FreeSolid, Shell }
        public enum ElementOrderType { Any, Linear, Parabolic }
        public ElementType ElementDimension;
        public ElementOrderType ElementOrder;
        public string ElementTypeName = "";
        public DestinationCollectorBuilder DestinationCollector = new DestinationCollectorBuilder();
        public string[] GetElementTypeNames() { return ElementDimension == ElementType.Shell ? new[] { "Tri 6 Thin Shell", "TRI3 Thin Shell" } : new[] { "Tetrahedron 10", "Tetrahedron 4" }; }
    }
    public class PropertyTable : BasePropertyTable
    {
        public Dictionary<string, NamedPropertyTable> Cards = new Dictionary<string, NamedPropertyTable>();
        public Dictionary<string, PhysicalMaterial> Links = new Dictionary<string, PhysicalMaterial>();
        public PropertyTable(params string[] names) : base(names) { }
        public string GetPropertyType(string name) { return name == "material" || name == "Coating Material" ? "PhysicalMaterial" : name.EndsWith("Property") ? "NamedPropertyTable" : "Double"; }
        public string GetPropertyDescriptorName(string name) { return name == "Solid Property" ? "PSOLID_TEST" : ""; }
        public NamedPropertyTable GetNamedPropertyTablePropertyValue(string name) { return Cards.ContainsKey(name) ? Cards[name] : null; }
        public void SetNamedPropertyTablePropertyValue(string name, NamedPropertyTable card) { Cards[name] = card; }
        public void SetMaterialPropertyValue(string name, bool inherited, PhysicalMaterial m) { Sim.Need(name == "material" && !inherited, name); Links[name] = m; }
        public void GetMaterialPropertyValue(string name, out bool inherited, out PhysicalMaterial m) { inherited = !Links.ContainsKey(name); m = inherited ? null : Links[name]; }
    }
    public class NamedPropertyTable { public PropertyTable PropertyTable = new PropertyTable("integration", "Coating Material", "material"); }
    public class PhysicalPropertyTable : NamedPropertyTable { }
    public class PhysicalPropertyTableCollection
    {
        public PhysicalPropertyTable CreatePhysicalPropertyTable(string type, string solver, string language, string name, int label) { Sim.Need(type == "PSOLID_TEST", type); return new PhysicalPropertyTable(); }
    }
    public class MeshCollector : NXObject
    {
        public Tag Tag;
        public string Name = "", CollectorNeutralType = "Solid";
        public ShellTable ThinShell = new ShellTable();
        public PropertyTable ElementPropertyTable = new PropertyTable("Radiation Property", "Solid Property");
    }
    public class ShellTable : PropertyTable
    {
        public int Kind;
        public ShellTable() : base("type") { }
        public override void SetIntegerPropertyValue(string name, int value) { Sim.Need(name == "type", name); Kind = value; }
        public override int GetIntegerPropertyValue(string name) { return Kind; }
    }
    public class ElementFaceSelection { public List<TaggedObject> Items = new List<TaggedObject>(); public bool Add(TaggedObject[] o) { Items.AddRange(o); return true; } }
    public class SelectElementsBuilder { public ElementFaceSelection Selection = new ElementFaceSelection(); }
    public class SurfaceCoatBuilder
    {
        public enum SelectionMethod { ThreeDimensionMesh, ElementFreeFace, Geometry }
        public SelectionMethod SelectionMethodType;
        public bool ExportToSolver;
        public ElementTypeBuilder ElementType = new ElementTypeBuilder();
        public SelectElementsBuilder ElementFace = new SelectElementsBuilder();
        public SurfaceCoatBuilder() { Sim.Builders++; }
        public Mesh CommitMesh()
        {
            var fem = Session.GetSession().Parts.Fem;
            Sim.Need(ElementType.ElementDimension == ElementTypeBuilder.ElementType.Shell && ElementType.ElementTypeName == "TRI3 Thin Shell" && ExportToSolver &&
                     SelectionMethodType == SelectionMethod.ElementFreeFace && ElementType.DestinationCollector.AutomaticMode, "coat options");
            if (Sim.Get(fem.Data, "nocoat", false)) throw new NXException(8, "coat failed");
            var mesh = new Mesh { MeshCollector = new MeshCollector { Tag = (Tag)66, CollectorNeutralType = "ThinShell" } };
            mesh.Shells = ElementFace.Selection.Items.Cast<FEElemFace>().Select(f => new FEElement { Shape = FEElement.Shapes.Tri, Nodes = f.Nodes, Mesh = mesh }).ToArray();
            fem.BaseFEModel.MeshManager.Coats.Add(mesh);
            return mesh;
        }
        public void Destroy() { Sim.Builders--; }
    }
    public class MeshCollectorBuilder
    {
        readonly MeshCollector owner;
        public PropertyTable PropertyTable = new PropertyTable("Radiation Property", "Solid Property");
        public MeshCollectorBuilder(MeshCollector c)
        {
            owner = c;
            if (c.CollectorNeutralType == "ThinShell") PropertyTable = c.ThinShell;
            Sim.Builders++;
        }
        public NXObject Commit() { if (owner.CollectorNeutralType != "ThinShell") owner.ElementPropertyTable = PropertyTable; return owner; }
        public void Destroy() { Sim.Builders--; }
    }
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
            fem.BaseFEModel.MeshManager.Build(fem);
            return fem.BaseFEModel.MeshManager.GetMeshes();
        }
        public void Destroy() { Sim.Builders--; }
    }
    public class SmartSelectionManager { public RelatedElemMethod CreateRelatedElemMethod(CAEBody[] b, bool adjacent) { return new RelatedElemMethod { Body = b[0] }; }
        public RelatedElemMethod CreateRelatedElemMethod(Mesh[] m, bool adjacent) { var fem = Session.GetSession().Parts.Fem; return new RelatedElemMethod { Body = fem.Bodies[fem.BaseFEModel.MeshManager.Meshes.IndexOf(m[0])], Own = true }; }
        public FreeElemFaceMethod CreateFreeElemFaceMethodFromElems(FEElement[] e, bool adjacent) { return new FreeElemFaceMethod { Elements = e }; }
    }
    public class FEElemFace : NXObject
    {
        public FENode[] Nodes;
        public FEElement[] GetElementsAndFaceIds(out int[] ids) { ids = new[] { 0 }; return new[] { new FEElement { Nodes = Nodes } }; }
    }
    public class FreeElemFaceMethod : IDisposable
    {
        public FEElement[] Elements;
        public FEElemFace[] GetFeElemFaces()
        {
            var free = new Dictionary<string, FENode[]>();
            foreach (FEElement e in Elements)
                for (int skip = 0; skip < 4; skip++)
                {
                    FENode[] face = e.Nodes.Where((n, i) => i != skip).ToArray();
                    string key = String.Join(",", face.Select(n => n.Label).OrderBy(n => n));
                    if (!free.Remove(key)) free[key] = face;
                }
            return free.Values.Select(n => new FEElemFace { Nodes = n }).ToArray();
        }
        public void Dispose() { }
    }
    public class RelatedElemMethod : IDisposable
    {
        public CAEBody Body;
        public bool Own; // elements of the mesh alone
        /// A box of n x n x n cells with six tetrahedra each.
        public FEElement[] GetElements()
        {
            var fem = Session.GetSession().Parts.Fem;
            const int n = 3;
            var nodes = new FENode[(n + 1) * (n + 1) * (n + 1)];
            Func<int, int, int, int> at = (x, y, z) => x + (n + 1) * (y + (n + 1) * z);
            double[] b = Body.Box;
            for (int z = 0; z <= n; z++) for (int y = 0; y <= n; y++) for (int x = 0; x <= n; x++)
                nodes[at(x, y, z)] = new FENode { Label = at(x, y, z) + 1, Coordinates = new Point3d {
                    X = b[0] + (b[3] - b[0]) * x / n, Y = b[1] + (b[4] - b[1]) * y / n, Z = b[2] + (b[5] - b[2]) * z / n } };
            var mesh = fem.BaseFEModel.MeshManager.Meshes[fem.Bodies.IndexOf(Body)];
            var list = new List<FEElement>();
            var order = new[] { new[] { 0, 1, 2 }, new[] { 0, 2, 1 }, new[] { 1, 0, 2 }, new[] { 1, 2, 0 }, new[] { 2, 0, 1 }, new[] { 2, 1, 0 } };
            for (int z = 0; z < n; z++) for (int y = 0; y < n; y++) for (int x = 0; x < n; x++)
                foreach (int[] path in order)
                {
                    var p = new[] { x, y, z };
                    var tet = new List<FENode> { nodes[at(x, y, z)] };
                    foreach (int axis in path) { p[axis]++; tet.Add(nodes[at(p[0], p[1], p[2])]); }
                    list.Add(new FEElement { Label = list.Count + 1, Nodes = tet.ToArray(), Mesh = mesh });
                }
            // A coat lies on the same body.
            if (!Own && fem.BaseFEModel.MeshManager.Coats.Count > 0)
                list.AddRange(fem.CoatElements());
            return list.ToArray();
        }
        public void Dispose() { }
    }
    public class FEElementLabelMap : IDisposable
    {
        public int NumElements { get { if (Environment.GetEnvironmentVariable("MOCK_NO_SHELLS") != null) throw new NXException(5, "no map"); var fem = Session.GetSession().Parts.Fem; return 162 * fem.Bodies.Count + fem.CoatCount; } }
        public int AskNextElementLabel(int label) { return label + 1; }
        public FEElement GetElement(int label)
        {
            var fem = Session.GetSession().Parts.Fem;
            int coat = label - 162 * fem.Bodies.Count;
            return coat > 0 ? fem.CoatElements().ElementAt(coat - 1) : new FEElement { Label = label };
        }
        public void Dispose() { }
    }
    public class FENode { public int Label; public Point3d Coordinates; }
    public class FEElement
    {
        public enum Shapes { Hex, Tet, Tri }
        public Shapes Shape = Shapes.Tet;
        public int Label;
        public FENode[] Nodes;
        public IMesh Mesh;
        public FENode[] GetNodes() { return Nodes; }
        public FENode[] GetCornerNodesOnFace(int id) { return Nodes; }
    }
    // ---- Assembly FEM ----
    public class AssyFemPart : BaseFemPart
    {
        public Part MasterCadPart;
        public string Basis = "Default";
        public ModelDisplayBuilder CreateModelDisplayBuilder() { return new ModelDisplayBuilder { Owner = this }; }
        public AssyFEModel Model = new AssyFEModel();
        public AssyFEModel BaseFEModel { get { return Model; } }
        public void FinalizeCreation(Part part, string s, string a, AxisymAbstractionType t, string[] d, bool cyclic, object axis) { MasterCadPart = part; }
        public PartSaveStatus Save(SaveComponents c, CloseAfterSave a)
        {
            var places = PartCollection.Walk(MasterCadPart.ComponentAssembly.RootComponent).ToList();
            File.WriteAllLines(FullPath, Model.GetChildren().Select(o => places.IndexOf(o.Source) + "|" + ((FemPart)o.Target.Prototype).FullPath + "|" + Basis +
                "|" + String.Join(",", o.Source.World.Select(v => v.ToString("R", System.Globalization.CultureInfo.InvariantCulture)))));
            return null;
        }
    }
    public class ModelDisplayBuilder : Builder
    {
        public enum ElmClrBasis { Default, ElemColl, ProtoElemColl }
        public AssyFemPart Owner;
        public ElmClrBasis ElementColorCycler { get; set; }
        public ModelDisplayBuilder() { Sim.Builders++; }
        public override NXObject Commit() { Owner.Basis = ElementColorCycler.ToString(); return null; }
        public override void Destroy() { Sim.Builders--; }
    }
    public class FEModelOccurrence { public Component Source, Target; public Component GetComponent() { return Target; } }
    public class AssyFEModel
    {
        readonly Dictionary<Tag, FEModelOccurrence> items = new Dictionary<Tag, FEModelOccurrence>();
        public FEModelOccurrence[] GetChildren() { return items.Values.ToArray(); }
        public FEModelOccurrence Add(Component c, FemPart f) { return items[c.Tag] = new FEModelOccurrence { Source = c, Target = new Component { Prototype = f, World = c.World } }; }
        public FEModelOccurrence MapFemToAssemblyComponent(BaseFemPart fem, Component c, bool layer)
        {
            if (Environment.GetEnvironmentVariable("MOCK_MAP_FAIL") != null) throw new NXException(9, "map failed");
            return Add(c, (FemPart)fem);
        }
        public FEModelOccurrence GetMappedFemOccForAssemblyComponent(Component c) { if (!items.ContainsKey(c.Tag)) throw new NXException(12, "not mapped"); return items[c.Tag]; }
        public Component GetAssemblyComponentForMappedFemOcc(FEModelOccurrence o) { return o.Source; }
    }
}
