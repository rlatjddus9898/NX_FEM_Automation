using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;

namespace Longeron {
// Inputs are triangle soup in absolute millimetres. Only actual cuts, not
// vertex slabs, are used for the profiles. The end planes use all vertices.
internal sealed partial class DummyScan {
 public V A,O,U,W;
 public double Length,Volume;
 public readonly List<List<Tuple<V,V>>> Sections=new List<List<Tuple<V,V>>>();
 public readonly List<double> Stations=new List<double>();
 public readonly List<V> Vertices=new List<V>();
 const int Limit=1000000;
 const int Count=61;
 struct Triangle {
  public int I,J,K;
  public V N;
  public double Area;
 }
 sealed class Points:IEqualityComparer<V> {
  public bool Equals(V a,V b){return a.X==b.X&&a.Y==b.Y&&a.Z==b.Z;}
  public int GetHashCode(V p){unchecked{return (p.X.GetHashCode()*397^p.Y.GetHashCode())*397^p.Z.GetHashCode();}}
 }
 List<Triangle> faces=new List<Triangle>();
 Dictionary<V,int> ids=new Dictionary<V,int>(new Points());
 double maxCoord;
 int Index(V p){
  int id;
  if(ids.TryGetValue(p,out id))return id;
  id=Vertices.Count;Vertices.Add(p);ids.Add(p,id);return id;
 }
 void Add(V a,V b,V c){
  CheckCoordinate(a);CheckCoordinate(b);CheckCoordinate(c);
  V n=(b-a).Cross(c-a);double area=n.Len;
  if(area<=1e-12)return;
  faces.Add(new Triangle{I=Index(a),J=Index(b),K=Index(c),N=n*(1/area),Area=area*.5});
 }
 void CheckCoordinate(V p){
  double m=Math.Max(Math.Abs(p.X),Math.Max(Math.Abs(p.Y),Math.Abs(p.Z)));
  G.Require(m<=1e8,"엔벨롭 좌표가 유한하지 않거나 허용 범위를 벗어납니다.");
  maxCoord=Math.Max(maxCoord,m);
 }
 static V ReadPoint(BinaryReader r){return new V(r.ReadSingle(),r.ReadSingle(),r.ReadSingle());}
 void Binary(Stream stream,bool stl,int count){
  G.Require(count>=4&&count<=Limit,"엔벨롭 삼각형 수를 확인하세요. 최대 100만 개까지 지원합니다.");
  faces.Capacity=count;
  using(var r=new BinaryReader(stream)){
   for(int i=0;i<count;i++){
    if(stl)ReadPoint(r); // STL normals are optional; derive normals from winding.
    Add(ReadPoint(r),ReadPoint(r),ReadPoint(r));
    if(stl)r.ReadUInt16();
   }
  }
 }
 void Ascii(Stream stream){
  stream.Position=0;
  using(var text=new StreamReader(stream,Encoding.ASCII,true)){
   string line;int stage=0,parts=0,count=0;V a=new V(),b=new V();
   while((line=text.ReadLine())!=null){
    string[] words=line.Split((char[])null,StringSplitOptions.RemoveEmptyEntries);
    if(words.Length==0)continue;
    string op=words[0].ToLowerInvariant();
    if(stage==0&&op=="solid"){parts++;stage=1;continue;}
    if(stage==1&&op=="endsolid"){stage=0;continue;}
    if(stage==1&&op=="facet"){stage=2;continue;}
    if(stage==2&&op=="outer"&&words.Length==2&&words[1].Equals("loop",StringComparison.OrdinalIgnoreCase)){stage=3;continue;}
    if(stage>=3&&stage<=5&&op=="vertex"&&words.Length==4){
     V v=new V(G.D(words[1]),G.D(words[2]),G.D(words[3]));
     if(stage==3)a=v;else if(stage==4)b=v;else{
      G.Require(++count<=Limit,"STL 삼각형이 100만 개를 초과합니다.");
      Add(a,b,v);
     }
     stage++;continue;
    }
    if(stage==6&&op=="endloop"){stage=7;continue;}
    if(stage==7&&op=="endfacet"){stage=1;continue;}
    throw new InvalidDataException("STL 파일의 삼각형 레코드 또는 헤더를 확인하세요.");
   }
   G.Require(stage==0&&parts>0,"ASCII STL 파일이 불완전합니다.");
  }
 }
 public bool Rough;
 public static DummyScan Read(string path,bool stl,bool rough=false,bool direct=false){
  var scan=new DummyScan{Rough=rough};
  using(var f=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read,65536,FileOptions.SequentialScan)){
   long size=f.Length;
   G.Require(size>0&&size<=400000000,"엔벨롭 입력 파일이 비었거나 너무 큽니다.");
   if(stl){
    // A binary STL can also have a header starting with "solid".
    G.Require(size>=84,"STL 파일이 불완전합니다.");
    f.Position=80;
    uint n;
    using(var r=new BinaryReader(f,Encoding.ASCII,true))n=r.ReadUInt32();
    if(size==84+50L*n)scan.Binary(f,true,(int)n);
    else scan.Ascii(f);
   }else{
    G.Require(size%36==0,"NX 원본 삼각형의 바이트 수가 올바르지 않습니다.");
    scan.Binary(f,false,(int)(size/36));
   }
  }
  scan.ids=null;
  G.Require(scan.faces.Count>=4&&scan.Vertices.Count>=4,"엔벨롭을 만들 면적이 있는 삼각형이 부족합니다.");
  scan.Measure();
  if(direct){
   scan.GatherPlanes();
   scan.CrossSections(scan.Vertices.Select(p=>(p-scan.O).Dot(scan.A)).ToArray());
  }else {scan.Cut();scan.faces=null;}
  return scan;
 }
 // Exact surface covariance of uniformly weighted triangles. This is
 // invariant under refinement, unlike PCA of STL vertices near a hole.
 struct Moment {
  double xx,yy,zz,xy,yz,zx;
  public void Accumulate(V p,double t){
   xx+=p.X*p.X*t;yy+=p.Y*p.Y*t;zz+=p.Z*p.Z*t;
   xy+=p.X*p.Y*t;yz+=p.Y*p.Z*t;zx+=p.Z*p.X*t;
  }
  V Times(V p){return new V(xx*p.X+xy*p.Y+zx*p.Z,xy*p.X+yy*p.Y+yz*p.Z,zx*p.X+yz*p.Y+zz*p.Z);}
  public V Principal(){
   V result=new V();double best=0;
   foreach(V seed in new[]{new V(1,0,0),new V(0,1,0),new V(0,0,1)}){
    V d=seed;
    for(int i=0;i<24;i++){
     V next=Times(d);double norm=next.Len;
     if(norm<=1e-20)break;
     d=next*(1/norm);
    }
    double eigenvalue=d.Dot(Times(d));
    if(eigenvalue>best){best=eigenvalue;result=d;}
   }
   G.Require(best>0,"엔벨롭 길이축을 판별할 수 없습니다.");
   return Forward(result);
  }
 }
 static V Forward(V d){
  double lead=Math.Abs(d.X)>=Math.Abs(d.Y)?d.X:d.Y;
  if(Math.Abs(d.Z)>Math.Abs(lead))lead=d.Z;
  return lead<0?-d:d;
 }
 // Aggregate approximately parallel directions to generate candidates;
 // the ranking below uses every original triangle, not these bins.
 sealed class Directions {
  sealed class Group {
   public double Weight;
   public V Sum;
  }
  readonly Dictionary<int,Group> bins=new Dictionary<int,Group>();
  public void Put(V d,double weight){
   d=Forward(d);
   int key=((int)Math.Round(d.X*100)*256+(int)Math.Round(d.Y*100))*256+(int)Math.Round(d.Z*100);
   Group g;
   if(!bins.TryGetValue(key,out g))bins.Add(key,g=new Group());
   g.Weight+=weight;g.Sum+=d*weight;
  }
  public IEnumerable<V> Prominent(double minWeight){
   foreach(var g in bins.Values)if(g.Weight>=minWeight&&g.Sum.Len>0)yield return g.Sum*(1/g.Sum.Len);
  }
  public IEnumerable<V> Best(int count){
   foreach(var g in bins.Values.OrderByDescending(b=>b.Weight).Take(count))
    if(g.Sum.Len>0)yield return g.Sum*(1/g.Sum.Len);
  }
 }
 static void Edge(Directions edges,V line,V principal,double extent){
  double x=Math.Abs(line.Dot(principal));
  if(x<extent*.02)return;
  double l=line.Len;
  if(x>.94*l)edges.Put(line*(1/l),l*l);
 }
 void Extrema(V d,out double low,out double high){
  low=double.PositiveInfinity;high=double.NegativeInfinity;
  foreach(V p in Vertices){double v=p.Dot(d);low=Math.Min(low,v);high=Math.Max(high,v);}
 }
 V Choose(V principal,double area,out V reference){
  double lo,hi;Extrema(principal,out lo,out hi);
  double length=hi-lo;
  var caps=new Directions();var sides=new Directions();var edges=new Directions();
  var dominant=new Directions();
  foreach(var t in faces){
   double axial=Math.Abs(t.N.Dot(principal));
   if(axial<=.94)dominant.Put(t.N,t.Area);
   if(axial>.94){
    double x=(Vertices[t.I]+Vertices[t.J]+Vertices[t.K]).Dot(principal)/3;
    if(x<lo+.2*length||x>hi-.2*length)caps.Put(t.N,t.Area);
   }
   if(axial<.34)sides.Put(t.N,t.Area);
   Edge(edges,Vertices[t.I]-Vertices[t.J],principal,length);
   Edge(edges,Vertices[t.J]-Vertices[t.K],principal,length);
   Edge(edges,Vertices[t.K]-Vertices[t.I],principal,length);
  }
  var candidates=new List<V>();
  Action<V> offer=d=>{
   if(d.Len<1e-6)return;
   d=d.Unit;
   if(Math.Abs(d.Dot(principal))>.94&&!candidates.Any(a=>a.Cross(d).Len<1e-7))candidates.Add(Forward(d));
  };
  offer(principal);
  foreach(V d in caps.Best(5))offer(d);
  var side=sides.Best(8).ToList();
  for(int i=0;i<side.Count;i++)for(int j=0;j<i;j++){
   V cross=side[i].Cross(side[j]);
   if(cross.Len>.05)offer(cross);
  }
  foreach(V d in edges.Best(6))offer(d);
  V result=principal;double best=double.NegativeInfinity;bool anchored=false;
  // End cap support disambiguates a varying-width flange. Longitudinal
  // normals and projected area still work on tubes and rounded ends.
  foreach(V d in candidates){
   Extrema(d,out lo,out hi);
   double tol=Math.Max(maxCoord*3e-7,(hi-lo)*.00004);
   double left=0,right=0,parallel=0,projected=0;
   foreach(var t in faces){
    double a=Math.Abs(t.N.Dot(d));
    if(a<.002)parallel+=t.Area*(1-a*a*250000);
    if(a>.999998){
     double x=(Vertices[t.I]+Vertices[t.J]+Vertices[t.K]).Dot(d)/3;
     if(x<=lo+tol)left+=t.Area;
     if(x>=hi-tol)right+=t.Area;
    }
    projected+=t.Area*a;
   }
   double score=(parallel-projected*.2+left+right+3*Math.Min(left,right))/area+
     .12*Math.Abs(d.Dot(principal))+(Math.Min(left,right)>area*1e-5?.18:0);
   if(score>best){result=d;best=score;anchored=Math.Min(left,right)>area*1e-5;}
  }
  // A large offset plate can tip the surface PCA outside the search
  // cone or turn it into a plate diagonal. Look for an independent
  // long axis only if the plate is a substantial part of the surface.
  Extrema(result,out lo,out hi);
  // A verified terminal pair is not displaced by a shorter side. An
  // unverified PCA diagonal can be longer than every actual dimension.
  double required=anchored?(hi-lo)*1.01:length*.5;
  foreach(V d in dominant.Prominent(area*.14)){
   if(Math.Abs(d.Dot(principal))>.94)continue;
   Extrema(d,out lo,out hi);
   if(hi-lo<required||!PlateSupport(d,lo,hi,area))continue;
   result=d;required=(hi-lo)*1.01;
  }
  reference=side.FirstOrDefault(n=>Math.Abs(n.Dot(result))<.003);
  if(reference.Len<.5)reference=Math.Abs(result.X)<.8?new V(1,0,0):new V(0,1,0);
  return result;
 }
 // Both extremes must be actual terminal faces. A pair of transverse
 // planes must also lie close together axially and face opposite ways.
 // The long sides of an ordinary rail lie at opposite ends of the span.
 bool PlateSupport(V d,double low,double high,double area){
  double span=high-low,tol=Math.Max(maxCoord*3e-7,span*.00004);
  const int n=32;
  double first=0,last=0;
  double[] positive=new double[n],negative=new double[n];
  foreach(var t in faces){
   double sign=t.N.Dot(d);
   if(Math.Abs(sign)<.999998)continue;
   double x=(Vertices[t.I]+Vertices[t.J]+Vertices[t.K]).Dot(d)/3;
   if(x<low+tol)first+=t.Area;
   if(x>high-tol)last+=t.Area;
   int bin=Math.Max(0,Math.Min(n-1,(int)((x-low)*n/span)));
   (sign>0?positive:negative)[bin]+=t.Area;
  }
  if(Math.Min(first,last)<area*1e-5)return false;
  for(int j=2;j<n;j++){
   double a=positive[j-2]+positive[j-1]+positive[j];
   double b=negative[j-2]+negative[j-1]+negative[j];
   if(Math.Min(a,b)>.05*area)return true;
  }
  return false;
 }
 bool reversed;
 void Measure(){
  Moment m=new Moment();V anchor=Vertices[0],mean=new V();
  double area=0,six=0;
  foreach(var t in faces){
   V p=Vertices[t.I]-anchor,q=Vertices[t.J]-anchor,r=Vertices[t.K]-anchor,sum=p+q+r;
   double weight=t.Area/12;
   m.Accumulate(sum,weight);m.Accumulate(p,weight);m.Accumulate(q,weight);m.Accumulate(r,weight);
   mean+=sum*(t.Area/3);area+=t.Area;six+=p.Dot(q.Cross(r));
  }
  m.Accumulate(mean,-1/area);reversed=six<0;Volume=Math.Abs(six)/6;
  V reference;
  A=Choose(m.Principal(),area,out reference);
  W=A.Cross(reference).Unit;U=W.Cross(A).Unit;
  double l,h,u,v,w,z;
  Extrema(A,out l,out h);Extrema(U,out u,out v);Extrema(W,out w,out z);
  Length=h-l;O=A*l+U*((u+v)*.5)+W*((w+z)*.5);
  G.Require(Length>G.E&&v-u>G.E&&z-w>G.E&&Volume>1e-10,"길이, 폭 또는 체적이 없는 엔벨롭 입력입니다.");
 }
 // Choose a point in a gap between vertex planes, inside a small
 // neighbourhood of each nominal station. No cap, seam or exact vertex
 // is sliced twice. Cover both ends while avoiding a regular feature pitch.
 void Place(double[] x){
  var sorted=(double[])x.Clone();Array.Sort(sorted);
  double inset=Math.Min(Length*.003,Math.Max(Length*.0005,maxCoord*4e-7));
  for(int i=0;i<Count;i++){
   double t=(double)i/(Count-1);
   double at=inset+(Length-2*inset)*(t-.16*Math.Sin(2*Math.PI*t)/(2*Math.PI));
   double radius=Math.Min(.002*Length,.6*Math.Min(at,Length-at));
   double best=double.NegativeInfinity,chosen=at;
   for(int j=-8;j<=8;j++){
    double p=at+radius*j/8;
    int k=Array.BinarySearch(sorted,p);if(k>=0)continue;
    k=~k;if(k==0||k==sorted.Length)continue;
    double gap=Math.Min(p-sorted[k-1],sorted[k]-p);
    double score=Math.Min(gap,radius*.08)-Math.Abs(p-at)*.03;
    if(score>best){chosen=p;best=score;}
   }
   // Even a highly subdivided feature may coincide with all trial points.
   if(double.IsNegativeInfinity(best)){
    int k=Array.BinarySearch(sorted,at);
    while(k>0&&sorted[k-1]>=at)k--;
    G.Require(k>0,"단면 스테이션 설정 실패");
    chosen=at-Math.Min(radius,(at-sorted[k-1])*.5);
   }
   Stations.Add(chosen);Sections.Add(new List<Tuple<V,V>>());
  }
 }
 static V Crossing(V low,V high,double a,double b,double station){
  // All faces evaluate a shared edge in the same order, so the two
  // intersection coordinates are bit-identical despite reversed winding.
  return low+(high-low)*((station-a)/(b-a));
 }
 void Cut(){
  double[] x=Vertices.Select(p=>(p-O).Dot(A)).ToArray();
  CrossSections(x);
  Place(x);
  int total=0;
  foreach(var t in faces){
   double a=x[t.I],b=x[t.J],c=x[t.K];
   double low=Math.Min(a,Math.Min(b,c)),high=Math.Max(a,Math.Max(b,c));
   int k=Stations.BinarySearch(low);k=k<0?~k:k+1;
   V p=Vertices[t.I],q=Vertices[t.J],r=Vertices[t.K];
   for(;k<Count&&Stations[k]<high;k++){
    double s=Stations[k];V up,down;
    if(a<s&&b>s)up=Crossing(p,q,a,b,s);
    else if(b<s&&c>s)up=Crossing(q,r,b,c,s);
    else up=Crossing(r,p,c,a,s);
    if(a>s&&b<s)down=Crossing(q,p,b,a,s);
    else if(b>s&&c<s)down=Crossing(r,q,c,b,s);
    else down=Crossing(p,r,a,c,s);
    if((up-down).Len<=1e-11)continue;
    G.Require(++total<=4000000,"단면 교차 선분이 400만 개를 초과합니다. 삼각형 공차를 조정하세요.");
    Sections[k].Add(reversed?Tuple.Create(up,down):Tuple.Create(down,up));
   }
  }
  G.Require(Sections.Any(v=>v.Count>=3),"길이축에 수직인 유효 단면이 없습니다.");
 }
}
}
