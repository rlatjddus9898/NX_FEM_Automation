using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
namespace Longeron {
class Settings {
 public double EndGauge,MiddleGauge;
 public bool FlangeReplace=true,AllParallel=false;
 public string FlangeInfo{get{return FlangeReplace?"플랜지 안팎 및 수직 보강판 양면 일괄 교체 · "+(AllParallel?"높이 제한 없음":"10 mm 이하"):"꺼짐";}}
 public bool Dummy=false;
 public bool Balance=false,KeepRibs=true,RelaxRibs=true,Rough=true,Separate=true;
 public bool Square=true,Replace=true,Split=true,Mating=true,Prt=false,Fem=false;
 public int Position=0,Reference=0,Stage=5;
 // 0 = pinned NX 3.7, 1 = connected walls, 2 = remove face-count and automatic height limits.
 public int StepPolicy=2;
 public bool KeepWalls=true;
 public bool CurvedOuter=false;
 internal double AutoStepHeight{get{return StepPolicy==0?5:StepPolicy==1?10:0;}}
 internal string StepMode{get{return new[]{"strict","relaxed","unlimited"}[StepPolicy];}}
 public double StepLimit=0,Size=10,Aspect=5,Skew=45,Jac=.5,Warp=10,VolTol=2,AreaTol=5,SectionTol=50,MinEdge=.1,ThickTol=5,ShellTol=10;
 public double Density=2700,K=167,Cp=896,Young=69000,Poisson=.33;
 public string Material="Aluminum_example",Runner="",Cleaner="",Input="demo90",Output="";
 public const int Chain=0, Preview=1, Only=2, Cleaned=3, Legacy=4, FemOnly=5, Batch=6;
 public int CleanupMode=Chain;
 public bool Catalog,SolidOnly,RectifiedOnly,Flatten=true;
 public string[] Targets;
 public bool Promote=true;
 public double Hole=25,Blend=25,Engraving=.6;
 public string Exclude="insert, 인서트, hscs, m3, m4, m5, m6, m7, m8, m9, m10, m11, m12, washer";
 // Keep the selected CAD folder even when a child job reads a generated work/source.poly.
 string assemblyDir;
 public string ReferenceDir{get{return assemblyDir??(Cad?Path.GetDirectoryName(Path.GetFullPath(Input)):"");}}
 public string ComponentDir{get;private set;}
 internal bool Cad{get{return new[]{".prt",".stp",".step"}.Contains(System.IO.Path.GetExtension(Input).ToLowerInvariant());}}
 internal bool Python{get{return !Dummy&&Cad&&(CleanupMode<=Only||CleanupMode==Batch);}}
 internal bool StopAfterCleanup{get{return CleanupMode==Preview||CleanupMode==Only;}}
 internal bool AssemblyRun{get{return !Dummy&&Cad&&(CleanupMode==Chain||CleanupMode==Batch);}}
 // The NX journal treats zero as OFF. The downstream solid reconstruction
 // instead uses zero as unlimited; keep those two conventions separate.
 internal double NxStepMm{get{
  if(!Python||Catalog||RectifiedOnly||!Replace||!Flatten)return 0;
  // NX 3.7 requires a finite positive number. The adapter distinguishes
  // unbounded detection from an explicit cap using the job policy flag.
  return StepLimit>0?StepLimit:AutoStepHeight>0?AutoStepHeight:1e300;
 }}
 internal bool NxUnbounded{get{return StepPolicy==2&&StepLimit==0&&NxStepMm>0;}}
 internal string NxStepText{get{
  if(NxStepMm==0)return "꺼짐";
  return "켜짐 · "+new[]{"기존","완화","제한 해제"}[StepPolicy]+" · "+
   (NxUnbounded?"높이 제한 없음":G.F(NxStepMm)+" mm 이하")+
   (StepPolicy==0?"":" · 라이저 병합"+(CurvedOuter?" · 바깥면 곡면 허용":""));
 }}
 internal string MergeText{
  get{
   if(!Replace||RectifiedOnly||!Flatten&&StepLimit==0)return "사용 안 함";
   return (Flatten?(KeepWalls?"기준면 Replace · 축 방향 직각벽 유지":"경사부 포함 전체 채움"):"경량화 유지")+" · "+(StepLimit==0?"높이 제한 없음":G.F(StepLimit)+" mm 이내");
  }
 }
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
  s.Input=input;s.Output=output;s.Prt=false;s.Fem=false;s.Stage=CleanupMode==FemOnly?5:RectifiedOnly?1:SolidOnly?3:4;
  return s;
 }
 public void Cleanup37(){
  Dummy=Replace=Square=Split=Flatten=Mating=CurvedOuter=Fem=Prt=RectifiedOnly=SolidOnly=false;
  StepPolicy=0;StepLimit=0;
 }
 public void Validate(){
  if(Dummy){
   G.Require(EndGauge>=0&&EndGauge<=1000&&MiddleGauge>=0&&MiddleGauge<=1000,"판 두께 범위 0~1000 mm · 0은 자동");
   G.Require(Cad||Input.EndsWith(".stl",StringComparison.OrdinalIgnoreCase),"더미 입력에는 PRT, STEP 또는 mm 단위 STL이 필요합니다.");
   G.Require(CleanupMode==Chain&&!Catalog&&!SolidOnly&&!Fem,"더미는 단독 실행하세요. 전처리, 단계별 솔리드 및 FEM 생성과 함께 실행할 수 없습니다.");
   G.Require(!Prt||Cad,"STL 입력은 STEP 더미만 저장합니다.");
  }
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
  if(Dummy)return;
  G.Require(StepPolicy>=0&&StepPolicy<=2,"단차 감지는 strict, relaxed, unlimited 중 하나를 지정하세요.");
  G.Require(StepPolicy!=0||!CurvedOuter,"바깥면 곡면 허용은 완화 또는 제한 해제에서 사용할 수 있습니다.");
  G.Require(StepLimit>=0&&!double.IsInfinity(StepLimit),"단차 상한은 0 이상의 유한한 값이어야 합니다.");
  G.Require(CleanupMode>=Chain&&CleanupMode<=Batch,"실행 모드 오류");
  G.Require(!SolidOnly||(Cad&&CleanupMode==Chain&&Square&&!Prt&&!Fem&&(RectifiedOnly||Split)),"솔리드 전용은 원본 PRT 또는 STEP에서 실행하며 분할을 켜야 합니다.");
  G.Require(!Catalog||CleanupMode==Preview,"부품 목록은 미리보기 단계에서만 읽을 수 있습니다.");
  G.Require(Cad||CleanupMode==Chain,"3.7 정리와 NX 저널에는 PRT나 STEP 입력이 필요합니다.");
  if(Cad&&!Python)G.Require(Input.EndsWith(".prt",StringComparison.OrdinalIgnoreCase),"STEP은 내장 3.7을 사용하세요.");
  if(CleanupMode==FemOnly)G.Require(Input.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase),"FEM 생성에는 이상화한 *_i.prt를 선택하세요.");
  if(AssemblyRun)G.Require(!Input.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase),"이미 이상화된 PRT입니다. 원본을 선택하세요.");
  if(Python){
   G.Require(new[]{Hole,Blend,Engraving}.All(v=>v>=0&&!double.IsInfinity(v))&&(Hole+Blend+Engraving+NxStepMm>0||!Catalog&&CleanupMode!=Preview),"정리 수치와 미리보기 설정을 확인하세요.");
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
sealed class RectifiedTransition {
 public int Wing;
 public double Start,End,X,Left,Right,Before,After;
}
class Audit {
 public Action<string> Log;public List<string> Events=new List<string>{"operation,flange,start_mm,end_mm,station_mm,t_left_mm,t_right_mm,delta_mm3,status"};
 public readonly List<RectifiedTransition> Transitions=new List<RectifiedTransition>();
 public List<Tuple<int,double,double,string>> KeptSteps=new List<Tuple<int,double,double,string>>();
 public double AddedVolume;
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
 // A land can consist of several coplanar CAD faces (e.g. at a width
 // change). Retain the complete connected land, including unlabelled faces.
 static void MarkLand(List<Span> profile,int index,int direction,bool floor){
  while(true){
   Span s=profile[index];
   s.RectifiedLand=true;s.RectifiedFloor|=floor;
   int next=index+direction;
   if(next<0||next>=profile.Count||!profile[next].Flat||!G.Eq(profile[next].T,s.T))return;
   if(direction<0?!Touches(profile[next],s):!Touches(s,profile[next]))return;
   index=next;
  }
 }
 static RectifiedTransition LocateWall(Wing wing,int i,List<Span> facets,double left,double right,int position){
  var t=new RectifiedTransition{Wing=i,Start=facets[0].A,End=facets.Last().B,Left=left,Right=right,
   Before=facets.Sum(s=>wing.Integrate(s.A,s.B,s.H))};
  Func<double,double> volume=x=>wing.Integrate(t.Start,x,q=>left)+wing.Integrate(x,t.End,q=>right);
  double lo=t.Start,hi=t.End;
  t.X=(lo+hi)*.5;
  // A straight ramp with constant effective width balances at its midpoint.
  // For mitered ends, varying widths and compound ramps, solve locally so
  // opposite signed errors on different ramps can never cancel one another.
  if(position==0){
   for(int k=0;k<60;k++){
    double residual=volume(t.X)-t.Before;
    if(Math.Abs(residual)<=Math.Max(1e-10,t.Before*1e-13))break;
    if(residual*(left-right)<0)lo=t.X;else hi=t.X;
    t.X=(lo+hi)*.5;
   }
  }else if(position==2)t.X=lo;else if(position==3)t.X=hi;
  t.After=volume(t.X);
  if(position==0)G.Require(t.X>t.Start&&t.X<t.End&&
    Math.Abs(t.After-t.Before)<=Math.Max(1e-6,t.Before*1e-9),
    "F"+(i+1)+" 경사 직각화 체적 불일치 @ "+G.F(t.Start)+" ~ "+G.F(t.End)+" mm");
  return t;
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
    // LIGHT/POCKET is a relief label. Filling is decided in Merge. Explicit contact and
    // structural locks still take precedence on the ramp and both lands.
    bool locked=facets.Any(s=>s.Locked)||(a!=null&&a.Locked)||(b!=null&&b.Locked);
    bool monotone=facets.All(s=>(s.U-s.T)*(last.U-first.T)>0);
    var bevel=new Span(first.A,last.B,first.T,last.U);
    if(!cfg.Square||locked||!pair||!monotone){
     bool pocket=cfg.Square&&cfg.Replace&&!locked&&pair&&G.Eq(first.T,last.U);
     string why=!cfg.Square?"disabled":locked?"protected":pocket?"closed bevel":"uncertain";
     audit.Add("ramp",i,bevel,0,first.T,last.U,0,why);
     if(cfg.Square&&!locked&&!pocket){
      string at="F"+(i+1)+" x="+G.F(first.A)+" mm";
      if(cfg.Flatten&&cfg.Replace)audit.Log(at+" · 직각화 생략, 평탄화 단계에서 후속 판정");
      else audit.Warn(at+" · 경사 유지");
     }
     j=end;continue;
    }
    var wall=LocateWall(w,i,facets,a.U,b.T,cfg.Position);
    MarkLand(p,j-1,-1,wall.Left<wall.Right);
    MarkLand(p,end+1,1,wall.Right<wall.Left);
    a.EndWall=b.StartWall=true;
    a.B=wall.X;b.A=wall.X;p.RemoveRange(j,facets.Count);j--;
    audit.Transitions.Add(wall);audit.Ramps++;
    audit.Add("rectify",i,bevel,wall.X,wall.Left,wall.Right,wall.After-wall.Before,"90 deg");
    audit.Log("F"+(i+1)+"  경사 "+facets.Count+"면 → 90°   x = "+wall.X.ToString("0.###")+" mm");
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
