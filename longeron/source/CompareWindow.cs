using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace Longeron {
partial class MainWindow {
 SceneView after,quads,splitBodies;
 Button preview,fit;
 Button[] modes;
 CheckBox pins;
 Label gestures;
 LinkLabel splitFile;
 int mode=1;
 CompareBook live;
 readonly List<ComparePart> published=new List<ComparePart>();
 bool following,refreshing;
 string selectedSource="";
 string info="",meshInfo="",splitInfo="";
 void ComparisonControls(){
  loadReview=Btn(right,"비교 열기",630,12,100,34,OpenReview);
  scene=Choice(right,new[]{"입력 파일 선택"},155,16,440,0);
  scene.DropDownWidth=510;
  scene.SelectedIndexChanged+=(s,e)=>{if(!refreshing)ShowScene();};
  scene.SelectionChangeCommitted+=(s,e)=>following=false;
  modes=new[]{Btn(right,"전후 비교",18,56,84,31,()=>Mode(0)),Btn(right,"입력",106,56,54,31,()=>Mode(1)),
    Btn(right,"출력",164,56,54,31,()=>Mode(2)),Btn(right,"분할 바디",222,56,84,31,()=>Mode(3)),
    Btn(right,"QUAD",310,56,62,31,()=>Mode(4))};
  pins=Flag(right,"위치 표시",58,true,382,86);
  pins.CheckedChanged+=(s,e)=>{view.ShowMarks=pins.Checked;view.Invalidate();};
  fit=Btn(right,"맞춤",480,56,58,31,()=>view.ResetView());
  view=Add(right,new SceneView(),18,98,715,350);
  after=Add(right,new SceneView{Eye=view.Eye,OutputSide=true},18,98,715,350);
  splitBodies=Add(right,new SceneView{Eye=view.Eye,OutputSide=true},18,98,715,350);
  quads=Add(right,new SceneView{Eye=view.Eye,OutputSide=true},18,98,715,350);
  var panes=new[]{view,after,splitBodies,quads};
  view.Eye.Changed=()=>{foreach(var pane in panes)if(pane.Visible)pane.Invalidate();};
  gestures=TextAt(right,"왼쪽 드래그 회전     ·     오른쪽 드래그 이동     ·     휠 확대     ·     두 번 클릭 맞춤",18,440,715,24,false,8);
  stats=TextAt(right,"",18,410,715,30,true,9);stats.AutoEllipsis=true;
  splitFile=Add(right,new LinkLabel{Text="분할 파일 위치 열기",Font=F(8.5f,true),LinkColor=teal,
   TextAlign=ContentAlignment.MiddleRight,Visible=false},600,410,120,26);
  splitFile.LinkClicked+=(s,e)=>RevealSplit();
 }
 void RevealSplit(){
  string path=splitFile.Tag as string;
  if(!File.Exists(path)){MessageBox.Show(this,"저장한 분할 PRT를 찾을 수 없습니다.","분할 파일 확인");return;}
  // Select the actual published name, including any collision suffix.
  try{
   string explorer=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),"explorer.exe");
   Process.Start(new ProcessStartInfo(explorer,"/select,\""+Path.GetFullPath(path)+"\""){UseShellExecute=false});
  }
  catch(Exception ex){MessageBox.Show(this,ex.Message,"분할 파일 위치 열기");}
 }
 void PlaceViews(){
  int w=right.Width-36,h=right.Height-353;
  bool stacked=mode==0&&splitBodies.HasData;
  bool showSplit=stacked||mode==3;
  int span=mode==0?(w-8)/2:w;
  int upper=stacked?h*2/5+20:h;
  view.Visible=mode==0||mode==1;after.Visible=mode==0||mode==2;splitBodies.Visible=showSplit;quads.Visible=mode==4;
  view.Peer=mode==0?after:null;after.Peer=mode==0?view:null;
  view.Compact=after.Compact=splitBodies.Compact=stacked;
  view.SetBounds(18,98,span,upper);after.SetBounds(mode==0?18+span+8:18,98,span,upper);
  int offset=stacked?upper+8:0;
  splitBodies.SetBounds(18,98+offset,w,h-offset);quads.SetBounds(18,98,w,h);
  splitFile.Visible=showSplit;
  splitFile.SetBounds(right.Width-18-splitFile.Width,98+h,splitFile.Width,26);
  stats.SetBounds(18,98+h,showSplit?w-splitFile.Width-8:w,26);
  view.Eye.Changed();
 }
 void Mode(int next){
  modes[0].Enabled=view.HasData&&after.HasData;modes[1].Enabled=view.HasData;
  modes[2].Enabled=after.HasData;modes[3].Enabled=splitBodies.HasData;modes[4].Enabled=quads.HasData;
  mode=modes[next].Enabled?next:Array.FindIndex(modes,b=>b.Enabled);
  fit.Enabled=mode>=0;
  if(mode<0)mode=1;
  for(int i=0;i<modes.Length;i++){
   bool on=mode==i&&modes[i].Enabled;
   modes[i].BackColor=on?ink:Color.White;modes[i].ForeColor=on?Color.White:ink;
  }
  pins.Enabled=view.PinCount>0&&(mode==0||mode==1);
  stats.Text=mode==4?meshInfo:(mode==3||mode==0&&splitBodies.HasData)?splitInfo:info;
  PlaceViews();
 }
 void ClearViews(string msg){
  view.LoadScene(null,null,null,msg);
  after.LoadScene(null,null,null,"");splitBodies.LoadScene(null,null,null,"");quads.LoadScene(null,null,null,"");
  splitFile.Tag=null;splitFile.AccessibleDescription="";
  info=meshInfo=splitInfo="";Mode(1);
 }
 void ShowAsset(SceneView pane,ReviewScene data,string title){
  if(data==null)return;
  try{pane.LoadReview(data);pane.Label=title+(pane.Label.Contains("5,000")?"   ·   5,000개 표시":"");}
  catch(Exception e){log.AppendText(title+"  "+e.Message+"\r\n");}
 }
 static bool HasSplit(RailPart p){
  return p.SplitBodies!=null&&p.SplitBodies.Count>0&&!string.IsNullOrWhiteSpace(p.SplitPrt);
 }
 void ShowScene(bool compare=false){
  int i=scene.SelectedIndex;if(i<0||refreshing)return;
  var item=scene.SelectedItem as ComparePart;
  var part=item==null?scene.SelectedItem as RailPart:item.Rail;
  string key=item!=null?item.Source:part!=null?part.Master:"";
  if(key!=selectedSource)view.ResetView();
  selectedSource=key;
  ClearViews("");
  if(item!=null){
   ShowAsset(view,item.Before,"입력 형상   ·   "+item.Name);
   if(part==null){
    string title=item.Same?"변경 없음":item.State=="partial"?"일부 처리":"형상 처리 후";
    ShowAsset(after,item.After,"출력 형상   ·   "+title);
    string state=item.Preview?"입력 미리보기":item.Draft?"출력 대기 중":item.Same?"변경 없음":item.State=="partial"?"일부 처리":
     item.State=="error"?"저장 실패":item.State=="stopped"?"중지":!after.HasData?"출력 형상 없음":!view.HasData?"입력 형상 없음":"형상 처리";
    info=state+"      /      "+item.Summary;
    if(!item.Draft&&!item.Preview&&(item.State=="error"||!after.HasData||!view.HasData||item.Summary.Contains("경고")))
     log.AppendText(item.Name+"   "+item.Message+"\r\n");
   }
  }
  if(part!=null){
   var meshPart=part;
   // FEM reads the saved _i.prt and does not own the original orientation or protected-face marks.
   if(!string.IsNullOrWhiteSpace(part.Fem))
    part=ReadyParts().FirstOrDefault(p=>ComparePart.Matches(p.Prt,meshPart.Prt))??part;
   if(item!=null&&!view.HasData){
    var original=choices.FirstOrDefault(c=>c.Available&&ComparePart.Matches(c.Source,item.Source));
    if(original!=null&&original.Preview!=null&&original.Preview.Before!=item.Before)
     ShowAsset(view,original.Preview.Before,"입력 형상   ·   "+original.Name);
   }
   // The 3.7 preview precedes step removal and splitting. Show the final shell here.
   if(!part.Ready&&HasSplit(part)){
    // A successful solid readback can precede a failed shell save.
    // Never present the draft shell as an available _i.prt.
    info="분할 바디만 저장   ·   FEM 생성 불가";
   }else if(part.Idealized!=null&&part.Idealized.Count>0){
    after.LoadScene(part.Orientation,part.Idealized,null,"이상화   ·   "+Path.GetFileName(part.Prt));
    after.ShowKept(part.Orientation,part.KeptSteps);
    info="셸 면 "+part.Idealized.Sum(s=>s.Faces.Count)+"개   /   "+part.ReferenceSummary+
         (part.KeptSteps.Count>0?"   /   보존 "+part.KeptSteps.Count+"곳 · 검증 보고서 참조":"");
   }else{
    ShowAsset(after,item==null?null:item.After,"분할 전 형상");
    info="분할 형상 표시 자료 없음   ·   "+part.Note;
   }
   view.Align(part.Orientation);after.Align(part.Orientation);
   if(HasSplit(part)){
    splitBodies.LoadSplit(part.Orientation,part.SplitBodies,"분할 바디   ·   "+Path.GetFileName(part.SplitPrt));
    splitFile.Tag=part.SplitPrt;splitFile.AccessibleDescription=part.SplitPrt;
    splitInfo="단차 채움 "+part.MergedSteps+"곳   /   원본 면 "+part.OriginalFaces+"개   /   분할 바디 "+
     part.SplitBodies.Count+"개"+(part.Ready?"":"   ·   셸 미저장");
   }
   if(!string.IsNullOrWhiteSpace(meshPart.Fem))try{
    quads.LoadScene(part.Orientation,null,meshPart.Display(),"QUAD   ·   "+Path.GetFileName(meshPart.Fem));
    meshInfo=meshPart.Note+"   /   "+meshPart.Reason;
   }catch(Exception ex){log.AppendText(ex.Message+"\r\n");}
  }
  if(!view.HasData&&!after.HasData&&!splitBodies.HasData&&!quads.HasData)view.LoadScene(null,null,null,"비교 파일을 확인하세요");
  bool splitOnly=splitBodies.HasData&&(!view.HasData||!after.HasData);
  Mode(quads.HasData&&!compare?4:splitOnly?3:0);
 }
 void FillResults(){
  bool femResult=active.Cfg!=null&&active.Cfg.CleanupMode==Settings.FemOnly;
  var entries=new List<ComparePart>();
  try{if(!femResult)entries=CompareBook.Final(active.ReviewIndex);}
  catch(Exception e){log.AppendText("비교 목록 오류 • "+e.Message+"\r\n");}
  var rows=new List<object>();
  foreach(var part in active.Parts.Where(p=>p.Ready||(!femResult&&HasSplit(p)))){
   if(femResult){
    var pair=published.FirstOrDefault(c=>ComparePart.Matches(c.Rail.Prt,part.Prt));
    if(pair==null)rows.Add(part);
    else{pair.Rail=part;rows.Add(pair);}
    continue;
   }
   var match=entries.FirstOrDefault(c=>c.Rail==null&&ComparePart.Matches(c.Source,part.Master));
   if(match==null)match=new ComparePart{Id=part.Id,Name=Path.GetFileName(part.Master),Source=part.Master};
   match.Rail=part;published.Add(match);rows.Add(match);
  }
  if(!femResult)rows.AddRange(entries.Where(c=>c.Rail==null));
  int chosen=0;
  if(!following){
   int prior=rows.FindIndex(o=>o is ComparePart&&ComparePart.Matches(((ComparePart)o).Source,selectedSource));
   if(prior>=0)chosen=prior;
  }
  ReplaceScenes(rows,chosen);
 }
 void ReplaceScenes(IEnumerable<object> rows,int chosen,bool compare=false){
  refreshing=true;scene.BeginUpdate();
  try{
   scene.Items.Clear();
   foreach(var item in rows)scene.Items.Add(item);
   if(scene.Items.Count>0)scene.SelectedIndex=Math.Min(chosen,scene.Items.Count-1);
  }finally{scene.EndUpdate();refreshing=false;}
  scene.Enabled=scene.Visible=scene.Items.Count>0;
  if(scene.Enabled)ShowScene(compare);else ClearViews("");
 }
 void LivePreview(){
  if(active==null||string.IsNullOrEmpty(active.Dir))return;
  try{
   if(live==null){
    var note=active.PathOf("job.json.live");
    if(!File.Exists(note)||new FileInfo(note).Length>32768)return;
    var index=File.ReadAllText(note);
    string root=active.PathOf("idealizer")+Path.DirectorySeparatorChar;
    if(!Path.GetFullPath(index).StartsWith(root,StringComparison.OrdinalIgnoreCase)||Path.GetFileName(index)!="review.nxcmp")return;
    live=new CompareBook(index);
   }
   var changed=live.Read();
   if(changed==null)return;
   if(reading){StreamCatalog();return;}
   var old=scene.SelectedItem as ComparePart;
   bool follow=following||old==null;
   var rows=live.Rows.Values.ToList();
   int pos=rows.FindIndex(p=>p.Id==(follow?changed.Id:old.Id));
   bool redraw=pos<0||old==null||!ReferenceEquals(old,rows[pos]);
   if(redraw)ReplaceScenes(rows,Math.Max(0,pos));
   else{
    refreshing=true;
    try{
     scene.BeginUpdate();scene.Items.Clear();scene.Items.AddRange(rows.ToArray());scene.SelectedIndex=pos;
    }finally{scene.EndUpdate();refreshing=false;}
   }
  }catch(IOException){}catch(UnauthorizedAccessException){}
  catch(Exception e){if(live!=null)log.AppendText("미리보기 확인   "+e.Message+"\r\n");live=null;}
 }
 void OpenReview(){
  using(var picker=new OpenFileDialog{Filter="NX ASSY 3.7 비교 자료|*.nxcmp",CheckFileExists=true,RestoreDirectory=true}){
   if(picker.ShowDialog()!=DialogResult.OK)return;
   try{
    var rows=CompareBook.Final(picker.FileName);
    G.Require(rows.Count>0,"완료된 3.7 형상이 없습니다. 같은 폴더의 .a 및 .b 파일을 확인하세요.");
    selectedSource="";ReplaceScenes(rows,0);
    log.AppendText("\r\n3.7 비교 자료   "+picker.FileName+"\r\n");
    status.Text="외부 3.7 비교   ·   "+rows.Count+"개 부품";
    open.Enabled=report.Enabled=false;
   }catch(Exception ex){MessageBox.Show(ex.Message,"비교 자료 확인");}
  }
 }
}
}
