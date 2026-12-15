using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
namespace Longeron {
class Settings {
 public bool Square=true,Replace=true,Split=true,Mating=true,Prt=false,Fem=false;
 public int Position=0,Reference=0,Stage=5;
 public double StepLimit=0,Size=10,Aspect=5,Skew=45,Jac=.5,Warp=10,VolTol=2,AreaTol=5,SectionTol=50,MinEdge=.1,ThickTol=5,ShellTol=10;
 public double Density=2700,K=167,Cp=896,Young=69000,Poisson=.33;
 public string Material="Aluminum_example",Runner="",Cleaner="",Input="demo90",Output="";
 public const int Chain=0, Preview=1, Only=2, Cleaned=3, Legacy=4, FemOnly=5, Batch=6;
 public int CleanupMode=Chain;
 public bool Promote=true;
 public double Hole=25,Blend=25,Engraving=.6;
 public string Exclude="insert, 인서트, hscs, m3, m4, m5, m6, m7, m8, m9, m10, m11, m12, washer";
 // Keep the selected CAD folder even when a child job reads a generated work/source.poly.
 string assemblyDir;
 public string ReferenceDir{get{return assemblyDir??(Cad?Path.GetDirectoryName(Path.GetFullPath(Input)):"");}}
 public string ComponentDir{get;private set;}
 internal bool Cad{get{return new[]{".prt",".stp",".step"}.Contains(System.IO.Path.GetExtension(Input).ToLowerInvariant());}}
 internal bool Python{get{return Cad&&(CleanupMode<=Only||CleanupMode==Batch);}}
 internal bool StopAfterCleanup{get{return CleanupMode==Preview||CleanupMode==Only;}}
 internal bool AssemblyRun{get{return Cad&&(CleanupMode==Chain||CleanupMode==Batch);}}
 internal Settings Copy(){return (Settings)MemberwiseClone();}
 internal Settings ForFem(string input){
  var s=Copy();
  s.Input=input;s.CleanupMode=FemOnly;s.Stage=5;s.Prt=false;s.Fem=false;
  s.assemblyDir=null;s.ComponentDir=null;
  return s;
 }
 internal Settings ForPart(string input,string output,string componentDir){
  var s=Copy();
  s.assemblyDir=ReferenceDir;s.ComponentDir=componentDir;
  s.Input=input;s.Output=output;s.Prt=false;s.Fem=false;s.Stage=CleanupMode==FemOnly?5:4;
  return s;
 }
 public void Validate(){
  G.Require(CleanupMode>=Chain&&CleanupMode<=Batch,"실행 모드 오류");
  G.Require(Cad||CleanupMode==Chain,"3.7 정리와 NX 저널에는 PRT나 STEP 입력이 필요합니다.");
  if(Cad&&!Python)G.Require(Input.EndsWith(".prt",StringComparison.OrdinalIgnoreCase),"STEP은 내장 3.7을 사용하세요.");
  if(CleanupMode==FemOnly)G.Require(Input.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase),"FEM 생성에는 이상화한 *_i.prt를 선택하세요.");
  if(AssemblyRun)G.Require(!Input.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase),"이미 이상화된 PRT입니다. FEM 생성을 선택하세요.");
  if(Python){
   G.Require(new[]{Hole,Blend,Engraving}.All(v=>v>=0&&!double.IsInfinity(v))&&Hole+Blend+Engraving>0,"홀·블렌드·음각 상한 중 하나 이상을 양수로 지정하세요.");
  }
  if(CleanupMode==Legacy)G.Require(System.IO.File.Exists(Cleaner)&&Cleaner.EndsWith(".vb",StringComparison.OrdinalIgnoreCase),"기존 VB 저널을 선택하세요.");
  if(StopAfterCleanup){G.Require(!Prt&&!Fem,"3.7만 실행할 때 단계별 PRT 및 FEM 옵션을 끄세요.");return;}
  G.Require(Size>0&&StepLimit>=0&&Aspect>=1&&Skew>=0&&Skew<90&&Warp>=0&&Warp<=180&&Jac>=0&&Jac<=1&&MinEdge>0&&VolTol>=0&&AreaTol>=0&&SectionTol>=0&&ThickTol>=0&&ShellTol>=0,"설정값 범위 오류");
  G.Require(Reference>=0&&Reference<=2&&Position>=0&&Position<=3&&Stage>=0&&Stage<=5,"단계 및 기준 설정 오류");
  if(AssemblyRun&&CleanupMode==Chain)return;
  G.Require(Density>0&&K>0&&Cp>0&&Young>0&&Poisson> -1&&Poisson<.5,"재질 물성 범위 오류");
  G.Require(Material.Length>0&&Material.All(c=>char.IsLetterOrDigit(c)||c=='_'||c=='-'||c==' '||c=='.'),"재질 이름은 문자, 숫자, 공백, 마침표, _ 또는 -만 사용하세요.");
 }
}
class Audit {
 public Action<string> Log;public List<string> Events=new List<string>{"operation,flange,start_mm,end_mm,station_mm,t_left_mm,t_right_mm,delta_mm3,status"};
 public int Ramps,Merges,Review;public List<string> Warnings=new List<string>();
 public void Warn(string s){Warnings.Add(s);Log("검토  ·  "+s);}
 public void Add(string op,int i,Span p,double loc,double t,double u,double delta,string status){
  Events.Add(G.Csv(op,"F"+(i+1),p.A,p.B,loc,t,u,delta,status));
 }
}
partial class Model {
 // Treat adjacent facets of a compound bevel as one transition. Source faces
 // are present after detection; synthetic profiles use the same endpoint test.
 static bool Touches(Span a,Span b){
  return G.Eq(a.B,b.A)&&G.Eq(a.U,b.T)&&(a.Src==null||b.Src==null||a.Src.Adj(b.Src));
 }
 public Model Rectify(Settings cfg,Audit audit){
  var m=Copy();
  for(int i=0;i<2;i++){
   var w=m.W[i];var p=w.Profile;
   for(int j=0;j<p.Count;j++){
    if(p[j].Flat)continue;
    int end=j;
    while(end+1<p.Count&&!p[end+1].Flat&&Touches(p[end],p[end+1]))end++;
    var first=p[j];var last=p[end];var facets=p.GetRange(j,end-j+1);
    var a=j>0?p[j-1]:null;var b=end+1<p.Count?p[end+1]:null;
    bool pair=a!=null&&b!=null&&a.Flat&&b.Flat&&Touches(a,first)&&Touches(last,b)&&
              (a.Src==null||b.Src==null||a.Src.N.Dot(b.Src.N)>.99999);
    // Keep explicitly named contact boundaries at their measured stations.
    bool locked=facets.Any(s=>s.Protected)||(a!=null&&a.Locked)||(b!=null&&b.Locked);
    bool monotone=facets.All(s=>(s.U-s.T)*(last.U-first.T)>0);
    var bevel=new Span(first.A,last.B,first.T,last.U);
    if(!cfg.Square||locked||!pair||!monotone){
     bool pocket=cfg.Square&&cfg.Replace&&!locked&&pair&&G.Eq(first.T,last.U);
     string why=!cfg.Square?"disabled":locked?"protected":pocket?"closed bevel":"uncertain";
     audit.Add("ramp",i,bevel,0,first.T,last.U,0,why);
     if(cfg.Square&&!locked&&!pocket)audit.Warn("F"+(i+1)+" 경사 유지 @ "+G.F(first.A)+" mm");
     j=end;continue;
    }
    double orig=facets.Sum(s=>w.Integrate(s.A,s.B,s.H)),x=(first.A+last.B)*.5;
    Func<double,double> calc=k=>w.Integrate(first.A,k,q=>first.T)+w.Integrate(k,last.B,q=>last.U);
    if(cfg.Position==0){
     double lo=first.A,hi=last.B;
     for(int k=0;k<48;k++){double mid=(lo+hi)*.5;if((calc(mid)-orig)*(first.T-last.U)<0)lo=mid;else hi=mid;}
     x=(lo+hi)*.5;
    }else if(cfg.Position==2)x=first.A;else if(cfg.Position==3)x=last.B;
    audit.Ramps++;audit.Add("rectify",i,bevel,x,first.T,last.U,calc(x)-orig,"90 deg");
    audit.Log("F"+(i+1)+"  경사 "+facets.Count+"면 → 90°   x = "+x.ToString("0.###")+" mm");
    a.B=x;b.A=x;p.RemoveRange(j,facets.Count);j--;
   }
   w.Simplify();
  }
  return m;
 }
 static void Level(Wing w,int i,Span s,double h,Settings cfg,Audit audit){
  double diff=Math.Max(Math.Abs(s.T-h),Math.Abs(s.U-h));
  if(diff<G.E)return;
  if(cfg.StepLimit>0&&diff>cfg.StepLimit+G.E){
   audit.Review++;audit.Add("step",i,s,s.A,s.T,h,0,"user limit");
   audit.Warn("F"+(i+1)+" x="+G.F(s.A)+" mm • 지정한 단차 한계 초과");return;
  }
  double delta=w.Integrate(s.A,s.B,x=>h)-w.Integrate(s.A,s.B,s.H);
  audit.Add("replace",i,s,s.A,s.T,h,delta,delta>0?"fill":"trim");audit.Merges++;
  audit.Log("F"+(i+1)+" x="+G.F(s.A)+" ~ "+G.F(s.B)+" mm  단차 제거 → "+G.F(h)+" mm   ΔV = "+delta.ToString("0.###")+" mm³");
  s.T=s.U=h;s.Tag="MERGED";
 }
 public Model Merge(Settings cfg,Audit audit){
  var m=Copy();
  for(int i=0;i<2;i++){
   Wing w=m.W[i];var p=w.Profile;
   // A V-notch or pointed pad has no intermediate flat. Only remove a
   // continuous return to the same plane, not a free taper at an end.
   if(cfg.Replace&&cfg.Square)for(int j=1;j+1<p.Count;j++){
    if(p[j].Flat||!p[j-1].Flat)continue;
    int first=j;while(j+1<p.Count&&!p[j+1].Flat)j++;
    if(j+1==p.Count)break;
    var section=p.GetRange(first-1,j-first+3);
    if(section.Any(s=>s.Protected)||!G.Eq(section.First().U,section.Last().T))continue;
    if(!section.Zip(section.Skip(1),Touches).All(v=>v))continue;
    if(cfg.StepLimit>0&&section.Any(s=>Math.Abs(s.T-section[0].U)>cfg.StepLimit+G.E))continue;
    for(int k=first;k<=j;k++)Level(w,i,p[k],section[0].U,cfg,audit);
   }
   w.Simplify();
   for(int j=0;j<p.Count;j++){
    if(!p[j].Flat)continue;
    if(p[j].Protected||!cfg.Replace){
     audit.Add("step",i,p[j],p[j].A,p[j].T,p[j].U,0,p[j].Protected?"protected":"disabled");continue;
    }
    int first=j;
    while(j+1<p.Count&&p[j+1].Flat&&!p[j+1].Protected)j++;
    if(first==j)continue;
    var run=p.GetRange(first,j-first+1);
    double h=run.Max(s=>s.T),baseT=run[0].T;
    // Fill to the outer plane. For a local raised pad between matching,
    // longer flanks, trim the pad instead of thickening the entire rail.
    if(G.Eq(run.Last().T,baseT)&&run.Where(s=>G.Eq(s.T,baseT)).Sum(s=>s.B-s.A)>(run.Last().B-run[0].A)*.5)
     h=baseT;
    foreach(var s in run)Level(w,i,s,h,cfg,audit);
   }
   w.Simplify();
  }
  return m;
 }
 public List<double> Stations(Settings cfg,Audit audit){
  var xs=G.Dist(W.SelectMany(w=>w.Widths.Concat(w.Profile)).Select(s=>s.A).Concat(Ribs.Select(r=>r.X)).Concat(new[]{0.0,L}));
  for(int j=1;j<xs.Count;j++)if(xs[j]-xs[j-1]<cfg.MinEdge)audit.Warn("짧은 필수 경계 x="+G.F(xs[j-1])+" ~ "+G.F(xs[j])+" mm • 두께/접합 위치 유지");
  audit.Log("공통 단면 "+xs.Count+"개   /   "+(cfg.Split?"솔리드 분할":"솔리드 유지, 셸에 필수 경계 적용"));return xs;
 }
}
}
