using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;

namespace Longeron {
partial class Shell {
 static string Side(bool mid){return mid?"Mid":"Inner";}
 static bool Varies(Wing wing){return wing.Profile.Any(p=>!p.Flat||!G.Eq(p.T,wing.Profile[0].T));}
 static string Constraint(Model m,int i){
  var w=m.W[i];
  if(w.Contact)return "조립·열전달 인터페이스";
  if(m.Ribs.Count>0)return "수직 보강재 접합선";
  if(Varies(w))return "두께 변화부 연속성";
  if(w.Profile.Any(p=>p.Protected))return "보호 영역";
  return "";
 }

 // Compare complete combinations, since moving one flange moves its neighbour's
 // trim edge. A feasible joint takes precedence over any volume improvement.
 public static Shell Create(Model m,List<double> cuts,Settings cfg,Audit audit){
  int choice=cfg.Reference==1?3:0;
  if(cfg.Reference==2){
   double best=double.PositiveInfinity;
   var failures=new List<string>();
   double vol=m.Vol;
   var trial=cfg.Copy();trial.Mating=true;
   for(int mask=0;mask<4;mask++){
    string label=Side((mask&1)!=0)+" / "+Side((mask&2)!=0);
    try{
     var quiet=new Audit{Log=s=>{}};
     Shell candidate=Construct(m,cuts,trial,quiet,mask);
     Mesh mesh=Mesh.Generate(candidate,trial,quiet);
     G.Require(mesh.Good&&mesh.Mates.Count>0,"QUAD 품질 미달 "+mesh.Failed+"개, 연결 성분 "+mesh.Components+"개, 미접합 "+mesh.Unpaired+"개");
     // Lexicographic priorities: physical references, continuous thickness,
     // shell volume fidelity, then worst-element quality. Keep Inner on a tie.
     double drift=Math.Abs(G.Pct(vol,mesh.Q.Sum(q=>q.Area*q.T)));
     double score=Math.Min(100,drift)+.1*(1-mesh.Q.Min(q=>q.Jac));
     for(int i=0;i<2;i++)if(candidate.Mid[i]){
      if(m.W[i].Contact)score+=10000;
      if(m.Ribs.Count>0)score+=1000;
      if(Varies(m.W[i])||m.W[i].Profile.Any(p=>p.Protected))score+=200;
     }
     audit.Log("Auto "+label+"  ·  접합 "+mesh.Mates.Count+"쌍, 등가 체적 차이 "+G.F(drift)+"%");
     if(score<best-1e-6){best=score;choice=mask;}
    }catch(InvalidDataException e){
     failures.Add(label+"  "+e.Message);
     audit.Log("Auto "+label+"  ·  제외  "+e.Message);
    }
   }
   G.Require(!double.IsInfinity(best),"기준면 조합 중 QUAD와 접합 검사를 통과한 경우가 없습니다. "+string.Join(" / ",failures));
  }
  var shell=Construct(m,cuts,cfg,audit,choice);
  for(int i=0;i<2;i++){
   string why=Constraint(m,i);
   string reason=cfg.Reference==2?(why==""?"접합·메시 품질 및 등가 체적":why):"지정 기준";
   string side=Side(shell.Mid[i]);
   if(shell.Mid[i]&&why!="")audit.Warn("F"+(i+1)+" Mid 적용  ·  "+why+" 위치 확인");
   audit.Log("F"+(i+1)+" 기준면  ·  "+side+(shell.Mid[i]?"":" + 두께 중심 오프셋")+"  ·  "+reason);
   audit.Events.Add(G.Csv("reference","F"+(i+1),0,m.L,"","","","",side+" "+reason));
  }
  return shell;
 }

 // Offset knots define a continuous piecewise-linear reference. A discontinuous
 // plateau thickness remains local to its patch, even at a shared ramp endpoint.
 sealed class OffsetLine {
  readonly List<double> x=new List<double>(),y=new List<double>();
  public IEnumerable<double> Knots{get{return x;}}
  void Add(double a,double b){x.Add(a);y.Add(b);}
  public OffsetLine(Wing w,bool mid,List<double> cuts,Settings cfg,Audit audit,int wing){
   if(!mid){Add(0,0);Add(cuts.Last(),0);return;}
   var spans=new List<Span>();
   for(int i=1;i<cuts.Count;i++)spans.Add(w.At((cuts[i-1]+cuts[i])*.5));
   Add(cuts[0],spans[0].H(cuts[0])*.5);
   int bridges=0;
   for(int j=0;j<spans.Count;j++){
    double a=cuts[j],b=cuts[j+1],room=b-a;
    Span s=spans[j];double hi=s.H(b)*.5;
    double next=j+1==spans.Count?hi:(hi+spans[j+1].H(b)*.5)*.5;
    bool left=!G.Eq(y.Last(),s.H(a)*.5),right=!G.Eq(next,hi);
    if(right)bridges++;
    if(left||right){
     double min=Math.Max(cfg.MinEdge,2*G.E),dx=Math.Max(min,Math.Min(cfg.Size,room*.3));
     if(left&&right&&room-2*dx<min-G.E){
      if(room>=2*min)Add((a+b)*.5,s.H((a+b)*.5)*.5);
      else audit.Warn("F"+wing+" x="+G.F(a)+" mm  ·  좁은 Mid 연결부의 양 끝점을 직접 연결했습니다.");
     }else if(room-dx>=min-G.E){
      if(left)Add(a+dx,s.H(a+dx)*.5);
      if(right)Add(b-dx,s.H(b-dx)*.5);
     }else audit.Warn("F"+wing+" x="+G.F(a)+" mm  ·  짧은 Mid 연결부의 추가 분할을 생략했습니다.");
    }
    Add(b,next);
   }
   if(bridges>0)audit.Log("F"+wing+" Mid 두께 전이 "+bridges+"곳  ·  인접 중심면의 공통 경계 연결");
  }
  public double At(double station){
   int i=x.BinarySearch(station);if(i>=0)return y[i];i=~i;
   if(i==0)return y[0];if(i==x.Count)return y.Last();
   return G.Mix(y[i-1],y[i],(station-x[i-1])/(x[i]-x[i-1]));
  }
 }
 static Shell Construct(Model m,List<double> cuts,Settings cfg,Audit audit,int mask){
  var shell=new Shell();var items=shell.Patches;var W=m.W;
  var curves=new OffsetLine[2];
  for(int i=0;i<2;i++){
   shell.Mid[i]=(mask&(1<<i))!=0;
   curves[i]=new OffsetLine(W[i],shell.Mid[i],cuts,cfg,audit,i+1);
  }
  double d=W[0].N.Dot(W[1].N);
  G.Require(1-d*d>1e-10,"평행한 플랜지 사이에 공통 교선을 계산할 수 없습니다.");
  // Solve N1·v=h1, N2·v=h2, A·v=0. Both trimmed strips use this exact vertex.
  Func<double,V> corner=x=>{
   double u=curves[0].At(x),v=curves[1].At(x);
   return m.O+m.A*x+(W[0].N*(u-d*v)+W[1].N*(v-d*u))*(1/(1-d*d));
  };
  Func<int,double,V> tip=(i,x)=>{
   double h=curves[i].At(x);return m.Point(x,i,W[i].W(x)+W[i].Tip*h,h);
  };
  Func<int,double,double,V> surface=(i,x,f)=>{
   V c=corner(x),span=tip(i,x)-c;
   G.Require(span.Dot(W[i].D)>G.E,"기준면 교선이 플랜지 끝을 벗어납니다.");
   return c+span*f;
  };
  // Keep the physical rib tip coordinate along each flange. Reusing Inner
  // fractions on offset sheets would move a partial rib along the flange.
  Func<int,Rib,double> fraction=(i,r)=>{
   double a=i==0?r.Y:r.Z;
   if(G.Eq(a,W[i].W(r.X)))return 1;
   V c=corner(r.X);
   double f=(m.Point(r.X,i,a,0)-c).Dot(W[i].D)/(tip(i,r.X)-c).Dot(W[i].D);
   G.Require(f>0&&f<1,"수직 보강재가 기준면 범위를 벗어납니다. x="+G.F(r.X));return f;
  };
  var fractions=RibLines(m,fraction);
  var knots=G.Dist(cuts.Concat(curves[0].Knots).Concat(curves[1].Knots));
  var stations=SplitPlan.Mapped(m,knots,fractions,cfg,audit,shell.Plan);
  G.Require((long)stations.Count*(fractions[0].Count+fractions[1].Count-2)<=500002,"분할 면 50만 개 초과");
  for(int j=1;j<stations.Count;j++){
   double a=stations[j-1],b=stations[j];
   for(int i=0;i<2;i++){
    var f=fractions[i];var s=W[i].At((a+b)*.5);
    for(int l=1;l<f.Count;l++){
     double y=f[l-1],z=f[l];
     items.Add(new Patch{X=a,Region="F"+(i+1),Normal=W[i].N,T=s.H(a),U=s.H(b),Inner=!shell.Mid[i],
      P=new[]{surface(i,a,y),surface(i,b,y),surface(i,b,z),surface(i,a,z)}});
    }
   }
  }
  var starts=new List<int>();
  int n=0;
  foreach(var r in m.Ribs){
   starts.Add(items.Count);
   string region="R"+(++n);var c=corner(r.X);
   double y=fraction(0,r),z=fraction(1,r);
   var fy=fractions[0].Where(t=>t<=y+1e-10).ToArray();var fz=fractions[1].Where(t=>t<=z+1e-10).ToArray();
   Action<V[]> append=ps=>{
    G.Require(items.Count<500000,"분할 면 50만 개 초과");
    items.Add(new Patch{X=r.X,Region=region,T=r.T,U=r.T,Inner=false,P=ps,Normal=m.A});
   };
   if(r.Tri){
    Triangle(c,surface(0,r.X,y),surface(1,r.X,z),fy,fz,append);
   }else{
    Func<int,int,V> p=(i,j)=>surface(0,r.X,fy[i])+surface(1,r.X,fz[j])-c;
    G.Require((long)(fy.Length-1)*(fz.Length-1)+items.Count<=500000,"분할 면 50만 개 초과");
    for(int i=1;i<fy.Length;i++)for(int j=1;j<fz.Length;j++)append(new[]{p(i-1,j-1),p(i,j-1),p(i,j),p(i-1,j)});
   }
  }
  var snap=new Snap();foreach(var p in items)p.P=p.P.Select(snap.Point).ToArray();
  foreach(var p in items){
   var f=p.Face();
   G.Require(f.Area>=Math.Max(G.E,cfg.MinEdge*cfg.MinEdge*cfg.Jac)&&f.Edges().All(e=>(e.Item1-e.Item2).Len>=cfg.MinEdge-G.E),
    p.Region+" x="+G.F(p.X)+" • 짧거나 작은 필수 분할 면입니다. 접합 위치와 최소 길이를 검토하세요.");
   G.Require(p.P.All(v=>Math.Abs((v-p.P[0]).Dot(f.N))<G.E),"평면으로 분할할 수 없는 셸 면입니다. "+p.Region);
  }
  // A single connected mesh could still have a hanging section of a rib.
  // Check both complete legs against the actual snapped flange boundaries.
  starts.Add(items.Count);
  int lanes=fractions[0].Count+fractions[1].Count-2;
  for(int k=0;k<m.Ribs.Count;k++){
   var rib=m.Ribs[k];double x=rib.X;
   int at=stations.BinarySearch(x);
   if(at<0){at=~at;if(at>0&&G.Eq(stations[at-1],x))at--;}
   G.Require(at<stations.Count&&G.Eq(stations[at],x),"보강재 접합 단면 누락");
   var edges=new HashSet<string>();
   for(int j=starts[k];j<starts[k+1];j++)foreach(var edge in items[j].Face().Edges()){
    string a=edge.Item1.Key,b=edge.Item2.Key;
    edges.Add(a+"/"+b);edges.Add(b+"/"+a);
   }
   int first=at==stations.Count-1?(at-1)*lanes:at*lanes;
   for(int wing=0;wing<2;wing++){
    var f=fractions[wing];double end=fraction(wing,rib);
    for(int j=1;j<f.Count&&f[j]<=end+1e-10;j++){
     var quad=items[first+j-1].P;
     string key=at==stations.Count-1?quad[1].Key+"/"+quad[2].Key:quad[0].Key+"/"+quad[3].Key;
     G.Require(edges.Contains(key),"수직 보강재 R"+(k+1)+" / F"+(wing+1)+" 공통 모서리 불일치");
    }
    first+=f.Count-1;
   }
  }
  return shell;
 }

 // Other ribs may already have split one leg of a triangular web. Propagate
 // only the outer half's cuts across its median. The inner halves can each
 // have their own spacing and terminate on the free hypotenuse.
 static List<double>[] RibLines(Model m,Func<int,Rib,double> fraction){
  var lines=new[]{new List<double>{0,1},new List<double>{0,1}};
  Func<int,double,bool> insert=(i,t)=>{
   if(lines[i].Any(x=>Math.Abs(t-x)<1e-10))return false;
   G.Require(lines[i].Count<2000,"보강재 공통 분할 수가 지나치게 많습니다.");
   lines[i].Add(t);return true;
  };
  foreach(var rib in m.Ribs)for(int i=0;i<2;i++){
   double t=fraction(i,rib);insert(i,t);
   if(rib.Tri)insert(i,t*.5);
  }
  var triangles=m.Ribs.Where(r=>r.Tri).ToList();
  bool changed;
  do{
   changed=false;
   foreach(var rib in triangles)for(int i=0;i<2;i++){
    double t=fraction(i,rib),other=fraction(1-i,rib);
    foreach(double x in lines[i])if(x>t*.5&&x<t)changed|=insert(1-i,x/t*other);
   }
  }while(changed);
  foreach(var line in lines)line.Sort();
  return lines;
 }
 static void Triangle(V c,V p,V q,double[] yp,double[] zq,Action<V[]> append){
  var v=(p+c)*.5;var w=(q+c)*.5;var h=(p+q)*.5;var g=(c+p+q)*(1.0/3);
  var y=yp.Select(x=>2*x/yp.Last()).ToArray();var z=zq.Select(x=>2*x/zq.Last()).ToArray();
  var nearY=y.Where(x=>x<=1+1e-8).ToArray();var nearZ=z.Where(x=>x<=1+1e-8).ToArray();
  var farY=y.Where(x=>x>=1-1e-8).Reverse().Select(x=>2-x).ToArray();
  var farZ=z.Where(x=>x>=1-1e-8).Reverse().Select(x=>2-x).ToArray();
  G.Require(farY.Length==farZ.Length&&farY.Zip(farZ,G.Eq).All(b=>b),"삼각 보강재 대향 모서리 분할 수 불일치");
  Action<V,V,V,double[],double[]> grid=(a,b,d,us,vs)=>{
   Func<double,double,V> pt=(s,t)=>(a*(1-s)+b*s)*(1-t)+(d*(1-s)+g*s)*t;
   for(int i=1;i<us.Length;i++)for(int j=1;j<vs.Length;j++)
    append(new[]{pt(us[i-1],vs[j-1]),pt(us[i],vs[j-1]),pt(us[i],vs[j]),pt(us[i-1],vs[j])});
  };
  grid(c,v,w,nearY,nearZ);
  grid(p,v,h,farY,nearZ);
  grid(q,w,h,farZ,nearY);
 }
}
}
