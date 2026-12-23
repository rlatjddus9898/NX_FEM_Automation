using System;
using System.Collections.Generic;
using System.Linq;
namespace Longeron {
partial class Model {
 class Plane {
  public List<Face> F=new List<Face>();
  public V N{get{return F[0].N;}}
  public V P{get{return F[0].P[0];}}
  public IEnumerable<V> Points{get{return F.SelectMany(f=>f.P);}}
  public double Area{get{return F.Sum(f=>f.Area);}}
 }
 static double Range(IEnumerable<double> x){return x.Max()-x.Min();}
 static V Forward(V vector){
  V d=vector.Unit;
  return new[]{d.X,d.Y,d.Z}.OrderByDescending(Math.Abs).First()<0?-d:d;
 }
 internal static V Dominant(List<Solid> solids){
  // A rail cut into many short steps can have only transverse edges among
  // its longest edges. Weight each direction once per face by supported area,
  // so adding subdivisions does not multiply the vote of every cross-cut.
  var pts=solids.SelectMany(s=>s.Points).ToArray();
  var support=solids.SelectMany(s=>s.Faces).SelectMany(f=>{
   double area=f.Area;
   return f.Edges().Select(e=>Forward(e.Item2-e.Item1)).GroupBy(d=>d.Key)
      .Select(g=>new{Direction=g.First(),Area=area});
  }).GroupBy(x=>x.Direction.Key).Select(g=>new{D=g.First().Direction,Area=g.Sum(x=>x.Area)});
  double diagonal=new V(Range(pts.Select(p=>p.X)),Range(pts.Select(p=>p.Y)),Range(pts.Select(p=>p.Z))).Len;
  double best=0;V axis=new V();
  foreach(var direction in support.OrderByDescending(x=>x.Area)){
   if(direction.Area*diagonal<=best)break;
   double score=Range(pts.Select(p=>p.Dot(direction.D)))*direction.Area;
   if(score>best){best=score;axis=direction.D;}
  }
  G.Require(best>0,"길이 방향을 찾을 수 없습니다.");return axis;
 }
 // Within the open interval between two vertex stations, every projected
 // boundary is linear. Sweep it at both ends, preserving even diagonal seams
 // or tessellated planar faces. Accept only an unbroken, single-height strip.
 class SliceEdge {
  public double Left,Right;
  public double Mid{get{return (Left+Right)*.5;}}
 }
 class SkinPiece {
  public Span Segment;
  public double RootA,RootB;
 }
 static List<SkinPiece> ScanSkin(List<Face> faces,Wing w,int i,Func<V,double> X,Func<V,double> Y,Func<V,double> T,bool flatten){
  string name="F"+(i+1);
  var outer=faces.Where(f=>f.N.Dot(w.N)>G.E&&Math.Abs(f.N.Dot(w.D))<=G.E&&f.P.Min(T)>G.E)
   .Select(f=>new{Face=f,Min=f.P.Min(X),Max=f.P.Max(X),Edges=f.Edges().ToArray()}).ToList();
  var xs=G.Dist(outer.SelectMany(f=>f.Face.P.Select(X)).Concat(w.Widths.Select(p=>p.A)).Concat(new[]{w.Widths.Last().B}));
  var pieces=new List<SkinPiece>();var tips=new List<double>();
  for(int j=1;j<xs.Count;j++){
   double a=xs[j-1],b=xs[j];
   var strips=new List<Tuple<SliceEdge,SliceEdge>>();
   var names=new HashSet<string>(StringComparer.Ordinal);
   double t=0,u=0;
   bool assembly=false,unmarked=false;
   foreach(var part in outer){
    if(part.Min>a+G.E||part.Max<b-G.E)continue;
    var edges=new List<SliceEdge>();
    foreach(var edge in part.Edges){
     V p=edge.Item1,q=edge.Item2;
     double l=X(p),r=X(q);
     if(G.Eq(l,r)||Math.Min(l,r)>a+G.E||Math.Max(l,r)<b-G.E)continue;
     V left=p+(q-p)*((a-l)/(r-l)),right=p+(q-p)*((b-l)/(r-l));
     if(edges.Count==0&&strips.Count==0){t=T(left);u=T(right);}
     G.Require(G.Eq(t,T(left))&&G.Eq(u,T(right)),name+" • 폭 일부의 두께가 다릅니다. x="+G.F(a));
     edges.Add(new SliceEdge{Left=Y(left),Right=Y(right)});
    }
    G.Require(edges.Count>0&&edges.Count%2==0,name+" • 외측 면 폭 경계가 열려 있습니다. x="+G.F(a));
    edges.Sort((x,y)=>x.Mid.CompareTo(y.Mid));
    for(int k=0;k<edges.Count;k+=2)strips.Add(Tuple.Create(edges[k],edges[k+1]));
    var label=part.Face.Name??"";
    if(label.Length>0)names.Add(label);
    if(new Span(a,b,t,u,label).AssemblyStep)assembly=true;else unmarked=true;
   }
   G.Require(strips.Count>0,name+" • 두께 구간 누락 @ "+G.F(a));
   strips.Sort((x,y)=>x.Item1.Mid.CompareTo(y.Item1.Mid));
   var root=strips[0].Item1;var tip=root;
   foreach(var strip in strips){
    G.Require(G.Eq(tip.Left,strip.Item1.Left)&&G.Eq(tip.Right,strip.Item1.Right)&&
      strip.Item2.Left>=strip.Item1.Left-G.E&&strip.Item2.Right>=strip.Item1.Right-G.E,
      name+" • 폭 방향 두께 면의 틈 또는 중첩 @ "+G.F(a));
    tip=strip.Item2;
   }
   G.Require(tip.Left-root.Left>G.E&&tip.Right-root.Right>G.E&&t>G.E&&u>G.E,
     name+" • 외측 면 폭 또는 높이 오류 @ "+G.F(a));
   // Do not turn a partial assembly marking into permission to fill the full width.
   if(!flatten&&assembly&&unmarked)names.Add("KEEP");
   string role=string.Join(" ",names.OrderBy(n=>n,StringComparer.Ordinal));
   var section=new Span(a,b,t,u,role);
   pieces.Add(new SkinPiece{Segment=section,RootA=root.Left,RootB=root.Right});
   w.Profile.Add(section);
   tips.Add((tip.Left-w.W(a))/t);tips.Add((tip.Right-w.W(b))/u);
  }
  G.Require(pieces.Count>0&&Range(tips)<.0001,name+" • 불규칙한 단부입니다. 재구성을 중단했습니다.");
  w.Tip=tips.Average();
  return pieces;
 }

 void FitRoots(List<SkinPiece>[] skins,bool joined){
  Joined=joined;
  // The outside corner of a single extruded L may be the intersection of
  // two actual skin planes, rather than a fixed miter plane through the hinge.
  // At local thickness t its coordinate is -(tOther + t*cos(angle))/sin(angle).
  double sin=W[0].D.Cross(W[1].D).Len,cos=W[0].D.Dot(W[1].D);
  int fixedSide=Array.FindIndex(W,w=>w.Profile.All(s=>s.Flat&&G.Eq(s.T,w.Profile[0].T)));
  bool intersection=joined&&fixedSide>=0;
  for(int i=0;intersection&&i<2;i++)foreach(var p in skins[i]){
   var s=p.Segment;var other=W[1-i].At((s.A+s.B)*.5);
   if(!G.Eq(p.RootA,-(other.H(s.A)+cos*s.T)/sin)||!G.Eq(p.RootB,-(other.H(s.B)+cos*s.U)/sin)){
    intersection=false;break;
   }
  }
  if(intersection){
   FusedCorner=true;
   W[0].M=W[1].M=cos/sin;
   // Assign the cross-term t0*t1/sin exactly once, to the changing side.
   W[1-fixedSide].RootOffset=W[fixedSide].Profile[0].T/sin;
   return;
  }
  for(int i=0;i<2;i++){
   var ratios=skins[i].SelectMany(p=>new[]{-p.RootA/p.Segment.T,-p.RootB/p.Segment.U}).ToList();
   G.Require(Range(ratios)<.0001,"F"+(i+1)+" • 불규칙한 코너입니다. 재구성을 중단했습니다.");
   W[i].M=ratios.Average();
  }
  if(joined)G.Require((W[0].N-W[0].D*W[0].M).Unit.Near((W[1].N-W[1].D*W[1].M).Unit),
    "두 플랜지의 코너 연결을 재구성할 수 없습니다.");
 }
 public static Model Detect(List<Solid> ss,Action<string> log,bool flatten=false){
  var m=new Model();V axis=Dominant(ss);var points=ss.SelectMany(s=>s.Points).ToArray();
  double len=Range(points.Select(p=>p.Dot(axis)));
  var wings=ss.Where(s=>Range(s.Points.Select(p=>p.Dot(axis)))>.90*len).ToList();
  var fs=wings.SelectMany(s=>s.Faces).ToList();
  var planes=new List<Plane>();
  foreach(var f in fs.Where(f=>Math.Abs(f.N.Dot(axis))<G.E)){
   var pl=planes.Find(q=>q.N.Dot(f.N)>.99999999&&Math.Abs((f.P[0]-q.P).Dot(q.N))<G.E);
   if(pl==null){pl=new Plane();planes.Add(pl);}pl.F.Add(f);
  }
  var candidates=planes.Where(p=>Range(p.Points.Select(x=>x.Dot(axis)))>=len-G.E).OrderByDescending(p=>p.Area).ToList();
  Plane[] picked=null;double best=0;
  for(int a=0;a<candidates.Count;a++)for(int b=a+1;b<candidates.Count;b++){
   var f=candidates[a];var g=candidates[b];V k=f.N.Cross(g.N);
   if(k.Len<.01)continue;
   V c=f.P+k.Cross(f.N)*((g.P-f.P).Dot(g.N)/k.Dot(k));
   double score=f.Area*g.Area;
   if(score<=best)continue;
   // A concave hinge has both free edges in the positive half-space of the opposite inner plane.
   if(f.Points.Min(p=>(p-c).Dot(g.N)) < -G.E||g.Points.Min(p=>(p-c).Dot(f.N)) < -G.E)continue;
   if(f.Points.Min(p=>Math.Abs((p-c).Dot(g.N)))>G.E||g.Points.Min(p=>Math.Abs((p-c).Dot(f.N)))>G.E)continue;
   best=score;picked=new[]{f,g};m.A=k.Unit.Dot(axis)>0?k.Unit:-k.Unit;m.L=len;
   m.O=c+m.A*points.Min(p=>(p-c).Dot(m.A));
  }
  G.Require(picked!=null,"길이 전체를 잇는 두 플랜지의 내측 교선을 찾을 수 없습니다. 평면 L 단면과 정리된 단일 부품을 확인하세요.");
  Func<V,double> X=p=>(p-m.O).Dot(m.A);
  var skins=new List<SkinPiece>[2];
  for(int i=0;i<2;i++){
   var w=m.W[i];Plane pl=picked[i];w.N=-pl.N;w.D=m.A.Cross(w.N).Unit;
   if(w.D.Dot(picked[1-i].N)<0)w.D=-w.D;
   Func<V,double> Y=p=>(p-m.O).Dot(w.D),T=p=>(p-m.O).Dot(w.N);
   var knots=pl.Points.Where(p=>Y(p)>G.E).ToList();
   var border=pl.F.SelectMany(f=>f.Edges()).Where(e=>!G.Eq(X(e.Item1),X(e.Item2))).ToList();
   Func<double,double> envelope=x=>border.Where(e=>x>=Math.Min(X(e.Item1),X(e.Item2))-G.E&&x<=Math.Max(X(e.Item1),X(e.Item2))+G.E)
    .Select(e=>G.Mix(Y(e.Item1),Y(e.Item2),(x-X(e.Item1))/(X(e.Item2)-X(e.Item1)))).Max();
   var xs=G.Dist(knots.Select(X));G.Require(xs.Count>=2&&G.Eq(xs[0],0)&&G.Eq(xs.Last(),len),"플랜지 폭 경계가 양단에 도달하지 않습니다.");
   for(int j=1;j<xs.Count;j++){
    double l=xs[j-1],r=xs[j];var a=envelope(l);var b=envelope(r);
    var last=w.Widths.LastOrDefault();
    if(last!=null&&G.Eq(last.H(r),b)){last.B=r;last.U=b;}else w.Widths.Add(new Span(l,r,a,b));
   }
   skins[i]=ScanSkin(fs,w,i,X,Y,T,flatten);
   // A constraint on the matching inner face also protects the outer
   // section. Include a labelled transverse shoulder touching this wing.
   foreach(var f in pl.F.Concat(fs.Where(f=>Math.Abs(f.N.Dot(m.A))>.999999&&
      f.P.Max(T)>G.E&&f.P.Max(Y)>G.E)).Where(f=>Span.IsProtected(f.Name))){
    double a=f.P.Min(X),b=f.P.Max(X);
    foreach(var s in w.Profile){
     bool overlaps=G.Eq(a,b)?a>=s.A-G.E&&a<=s.B+G.E:s.B>a+G.E&&s.A<b-G.E;
     if(overlaps)s.Tag=(s.Tag+" "+f.Name).Trim();
    }
   }
   log("F"+(i+1)+"  폭 "+G.F(xs.Min(envelope))+" ~ "+G.F(xs.Max(envelope))+" mm   |   두께 구간 "+w.Profile.Count);
  }
  m.FitRoots(skins,wings.Count==1);
  log("주축 [ "+m.A+" ]   /   L = "+G.F(len)+" mm   /   단면 "+G.F(m.Angle)+"°");
  var ribs=ss.Except(wings).ToList();
  var sides=fs.Where(f=>Math.Abs(f.N.Dot(m.A))>.9999999&&f.P.Count>=3&&f.P.Count<=4&&
    f.P.All(p=>(p-m.O).Dot(m.W[0].N)<G.E&&(p-m.O).Dot(m.W[1].N)<G.E)&&
    f.P.Any(p=>(p-m.O).Cross(m.A).Len<G.E)).OrderBy(f=>X(f.P[0])).ToList();
  for(int k=0;k<sides.Count;k+=2){
   Face left=sides[k];G.Require(k+1<sides.Count,"보강재 반대면이 없습니다.");
   Face right=sides[k+1];V dx=m.A*(X(right.P[0])-X(left.P[0]));
   G.Require(left.N.Dot(m.A)<0&&right.N.Dot(m.A)>0&&left.P.All(p=>right.P.Any(q=>(p+dx).Near(q))),"수직 리브 형상 불일치");
   var body=new Solid("RIB"+k);body.Faces.Add(new Face("RIB",left.P.ToArray()));body.Faces.Add(new Face("RIB",right.P.ToArray()));
   foreach(var e in left.Edges())body.Faces.Add(new Face("WEB",e.Item2,e.Item1,e.Item1+dx,e.Item2+dx));
   var snap=new Snap();foreach(var f in body.Faces)f.P=f.P.Select(snap.Point).ToList();
   body.Check();ribs.Add(body);
  }
  foreach(var s in ribs){
   var ends=s.Faces.Where(f=>Math.Abs(f.N.Dot(m.A))>.9999999).OrderBy(f=>X(f.P[0])).ToList();
   G.Require(ends.Count==2,"수직 보강재 판별 실패 • "+s.Name);
   double l=X(ends[0].P[0]),r=X(ends[1].P[0]);
   var rib=new Rib{Body=s,T=r-l,X=(l+r)/2,Tri=ends[0].P.Count==3};
   double sin=m.W[0].D.Cross(m.W[1].D).Len;
   Func<V,double> y=p=>-(p-m.O).Dot(m.W[1].N)/sin,z=p=>-(p-m.O).Dot(m.W[0].N)/sin;
   rib.Y=s.Points.Max(y);rib.Z=s.Points.Max(z);
   G.Require(rib.Y>G.E&&rib.Z>G.E&&rib.Y<=m.W[0].W(rib.X)+G.E&&rib.Z<=m.W[1].W(rib.X)+G.E&&
    ends.All(e=>e.P.Count==(rib.Tri?3:4)&&e.P.All(p=>(G.Eq(y(p),0)||G.Eq(y(p),rib.Y))&&(G.Eq(z(p),0)||G.Eq(z(p),rib.Z)))&&e.P.Any(p=>G.Eq(y(p),0)&&G.Eq(z(p),0)))&&
    Math.Abs(s.Vol-rib.Y*rib.Z*sin*rib.T*(rib.Tri?.5:1))<.001,"보강재는 두 내측면에 접한 삼각형 또는 평행사변형 판여야 합니다.");
   G.Require(!m.Ribs.Any(o=>Math.Abs(o.X-rib.X)<(o.T+rib.T)*.5-G.E),"보강재가 겹칩니다.");m.Ribs.Add(rib);if(m.Joined&&!ss.Contains(s))m.attached.Add(rib);log("수직 보강재 • x = "+G.F(rib.X)+" mm   /   t = "+G.F(rib.T));
  }
  double original=ss.Sum(s=>s.Vol);
  G.Require(Math.Abs(m.Vol-original)<Math.Max(.001,original*1e-6),"원본 체적과 인식 모델이 일치하지 않습니다. 생략된 형상이 있어 작업을 중단합니다. ΔV = "+G.F(m.Vol-original));
  return m;
 }
}
}
