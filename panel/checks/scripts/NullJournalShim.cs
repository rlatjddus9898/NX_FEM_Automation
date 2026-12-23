// NXOpen test double for the installed standalone VB journal only.
// Geometry is two adjacent HEXA8 meshes plus two independent QUAD sheets.
// The shared 5,6,7,8 interface must never receive a coating.
using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using NXOpen;
using NXOpen.CAE;

namespace NXOpen {
    public enum Tag { Core1=1, Core2, Upper, Lower, Coat, CoreCollector, UpperCollector, LowerCollector, Spare, New }
    public class TaggedObject { public Tag Tag; }
    public class NXException : Exception {
        public NXException() : base("synthetic NX failure") {}
        public int ErrorCode { get { return 3520035; } }
    }
    public class LoadOptions {
        public enum LoadMethod {AsSaved,SearchDirectories}
        public LoadMethod ComponentLoadMethod;
        public bool AllowSubstitution=true;
        public string[] dirs=new string[]{"prior"};
        public bool[] flags=new bool[]{true};
        public void GetSearchDirectories(out string[] paths,out bool[] deep){paths=dirs; deep=flags;}
        public void SetSearchDirectories(string[] paths,bool[] deep){dirs=paths;flags=deep;}
    }
    public class Session {
        public static LoadOptions saved=new LoadOptions();
        public LoadOptions LoadOptions {get{return saved;}}
        public static Session GetSession() {return new Session();}
        public Session UpdateManager {get{return this;}}
        public Session Parts {get{return this;}}
        public BasePart OpenBaseDisplay(string path,out PartLoadStatus status) {
            Probe.Check(path==Probe.file,"wrong FEM");
            Probe.Check(saved.ComponentLoadMethod==LoadOptions.LoadMethod.SearchDirectories &&
                !saved.AllowSubstitution && saved.dirs[0]==Path.GetDirectoryName(Probe.model) &&
                saved.dirs[saved.dirs.Length-1]=="prior" && saved.flags[saved.flags.Length-1],"workpart missing in NX paths");
            status=new PartLoadStatus();
            Probe.opened++;
            return new FemPart {FullPath=Probe.mode=="path"?path+".other":path};
        }
        public enum MarkVisibility {Invisible}
        public int DoUpdate(int m) { Probe.updated++;return Probe.mode=="update"?1:0; }
        public int SetUndoMark(MarkVisibility v,string t) { Probe.marks++;return 9; }
        public void UndoToMark(int m,string title) {Probe.undos++;}
        public void DeleteUndoMark(int m,string title) {Probe.clean++;}
    }
    public class PartLoadStatus: IDisposable {
        public int NumberUnloadedParts {get{return 0;}}
        public void Dispose(){Probe.loadClosed++;}
    }
    public class BasePart {
        public string FullPath;
        public enum SaveComponents {False}
        public enum CloseAfterSave {False}
        public int NumberUnsavedParts, NumberUnsavedObjects;
    }
}
namespace NXOpen.CAE {
    public class FENode {public int Label;}
    public class FEElement {
        public int Label; public Mesh Mesh;public string Shape; public int[] ids;
        static readonly int[][] corners = {
            new[]{0,3,2,1},new[]{4,5,6,7},new[]{0,1,5,4},
            new[]{1,2,6,5},new[]{2,3,7,6},new[]{3,0,4,7}
        };
        public FENode[] GetNodes() {return Array.ConvertAll(ids, v=>new FENode{Label=v});}
        public FENode[] GetCornerNodesOnFace(int n) {
            return Array.ConvertAll(corners[n-1],v=>new FENode{Label=ids[v]});
        }
    }
    public class FEElemFace:TaggedObject {
        public int side;public FEElement owner;
        public FEElement[] GetElementsAndFaceIds(out int[] ids){
            if(Probe.mode=="opaque")throw new Exception("free face ID unavailable");
            ids=new[]{side};return new[]{owner};
        }
        public int[] Nodes() {return Array.ConvertAll(owner.GetCornerNodesOnFace(side), n=>n.Label);}
    }
    public class Mesh:TaggedObject {
        public MeshCollector MeshCollector;
        public bool IsBlanked=true, ExportMeshProperty=true;
        public string Name="";
        public void SetName(string name){Name=name;}
        public void Unblank(){IsBlanked=false;}
    }
    public class MeshCollector:TaggedObject {public int mode;public string Name="";}
    public class ElementTypeBuilder {
        public enum ElementType {Invalid,Shell}
        public enum ElementOrderType {Invalid,Linear}
        public ElementType ElementDimension;public ElementOrderType ElementOrder;string valueName;
        public string[] GetElementTypeNames(){return Probe.mode=="wrongname"?new[]{"TRI Thin Shell"}:new[]{"TRI Thin Shell","QUAD Thin Shell"};}
        public string ElementTypeName {
            get{return valueName;}
            set{
                if((Probe.mode=="legacy"||Probe.mode=="wrongname") && value=="QUAD4 Thin Shell")throw new NXException();
                valueName=value;
            }
        }
        public ElementTypeBuilder DestinationCollector {get{return this;}}
        public bool AutomaticMode;
    }
    public class SurfaceCoatBuilder {
        public enum SelectionMethod {Invalid,ElementFreeFace}
        public SelectionMethod SelectionMethodType;
        public ElementTypeBuilder ElementType=new ElementTypeBuilder();
        public bool ExportToSolver;
        public SurfaceCoatBuilder ElementFace {get{return this;}}
        public SurfaceCoatBuilder Selection {get{return this;}}
        readonly List<FEElemFace> selection=new List<FEElemFace>();
        public int Add(TaggedObject[] items) {
            foreach(var obj in items)selection.Add((FEElemFace)obj);
            return items.Length;
        }
        public Mesh CommitMesh() {
            Probe.Check(SelectionMethodType==SelectionMethod.ElementFreeFace && ExportToSolver &&
                ElementType.AutomaticMode && ElementType.ElementTypeName==(Probe.mode=="legacy"?"QUAD Thin Shell":"QUAD4 Thin Shell") &&
                ElementType.ElementDimension==ElementTypeBuilder.ElementType.Shell &&
                ElementType.ElementOrder==ElementTypeBuilder.ElementOrderType.Invalid && Probe.updated>0 && Probe.activeSelection,
                "Surface Coat setup or Update order");
            if(Probe.mode=="nxerror")throw new NXException();
            var tag=(Probe.mode=="reuse" || Probe.mode=="auto")?Tag.UpperCollector:Probe.mode=="spare"?Tag.Spare:Tag.New;
            Mesh mesh=Probe.AddMesh(Tag.Coat,tag);
            foreach(var face in selection) {
                int[] nodes=face.Nodes();
                if(Probe.mode=="detached")nodes[0]+=1000;
                if(Probe.mode=="lost" && Probe.generated==9)break;
                Probe.Add(mesh,"Quad",nodes);Probe.generated++;
            }
            return mesh;
        }
        public void Destroy() {Probe.destroyed++;}
    }
    public class Editor {
        public MeshCollector target;
        public Editor PropertyTable {get{return this;}}
        public int GetPropertyCount() {return 2;}
        public string GetPropertyNameByIndex(int i) {return i==0?"Radiation Type":"Type";}
        public void SetIntegerPropertyValue(string k,int value) {
            Probe.Check(k=="type" && value==1 && Probe.writes++==0,"wrong Type or write count");
        }
        public int GetIntegerPropertyValue(string k) {
            Probe.Check(k=="type" && (Probe.writes==1 || Probe.builders==0),"invalid type readback");return target.mode;
        }
        public object Commit() {
            if(target==null){
                if(Probe.mode!="auto")throw new NXException();
                return Probe.isolated=new MeshCollector{Tag=Tag.New};
            }
            if(Probe.mode!="ignored")target.mode=1;return null;
        }
        public void Destroy() {Probe.closed++;}
    }
    public class MeshManager:IDisposable {
        public void SetMeshCollectorName(MeshCollector c,string name){
            Probe.Check(c.Tag==Tag.New,"renamed non-coat collector"); c.Name=name;
        }
        public void MoveMeshToNewCollector(Mesh mesh,bool keep,MeshCollector source,MeshCollector target){
            Probe.Check(mesh.Tag==Tag.Coat && mesh.MeshCollector==source && target==Probe.isolated &&
                        source.Tag==Tag.UpperCollector && keep,"wrong mesh transfer");
            mesh.MeshCollector=target;
        }
        public MeshCollector[] GetMeshCollectors(){
            if(Probe.isolated!=null)return new[]{Probe.isolated};
            return new[]{Probe.items[0].Mesh.MeshCollector, Probe.items[2].Mesh.MeshCollector,
                         Probe.items[3].Mesh.MeshCollector, new MeshCollector{Tag=Tag.Spare}};
        }
        public Mesh[] GetMeshes() {return Probe.meshes.ToArray();}
        public SurfaceCoatBuilder CreateSurfaceCoatBuilder(object value) {
            Probe.builders++;return new SurfaceCoatBuilder();
        }
        public Editor CreateCollectorBuilder(MeshCollector c,string type) {
            if(c==null){
                Probe.Check(type=="ThinShell" && Probe.destroyed==1,"collector created too early");
                Probe.editors++;return new Editor();
            }
            Probe.Check((Probe.destroyed==1 || Probe.builders==0) && type=="ThinShell" && c.Tag==Tag.New,
                        "attempt to modify an existing collector or stale editor");
            Probe.editors++;return new Editor{target=c};
        }
        public MeshManager CreateRelatedElemMethod(Mesh[] m,bool b) {
            Probe.Check(!b && m.Length==2 && m[0].Tag!=m[1].Tag && Array.TrueForAll(m,x=>x.Tag==Tag.Core1 || x.Tag==Tag.Core2),
                        "selection includes sheets or excludes a HEX mesh");
            return this;
        }
        public MeshManager CreateFreeElemFaceMethodFromElems(FEElement[] e,bool b) {
            Probe.Check(!b && e.Length==2,"wrong HEX group");return this;
        }
        public FEElement[] GetElements() {return new[]{Probe.items[0],Probe.items[1]};}
        public FEElemFace[] GetFeElemFaces() {
            Probe.activeSelection=true;var faces=new List<FEElemFace>();
            for(int i=0;i<2;i++)for(int j=1;j<=6;j++){
                if(i==0 && j==2 || i==1 && j==1)continue;
                faces.Add(new FEElemFace {owner=Probe.items[i],side=j});
            }
            if(Probe.mode=="shared"){
                faces.Add(new FEElemFace{owner=Probe.items[0],side=2});
                faces.Add(new FEElemFace{owner=Probe.items[1],side=1});
            }
            if(Probe.mode=="dup")faces.Add(faces[0]);
            if(Probe.mode=="missing")faces.RemoveAt(0);
            if(Probe.mode=="owner"){faces[0].owner=Probe.items[3];faces.Add(faces[1]);}
            if(Probe.mode=="badface")faces[0]=faces[1];
            return faces.ToArray();
        }
        public int NumElements{get{return Probe.items.Count;}}
        public int AskNextElementLabel(int i){return i+1;}
        public FEElement GetElement(int i){return Probe.items[i-1];}
        public void Dispose(){Probe.activeSelection=false;}
    }
    public class FemPart:BasePart,IDisposable {
        public BasePart AssociatedCadPart {get{return Probe.mode=="shared"?null:new BasePart{FullPath=Probe.model+(Probe.mode=="wrongpart"?".wrong":"")};}}
        public string FullPathForAssociatedCadPart {get{return Probe.model;}}
        public FemPart BaseFEModel {get{return this;}}
        public MeshManager MeshManager=new MeshManager(), FeelementLabelMap=new MeshManager(), SmartSelectionMgr=new MeshManager();
        public void UpdateFemodel(){}
        public void Dispose(){}
        public FemPart Save(SaveComponents a, CloseAfterSave b) {
            Probe.Check((Probe.closed==(Probe.mode=="auto" || Probe.mode=="priorconvert"?3:2) && Probe.writes==1 || Probe.closed==1 && Probe.builders==0),"save before Type readback");Probe.saves++;
            NumberUnsavedParts=Probe.mode=="unsaved"?1:0;return this;
        }
    }
}
public static class Probe {
    public static string mode,file,model;
    public static bool activeSelection;
    public static MeshCollector isolated;
    public static List<FEElement> items=new List<FEElement>();
    public static List<Mesh> meshes=new List<Mesh>();
    public static int writes,closed,editors,marks,undos,clean,builders,destroyed,opened,loadClosed,saves,generated,updated;
    static string violation;
    public static void Check(bool ok,string description) {
        if(!ok){violation=description;throw new Exception("fixture: "+description);}
    }
    public static Mesh AddMesh(Tag id,Tag holder) {
        var mesh=new Mesh{Tag=id,MeshCollector=new MeshCollector{Tag=holder}};
        meshes.Add(mesh);return mesh;
    }
    public static void Add(Mesh mesh,string shape,params int[] labels) {
        items.Add(new FEElement{Label=items.Count+1,Shape=shape,Mesh=mesh,ids=labels});
    }
    public static void Main(string[] args) {
        Directory.SetCurrentDirectory(args[1]);
        mode=args[2];file=args[3];model=args[4];
        Mesh core=AddMesh(Tag.Core1, Tag.CoreCollector),second=AddMesh(Tag.Core2, Tag.CoreCollector);
        second.MeshCollector=core.MeshCollector;
        Add(core,"Hex",1,2,3,4,5,6,7,8);
        Add(second,"Hex",5,6,7,8,9,10,11,12);
        Add(AddMesh(Tag.Upper,Tag.UpperCollector),"Quad",101,102,103,104);
        Add(AddMesh(Tag.Lower,Tag.LowerCollector),"Quad",201,202,203,204);
        if(mode=="exists")items[2].ids=new[]{1,2,3,4};
        if(mode.StartsWith("prior") || mode=="readback"){
            var existing=AddMesh(Tag.Coat,Tag.New);
            existing.MeshCollector.mode=mode=="priorthin" || mode=="priorconvert"?0:1;
            if(mode=="readback" || mode=="priorok" || mode=="priorconvert"){
                existing.Name="Core_Surface_Coat";existing.MeshCollector.Name="Core_Null_Shell";
                existing.IsBlanked=false;
            }
            foreach(var face in new MeshManager().GetFeElemFaces())Add(existing,"Quad",face.Nodes());
            if(mode=="priorpartial")items.RemoveAt(items.Count-1);
            if(mode=="prioroff")existing.ExportMeshProperty=false;
            if(mode=="priorshared")items[2].Mesh.MeshCollector=existing.MeshCollector;
        }
        var method=Assembly.LoadFile(args[0]).GetType("PanelNullShell",true).GetMethod("Main");
        if(mode=="ok")File.WriteAllText("nullcoat.stage","HOLD");
        using(var hold=mode=="ok"?File.Open("nullcoat.stage",FileMode.Open,FileAccess.Read,FileShare.None):null)
        try {method.Invoke(null,method.GetParameters().Length==0?null:new object[]{new string[0]});}
        catch(TargetInvocationException ex) {
            if(mode=="ok" || mode=="shared")throw;
            Console.WriteLine(ex.InnerException.Message);
        }
        Check(violation==null,"invalid operations: "+violation);
        Check(Session.saved.AllowSubstitution && Session.saved.ComponentLoadMethod==LoadOptions.LoadMethod.AsSaved &&
              Session.saved.dirs.Length==1 && Session.saved.dirs[0]=="prior" && Session.saved.flags[0],"restore settings");
        if(mode=="wrongpart")Check(opened==1 && builders==0 && marks==0,"wrong I_PRT accepted");
        if(mode=="nosource")Check(opened==0,"wrong input file");
        Check(editors==closed && builders==destroyed && opened==loadClosed && clean==marks,"handle leak");
        if(mode=="priorconvert"){
            Check(writes==1 && saves==1 && editors==3 && builders==0 && items[4].Mesh.MeshCollector.mode==1 &&
                  items[2].Mesh.MeshCollector.mode==0 && generated==0,"did not convert only existing dedicated coat");
        } else if(mode=="auto" || mode=="opaque" || mode=="legacy"){
            Check(saves==1 && marks==1 && undos==0 && generated==10 && writes==1 && items[4].Mesh.MeshCollector.mode==1 &&
                  items[2].Mesh.MeshCollector.mode==0 && items[3].Mesh.MeshCollector.mode==0 &&
                  (mode!="auto" || items[4].Mesh.MeshCollector==isolated),"new shell only");
        } else if(mode=="readback" || mode=="prior" || mode=="priorok"){
            Check(saves==(mode=="prior"?1:0) && writes==0 && builders==0 && editors==1 && !items[4].Mesh.IsBlanked &&
                items[4].Mesh.MeshCollector.Name=="Core_Null_Shell" && items[4].Mesh.Name=="Core_Surface_Coat","prior shell changed");
        } else
        if(mode=="ok" || mode=="shared") {
            Check(saves==1 && marks==1 && undos==0 && generated==10 && writes==1 && editors==2,
                "expected one verified coat of ten faces");
            Check(!items[4].Mesh.IsBlanked && items[4].Mesh.Name=="Core_Surface_Coat" &&
                items[4].Mesh.MeshCollector.Name=="Core_Null_Shell","coat display");
            var keys=new HashSet<string>();
            for(int i=4;i<items.Count;i++){
                var e=items[i];
                Array.Sort(e.ids);
                Check(e.Mesh.Tag==Tag.Coat && e.Mesh.MeshCollector.mode==1 && keys.Add(String.Join(",",e.ids)),
                      "duplicate or unexpected face");
            }
            Check(keys.SetEquals(File.ReadAllLines("null-plan.tsv")), "unexpected surface coverage");
        } else {
            Check(saves==(mode=="unsaved"?1:0) && undos==marks,"failed apply was saved or not rolled back");
            if(mode=="badplan"||mode=="outside"||mode=="empty")Check(opened==0,"invalid input opened");
            if(mode=="path")Check(opened==1 && builders==0,"wrong FEM processed");
            if(mode=="dup"||mode=="owner"||mode=="missing")Check(builders==1 && updated==0,"invalid selection reached Update");
            if(mode=="badface")Check(generated==10 && saves==0,"bad face published");
            if(mode=="wrongname")Check(writes==0 && updated==0,"selected wrong element");
            if(mode=="ignored")Check(editors==2 && writes==1,"missing Type readback test");
            if(mode=="reuse"||mode=="spare")Check(generated==10 && writes==0,"existing collector changed");
            if(mode=="nxerror"||mode=="update")Check(updated==1 && writes==0,"not tested through DoUpdate");
            if(mode=="detached"||mode=="lost")Check(generated>0,"missing post-commit verification");
        }
        Console.WriteLine("PASS native VB "+mode);
    }
}
