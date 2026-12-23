// Test double only. The production journal is injected at CHECK_BODY.
using System;
using System.Collections.Generic;
using System.IO;
using System.Globalization;
using System.Text;
using Tag=System.Int32;
using FENode=NXOpen.CAE.Node;
using NXOpen.CAE;
using PanelCore;
class NXException:Exception{public int ErrorCode{get{return 1;}}}
class Obj{
 static int next;public Tag Tag=++next;
 public static readonly Dictionary<Tag,Obj> live=new Dictionary<Tag,Obj>();
 public Obj(){live.Add(Tag,this);}
 public string Name{get;set;}
 public void SetName(string value){Name=value;}
}
class Unit{public string TypeName,Abbreviation,Measure="";}
class Units{
 public Unit GetBase(string n){return FindObject(n);}
 public Unit FindObject(string n){return new Unit{TypeName=n,Abbreviation=n};}
 public Unit[] ToArray(){return new Unit[0];}
 public double Convert(Unit a,Unit b,double v){if(a.TypeName!=b.TypeName)throw new Exception("unit");return v;}
}
class Expression{
 public string RightHandSide;public Unit Units;
 public enum UnitsOption{Expression}
 public double GetValueUsingUnits(UnitsOption o){return double.Parse(RightHandSide);}
 public Expression GetExpression(){return this;}
}
class BasePropertyTable:Obj{
 public string DescriptorNeutralName="test",DescriptorSpecificName="test";
 public virtual void SetMaterialPropertyValue(string k,bool inherited,PhysicalMaterial mat){throw new NotSupportedException();}
 public virtual void GetMaterialPropertyValue(string k,out bool inherited,out PhysicalMaterial mat){throw new NotSupportedException();}
 public List<string> keys=new List<string>();
 public Dictionary<string,Expression> data=new Dictionary<string,Expression>();
 bool gate;int control;
 public bool GetBooleanPropertyValue(string k){return gate;}
 public int GetIntegerPropertyValue(string k){return control;}
 public void SetBooleanPropertyValue(string k,bool v){gate=v;if(v && !keys.Contains("specific heat - activation switch"))keys.Add("specific heat - activation switch");}
 public void SetIntegerPropertyValue(string k,int v){control=v;if(v==1 && !keys.Contains("xyZ 701"))keys.Add("xyZ 701");}
 public int GetPropertyCount(){return keys.Count;}
 public string GetPropertyNameByIndex(int i){return keys[i];}
 public string GetBasePropertyType(string k){return k=="enable / thermal data 333"?"Boolean":k=="specific heat - activation switch"?"Integer":k=="MassDensity"?"ScalarFieldWrapper":"Double";}
 public void SetScalarFieldWrapperPropertyValue(string k,Expression x){if(Harness.mode=="realUnits")throw new Exception("wrong expression replaced");data[k]=x;}
 public Expression GetScalarFieldWrapperPropertyValue(string k){return data[k];}
 public double GetDoublePropertyValue(string k){return double.Parse(data[k].RightHandSide);}
 public void SetDoublePropertyValue(string k,double v){SetBaseScalarWithDataPropertyValue(k,v,null);}
 public void GetBaseScalarWithDataPropertyValue(string k,out double v,out Unit u){if(k=="xyZ 701"&&!data.ContainsKey(k)){v=0;u=new Unit{Abbreviation="J/(kg*K)"};return;}v=GetDoublePropertyValue(k);u=data[k].Units;}
 public void SetBaseScalarWithDataPropertyValue(string k,double v,Unit u){data[k]=new Expression{Units=u,RightHandSide=v.ToString("R")};}
}
namespace NXOpen.Utilities{
 static class NXObjectManager{
    public static Obj Get(Tag id){Obj obj;return Obj.live.TryGetValue(id,out obj)?obj:null;}
 }
}
class PhysicalMaterial:Obj{
 public enum Type{Isotropic,Orthotropic}
 public BasePropertyTable table;
 public BasePropertyTable GetPropTable(){return table;}
}
class MatBuilder{
 public string ItemName;public BasePropertyTable ItemPropertyTable=new BasePropertyTable();
 public void Destroy(){}
 public object Commit(){return new PhysicalMaterial{Name=ItemName,table=ItemPropertyTable};}
}
class Options:IDisposable{public PhysicalMaterial Material;public bool MaterialInherited;public void Dispose(){}}
class Vector3d{public double x,y,z;public Vector3d(double a,double b,double c){x=a;y=b;z=c;}}
class Point3d:Vector3d{public Point3d(double a,double b,double c):base(a,b,c){}}
class CS{
 public CS Orientation{get{return this;}}public CS Element{get{return this;}}
 public double Xx,Xy,Xz,Yx,Yy,Yz;
}
namespace NXOpen.CAE{
 class PhysicalPropertyTable:NamedPropertyTable{}
 class NamedPropertyTable:Obj{public PropertyTable PropertyTable=new PropertyTable();}
 class PropertyTable:BasePropertyTable{
 public NamedPropertyTable nested; public string nestedKind;
 public NamedPropertyTable[] GetNamedPropertyTableArrayPropertyValue(string key){return new[]{nested};}
 public object GetReferencePropertyValue(string key){return nested;}
 public string GetPropertyType(string k){return k=="Optical Property"?nestedKind:k=="Material"?"PhysicalMaterial":k=="MaterialCSYS"?"CoordinateSystem":"Double";}
 public Options mat;public CS cs;
 public string GetPropertyDescriptorName(string k){return k;}
 public void SetPhysicalMaterialPropertyValue(string k,Options opt){mat=opt;}
 public Options GetPhysicalMaterialPropertyValue(string k){return mat;}
 public CS GetCoordinateSystemPropertyValue(string k){return cs;}
 public void SetCoordinateSystemPropertyValue(string k,CS v){cs=v;}
 public NamedPropertyTable GetNamedPropertyTablePropertyValue(string k){return nested;}
 public void SetNamedPropertyTablePropertyValue(string k,NamedPropertyTable n){throw new Exception();}
 }
 class MeshCollector:Obj{
 public string CollectorNeutralType="mock";
 public PropertyTable ElementPropertyTable=new PropertyTable();
 public PropertyTable settings;
 }
 class MeshCollectorBuilder{
 public PropertyTable PropertyTable;
 public void Commit(){}
 public bool Validate(){return true;}
 public void Destroy(){}
 }
 class Mesh:Obj{
 public MeshCollector MeshCollector=new MeshCollector();
 public PropertyTable ElementPropertyTable=new PropertyTable();
 public Mesh(){
 MeshCollector.ElementPropertyTable=ElementPropertyTable;
 var t=ElementPropertyTable;
 t.keys.AddRange(new[]{"Thickness","Material","MaterialCSYS","Solar Absorptivity","IR Emissivity"});
 if(Harness.mode=="noOptics"||Harness.mode=="multiError"){
 t.keys.Remove("Solar Absorptivity");t.keys.Remove("IR Emissivity");}
 if(Harness.mode=="multiError"){t.keys.Remove("Thickness");t.keys.Remove("MaterialCSYS");}
 if(Harness.mode=="partial")t.keys.Remove("IR Emissivity");
 if(Harness.mode=="opticTie"){t.keys.Remove("IR Emissivity");t.keys.AddRange(new[]{"IR Emissivity A","IR Emissivity B"});}
 if(Harness.mode=="splitTables"||Harness.mode=="ref"||Harness.mode=="array"){
 t.keys.Remove("IR Emissivity");t.keys.Add("Optical Property");
 t.nested=new NamedPropertyTable();t.nested.PropertyTable.keys.Add("Long Wave Emissivity");
 t.nestedKind=Harness.mode=="ref"?"Reference":Harness.mode=="array"?"NamedPropertyTableArray":"NamedPropertyTable";}
 }
 }
 class Node{public int Label; public P Coordinates;}
 class FEElement{
 public int Label;public Mesh Mesh;public string Shape;
 public Node[] nodes;
 public Node[] GetNodes(){return nodes;}
 static int[][] f={new[]{0,3,2,1},new[]{4,5,6,7},new[]{0,1,5,4},new[]{1,2,6,5},new[]{2,3,7,6},new[]{3,0,4,7}};
 public Node[] GetCornerNodesOnFace(int i){return f[i].Select(j=>nodes[j]).ToArray();}
 public FEElemFace GetElemFace(int i){return new FEElemFace{owner=this,index=i};}
 }
 class FEElemFace:Obj{
 public FEElement owner;public int index;
 public FEElement[] GetElementsAndFaceIds(out int[] ids){ids=new[]{index};return new[]{owner};}
 }
 class RelatedElemMethod:IDisposable{
 public FEElement[] elements;
 public FEElement[] GetElements(){return elements;}
 public void Dispose(){}
 }
 class FreeElemFaceMethod:IDisposable{
 public FEElement[] elements;
 public FEElemFace[] GetFeElemFaces(){
 var faces=new Dictionary<string,FEElemFace>();
 foreach(var e in elements)for(int i=0;i<6;i++){
 var labels=e.GetCornerNodesOnFace(i).Select(n=>n.Label).ToArray();
 Array.Sort(labels);string key=String.Join(",",labels);
 faces[key]=faces.ContainsKey(key)?null:e.GetElemFace(i);
 }
 return faces.Values.Where(f=>f!=null).ToArray();}
 public void Dispose(){}
 }
 class SmartSelectionManager{
 public RelatedElemMethod CreateRelatedElemMethod(Mesh[] meshes,bool visible){
 if(visible)throw new Exception("visible only");
 var ids=new Dictionary<int,bool>();
 foreach(var m in meshes)ids.Add(m.Tag,true);
 return new RelatedElemMethod{elements=MeshManager.items.Where(e=>ids.ContainsKey(e.Mesh.Tag)).ToArray()};}
 public FreeElemFaceMethod CreateFreeElemFaceMethodFromElems(FEElement[] elements,bool visible){
 if(visible||elements.Any(e=>e.Shape!="Hex"))throw new Exception("expected all HEX only");
 return new FreeElemFaceMethod{elements=elements};}
 }
 class ElementTypeBuilder{
 public enum ElementType{QuadShell,Shell}public enum ElementOrderType{Linear}
 public ElementType ElementDimension;public ElementOrderType ElementOrder;
 public string ElementTypeName;public bool AutomaticMode;
 public ElementTypeBuilder DestinationCollector{get{return this;}}
 public string[] GetElementTypeNames(){return new[]{"QUAD4"};}
 }
 class ElementTranslateBuilder{
 public enum NewMeshType{Create}
 public int NumCopy;public string MeshName;
 public ElementTypeBuilder ElementType=new ElementTypeBuilder();
 public enum CopyType{TranslateOnly,CopyTranslate} public enum MethodType{Component}public enum ElemDimensionType{Shell}
 public CopyType CopyOption;public MethodType Method;public ElemDimensionType ElementDimension;
 public bool ExportMesh;public Expression XDistance=new Expression(),YDistance=new Expression(),ZDistance=new Expression();
 public ElementTranslateBuilder ElementSelection{get{return this;}}
 public ElementTranslateBuilder Selection{get{return this;}}
 public object NewMeshOption;public bool DetachNodeOption;
 public ElementTranslateBuilder DetachmentNodes{get{return this;}}
 Dictionary<int,Node> detach=new Dictionary<int,Node>();
 public bool Add(Node n){detach.Add(n.Label,n);return true;}
 List<FEElement> selected=new List<FEElement>();
 public bool Add(FEElement e){selected.Add(e);return true;}
 public void Destroy(){}
 public void Commit(){
 var newMesh=new Mesh();
 var nodes=new Dictionary<int,Node>();
 foreach(var e in selected){
 bool moving=XDistance.RightHandSide!=null;
 bool copy=moving && CopyOption==CopyType.CopyTranslate;
 if(!moving && !DetachNodeOption && !(bool)NewMeshOption)continue;
 if(!moving && DetachNodeOption && e.nodes.Any(n=>!detach.ContainsKey(n.Label)))throw new Exception("shared node missing");
 if(!moving && Harness.mode=="stuck")continue;
 if(!moving && Harness.mode=="throws")throw new NXException();
 var delta=moving?new P(double.Parse(XDistance.RightHandSide),double.Parse(YDistance.RightHandSide),double.Parse(ZDistance.RightHandSide)):new P();
 if(!moving || copy)
 {
   foreach(var n in e.nodes)if(!nodes.ContainsKey(n.Label))nodes.Add(n.Label,new Node{Label=n.Label+1000000,Coordinates=n.Coordinates+delta});
   var arr=e.nodes.Select(n=>nodes[n.Label]).ToArray();
   if(copy)
   {
     if(NumCopy!=1 || (NewMeshType)NewMeshOption!=NewMeshType.Create)throw new Exception("bad copy");
     MeshManager.items.Add(new FEElement{Label=MeshManager.next++,Mesh=newMesh,Shape="Quad",nodes=arr});
   }
   else {e.nodes=arr;e.Label+=5000;if((bool)NewMeshOption)e.Mesh=newMesh;}
 }
 else foreach(var n in e.nodes)if(!nodes.ContainsKey(n.Label)){nodes.Add(n.Label,n);n.Coordinates=n.Coordinates+delta;}
 }}
 }
 class SurfaceCoatBuilder{
 public enum SelectionMethod{ElementFreeFace}
 public SelectionMethod SelectionMethodType;public bool ExportToSolver;
 public ElementTypeBuilder ElementType=new ElementTypeBuilder();
 public SurfaceCoatBuilder ElementFace{get{return this;}}
 public SurfaceCoatBuilder Selection{get{return this;}}
 public List<Node[]> selected=new List<Node[]>();
 public bool Add(FEElemFace f){selected.Add(f.owner.GetCornerNodesOnFace(f.index));return true;}
 public void Destroy(){}
 public Mesh CommitMesh(){
 var mesh=new Mesh();
 foreach(var row in selected)MeshManager.items.Add(new FEElement{Label=MeshManager.next++,Mesh=mesh,Shape="Quad",nodes=row});
 return mesh;}
 }
 class MeshManager:IDisposable{
 public void SetMeshCollectorName(MeshCollector c,string name){c.SetName(name);}
 public MeshCollectorBuilder CreateCollectorBuilder(MeshCollector c,string type){return c.settings==null?null:new MeshCollectorBuilder{PropertyTable=c.settings};}
 public static int next=100000;
 public static List<FEElement> items=new List<FEElement>();
 public MeshManager FeelementLabelMap{get{return this;}}
 public MeshManager NodeElementMgr{get{return this;}}
 public void UpdateFemodel(){}
 public int NumElements{get{return items.Count;}}
 public int AskNextElementLabel(int n){return (int)items.Where(e=>e.Label>n).Min(e=>(double)e.Label);}
 public FEElement GetElement(int n){return items.FirstOrDefault(e=>e.Label==n);}
 public void Dispose(){}
 public SurfaceCoatBuilder CreateSurfaceCoatBuilder(object arg){return new SurfaceCoatBuilder();}
 public ElementTranslateBuilder CreateElementDetachBuilder(){return new ElementTranslateBuilder();}
 public ElementTranslateBuilder CreateElementTranslateBuilder(){return new ElementTranslateBuilder();}
 }
 class Model:MeshManager{public object MeshManager{get{return this;}}}
 class FemPart{
 public bool IsFullyLoaded=true;
 public PartLoadStatus LoadFully(){return null;}
 public PartSaveStatus Save(BasePart.SaveComponents s,BasePart.CloseAfterSave c){return new PartSaveStatus();}

 public SmartSelectionManager SmartSelectionMgr=new SmartSelectionManager();
 public Model BaseFEModel=new Model();
 public Units UnitCollection=new Units();
 public FemPart MaterialManager,PhysicalMaterials,Expressions,FieldManager,ModelingObjectPropertyTables,PhysicalPropertyTables,CoordinateSystems,AssociatedCadPart;
 public string FullPath="cad",FullPathForAssociatedCadPart="cad";
 public FemPart(){MaterialManager=PhysicalMaterials=Expressions=FieldManager=ModelingObjectPropertyTables=PhysicalPropertyTables=CoordinateSystems=AssociatedCadPart=this;}
 public PhysicalPropertyTable CopyPhysicalPropertyTable(PhysicalPropertyTable p){throw new NotSupportedException();}
 public void EditWithUnits(Expression e,Unit want,string v){e.Units=want;e.RightHandSide=v;}
 public Options NewMaterialOptions(){return new Options();}
 public MatBuilder CreatePhysicalMaterialBuilder(PhysicalMaterial.Type k){
 var b=new MatBuilder();b.ItemPropertyTable.keys.AddRange(new[]{"MassDensity","SpecificHeat","ThermalConductivity","KX","KY","KZ"});
 if(k==PhysicalMaterial.Type.Orthotropic){
 if(Harness.mode=="genericX" || Harness.mode=="scalar" || Harness.mode=="missingAxes")b.ItemPropertyTable.keys.Remove("KX");
 if(Harness.mode=="scalar" || Harness.mode=="missingAxes"){
 b.ItemPropertyTable.keys.Remove("KY");b.ItemPropertyTable.keys.Remove("KZ");}
 }
 if(Harness.mode=="realUnits"){
 var t=b.ItemPropertyTable;
 t.keys.Remove("KX");t.keys.Remove("KY");t.keys.Remove("KZ");
 if(k==PhysicalMaterial.Type.Orthotropic)t.keys.AddRange(new[]{"ThermalConductivity2","ThermalConductivity3"});
 t.keys.AddRange(new[]{"LatentHeat","HeatOfFusion","HeatPerDistance","ReferenceDensity"});
 t.data["MassDensity"]=new Expression{RightHandSide="1",Units=new Unit{Measure="Mass Density",TypeName="KilogramPerCubicMeter"}};
 t.data["LatentHeat"]=new Expression{RightHandSide="111",Units=new Unit{TypeName="JoulePerKilogram"}};
 t.data["HeatOfFusion"]=new Expression{RightHandSide="222",Units=new Unit{TypeName="JoulePerKilogram"}};
 t.data["HeatPerDistance"]=new Expression{RightHandSide="333",Units=new Unit{TypeName="WattPerMeter"}};
 }
 if(Harness.mode=="alternate")b.ItemPropertyTable.keys.Add("Alternate mass density");
 if(Harness.mode=="ambiguous"){
 b.ItemPropertyTable.keys.Remove("MassDensity");b.ItemPropertyTable.keys.AddRange(new[]{"Density A","Density B"});}
 if(Harness.mode=="extraK" && k==PhysicalMaterial.Type.Orthotropic)b.ItemPropertyTable.keys.AddRange(new[]{"Other thermal conductivity A","Other thermal conductivity B"});

 if(Harness.mode=="dynamic"){
 b.ItemPropertyTable.keys.Remove("SpecificHeat");b.ItemPropertyTable.keys.Add("enable / thermal data 333");}
 return b;}
 public Expression CreateScalarFieldWrapperWithExpression(Expression e){return e;}
 public Expression CreateSystemExpressionWithUnits(string v,Unit u){return new Expression{RightHandSide=v,Units=u};}
 public NamedPropertyTable CreateModelingObjectPropertyTable(string a,string b,string c,string d,int i){throw new Exception();}
 public NamedPropertyTable CreatePhysicalPropertyTable(string a,string b,string c,string d,int i){throw new Exception();}
 public void GetSolverAndAnalysisType(out string s,out string a){s="NX SPACE SYSTEMS THERMAL";a="Thermal";}
 public CS CreateCoordinateSystem(Point3d p,Vector3d x,Vector3d y){return new CS{Xx=x.x,Xy=x.y,Xz=x.z,Yx=y.x,Yy=y.y,Yz=y.z};}
 }
}
class Harness{public static string mode=Environment.GetEnvironmentVariable("MODE")??"explicit";}
namespace NXOpen{
 class PartLoadStatus:System.IDisposable{public void Dispose(){}}
 class PartSaveStatus:PartLoadStatus{public int NumberUnsavedParts,NumberUnsavedObjects;}
 class BasePart{public enum SaveComponents{False}public enum CloseAfterSave{False}}
 class Session{
 static FemPart cached;
 public static Session GetSession(){return new Session();}
 public Session Parts{get{return this;}}
 public FemPart OpenBaseDisplay(string path,out PartLoadStatus status){
 status=null;
 if(cached!=null)return cached;
 var part=cached=new FemPart{FullPath=path,AssociatedCadPart=new FemPart{FullPath=Environment.GetEnvironmentVariable("RP_CAD")}};
 foreach(var line in File.ReadAllLines(Path.Combine(Environment.GetEnvironmentVariable("RP_FEM_WORK"),"shell-labels.tsv"))){
 var x=line.Split('\t');
 MeshManager.items.Add(new FEElement{Label=int.Parse(x[0]),Mesh=new Mesh()});}
 return part;}
 }
}

namespace PanelCore {
public struct P
{
    public double x, y, z;
    public P(double x, double y, double z = 0)
    {
        this.x = x;
        this.y = y;
        this.z = z;
    }
    public static P operator +(P a, P b)
    {
        return new P(a.x + b.x, a.y + b.y, a.z + b.z);
    }
    public static P operator -(P a, P b)
    {
        return new P(a.x - b.x, a.y - b.y, a.z - b.z);
    }
    public static P operator *(P a, double b)
    {
        return new P(a.x * b, a.y * b, a.z * b);
    }
    public static P operator /(P a, double b)
    {
        return a * (1 / b);
    }
    public double Dot(P b)
    {
        return x * b.x + y * b.y + z * b.z;
    }
    public P Cross(P b)
    {
        return new P(y * b.z - z * b.y, z * b.x - x * b.z, x * b.y - y * b.x);
    }
    public double Det(P b)
    {
        return x * b.y - y * b.x;
    }
    public double Len
    {
        get {
            return Math.Sqrt(Dot(this));
        }
    }
    public P Unit
    {
        get {
            if (Len < 1e-10)
                throw new Exception("방향 벡터의 길이가 0입니다.");
            return this / Len;
        }
    }
    public P Flat
    {
        get {
            return new P(x, y);
        }
    }
    public P Canon
    {
        get {
            double a = Math.Abs(x), b = Math.Abs(y), c = Math.Abs(z);
            return (c >= b && c >= a ? z : b >= a ? y : x) < 0 ? this * (-1) : this;
        }
    }
    public string Key
    {
        get {
            return Math.Round(x * 1e5) + "," + Math.Round(y * 1e5) + "," + Math.Round(z * 1e5);
        }
    }
    public static P Parse(string s)
    {
        double[] a = s.Split(new[] { ',' }).Select(t => double.Parse(t, CultureInfo.InvariantCulture)).ToArray();
        return new P(a[0], a[1], a.Length > 2 ? a[2] : 0);
    }
    public override string ToString()
    {
        return String.Format(CultureInfo.InvariantCulture, "{0:G16},{1:G16},{2:G16}", x, y, z);
    }
    public double Dist(P a, P b)
    {
        P d = b - a;
        double l = d.Dot(d);
        return (this - a - d * (l < 1e-20 ? 0 : Math.Min(1, Math.Max(0, (this - a).Dot(d) / l)))).Len;
    }
}

}
