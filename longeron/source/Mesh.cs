using System;
using System.Linq;
using System.Collections.Generic;
using System.IO;
namespace Longeron {
class Patch {
 public string Region;public V[] P;public V Normal;public double T,U;public bool Inner;
 public double X;public int[] Seeds=new int[2];
 public V Map(double u,double v){return (P[0]*(1-u)+P[1]*u)*(1-v)+(P[3]*(1-u)+P[2]*u)*v;}
 public double Length(int d){return ((P[(d+1)%4]-P[d]).Len+(P[(d+3)%4]-P[d+2]).Len)*.5;}
 public Face Face(){return new Face(Region,P).Orient(Normal);}
}
class Shell {
 public List<Patch> Patches=new List<Patch>();public bool[] Mid=new bool[2];
 // A separate planar STEP sheet for every four-sided boundary. Keeping the
 // individual faces prevents STEP import from sewing away the partition lines.
 public List<Solid> Geometry(){
  return Patches.Select(p=>new Solid(p.Region){Faces=new List<Face>{p.Face()}}).ToList();
 }
 public void Write(string path){
  File.WriteAllLines(path,Patches.Select(p=>string.Join("|",new[]{
    p.Region,G.F(p.X),G.F(p.T),G.F(p.U),p.Inner?"1":"0",p.Normal.ToString(),
    p.P[0].ToString(),p.P[1].ToString(),p.P[2].ToString(),p.P[3].ToString()})),G.Utf);
 }
 static V Vector(string text){
  G.Require(text.Split(' ').Length==3,"셸 좌표 형식 오류");return V.From(text);
 }
 public static Shell Read(string path){
  var sh=new Shell();var snap=new Snap();
  foreach(string line in File.ReadLines(path)){
   string[] a=line.Split('|');
   G.Require(a.Length==10&&(a[4]=="1"||a[4]=="0")&&System.Text.RegularExpressions.Regex.IsMatch(a[0],@"^[FR][1-9][0-9]*$"),
    "이상화 PRT의 분할 정보가 올바르지 않습니다.");
   var p=new Patch{Region=a[0],X=G.D(a[1]),T=G.D(a[2]),U=G.D(a[3]),Inner=a[4]=="1",
                   Normal=Vector(a[5]).Unit,P=a.Skip(6).Select(Vector).Select(snap.Point).ToArray()};
   var f=p.Face();
   G.Require(p.T>0&&p.U>0&&f.Area>G.E&&p.P.Select(v=>v.Key).Distinct().Count()==4&&
     p.P.All(v=>Math.Abs((v-p.P[0]).Dot(f.N))<G.E)&&Math.Abs(f.N.Dot(p.Normal))>G.E,
     "두께 또는 분할 면 좌표가 유효하지 않습니다. "+p.Region);
   sh.Patches.Add(p);
   G.Require(sh.Patches.Count<=500000,"분할 면 50만 개 초과");
  }
  G.Require(sh.Patches.Count>0,"저장된 분할 면이 없습니다.");return sh;
 }
 // Add common cross sections to avoid very elongated unpartitioned faces.
 // Every flange uses the same cuts, including on both sides of a rib.
 public static List<double> Blocks(List<double> boundaries,double width,Settings cfg){
  if(!cfg.Split)return boundaries;
  var result=new List<double>{boundaries[0]};
  double target=Math.Max(4*cfg.Size,2*width);
  for(int j=1;j<boundaries.Count;j++){
   double a=boundaries[j-1],b=boundaries[j];
   double count=Math.Max(1,Math.Ceiling((b-a)/target));
   G.Require(count+result.Count<=50000,"분할 면이 너무 많습니다. 요소 크기를 확인하세요.");
   for(int i=1;i<count;i++)result.Add(G.Mix(a,b,i/count));
   result.Add(b);
  }
  return result;
 }
 public static Shell Create(Model m,List<double> cuts,Settings cfg,Audit audit){
  var shell=new Shell();var items=shell.Patches;
  var fractions=new List<double>[2];var W=m.W;
  for(int i=0;i<2;i++){
   var w=W[i];bool steady=w.Profile.All(p=>p.Flat&&G.Eq(p.T,w.Profile.First().T)&&!p.Protected);
   shell.Mid[i]=cfg.Reference==1||(cfg.Reference==2&&steady&&m.Ribs.Count==0);
   audit.Log("F"+(i+1)+" 기준면  ·  "+(shell.Mid[i]?"Mid":"Inner + 두께 중심 오프셋"));
   var widths=new List<double>{0,1};
   foreach(var rib in m.Ribs){double r=(i==0?rib.Y:rib.Z)/w.W(rib.X);if(G.Eq(r,1))r=1;widths.Add(r);if(rib.Tri)widths.Add(r*.5);}
   fractions[i]=G.Dist(widths);
  }
  Func<int,double,double> shift=(i,x)=>{
   if(!shell.Mid[i])return 0;var q=W[i].Profile.Where(p=>p.A<=x+G.E&&p.B>=x-G.E).ToList();
   return q.Average(p=>p.H(x))*.5;
  };
  Func<double,V> corner=x=>{
   double d=W[0].N.Dot(W[1].N),u=shift(0,x),v=shift(1,x);
   return m.O+m.A*x+(W[0].N*(u-d*v)+W[1].N*(v-d*u))*(1/(1-d*d));
  };
  Func<int,double,double,V> surface=(i,x,f)=>{
   V c=corner(x),tip=m.Point(x,i,W[i].W(x)+W[i].Tip*shift(i,x),shift(i,x));return c+(tip-c)*f;
  };
  var stations=new List<double>(cuts);
  if(shell.Mid.Any(x=>x)){
   for(int j=1;j<cuts.Count;j++){
    double a=cuts[j-1],b=cuts[j],dx=Math.Min(cfg.Size,(b-a)*.3);
    foreach(int i in new[]{0,1})if(shell.Mid[i]){
     var s=W[i].At((a+b)*.5);
     if(!G.Eq(shift(i,a),s.H(a)*.5))stations.Add(a+dx);
     if(!G.Eq(shift(i,b),s.H(b)*.5))stations.Add(b-dx);
    }
   }
  }
  stations=Blocks(G.Dist(stations),W.Min(w=>w.Widths.Min(q=>Math.Min(q.T,q.U))),cfg);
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
  int n=0;foreach(var r in m.Ribs){
   string region="R"+(++n);var c=corner(r.X);
   double y=r.Y/W[0].W(r.X),z=r.Z/W[1].W(r.X);
   var fy=fractions[0].Where(t=>t<=y+G.E).ToArray();var fz=fractions[1].Where(t=>t<=z+G.E).ToArray();
   Action<V[]> append=ps=>items.Add(new Patch{X=r.X,Region=region,T=r.T,U=r.T,Inner=false,P=ps,Normal=m.A});
   if(r.Tri){
    G.Require(fy.Length==3&&fz.Length==3,"삼각 보강재 "+region+" • 다른 보강재와 폭 방향 경계가 충돌합니다.");
    V[] v={c,surface(0,r.X,y),surface(1,r.X,z)};
    for(int k=0;k<3;k++)append(new[]{v[k],(v[k]+v[(k+1)%3])*.5,V.Avg(v),(v[k]+v[(k+2)%3])*.5});
   }else{
    Func<int,int,V> p=(i,j)=>surface(0,r.X,fy[i])+surface(1,r.X,fz[j])-c;
    for(int i=1;i<fy.Length;i++)for(int j=1;j<fz.Length;j++)append(new[]{p(i-1,j-1),p(i,j-1),p(i,j),p(i-1,j)});
   }
  }
  var snap=new Snap();foreach(var p in items)p.P=p.P.Select(snap.Point).ToArray();
  foreach(var p in items)G.Require(p.Face().Area>G.E&&p.Face().Edges().All(e=>(e.Item1-e.Item2).Len>=cfg.MinEdge),
    p.Region+" x="+G.F(p.X)+" • 최소 길이 미만의 필수 경계. Split 또는 최소 길이를 검토하세요.");
  return shell;
 }
}
class Sets {
 int[] p;public Sets(int n){p=Enumerable.Range(0,n).ToArray();}
 public int Root(int i){while(i!=p[i]){p[i]=p[p[i]];i=p[i];}return i;}
 public void Link(int a,int b){p[Root(b)]=Root(a);}
}
class Quad {
 public int[] N;public int Id,Pid,PatchId;public string Region;public double X,T,Offset,Aspect,Skew,Jac,Warp,Area,Min;public bool Good;
 public void Check(List<V> nodes,V norm,Settings cfg){
  var v=N.Select(n=>nodes[n-1]).ToArray();
  if((v[1]-v[0]).Cross(v[3]-v[0]).Dot(norm)<0){int tmp=N[1];N[1]=N[3];N[3]=tmp;v=N.Select(n=>nodes[n-1]).ToArray();}
  var f=new Face("",v);Area=f.Area;V n0=f.N;
  var e=f.Edges().Select(e1=>e1.Item2-e1.Item1).ToArray();var nn=new V[4];
  Min=e.Min(u=>u.Len);Aspect=e.Max(u=>u.Len)/Min;Jac=1;
  for(int i=0;i<4;i++){
   V a=e[i],b=-e[(i+3)%4];nn[i]=a.Cross(b).Unit;
   Skew=Math.Max(Skew,Math.Abs(90-G.Angle(a,b)));
   Jac=Math.Min(Jac,a.Cross(b).Dot(n0)/(a.Len*b.Len));
  }
  Warp=Math.Max(G.Angle(nn[0],nn[2]),G.Angle(nn[1],nn[3]));
  Good=Jac>0&&Jac>=cfg.Jac-1e-8&&Aspect<=cfg.Aspect+G.E&&Warp<=cfg.Warp+G.E&&Skew<=cfg.Skew+G.E&&Min>=cfg.MinEdge-G.E;
 }
}
class Mesh {
 public List<V> Nodes=new List<V>();public List<Quad> Q=new List<Quad>();public int Components,Duplicates,Orphans,Joined,Unpaired;
 public Dictionary<double,int> Properties=new Dictionary<double,int>();public List<string> Pairs=new List<string>(),Mates=new List<string>();
 // Each face initially owns its complete grid. Only matching *edges* can
 // identify nodes. Mere coordinate coincidence must not join unrelated faces.
 static int[] Chain(Patch patch,int first,int edge){
  int a=patch.Seeds[0],b=patch.Seeds[1],stride=b+1;
  int count=patch.Seeds[edge%2];
  var row=new int[count+1];
  for(int i=0;i<=count;i++)
   row[i]=first+(edge==0?i*stride:edge==1?a*stride+i:edge==2?(a-i)*stride+b:b-i);
  return row;
 }
 static Mesh Bind(List<Patch> pp,Dictionary<string,List<int>> edges,Settings cfg){
  var m=new Mesh();int total=0;
  int[] start=new int[pp.Count];
  for(int k=0;k<pp.Count;k++){
   start[k]=total;total+=(pp[k].Seeds[0]+1)*(pp[k].Seeds[1]+1);
  }
  var joined=new Sets(total);
  var pairs=new List<Tuple<int,int,int[],int[]>>();
  m.Pairs.Add("regions,divisions,method,edge");
  foreach(var entry in edges.Where(e=>e.Value.Count>1)){
   var refs=entry.Value;
   var regs=refs.Select(h=>pp[h/4].Region).Distinct().ToArray();
   foreach(var group in refs.GroupBy(h=>cfg.Mating?"":pp[h/4].Region)){
    int h=group.First();var p=pp[h/4];var a=Chain(p,start[h/4],h%4);
    foreach(int other in group.Skip(1)){
     var q=pp[other/4];var b=Chain(q,start[other/4],other%4);
     G.Require(a.Length==b.Length,"분할면 경계 절점 수 불일치");
     if(!p.P[h%4].Near(q.P[other%4]))Array.Reverse(b);
     for(int i=0;i<a.Length;i++)joined.Link(a[i],b[i]);
     pairs.Add(Tuple.Create(h,other,a,b));
    }
   }
   bool paired=cfg.Mating||regs.Length==1;
   if(paired)m.Joined++;else m.Unpaired++;
   m.Pairs.Add(G.Csv(string.Join("/",regs),pp[refs[0]/4].Seeds[refs[0]%2],paired?"shared GRID":"disconnected",entry.Key));
  }
  var assigned=new int[total];var physical=new HashSet<string>();
  for(int k=0;k<pp.Count;k++){
   Patch p=pp[k];int a=p.Seeds[0],b=p.Seeds[1];int[,] grid=new int[a+1,b+1];
   for(int i=0;i<=a;i++)for(int j=0;j<=b;j++){
    V v=p.Map((double)i/a,(double)j/b);
    int root=joined.Root(start[k]+i*(b+1)+j);
    if(assigned[root]==0){
     if(!physical.Add(v.Key))m.Duplicates++;
     m.Nodes.Add(v);assigned[root]=m.Nodes.Count;
    }else G.Require(m.Nodes[assigned[root]-1].Near(v),"Mesh Mating 경계 좌표 불일치");
    grid[i,j]=assigned[root];
   }
   for(int i=0;i<a;i++)for(int j=0;j<b;j++){
    double t=Math.Round(G.Mix(p.T,p.U,(i+.5)/a),7);
    if(!m.Properties.ContainsKey(t))m.Properties.Add(t,m.Properties.Count+1);
    var q=new Quad{N=new[]{grid[i,j],grid[i+1,j],grid[i+1,j+1],grid[i,j+1]},PatchId=k+1,T=t,
      Pid=m.Properties[t],Region=p.Region,X=p.X,Offset=p.Inner?t*.5:0,Id=m.Q.Count+1};
    q.Check(m.Nodes,p.Normal,cfg);m.Q.Add(q);
   }
  }
  foreach(var pair in pairs){
   var ids=pair.Item3.Select(i=>assigned[joined.Root(i)]).ToArray();
   G.Require(ids.Distinct().Count()==ids.Length&&ids.SequenceEqual(pair.Item4.Select(i=>assigned[joined.Root(i)])),
             "Mesh Mating 공통 절점 연결 실패");
   m.Mates.Add((pair.Item1/4+1)+"|"+pair.Item1%4+"|"+(pair.Item2/4+1)+"|"+pair.Item2%4+"|"+string.Join(" ",ids));
  }
  var cc=new Sets(m.Nodes.Count+1);var used=new HashSet<int>();
  foreach(var q in m.Q)foreach(int id in q.N){cc.Link(q.N[0],id);used.Add(id);}
  m.Components=used.Select(id=>cc.Root(id)).Distinct().Count();m.Orphans=m.Nodes.Count-used.Count;
  return m;
 }
 public int Failed{get{return Q.Count(q=>!q.Good);}}
 public bool Good{get{return Failed==0&&Duplicates==0&&Orphans==0&&Components==1&&Unpaired==0;}}
 public static Mesh Generate(Shell sh,Settings cfg,Audit audit){
  var pp=sh.Patches;var links=new Sets(pp.Count*2);var edge=new Dictionary<string,List<int>>();
  G.Require(pp.Count>0,"분할 면이 없습니다.");
  var faces=new HashSet<string>();
  foreach(var p in pp)G.Require(faces.Add(string.Join("/",p.P.Select(v=>v.Key).OrderBy(k=>k))),"중복 분할면");
  for(int i=0;i<pp.Count;i++)for(int k=0;k<4;k++){
   string a=pp[i].P[k].Key,b=pp[i].P[(k+1)%4].Key;string key=String.CompareOrdinal(a,b)<0?a+"/"+b:b+"/"+a;
   if(!edge.ContainsKey(key))edge[key]=new List<int>();var owners=edge[key];
   if(owners.Count>0)links.Link(2*(owners[0]/4)+owners[0]%2,2*i+k%2);owners.Add(4*i+k);
  }
  var groups=Enumerable.Range(0,pp.Count*2).GroupBy(i=>links.Root(i)).ToList();
  Mesh best=null;int[][] seeds=null;
  for(int pass=0;pass<3;pass++){
   foreach(var g in groups){
    double len=g.Average(i=>pp[i/2].Length(i%2));
    double target=cfg.Size/(pass==0?1:pass==1?1.4:2.0);
    double count=Math.Max(1,Math.Floor(len/target+.5000001));
    G.Require(count<100000,"Seed 수 과다 • Target Size를 늘리세요.");
    foreach(int i in g)pp[i/2].Seeds[i%2]=(int)count;
   }
   // Raise seeds on elongated patches, propagating to every incident and opposite edge.
   if(pass>0)for(int round=0;round<4;round++){
    foreach(var p in pp)for(int k=0;k<2;k++){
     double req=p.Length(k)/((p.Length(1-k)/p.Seeds[1-k])*Math.Max(1.02,cfg.Aspect*.97));
     if(req>p.Seeds[k])p.Seeds[k]=(int)Math.Min(100000,Math.Ceiling(req));
    }
    foreach(var g in groups){int max=g.Max(i=>pp[i/2].Seeds[i%2]);foreach(int i in g)pp[i/2].Seeds[i%2]=max;}
   }
   if(pp.Sum(p=>(long)p.Seeds[0]*p.Seeds[1])>500000){if(best!=null)break;throw new InvalidDataException("요소 50만 개 초과 • Target Size를 늘리세요.");}
   Mesh m=Bind(pp,edge,cfg);
   audit.Log("QUAD 시도 "+(pass+1)+"   /   "+m.Q.Count+" 요소   /   기준 미달 "+m.Failed+"   /   연결 성분 "+m.Components);
   if(best==null||m.Failed/(double)m.Q.Count<best.Failed/(double)best.Q.Count){best=m;seeds=pp.Select(p=>(int[])p.Seeds.Clone()).ToArray();}
   if(m.Good)break;
  }
  for(int j=0;j<pp.Count;j++)pp[j].Seeds=seeds[j];
  audit.Log("면 분할 "+pp.Count+"개 · Mesh Mating "+best.Mates.Count+"쌍 · 미접합 "+best.Unpaired+"개");
  if(!best.Good)audit.Warn("메시 검증 실패 • 실패 요소 및 접합 내역은 quality.csv, interfaces.csv 참조");
  return best;
 }
}
}
