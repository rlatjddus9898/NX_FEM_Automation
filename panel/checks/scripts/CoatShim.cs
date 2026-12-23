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
class Session{
 public enum MarkVisibility{Invisible}
 public Session UpdateManager{get{return this;}}
 public object[] GetObjectsOnDeleteList(){return new object[0];}
 public int SetUndoMark(MarkVisibility v,string s){return 1;}
 public void DeleteUndoMark(int i,string s){}
 public void ClearErrorList(){}public void ClearDeleteList(){}
 Mesh pending;
 public int AddObjectsToDeleteList(Mesh[] m){pending=m[0];return 0;}
 public int DoUpdate(int i){MeshManager.items.RemoveAll(e=>e.Mesh==pending);return 0;}
}
class Harness{
 static Session session=new Session();
 public static string mode;

 static FemPart part=new FemPart();
 static string phase="Sheets";
 static string Val(string s){
 if(s=="Name0")return "Honeycomb_CORE_AL";
 if(s=="Name1")return "AL2024-T3";
 if(s=="Name2")return "TestLower";
 if(s=="LayerPhase")return phase;
 if(s=="DetachMode")return mode;
 if(mode=="inPlane"){
 if(s=="LayerX")return "0.8,0.6,0";
 if(s=="LayerY")return "-0.6,0.8,0";
 if(s=="LayerZ")return "0,0,1";
 if(s=="Layer0")return "0,200,900,2,2,3,0.13,0.03";}
 if(s=="LayerX")return "0,1,0";
 if(s=="LayerY")return "0,0,1";
 if(s=="LayerZ")return "1,0,0";
 if(s=="Layer0" && mode=="scalar")return "0,50,880,1,1,1,0.3,0.5";
 if(s=="Layer0")return "0,50,880,1,2,3,0.3,0.5";
 if(s=="Layer1")return "0.4,2700,900,167,167,167,0.2,0.8";
 if(s=="Layer2")return "0.6,2750,890,123,123,123,0.4,0.7";
 if(s=="WorkPart")return "cad";
 return s;}
 static string R(double d){return d.ToString("R");}
 static double Num(string s){return 2;}
 static void Need(bool ok,string msg){if(!ok)throw new Exception(msg);}
 static void Log(string m){}
 static void Stage(string m){}
 static string FileAt(string k){return k;}
 static P V(P p){return p;}
 static string Norm(string s){return s.Replace(" ","").ToUpperInvariant();}
 static bool LinearName(string n,bool solid){return n=="QUAD4";}
 static bool SamePath(string a,string b){return a==b;}
 static void VerifyMating(FemPart f){}
 static void ThermalReadback(FemPart f,bool c){}
 static object OpenDocument(string a,bool b){return part;}
 static void Save(FemPart f){}
 // CHECK_BODY
 static void Reject(string name){
 try{Coating(true);}catch(Exception e){Console.WriteLine("PASS rejected "+name+" / "+e.Message);return;}
 throw new Exception("accepted "+name);}
 static void Main(string[] args){
 mode=args.Length==0?"explicit":args[0];
 var nodes=new List<Node>();var lines=new List<string>();
 for(int i=0;i<8;i++){
 var p=new P((i/4)*30,i%4==1||i%4==2?50:0,(i/2)%2*75);
 if(mode=="inPlane")p=new P(p.y,p.z,p.x);
 nodes.Add(new Node{Label=i+1,Coordinates=p});lines.Add("N,"+(i+1)+","+p);}
 MeshManager.items.Add(new FEElement{Shape="Hex",Label=1,Mesh=new Mesh(),nodes=nodes.ToArray()});
 lines.AddRange(new[]{"0,1,1,2,3,4,5,6,7,8","1,2,5,6,7,8","2,3,4,3,2,1"});File.WriteAllLines("panel.csv",lines);
 if(mode=="stuck" || mode=="throws"){
 try{Coating(false);}catch(Exception){
 Need(File.Exists("detach.failed") && nodes[0].Coordinates.x==0,"failure marker or original core");
 Console.WriteLine("PASS blocked detach "+mode);return;}
 throw new Exception("failed detach accepted");}
 Coating(false);Coating(true);
 Need(File.ReadAllText("sheets.result")=="PASS|1|1|1|3" && !File.Exists("optics-set.txt"),"premature property access");
 Console.WriteLine("PASS independent upper/lower QUAD before properties");
 phase="Properties";
 Need(!File.Exists("field-map.tsv"),"unexpected manual profile");
 if(mode=="realUnits"){
 Coating(false);Coating(true);
 var t=MeshManager.items[0].Mesh.ElementPropertyTable.mat.Material.table;
 Need(t.GetDoublePropertyValue("MassDensity")==50 && t.GetDoublePropertyValue("SpecificHeat")==880,"bad cp");
 Need(t.GetDoublePropertyValue("ThermalConductivity")==1 && t.GetDoublePropertyValue("ThermalConductivity2")==2 && t.GetDoublePropertyValue("ThermalConductivity3")==3,"bad axes");
 Need(t.GetDoublePropertyValue("LatentHeat")==111 && t.GetDoublePropertyValue("HeatOfFusion")==222 && t.GetDoublePropertyValue("HeatPerDistance")==333,"unrelated unit changed");
 var log=File.ReadAllLines("material-readback.tsv");
 Need(log.Length==4 && log[1].Contains("\t50\t880\t1\t2\t3\t")&&log[2].Contains("\t0.4\t2700\t900\t167\t")&&log[3].Contains("\t0.6\t2750\t890\t123\t"),"actual values missing");
 Console.WriteLine("PASS native wrapper edit, K/2/3, readback and latent heat excluded");return;}
 if(mode=="inPlane"){
 MeshManager.items[0].Mesh.ElementPropertyTable.keys.Remove("MaterialCSYS");
 Coating(false);Coating(true);
 Console.WriteLine("PASS in-plane rotation with equal Kx and Ky");return;}
 if(mode=="dynamic"){
 Coating(false);Coating(true);
 var t=MeshManager.items[0].Mesh.ElementPropertyTable.mat.Material.table;
 Need(t.GetDoublePropertyValue("xyZ 701")==880 && t.GetBooleanPropertyValue("enable / thermal data 333") && t.GetIntegerPropertyValue("specific heat - activation switch")==1,"control stage");
 Console.WriteLine("PASS dump -> bool -> integer -> newly exposed scalar -> readback");return;}
 if(mode=="stale"){
 File.WriteAllText("field-map.tsv","invalid legacy profile");
 Coating(false);Coating(true);
 Console.WriteLine("PASS stale mapping ignored");return;}
 if(mode=="alternate"||mode=="extraK"||mode=="opticTie"){
 Coating(false);Coating(true);
 var a=MeshManager.items[0].Mesh.ElementPropertyTable;
 Need(a.mat.Material.table.GetDoublePropertyValue("MassDensity")==50,"density");
 Need(!a.mat.Material.table.data.ContainsKey("Alternate mass density"),"alternate write");
 Need(a.mat.Material.table.GetDoublePropertyValue("KX")==1,"explicit X");
 if(mode=="opticTie")Need(File.ReadAllText("optics-read.txt")=="0,2,2"&&!a.data.ContainsKey("IR Emissivity A")&&!a.data.ContainsKey("IR Emissivity B"),"optical tie");
 Console.WriteLine("PASS "+mode+" correct target and no conflicting writes");return;}
 if(mode=="ambiguous"){
 try{Coating(false);}catch(Exception){Need(MeshManager.items[0].Mesh.ElementPropertyTable.mat==null && File.ReadAllText("panel-issues.txt").Contains("P46-1 ") && File.ReadAllText("thermal-choice.tsv").Contains("tie"),"misbound");Console.WriteLine("PASS ambiguous density rejected");return;}
 throw new Exception("accepted ambiguous field");}
 if(mode=="missingAxes"){
 try{Coating(false);}catch(Exception e){
 Need(e.Message.Contains("Y/Z") && File.ReadAllLines("offset-check.txt")[1]=="1|1|1|2","wrong error stage");
 Console.WriteLine("PASS rejected unequal K on scalar-only core after offset");return;}
 throw new Exception("anisotropy lost");}
 if(mode=="coreOnly"){
 var core=MeshManager.items[0].Mesh.ElementPropertyTable.keys;
 core.Remove("Solar Absorptivity");core.Remove("IR Emissivity");}
 if(mode=="multiError"){
 try{Coating(false);}catch(Exception){
 string issues=File.ReadAllText("panel-issues.txt");
 Need(issues.Contains("CORE")&&issues.Contains("UPPER")&&issues.Contains("LOWER"),"incomplete diagnostics");
 Console.WriteLine("PASS all three failing layers reported in one run");return;}
 throw new Exception("bad properties accepted");}
 Coating(false);Coating(true);
 if(mode=="coreOnly"||mode=="noOptics"||mode=="partial"){
 string mask=mode=="coreOnly"?"0,0,0":mode=="partial"?"0,2,2":"0,3,3";
 Need(File.ReadAllText("optics-set.txt")==mask && File.ReadAllText("optics-read.txt")==mask &&
 (mode=="coreOnly"?File.ReadAllText("coatcheck.result")=="PASS|1|1|1|3":File.ReadAllText("coatcheck.result").EndsWith("OPTICS_PENDING")),"missing optical fields misreported");
 Need(MeshManager.items[2].Mesh.ElementPropertyTable.GetDoublePropertyValue("Thickness")==.6,"lower missing");
 Console.WriteLine("PASS shell coverage "+mask+" with both sheets");return;}
 if(mode=="ref"||mode=="splitTables"||mode=="array"){
 Need(File.ReadAllText("optics-read.txt")=="0,0,0","missed optics");
 var card=MeshManager.items[2].Mesh.ElementPropertyTable.nested.PropertyTable;
 Need(card.GetDoublePropertyValue("Long Wave Emissivity")==.7,"IR mismatch");
 card.SetDoublePropertyValue("Long Wave Emissivity",.6);Reject("nested IR mismatch");return;}
 Need(File.ReadAllLines("offset-check.txt")[1]=="1|1|1|2","mesh before material");
 var data=MeshManager.items[0].Mesh.ElementPropertyTable.mat.Material.table.data;
 string xkey=mode=="genericX"||mode=="scalar"?"ThermalConductivity":"KX";
 Need(data[xkey].RightHandSide=="1","core X");
 if(mode=="scalar"){Console.WriteLine("PASS isotropic single field");return;}
 Need(data["KY"].RightHandSide=="2" && data["KZ"].RightHandSide=="3","core Y/Z");
 Console.WriteLine("PASS X="+xkey+" Y=2 Z=3");
 data[xkey].RightHandSide="7";Reject("Kx");data[xkey].RightHandSide="1";
 Need(File.ReadAllText("coatcheck.result")=="PASS|1|1|1|3","proof");
 Console.WriteLine("PASS rotated HEX8 + QUAD4 pair 2mm and three thermal cards (mock)");
 var m=MeshManager.items;
 var th=m[1].Mesh.ElementPropertyTable;
 th.SetDoublePropertyValue("IR Emissivity",.32);Reject("emissivity");th.SetDoublePropertyValue("IR Emissivity",.8);
 th.SetDoublePropertyValue("Thickness",1);Reject("thickness");th.SetBaseScalarWithDataPropertyValue("Thickness",.4,new Unit{TypeName="Length"});
 var mat=m[0].Mesh.ElementPropertyTable.mat.Material.table;
 mat.data["KZ"].RightHandSide="4";Reject("Kz");mat.data["KZ"].RightHandSide="3";
 m[2].nodes[0].Coordinates.x+=1;Reject("wrong offset");m[2].nodes[0].Coordinates.x-=1;
 Array.Reverse(m[2].nodes);Reject("normal");Array.Reverse(m[2].nodes);
 m[0].nodes[0].Coordinates.x+=3;Reject("changed core");m[0].nodes[0].Coordinates.x-=3;
 Coating(true);m.RemoveAt(2);Reject("missing QUAD");
 }
}
