using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Globalization;
namespace Longeron {
static class G {
 public const double E=0.00001;
 public static readonly CultureInfo CI=CultureInfo.InvariantCulture;
 public static string F(double d){return d.ToString("0.##########",CI);}
 public static double D(string s){double d=double.Parse(s,CI); Require(!double.IsInfinity(d)&&!double.IsNaN(d),"유한한 수가 필요합니다.");return d;}
 public static void Require(bool ok,string message){if(!ok)throw new InvalidDataException(message);}
 public static bool Eq(double a,double b){return Math.Abs(a-b)<E;}
 public static List<double> Dist(IEnumerable<double> xs){var r=new List<double>();foreach(var x in xs.OrderBy(t=>t))if(r.Count==0||!Eq(r.Last(),x))r.Add(x);return r;}
 public static double Angle(V a,V b){return 180/Math.PI*Math.Acos(Math.Max(-1,Math.Min(1,a.Unit.Dot(b.Unit))));}
 public static double Mix(double a,double b,double t){return a+t*(b-a);}
 public static double Pct(double a,double b){return 100*(b-a)/Math.Max(1e-10,Math.Abs(a));}
 public static string Csv(params object[] a){return string.Join(",",a.Select(x=>x is double?F((double)x):"\""+x.ToString().Replace("\"","\"\"")+"\""));}
 public static readonly Encoding Utf=new UTF8Encoding(true);
}
struct V {
 public double X,Y,Z;
 public V(double x,double y,double z){X=x;Y=y;Z=z;}
 public double Dot(V b){return X*b.X+Y*b.Y+Z*b.Z;}
 public V Cross(V b){return new V(Y*b.Z-Z*b.Y,Z*b.X-X*b.Z,X*b.Y-Y*b.X);}
 public static V operator +(V a,V b){return new V(a.X+b.X,a.Y+b.Y,a.Z+b.Z);}
 public static V operator -(V a,V b){return new V(a.X-b.X,a.Y-b.Y,a.Z-b.Z);}
 public static V operator *(V a,double s){return new V(a.X*s,a.Y*s,a.Z*s);}
 public static V operator -(V a){return a*(-1);}
 public double Len{get{return Math.Sqrt(Dot(this));}}
 public V Unit{get{double l=Len;G.Require(l>1e-10,"길이가 0인 방향 벡터");return this*(1/l);}}
 public bool Near(V b){return (this-b).Len<G.E;}
 public string Key{get{return Math.Round(X/G.E)+":"+Math.Round(Y/G.E)+":"+Math.Round(Z/G.E);}}
 public override string ToString(){return G.F(X)+" "+G.F(Y)+" "+G.F(Z);}
 public static V From(string s){var d=s.Split(' ').Select(G.D).ToArray();return new V(d[0],d[1],d[2]);}
 public static V Avg(IEnumerable<V> vs){V r=new V();int i=0;foreach(V p in vs){r+=p;i++;}return r*(1.0/i);}
}
class Face {
 public string Name;
 public int SourceId;
 public List<V> P;
 public Face(string n,params V[] p){Name=n;P=p.ToList();}
 public V A{get{var a=new V();for(int i=2;i<P.Count;i++)a+=(P[i-1]-P[0]).Cross(P[i]-P[0]);return a*.5;}}
 public V N{get{return A.Unit;}}
 public double Area{get{return A.Len;}}
 public double Volume(V o){double v=0;for(int i=2;i<P.Count;i++)v+=(P[0]-o).Dot((P[i-1]-o).Cross(P[i]-o))/6;return v;}
 public IEnumerable<Tuple<V,V>> Edges(){for(int i=0;i<P.Count;i++)yield return Tuple.Create(P[i],P[(i+1)%P.Count]);}
 public bool Adj(Face other){return Edges().Any(e=>other.Edges().Any(r=>e.Item1.Near(r.Item2)&&e.Item2.Near(r.Item1)));}
 public Face Orient(V n){if(A.Dot(n)<0)P.Reverse();return this;}
}
class Snap {
 readonly Dictionary<Tuple<long,long,long>,List<V>> map=new Dictionary<Tuple<long,long,long>,List<V>>();
 public V Point(V p){
  long x=(long)Math.Floor(p.X/G.E),y=(long)Math.Floor(p.Y/G.E),z=(long)Math.Floor(p.Z/G.E);
  List<V> bucket;
  for(int i=-1;i<=1;i++)for(int j=-1;j<=1;j++)for(int k=-1;k<=1;k++){
   if(map.TryGetValue(Tuple.Create(x+i,y+j,z+k),out bucket))foreach(V v in bucket)if(v.Near(p))return v;
  }
  var key=Tuple.Create(x,y,z);if(!map.TryGetValue(key,out bucket))map[key]=bucket=new List<V>();
  bucket.Add(p);return p;
 }
}
// NX returns an unordered set of edges for each planar face, including the
// boundaries of cutouts. Recover cycles before making simple STEP polygons.
static class PlanarLoops {
 static bool OnSegment(V p,V a,V b){
  V d=b-a;
  double t=Math.Max(0,Math.Min(1,(p-a).Dot(d)/d.Dot(d)));
  return p.Near(a+d*t);
 }
 static void Validate(List<Tuple<V,V>> edges,V n,string label){
  for(int i=0;i<edges.Count;i++)for(int j=0;j<i;j++){
   V a=edges[i].Item1,b=edges[i].Item2,c=edges[j].Item1,d=edges[j].Item2;
   // Adjacent edges may touch at their shared endpoint, but cannot double back.
   bool touch=(!a.Equals(c)&&!a.Equals(d)&&OnSegment(a,c,d))||
              (!b.Equals(c)&&!b.Equals(d)&&OnSegment(b,c,d))||
              (!c.Equals(a)&&!c.Equals(b)&&OnSegment(c,a,b))||
              (!d.Equals(a)&&!d.Equals(b)&&OnSegment(d,a,b));
   // Nonadjacent collinear fragments can give opposite signed round-off
   // when rotated. Require overlapping segment projections as well.
   V along=(b-a).Unit;
   double x=(c-a).Dot(along),y=(d-a).Dot(along);
   bool separated=Math.Max(x,y)<-G.E||Math.Min(x,y)>(b-a).Len+G.E;
   V u=n.Cross(b-a),v=n.Cross(d-c);
   bool cross=!separated&&!a.Equals(c)&&!a.Equals(d)&&!b.Equals(c)&&!b.Equals(d)&&
     (c-a).Dot(u)*(d-a).Dot(u)<0&&(a-c).Dot(v)*(b-c).Dot(v)<0;
   G.Require(!touch&&!cross,"면 경계 교차 또는 중첩 "+label);
  }
 }
 static bool Inside(Face ring,V p,V u,V v){
  bool inside=false;
  foreach(var e in ring.Edges()){
   V a=e.Item1-p,b=e.Item2-p;
   double y=a.Dot(v),z=b.Dot(v);
   if((y>0)!=(z>0)&&G.Mix(a.Dot(u),b.Dot(u),y/(y-z))>0)inside=!inside;
  }
  return inside;
 }
 public static List<Face> Read(string label,List<Tuple<V,V>> edges,Snap snap){
  G.Require(edges.Count>=3,"면 경계 없음 "+label);
  var links=new Dictionary<V,List<V>>();
  Action<V,V> link=(a,b)=>{
   if(!links.ContainsKey(a))links[a]=new List<V>();
   G.Require(!a.Near(b)&&!links[a].Contains(b),"짧거나 중복된 모서리 "+label);
   links[a].Add(b);
  };
  foreach(var edge in edges){link(edge.Item1,edge.Item2);link(edge.Item2,edge.Item1);}
  G.Require(links.Values.All(neighbors=>neighbors.Count==2),"열린 면 또는 분기된 경계 "+label);
  var rings=new List<Face>();
  var seen=new HashSet<V>();
  foreach(var edge in edges){
   V start=edge.Item1;
   if(seen.Contains(start))continue;
   var points=new List<V>{start};seen.Add(start);
   V prev=start,current=edge.Item2;
   while(!current.Equals(start)){
    G.Require(seen.Add(current),"경계 정점 중복 "+label);
    points.Add(current);
    var neighbors=links[current];
    V next=neighbors[0].Equals(prev)?neighbors[1]:neighbors[0];
    prev=current;current=next;
   }
   var ring=new Face(label,points.ToArray());
   G.Require(ring.Area>1e-8,"면 경계 면적 오류 "+label);
   rings.Add(ring);
  }
  Face outer=rings.OrderByDescending(f=>f.Area).First();
  V n=outer.N,o=outer.P[0];
  G.Require(links.Keys.All(p=>Math.Abs((p-o).Dot(n))<G.E),"비평면 경계 "+label);
  Validate(edges,n,label);
  if(rings.Count==1)return rings;

  V u=outer.Edges().Select(e=>e.Item2-e.Item1).OrderByDescending(d=>d.Len).First().Unit;
  V v=n.Cross(u).Unit;
  // Avoid cuts almost parallel to beam edges in rotated profiles.
  // A nearly coincident cross-section can introduce tolerance-size slivers.
  Func<V,double> spacing=axis=>{
   var xs=links.Keys.Select(p=>(p-o).Dot(axis)).OrderBy(xi=>xi).ToArray();
   double min=double.MaxValue;
   for(int k=1;k<xs.Length;k++)min=Math.Min(min,xs[k]-xs[k-1]);
   return min;
  };
  if(spacing(u)<100*G.E){
   V a=u,b=v;
   u=Enumerable.Range(1,31).Select(k=>a*Math.Cos(k*2.39996323)+b*Math.Sin(k*2.39996323))
     .OrderByDescending(axis=>spacing(axis)).First();
   v=n.Cross(u).Unit;
  }
  double area=0;
  foreach(var ring in rings){
   G.Require(ring==outer||Inside(outer,ring.P[0],u,v),"분리된 면 경계 "+label);
   int depth=rings.Count(other=>other!=ring&&Inside(other,ring.P[0],u,v));
   area+=depth%2==0?ring.Area:-ring.Area;
  }
  // Between consecutive vertex stations, crossing order is invariant. Pair
  // crossings by parity, so a hole subtracts material regardless of winding.
  var levels=new List<double>();var x=new Dictionary<V,double>();
  foreach(V p in links.Keys.OrderBy(q=>(q-o).Dot(u))){
   double s=(p-o).Dot(u);
   if(levels.Count==0||!G.Eq(levels.Last(),s))levels.Add(s);
   x[p]=levels.Last();
  }
  Func<Tuple<V,V>,double,V> at=(edge,s)=>{
   V a=edge.Item1,b=edge.Item2;
   if(x[a]==s)return a;
   if(x[b]==s)return b;
   return a+(b-a)*((s-x[a])/(x[b]-x[a]));
  };
  var pieces=new List<Face>();
  for(int i=1;i<levels.Count;i++){
   double l=levels[i-1],r=levels[i],mid=(l+r)*.5;
   var hits=edges.Where(e=>(x[e.Item1]<mid)!=(x[e.Item2]<mid))
    .OrderBy(e=>(at(e,mid)-o).Dot(v)).ToList();
   G.Require(hits.Count%2==0,"면 단면 교차수 오류 "+label);
   for(int j=0;j<hits.Count;j+=2){
    var low=hits[j];var high=hits[j+1];
    V[] pts=new[]{at(low,l),at(low,r),at(high,r),at(high,l)}.Select(snap.Point).Distinct().ToArray();
    var piece=new Face(label,pts).Orient(n);
    G.Require(pts.Length>=3&&piece.Area>1e-8,"면 분해 공차 오류 "+label);
    pieces.Add(piece);
   }
  }
  G.Require(pieces.Count>0&&Math.Abs(pieces.Sum(f=>f.Area)-area)<Math.Max(G.E,area*1e-7),
            "면 내부 경계 분해 면적 불일치 "+label);
  return pieces;
 }
}
class Solid {
 public string Name;
 public List<Face> Faces=new List<Face>();
 public Solid(string n){Name=n;}
 public IEnumerable<V> Points{get{return Faces.SelectMany(f=>f.P);}}
 public double Vol{get{V o=Faces[0].P[0];return Faces.Sum(f=>f.Volume(o));}}
 public void Add(string name,V normal,params V[] p){Faces.Add(new Face(name,p).Orient(normal));}
 // Conform partial edges where the two heights on a station differ.
 public void Conform(){
  var pts=Points.GroupBy(p=>p.Key).Select(g=>g.First()).ToArray();
  foreach(var f in Faces){
   List<V> loop=new List<V>();
   foreach(var e in f.Edges()){
    V a=e.Item1,b=e.Item2,u=(b-a).Unit;double l=(b-a).Len;
    loop.Add(a);
    loop.AddRange(pts.Where(p=>(p-a).Cross(u).Len<G.E&&(p-a).Dot(u)>G.E&&(p-a).Dot(u)<l-G.E).OrderBy(p=>(p-a).Dot(u)));
   }f.P=loop;
  }
 }
 // Orient an unordered set of NX loops via the edge graph. Reject open or non-manifold shells.
 public void Check(){
  G.Require(Faces.Count>=4,Name+" • 면 수 부족");
  var graph=new Dictionary<string,List<Tuple<int,int>>>();
  for(int i=0;i<Faces.Count;i++){
   Face f=Faces[i];G.Require(f.Area>1e-8&&f.P.All(p=>Math.Abs((p-f.P[0]).Dot(f.N))<G.E),Name+" • 평면 유효성 오류 "+f.Name);
   foreach(var e in f.Edges()){
    string a=e.Item1.Key,b=e.Item2.Key;G.Require(!e.Item1.Near(e.Item2),Name+" • 짧은 모서리");
    int sign=String.CompareOrdinal(a,b)<0?1:-1;string k=sign>0?a+"/"+b:b+"/"+a;
    if(!graph.ContainsKey(k))graph[k]=new List<Tuple<int,int>>();graph[k].Add(Tuple.Create(i,sign));
   }
  }
  var adj=Faces.Select(f=>new List<Tuple<int,int>>()).ToArray();
  foreach(var pair in graph){
   var e=pair.Value;G.Require(e.Count==2&&e[0].Item1!=e[1].Item1,Name+" • 열린 경계 또는 비다양체 "+pair.Key);
   for(int i=0;i<2;i++)adj[e[i].Item1].Add(Tuple.Create(e[1-i].Item1,-e[0].Item2*e[1].Item2));
  }
  int[] dir=new int[Faces.Count];dir[0]=1;var q=new Queue<int>();q.Enqueue(0);
  while(q.Count>0){int a=q.Dequeue();foreach(var e in adj[a]){
   int d=dir[a]*e.Item2;if(dir[e.Item1]==0){dir[e.Item1]=d;q.Enqueue(e.Item1);}else G.Require(dir[e.Item1]==d,"면 방향 충돌");
  }}
  G.Require(dir.All(d=>d!=0),Name+" • 분리된 솔리드 셸");
  for(int i=0;i<Faces.Count;i++)if(dir[i]<0)Faces[i].P.Reverse();
  if(Vol<0)foreach(Face f in Faces)f.P.Reverse();
  G.Require(Vol>G.E,Name+" • 체적 오류");
 }
 public static void Write(string path,List<Solid> ss){
  using(var w=new StreamWriter(path,false,G.Utf))foreach(var s in ss){
   w.WriteLine("B|"+s.Name);foreach(var f in s.Faces){
    w.WriteLine("F|"+f.Name);foreach(var e in f.Edges())w.WriteLine("E|"+e.Item1+"|"+e.Item2);
   }
  }
 }
 public static List<Solid> Read(string path){
  var snap=new Snap();var r=new List<Solid>();var edges=new List<Tuple<V,V>>();string label=null;
  var subdivided=new HashSet<Solid>();int faceId=0;
  foreach(var ln in File.ReadLines(path).Concat(new[]{"END"})){
   var a=ln.Split('|');if(a[0]=="E"){G.Require(label!=null,"면 이름 누락");edges.Add(Tuple.Create(snap.Point(V.From(a[1])),snap.Point(V.From(a[2]))));continue;}
   if(label!=null){
    var pieces=PlanarLoops.Read(label,edges,snap);
    faceId++;
    foreach(var face in pieces)face.SourceId=faceId;
    if(pieces.Count>1)subdivided.Add(r.Last());
    r.Last().Faces.AddRange(pieces);edges.Clear();label=null;
   }
   if(a[0]=="B"){r.Add(new Solid(a[1]));faceId=0;}
   else if(a[0]=="F"){G.Require(r.Count>0,"솔리드 이름 누락");label=a[1];}
   else if(a[0]!="END")throw new InvalidDataException("알 수 없는 형상 레코드");
  }
  foreach(var s in subdivided)s.Conform();
  G.Require(r.Count>0,"솔리드가 없습니다.");foreach(var s in r)s.Check();return r;
 }
}
class Span {
 public double A,B,T,U;public string Tag;public Face Src;
 // These are geometry invariants, not user-supplied face classifications.
 // Track lands through rectification so the optional preservation mode can protect them.
 public bool RectifiedLand,RectifiedFloor,StartWall,EndWall;
 public Span(double a,double b,double t,double u,string tag="",Face f=null){A=a;B=b;T=t;U=u;Tag=tag;Src=f;}
 public double H(double x){return G.Mix(T,U,(x-A)/(B-A));}
 public bool Flat{get{return G.Eq(T,U);}}
 // Contact / reinforcement labels always win over an assembly designation.
 const RegexOptions Flags=RegexOptions.IgnoreCase|RegexOptions.CultureInvariant;
 static readonly Regex FixedArea=new Regex(@"(^|[^A-Z])(KEEP|CONTACT|THERM|BOLT|RIB|WEB|FASTENER|INTERFACE|STIFFENER|COOLING|MOUNTING|VERTICAL[ _-]*FLANGE|REINFORCEMENT)|방열|열전달|접촉|체결|보강|수직[ ]*플랜지|유지",Flags);
 static readonly Regex Relief=new Regex(@"(^|[^A-Z])(LIGHT(?:ENING|[ _-]*WEIGHT(?:ING)?)?|WEIGHT[ _-]*(REDUCTION|RELIEF|DEPENDENT)|POCKET)([^A-Z]|$)|경량",Flags);
 static readonly Regex AssemblyRole=new Regex(@"(^|[^A-Z])(ASM|ASSY|ASSEMBLY)[ _-]*STEP([^A-Z]|$)|조립(용)?[ ]*단차",Flags);
 public static bool IsProtected(string role){return FixedArea.IsMatch(role??"")||Relief.IsMatch(role??"");}
 public bool Locked{get{return FixedArea.IsMatch(Tag??"");}}
 public bool Protected{get{return IsProtected(Tag);}}
 // Preserve inferred floors on the reconstructed solid only. The measured
 // source profile and its user-defined face names remain unchanged.
 public string SolidTag{get{return RectifiedFloor&&!Protected?"LIGHT_WEIGHTING":Tag;}}
 public bool AssemblyStep{get{return !Protected&&AssemblyRole.IsMatch(Tag??"");}}
 public Span Copy(){return (Span)MemberwiseClone();}
}
class Wing {
 public V D,N; public double M,Tip,RootOffset; // positive thickness is toward N. y=-RootOffset-M*t at the root.
 public List<Span> Profile=new List<Span>(),Widths=new List<Span>();
 public bool Contact{get{return Profile.Any(p=>p.Locked);}}
 public Span At(double x){return Profile.First(p=>x>=p.A-G.E&&x<=p.B+G.E);}
 public double W(double x){return Widths.First(p=>x>=p.A-G.E&&x<=p.B+G.E).H(x);}
 double Section(double width,double t){return t*(width+RootOffset+(M+Tip)*t*.5);}
 public double AreaAt(double x,double t){return Section(W(x),t);}
 public double Integrate(double a,double b,Func<double,double> h){
  // Width and thickness are linear on each piece. Their product and the
  // miter correction are quadratic, so Simpson's rule integrates them exactly.
  // Do not snap the moving bisection limit to a nearby width knot.
  double vol=0;
  foreach(var width in Widths){
   double l=Math.Max(a,width.A),r=Math.Min(b,width.B);
   if(r<=l)continue;
   double mid=(l+r)*.5;
   vol+=(r-l)*(Section(width.H(l),h(l))+4*Section(width.H(mid),h(mid))+Section(width.H(r),h(r)))/6;
  }return vol;
 }
 // Removing a level must remove its artificial cuts as well. A true width
 // kink survives even if it sits on a former step. Never mutate the source.
 static void Join(List<Span> spans,bool profile){
  int count=0;
  for(int i=0;i<spans.Count;i++){
   Span b=spans[i],a=count==0?null:spans[count-1];
   if(a!=null&&G.Eq(a.B,b.A)&&G.Eq(a.U,b.T)&&
      (!profile||a.Tag==b.Tag||(!a.Protected&&!b.Protected&&a.AssemblyStep==b.AssemblyStep))&&
      G.Eq(G.Mix(a.T,b.U,(a.B-a.A)/(b.B-a.A)),a.U)){
    a.B=b.B;a.U=b.U;a.Src=null;a.EndWall=b.EndWall;
    a.RectifiedLand|=b.RectifiedLand;a.RectifiedFloor|=b.RectifiedFloor;
    if(profile&&a.Tag!=b.Tag)a.Tag=a.AssemblyStep?"ASM_STEP":"MERGED";
   }else spans[count++]=b;
  }
  spans.RemoveRange(count,spans.Count-count);
 }
 public void Simplify(){Join(Profile,true);Join(Widths,false);}
 public Wing Copy(){
  var w=(Wing)MemberwiseClone();
  w.Profile=Profile.Select(p=>p.Copy()).ToList();w.Widths=Widths.Select(p=>p.Copy()).ToList();
  return w;
 }
}
class Rib {
 public double X,T,Y,Z;public Solid Body;public bool Tri;
}
partial class Model {
 public V O,A; public double L;public Wing[] W={new Wing(),new Wing()};public List<Rib> Ribs=new List<Rib>();
 public Model Copy(){var m=(Model)MemberwiseClone();m.W=W.Select(w=>w.Copy()).ToArray();return m;}
 public V Point(double x,int i,double y,double t){return O+A*x+W[i].D*y+W[i].N*t;}
 public double Angle{get{return G.Angle(W[0].D,W[1].D);}}
 public double Vol{get{return W.Sum(w=>w.Profile.Sum(p=>w.Integrate(p.A,p.B,p.H)))+Ribs.Sum(r=>r.Body.Vol);}}
 public Solid Make(int i,double a,double b,string suffix){
  Wing w=W[i];Solid s=new Solid("F"+(i+1)+suffix);var xs=G.Dist(w.Widths.Concat(w.Profile).Select(p=>p.A).Where(x=>x>a+G.E&&x<b-G.E).Concat(new[]{a,b}));
  Func<double,double,V> root=(x,t)=>Point(x,i,-w.RootOffset-w.M*t,t),tip=(x,t)=>Point(x,i,w.W(x)+w.Tip*t,t);
  Action<double,double,double,V> end=(x,t,u,n)=>s.Add("END",n,root(x,t),tip(x,t),tip(x,u),root(x,u));
  double prev=0;
  for(int j=1;j<xs.Count;j++){
   double l=xs[j-1],r=xs[j];var p=w.At((l+r)*.5);double t=p.H(l),u=p.H(r);
   if(!G.Eq(t,prev))end(l,prev,t,t>prev?-A:A);
   s.Add("INNER",-w.N,root(l,0),tip(l,0),tip(r,0),root(r,0));
   s.Add(p.SolidTag,w.N,root(l,t),tip(l,t),tip(r,u),root(r,u));
   s.Add("MITER",-w.D,root(l,0),root(l,t),root(r,u),root(r,0));
   s.Add("TIP",w.D,tip(l,0),tip(l,t),tip(r,u),tip(r,0));prev=u;
  }
  end(b,0,prev,A);s.Conform();s.Check();return s;
 }
 public List<Solid> Build(List<double> xs=null){
  var ss=new List<Solid>();if(xs==null)xs=new List<double>{0,L};
  if(Joined){
   for(int j=1;j<xs.Count;j++)ss.Add(MakeJoined(xs[j-1],xs[j],j));
  }else{
   for(int i=0;i<2;i++)for(int j=1;j<xs.Count;j++)ss.Add(Make(i,xs[j-1],xs[j],"_S"+j));
  }
  ss.AddRange(Ribs.Where(r=>!attached.Contains(r)).Select(r=>r.Body));
  G.Require(Math.Abs(ss.Sum(s=>s.Vol)-Vol)<Math.Max(1e-4,Vol*1e-7),"재구성 체적과 적분 결과 불일치");return ss;
 }
}
}
