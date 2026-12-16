using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
namespace Longeron {
class Settings {
 public bool Square=true,Replace=true,Split=true,Mating=true,Prt=false,Fem=false;
 public int Position=0,Reference=0,Stage=5;
 public double StepLimit=5,Size=10,Aspect=5,Skew=45,Jac=.5,Warp=10,VolTol=2,AreaTol=5,SectionTol=50,MinEdge=.1,ThickTol=5,ShellTol=10;
 public double Density=2700,K=167,Cp=896,Young=69000,Poisson=.33;
 public string Material="Aluminum_example",Runner="",Cleaner="",Input="demo90",Output="";
 public const int Chain=0, Preview=1, Only=2, Cleaned=3, Legacy=4, FemOnly=5, Batch=6;
 public int CleanupMode=Chain;
 public bool Catalog;
 public string[] Targets;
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
  s.Targets=null;s.Catalog=false;
  s.assemblyDir=ReferenceDir;s.ComponentDir=componentDir;
  s.Input=input;s.Output=output;s.Prt=false;s.Fem=false;s.Stage=CleanupMode==FemOnly?5:4;
  return s;
 }
 public void Validate(){
  G.Require(CleanupMode>=Chain&&CleanupMode<=Batch,"실행 모드 오류");
  G.Require(!Catalog||CleanupMode==Preview,"부품 목록은 미리보기 단계에서만 읽을 수 있습니다.");
  if(Targets!=null){
   G.Require(Cad&&CleanupMode==Chain&&Targets.Length>0,"이상화할 부품을 선택하세요.");
   foreach(string file in Targets){
    G.Require(!String.IsNullOrWhiteSpace(file)&&Path.IsPathRooted(file)&&File.Exists(file),"선택한 원본 파일을 찾을 수 없습니다. "+file);
    bool native=file.EndsWith(".prt",StringComparison.OrdinalIgnoreCase);
    bool standalone=Targets.Length==1&&String.Equals(Path.GetFullPath(file),Path.GetFullPath(Input),StringComparison.OrdinalIgnoreCase);
    G.Require(!file.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase)&&(standalone||native&&Input.EndsWith(".prt",StringComparison.OrdinalIgnoreCase)),
              "이상화할 원본 부품을 확인하세요. "+file);
   }
  }
  G.Require(Cad||CleanupMode==Chain,"3.7 정리와 NX 저널에는 PRT나 STEP 입력이 필요합니다.");
  if(Cad&&!Python)G.Require(Input.EndsWith(".prt",StringComparison.OrdinalIgnoreCase),"STEP은 내장 3.7을 사용하세요.");
  if(CleanupMode==FemOnly)G.Require(Input.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase),"FEM 생성에는 이상화한 *_i.prt를 선택하세요.");
  if(AssemblyRun)G.Require(!Input.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase),"이미 이상화된 PRT입니다. FEM 생성을 선택하세요.");
  if(Python){
   G.Require(new[]{Hole,Blend,Engraving}.All(v=>v>=0&&!double.IsInfinity(v))&&Hole+Blend+Engraving>0,"홀·블렌드·음각 상한 중 하나 이상을 양수로 지정하세요.");
  }
  if(CleanupMode==Legacy)G.Require(System.IO.File.Exists(Cleaner)&&Cleaner.EndsWith(".vb",StringComparison.OrdinalIgnoreCase),"기존 VB 저널을 선택하세요.");
  if(StopAfterCleanup){G.Require(!Prt&&!Fem,"3.7만 실행할 때 단계별 PRT 및 FEM 옵션을 끄세요.");return;}
  G.Require(Size>0&&StepLimit>=0&&!double.IsInfinity(StepLimit)&&Aspect>=1&&Skew>=0&&Skew<90&&Warp>=0&&Warp<=180&&Jac>=0&&Jac<=1&&MinEdge>0&&VolTol>=0&&AreaTol>=0&&SectionTol>=0&&ThickTol>=0&&ShellTol>=0,"설정값 범위 오류");
  G.Require(Reference>=0&&Reference<=2&&Position>=0&&Position<=3&&Stage>=0&&Stage<=5,"단계 및 기준 설정 오류");
  if(AssemblyRun&&CleanupMode==Chain)return;
  G.Require(Density>0&&K>0&&Cp>0&&Young>0&&Poisson> -1&&Poisson<.5,"재질 물성 범위 오류");
  G.Require(Material.Length>0&&Material.All(c=>char.IsLetterOrDigit(c)||c=='_'||c=='-'||c==' '||c=='.'),"재질 이름은 문자, 숫자, 공백, 마침표, _ 또는 -만 사용하세요.");
 }
}
class Audit {
 public Action<string> Log;public List<string> Events=new List<string>{"operation,flange,start_mm,end_mm,station_mm,t_left_mm,t_right_mm,delta_mm3,status"};
 public List<Tuple<int,double,double,string>> KeptSteps=new List<Tuple<int,double,double,string>>();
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
 public List<double> Stations(Settings cfg,Audit audit){
  return SplitPlan.Structural(this,cfg,audit,out stationReasons);
 }
}
}
