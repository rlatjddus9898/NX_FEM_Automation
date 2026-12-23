using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Drawing;
using System.Threading;
using System.Windows.Forms;
namespace Longeron {
partial class SceneView {
 internal void MatchOrientation(SceneView basis){
  if(basis!=null&&basis.HasData){a=basis.a;d=basis.d;n=basis.n;}
  else if(HasData){
   var points=polys.SelectMany(t=>t.P).ToList();
   var span=new V(points.Max(t=>t.X)-points.Min(t=>t.X),points.Max(t=>t.Y)-points.Min(t=>t.Y),points.Max(t=>t.Z)-points.Min(t=>t.Z));
   a=span.X>=Math.Max(span.Y,span.Z)?new V(1,0,0):span.Y>=span.Z?new V(0,1,0):new V(0,0,1);
   d=(Math.Abs(a.Z)>.94?new V(0,1,0):new V(0,0,1)).Cross(a).Unit;n=a.Cross(d).Unit;
  }
  Invalidate();
 }
 internal string ShowQuads(string file,string title){
  LoadScene(null,null,null,title);
  using(var fs=File.OpenRead(file))using(var r=new BinaryReader(fs)){
   G.Require(new string(r.ReadChars(4))=="RPQ3","미리보기 형식 확인");
   int count=r.ReadInt32(),nodes=r.ReadInt32(),mates=r.ReadInt32();
   V axis=PointFrom(r);
   G.Require(count>0&&nodes>=4&&mates>=0&&fs.Length==40L+117L*count,"QUAD4 데이터 길이 오류");
   V lo=new V(1e100,1e100,1e100),hi=-lo;
   for(int i=0;i<count;i++){
    uint eid=r.ReadUInt32();byte group=r.ReadByte();
    G.Require(eid>0&&group<4,"FEM 요소 식별 오류");
    for(int j=0;j<4;j++)r.ReadUInt32();
    var pts=new V[4];
    for(int j=0;j<4;j++){
     V p=PointFrom(r);pts[j]=p;
     lo=new V(Math.Min(lo.X,p.X),Math.Min(lo.Y,p.Y),Math.Min(lo.Z,p.Z));
     hi=new V(Math.Max(hi.X,p.X),Math.Max(hi.Y,p.Y),Math.Max(hi.Z,p.Z));
    }
    polys.Add(new Tile{P=pts,Group=group});
   }
   if(axis.Len<.5){
    V span=hi-lo;
    axis=span.X>=Math.Max(span.Y,span.Z)?new V(1,0,0):span.Y>=span.Z?new V(0,1,0):new V(0,0,1);
   }
   a=axis.Unit;V v=Math.Abs(a.Z)>.94?new V(0,1,0):new V(0,0,1);
   d=v.Cross(a).Unit;n=a.Cross(d).Unit;pivot=(lo+hi)*.5;
   IsMesh=true;ResetView();Invalidate();
   return String.Format("QUAD4   {0:N0}개      절점   {1:N0}개      Mesh Mating   {2:N0}개",count,nodes,mates);
  }
 }
 static V PointFrom(BinaryReader r){
  V p=new V(r.ReadDouble(),r.ReadDouble(),r.ReadDouble());
  G.Require(!Double.IsNaN(p.Len)&&!Double.IsInfinity(p.Len),"절점 좌표 오류");return p;
 }
}
partial class MainWindow {
 sealed class FemRow {
  internal string Cad,Dest,SplitResult,SplitInfo,Image,Failure,State="대기";
  internal long Stamp,ShapeStamp;
  internal string Shape,ShapePath,SourcePath,ShapeError;
  internal string Design{get{return SourcePath??Cad;}}
  public override string ToString(){return State+"    "+Path.GetFileName(Cad??Dest);}
 }
 TabControl stages;
 CheckedListBox railJobs;
 SceneView femScene,designScene;
 TextBox femLog;
 Label stageStatus,summary,location;
 Button splitSelected,splitAll,copyFailure,generate,allFem,addCad,loadFem,showNx,readSaved,folderButton;
 ProgressBar progress;
 Panel bar,leftFem,rightFem;
 bool changingPage;
 string scope="";
 FemRow FocusRow {get{return railJobs.SelectedItem as FemRow;}}
 void InstallStages(){
  stages=new TabControl{Dock=DockStyle.Fill,Font=F(10,true),SizeMode=TabSizeMode.Fixed,ItemSize=new Size(178,33)};
  var first=new TabPage("이상화"){BackColor=paper,Padding=Padding.Empty,Font=F(9)};
  var second=new TabPage("FEM 설정 및 결과"){BackColor=paper,Padding=Padding.Empty,Font=F(9)};
  first.Controls.AddRange(new Control[]{top,left,right});
  stages.TabPages.Add(first);stages.TabPages.Add(second);InstallProperties();
  Controls.Add(stages);
  bar=Add(second,new Panel{BackColor=ink},0,0,1080,56);
  TextAt(bar,"RailPlane   /   2D FEM",18,5,233,46,true,13).ForeColor=Color.White;
  TextAt(bar,"Space Systems Thermal    ·    mm",253,5,295,46,true,10).ForeColor=Color.FromArgb(130,223,215);
  stageStatus=TextAt(bar,"I_PRT 선택 대기",555,5,340,46,true);
  stageStatus.ForeColor=Color.White;stageStatus.AutoEllipsis=true;stageStatus.TextAlign=ContentAlignment.MiddleRight;
  var back=Btn(bar,"←  이상화",923,10,125,36,()=>stages.SelectedIndex=0,true);
  leftFem=Add(second,new Panel{BackColor=Color.White},12,68,334,560);
  TextAt(leftFem,"이상화 부품",16,9,130,33,true,11);
  addCad=Btn(leftFem,"+ I_PRT 추가",175,12,142,33,()=>PickFilesForMesh(false));
  railJobs=Add(leftFem,new CheckedListBox{Font=F(9),CheckOnClick=true,HorizontalScrollbar=true,IntegralHeight=false,BorderStyle=BorderStyle.None,BackColor=paper,ForeColor=ink},16,57,302,205);
  railJobs.SelectedIndexChanged+=(s,e)=>DisplayRow();
  location=TextAt(leftFem,"",16,266,302,41);location.AutoEllipsis=true;
  var meshLabel=TextAt(leftFem,"QUAD 크기 (mm)",16,323,162,29,true);
  var hint=TextAt(leftFem,"",16,394,302,25,false,8.5f);
  Action guide=()=>hint.Text=splitCopy.Checked?"① 저장 → ② 입력    *_i_split.prt":"① 저장 → ② 입력    *_i.prt";
  splitCopy.CheckedChanged+=(o,e)=>guide();guide();
  splitSelected=Btn(leftFem,"① 선택 Split",16,390,146,37,()=>StartRows(false,true),true);
  splitAll=Btn(leftFem,"① 전체 Split",172,390,146,37,()=>StartRows(true,true),true);
  splitSelected.BackColor=splitAll.BackColor=green;
  generate=Btn(leftFem,"② 선택 FEM 생성",16,435,146,40,()=>StartRows(false),true);
  allFem=Btn(leftFem,"② 전체 FEM 생성",172,435,146,40,()=>StartRows(true),true);
  allFem.BackColor=Color.FromArgb(16,107,169);
  tips.SetToolTip(splitSelected,"체크한 I_PRT 분할 및 저장 후 재검증. FEM은 만들지 않습니다.");
  tips.SetToolTip(generate,"이미 분할된 PRT를 사용합니다. 추가 Split은 실행하지 않습니다.");
  loadFem=Btn(leftFem,"기존 FEM 보기",16,487,146,36,()=>PickFilesForMesh(true));
  folderButton=Btn(leftFem,"결과 폴더",172,487,146,36,()=>{if(FocusRow!=null)Launch(Path.GetDirectoryName(FocusRow.Dest));});
  rightFem=Add(second,new Panel{BackColor=Color.White},358,68,700,560);
  summary=TextAt(rightFem,"저장된 QUAD4 메시",15,10,380,36,true,10);summary.AutoEllipsis=true;
  var fit=Btn(rightFem,"화면 맞춤",390,10,92,33,()=>femScene.ResetView());
  readSaved=Btn(rightFem,"다시 읽기",490,10,91,33,()=>ReadRow(FocusRow));
  showNx=Btn(rightFem,"NX로 열기",590,10,93,33,()=>{var row=FocusRow;if(row==null)return;
   string open=UseSplit(row)?row.SplitResult:row.Dest;if(File.Exists(open))Launch(open);
  });
  designScene=Add(rightFem,new SceneView{AccessibleName="이상화 PRT",ShowMarks=false,Font=F(9)},14,54,328,323);
  femScene=Add(rightFem,new SceneView{AccessibleName="FEM",Eye=designScene.Eye,OutputSide=true,Font=F(9)},352,54,328,323);
  designScene.Peer=femScene;femScene.Peer=designScene;
  designScene.Eye.Changed=()=>{designScene.Invalidate();femScene.Invalidate();};
  tips.SetToolTip(fit,"두 창의 방향과 배율을 함께 초기화합니다.");
  shapeDelay.Tick+=(o,e)=>{shapeDelay.Stop();QueueShape();};
  Disposed+=(o,e)=>shapeDelay.Dispose();
  var journal=TextAt(rightFem,"실행 기록",15,389,108,29,true,10);
  copyFailure=Btn(rightFem,"오류 복사",579,388,91,30,()=>{
   var row=FocusRow;
   if(row==null||String.IsNullOrEmpty(row.Failure))return;
   try{
    Clipboard.SetText(row.Failure,TextDataFormat.UnicodeText);
    if(Clipboard.GetText(TextDataFormat.UnicodeText).Replace("\r","")==row.Failure.Replace("\r","")){
     stageStatus.Text="선택한 부품의 오류를 복사했습니다.";return;
    }
   }catch(System.Runtime.InteropServices.ExternalException){}catch(System.Threading.ThreadStateException){}
   int start=femLog.Text.LastIndexOf(row.Failure,StringComparison.Ordinal);
   if(start<0){start=femLog.TextLength;femLog.AppendText(row.Failure+Environment.NewLine);}
   femLog.Focus();femLog.Select(start,row.Failure.Length);femLog.ScrollToCaret();
   stageStatus.Text="오류를 선택했습니다. Ctrl+C로 복사하세요.";
  });
  copyFailure.Enabled=false;
  progress=Add(rightFem,new ProgressBar(),123,394,548,12);
  femLog=Add(rightFem,new TextBox{Multiline=true,ReadOnly=true,BorderStyle=BorderStyle.None,BackColor=paper,ForeColor=ink,Font=F(9),ScrollBars=ScrollBars.Vertical},14,420,670,127);
  Action layout=()=>{
   int w=second.ClientSize.Width,h=second.ClientSize.Height-80;
   if(w<660||h<380)return;
   bar.Width=w;back.Left=w-141;stageStatus.Width=Math.Max(10,back.Left-572);
   leftFem.Height=h;rightFem.Size=new Size(w-370,h);
   railJobs.Height=h-371;location.Top=h-311;meshLabel.Top=h-262;
   if(meshSizeBox.Parent==leftFem){meshSizeBox.SetBounds(171,h-262,146,30);splitCopy.SetBounds(15,h-230,297,26);}
   hint.Top=h-204;splitSelected.Top=splitAll.Top=h-164;generate.Top=allFem.Top=h-118;loadFem.Top=folderButton.Top=h-61;
   int b=rightFem.Width;
   showNx.Left=b-108;readSaved.Left=b-207;fit.Left=b-306;summary.Width=b-326;
   int span=(b-38)/2;
   designScene.SetBounds(14,54,span,h-210);femScene.SetBounds(24+span,54,span,h-210);journal.Top=h-151;
   copyFailure.SetBounds(b-108,h-152,93,30);progress.SetBounds(123,h-142,Math.Max(1,b-248),12);femLog.SetBounds(14,h-117,b-28,103);
  };
  second.Resize+=(o,e)=>layout();
  stages.Selecting+=(o,e)=>{if(busy)e.Cancel=true;};
  stages.SelectedIndexChanged+=(o,e)=>{
   if(changingPage)return;
   changingPage=true;
   try{
    bool on=stages.SelectedIndex==1;
    AllowDrop=stages.SelectedIndex==0;
    if(stages.SelectedIndex==2)return;
    if(on){
     readInput.Stop();leftFem.Controls.Add(meshSizeBox);leftFem.Controls.Add(splitCopy);
     splitCopy.BackColor=Color.White;splitCopy.ForeColor=ink;
     SyncScope();layout();DisplayRow();
    }else{
     top.Controls.Add(meshSizeBox);top.Controls.Add(splitCopy);
     meshSizeBox.SetBounds(395,15,86,28);splitCopy.SetBounds(500,12,137,31);
     splitCopy.BackColor=ink;splitCopy.ForeColor=Color.White;
     Arrange();SetMode();
    }
   }finally{changingPage=false;}
  };
  first.Resize+=(s,e)=>Arrange();
  DisplayRow();layout();
 }
 void SyncScope(){
  if(!String.Equals(scope,InputPath(),StringComparison.OrdinalIgnoreCase)){
   scope=InputPath();railJobs.Items.Clear();femLog.Clear();stageStatus.Text="I_PRT 선택 대기";
  }
  if(idealized==null||idealized.Cfg==null||!String.Equals(idealized.Cfg.Input,scope,StringComparison.OrdinalIgnoreCase))return;
  foreach(var p in idealized.Parts)if(p.Ready&&File.Exists(p.Prt)&&p.Prt.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase))AddRow(p.Prt,null);
 }
 void ImportResults(){
  SyncScope();
  for(int i=0;i<railJobs.Items.Count;i++){
   var row=(FemRow)railJobs.Items[i];
   bool fresh=idealized.Parts.Any(p=>p.Ready&&String.Equals(p.Prt,row.Cad,StringComparison.OrdinalIgnoreCase));
   if(fresh){row.SplitResult=row.SplitInfo=null;row.SourcePath=row.ShapeError=row.Shape=row.Failure=null;row.Image=null;row.State="대기";UseReview(row);railJobs.Items[i]=row;}
   railJobs.SetItemChecked(i,fresh);
  }
 }
 FemRow AddRow(string cad,string dest){
  dest=dest??Path.ChangeExtension(cad,".fem");
  var row=railJobs.Items.Cast<FemRow>().FirstOrDefault(x=>String.Equals(x.Dest,dest,StringComparison.OrdinalIgnoreCase));
  if(row==null){
   row=new FemRow{Cad=cad,Dest=dest,State=File.Exists(dest)?"저장됨":"대기"};
   railJobs.Items.Add(row,cad!=null);
  }else if(cad!=null)row.Cad=cad;
  if(cad!=null&&row.SourcePath==null&&row.Shape==null&&row.ShapeError==null)UseReview(row);
  if(railJobs.SelectedIndex<0)railJobs.SelectedIndex=0;
  return row;
 }
 void RefreshRow(FemRow row,string state){
  int i=railJobs.Items.IndexOf(row);if(i<0)return;
  row.State=state;bool was=railJobs.GetItemChecked(i);railJobs.Items[i]=row;
  railJobs.SetItemChecked(i,was);railJobs.SelectedIndex=i;DisplayRow();
 }
 bool UseSplit(FemRow row){return row!=null&&row.Image==null&&File.Exists(row.SplitResult)&&row.State!="처리 중";}
 void DisplayRow(){
  var row=FocusRow;
  shapeDelay.Stop();
  if(row!=shownRow){designScene.ResetView();shownRow=row;}
  ShowDesign(row);
  bool has=row!=null&&File.Exists(row.Dest);
  readSaved.Enabled=!busy&&has;showNx.Enabled=!busy&&(UseSplit(row)||has);
  showNx.Text=UseSplit(row)?"Split 열기":"NX로 열기";folderButton.Enabled=row!=null;
  summary.Text="이상화 PRT  →  QUAD4 메시";
  tips.SetToolTip(summary,"");
  copyFailure.Enabled=row!=null&&!String.IsNullOrEmpty(row.Failure);
  string text="생성하거나 불러온 FEM이 여기에 표시됩니다.";
  if(row!=null){
   location.Text=Path.GetDirectoryName(row.Dest);tips.SetToolTip(location,row.Dest);
   text=has?"저장된 FEM은 [다시 읽기]로 확인하세요.":"① Split 후 ② FEM 생성을 실행하세요.";
   if(row.State=="Split 완료"){
    summary.Text=row.SplitInfo;tips.SetToolTip(summary,row.SplitResult);
    text="분할본 저장 및 검증 완료 · ② FEM 생성을 실행하세요.";
   }
   if(row.State.EndsWith("실패")&&!String.IsNullOrEmpty(row.Failure)){
    var lines=row.Failure.Split(new[]{'\r','\n'},StringSplitOptions.RemoveEmptyEntries);
    string why=lines.FirstOrDefault(x=>x.Contains("실패 단계"))??lines.FirstOrDefault()??"실패";
    var code=System.Text.RegularExpressions.Regex.Match(row.Failure,@"(?:NX\s*|ErrorCode\s*[=:]\s*)([0-9]{3,8})\b");
    if(code.Success&&!why.Contains(code.Groups[1].Value))why="NX "+code.Groups[1].Value+" · "+why;
    if(!why.StartsWith(row.State))why=row.State+" · "+why;summary.Text=why;tips.SetToolTip(summary,row.Failure);
    text="실패 · 실행 기록 또는 [오류 복사]로 확인하세요.";
   }
   if(row.State=="처리 중")text="NX 처리 중";
   if(has&&row.Image!=null&&File.Exists(row.Image)){
    try{
     if(File.GetLastWriteTimeUtc(row.Dest).Ticks==row.Stamp){
      summary.Text=femScene.ShowQuads(row.Image,Path.GetFileName(row.Dest));
      designScene.MatchOrientation(femScene);tips.SetToolTip(summary,summary.Text);return;
     }
    }catch(Exception ex){text=ex.Message;}
   }
  }else location.Text="";
  femScene.LoadScene(null,null,null,text);
  if(designScene.HasData)designScene.MatchOrientation(null);
 }
 readonly object previewLock=new object();
 readonly System.Windows.Forms.Timer shapeDelay=new System.Windows.Forms.Timer{Interval=280};
 FemRow shownRow;
 volatile int shapeRevision;
 static long ShapeTime(string file){
  try{return File.Exists(file)?File.GetLastWriteTimeUtc(file).Ticks:0;}catch(Exception){return 0;}
 }
 void UseReview(FemRow row){
  if(idealized==null)return;
  var pair=published.FirstOrDefault(p=>p.Rail!=null&&ComparePart.Matches(p.Rail.Prt,row.Cad)&&p.After!=null&&!p.Preview);
  if(pair==null||!File.Exists(pair.After.MeshFile))return;
  row.ShapePath=row.Cad;row.Shape=pair.After.MeshFile;row.ShapeStamp=ShapeTime(row.Cad);
 }
 static string ReadShape(FemRow row,string file,long stamp,string exe,out string error){
  error=null;
  try{
   if(stamp==0)throw new FileNotFoundException("I_PRT 파일을 확인하세요.");
   if(row.ShapeStamp==stamp&&ComparePart.Matches(row.ShapePath,file)&&File.Exists(row.Shape))return row.Shape;
   if(!File.Exists(exe))throw new FileNotFoundException("NX 실행기를 지정하세요.");
   var result=Job.PreviewSolid(exe,file);
   if(stamp!=ShapeTime(file))throw new IOException("미리보기 중 PRT가 변경됐습니다.");
   return result;
  }catch(Exception ex){error=ex.Message;return null;}
 }
 void ShowDesign(FemRow row){
  shapeRevision++;
  var path=row==null?null:row.Design;
  string text="이상화 부품을 선택하세요.";
  tips.SetToolTip(designScene,path??"");tips.SetToolTip(femScene,row==null?"":row.Dest);
  if(!String.IsNullOrEmpty(path)){
   long stamp=ShapeTime(path);
   if(stamp!=0&&stamp==row.ShapeStamp&&ComparePart.Matches(path,row.ShapePath)&&File.Exists(row.Shape)){
    try{
     designScene.LoadReview(new ReviewScene{Title=Path.GetFileName(path),MeshFile=row.Shape});
     return;
    }catch(Exception ex){row.Shape=null;row.ShapeError=ex.Message;}
   }
   text=stamp==0?"PRT 파일을 찾을 수 없습니다.":row.ShapeError==null?"이상화 PRT 읽는 중":"PRT 표시 실패 · 실행 기록 확인";
   if(stamp!=0&&row.ShapeError==null&&!busy&&stages.SelectedIndex==1)shapeDelay.Start();
  }else if(row!=null)text=row.State=="처리 중"?"연결 PRT 확인 중":"연결 PRT 정보 없음";
  designScene.LoadScene(null,null,null,text);
 }
 void QueueShape(){
  var row=FocusRow;
  if(row==null||busy||stages.SelectedIndex!=1||String.IsNullOrEmpty(row.Design))return;
  int ticket=shapeRevision;
  string path=row.Design,exe=File.Exists(runner)?runner:Job.GuessRunner();
  long stamp=ShapeTime(path);
  ThreadPool.QueueUserWorkItem(delegate{
   string asset,error;
   lock(previewLock){
    if(ticket!=shapeRevision||busy)return;
    asset=ReadShape(row,path,stamp,exe,out error);
   }
   Post(()=>{
    if(busy||ticket!=shapeRevision||row!=FocusRow||row.Design!=path)return;
    row.Shape=asset;row.ShapeStamp=stamp;row.ShapePath=path;row.ShapeError=error;
    if(error!=null)femLog.AppendText("PRT 표시 · "+error+Environment.NewLine);
    DisplayRow();
   });
  });
 }

 void PickThermal(){
  if(busy)return;
  stages.SelectedIndex=1;
  if(stages.SelectedIndex!=1)return;
  if(railJobs.Items.Count==0)PickFilesForMesh(false);
  else stageStatus.Text="① Split   →   ② FEM 생성";
 }
 void PickFilesForMesh(bool saved){
  if(busy)return;
  using(var dlg=new OpenFileDialog{Title=saved?"기존 Thermal FEM 보기":"I_PRT 추가",Filter=saved?"Space Systems Thermal|*.fem":"이상화 PRT|*_i.prt",Multiselect=true,CheckFileExists=true,RestoreDirectory=true}){
   if(idealized!=null&&Directory.Exists(idealized.OutputDir))dlg.InitialDirectory=idealized.OutputDir;
   if(dlg.ShowDialog(this)!=DialogResult.OK)return;
   var rows=dlg.FileNames.Select(p=>saved?AddRow(null,p):AddRow(p,null)).Distinct().ToArray();
   if(saved)StartFem(rows,true);
   else{foreach(var row in rows)railJobs.SetItemChecked(railJobs.Items.IndexOf(row),true);railJobs.SelectedItem=rows[0];DisplayRow();}
  }
 }
 void ReadRow(FemRow row){if(row!=null&&File.Exists(row.Dest))StartFem(new[]{row},true);}
 void StartRows(bool all,bool splitOnly=false){
  var rows=railJobs.Items.Cast<FemRow>().Where(x=>x.Cad!=null&&(all||railJobs.CheckedItems.Contains(x))).ToArray();
  if(rows.Length==0){stageStatus.Text="I_PRT 선택 필요";femLog.AppendText("생성할 I_PRT를 추가하고 체크하세요.\r\n");return;}
  StartFem(rows,false,splitOnly);
 }
 void StartFem(FemRow[] rows,bool readOnly,bool splitOnly=false){
  if(busy||rows.Length==0||!FindRunner())return;
  string settings=null;
  try{if(!readOnly&&!splitOnly)settings=MaterialConfig();}
  catch(Exception ex){MessageBox.Show(this,ex.Message,"물성 설정");stages.SelectedIndex=2;return;}
  bool copy=splitCopy.Checked;double size=(double)meshSizeBox.Value;
  shapeDelay.Stop();readInput.Stop();busy=true;SetMode();FemEnabled(false);
  progress.Maximum=rows.Length;progress.Value=0;
  string task=readOnly?"FEM 읽기":splitOnly?"Split":"FEM";
  stageStatus.Text=task+" 실행 중";
  Action<string> write=msg=>Post(()=>{femLog.AppendText(msg+Environment.NewLine);if(msg.Length<140)stageStatus.Text=msg;});
  ThreadPool.QueueUserWorkItem(delegate{
   int count=0;
   foreach(var row in rows){
    string splitPath=readOnly?null:Job.SplitPath(row.Cad,copy);
    string preview=null,error=null,design=readOnly?null:splitOnly?row.Cad:splitPath,asset=null,issue=null;
    string splitInfo="Split 완료";
    var action=splitOnly?Job.RailStage.Split:Job.RailStage.Fem;
    write("──── "+task+" · "+Path.GetFileName(readOnly?row.Dest:row.Cad)+" ────");
    long stamp=0;
    Post(()=>{row.Image=null;row.Failure=null;row.SourcePath=readOnly?"":design;RefreshRow(row,"처리 중");});
    try{
     lock(previewLock){
      if(readOnly){
       preview=Job.ReadThermal(runner,row.Dest,write);
       var link=Path.Combine(Path.GetDirectoryName(preview),"cad-link.txt");
       design=File.Exists(link)?File.ReadAllText(link):"";
      }
      if(!String.IsNullOrEmpty(design)){
       stamp=ShapeTime(design);
       asset=ReadShape(row,design,stamp,runner,out issue);
       if(issue!=null)write("PRT 표시 · "+issue);
       if(!readOnly)Post(()=>{row.ShapePath=design;row.Shape=asset;row.ShapeStamp=stamp;row.ShapeError=issue;if(row==FocusRow)DisplayRow();});
      }else issue="연결된 PRT를 찾을 수 없습니다.";
      if(!readOnly)Job.SaveThermal(runner,row.Cad,msg=>{
        if(msg.StartsWith("OK Split "))splitInfo=msg;write(msg);
      },size,copy,path=>preview=path,settings,action);
     }
     if(!splitOnly&&!File.Exists(preview))throw new IOException("미리보기 파일 누락");
     count++;
    }catch(Exception ex){error=ex.Message;write(Path.GetFileName(row.Dest)+" · "+error);}
    long finalTime=ShapeTime(design);
    Post(()=>{
     row.SourcePath=design??"";row.ShapePath=design;row.Shape=asset;row.ShapeError=issue;row.ShapeStamp=finalTime;
     if(splitOnly&&error==null){row.SplitResult=splitPath;row.SplitInfo=splitInfo;}
     else if(error==null){row.Image=preview;row.Stamp=File.GetLastWriteTimeUtc(row.Dest).Ticks;}
     row.Failure=error;RefreshRow(row,error==null?(splitOnly?"Split 완료":"FEM 완료"):task+" 실패");progress.PerformStep();
    });
   }
   Post(()=>{busy=false;SetMode();FemEnabled(true);DisplayRow();stageStatus.Text=task+" 성공 "+count+" / "+rows.Length+"건";});
  });
 }
 void FemEnabled(bool enabled){
  progress.Step=1;
  splitSelected.Enabled=splitAll.Enabled=addCad.Enabled=loadFem.Enabled=generate.Enabled=allFem.Enabled=enabled;
  showNx.Enabled=readSaved.Enabled=enabled&&FocusRow!=null&&File.Exists(FocusRow.Dest);
 }
}
}
