using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Collections.Generic;
using System.Net;
namespace Longeron {
static class Deck {
 static string Real(double n){
  if(Math.Abs(n)<1e-14)return "0.";
  for(int digits=13;digits>=6;digits--){
   string s=n.ToString("G"+digits,G.CI);
   if(!s.Contains("E")&&!s.Contains("."))s+=".";
   if(s.Length<=16)return s;
  }throw new InvalidDataException("BDF 숫자 범위 초과");
 }
 static void Card(StreamWriter w,string label,params object[] fields){
  for(int j=0;j<fields.Length;j+=4){
   var line=(j==0?label+"*":"*").PadRight(8);
   for(int i=j;i<Math.Min(fields.Length,j+4);i++){
    object a=fields[i];line+=(a==null?"":a is double?Real((double)a):a.ToString()).PadLeft(16);
   }
   w.WriteLine(line.TrimEnd());
  }
  if((fields.Length+3)/4%2!=0)w.WriteLine("*");
 }
 public static void Save(string dir,Mesh m,Settings s){
  string file=m.Good?"06_longeron.bdf":"06_REVIEW_ONLY.bdf";
  using(var w=new StreamWriter(Path.Combine(dir,file),false,Encoding.ASCII))
  using(var nx=new StreamWriter(Path.Combine(dir,"nx_mesh.txt"),false,G.Utf))
  using(var qc=new StreamWriter(Path.Combine(dir,"quality.csv"),false,G.Utf)){
   w.WriteLine("$ LONGERON | SI: m, kg, s, K, N, W | bulk data model only");
   w.WriteLine("$ MAT1 + MAT4 | PSHELL | shared CQUAD4 connectivity, no boundary conditions");
   if(!m.Good)w.WriteLine("$ REJECTED - DO NOT USE FOR ANALYSIS");
   w.WriteLine("CEND");w.WriteLine("BEGIN BULK");
   Card(w,"MAT1",1,s.Young*1e6,null,s.Poisson,s.Density);
   Card(w,"MAT4",1,s.K,s.Cp,s.Density);
   foreach(var kv in m.Properties)Card(w,"PSHELL",kv.Value,1,kv.Key*.001,1);
   nx.WriteLine("M|"+s.Material+"|"+s.Density+"|"+s.K+"|"+s.Cp+"|"+s.Young+"|"+s.Poisson);
   for(int i=0;i<m.Nodes.Count;i++){
    V p=m.Nodes[i];Card(w,"GRID",i+1,null,p.X*.001,p.Y*.001,p.Z*.001);
    nx.WriteLine("N|"+(i+1)+"|"+G.F(p.X)+"|"+G.F(p.Y)+"|"+G.F(p.Z));
   }
   qc.WriteLine("EID,region,patch_x_mm,PID,t_mm,offset_mm,min_edge_mm,aspect,skew_deg,min_scaled_jacobian,warp_deg,area_mm2,result");
   var groups=new Dictionary<string,int>();
   foreach(var q in m.Q){
    Card(w,"CQUAD4",q.Id,q.Pid,q.N[0],q.N[1],q.N[2],q.N[3],0.0,q.Offset*.001);
    string key=q.Pid+"_"+G.F(q.Offset);if(!groups.ContainsKey(key))groups[key]=groups.Count+1;
    nx.WriteLine("Q|"+q.Id+"|"+groups[key]+"|"+G.F(q.T)+"|"+G.F(q.Offset)+"|"+string.Join("|",q.N)+"|"+q.PatchId);
    qc.WriteLine(G.Csv(q.Id,q.Region,q.X,q.Pid,q.T,q.Offset,q.Min,q.Aspect,q.Skew,q.Jac,q.Warp,q.Area,q.Good?"PASS":"FAIL"));
   }
   w.WriteLine("ENDDATA");
  }
  File.WriteAllLines(Path.Combine(dir,"mating.txt"),m.Mates,G.Utf);
  File.WriteAllLines(Path.Combine(dir,"interfaces.csv"),m.Pairs,G.Utf);
 }
}
class CheckReport {
 public double MaxA,AvgA,MaxT,Outer0,Outer1,Contact0,Contact1,ShellVol;
 public bool Ok;
 public List<string> Sections=new List<string>{"station_start_mm,end_mm,x_mm,F1_original_mm,F1_final_mm,F2_original_mm,F2_final_mm,axial_original_mm2,axial_final_mm2,delta_percent"};
 static double Skin(Model m,bool contacts){
  double total=0;
  for(int i=0;i<2;i++)foreach(var q in m.W[i].Profile){
   var w=m.W[i];var neighbor=m.W[1-i];
   string n=(q.Tag??"").ToUpperInvariant();
   if(contacts&&!(n.Contains("CONTACT")||n.Contains("THERM")||n.Contains("INTERFACE")||n.Contains("접촉")||n.Contains("방열")))continue;
   var xs=G.Dist(w.Widths.Concat(neighbor.Profile).Select(p=>p.A).Where(t=>t>q.A&&t<q.B).Concat(new[]{q.A,q.B}));
   for(int j=1;j<xs.Count;j++){
    double a=xs[j-1],b=xs[j],t=q.H(a),u=q.H(b);
    var other=neighbor.At((a+b)*.5);
    total+=Math.Sqrt((t-u)*(t-u)+(b-a)*(b-a))*(m.OuterWidth(i,a,t,other.H(a))+m.OuterWidth(i,b,u,other.H(b)))*.5;
   }
  }return total;
 }
 public CheckReport(Model m,Model end,Mesh mesh,Settings cfg){
  var xs=G.Dist(new[]{m,end}.SelectMany(x=>x.W).SelectMany(w=>w.Profile.Concat(w.Widths)).Select(p=>p.A).Concat(new[]{m.L}));
  for(int i=1;i<xs.Count;i++){
   double a=xs[i-1],b=xs[i],mid=(a+b)*.5;
   foreach(double x in new[]{a,mid,b}){
    var t=m.W.Select(w=>w.At(mid).H(x)).ToArray();var u=end.W.Select(w=>w.At(mid).H(x)).ToArray();
    double before=m.W[0].AreaAt(x,t[0])+m.W[1].AreaAt(x,t[1]),after=end.W[0].AreaAt(x,u[0])+end.W[1].AreaAt(x,u[1]);
    double d=G.Pct(before,after);
    MaxA=Math.Max(MaxA,Math.Abs(d));MaxT=Math.Max(MaxT,Math.Max(Math.Abs(t[0]-u[0]),Math.Abs(t[1]-u[1])));
    AvgA+=Math.Abs(after-before)*(b-a)*(x==mid?4:1)/6;
    Sections.Add(G.Csv(a,b,x,t[0],u[0],t[1],u[1],before,after,d));
   }
  }
  AvgA=AvgA*100/(m.Vol-m.Ribs.Sum(r=>r.Body.Vol));
  Outer0=Skin(m,false);Outer1=Skin(end,false);Contact0=Skin(m,true);Contact1=Skin(end,true);
  ShellVol=mesh==null?0:mesh.Q.Sum(q=>q.Area*q.T);
  Ok=Math.Abs(G.Pct(m.Vol,end.Vol))<=cfg.VolTol+G.E&&Math.Abs(G.Pct(Outer0,Outer1))<=cfg.AreaTol+G.E&&Math.Abs(G.Pct(Contact0,Contact1))<=cfg.AreaTol+G.E&&MaxA<=cfg.SectionTol+G.E&&MaxT<=cfg.ThickTol+G.E&&
   (mesh==null||Math.Abs(G.Pct(end.Vol,ShellVol))<=cfg.ShellTol+G.E);
 }
}
static class Report {
 static string Num(double d){return d.ToString("#,0.####",G.CI);}
 static string E(string s){return WebUtility.HtmlEncode(s);}
 public static void Save(Job j){
  var o=j.Start;var m=j.Final;var sq=j.Squared??o;var mesh=j.Mesh;var au=j.Audit;var check=j.Check;var cfg=j.Cfg;
  File.WriteAllLines(j.PathOf("changes.csv"),au.Events,G.Utf);File.WriteAllLines(j.PathOf("sections.csv"),check.Sections,G.Utf);
  using(var r=new StreamWriter(j.PathOf("report.html"),false,G.Utf)){
   r.WriteLine(@"<!doctype html><html lang='ko'><meta charset='utf-8'><meta name='viewport' content='width=device-width'><title>Longeron · 검증 보고서</title>
<style>body{font:15px/1.7 'Malgun Gothic',sans-serif;color:#183246;background:#edf2f5;margin:0}main{margin:auto;background:white;max-width:900px;padding:42px}b{color:#00776c}h1{margin:10px 0 0;font-size:28px}h2{font-size:19px;margin:26px 0 10px}header{border-bottom:2px solid #0f5368;padding-bottom:18px}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}td,th{padding:8px 12px;text-align:right;border-bottom:1px solid #dce5eb}td:first-child,th:first-child{text-align:left}th{background:#eef4f7}small{color:#49667a}aside{background:#fff3de;border-left:4px solid #d58720;padding:12px;margin-top:12px}section{display:flex;gap:14px}section div{flex:1;padding:12px;background:#eff7f6}strong{font-size:21px;display:block}a{color:#0b6f85} @media print{main{padding:0}tr{break-inside:avoid}}</style><main>");
   r.WriteLine("<header><b>LONGERON &nbsp; / &nbsp; "+E(j.Status)+"</b><h1>형상 및 QUAD 메시 검증</h1>"+E(Path.GetFileName(cfg.Input))+" &nbsp; · &nbsp; "+DateTime.Now.ToString("yyyy-MM-dd HH:mm")+" &nbsp; · &nbsp; "+Job.Stages[cfg.Stage]+"까지</header>");
   r.WriteLine("<p>축 벡터 ["+o.A+"] &nbsp; · &nbsp; 원점 ["+o.O+"]<br>길이 "+Num(m.L)+" mm &nbsp; · &nbsp; 단면 "+Num(m.Angle)+"° &nbsp; · &nbsp; 플랜지 2개 &nbsp; · &nbsp; 수직 보강재 "+m.Ribs.Count+"개</p>");
   r.WriteLine("<section><div>직각화<strong>"+au.Ramps+"곳</strong></div><div>단차 통합<strong>"+au.Merges+"곳</strong></div><div>전체 체적 변화<strong>"+Num(G.Pct(o.Vol,m.Vol))+"%</strong></div></section>");
   if(au.Transitions.Count>0){
    r.WriteLine("<h2>3D 솔리드 직각화</h2><p><a href='02_rectified.step'>직각화 솔리드 STEP</a> · <a href='rectification.csv'>구간별 체적 검사</a>"+
     (File.Exists(j.PathOf("reopened_solid.csv"))?" · <a href='reopened_solid.csv'>PRT 재개방 검사</a>":"")+"</p>");
    r.WriteLine("<table><tr><th>단면</th><th>원래 경사 구간 (mm)</th><th>수직면 (mm)</th><th>두께 (mm)</th><th>기존 체적 (mm³)</th><th>직각화 체적 (mm³)</th></tr>");
    foreach(var t in au.Transitions)r.WriteLine("<tr><td>F"+(t.Wing+1)+"</td><td>"+Num(t.Start)+" ~ "+Num(t.End)+"</td><td>"+Num(t.X)+"</td><td>"+Num(t.Left)+" → "+Num(t.Right)+"</td><td>"+Num(t.Before)+"</td><td>"+Num(t.After)+"</td></tr>");
    r.WriteLine("</table>");
   }
   if(cfg.Python)r.WriteLine("<p><a href='idealizer.html'>3.7 정리 결과와 원본 대비 체적 변화</a> · 아래의 입력 솔리드는 3.7 정리 후 형상입니다.</p>");
   if(cfg.Stage>=2&&cfg.Replace&&cfg.Flatten)r.WriteLine("<p>경량화 바닥을 포함해 채운 체적 "+Num(au.AddedVolume)+" mm³ · 전후의 질량 차이를 확인하세요.</p>");
   if(File.Exists(j.PathOf("split_planes.csv")))r.WriteLine("<p><a href='04_split.step'>분할 솔리드 STEP</a> · <a href='original_faces.csv'>원본 면별 절단 결과</a> · <a href='split_planes.csv'>전체 평면과 절단 횟수</a>"+(File.Exists(j.PathOf("reopened_split.csv"))?" · <a href='reopened_split.csv'>분할 PRT 재개방 결과</a>":"")+"</p>");
   if(j.Shell!=null){
    r.WriteLine("<p>단차 제거 "+cfg.MergeText+" · 공통 셸 분할 위치 "+j.Shell.Plan.Count+"개 · 4변 셸 면 "+j.Shell.Patches.Count+"개</p>");
    r.WriteLine("<p><a href='shell_planes.csv'>분할 평면과 생성 사유</a> · <a href='thickness.csv'>면별 원본 두께와 적용 두께</a></p>");
    r.WriteLine("<small>원본 두께는 홀·블렌드 정리 후, 단차 변경 전의 값입니다. 단차를 통합한 구간은 통합 후 두께를 적용합니다. Inner 기준은 두께 중심까지 +t/2를 보정합니다.</small>");
    if(au.KeptSteps.Count>0){
     r.WriteLine("<h2>보존한 영역</h2><table><tr><th>플랜지</th><th>주축 거리 (mm)</th><th>사유</th></tr>");
     foreach(var t in au.KeptSteps)r.WriteLine("<tr><td>F"+(t.Item1+1)+"</td><td>"+Num(t.Item2)+" ~ "+Num(t.Item3)+"</td><td>"+E(t.Item4)+"</td></tr>");
     r.WriteLine("</table>");
    }
   }
   foreach(string v in au.Warnings)r.WriteLine("<aside>"+E(v)+"</aside>");
   r.WriteLine("<h2>단계별 물리량</h2><table><tr><th>단계</th><th>체적 (mm³)</th><th>이전 대비 ΔV (mm³)</th><th>질량 (kg)</th></tr>");
   Action<string,double,double> row=(label,v,prev)=>r.WriteLine("<tr><td>"+label+"</td><td>"+Num(v)+"</td><td>"+Num(v-prev)+"</td><td>"+Num(v*cfg.Density*1e-9)+"</td></tr>");
   row("입력 솔리드",o.Vol,o.Vol);if(cfg.Stage>=1)row("경사 직각화",sq.Vol,o.Vol);if(cfg.Stage>=2)row("조립면 통합",m.Vol,sq.Vol);
   if(mesh!=null)row("셸 등가값 ∑ A·t",check.ShellVol,m.Vol);
   r.WriteLine("</table><small>형상 검사는 폐합, 모서리 공유, 면 방향, 양의 체적과 적분 체적 비교를 포함합니다. 셸 등가값에는 코너 및 접합부 단순화 오차가 포함됩니다.</small><h2>두께와 열전도 단면</h2>");
   r.WriteLine("<table><tr><th>항목</th><th>측정값</th><th>허용 한계</th></tr>");
   Action<string,double,double,string> metric=(name,v,limit,unit)=>r.WriteLine("<tr><td>"+name+"</td><td>"+Num(v)+unit+"</td><td>"+Num(limit)+unit+(Math.Abs(v)>limit+G.E?" · 초과":"")+"</td></tr>");
   metric("전체 체적 및 질량 변화율",G.Pct(o.Vol,m.Vol),cfg.VolTol,"%");
   metric("국부 두께 변화 최대 절댓값",check.MaxT,cfg.ThickTol," mm");
   metric("축 단면적 변화 최대 절댓값",check.MaxA,cfg.SectionTol,"%");
   metric("플랜지 외측 면적 변화율",G.Pct(check.Outer0,check.Outer1),cfg.AreaTol,"%");
   if(check.Contact0>0)metric("표시된 접촉·방열면 변화율",G.Pct(check.Contact0,check.Contact1),cfg.AreaTol,"%");
   if(mesh!=null)metric("솔리드 대비 셸 등가 질량 변화율",G.Pct(m.Vol,check.ShellVol),cfg.ShellTol,"%");
   r.WriteLine("</table><p>플랜지 외측 "+Num(check.Outer0)+" → "+Num(check.Outer1)+" mm² &nbsp; · &nbsp; 접촉·방열 "+(check.Contact0==0?"표시 없음":Num(check.Contact0)+" → "+Num(check.Contact1)+" mm²")+"</p><small>두 플랜지의 축방향 유효 단면적을 구간 양단과 중앙에서 비교합니다. 수직 리브는 제외합니다. 외측 면적은 단차 수직벽을 제외하며 접촉·방열 면적은 이름으로 지정한 영역의 합계입니다.</small>");
   r.WriteLine("<h2>재료와 기준면</h2><p>"+E(cfg.Material)+" &nbsp; · &nbsp; ρ "+cfg.Density+" kg/m³ &nbsp; · &nbsp; k "+cfg.K+" W/(m·K) &nbsp; · &nbsp; Cp "+cfg.Cp+" J/(kg·K)</p>");
   if(j.Shell!=null)r.WriteLine("<p>"+string.Join(" &nbsp; · &nbsp; ",j.Shell.Mid.Select((v,i)=>"F"+(i+1)+" "+(v?"Mid":"Inner +t/2")))+" &nbsp; · &nbsp; 보강재 중앙면</p>");
   if(mesh!=null){
    r.WriteLine("<h2>요소 품질</h2><p>"+mesh.Nodes.Count+" GRID &nbsp; · &nbsp; "+mesh.Q.Count+" CQUAD4 (100%) &nbsp; · &nbsp; TRIA 0 &nbsp; · &nbsp; 기준 미달 "+mesh.Failed+"개</p>");
    r.WriteLine("<table><tr><th>항목</th><th>최악값</th><th>허용 한계</th></tr>");
    metric("Aspect ratio",mesh.Q.Max(q=>q.Aspect),cfg.Aspect,"");metric("Skew",mesh.Q.Max(q=>q.Skew),cfg.Skew,"°");metric("Warpage",mesh.Q.Max(q=>q.Warp),cfg.Warp,"°");
    r.WriteLine("<tr><td>최소 scaled Jacobian</td><td>"+Num(mesh.Q.Min(q=>q.Jac))+"</td><td>≥ "+cfg.Jac+"</td></tr><tr><td>최소 모서리</td><td>"+Num(mesh.Q.Min(q=>q.Min))+" mm</td><td>≥ "+cfg.MinEdge+" mm</td></tr></table>");
    r.WriteLine("<p>Mesh Mating "+mesh.Mates.Count+"쌍 · 공유 경계 "+mesh.Joined+" &nbsp; · &nbsp; 미접합 "+mesh.Unpaired+" &nbsp; · &nbsp; 연결 성분 "+mesh.Components+" &nbsp; · &nbsp; 중복 노드 "+mesh.Duplicates+" &nbsp; · &nbsp; 고립 노드 "+mesh.Orphans+"</p>");
    r.WriteLine("<small>Skew는 내각과 90°의 최대 편차입니다. Jacobian은 코너에서 정규화한 부호 있는 면적의 최솟값입니다. Warpage는 두 대각선 기준 삼각형 법선의 최대 편차입니다.</small>");
   }
   r.WriteLine("<h2>상세 자료</h2>");
   foreach(string path in Directory.GetFiles(j.Dir).OrderBy(s=>s)){
    string n=Path.GetFileName(path);if(new[]{".step",".prt",".fem",".bdf",".csv",".log",".json"}.Contains(Path.GetExtension(n)))r.WriteLine("<a href='"+E(n)+"'>"+E(n)+"</a> &nbsp; ");
   }
   r.WriteLine("<p><small>STEP·NX 좌표와 CSV 치수는 mm, Nastran BDF는 SI(m, kg, s, K)입니다. 열 경계조건과 하중은 포함하지 않습니다. 실제 해석 전 형상, 물성, 오프셋, 접합을 검토하세요.</small></p></main></html>");
  }
 }
}
}
