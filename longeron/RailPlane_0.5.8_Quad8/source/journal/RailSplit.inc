using File = System.IO.File;
using Path = System.IO.Path;
using Environment = System.Environment;
using NXOpen;
using NXOpen.UF;
using Session = NXOpen.Session;
// PLAN
public class RailSplit {
 static Part part;
 static UFSession uf;
 static Session session;
 static string Env(string k){return Environment.GetEnvironmentVariable(k);}
 static void Need(bool ok,string msg){if(!ok)throw new InvalidDataException(msg);}
 static void Loaded(PartLoadStatus s){
  if(s!=null)using(s){if(s.NumberUnloadedParts>0)throw new IOException(s.GetStatusDescription(0));}
 }
 static Body[] Live(){
  var result=new List<Body>();
  foreach(Body b in part.Bodies)if(b.IsSolidBody&&!b.IsOccurrence)result.Add(b);
  return result.ToArray();
 }
 static double Volume(Body[] bodies){
  Need(bodies.Length>0,"Solid 없음");
  double[] acc=new double[11],mp=new double[47];acc[0]=.99999;
  Tag[] tags=new Tag[bodies.Length];
  for(int i=0;i<bodies.Length;i++)tags[i]=bodies[i].Tag;
  uf.Modl.AskMassProps3d(tags,bodies.Length,1,4,1,1,acc,mp,new double[13]);
  Need(mp[1]>0,"체적 확인 실패");return mp[1]*1e9;
 }
 static void Check(Body[] bodies,double v){
  Need(Math.Abs(Volume(bodies)-v)<=Math.Max(.001,v*1e-5),"Split 체적 불일치");
  foreach(var b in bodies){
   int count;int[] codes;Tag[] errors;
   uf.Modl.AskBodyConsistency(b.Tag,out count,out codes,out errors);
   Need(count==0,"Solid 오류 · "+b.Tag);
  }
 }
 static IEnumerable<RV> Vertices(Face face){
  foreach(var e in face.GetEdges()){
   Point3d a,b;e.GetVertices(out a,out b);
   yield return new RV(a.X,a.Y,a.Z);yield return new RV(b.X,b.Y,b.Z);
  }
 }
 static List<RF> Inspect(){
  var data=new List<RF>();
  var area=part.UnitCollection.GetBase("Area");var len=part.UnitCollection.GetBase("Length");
  foreach(Body body in Live())foreach(Face face in body.GetFaces()){
   if(face.SolidFaceType!=Face.FaceType.Planar)continue;
   int type,sign;double radius,extra;var p=new double[3];var n=new double[3];
   uf.Modl.AskFaceData(face.Tag,out type,p,n,new double[6],out radius,out extra,out sign);
   RV normal=new RV(n[0],n[1],n[2]).Unit*(sign<0?-1:1);
   var f=new RF{N=normal,D=normal.Dot(new RV(p[0],p[1],p[2])),P=new List<RV>(Vertices(face))};
   using(MeasureFaces m=part.MeasureManager.NewFaceProperties(area,len,.9999,new IParameterizedSurface[]{face})){f.Area=m.Area;}
   data.Add(f);
  }
  return data;
 }
 static bool Crosses(Body b,RV z,double at){
  bool low=false,high=false;
  foreach(Face face in b.GetFaces())foreach(RV p in Vertices(face)){
   double x=p.Dot(z)-at;
   if(x < -RailPlan.Tol)low=true;
   if(x > RailPlan.Tol)high=true;
   if(low&&high)return true;
  }
  return false;
 }
 static bool AnyCrossing(Body[] bodies,RV z,double at){
  foreach(Body b in bodies)if(Crosses(b,z,at))return true;
  return false;
 }
 static void Cut(RV z,double at,double volume,bool all){
  string title="RailPlane Split "+RailPlan.F(at);
  var mark=session.SetUndoMark(Session.MarkVisibility.Invisible,title);
  try{
   Tag tool;
   uf.Modl.CreatePlane((z*at).A(),z.A(),out tool);
   int before=Live().Length;
   var ids=new List<Tag>();
   foreach(Body b in Live())if(all||Crosses(b,z,at))ids.Add(b.Tag);
   Tag[] targets=ids.ToArray();
   int n;Tag[] made;
   uf.Modl.SplitBody(targets.Length,targets,tool,out n,out made);
   var after=Live();
   Need(n>0&&made!=null&&after.Length>before&&!AnyCrossing(after,z,at),title+" 미분할");
   Check(after,volume);
  }catch{session.UndoToMark(mark,title);throw;}
  finally{session.DeleteUndoMark(mark,title);}
 }
 static string Run(){
  session=Session.GetSession();uf=UFSession.GetUFSession();
  string path=Path.GetFullPath(Env("RP_CAD"));
  Need(String.Equals(Path.GetDirectoryName(path),Path.GetFullPath(Env("RP_FEM_WORK")),StringComparison.OrdinalIgnoreCase),"임시 경로 확인");
  PartLoadStatus st;
  part=session.Parts.OpenDisplay(path,out st);Loaded(st);
  Need(part!=null&&String.Equals(Path.GetFullPath(part.FullPath),path,StringComparison.OrdinalIgnoreCase),"잘못된 작업 PRT");
  if(!part.IsFullyLoaded)Loaded(part.LoadThisPartFully());
  Need(part.IsFullyLoaded && part.PartUnits==BasePart.Units.Millimeters,"mm I_PRT 확인");
  string mode=Env("RP_RAIL_MODE")??"combined";
  Need(mode=="combined"||mode=="split"||mode=="verify"||mode=="fem","작업 구분 오류");
  bool editing=mode=="combined"||mode=="split";
  var init=Live();double v=Volume(init);Check(init,v);
  var tools=RailPlan.Tools(Inspect());int count=0;
  var trace=new StringBuilder();
  trace.AppendLine("고유 평면 "+tools.Count+" · 시작 Solid "+init.Length);
  var used=new List<RF>();
  foreach(RF tool in tools){
   var normal=tool.N;double d=tool.D;
   if(!AnyCrossing(Live(),normal,d))continue;
   string step="평면 "+normal+" · D "+RailPlan.F(d);
   Need(editing,"미분할 평면 발견 · "+step+" · ① Split을 먼저 실행하세요.");
   File.WriteAllText(Env("RP_RESULT"),"Split 진행 중 · "+step+Environment.NewLine+trace.ToString(),Encoding.UTF8);
   try{Cut(normal,d,v,true);}
   catch(NXException ex){if(ex.ErrorCode==906)throw;trace.AppendLine(step+" · 전체 실패 · "+ex.Message);Cut(normal,d,v,false);}
   catch(InvalidDataException ex){trace.AppendLine(step+" · 전체 실패 · "+ex.Message);Cut(normal,d,v,false);}
   trace.AppendLine(step+" · Solid "+Live().Length);
   used.Add(tool);count++;
  }
  var final=Live();Check(final,v);
  if(mode=="split"||mode=="verify"){
   foreach(RF t in tools)Need(!AnyCrossing(final,t.N,t.D),"분할되지 않은 평면 · "+t.N);
   string infoPath=Path.Combine(Env("RP_FEM_WORK"),"plan.txt");
   File.WriteAllText(infoPath,final.Length+" "+v.ToString("R",System.Globalization.CultureInfo.InvariantCulture),new UTF8Encoding(false));
   if(mode=="split"&&count>0){
    using(PartSaveStatus status=part.Save(BasePart.SaveComponents.False,BasePart.CloseAfterSave.True)){
     Need(status==null||(status.NumberUnsavedParts==0&&status.NumberUnsavedObjects==0),"Split 저장 실패");
    }
   }
   return "OK "+(editing?"Split":"분할본 재검증")+" "+count+" · Solid "+init.Length+" → "+final.Length+Environment.NewLine+trace.ToString();
  }
  var faces=Inspect();
  var plan=RailPlan.Analyze(faces);
  plan.Cuts.Clear();
  foreach(var tool in used){
   double dot=tool.N.Dot(plan.Z);
   if(Math.Abs(dot)>.999999999999)plan.Cuts.Add(tool.D/dot);
  }
  string info=plan.Targets(faces,final.Length,v);
  foreach(var t in tools)info+=Environment.NewLine+"PLANE "+t.N+" "+RailPlan.F(t.D);
  File.WriteAllText(Path.Combine(Env("RP_FEM_WORK"),"plan.txt"),info,new UTF8Encoding(false));
  if(count>0){
   using(PartSaveStatus status=part.Save(BasePart.SaveComponents.False,BasePart.CloseAfterSave.True)){
    Need(status==null||(status.NumberUnsavedParts==0&&status.NumberUnsavedObjects==0),"Split 저장 실패");
   }
  }
  return (editing?"OK Split ":"OK FEM 면 분석 · 추가 절단 ")+count+" · Solid "+init.Length+" → "+final.Length+" · 보강판 "+plan.Ribs.Count+Environment.NewLine+trace.ToString()+info;
 }
 public static void Main(string[] args){
  try{File.WriteAllText(Env("RP_RESULT"),Run(),Encoding.UTF8);}
  catch(Exception ex){File.AppendAllText(Env("RP_RESULT"),Environment.NewLine+ex.ToString(),Encoding.UTF8);throw;}
 }
}
