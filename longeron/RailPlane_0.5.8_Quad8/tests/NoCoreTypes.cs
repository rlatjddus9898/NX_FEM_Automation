// Compiler test fixture only. No NX modeling operations are implemented.
namespace NXOpen {
 public struct Tag{}
 public struct Point3d{public double X,Y,Z;}
 public interface IParameterizedSurface{}
 public class Body{
 public Face[] GetFaces(){return null;}public Tag Tag; public bool IsSolidBody,IsOccurrence;}
 public class Edge{public void GetVertices(out Point3d a,out Point3d b){a=b=new Point3d();}}
 public class Face:IParameterizedSurface{
 public enum FaceType{Planar}
 public Tag Tag;public FaceType SolidFaceType;public Edge[] GetEdges(){return null;}}
 public class PartLoadStatus:System.IDisposable{public int NumberUnloadedParts;public void Dispose(){} public string GetStatusDescription(int i){return "";}}
 public class PartSaveStatus:System.IDisposable{public int NumberUnsavedParts,NumberUnsavedObjects;public void Dispose(){}}
 public class MeasureFaces:System.IDisposable{public double Area;public void Dispose(){}}
 public class MeasureManager{public MeasureFaces NewFaceProperties(object a,object b,double c,IParameterizedSurface[] d){return null;}}
 public class UnitCollection{public object GetBase(string s){return null;}}
 public class BasePart{public enum Units{Millimeters}public enum SaveComponents{False}public enum CloseAfterSave{True}}
 public class Part:BasePart{
 public UnitCollection UnitCollection;public MeasureManager MeasureManager;public Body[] Bodies; public string FullPath;public bool IsFullyLoaded;public Units PartUnits;
 public PartLoadStatus LoadThisPartFully(){return null;}
 public PartSaveStatus Save(SaveComponents x,CloseAfterSave y){return null;}}
 public class Parts{public Part OpenDisplay(string s,out PartLoadStatus st){st=null;return null;}}
 public class NXException:System.Exception{public int ErrorCode;}
 public class Session{public enum MarkVisibility{Invisible}public Parts Parts;public static Session GetSession(){return null;}
 public int SetUndoMark(MarkVisibility v,string s){return 0;}public void UndoToMark(int i,string s){}public void DeleteUndoMark(int i,string s){}}
}
namespace NXOpen.UF{
 public class UFSession{public static UFSession GetUFSession(){return null;} public UFModl Modl;}
 public class UFModl{
 public void AskMassProps3d(Tag[] a,int b,int c,int d,double e,int f,double[] g,double[] h,double[] i){}
 public void AskBodyConsistency(Tag tag,out int n,out int[] x,out Tag[] t){n=0;x=null;t=null;}
 public void AskFaceData(Tag t,out int ty,double[] p,double[] n,double[] box,out double r,out double e,out int s){ty=s=0;r=e=0;}
 public void CreatePlane(double[] p,double[] n,out Tag t){t=new Tag();}
 public void SplitBody(int c,Tag[] tags,Tag plane,out int n,out Tag[] made){n=0;made=null;}
 }
}
