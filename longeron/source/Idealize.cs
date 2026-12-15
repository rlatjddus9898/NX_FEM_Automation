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
 public const int Chain=0, Preview=1, Only=2, Cleaned=3, Legacy=4;
 public int CleanupMode=Chain;
 public bool Promote=true;
 public double Hole=25,Blend=25,Engraving=.6;
 public string Exclude="insert, 인서트, hscs, m3, m4, m5, m6, m7, m8, m9, m10, m11, m12, washer";
 // Keep the selected CAD folder even when a child job reads a generated work/source.poly.
 string assemblyDir;
 public string ReferenceDir{get{return assemblyDir??(Cad?Path.GetDirectoryName(Path.GetFullPath(Input)):"");}}
 public string ComponentDir{get;private set;}
 internal bool Cad{get{return new[]{".prt",".stp",".step"}.Contains(System.IO.Path.GetExtension(Input).ToLowerInvariant());}}
 internal bool Python{get{return Cad&&CleanupMode<=Only;}}
 internal bool StopAfterCleanup{get{return CleanupMode==Preview||CleanupMode==Only;}}
 internal bool AssemblyRun{get{return CleanupMode==Chain&&Input.EndsWith(".prt",StringComparison.OrdinalIgnoreCase);}}
 internal Settings ForPart(string input,string output,string componentDir){
  var s=(Settings)MemberwiseClone();
  s.assemblyDir=ReferenceDir;s.ComponentDir=componentDir;
  s.Input=input;s.Output=output;s.Prt=false;s.Fem=false;s.Stage=5;
  return s;
 }
 public void Validate(){
  G.Require(CleanupMode>=Chain&&CleanupMode<=Legacy,"형상 정리 모드 오류");
  G.Require(Cad||CleanupMode==Chain,"3.7 정리와 NX 저널에는 PRT나 STEP 입력이 필요합니다.");
  if(Cad&&!Python)G.Require(Input.EndsWith(".prt",StringComparison.OrdinalIgnoreCase),"STEP은 내장 3.7을 사용하세요.");
  if(Python){
   G.Require(new[]{Hole,Blend,Engraving}.All(v=>v>=0&&!double.IsInfinity(v))&&Hole+Blend+Engraving>0,"홀·블렌드·음각 상한 중 하나 이상을 양수로 지정하세요.");
  }
  if(CleanupMode==Legacy)G.Require(System.IO.File.Exists(Cleaner)&&Cleaner.EndsWith(".vb",StringComparison.OrdinalIgnoreCase),"기존 VB 저널을 선택하세요.");
  if(StopAfterCleanup){G.Require(!Prt&&!Fem,"3.7만 실행할 때 단계별 PRT 및 FEM 옵션을 끄세요.");return;}
  G.Require(Size>0&&StepLimit>=0&&Aspect>=1&&Skew>=0&&Skew<90&&Warp>=0&&Warp<=180&&Jac>=0&&Jac<=1&&MinEdge>0&&VolTol>=0&&AreaTol>=0&&SectionTol>=0&&ThickTol>=0&&ShellTol>=0,"설정값 범위 오류");
  G.Require(Density>0&&K>0&&Cp>0&&Young>0&&Poisson> -1&&Poisson<.5,"재질 물성 범위 오류");
  G.Require(Reference>=0&&Reference<=2&&Position>=0&&Position<=3&&Stage>=0&&Stage<=5,"단계 및 기준 설정 오류");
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
 public Model Rectify(Settings cfg,Audit audit){
  Model m=Copy();
  // An axial bevel down to a plateau is a pocket boundary even when the face has no name.
  foreach(Wing wing in m.W)for(int j=0;j<wing.Profile.Count;j++){
   var a=wing.Profile[j];if(!a.Flat)continue;
   var left=j>0?wing.Profile[j-1]:null;var right=j+1<wing.Profile.Count?wing.Profile[j+1]:null;
   if((left!=null&&!left.Flat&&G.Eq(left.U,a.T)&&left.T>a.T)||(right!=null&&!right.Flat&&G.Eq(right.T,a.T)&&right.U>a.T))
     if(!a.Protected)a.Tag="LIGHT_"+a.Tag;
  }
  for(int i=0;i<2;i++){
   var w=m.W[i];var pp=w.Profile;
   for(int j=0;j<pp.Count;j++){
    Span p=pp[j];if(p.Flat)continue;
    var a=j==0?null:pp[j-1];var b=j+1==pp.Count?null:pp[j+1];
    bool pair=a!=null&&b!=null&&a.Flat&&b.Flat&&G.Eq(p.T,a.U)&&G.Eq(p.U,b.T)&&p.Src.Adj(a.Src)&&p.Src.Adj(b.Src)&&a.Src.N.Dot(b.Src.N)>.99999;
    if(!pair||p.Protected||!cfg.Square){
     string why=!cfg.Square?"disabled":p.Protected?"protected":"uncertain";
     audit.Add("ramp",i,p,0,p.T,p.U,0,why);
     if(cfg.Square)audit.Warn("F"+(i+1)+" 경사 유지 @ "+G.F(p.A)+" • "+why);continue;
    }
    double orig=w.Integrate(p.A,p.B,p.H),x=(p.A+p.B)*.5;
    Func<double,double> calc=k=>w.Integrate(p.A,k,q=>p.T)+w.Integrate(k,p.B,q=>p.U);
    if(cfg.Position==0){
     double lo=p.A,hi=p.B;
     for(int k=0;k<48;k++){double mid=(lo+hi)*.5;if((calc(mid)-orig)*(p.T-p.U)<0)lo=mid;else hi=mid;}
     x=(lo+hi)*.5;
    }else if(cfg.Position==2)x=p.A;else if(cfg.Position==3)x=p.B;
    audit.Ramps++;audit.Add("rectify",i,p,x,p.T,p.U,calc(x)-orig,"90 deg");
    audit.Log("F"+(i+1)+"  "+(180-Math.Atan2(Math.Abs(p.T-p.U),p.B-p.A)*180/Math.PI).ToString("0.##")+"° → 90°   x = "+x.ToString("0.###")+" mm");
    a.B=x;b.A=x;pp.RemoveAt(j--);
   }
  }
  return m;
 }
 public Model Merge(Settings cfg,Audit audit){
  var m=Copy();
  for(int i=0;i<2;i++){
   Wing w=m.W[i];var p=w.Profile;
   for(int j=0;j<p.Count;j++){
    Span a=p[j];if(!a.Flat)continue;
    var near=new List<Span>();if(j>0)near.Add(p[j-1]);if(j+1<p.Count)near.Add(p[j+1]);
    if(!near.Any(b=>b.Flat&&b.T>a.T+G.E))continue;
    double high=near.Where(b=>b.Flat).Max(b=>b.T);
    string cause=a.Protected?"protected":!a.Assembly?"unclassified":!cfg.Replace?"disabled":"candidate";
    if(cause=="candidate")continue;
    audit.Add("step",i,a,a.A,a.T,high,0,cause);
    if(cause=="unclassified"&&cfg.Replace&&high-a.T<=cfg.StepLimit+G.E){
     audit.Review++;audit.Warn("F"+(i+1)+" x="+a.A.ToString("0.##")+"~"+a.B.ToString("0.##")+" mm • 조립/경량화 판별 불확실, 유지");
    }
   }
   if(cfg.Replace)for(int j=0;j<p.Count;j++){
    if(!p[j].Assembly||p[j].Protected||!p[j].Flat)continue;
    int first=j;while(j+1<p.Count&&p[j+1].Assembly&&!p[j+1].Protected&&p[j+1].Flat)j++;
    var region=p.GetRange(first,j-first+1);var sides=new List<Span>();
    if(first>0)sides.Add(p[first-1]);if(j+1<p.Count)sides.Add(p[j+1]);
    double h=sides.Concat(region).Max(s=>s.T);
    bool safe=sides.Count>0&&sides.All(s=>s.Flat&&!s.Protected&&G.Eq(s.T,h))&&h-region.Min(t=>t.T)<=cfg.StepLimit+G.E&&
      !Ribs.Any(r=>r.X+r.T*.5>region.First().A&&r.X-r.T*.5<region.Last().B);
    if(!safe){audit.Warn("F"+(i+1)+" 조립단차 유지 • 단차 한계, 인접면 또는 보강재 확인");foreach(var t in region)audit.Add("step",i,t,t.A,t.T,h,0,"protected/limit");continue;}
    foreach(var s in region){if(G.Eq(s.T,h))continue;
     double delta=w.Integrate(s.A,s.B,x=>h)-w.Integrate(s.A,s.B,s.H);
     audit.Add("replace",i,s,s.A,s.T,h,delta,"outer plane");audit.Merges++;
     audit.Log("F"+(i+1)+" 조립면 "+G.F(s.T)+" → "+G.F(h)+" mm   ΔV = "+delta.ToString("0.###")+" mm³");s.T=s.U=h;s.Tag="MERGED";
    }
   }
   for(int j=p.Count-1;j>0;j--){
    Span a=p[j-1],b=p[j];
    if(a.Flat&&b.Flat&&G.Eq(a.T,b.T)&&!a.Protected&&!b.Protected){a.B=b.B;p.RemoveAt(j);}
   }
  }return m;
 }
 public List<double> Stations(Settings cfg,Audit audit){
  var xs=G.Dist(W.SelectMany(w=>w.Widths.Concat(w.Profile)).Select(s=>s.A).Concat(Ribs.Select(r=>r.X)).Concat(new[]{0.0,L}));
  for(int j=1;j<xs.Count;j++)if(xs[j]-xs[j-1]<cfg.MinEdge)audit.Warn("짧은 필수 경계 x="+G.F(xs[j-1])+" ~ "+G.F(xs[j])+" mm • 두께/접합 위치 유지");
  audit.Log("공통 단면 "+xs.Count+"개   /   "+(cfg.Split?"솔리드 분할":"솔리드 유지, 셸에 필수 경계 적용"));return xs;
 }
}
}
