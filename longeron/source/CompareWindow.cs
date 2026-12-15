using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace Longeron {
partial class MainWindow {
 SceneView after,quads;
 Button preview,fit;
 Button[] modes;
 CheckBox pins;
 Label gestures;
 int mode=1;
 CompareBook live;
 bool following,refreshing;
 string selectedSource="";
 string info="",meshInfo="";
 void ComparisonControls(){
  preview=Btn(right,"입력 미리보기",118,12,127,34,()=>BeginJob(true),true);
  loadReview=Btn(right,"비교 열기",253,12,100,34,OpenReview);
  scene=Choice(right,new[]{"입력 파일 선택"},365,16,260,0);
  scene.DropDownWidth=510;
  scene.SelectedIndexChanged+=(s,e)=>{if(!refreshing)ShowScene();};
  scene.SelectionChangeCommitted+=(s,e)=>following=false;
  modes=new[]{Btn(right,"전후 비교",18,56,95,31,()=>Mode(0)),Btn(right,"입력",117,56,68,31,()=>Mode(1)),
    Btn(right,"출력",189,56,68,31,()=>Mode(2)),Btn(right,"QUAD",261,56,77,31,()=>Mode(3))};
  pins=Flag(right,"위치 표시",58,true,353,103);
  pins.CheckedChanged+=(s,e)=>{view.ShowMarks=pins.Checked;view.Invalidate();};
  fit=Btn(right,"맞춤",480,56,67,31,()=>{view.ResetView();after.Invalidate();quads.Invalidate();});
  view=Add(right,new SceneView(),18,98,715,350);
  after=Add(right,new SceneView{Eye=view.Eye,OutputSide=true},18,98,715,350);
  quads=Add(right,new SceneView{Eye=view.Eye,OutputSide=true},18,98,715,350);
  gestures=TextAt(right,"왼쪽 드래그 회전     ·     오른쪽 드래그 이동     ·     휠 확대     ·     두 번 클릭 맞춤",18,440,715,24,false,8);
  stats=TextAt(right,"",18,410,715,30,true,9);stats.AutoEllipsis=true;
 }
 void PlaceViews(){
  int w=right.Width-36,h=right.Height-353;
  int span=mode==0?(w-8)/2:w;
  view.Visible=mode==0||mode==1;after.Visible=mode==0||mode==2;quads.Visible=mode==3;
  view.Peer=mode==0?after:null;after.Peer=mode==0?view:null;
  view.SetBounds(18,98,span,h);after.SetBounds(mode==0?18+span+8:18,98,span,h);
  quads.SetBounds(18,98,w,h);
  view.Invalidate();after.Invalidate();quads.Invalidate();
 }
 void Mode(int next){
  modes[0].Enabled=view.HasData&&after.HasData;modes[1].Enabled=view.HasData;
  modes[2].Enabled=after.HasData;modes[3].Enabled=quads.HasData;
  mode=modes[next].Enabled?next:modes[0].Enabled?0:view.HasData?1:after.HasData?2:quads.HasData?3:1;
  for(int i=0;i<modes.Length;i++){
   bool on=mode==i&&modes[i].Enabled;
   modes[i].BackColor=on?ink:Color.White;modes[i].ForeColor=on?Color.White:ink;
  }
  fit.Enabled=view.HasData||after.HasData||quads.HasData;
  pins.Enabled=view.PinCount>0&&(mode==0||mode==1);
  stats.Text=mode==3?meshInfo:info;
  PlaceViews();
 }
 void ClearViews(string msg){
  view.LoadScene(null,null,null,msg);
  after.LoadScene(null,null,null,"");quads.LoadScene(null,null,null,"");
  info=meshInfo="";Mode(1);
 }
 void UpdatePreviewButton(){
  preview.Enabled=run.Enabled&&CadFile();
  preview.BackColor=preview.Enabled?teal:paper;
  preview.Text=!run.Enabled&&active!=null&&active.Cfg!=null&&active.Cfg.CleanupMode==Settings.Preview?"읽는 중…":"입력 미리보기";
 }
 void ShowAsset(SceneView pane,ReviewScene data,string title){
  if(data==null)return;
  try{pane.LoadReview(data);pane.Label=title+(pane.Label.Contains("5,000")?"   ·   5,000개 표시":"");}
  catch(Exception e){log.AppendText(title+"  "+e.Message+"\r\n");}
 }
 void ShowScene(){
  int i=scene.SelectedIndex;if(i<0||refreshing)return;
  var item=scene.SelectedItem as ComparePart;
  var part=item==null?scene.SelectedItem as RailPart:item.Rail;
  string key=item!=null?item.Source:part!=null?part.Master:"";
  if(key!=selectedSource)view.ResetView();
  selectedSource=key;
  ClearViews("");
  if(item!=null){
   ShowAsset(view,item.Before,"입력 형상   ·   "+item.Name);
   string title=item.Same?"변경 없음":part!=null?Path.GetFileName(part.Prt):item.State=="partial"?"3.7 일부 처리":"3.7 정리 후";
   ShowAsset(after,item.After,"출력 형상   ·   "+title);
   string state=item.Preview?"입력 미리보기":item.Draft?"출력 대기 중":item.Same?"변경 없음":item.State=="partial"?"일부 처리":
    item.State=="error"?"저장 실패":item.State=="stopped"?"중지":!after.HasData?"출력 형상 없음":!view.HasData?"입력 형상 없음":part!=null?"PRT + FEM":"3.7 형상";
   info=state+"      /      "+item.Summary;
   if(!item.Draft&&!item.Preview&&(item.State=="error"||!after.HasData||!view.HasData||item.Summary.Contains("경고")))
    log.AppendText(item.Name+"   "+item.Message+"\r\n");
   if(!view.HasData&&!after.HasData)view.LoadScene(null,null,null,"비교 파일을 확인하세요");
  }
  if(part!=null){
   if(!after.HasData)try{
    var solids=Solid.Read(Path.Combine(part.Work,"source.poly"));
    after.LoadScene(part.Orientation,solids,null,"출력 형상   ·   PRT 경계");
   }catch(Exception ex){log.AppendText(ex.Message+"\r\n");}
   if(item==null)info="입력 표시 자료 없음   ·   "+part.Note;
   view.Align(part.Orientation);after.Align(part.Orientation);
   try{
    quads.LoadScene(part.Orientation,null,part.Display(),"QUAD   ·   "+Path.GetFileName(part.Fem));
    meshInfo=part.Note+"   /   "+part.Reason;
   }catch(Exception ex){log.AppendText(ex.Message+"\r\n");}
  }else if(item==null&&active!=null&&active.Scenes.Count>0){
   i=Array.IndexOf(Job.Stages,scene.SelectedItem as string);if(i<0)return;
   var data=active.Scenes;
   view.LoadScene(active.Start,data[0],null,"입력 형상   ·   "+(active.Cfg.Cad?"정리 후 경계":"원본"));
   Mesh m=i==5?active.Mesh:null;
   var shapes=i<data.Count?data[i]:null;
   if(i>0&&shapes!=null)after.LoadScene(active.Start,shapes,null,"출력 형상   ·   "+Job.Stages[i]);
   if(m!=null){
    after.LoadScene(active.Start,null,m,"출력 형상   ·   QUAD");
    quads.LoadScene(active.Start,null,m,"QUAD   ·   "+m.Q.Count+"개 요소");
    info=meshInfo=m.Nodes.Count+" 노드    /    "+m.Q.Count+" QUAD    /    연결 성분 "+m.Components+"    /    미달 "+m.Failed;
   }else if(shapes!=null)info=i==4?shapes.Sum(a=>a.Faces.Count)+" 셸 영역   /   "+shapes.Count+" 기준면":shapes.Count+" 솔리드   /   "+shapes.Sum(a=>a.Vol).ToString("N2")+" mm³";
  }
  Mode(item==null&&part!=null&&quads.HasData?3:0);
 }
 void FillResults(){
  var entries=new List<ComparePart>();
  try{entries=CompareBook.Final(active.ReviewIndex);}
  catch(Exception e){log.AppendText("3.7 비교 목록 오류 • "+e.Message+"\r\n");}
  var rows=new List<object>();
  foreach(var part in active.Parts.Where(p=>p.Ready)){
   var match=entries.FirstOrDefault(c=>c.Rail==null&&ComparePart.Matches(c.Source,part.Master));
   if(match!=null){match.Rail=part;rows.Add(match);}else rows.Add(part);
  }
  rows.AddRange(entries.Where(c=>c.Rail==null));
  int chosen=0;
  if(rows.Count==0)chosen=active.Mesh!=null?5:Math.Max(0,active.Scenes.Count-1);
  for(int k=0;k<active.Scenes.Count;k++)rows.Add(Job.Stages[k]);
  if(active.Mesh!=null)rows.Add(Job.Stages[5]);
  if(!following){
   int prior=rows.FindIndex(o=>o is ComparePart&&ComparePart.Matches(((ComparePart)o).Source,selectedSource));
   if(prior>=0)chosen=prior;
  }
  ReplaceScenes(rows,chosen);
 }
 void ReplaceScenes(IEnumerable<object> rows,int chosen){
  refreshing=true;scene.BeginUpdate();
  try{
   scene.Items.Clear();
   foreach(var item in rows)scene.Items.Add(item);
   if(scene.Items.Count>0)scene.SelectedIndex=Math.Min(chosen,scene.Items.Count-1);
  }finally{scene.EndUpdate();refreshing=false;}
  scene.Enabled=scene.Items.Count>0;
  if(scene.Enabled)ShowScene();else ClearViews("");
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
  using(var picker=new OpenFileDialog{Filter="NX ASSY 3.7 비교 자료|*.nxcmp",CheckFileExists=true}){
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
