using System;
using System.IO;
using System.Linq;
using System.Drawing;
using System.Diagnostics;
using System.Threading;
using System.Drawing.Drawing2D;
using System.Collections.Generic;
using System.Windows.Forms;
namespace Longeron {
partial class MainWindow:Form {
 Color ink=Color.FromArgb(19,43,63),muted=Color.FromArgb(75,99,118),teal=Color.FromArgb(0,115,108),paper=Color.FromArgb(234,240,244);
 string fontName=Environment.OSVersion.Platform==PlatformID.Win32NT?"Malgun Gothic":"Noto Sans CJK KR";
 Settings defaults=new Settings();TabControl tabs;ComboBox source,position,reference,stage,scene;
 TextBox file,folder,runner,cleaner,material,log;
 CheckBox square,merge,split,mating,prt,fem;Button run,open,report;
 Label status,stats;Panel left,right,top;SceneView view;
 Dictionary<string,NumericUpDown> nums=new Dictionary<string,NumericUpDown>();
 Job active;
 ComboBox cleanupMode;CheckBox promote;TextBox exclude;Button stop,loadReview;
 System.Windows.Forms.Timer poll=new System.Windows.Forms.Timer{Interval=300};
 string ReportPath(){return active.PathOf(File.Exists(active.PathOf("report.html"))?"report.html":"idealizer.html");}
 bool CadFile(){return source.SelectedIndex==2&&new[]{".prt",".stp",".step"}.Any(t=>file.Text.Trim().EndsWith(t,StringComparison.OrdinalIgnoreCase));}
 bool Assy(){return source.SelectedIndex==2&&cleanupMode.SelectedIndex==0&&(string.IsNullOrWhiteSpace(file.Text)||file.Text.Trim().EndsWith(".prt",StringComparison.OrdinalIgnoreCase));}
 void SetMode(){
  UpdatePreviewButton();
  bool cad=CadFile(),solo=cad&&(cleanupMode.SelectedIndex==Settings.Only||cleanupMode.SelectedIndex==Settings.Preview);
  bool py=cleanupMode.SelectedIndex<=Settings.Only;
  foreach(string key in new[]{"Hole","Blend","Engraving"})nums[key].Enabled=py;
  promote.Enabled=py&&cleanupMode.SelectedIndex!=Settings.Preview;
  exclude.Enabled=py;
  prt.Enabled=fem.Enabled=stage.Enabled=!solo&&!Assy();
  if(Assy()){
   stage.SelectedIndex=5;run.Text="이상화 및 FEM 생성";return;
  }
  run.Text=!solo?"선택한 단계까지 실행":cleanupMode.SelectedIndex==Settings.Preview?"3.7 후보만 검사":"3.7 형상 정리만 실행";
 }
 Font F(float pt,bool bold=false){return new Font(fontName,pt,bold?FontStyle.Bold:FontStyle.Regular);}
 T Add<T>(Control p,T c,int x,int y,int w,int h) where T:Control {
  c.SetBounds(x,y,w,h);p.Controls.Add(c);return c;
 }
 Label TextAt(Control p,string s,int x,int y,int w,int h,bool bold=false,float pt=9){
  return Add(p,new Label{Text=s,TextAlign=ContentAlignment.MiddleLeft,ForeColor=bold?ink:muted,Font=F(pt,bold)},x,y,w,h);
 }
 Button Btn(Control p,string s,int x,int y,int w,int h,Action action,bool primary=false){
  var b=Add(p,new Button{Text=s,BackColor=primary?teal:Color.White,ForeColor=primary?Color.White:ink,FlatStyle=FlatStyle.Flat,Cursor=Cursors.Hand,Font=F(9f,true)},x,y,w,h);
  b.FlatAppearance.BorderColor=primary?teal:Color.FromArgb(196,209,217);b.Click+=(z,e)=>action();return b;
 }
 ComboBox Choice(Control p,string[] opts,int x,int y,int w,int idx){
  var c=Add(p,new ComboBox{DropDownStyle=ComboBoxStyle.DropDownList,FlatStyle=FlatStyle.Standard,IntegralHeight=true},x,y,w,28);c.Items.AddRange(opts);c.SelectedIndex=idx;return c;
 }
 CheckBox Flag(Control p,string s,int y,bool on,int x=16,int w=315){return Add(p,new CheckBox{Text=s,Checked=on,ForeColor=ink,AutoSize=false},x,y,w,27);}
 TextBox PathBar(Control p,int y,bool dir,string filter,string value){
  var box=Add(p,new TextBox{Text=value,BorderStyle=BorderStyle.FixedSingle},16,y+3,265,28);
  Btn(p,"찾기",287,y,54,30,()=>{
   if(dir){using(var dlg=new FolderBrowserDialog{SelectedPath=box.Text,Description="폴더를 선택하세요"})if(dlg.ShowDialog()==DialogResult.OK)box.Text=dlg.SelectedPath;}
   else using(var dlg=new OpenFileDialog{Filter=filter,CheckFileExists=true})if(dlg.ShowDialog()==DialogResult.OK){box.Text=dlg.FileName;if(box==file)source.SelectedIndex=2;}
  });return box;
 }
 void Numeric(Control p,string prop,string name,int y,decimal min,decimal max,int digits=2){
  TextAt(p,name,16,y,211,27);
  var c=Add(p,new NumericUpDown{Minimum=min,Maximum=max,DecimalPlaces=digits,Increment=digits>=3?.01M:digits>0?.1M:1M,TextAlign=HorizontalAlignment.Left},233,y+2,108,27);
  c.Value=Convert.ToDecimal(typeof(Settings).GetField(prop).GetValue(defaults));nums.Add(prop,c);
 }
 void Section(Control p,string title,int y){TextAt(p,title,16,y,320,27,true,10).ForeColor=teal;}
 TabPage Tab(string s){var t=new TabPage(s){BackColor=Color.White,AutoScroll=true};tabs.TabPages.Add(t);return t;}
 public MainWindow(){
  Text="Longeron 2.2  |  NX ASSY Idealizer 3.7";Font=F(9);AutoScaleMode=AutoScaleMode.None;BackColor=paper;StartPosition=FormStartPosition.CenterScreen;
  MinimumSize=new Size(1000,685);ClientSize=new Size(1250,820);MaximizeBox=true;
  try{Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);}catch{}
  top=Add(this,new Panel{BackColor=ink},0,0,Width,66);
  top.Paint+=(s,e)=>{var g=e.Graphics;g.SmoothingMode=SmoothingMode.AntiAlias;using(var p=new Pen(Color.FromArgb(93,218,197),2.4f)){
   for(int i=0;i<3;i++)g.DrawLines(p,new[]{new Point(22+i*6,18+i*3),new Point(22+i*6,38+i*3),new Point(41+i*6,28+i*3)});
  }};
  TextAt(top,"LONGERON",70,6,200,33,true,16).ForeColor=Color.White;
  TextAt(top,"2.2    /    NX ASSY 3.7    /    PRT + FEM",72,34,365,22,false,8).ForeColor=Color.FromArgb(158,191,202);
  status=TextAt(top,"내장 시험편   ·   실행 준비",600,0,410,64,true,10);status.ForeColor=Color.FromArgb(139,226,208);status.TextAlign=ContentAlignment.MiddleRight;
  left=Add(this,new Panel{BackColor=Color.White},16,82,389,700);
  tabs=Add(left,new TabControl{SizeMode=TabSizeMode.Fixed,ItemSize=new Size(69,32)},11,10,367,580);
  var a=Tab("작업");var shape=Tab("형상");var b=Tab("품질·재료");var c=Tab("NX 연결");var d=Tab("정리 3.7");
  Section(a,"입력 파일",14);
  file=PathBar(a,51,false,"NX 조립품과 부품|*.prt|Longeron 모델|*.prt;*.stp;*.step;*.poly|STEP|*.step;*.stp|Longeron 경계|*.poly","");
  TextAt(a,"참조 부품은 입력 파일이 있는 폴더에서 먼저 찾습니다.",16,87,327,48);
  Section(a,"결과 저장 위치",157);
  folder=PathBar(a,195,true,"",Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments),"Longeron"));
  TextAt(a,"실행마다 새 폴더를 만듭니다.\n부품별 _i.prt와 _i.fem은 pairs에 저장합니다.",16,234,325,58);
  Section(shape,"입력 형식",10);
  source=Choice(shape,new[]{"90°  ·  내장 시험편","120°  ·  회전된 내장 시험편","파일  ·  PRT, STEP, POLY"},16,42,325,2);
  file.TextChanged+=(s,e)=>{if(file.Text.Length>0)source.SelectedIndex=2;SetMode();Preview();};
  Section(shape,"형상 처리",88);
  square=Flag(shape,"경사 단차 직각화",120,true,16,152);position=Choice(shape,new[]{"체적 보존","경사 중앙","시작점","끝점"},174,120,167,0);
  merge=Flag(shape,"조립 단차 통합",153,true);Numeric(shape,"StepLimit","최대 단차 높이 (mm)",186,0,999);
  split=Flag(shape,"폭 방향 자동 Split",221,true);Section(shape,"셸과 메시",260);
  TextAt(shape,"셸 기준면",16,293,132,28);reference=Choice(shape,new[]{"Inner   ·   내측면","Mid   ·   중앙면","Auto   ·   자동"},147,293,194,0);
  Numeric(shape,"Size","목표 요소 크기 (mm)",328,.01M,50000);mating=Flag(shape,"Mesh Mating   ·   접합 노드 공유",363,true);
  Section(shape,"개별 실행 범위",399);stage=Choice(shape,Job.Stages.Select((n,i)=>(i+1)+"   "+n+"까지").ToArray(),16,435,325,5);
  Section(b,"품질 허용값",8);
  Numeric(b,"Aspect","최대 Aspect ratio",40,1,10000);Numeric(b,"Skew","최대 Skew (°)",71,0,89.99M);
  Numeric(b,"Jac","최소 scaled Jacobian",102,0,1,3);Numeric(b,"Warp","최대 Warpage (°)",133,0,180);
  Numeric(b,"MinEdge","최소 모서리 (mm)",164,.001M,1000,3);Numeric(b,"VolTol","체적 · 질량 변화 (%)",195,0,9999);
  Numeric(b,"AreaTol","표면적 변화 (%)",226,0,9999);Numeric(b,"SectionTol","축 단면 변화 (%)",257,0,9999);
  Numeric(b,"ThickTol","국부 두께 변화 (mm)",288,0,9999);Numeric(b,"ShellTol","셸 등가 질량 변화 (%)",319,0,9999);
  Section(b,"등방성 재료   ·   기본값은 예시",354);
  material=Add(b,new TextBox{Text=defaults.Material},16,386,325,28);
  Numeric(b,"Density","밀도 (kg/m³)",420,.01M,100000);Numeric(b,"K","열전도율 (W/m·K)",451,.0001M,1000000,4);
  Numeric(b,"Cp","비열 (J/kg·K)",482,.01M,10000000);Numeric(b,"Young","탄성계수 (MPa)",513,.01M,2000000);
  Numeric(b,"Poisson","푸아송비",544,-.999M,.499M,3);
  Section(c,"Siemens NX 2007",10);TextAt(c,"NXBIN 폴더의 run_journal.exe",16,43,325,28);
  runner=PathBar(c,75,false,"NX journal runner|run_journal.exe",Job.GuessRunner());
  prt=Flag(c,"개별 실행용   ·   단계별 PRT",124,false);fem=Flag(c,"개별 실행용   ·   FEM 생성",155,false);
  TextAt(c,"조립품은 두 옵션과 무관하게 부품별 PRT와 FEM을\n저장합니다. 같은 원본은 한 번만 처리합니다.",16,192,333,52);
  Section(c,"기존 VB 저널   ·   선택",258);cleaner=PathBar(c,291,false,"NX VB Journal|*.vb","");
  TextAt(c,"정리 3.7 탭에서 기존 VB 방식을 선택한 경우에만\n복사본을 인수로 받는 저널을 지정하세요.",16,328,331,50);
  Section(c,"지원 범위",385);
  TextAt(c,"메시는 두 평면 플랜지와 수직 리브를 지원합니다.\nNX 2007 설치 환경에서 검증이 필요합니다.",16,418,335,58);
  Section(d,"NX ASSY Idealizer 3.7   ·   내장",10);
  cleanupMode=Choice(d,new[]{"3.7 조립품 자동 처리   ·   PRT + FEM","3.7 후보만 검사   ·   저장 전 확인","3.7 정리만   ·   PRT와 CSV 저장","정리된 PRT   ·   바로 인식","기존 VB 저널 후 Longeron 계속"},16,45,325,0);
  TextAt(d,"조립품은 하위 PRT까지 자동으로 탐색합니다.\nSTEP은 단일 부품으로 가져옵니다.",16,84,329,52);
  Section(d,"형상별 상한   ·   0으로 끄기",147);
  Numeric(d,"Hole","홀 지름 Ø (mm)",182,0,10000,3);
  Numeric(d,"Blend","블렌드 반경 R (mm)",218,0,10000,3);
  Numeric(d,"Engraving","음각 깊이 (mm)",254,0,10000,3);
  promote=Flag(d,"PRT 원본 연결   ·   Idealized Part + Promote",295,true,16,330);
  TextAt(d,"끄면 복사본을 편집합니다. STEP은 직접 가져옵니다.",16,325,335,32,false,8);
  Section(d,"제외할 파일명   ·   쉼표로 구분",369);
  exclude=Add(d,new TextBox{Text=defaults.Exclude},16,405,325,28);
  TextAt(d,"예시   insert, 인서트, washer     /     비우면 해제",16,437,330,28,false,8);
  TextAt(d,"형상으로 먼저 판별한 뒤 rail 또는 longeron 이름을\n확인합니다. 조립 단차면에는 ASM_STEP을 지정하고\n경량화 영역에는 LIGHT를 지정하세요.",16,472,330,84);
  run=Btn(left,"선택한 단계까지 실행",14,612,361,46,Start,true);
  right=Add(this,new Panel{BackColor=Color.White},421,82,750,700);
  TextAt(right,"형상 비교",18,12,110,34,true,12);
  ComparisonControls();
  TextAt(right,"실행 기록",18,455,165,32,true,11);
  open=Btn(right,"결과 폴더",484,450,110,33,()=>Launch(active.Completed>0?active.PathOf("pairs"):active.Dir));
  report=Btn(right,"검증 보고서",601,450,125,33,()=>Launch(ReportPath()));
  log=Add(right,new TextBox{Multiline=true,BorderStyle=BorderStyle.None,ReadOnly=true,ScrollBars=ScrollBars.Vertical,ForeColor=muted,BackColor=Color.FromArgb(247,249,250),Font=F(9)},18,497,715,150);
  open.Enabled=report.Enabled=false;
  AllowDrop=true;
  DragEnter+=(z,e)=>{
   if(!run.Enabled||!e.Data.GetDataPresent(DataFormats.FileDrop))return;
   string[] paths=(string[])e.Data.GetData(DataFormats.FileDrop);
   if(paths!=null&&paths.Length==1&&paths[0].EndsWith(".prt",StringComparison.OrdinalIgnoreCase))e.Effect=DragDropEffects.Copy;
  };
  DragDrop+=(z,e)=>{
   if(!run.Enabled)return;
   string[] paths=(string[])e.Data.GetData(DataFormats.FileDrop);
   if(paths!=null&&paths.Length==1&&File.Exists(paths[0])&&paths[0].EndsWith(".prt",StringComparison.OrdinalIgnoreCase)){
    source.SelectedIndex=2;file.Text=paths[0];tabs.SelectedIndex=0;Preview();
   }
  };
  stop=Btn(right,"작업 중지",188,450,106,33,()=>{
   try{active.StopIdealizer();stop.Enabled=false;status.Text="중지 요청   ·   NX 작업 마무리 중";}
   catch(Exception ex){MessageBox.Show(ex.Message);}
  });
  stop.Visible=false;
  poll.Tick+=(z,e)=>{stop.Visible=active!=null&&active.WaitingForIdealizer;LivePreview();};
  FormClosed+=(z,e)=>poll.Dispose();
  cleanupMode.SelectedIndexChanged+=(z,e)=>SetMode();SetMode();
  tabs.SelectedIndex=0;source.SelectedIndexChanged+=(s,e)=>{SetMode();Preview();};
  Resize+=(s,e)=>Arrange();Arrange();Preview();
 }
 void Arrange(){
  top.Width=ClientSize.Width;status.Left=top.Width-status.Width-24;
  int h=ClientSize.Height-98;left.Height=h;right.Size=new Size(ClientSize.Width-437,h);
  tabs.Height=h-84;run.Top=h-60;int w=right.Width;
  scene.Width=w-383;scene.Left=365;fit.Left=w-85;PlaceViews();
  stats.SetBounds(18,h-255,w-36,26);gestures.SetBounds(18,h-231,w-36,21);
  stop.Top=h-209;open.SetBounds(w-266,h-209,110,34);report.SetBounds(w-144,h-209,126,34);
  foreach(Control l in right.Controls)if(l.Text=="실행 기록")l.Top=h-207;
  log.SetBounds(18,h-161,w-36,144);
 }
 void Preview(){
  if(view==null)return;
  ClearViews("");view.ResetView();selectedSource="";
  report.Text="검증 보고서";active=null;open.Enabled=report.Enabled=false;scene.Items.Clear();scene.Items.Add(source.SelectedIndex==2?"실행 후 결과 표시":"시험편 미리보기");scene.SelectedIndex=0;scene.Enabled=false;
  if(source.SelectedIndex==2){
   view.LoadScene(null,null,null,string.IsNullOrWhiteSpace(file.Text)?"PRT 파일을 여기로 끌어오세요":file.Text.Split('\\','/').Last());
   log.Text="입력 파일을 선택하고 [이상화 및 FEM 생성]을 누르세요.\r\n[입력 미리보기]로 제거 후보를 먼저 확인할 수 있습니다.";
   if(string.IsNullOrWhiteSpace(runner.Text))log.Text+="\r\n[NX 연결]에서 run_journal.exe를 지정하세요.";
   stats.Text=string.IsNullOrWhiteSpace(file.Text)?"PRT 입력 대기 중":"선택한 입력   ·   "+file.Text;
  }
  if(source.SelectedIndex==2){status.Text=Assy()?"조립품   ·   부품별 PRT + FEM":"파일 입력   ·   실행 준비";return;}
  bool rotated=source.SelectedIndex==1;var m=Model.Fixture(rotated?120:90,rotated);
  view.LoadScene(m,m.Build(),null,"입력 형상   ·   내장 시험편");Mode(1);
  stats.Text=info="L 540 mm     /     "+(rotated?"120°":"90°")+" 단면     /     경사 4곳     /     수직 보강재 1개";
  log.Text="내장 시험편은 NX 없이 실행할 수 있습니다.\r\n\r\n형상 탭에서 실행 범위를 선택하세요. 실행 후 위 목록에서\r\n단계별 형상을 비교할 수 있습니다.";
  status.Text="내장 시험편   ·   실행 준비";
 }
 void Launch(string path){try{Process.Start(new ProcessStartInfo(path){UseShellExecute=true});}catch(Exception e){MessageBox.Show(e.Message);}}
 void Start(){BeginJob(false);}
 void BeginJob(bool inputOnly){
  if(!run.Enabled)return;
  var s=new Settings{Input=source.SelectedIndex==2?file.Text.Trim():source.SelectedIndex==0?"demo90":"demo120",Output=folder.Text,Runner=runner.Text,Cleaner=cleaner.Text,Prt=prt.Enabled&&prt.Checked,Fem=fem.Enabled&&fem.Checked,CleanupMode=CadFile()?cleanupMode.SelectedIndex:Settings.Chain,Promote=promote.Checked,Exclude=exclude.Text,Reference=reference.SelectedIndex,Position=position.SelectedIndex,Stage=stage.SelectedIndex,Square=square.Checked,Replace=merge.Checked,Mating=mating.Checked,Split=split.Checked,Material=material.Text};
  if(inputOnly){s.CleanupMode=Settings.Preview;s.Prt=s.Fem=s.Promote=false;}
  foreach(var kv in nums)typeof(Settings).GetField(kv.Key).SetValue(s,(double)kv.Value.Value);
  try{s.Validate();G.Require(s.Input=="demo90"||s.Input=="demo120"||File.Exists(s.Input),"입력 파일을 선택하세요.");}
  catch(Exception ex){MessageBox.Show(ex.Message,"입력 확인");return;}
  live=null;following=true;selectedSource="";view.ResetView();log.Clear();preview.Enabled=loadReview.Enabled=tabs.Enabled=scene.Enabled=run.Enabled=open.Enabled=report.Enabled=false;status.Text="처리 중";run.Text="계산 중…";
  active=new Job();preview.BackColor=paper;stop.Enabled=true;poll.Start();scene.Items.Clear();
  ClearViews(s.Python?"NX에서 입력 형상을 읽는 중입니다":"계산 중");
  stats.Text=s.Python?"3.7 원본 형상이 준비되면 여기에 표시됩니다.":"처리 중…";
  if(s.CleanupMode==Settings.Preview){status.Text="입력 미리보기   ·   PRT 및 FEM 저장 안 함";run.Text="입력 확인 중…";}
  ThreadPool.QueueUserWorkItem(delegate{
   Thread.CurrentThread.CurrentCulture=G.CI;string err=null;
   try{active.Execute(s,msg=>Post(()=>{log.AppendText(msg+"\r\n");}));}catch(Exception ex){err=ex.Message;}
   Post(()=>{
    loadReview.Enabled=tabs.Enabled=run.Enabled=scene.Enabled=true;open.Enabled=Directory.Exists(active.Dir);report.Enabled=open.Enabled&&File.Exists(ReportPath());
    report.Text=active.AssemblyFinished?"조립품 보고서":report.Enabled&&ReportPath().EndsWith("idealizer.html")?"정리 보고서":"검증 보고서";
    poll.Stop();stop.Visible=false;SetMode();
    FillResults();live=null;
    if(scene.Items.Count==0)view.LoadScene(null,null,null,err!=null?"실행 기록을 확인하세요":"결과 보고서를 확인하세요");
    if(scene.Items.Count==0)stats.Text=active.AssemblyFinished?"조립품 보고서에서 부품별 판정과 오류를 확인하세요.":err!=null?"실행 기록을 확인하세요.":"정리 보고서에서 결과와 CSV를 확인하세요.";
    status.Text=err!=null?"실행 중단":(s.StopAfterCleanup||active.AssemblyFinished)?active.Status:active.Status+"   ·   "+Job.Stages[s.Stage];
    if(err!=null)log.AppendText(err+"\r\n");
   });
  });
 }
 void Post(Action a){if(!IsDisposed&&IsHandleCreated)BeginInvoke(a);}
 protected override void OnFormClosing(FormClosingEventArgs e){if(!run.Enabled){e.Cancel=true;status.Text="현재 실행이 끝나면 닫을 수 있습니다.";}base.OnFormClosing(e);}
}
}
