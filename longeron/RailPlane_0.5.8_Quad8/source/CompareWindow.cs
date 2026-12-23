using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace Longeron {
partial class SceneView {
 // The reopened pre-split solid can have concave side faces. Clip ears
 // only for display so the depth renderer never paints across a recess.
 public void LoadUnsplit(Model model,List<Solid> bodies,string title){
  LoadScene(model,null,null,title);
  foreach(var face in bodies.SelectMany(b=>b.Faces)){
   var ring=new List<V>(face.P);
   V normal=face.N;
   Func<V,V,V,double> turn=(a,b,c)=>(b-a).Cross(c-a).Dot(normal);
   while(ring.Count>2){
    int count=ring.Count;
    for(int j=0;j<count;j++){
     V a=ring[(j+count-1)%count],b=ring[j],c=ring[(j+1)%count];
     double area=turn(a,b,c);
     if(Math.Abs(area)<1e-10&&(b-a).Dot(c-b)>=0){ring.RemoveAt(j);break;}
     if(area<=0||ring.Any(p=>!p.Equals(a)&&!p.Equals(b)&&!p.Equals(c)&&
        turn(a,b,p)>=-1e-10&&turn(b,c,p)>=-1e-10&&turn(c,a,p)>=-1e-10))continue;
     polys.Add(new Tile{Normal=normal,P=new[]{a,b,c}});
     ring.RemoveAt(j);break;
    }
    // Fall back to the complete polygon view if the tessellation is ambiguous.
    if(ring.Count==count){LoadScene(model,bodies,null,title);return;}
   }
  }
  if(HasData)pivot=V.Avg(polys.SelectMany(p=>p.P));
  review=true;Invalidate();
 }
}
partial class MainWindow {
 SceneView after,quads,splitBodies,flatBodies;
 SceneView[] outputs;
 Button preview,fit;
 Button[] modes;
 CheckBox pins;
 Label gestures;
 LinkLabel splitFile;
 // Only the result changes. The input viewport stays on the left.
 const int FlatView=2,SheetView=3,SplitView=4,MeshView=5;
 int mode=SheetView;
 CompareBook live;
 readonly List<ComparePart> published=new List<ComparePart>();
 bool following,refreshing,dummyView;
 string selectedSource="";
 string info="",meshInfo="",splitInfo="",flatInfo="",flatPath="",splitPath="";
 void ComparisonControls(){
  var heading=TextAt(right,"형상 비교",16,10,156,32,true,11);
  loadReview=Btn(right,"비교 열기",256,10,90,32,OpenReview);
  scene=Choice(right,new[]{"입력 파일 선택"},16,13,224,0);
  scene.AccessibleName="비교할 부품";scene.DropDownWidth=510;
  scene.VisibleChanged+=(s,e)=>heading.Visible=!scene.Visible;
  scene.BringToFront();
  scene.SelectedIndexChanged+=(s,e)=>{if(!refreshing)ShowScene();};
  scene.SelectionChangeCommitted+=(s,e)=>following=false;
  modes=new[]{Btn(right,"단차 처리",374,10,90,32,()=>Mode(FlatView)),Btn(right,"이상화",470,10,76,32,()=>Mode(SheetView)),
    Btn(right,"분할 바디",552,10,96,32,()=>Mode(SplitView)),Btn(right,"QUAD",654,10,76,32,()=>Mode(MeshView))};
  tips.SetToolTip(loadReview,"저장한 비교 자료(.nxcmp)를 엽니다.");
  tips.SetToolTip(modes[0],"단차를 처리하고 분할하기 전에 저장한 솔리드를 표시합니다.");
  tips.SetToolTip(modes[1],"오른쪽에 이상화 결과를 표시합니다.");
  tips.SetToolTip(modes[2],"오른쪽에 저장된 분할 바디를 색상별로 표시합니다.");
  tips.SetToolTip(modes[3],"오른쪽에 생성한 QUAD 메시를 표시합니다.");
  pins=Flag(right,"위치 표시",413,true,16,87);
  pins.CheckedChanged+=(s,e)=>{view.ShowMarks=pins.Checked;view.Invalidate();};
  fit=Btn(right,"화면 맞춤",106,410,84,30,()=>view.ResetView());
  tips.SetToolTip(fit,"두 형상을 같은 시점과 배율로 맞춥니다.");
  view=Add(right,new SceneView{AccessibleName="원본"},16,52,345,350);
  flatBodies=Add(right,new SceneView{Eye=view.Eye,OutputSide=true,AccessibleName="단차 처리 후",Visible=false},371,52,345,350);
  after=Add(right,new SceneView{Eye=view.Eye,OutputSide=true,AccessibleName="이상화 후"},371,52,345,350);
  splitBodies=Add(right,new SceneView{Eye=view.Eye,OutputSide=true,AccessibleName="분할 바디",Visible=false},371,52,345,350);
  quads=Add(right,new SceneView{Eye=view.Eye,OutputSide=true,AccessibleName="QUAD 메시",Visible=false},371,52,345,350);
  outputs=new[]{flatBodies,after,splitBodies,quads};
  view.Eye.Changed=()=>{view.Invalidate();foreach(var pane in outputs)if(pane.Visible)pane.Invalidate();};
  gestures=TextAt(right,"",204,410,488,30,false,8.5f);
  gestures.TextAlign=ContentAlignment.MiddleRight;gestures.AutoEllipsis=true;
  stats=TextAt(right,"",16,442,715,26,true,9);stats.AutoEllipsis=true;
  stats.TextChanged+=(s,e)=>tips.SetToolTip(stats,stats.Text);
  splitFile=Add(right,new LinkLabel{Text="분할 파일 위치 열기",Font=F(8.5f,true),LinkColor=teal,
   TextAlign=ContentAlignment.MiddleRight,Visible=false},600,410,120,26);
  splitFile.LinkClicked+=(s,e)=>RevealSolid();
 }
 void RevealSolid(){
  string path=splitFile.Tag as string;
  if(!File.Exists(path)){MessageBox.Show(this,"저장한 솔리드 PRT를 찾을 수 없습니다.","파일 확인");return;}
  // Select the actual published name, including any collision suffix.
  try{
   string explorer=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),"explorer.exe");
   Process.Start(new ProcessStartInfo(explorer,"/select,\""+Path.GetFullPath(path)+"\""){UseShellExecute=false});
  }
  catch(Exception ex){MessageBox.Show(this,ex.Message,"파일 위치 열기");}
 }
 void PlaceViews(){
  if(gestures==null||right.Width<300||right.Height<300)return;
  const int pad=16,gap=10,y=52;
  int span=(right.Width-pad*2-gap)/2,second=pad+span+gap;
  int w=span*2+gap,h=right.Height-148-y-70;
  loadReview.Left=pad+(dummyView?w:span)-loadReview.Width;
  scene.Width=Math.Max(16,loadReview.Left-pad-8);
  int rowWidth=span-12,x=second;
  int[] widths={rowWidth*29/100,rowWidth*20/100,rowWidth*29/100};
  for(int i=0;i<modes.Length;i++){
   modes[i].Visible=!dummyView;
   int width=i<widths.Length?widths[i]:second+span-x;
   modes[i].SetBounds(x,10,width,32);x+=width+4;
  }
  // Both panes use identical bounds and the same union of projected extents.
  // A hidden output must never influence the scale of the visible pair.
  view.SetBounds(pad,y,span,h);
  view.Peer=outputs[mode-FlatView];
  foreach(var pane in outputs){
   pane.Peer=pane==view.Peer?view:null;
   pane.SetBounds(second,y,span,h);
   pane.Visible=pane==view.Peer;
  }
  int row=y+h+8;
  pins.Visible=!dummyView;pins.Top=row+2;fit.Top=row;fit.Left=dummyView?pad:106;
  gestures.Text=w<675?"동시 조작   ·   휠 회전   /   휠+우 이동   /   스크롤 줌":
    "두 화면 동시 조작   ·   좌클릭 선택   /   휠 회전   /   휠+우 이동   /   휠+좌 줌   /   우클릭 메뉴";
  gestures.SetBounds(fit.Right+10,row,pad+w-fit.Right-10,30);
  string path=flatPath;
  bool showLink=!string.IsNullOrWhiteSpace(path);
  splitFile.Text=dummyView?"정리 PRT 위치 열기":mode==FlatView?"단차 파일 위치 열기":"분할 파일 위치 열기";
  splitFile.Tag=showLink?path:null;splitFile.AccessibleDescription=showLink?path:"";
  splitFile.Visible=showLink;
  splitFile.SetBounds(pad+w-splitFile.Width,row+33,splitFile.Width,26);
  stats.SetBounds(pad,row+33,showLink?w-splitFile.Width-8:w,26);
  view.Eye.Changed();
 }
 void Mode(int next){
  for(int i=0;i<modes.Length;i++)modes[i].Enabled=outputs[i].HasData;
  // Existing catalog calls 1 (preview) and 0 (comparison) select the default result.
  int preferred=Array.FindIndex(outputs,p=>p.HasData);
  mode=next>=FlatView&&next<=MeshView&&outputs[next-FlatView].HasData?next:preferred>=0?FlatView+preferred:SheetView;
  fit.Enabled=view.HasData||outputs[mode-FlatView].HasData;
  for(int i=0;i<modes.Length;i++){
   bool on=mode==i+FlatView&&modes[i].Enabled;
   modes[i].BackColor=on?teal:Color.White;modes[i].ForeColor=on?Color.White:ink;
   modes[i].FlatAppearance.BorderColor=on?teal:Color.FromArgb(196,209,217);
  }
  pins.Enabled=view.PinCount>0;
  stats.Text=mode==FlatView?flatInfo:mode==MeshView?meshInfo:mode==SplitView?splitInfo:info;
  PlaceViews();
 }
 void ClearViews(string msg,bool? showDummy=null){
  bool direct=DirectFem()&&!string.IsNullOrEmpty(msg);
  dummyView=true;
  view.AccessibleName=direct?"입력 셸":"원본";
  after.AccessibleName=direct?"QUAD 메시":dummyView?"정리 결과":"이상화 후";
  flatBodies.AccessibleName=dummyView?"정리 결과":"단차 처리 후";
  view.LoadScene(null,null,null,msg);
  after.LoadScene(null,null,null,direct?"FEM 생성 대기":dummyView?"정리 결과 대기":"이상화 결과 대기");
  flatBodies.LoadScene(null,null,null,"");splitBodies.LoadScene(null,null,null,"");quads.LoadScene(null,null,null,"");
  flatPath=splitPath=flatInfo=info=meshInfo=splitInfo="";Mode(1);
 }
 void ShowAsset(SceneView pane,ReviewScene data,string title){
  if(data==null)return;
  try{pane.LoadReview(data);pane.Label=title+(pane.Label.Contains("5,000")?"   ·   5,000개 표시":"");}
  catch(Exception e){log.AppendText(title+"  "+e.Message+"\r\n");}
 }
 static bool HasSplit(RailPart p){
  return p.SplitBodies!=null&&p.SplitBodies.Count>0&&!string.IsNullOrWhiteSpace(p.SplitPrt);
 }
 static bool HasFlat(RailPart p){
  return p.FlatBodies!=null&&p.FlatBodies.Count>0&&!string.IsNullOrWhiteSpace(p.FlatPrt);
 }
 void ShowDummy(RailPart part){
  string title="원본   ·   "+Path.GetFileName(part.Master);
  ShowAsset(view,part.DummyPreview,title);
  if(!view.HasData){
   var source=choices.FirstOrDefault(c=>c.Available&&ComparePart.Matches(c.Source,part.Master));
   if(source!=null&&source.Preview!=null)ShowAsset(view,source.Preview.Before,title);
  }
  view.Align(part.Orientation);
  if(HasFlat(part)){
   flatPath=part.FlatPrt;
   flatBodies.LoadUnsplit(part.Orientation,part.FlatBodies,"정리 결과   ·   "+Path.GetFileName(flatPath));
   flatInfo=part.Note;
  }else{
   after.Label="정리 결과 표시 자료 없음";
   info=part.Note;
  }
  Mode(FlatView);
 }
 void ShowScene(bool compare=false){
  int i=scene.SelectedIndex;if(i<0||refreshing)return;
  var item=scene.SelectedItem as ComparePart;
  var part=item==null?scene.SelectedItem as RailPart:item.Rail;
  string key=item!=null?item.Source:part!=null?part.Master:"";
  if(key!=selectedSource)view.ResetView();
  selectedSource=key;
  ClearViews("",part!=null&&part.Dummy);
  if(part!=null&&part.Ready&&part.Prt!=null){
   if(item!=null){
    ShowAsset(view,item.Before,"원본 · "+item.Name);
    ShowAsset(after,item.After,"정리 결과 · "+part.Outcome);
   }
   flatPath=part.Prt;
   if(!after.HasData)after.Label="PRT 저장 완료 · 표시 자료 없음";
   info=part.Outcome+" · "+Path.GetFileName(part.Prt)+" · "+part.Info;
   Mode(1);
   if(!busy&&!string.IsNullOrEmpty(key))SyncTree(key);
   return;
  }
  if(part!=null&&part.Dummy){
   ShowDummy(part);
   if(!busy&&!string.IsNullOrEmpty(key))SyncTree(key);
   return;
  }
  if(item!=null){
   ShowAsset(view,item.Before,"입력 형상   ·   "+item.Name);
   if(part==null){
    string title=item.Same?"변경 없음":item.State=="partial"?"일부 처리":"형상 처리 후";
    ShowAsset(after,item.After,"출력 형상   ·   "+title);
    string state=item.Preview?"입력 미리보기":item.Draft?"출력 대기 중":item.Same?"변경 없음":item.State=="partial"?"일부 처리":
     item.State=="error"?"저장 실패":item.State=="stopped"?"중지":!after.HasData?"출력 형상 없음":!view.HasData?"입력 형상 없음":"형상 처리";
    if(!after.HasData&&!item.Preview)after.Label=state;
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
   if(item==null&&!string.IsNullOrWhiteSpace(meshPart.Fem)&&part.Idealized!=null&&part.Idealized.Count>0){
    // A directly opened *_i.prt has no design preview. Its saved sheets are
    // the actual source for this FEM, not a reconstructed original solid.
    view.AccessibleName="입력 셸";
    after.AccessibleName="QUAD 메시";
    view.LoadScene(part.Orientation,part.Idealized,null,"입력 셸   ·   "+Path.GetFileName(part.Prt));
    after.Label="메시 표시 자료 없음";
   }else if(!part.Ready&&(HasFlat(part)||HasSplit(part))){
    // A successful solid readback can precede a failed shell save.
    // Never present the draft shell as an available _i.prt.
    info="솔리드만 저장   ·   FEM 생성 불가";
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
   if(HasFlat(part)){
    flatPath=part.FlatPrt;
    flatBodies.LoadUnsplit(part.Orientation,part.FlatBodies,"단차 처리 후   ·   "+Path.GetFileName(flatPath));
    flatInfo="단차 통합 "+part.MergedSteps+"곳   /   축 방향 90° 벽 "+part.RightWalls+"곳"+
      (part.KeptSteps.Count>0?"   /   보존 "+part.KeptSteps.Count+"곳":"")+(part.Ready?"":"   ·   셸 미저장");
   }
   if(HasSplit(part)){
    splitBodies.LoadSplit(part.Orientation,part.SplitBodies,"분할 바디   ·   "+Path.GetFileName(part.SplitPrt));
    splitPath=part.SplitPrt;
    splitInfo="단차 채움 "+part.MergedSteps+"곳   /   원본 면 "+part.OriginalFaces+"개   /   분할 바디 "+
     part.SplitBodies.Count+"개"+(part.Ready?"":"   ·   셸 미저장");
   }
   if(!string.IsNullOrWhiteSpace(meshPart.Fem))try{
    quads.LoadScene(part.Orientation,null,meshPart.Display(),"QUAD   ·   "+Path.GetFileName(meshPart.Fem));
    meshInfo=meshPart.Note+"   /   "+meshPart.Reason;
   }catch(Exception ex){log.AppendText(ex.Message+"\r\n");}
  }
  if(!view.HasData&&!outputs.Any(p=>p.HasData))view.LoadScene(null,null,null,"비교 파일을 확인하세요");
  Mode(quads.HasData&&!compare?MeshView:0);
  if(!busy&&!string.IsNullOrEmpty(key))SyncTree(key);
 }
 void FillResults(){
  bool femResult=active.Cfg!=null&&active.Cfg.CleanupMode==Settings.FemOnly;
  var entries=new List<ComparePart>();
  try{if(!femResult&&(active.Cfg==null||!active.Cfg.Dummy))entries=CompareBook.Final(active.ReviewIndex);}
  catch(Exception e){log.AppendText("비교 목록 오류 • "+e.Message+"\r\n");}
  var rows=new List<object>();
  foreach(var part in active.Parts.Where(p=>p.Ready||(!femResult&&(HasFlat(p)||HasSplit(p))))){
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
