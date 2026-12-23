using File = System.IO.File;
using Path = System.IO.Path;
using Environment = System.Environment;
using NXOpen;
using NXOpen.UF;
using Session = NXOpen.Session;
using System;
using System.IO;
using System.Text;
using System.Collections.Generic;
using System.Globalization;

public struct RV {
 public double X,Y,Z;
 public RV(double x,double y,double z){X=x;Y=y;Z=z;}
 public double Dot(RV v){return X*v.X+Y*v.Y+Z*v.Z;}
 public RV Cross(RV b){return new RV(Y*b.Z-Z*b.Y,Z*b.X-X*b.Z,X*b.Y-Y*b.X);}
 public double Len{get{return Math.Sqrt(Dot(this));}}
 public RV Unit{get{if(!(Len>1e-10))throw new InvalidDataException("zero normal");return this*(1/Len);}}
 public static RV operator *(RV p,double t){return new RV(p.X*t,p.Y*t,p.Z*t);}
 public static RV operator -(RV p,RV q){return new RV(p.X-q.X,p.Y-q.Y,p.Z-q.Z);}
 public double[] A(){return new[]{X,Y,Z};}
 public override string ToString(){return RailPlan.F(X)+" "+RailPlan.F(Y)+" "+RailPlan.F(Z);}
}
public class RF {
 public RV N; public double D,Area; public List<RV> P=new List<RV>();
 public double Lo(RV a){double lo=double.PositiveInfinity;foreach(RV p in P)lo=Math.Min(lo,p.Dot(a));return lo;}
 public double Hi(RV a){double hi=double.NegativeInfinity;foreach(RV p in P)hi=Math.Max(hi,p.Dot(a));return hi;}
 public double Size(RV a){return Hi(a)-Lo(a);}
 public bool Same(RF b){if(N.Dot(b.N)<=0.999999)return false;
  foreach(RV p in b.P)if(Math.Abs(p.Dot(N)-D)>=RailPlan.Tol)return false;
  return true;}
}
public class RailPlan {
 public const double Tol=.001;
 public RV Z;public RF A,B;public List<RF> Ribs=new List<RF>();
 public List<double> Cuts=new List<double>();public double Start,End;
 public static string F(double x){return x.ToString("R",CultureInfo.InvariantCulture);}
 static RF Match(List<RF> set,RF f){
  foreach(RF candidate in set)if(candidate.Same(f))return candidate;
  return null;
 }
 public static List<RF> Groups(IEnumerable<RF> faces){
  var groups=new List<RF>();
  foreach(var f in faces){
   if(f.P.Count<3||!(f.Area>0))continue;
   RF g=Match(groups,f);
   if(g==null){g=new RF{N=f.N,D=f.D};groups.Add(g);}
   g.Area+=f.Area;g.P.AddRange(f.P);
  }
  return groups;
 }
 // Split is independent of rail recognition. Keep a single physical plane
 // even when opposite faces or existing internal interfaces describe it.
 public static List<RF> Tools(IEnumerable<RF> raw){
  var result=new List<RF>();
  foreach(var f in raw){
   if(f.Area<=0)continue;
   bool seen=false;
   foreach(var x in result){
    double dot=x.N.Dot(f.N);
    if(Math.Abs(dot)<.999999999999)continue;
    if(Math.Abs(x.D-(dot>0?f.D:-f.D))>Tol)continue;
    bool fits=true;
    foreach(RV p in f.P)if(Math.Abs(p.Dot(x.N)-x.D)>Tol){fits=false;break;}
    if(fits){seen=true;break;}
   }
   if(!seen)result.Add(f);
  }
  return result;
 }
 // Opposite sides of an internal cut contribute equal and opposite area.
 // Remove matched fragments before measuring remaining exterior extents.
 static bool Twin(RF f,RF g){
  if(f.N.Dot(g.N)>-.999999999 || Math.Abs(f.D+g.D)>Tol || Math.Abs(f.Area-g.Area)>Math.Max(1e-6,f.Area*1e-8))return false;
  foreach(RV p in f.P){
   bool hit=false;
   foreach(RV q in g.P)if((p-q).Len<Tol){hit=true;break;}
   if(!hit)return false;
  }
  return true;
 }
 public static List<RF> Exterior(IEnumerable<RF> raw){
  var faces=new List<RF>(raw);
  var removed=new bool[faces.Count];
  for(int i=0;i<faces.Count;i++)if(!removed[i]){
   for(int k=i+1;k<faces.Count;k++)if(!removed[k]&&Twin(faces[i],faces[k])&&Twin(faces[k],faces[i])){
    removed[i]=removed[k]=true;break;
   }
  }
  var skin=new List<RF>();
  for(int i=0;i<faces.Count;i++)if(!removed[i])skin.Add(faces[i]);
  var all=Groups(skin);var result=new List<RF>();
  foreach(var g in all){
   double net=g.Area;
   foreach(var h in all)if(h.N.Dot(g.N)<-.999999999&&Math.Abs(g.D+h.D)<Tol)net-=h.Area;
   if(net>Math.Max(1e-7,g.Area*1e-8))result.Add(new RF{N=g.N,D=g.D,P=g.P,Area=net});
  }
  return result;
 }
 static RF Outer(List<RF> groups,RF x,RF y,RV axis,double len){
  double mid=x.D;
  RV n=x.N*((y.Hi(x.N)-mid)>(mid-y.Lo(x.N))?-1:1);
  RF best=null;
  foreach(RF g in groups)if(g.N.Dot(n)>.999999 && g.Size(axis)>Tol &&
       (best==null||g.D>best.D))best=g;
  if(best==null)throw new InvalidDataException("외측 기준면 없음 · "+n);
  return best;
 }
 static double Gauge(List<RF> groups,RF outer,RV axis,double length){
  RF inner=null;
  foreach(RF g in groups)if(g.N.Dot(outer.N)<-.999999 && g.Size(axis)>Tol && outer.D+g.D>Tol
                           &&(inner==null||g.Area>inner.Area))inner=g;
  return inner==null?0:outer.D+inner.D;
 }
 static bool InSkin(RV pt,RF wall,double gauge){
  double depth=wall.D-pt.Dot(wall.N);
  return depth>=-Tol && depth<=gauge+Tol;
 }
 static bool Beyond(RF cap,RF a,RF b,double ga,double gb){
  if(ga<=0||gb<=0)return true;
  for(int i=1;i<cap.P.Count;i+=2){
   RV p=cap.P[i-1],q=cap.P[i];
   foreach(double x in new[]{0.0,.25,.5,.75,1.0}){
    RV sample=p-(p-q)*x;
    if(!InSkin(sample,a,ga)&&!InSkin(sample,b,gb))return true;
   }
  }
  return false;
 }
 public static RailPlan Analyze(IEnumerable<RF> raw){
  // Keep original order when areas are equal.
  var groups=new List<RF>();
  foreach(RF g in Exterior(raw)){
   int pos=groups.Count;
   while(pos>0&&groups[pos-1].Area<g.Area)pos--;
   groups.Insert(pos,g);
  }
  var largest=groups;
  var r=new RailPlan();double best=0;
  foreach(var x in largest)foreach(var y in largest){
   var z=x.N.Cross(y.N);if(z.Len<.15)continue;
   z=z.Unit;
   double l=Math.Min(x.Size(z),y.Size(z));
   if(l<Math.Max(x.Size(z.Cross(x.N)),y.Size(z.Cross(y.N))))continue;
   double score=Math.Sqrt(x.Area*y.Area)*l;
   if(score<=best)continue;
   best=score;r.Z=z;r.A=x;r.B=y;
  }
  if(best==0)throw new InvalidDataException("서로 꺾인 두 장축 플랜지를 식별할 수 없습니다.");
  RV axis=r.Z;double pivot=axis.X;
  foreach(double v in axis.A())if(Math.Abs(v)>Math.Abs(pivot))pivot=v;
  if(pivot<0)axis=r.Z=axis*(-1);
  r.Start=double.PositiveInfinity;r.End=double.NegativeInfinity;
  foreach(RF g in groups){r.Start=Math.Min(r.Start,g.Lo(axis));r.End=Math.Max(r.End,g.Hi(axis));}
  double length=r.End-r.Start;
  var one=r.A;var two=r.B;
  r.A=Outer(groups,one,two,axis,length);r.B=Outer(groups,two,one,axis,length);
  double ga=Gauge(groups,r.A,axis,length),gb=Gauge(groups,r.B,axis,length);
  var sections=new List<RF>();
  var stations=new List<double>();
  foreach(RF g in groups)if(Math.Abs(g.N.Dot(axis))>.999999){
   int pos=sections.Count;double d=g.Lo(axis);
   while(pos>0&&stations[pos-1]>d)pos--;
   sections.Insert(pos,g);stations.Insert(pos,d);
  }
  // Opposing split caps cancel, so an already split I_PRT can be run again.
  RF entry=null;double entryArea=0;
  foreach(var s in sections){
   double k=s.Lo(axis),sign=s.N.Dot(axis);
   double area=s.Area;
   if(sign<0){entry=s;entryArea=area;continue;}
   if(entry==null)continue;
   double a=entry.Lo(axis),thick=k-a;
   if(thick>Tol && !(a<=r.Start+Tol && k>=r.End-Tol)){
    var pick=entryArea>=area?entry:s;
    // End caps also include the two flange cross sections.
    bool first=a<=r.Start+Tol,last=k>=r.End-Tol;
    if(first)pick=entry;if(last)pick=s;
    if(Beyond(entry,r.A,r.B,ga,gb)||Beyond(s,r.A,r.B,ga,gb))r.Ribs.Add(pick);
   }
   entry=null;
  }


  stations.Sort();
  foreach(double k in stations)if(k>r.Start+Tol && k<r.End-Tol && (r.Cuts.Count==0 || k-r.Cuts[r.Cuts.Count-1]>Tol))r.Cuts.Add(k);
  return r;
 }
 public string Targets(IEnumerable<RF> split,int count,double volume){
  var g=Groups(split);
  var rows=new List<string>{"MODEL "+count+" "+F(volume),"AXIS "+Z};
  int i=0;
  var selected=new List<RF>{A,B};selected.AddRange(Ribs);
  foreach(RF f in selected){
   RF m=Match(g,f);
   if(m==null)throw new InvalidDataException("Split 후 기준면 누락 · "+f.N);
   rows.Add((i<2?"FLANGE":"RIB")+i+" "+m.N+" "+F(m.D)+" "+F(m.Area));
   i++;
  }
  foreach(double k in Cuts)rows.Add("CUT "+F(k));
  return String.Join(Environment.NewLine,rows.ToArray());
 }
}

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
