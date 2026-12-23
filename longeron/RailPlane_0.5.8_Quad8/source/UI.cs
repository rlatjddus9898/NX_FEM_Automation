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
 Color ink=Color.FromArgb(19,43,63),muted=Color.FromArgb(75,99,118),teal=Color.FromArgb(15,106,172),green=Color.FromArgb(0,116,106),paper=Color.FromArgb(235,240,246);
 string fontName=Environment.OSVersion.Platform==PlatformID.Win32NT?"Malgun Gothic":"Noto Sans CJK KR";
 Settings defaults=new Settings();TabControl tabs;ComboBox target,scene,reference;
 TabPage detailSettings;
 CheckBox flangeReplace,flangeLimit;
 NumericUpDown holeLimit,blendLimit,engravingLimit;
 ComboBox stepPolicy,method;
 Label targetLabel,methodLabel;
 CheckBox balance,curvedOuter,keepRibs,relaxRibs;
 Label stepSummary;
 TextBox file,material,log;
 Button run,fem,open,report,stop,loadReview;
 Label status,stats,journalTitle;Panel left,right,top;SceneView view;
 Dictionary<string,NumericUpDown> nums=new Dictionary<string,NumericUpDown>();
 Job active,idealized;
 bool busy;
 string runner="";
 System.Windows.Forms.Timer poll=new System.Windows.Forms.Timer{Interval=300};
 string ReportPath(){return active.PathOf(File.Exists(active.PathOf("report.html"))?"report.html":"idealizer.html");}
 static bool CadFile(string path){return new[]{".prt",".stp",".step"}.Any(t=>path.EndsWith(t,StringComparison.OrdinalIgnoreCase));}
 string InputPath(){return file.Text.Trim().Trim('"');}
 bool DirectFem(){return false;}
 bool DummyMode{get{return true;}}
 IEnumerable<RailPart> ReadyParts(){
  return idealized==null||DummyMode?Enumerable.Empty<RailPart>():idealized.Parts.Where(p=>!p.Dummy&&p.Ready&&!string.IsNullOrWhiteSpace(p.Prt));
 }
 void SetMode(){
  bool cad=CadFile(InputPath()),direct=DirectFem(),dummy=DummyMode;
  if(dummy&&tabs.TabPages.Contains(detailSettings)){
   tabs.SelectedIndex=0;tabs.TabPages.Remove(detailSettings);tabs.ItemSize=new Size(354,32);
  }else if(!dummy&&!tabs.TabPages.Contains(detailSettings)){
   tabs.ItemSize=new Size(177,32);tabs.TabPages.Add(detailSettings);
  }
  fem.Visible=true;openIdeal.Visible=false;
  method.Visible=methodLabel.Visible=false;
  target.Visible=targetLabel.Visible=!dummy;balance.Visible=relaxRibs.Visible=keepRibs.Visible=false;
  run.Text="선택 이상화";
  runAll.Text="전체 이상화";
  components.AccessibleName=dummy?"조립 구조 및 정리 대상":"조립 구조 및 이상화 대상";
  SelectionState();
  meshSizeBox.Enabled=splitCopy.Enabled=fem.Enabled=!busy;
  target.Enabled=!busy&&!dummy&&target.Items.Count>1;
  fem.BackColor=fem.Enabled?green:paper;fem.ForeColor=fem.Enabled?Color.White:muted;
  preview.Enabled=!busy&&cad&&!direct;
  file.Enabled=browse.Enabled=output.Enabled=inputPicker.Enabled=openIdeal.Enabled=runnerButton.Enabled=!busy;
  removeInput.Enabled=!busy&&current!=null;
  SetRunAllState();PlaceHeader();
 }
 void SetTargets(){
  target.Items.Clear();
  var parts=ReadyParts().ToArray();
  if(DirectFem())target.Items.Add(InputPath().Split('\\','/').Last());
  else if(parts.Length==0)target.Items.Add("이상화 후 선택할 수 있습니다");
  else{
   if(parts.Length>1)target.Items.Add("전체 부품 ("+parts.Length+"개)");
   foreach(var p in parts)target.Items.Add(Path.GetFileName(p.Prt));
  }
  target.SelectedIndex=0;
 }
 string[] FemInputs(){
  if(DirectFem())return new[]{Path.GetFullPath(InputPath())};
  var paths=ReadyParts().Select(p=>p.Prt).ToArray();
  return target.SelectedIndex>0?new[]{paths[target.SelectedIndex-1]}:paths;
 }
 Font F(float pt,bool bold=false){return new Font(fontName,pt,bold?FontStyle.Bold:FontStyle.Regular);}
 T Add<T>(Control p,T c,int x,int y,int w,int h) where T:Control {
  c.SetBounds(x,y,w,h);p.Controls.Add(c);return c;
 }
 Label TextAt(Control p,string s,int x,int y,int w,int h,bool bold=false,float pt=9){
  return Add(p,new Label{Text=s,UseMnemonic=false,TextAlign=ContentAlignment.MiddleLeft,ForeColor=bold?ink:muted,Font=F(pt,bold)},x,y,w,h);
 }
 Button Btn(Control p,string s,int x,int y,int w,int h,Action action,bool primary=false){
  var b=Add(p,new Button{Text=s,BackColor=primary?teal:Color.White,ForeColor=primary?Color.White:ink,FlatStyle=FlatStyle.Flat,Cursor=Cursors.Hand,Font=F(9f,true)},x,y,w,h);
  b.FlatAppearance.BorderColor=primary?teal:Color.FromArgb(196,209,217);b.Click+=(z,e)=>action();return b;
 }
 ComboBox Choice(Control p,string[] opts,int x,int y,int w,int idx){
  var c=Add(p,new ComboBox{DropDownStyle=ComboBoxStyle.DropDownList,FlatStyle=FlatStyle.Standard,IntegralHeight=true},x,y,w,28);c.Items.AddRange(opts);c.SelectedIndex=idx;return c;
 }
 CheckBox Flag(Control p,string s,int y,bool on,int x=16,int w=315){return Add(p,new CheckBox{Text=s,Checked=on,ForeColor=ink,AutoSize=false},x,y,w,27);}
 void Numeric(Control p,string prop,string name,int y,decimal min,decimal max,int digits=2){
  TextAt(p,name,16,y,211,27);
  var c=Add(p,new NumericUpDown{Minimum=min,Maximum=max,DecimalPlaces=digits,Increment=digits>=3?.01M:digits>0?.1M:1M,TextAlign=HorizontalAlignment.Left},233,y+2,108,27);
  c.Value=Convert.ToDecimal(typeof(Settings).GetField(prop).GetValue(defaults));nums.Add(prop,c);
 }
 void Section(Control p,string title,int y){TextAt(p,title,16,y,320,27,true,10).ForeColor=teal;}
 void UpdateStepSummary(){
  int policy=stepPolicy.SelectedIndex;
  curvedOuter.Enabled=policy!=0;
  if(policy==0)curvedOuter.Checked=false;
  double manual=(double)nums["StepLimit"].Value;
  double automatic=new Settings{StepPolicy=policy}.AutoStepHeight;
  string heights=manual>0?"NX와 후속 채움 모두 최대 "+G.F(manual)+" mm":
   automatic>0?"NX 최대 "+G.F(automatic)+" mm · 후속 채움 높이 제한 없음":"NX와 후속 채움 모두 높이 제한 없음";
  string walls=policy==0?"단차 높이 전체를 잇는 벽면만 감지합니다.":
   policy==1?"이어진 라이저 면을 한 벽으로 감지합니다.":"이어진 라이저 면을 개수 제한 없이 병합합니다.";
  stepSummary.Text=heights+"\n"+walls;
 }
 TabPage Tab(string s){var t=new TabPage(s){BackColor=Color.White,AutoScroll=true};tabs.TabPages.Add(t);return t;}
 public MainWindow(){
  Text="RailPlane 0.5.8 Quad8 · NX ASSY 3.7";Font=F(9);AutoScaleMode=AutoScaleMode.None;BackColor=paper;StartPosition=FormStartPosition.CenterScreen;
  MinimumSize=new Size(1040,690);
  var screen=Screen.FromPoint(Cursor.Position).WorkingArea;
  ClientSize=new Size(Math.Min(1390,Math.Max(1020,screen.Width-64)),Math.Min(850,Math.Max(650,screen.Height-70)));MaximizeBox=true;
  try{Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);}catch{}
  top=Add(this,new Panel{BackColor=ink},0,0,Width,56);
  top.Paint+=(s,e)=>{var g=e.Graphics;g.SmoothingMode=SmoothingMode.AntiAlias;using(var p=new Pen(Color.FromArgb(93,218,197),2.2f)){
   for(int i=0;i<3;i++)g.DrawLines(p,new[]{new Point(20+i*6,15+i*3),new Point(20+i*6,34+i*3),new Point(38+i*6,25+i*3)});
  }};
  TextAt(top,"RailPlane",64,5,127,44,true,15).ForeColor=Color.White;
  TextAt(top,"0.5.8 Quad8",181,7,105,42,true,9).ForeColor=Color.FromArgb(130,223,215);
  TextAt(top,"QUAD (mm)",299,6,94,44,true,9).ForeColor=Color.White;
  meshSizeBox=Add(top,new NumericUpDown{DecimalPlaces=2,Minimum=.01m,Maximum=10000m,Value=10m,Font=F(10)},395,15,86,28);
  splitCopy=Add(top,new CheckBox{Text="Split 별도 저장",ForeColor=Color.White,BackColor=ink,Font=F(9)},500,12,137,31);
  tips.SetToolTip(splitCopy,"체크 시 *_i_split.prt에 저장합니다. 해제 시 성공한 I_PRT에 Split을 반영합니다.");
  tips.SetToolTip(meshSizeBox,"2D QUAD4 목표 요소 크기 (mm). 메시 실패 시 75%, 50%로 재시도합니다.");
  status=TextAt(top,"",638,0,280,56,true,9.5f);status.AutoEllipsis=true;status.ForeColor=Color.FromArgb(185,214,232);status.TextAlign=ContentAlignment.MiddleRight;
  runnerButton=Btn(top,"NX 경로",630,11,95,34,()=>FindRunner(true));
  openIdeal=Btn(top,"I_PRT 열기",735,11,120,34,()=>PickFiles(true));
  fem=Btn(top,"Split / FEM  →",865,9,146,38,PickThermal,true);
  foreach(var button in new[]{runnerButton,openIdeal}){
   button.BackColor=Color.FromArgb(42,65,91);button.ForeColor=Color.White;
   button.FlatAppearance.BorderColor=button.BackColor;
  }
  tips.SetToolTip(openIdeal,"기존 *_i.prt를 등록해 FEM을 생성합니다.");
  tips.SetToolTip(runnerButton,"NXBIN 폴더에서 run_journal.exe를 선택합니다.");
  fem.Font=F(10,true);tips.SetToolTip(fem,"실행 없이 FEM 탭으로 이동합니다. 분할과 메시를 따로 실행하세요.");
  left=Add(this,new Panel{BackColor=Color.White},12,68,379,700);
  tabs=Add(left,new TabControl{SizeMode=TabSizeMode.Fixed,ItemSize=new Size(177,32)},6,8,367,580);
  var a=Tab("작업");var b=Tab("이상화 · FEM 설정");detailSettings=b;
  InputControls(a);SelectionControls(a);
  Section(b,"기준면 Replace   ·   축 경사벽 90°",8);
  TextAt(b,"단차 감지",16,40,98,28);
  stepPolicy=Choice(b,new[]{"기존","완화","제한 해제"},123,40,218,defaults.StepPolicy);
  stepPolicy.AccessibleName="단차 감지";
  Numeric(b,"StepLimit","높이 상한 (mm) · 0은 자동",74,0,100000);
  nums["StepLimit"].AccessibleName="단차 높이 상한 (mm)";
  curvedOuter=Flag(b,"바깥면 곡면 허용",106,defaults.CurvedOuter);
  stepSummary=TextAt(b,"",16,135,326,45,false,8.5f);
  stepPolicy.SelectedIndexChanged+=(s,e)=>UpdateStepSummary();
  nums["StepLimit"].ValueChanged+=(s,e)=>UpdateStepSummary();
  UpdateStepSummary();
  Section(b,"셸과 메시",188);
  TextAt(b,"셸 기준면",16,220,98,28);
  reference=Choice(b,new[]{"Inner Surface","Mid Surface","Auto"},123,220,218,0);
  reference.AccessibleName="셸 기준면";
  Numeric(b,"Size","목표 요소 크기 (mm)",254,.01M,50000);
  Section(b,"등방성 재료   ·   기본값은 예시",293);
  material=Add(b,new TextBox{Text=defaults.Material},16,325,325,28);
  Numeric(b,"Density","밀도 (kg/m³)",361,.01M,100000);Numeric(b,"K","열전도율 (W/m·K)",392,.0001M,1000000,4);
  Numeric(b,"Cp","비열 (J/kg·K)",423,.01M,10000000);Numeric(b,"Young","탄성계수 (MPa)",454,.01M,2000000);
  Numeric(b,"Poisson","푸아송비",485,-.999M,.499M,3);
  Section(b,"메시 품질 허용값",524);
  Numeric(b,"Aspect","최대 Aspect ratio",556,1,10000);Numeric(b,"Skew","최대 Skew (°)",587,0,89.99M);
  Numeric(b,"Jac","최소 scaled Jacobian",618,0,1,3);Numeric(b,"Warp","최대 Warpage (°)",649,0,180);
  Numeric(b,"MinEdge","최소 모서리 (mm)",680,.001M,1000,3);
  run=Btn(left,"선택 이상화",14,612,171,42,()=>BeginJob(Settings.Chain),true);
  runAll=Btn(left,"전체 이상화",194,612,171,42,AllRails,true);
  run.Font=F(10,true);runAll.Font=F(10,true);
  tips.SetToolTip(run,"현재 입력에서 체크한 부품만 처리합니다.");
  tips.SetToolTip(runAll,"파일명에 LONGERON, RAIL, 론저론이 포함된 부품만 처리합니다.");
  right=Add(this,new Panel{BackColor=Color.White},403,68,750,700);
  ComparisonControls();
  journalTitle=TextAt(right,"실행 기록",16,455,135,32,true,10);
  open=Btn(right,"결과 폴더",484,450,108,31,()=>Launch(active.OutputDir));
  report=Btn(right,"검증 보고서",601,450,130,31,()=>Launch(ReportPath()));
  log=Add(right,new TextBox{Multiline=true,BorderStyle=BorderStyle.None,ReadOnly=true,ScrollBars=ScrollBars.Vertical,ForeColor=muted,BackColor=Color.FromArgb(246,249,252),Font=F(9)},16,497,715,150);
  AllowDrop=true;
  DragEnter+=(z,e)=>{
   if(busy||!e.Data.GetDataPresent(DataFormats.FileDrop))return;
   var paths=e.Data.GetData(DataFormats.FileDrop) as string[];
   if(paths!=null&&paths.Any(p=>File.Exists(p)&&CadFile(p)))e.Effect=DragDropEffects.Copy;
  };
  DragDrop+=(z,e)=>{
   var paths=e.Data.GetData(DataFormats.FileDrop) as string[];
   if(paths!=null)RegisterInputs(paths);
  };
  stop=Btn(right,"작업 중지",162,450,106,33,()=>{
   try{active.StopIdealizer();stop.Enabled=false;status.Text="중지 요청   ·   NX 작업 마무리 중";}
   catch(Exception ex){MessageBox.Show(ex.Message);}
  });
  stop.Visible=false;
  poll.Tick+=(z,e)=>{stop.Visible=active!=null&&active.WaitingForIdealizer;LivePreview();};
  FormClosed+=(z,e)=>{poll.Dispose();readInput.Dispose();tips.Dispose();if(detailSettings.Parent==null)detailSettings.Dispose();};
  file.TextChanged+=(s,e)=>InputChanged();
  InstallStages();
  Resize+=(s,e)=>Arrange();tabs.TabPages[0].Resize+=(s,e)=>ArrangeList();Arrange();InputChanged();
 }
 void PlaceHeader(){
  fem.Left=top.Width-fem.Width-16;openIdeal.Left=fem.Left-openIdeal.Width-10;
  runnerButton.Left=fem.Left-10-runnerButton.Width;
  status.Width=Math.Max(1,runnerButton.Left-status.Left-10);
 }
 void Arrange(){
  if(WindowState==FormWindowState.Minimized||ClientSize.Width<640||ClientSize.Height<400)return;
  if(stages==null)return;
  var page=stages.TabPages[0];
  int width=page.ClientSize.Width,h=page.ClientSize.Height-80;
  if(width<640||h<330)return;
  top.Width=width;PlaceHeader();
  left.Height=h;right.Size=new Size(width-right.Left-12,h);
  tabs.Height=h-74;run.Top=runAll.Top=h-55;int w=right.Width;
  ArrangeList();PlaceViews();
  journalTitle.Top=h-140;
  stop.SetBounds(148,h-140,99,31);
  open.SetBounds(w-262,h-140,108,31);report.SetBounds(w-146,h-140,130,31);
  log.SetBounds(16,h-100,w-32,87);
 }
 bool FindRunner(bool choose=false){
  if(!File.Exists(runner))runner=Job.GuessRunner();
  if(!choose&&File.Exists(runner))return true;
  using(var dlg=new OpenFileDialog{Title="NXBIN 폴더의 run_journal.exe를 선택하세요.",Filter="NX 저널 실행 파일|run_journal.exe",CheckFileExists=true,RestoreDirectory=true}){
   if(dlg.ShowDialog(this)!=DialogResult.OK)return false;
   G.Require(Path.GetFileName(dlg.FileName).Equals("run_journal.exe",StringComparison.OrdinalIgnoreCase),"run_journal.exe를 선택하세요.");
   runner=dlg.FileName;tips.SetToolTip(runnerButton,runner);
   if(choose){
    log.AppendText(Environment.NewLine+"NX 경로   "+runner+Environment.NewLine);
    if(rootFile==null&&!DirectFem()&&File.Exists(InputPath()))readInput.Start();
   }
   return true;
  }
 }
 void Launch(string path){try{Process.Start(new ProcessStartInfo(path){UseShellExecute=true});}catch(Exception e){MessageBox.Show(e.Message);}}
 void BeginJob(int mode){
  if(busy||(mode!=Settings.Preview&&mode!=Settings.Chain))return;
  bool inputOnly=mode==Settings.Preview,makeFem=mode==Settings.FemOnly,direct=DirectFem();
  if(!(makeFem?fem.Enabled:inputOnly?preview.Enabled:run.Enabled))return;
  readInput.Stop();
  var s=new Settings{CleanupMode=mode,Stage=0,Hole=inputOnly?25:(double)holeLimit.Value,Blend=inputOnly?25:(double)blendLimit.Value,Engraving=inputOnly?.6:(double)engravingLimit.Value};
  s.Cleanup37();s.FlangeReplace=!inputOnly&&flangeReplace.Checked;
  s.AllParallel=s.FlangeReplace&&!flangeLimit.Checked;
  string[] paths=null;ComponentChoice original=null;
  try{
   if(makeFem){
    paths=FemInputs();
    G.Require(paths.Length>0&&paths.All(File.Exists),"이상화한 PRT를 찾을 수 없습니다. 입력 파일을 확인하세요.");
    s.Input=paths[0];s.Material=material.Text.Trim();
   }else{
    s.Input=Path.GetFullPath(InputPath());
    G.Require(File.Exists(s.Input),"입력 파일을 찾을 수 없습니다.");
    if(inputOnly){
     s.Promote=false;s.Catalog=true;
     original=new ComponentChoice(s.Input,"",null);original.CheckVersion();
    }else{
     G.Require(rootFile!=null&&ComparePart.Matches(rootFile.Source,s.Input),"입력 파일의 부품 목록을 다시 읽으세요.");
     rootFile.CheckVersion();s.Targets=ComponentChoice.Selected(choices);
    }
   }
   if(!DummyMode)foreach(var kv in nums)typeof(Settings).GetField(kv.Key).SetValue(s,(double)kv.Value.Value);
   s.Validate();
   if(!FindRunner()){
    status.Text="NX 실행 파일 확인 필요";
    if(inputOnly)empty.Text="[다시 읽기]를 눌러 NX를 선택하세요.";
    return;
   }
   s.Runner=runner;
   s.Output=ResultPaths.ForRun(s.Input,mode);
  }catch(Exception ex){MessageBox.Show(this,ex.Message,"입력 확인");return;}
  busy=true;reading=inputOnly;live=null;following=true;selectedSource="";view.ResetView();log.Clear();
  if(!makeFem){idealized=null;published.Clear();SetTargets();}
  if(inputOnly){
   currentCatalog=null;
   if(current!=null)current.Other=null;
   ResetList("NX에서 부품 목록을 읽고 있습니다.");
  }
  SetMode();
  tabs.Enabled=inputOnly;loadReview.Enabled=scene.Enabled=scene.Visible=open.Enabled=report.Enabled=false;
  status.Text=inputOnly?"부품 목록 읽는 중":makeFem?"FEM 생성 중":"선택한 "+s.Targets.Length+(s.Dummy?"개 부품 더미 생성 중":(s.FlangeReplace?"개 부품 모따기 등 형상 정리 및 단차 채움 중":"개 부품 홀·블렌드·음각·모따기 정리 중"));
  active=new Job();stop.Enabled=true;poll.Start();scene.Items.Clear();
  ClearViews(makeFem?"QUAD 메시 생성 중":inputOnly?"입력 형상을 읽고 있습니다":s.Dummy?"단면에서 외형을 추출하고 있습니다":(s.FlangeReplace?"형상 정리 및 플랜지 단차 채움 중":"홀, 블렌드, 음각, 모따기를 정리하고 있습니다"));
  stats.Text=status.Text;
  ThreadPool.QueueUserWorkItem(delegate{
   Thread.CurrentThread.CurrentCulture=G.CI;string err=null;
   try{
    Action<string> write=msg=>{
     if(msg.StartsWith("NX ASSY 3.7 원본 저널 실행")||msg.StartsWith("NX ASSY 3.7   /   "))return;
     if(inputOnly&&(msg.StartsWith("실행 기록   ")||msg.StartsWith("결과 폴더   ")||msg.StartsWith("3.7   /   preview")))return;
     Post(()=>log.AppendText(msg+"\r\n"));
    };
    if(makeFem&&!direct)active.ExecuteFem(s,paths,write);else active.Execute(s,write);
   }catch(Exception ex){err=ex.Message;}
   Post(()=>{
    poll.Stop();stop.Visible=false;busy=reading=false;
    loadReview.Enabled=tabs.Enabled=true;UpdateReportButtons(inputOnly);
    if(inputOnly){FinishCatalog(err,original);if(rootFile!=null)currentCatalog=active;live=null;SetMode();return;}
    if(mode==Settings.Chain){
     idealized=active;SetTargets();MarkResults();ImportResults();
     int kept=active.Parts.Sum(p=>p.KeptSteps.Count);
     if(kept>0)log.AppendText("보존한 영역 "+kept+"곳   ·   보라색으로 표시한 면과 [검증 보고서]를 확인하세요.\r\n");
    }
    SetMode();FillResults();live=null;
    if(scene.Items.Count==0){
     view.LoadScene(null,null,null,"실행 기록을 확인하세요");
     stats.Text="결과가 없습니다. 실행 기록과 보고서를 확인하세요.";
    }
    status.Text=err!=null?"실행 중단":active.Status;
    if(s.Dummy&&active.Parts.Count==1&&!active.Parts[0].Ready){
     stats.Text=active.Parts[0].Note;
     tips.SetToolTip(stats,stats.Text);
     log.AppendText(Environment.NewLine+stats.Text+Environment.NewLine);
    }
    if(mode==Settings.Chain&&!s.Dummy&&err==null&&!fem.Enabled&&active.Parts.Any(p=>HasFlat(p)||HasSplit(p)))
     status.Text="솔리드만 저장   ·   셸 생성 결과를 보고서에서 확인하세요";
    if(err!=null)log.AppendText(err+"\r\n");
    if(mode==Settings.Chain&&err==null&&active.Completed>0)log.AppendText("이상화 결과를 저장했습니다. [Split / FEM]에서 ① Split과 ② FEM 생성을 따로 실행하세요.\r\n");
   });
  });
 }
 void Post(Action a){if(!IsDisposed&&IsHandleCreated)BeginInvoke(a);}
 protected override void OnFormClosing(FormClosingEventArgs e){if(busy){e.Cancel=true;status.Text="현재 실행이 끝나면 닫을 수 있습니다.";}base.OnFormClosing(e);}
}
}
