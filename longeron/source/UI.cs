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
 Settings defaults=new Settings();TabControl tabs;ComboBox target,scene,reference;
 ComboBox stepPolicy;
 CheckBox curvedOuter;
 Label stepSummary;
 TextBox file,folder,material,log;
 Button run,fem,open,report,stop,loadReview;
 Label status,stats;Panel left,right,top;SceneView view;
 Dictionary<string,NumericUpDown> nums=new Dictionary<string,NumericUpDown>();
 Job active,idealized;
 bool busy;
 string runner="";
 System.Windows.Forms.Timer poll=new System.Windows.Forms.Timer{Interval=300};
 string ReportPath(){return active.PathOf(File.Exists(active.PathOf("report.html"))?"report.html":"idealizer.html");}
 static bool CadFile(string path){return new[]{".prt",".stp",".step"}.Any(t=>path.EndsWith(t,StringComparison.OrdinalIgnoreCase));}
 string InputPath(){return file.Text.Trim().Trim('"');}
 bool DirectFem(){return InputPath().EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase);}
 IEnumerable<RailPart> ReadyParts(){
  return idealized==null?Enumerable.Empty<RailPart>():idealized.Parts.Where(p=>p.Ready&&!string.IsNullOrWhiteSpace(p.Prt));
 }
 void SetMode(){
  bool cad=CadFile(InputPath()),direct=DirectFem();
  SelectionState();
  fem.Enabled=!busy&&(direct||ReadyParts().Any());
  target.Enabled=!busy&&target.Items.Count>1;
  fem.BackColor=fem.Enabled?teal:paper;fem.ForeColor=fem.Enabled?Color.White:muted;
  preview.Enabled=!busy&&cad&&!direct;
  file.Enabled=browse.Enabled=output.Enabled=!busy;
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
 TextBox PathBar(Control p,int y,bool dir){
  var box=Add(p,new TextBox{BorderStyle=BorderStyle.FixedSingle},16,y+3,265,28);
  var pick=Btn(p,"찾기",287,y,54,30,()=>{
   if(dir){
    using(var dlg=new FolderBrowserDialog{SelectedPath=box.Text,Description="결과를 저장할 폴더를 선택하세요."})
     if(dlg.ShowDialog(this)==DialogResult.OK)box.Text=dlg.SelectedPath;
   }else using(var dlg=new OpenFileDialog{Filter="NX 부품과 조립품, STEP|*.prt;*.step;*.stp|이상화된 부품|*_i.prt",CheckFileExists=true,RestoreDirectory=true})
    if(dlg.ShowDialog(this)==DialogResult.OK){
     if(box.Text==dlg.FileName)InputChanged();else box.Text=dlg.FileName;
    }
  });if(!dir)browse=pick;return box;
 }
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
  Text="Longeron 2.9";Font=F(9);AutoScaleMode=AutoScaleMode.None;BackColor=paper;StartPosition=FormStartPosition.CenterScreen;
  MinimumSize=new Size(1000,685);ClientSize=new Size(1250,820);MaximizeBox=true;
  try{Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);}catch{}
  top=Add(this,new Panel{BackColor=ink},0,0,Width,66);
  top.Paint+=(s,e)=>{var g=e.Graphics;g.SmoothingMode=SmoothingMode.AntiAlias;using(var p=new Pen(Color.FromArgb(93,218,197),2.3f)){
   for(int i=0;i<3;i++)g.DrawLines(p,new[]{new Point(22+i*6,18+i*3),new Point(22+i*6,38+i*3),new Point(41+i*6,28+i*3)});
  }};
  TextAt(top,"LONGERON",70,6,200,33,true,16).ForeColor=Color.White;
  TextAt(top,"2.9    /    이상화    /    QUAD FEM",72,34,365,22,false,8).ForeColor=Color.FromArgb(158,191,202);
  status=TextAt(top,"",600,0,510,64,true,10);status.AutoEllipsis=true;status.ForeColor=Color.FromArgb(139,226,208);status.TextAlign=ContentAlignment.MiddleRight;
  left=Add(this,new Panel{BackColor=Color.White},16,82,389,700);
  tabs=Add(left,new TabControl{SizeMode=TabSizeMode.Fixed,ItemSize=new Size(176,32)},11,10,367,580);
  var a=Tab("작업");var b=Tab("이상화 · FEM 설정");
  SelectionControls(a);
  Section(b,"단차 제거 켜짐   ·   경량화 포함",8);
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
  run=Btn(left,"일괄 이상화 실행",14,612,175,46,()=>BeginJob(Settings.Chain),true);
  fem=Btn(left,"FEM 생성",199,612,176,46,()=>BeginJob(Settings.FemOnly),true);
  right=Add(this,new Panel{BackColor=Color.White},421,82,750,700);
  TextAt(right,"형상 미리보기",18,12,140,34,true,12);
  ComparisonControls();
  TextAt(right,"실행 기록",18,455,155,32,true,11);
  open=Btn(right,"결과 폴더",484,450,110,33,()=>Launch(active.OutputDir));
  report=Btn(right,"검증 보고서",601,450,125,33,()=>Launch(ReportPath()));
  log=Add(right,new TextBox{Multiline=true,BorderStyle=BorderStyle.None,ReadOnly=true,ScrollBars=ScrollBars.Vertical,ForeColor=muted,BackColor=Color.FromArgb(247,249,250),Font=F(9)},18,497,715,150);
  AllowDrop=true;
  DragEnter+=(z,e)=>{
   if(busy||!e.Data.GetDataPresent(DataFormats.FileDrop))return;
   string[] paths=(string[])e.Data.GetData(DataFormats.FileDrop);
   if(paths!=null&&paths.Length==1&&CadFile(paths[0]))e.Effect=DragDropEffects.Copy;
  };
  DragDrop+=(z,e)=>{
   if(busy)return;
   string[] paths=(string[])e.Data.GetData(DataFormats.FileDrop);
   if(paths!=null&&paths.Length==1&&File.Exists(paths[0])&&CadFile(paths[0])){
    if(file.Text==paths[0])InputChanged();else file.Text=paths[0];tabs.SelectedIndex=0;
   }
  };
  stop=Btn(right,"작업 중지",162,450,106,33,()=>{
   try{active.StopIdealizer();stop.Enabled=false;status.Text="중지 요청   ·   NX 작업 마무리 중";}
   catch(Exception ex){MessageBox.Show(ex.Message);}
  });
  stop.Visible=false;
  poll.Tick+=(z,e)=>{stop.Visible=active!=null&&active.WaitingForIdealizer;LivePreview();};
  FormClosed+=(z,e)=>{poll.Dispose();readInput.Dispose();};
  file.TextChanged+=(s,e)=>InputChanged();
  Resize+=(s,e)=>Arrange();tabs.TabPages[0].Resize+=(s,e)=>ArrangeList();Arrange();InputChanged();
 }
 void Arrange(){
  top.Width=ClientSize.Width;status.Left=top.Width-status.Width-24;
  int h=ClientSize.Height-98;left.Height=h;right.Size=new Size(ClientSize.Width-437,h);
  tabs.Height=h-84;run.Top=fem.Top=h-60;int w=right.Width;
  ArrangeList();scene.Width=w-291;scene.Left=155;loadReview.Left=w-118;fit.Left=w-18-fit.Width;PlaceViews();
  gestures.SetBounds(18,h-231,w-36,21);
  stop.Top=h-209;open.SetBounds(w-266,h-209,110,34);report.SetBounds(w-144,h-209,126,34);
  foreach(Control l in right.Controls)if(l.Text=="실행 기록")l.Top=h-207;
  log.SetBounds(18,h-161,w-36,144);
 }
 void InputChanged(){
  readInput.Stop();
  string input=InputPath(),parent="";
  if(CadFile(input)){
   try{parent=Path.GetDirectoryName(Path.GetFullPath(input));}
   catch(ArgumentException){}catch(NotSupportedException){}catch(IOException){}
  }
  folder.Text=parent;
  inputTitle.Text=parent.Length==0?"입력 파일":"입력   ·   "+input.Split('\\','/').Last();
  active=idealized=null;published.Clear();selectedSource="";reading=false;
  ResetList(DirectFem()?"이상화된 PRT를 불러왔습니다.\n[FEM 생성]을 누르세요.":"PRT 또는 STEP을 선택하면\n여기에 부품이 표시됩니다.");
  SetTargets();SetMode();view.ResetView();
  report.Text="검증 보고서";open.Enabled=report.Enabled=false;
  scene.Items.Clear();scene.Enabled=scene.Visible=false;
  ClearViews(input==""?"PRT 또는 STEP 파일을 여기로 끌어오세요":input.Split('\\','/').Last());
  status.Text=input==""?"입력 파일 선택":DirectFem()?"FEM 생성 준비":"입력 파일 확인";
  stats.Text=input==""?"입력 대기 중":"입력   ·   "+input;
  log.Text=DirectFem()?"[FEM 생성]을 누르면 선택한 이상화 부품에서 메시를 만듭니다.":
   "원본을 열고 왼쪽에서 이상화할 부품을 체크하세요.";
  if(!DirectFem()&&CadFile(input)&&File.Exists(input)){
   status.Text="부품 목록 준비 중";empty.Text="부품 목록을 준비하고 있습니다.";readInput.Start();
  }
 }
 bool FindRunner(){
  if(!File.Exists(runner))runner=Job.GuessRunner();
  if(File.Exists(runner))return true;
  using(var dlg=new OpenFileDialog{Title="NX를 찾지 못했습니다. NXBIN 폴더의 run_journal.exe를 선택하세요.",Filter="NX 저널 실행 파일|run_journal.exe",CheckFileExists=true,RestoreDirectory=true}){
   if(dlg.ShowDialog(this)!=DialogResult.OK)return false;
   G.Require(Path.GetFileName(dlg.FileName).Equals("run_journal.exe",StringComparison.OrdinalIgnoreCase),"run_journal.exe를 선택하세요.");
   runner=dlg.FileName;return true;
  }
 }
 void Launch(string path){try{Process.Start(new ProcessStartInfo(path){UseShellExecute=true});}catch(Exception e){MessageBox.Show(e.Message);}}
 void BeginJob(int mode){
  if(busy)return;
  bool inputOnly=mode==Settings.Preview,makeFem=mode==Settings.FemOnly,direct=DirectFem();
  if(!(makeFem?fem.Enabled:inputOnly?preview.Enabled:run.Enabled))return;
  readInput.Stop();
  var s=new Settings{CleanupMode=mode,Stage=makeFem?5:4,Reference=reference.SelectedIndex,
   StepPolicy=stepPolicy.SelectedIndex,CurvedOuter=stepPolicy.SelectedIndex!=0&&curvedOuter.Checked};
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
   foreach(var kv in nums)typeof(Settings).GetField(kv.Key).SetValue(s,(double)kv.Value.Value);
   string output=folder.Text.Trim().Trim('"');
   s.Output=string.IsNullOrWhiteSpace(output)?Path.GetDirectoryName(Path.GetFullPath(InputPath())):Path.GetFullPath(output);
   folder.Text=s.Output;
   s.Validate();
   if(!FindRunner()){
    status.Text="NX 실행 파일 확인 필요";
    if(inputOnly)empty.Text="[다시 읽기]를 눌러 NX를 선택하세요.";
    return;
   }
   s.Runner=runner;
  }catch(Exception ex){MessageBox.Show(this,ex.Message,"입력 확인");return;}
  busy=true;reading=inputOnly;live=null;following=true;selectedSource="";view.ResetView();log.Clear();
  if(!makeFem){idealized=null;published.Clear();SetTargets();}
  if(inputOnly)ResetList("NX에서 부품 목록을 읽고 있습니다.");
  SetMode();
  tabs.Enabled=inputOnly;loadReview.Enabled=scene.Enabled=scene.Visible=open.Enabled=report.Enabled=false;
  status.Text=inputOnly?"부품 목록 읽는 중":makeFem?"FEM 생성 중":"선택한 "+s.Targets.Length+"개 부품 이상화 중";
  active=new Job();stop.Enabled=true;poll.Start();scene.Items.Clear();
  ClearViews(makeFem?"QUAD 메시 생성 중":inputOnly?"입력 형상을 읽고 있습니다":"선택한 부품을 이상화하고 있습니다");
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
    loadReview.Enabled=tabs.Enabled=true;open.Enabled=Directory.Exists(active.OutputDir);
    report.Enabled=Directory.Exists(active.Dir)&&File.Exists(ReportPath());
    report.Text=inputOnly?"미리보기 보고서":"검증 보고서";
    if(inputOnly){FinishCatalog(err,original);live=null;SetMode();return;}
    if(mode==Settings.Chain){
     idealized=active;SetTargets();MarkResults();
     int kept=active.Parts.Sum(p=>p.KeptSteps.Count);
     if(kept>0)log.AppendText("보존한 영역 "+kept+"곳   ·   보라색으로 표시한 면과 [검증 보고서]를 확인하세요.\r\n");
    }
    SetMode();FillResults();live=null;
    if(scene.Items.Count==0){
     view.LoadScene(null,null,null,"실행 기록을 확인하세요");
     stats.Text="결과가 없습니다. 실행 기록과 보고서를 확인하세요.";
    }
    status.Text=err!=null?"실행 중단":active.Status;
    if(mode==Settings.Chain&&err==null&&!fem.Enabled&&active.Parts.Any(HasSplit))
     status.Text="분할 바디만 저장   ·   셸 생성 결과를 보고서에서 확인하세요";
    if(err!=null)log.AppendText(err+"\r\n");
    if(mode==Settings.Chain&&fem.Enabled)log.AppendText("이상화가 끝났습니다. 대상을 확인하고 [FEM 생성]을 누르세요.\r\n");
   });
  });
 }
 void Post(Action a){if(!IsDisposed&&IsHandleCreated)BeginInvoke(a);}
 protected override void OnFormClosing(FormClosingEventArgs e){if(busy){e.Cancel=true;status.Text="현재 실행이 끝나면 닫을 수 있습니다.";}base.OnFormClosing(e);}
}
}
