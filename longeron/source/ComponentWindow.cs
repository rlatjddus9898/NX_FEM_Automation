using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace Longeron {
partial class MainWindow {
 readonly Timer readInput=new Timer{Interval=350};
 readonly List<ComponentChoice> choices=new List<ComponentChoice>();
 readonly HashSet<string> displayed=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
 readonly HashSet<string> gridWarnings=new HashSet<string>();
 DataGridView components;
 Label inputTitle,count,empty;
 Button selectAll,browse;
 Panel output;
 ComponentChoice rootFile;
 bool reading;
 int lastStreamId;
 void SelectionControls(TabPage page){
  inputTitle=TextAt(page,"입력 파일",16,8,222,27,true,10);
  inputTitle.AutoEllipsis=true;inputTitle.ForeColor=teal;
  preview=Btn(page,"다시 읽기",245,5,96,28,()=>BeginJob(Settings.Preview));
  file=PathBar(page,39,false);
  TextAt(page,"이상화 대상",16,85,112,28,true,10).ForeColor=teal;
  count=TextAt(page,"",127,85,115,28,true,9);
  selectAll=Btn(page,"전체 선택",245,85,96,28,ToggleAll);
  TextAt(page,"파일명 클릭으로 미리보기   ·   체크한 부품만 이상화",16,115,326,26,false,8.5f);
  components=Add(page,new DataGridView{
   Name="components",AccessibleName="이상화 대상",MultiSelect=false,ReadOnly=true,AllowUserToAddRows=false,
   AllowUserToDeleteRows=false,AllowUserToOrderColumns=false,AllowUserToResizeColumns=false,AllowUserToResizeRows=false,
   ColumnHeadersVisible=false,RowHeadersVisible=false,AutoGenerateColumns=false,BackgroundColor=Color.FromArgb(246,249,251),
   CellBorderStyle=DataGridViewCellBorderStyle.SingleHorizontal,GridColor=paper,BorderStyle=BorderStyle.None,
   SelectionMode=DataGridViewSelectionMode.FullRowSelect,ScrollBars=ScrollBars.Vertical,TabStop=true
  },16,147,325,220);
  components.RowTemplate.Height=35;
  components.DefaultCellStyle=new DataGridViewCellStyle{Font=F(9.5f),ForeColor=ink,BackColor=Color.White,
   SelectionBackColor=Color.FromArgb(210,239,236),SelectionForeColor=Color.FromArgb(0,82,78)};
  var check=new DataGridViewCheckBoxColumn{Width=34,HeaderText="선택",ThreeState=false,
   ValueType=typeof(bool),TrueValue=true,FalseValue=false};
  check.DefaultCellStyle.NullValue=false;
  components.Columns.Add(check);
  components.Columns.Add(new DataGridViewTextBoxColumn{Width=263,HeaderText="부품명",ValueType=typeof(string)});
  components.Columns.Add(new DataGridViewTextBoxColumn{Width=83,HeaderText="상태",ValueType=typeof(string),
   DefaultCellStyle=new DataGridViewCellStyle{Font=F(8f),ForeColor=muted}});
  components.DataError+=ComponentDataError;
  components.CellPainting+=(sender,e)=>{
   if(e.ColumnIndex!=0||e.RowIndex<0||e.RowIndex>=choices.Count||choices[e.RowIndex].Available)return;
   // Hide only the glyph. A text cell in this column inherits a Boolean null display value.
   e.Paint(e.ClipBounds,e.PaintParts & ~DataGridViewPaintParts.ContentForeground);
   e.Handled=true;
  };
  components.CellClick+=(sender,e)=>{
   if(e.RowIndex<0||e.ColumnIndex<0)return;
   if(e.ColumnIndex==0)Flip(e.RowIndex);
   ShowComponent(e.RowIndex);
  };
  components.KeyDown+=(sender,e)=>{
   if(components.CurrentCell==null)return;
   int i=components.CurrentCell.RowIndex;
   if(e.KeyCode==Keys.Space)Flip(i);
   else if(e.KeyCode!=Keys.Enter)return;
   e.SuppressKeyPress=true;ShowComponent(i);
  };
  empty=TextAt(page,"",16,147,325,220);
  empty.BackColor=components.BackgroundColor;empty.TextAlign=ContentAlignment.MiddleCenter;
  output=Add(page,new Panel(),0,380,352,139);
  Section(output,"FEM 대상",0);
  target=Choice(output,new[]{"이상화 후 선택할 수 있습니다"},16,30,325,0);
  target.DropDownWidth=500;
  Section(output,"결과 저장 위치",65);
  folder=PathBar(output,94,true);
  readInput.Tick+=(s,e)=>{
   readInput.Stop();
   if(!busy&&!DirectFem()&&CadFile(InputPath())&&File.Exists(InputPath()))BeginJob(Settings.Preview);
  };
 }
 void ComponentDataError(object sender,DataGridViewDataErrorEventArgs e){
  // Formatting can be retried on every repaint. Report each affected cell only once per list.
  e.ThrowException=false;
  string column=e.ColumnIndex>=0&&e.ColumnIndex<components.Columns.Count?components.Columns[e.ColumnIndex].HeaderText:"목록";
  string where=(e.RowIndex+1)+"행 "+column;
  if(log!=null&&gridWarnings.Add(where)){
   string detail=e.Exception==null?e.Context.ToString():e.Exception.Message;
   log.AppendText("부품 목록 표시 오류  "+where+"  ·  "+detail+"\r\n");
  }
 }
 void ArrangeList(){
  if(components==null)return;
  output.Top=Math.Max(components.Top+100,tabs.TabPages[0].ClientSize.Height-output.Height);
  components.Height=empty.Height=output.Top-components.Top-8;
 }
 void StatusColumn(bool show){
  components.Columns[2].Visible=show;
  // Leave room for a vertical scrollbar even when the list grows during discovery.
  components.Columns[1].Width=Math.Max(100,components.ClientSize.Width-components.Columns[0].Width-
   (show?components.Columns[2].Width:0)-SystemInformation.VerticalScrollBarWidth-2);
 }
 void ResetList(string placeholder){
  choices.Clear();components.Rows.Clear();displayed.Clear();gridWarnings.Clear();lastStreamId=0;rootFile=null;
  StatusColumn(false);
  empty.Text=placeholder;empty.Visible=true;components.Visible=false;
 }
 void AddItem(ComponentChoice item){
  int i=components.Rows.Add(item.Available&&item.Chosen,item.Name,item.Available?
   (item.Preview==null?"표시 없음":""):item.Issue);
  choices.Add(item);
  var row=components.Rows[i];
  row.Cells[1].ToolTipText=item.Source;
  if(!item.Available||item.Preview==null)StatusColumn(true);
  if(!item.Available){
   row.Cells[0].ToolTipText=item.Issue;
   row.Cells[2].ToolTipText=item.Issue;
   row.DefaultCellStyle.ForeColor=muted;
  }
  empty.Visible=false;components.Visible=true;
 }
 void MarkResults(){
  var results=idealized.Parts.Where(p=>Path.IsPathRooted(p.Master)).GroupBy(p=>Path.GetFullPath(p.Master),StringComparer.OrdinalIgnoreCase)
     .ToDictionary(g=>g.Key,g=>g.First(),StringComparer.OrdinalIgnoreCase);
  for(int i=0;i<choices.Count;i++){
   var item=choices[i];if(!item.Available)continue;
   var cell=components.Rows[i].Cells[2];
   cell.Value=item.Preview==null?"표시 없음":"";cell.ToolTipText="";
   RailPart rail;
   if(!results.TryGetValue(item.Source,out rail))continue;
   StatusColumn(true);
   cell.Value=!rail.Ready?(HasSplit(rail)?"바디만 저장":"확인 필요"):rail.KeptSteps.Count>0?"보존 "+rail.KeptSteps.Count+"곳":rail.Partial?"일부 처리 · 저장":"저장 완료";
   cell.ToolTipText=rail.Ready&&rail.KeptSteps.Count>0?String.Join(Environment.NewLine,rail.KeptSteps.Take(12).Select(KeptText)):rail.Note;
  }
 }
 static string KeptText(Tuple<int,double,double,string> item){
  return "F"+(item.Item1+1)+"  "+G.F(item.Item2)+" ~ "+G.F(item.Item3)+" mm  "+item.Item4;
 }
 void SelectionState(){
  int enabled=choices.Count(c=>c.Available),chosen=choices.Count(c=>c.Available&&c.Chosen);
  selectAll.Enabled=enabled>0&&(!busy||reading);
  selectAll.Text=enabled>0&&enabled==chosen?"전체 해제":"전체 선택";
  count.Text=enabled==0?"":chosen+" / "+enabled+"개 선택";
  run.Enabled=!busy&&rootFile!=null&&chosen>0;
  if(run.Enabled)status.Text=chosen+"개 선택   ·   일괄 이상화 준비";
  else if(!busy&&rootFile!=null&&enabled>0)status.Text="대상 "+enabled+"개   ·   이상화할 부품을 체크하세요";
  run.BackColor=run.Enabled?teal:paper;run.ForeColor=run.Enabled?Color.White:muted;
 }
 void Flip(int index){
  var c=choices[index];
  if(!c.Available||busy&&!reading)return;
  c.Chosen=!c.Chosen;components.Rows[index].Cells[0].Value=c.Chosen;SelectionState();
 }
 void ToggleAll(){
  bool on=choices.Any(c=>c.Available&&!c.Chosen);
  for(int i=0;i<choices.Count;i++)if(choices[i].Available){
   choices[i].Chosen=on;components.Rows[i].Cells[0].Value=on;
  }
  SelectionState();
 }
 void ShowComponent(int index){
  if(index<0||index>=choices.Count)return;
  var c=choices[index];following=false;
  if(components.CurrentCell==null||components.CurrentCell.RowIndex!=index)
   components.CurrentCell=components.Rows[index].Cells[1];
  // A single-part FEM run or an external review may have replaced the dropdown.
  // Restore the original/idealized pair by its full source path, not by row number.
  int result=c.Available?published.FindIndex(p=>ComparePart.Matches(p.Source,c.Source)):-1;
  if(result>=0){
   int selected=scene.Items.IndexOf(published[result]);
   if(selected<0)ReplaceScenes(published,result,true);
   else{
    refreshing=true;
    try{scene.SelectedIndex=selected;}finally{refreshing=false;}
    ShowScene(true);
   }
   return;
  }
  scene.SelectedIndex=-1;
  selectedSource=c.Source;view.ResetView();
  ClearViews(c.Name+"  ·  "+(c.Available?"표시 자료 없음":c.Issue));
  if(c.Preview!=null)ShowAsset(view,c.Preview.Before,"입력   ·   "+c.Name);
  info=view.HasData?c.Source:c.Name+"   ·   "+(c.Available?"형상 표시 자료를 만들지 못했습니다.":c.Issue);
  Mode(1);
 }
 void StreamCatalog(){
  foreach(var item in live.Rows.Values){
   if(item.Id<=lastStreamId)continue;
   lastStreamId=item.Id;
   if(item.State!="preview"||!Path.IsPathRooted(item.Source)||ComparePart.Matches(item.Source,InputPath())||
      !displayed.Add(item.Source)||item.Source.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase))continue;
   AddItem(new ComponentChoice(item.Source,"",item));
  }
  SelectionState();
  if(choices.Count>0&&selectedSource=="")ShowComponent(0);
 }
 void FinishCatalog(string problem,ComponentChoice original){
  var keep=new HashSet<string>(choices.Where(c=>c.Chosen).Select(c=>c.Source),StringComparer.OrdinalIgnoreCase);
  ResetList("표시할 부품이 없습니다.\n실행 기록을 확인하세요.");
  try{
   if(problem!=null)throw new InvalidDataException(problem);
   original.CheckVersion();
   var previews=new List<ComparePart>();
   try{previews=CompareBook.Final(active.ReviewIndex);}
   catch(Exception e){log.AppendText("미리보기 목록 확인  "+e.Message+"\r\n");}
   var rows=ComponentChoice.FromReport(original.Source,active.CatalogAssembly,active.Parts,previews);
   var names=new HashSet<string>(rows.GroupBy(c=>c.Name,StringComparer.OrdinalIgnoreCase).Where(g=>g.Count()>1).Select(g=>g.Key),StringComparer.OrdinalIgnoreCase);
   foreach(var item in rows){
    if(item.Available&&keep.Contains(item.Source))item.Chosen=true;
    AddItem(item);
    if(names.Contains(item.Name)&&Path.IsPathRooted(item.Source))
     components.Rows[choices.Count-1].Cells[1].Value=item.Name+"  ·  "+Path.GetFileName(Path.GetDirectoryName(item.Source));
   }
   rootFile=original;
   int current=choices.FindIndex(c=>ComparePart.Matches(c.Source,selectedSource));
   if(current<0)current=choices.FindIndex(c=>c.Preview!=null&&c.Available);
   if(choices.Count>0)ShowComponent(Math.Max(0,current));
   else ClearViews("표시할 부품이 없습니다");
   int n=choices.Count(c=>c.Available);
   if(n==0)status.Text="이상화할 부품이 없습니다";
   if(active.Errors>0)log.AppendText("읽지 못한 부품 "+active.Errors+"개는 목록에서 선택할 수 없습니다. 미리보기 보고서를 확인하세요.\r\n");
   log.AppendText("대상 "+n+"개   ·   체크한 부품만 처리합니다.\r\n");
  }catch(Exception ex){
   ResetList("부품 목록을 읽지 못했습니다.\n[다시 읽기]로 재시도하세요.");
   status.Text="부품 목록 확인 필요";log.AppendText(ex.Message+"\r\n");ClearViews("실행 기록을 확인하세요");
  }
  SelectionState();
 }
}
}
