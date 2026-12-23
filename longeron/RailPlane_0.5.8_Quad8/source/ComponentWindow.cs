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
 readonly HashSet<string> hiddenComponents=new HashSet<string>();
 readonly Dictionary<string,RailPart> treeResults=new Dictionary<string,RailPart>(StringComparer.OrdinalIgnoreCase);
 ComponentTree components;
 CheckBox packComponents;
 Label count,empty,treeHint;
 Button selectAll,removeSelected,restore;
 Panel output;
 ComponentChoice rootFile;
 ComponentBranch treeRoot;
 List<ComponentChoice> catalogRows;
 TreeNode treeAnchor;
 bool reading,syncTree;
 int lastStreamId;
 int AvailableCount{get{return choices.Count(c=>c.Available);}}
 string[] HiddenComponents(){return hiddenComponents.ToArray();}
 void SelectionControls(TabPage page){
  TextAt(page,"조립 구조",16,89,85,27,true,10).ForeColor=teal;
  packComponents=Flag(page,"수량 묶기",89,true,104,98);
  packComponents.AccessibleName=packComponents.Text;
  tips.SetToolTip(packComponents,"같은 상위 조립품 안의 동일한 참조를 한 줄로 묶습니다. 해제하면 NX 원본 순서와 표시 이름으로 한 개씩 보입니다.");
  packComponents.CheckedChanged+=(s,e)=>{
   if(busy||treeRoot==null||catalogRows==null)return;
   var selected=Branch(components.SelectedNode);
   RebuildTree(selectedSource,selected==null?null:selected.Key);
  };
  count=TextAt(page,"",204,89,137,27,true,9);
  count.TextAlign=ContentAlignment.MiddleRight;
  tips.SetToolTip(count,"체크 수는 파일 기준입니다. X 뒤의 숫자는 해당 상위 조립품에 배치된 수량입니다.");
  selectAll=Btn(page,"전체 선택",16,120,105,30,ToggleAll);
  removeSelected=Btn(page,"선택 삭제",126,120,108,30,DeleteTreeSelection);
  removeSelected.ForeColor=Color.FromArgb(161,61,54);
  restore=Btn(page,"복원",239,120,102,30,RestoreComponents);
  tips.SetToolTip(removeSelected,"체크한 하위 부품을 목록에서 숨깁니다. 체크한 부품이 없으면 선택한 항목을 목록에서 제거합니다. 디스크의 파일은 유지됩니다.");
  tips.SetToolTip(restore,"현재 입력에서 숨긴 하위 부품을 다시 표시합니다.");
  components=Add(page,new ComponentTree{
   Name="components",AccessibleName="조립 구조 및 이상화 대상",Font=F(9),
   BorderStyle=BorderStyle.None,BackColor=Color.FromArgb(247,249,252),ForeColor=ink,
   CheckBoxes=true,HideSelection=false,ShowNodeToolTips=true,Indent=15,ItemHeight=27,
   SelectRow=SelectComponent,Command=TreeCommand
  },16,158,325,160);
  components.BeforeExpand+=(sender,e)=>{
   if(e.Node.Nodes.Count!=1||e.Node.Nodes[0].Tag!=null)return;
   e.Node.Nodes.Clear();BuildChildren(e.Node,false);RefreshChecks();
  };
  components.AfterSelect+=(sender,e)=>{
   if(syncTree||e.Node==null||busy&&!reading)return;
   if(e.Action==TreeViewAction.ByKeyboard)treeAnchor=e.Node;
   PreviewNode(e.Node);UpdateListButtons();
  };
  components.BeforeCheck+=(sender,e)=>{
   if(!syncTree)e.Cancel=busy&&!reading||!CanCheck(e.Node);
  };
  components.AfterCheck+=(sender,e)=>{
   if(syncTree)return;
   ChooseBranch(e.Node,e.Node.Checked);treeAnchor=e.Node.Checked?e.Node:null;
   RefreshChecks();SelectionState();
  };
  var menu=new ContextMenuStrip();
  menu.Items.Add("전체 선택    Ctrl+A",null,(s,e)=>ChooseAllVisible(true));
  menu.Items.Add("체크 해제    Esc",null,(s,e)=>ChooseAllVisible(false));
  menu.Items.Add("선택 삭제    Del",null,(s,e)=>removeSelected.PerformClick());
  menu.Items.Add("숨긴 항목 복원",null,(s,e)=>restore.PerformClick());
  menu.Items.Add("다시 읽기    F5",null,(s,e)=>preview.PerformClick());
  menu.Opening+=(s,e)=>{
   menu.Items[0].Enabled=menu.Items[1].Enabled=selectAll.Enabled;
   menu.Items[2].Enabled=removeSelected.Enabled;menu.Items[3].Enabled=restore.Enabled;
   menu.Items[4].Enabled=preview.Enabled;
  };
  components.ContextMenuStrip=menu;
  components.NodeMouseClick+=(s,e)=>{if(e.Button==MouseButtons.Right&&!busy)components.SelectedNode=e.Node;};
  components.Disposed+=(s,e)=>menu.Dispose();
  empty=TextAt(page,"",16,158,325,160);
  empty.BackColor=components.BackColor;empty.TextAlign=ContentAlignment.MiddleCenter;
  empty.Cursor=Cursors.Hand;empty.Click+=(s,e)=>{if(!busy)browse.PerformClick();};
  treeHint=TextAt(page,"클릭 미리보기  ·  Ctrl / Shift 다중 선택  ·  Del 삭제",16,320,325,24,false,8);
  output=Add(page,new Panel(),0,350,352,128);
  methodLabel=TextAt(output,"생성 방식",16,0,78,28,true);
  method=Choice(output,new[]{"홀 · 블렌드 · 음각 · 모따기"},96,0,245,0);
  method.AccessibleName="생성 방식";
  method.Enabled=false;
  tips.SetToolTip(method,"길게 이어지는 평면을 짝지어 플랜지와 모서리를 복원합니다.");
  targetLabel=TextAt(output,"FEM 대상",16,33,78,28,true);
  target=Choice(output,new[]{"이상화 후 선택할 수 있습니다"},96,33,245,0);
  target.AccessibleName="FEM 대상";target.DropDownWidth=500;
  keepRibs=new CheckBox();relaxRibs=new CheckBox();balance=new CheckBox();
  TextAt(output,"홀 최대 지름 Ø (mm)",16,0,205,28,true);
  TextAt(output,"블렌드 R (mm) · 모따기 전체",16,32,205,28,true);
  holeLimit=Add(output,new NumericUpDown{DecimalPlaces=2,Maximum=10000,Value=25,AccessibleName="홀 지름 상한"},228,1,109,27);
  blendLimit=Add(output,new NumericUpDown{DecimalPlaces=2,Maximum=10000,Value=25,AccessibleName="블렌드 반경 상한"},228,33,109,27);
  TextAt(output,"음각 최대 깊이 (mm)",16,64,205,28,true);
  engravingLimit=Add(output,new NumericUpDown{DecimalPlaces=3,Maximum=10000,Value=.6M,Increment=.05M,AccessibleName="음각 깊이 상한"},228,65,109,27);
  tips.SetToolTip(blendLimit,"블렌드 반경과 관계없이 이상화 단계에서 모따기를 제거합니다.");
  tips.SetToolTip(engravingLimit,"3.7 음각 제거 · 기본 0.6 mm · 0 입력 시 끄기");
  flangeReplace=Flag(output,"평행면 일괄 Replace Face",95,true,16,207);
  flangeLimit=Flag(output,"10 mm 제한",95,true,228,115);
  flangeReplace.CheckedChanged+=(s,e)=>flangeLimit.Enabled=flangeReplace.Checked;
  tips.SetToolTip(flangeLimit,"체크를 해제하면 10 mm를 넘는 깊은 홈도 같은 기준면까지 채웁니다. 원본과 결과를 비교하세요.");
  tips.SetToolTip(flangeReplace,"플랜지 외측·내측과 수직 보강판 앞·뒷면을 따로 처리합니다. 각 방향의 평행면을 기준면 하나로 일괄 교체한 다음 다시 검색합니다. 위 세 상한을 0으로 지정하면 모따기와 단차를 처리합니다.");
  readInput.Tick+=(s,e)=>{
   readInput.Stop();
   if(!busy&&!DirectFem()&&CadFile(InputPath())&&File.Exists(InputPath()))BeginJob(Settings.Preview);
  };
 }
 void ArrangeList(){
  if(output==null)return;
  output.Top=Math.Max(components.Top+120,tabs.TabPages[0].ClientSize.Height-output.Height);
  treeHint.Top=output.Top-treeHint.Height-4;
  components.Height=empty.Height=treeHint.Top-components.Top-3;
 }
 void ResetList(string placeholder){
  syncTree=true;
  try{
   components.Nodes.Clear();choices.Clear();displayed.Clear();hiddenComponents.Clear();treeResults.Clear();
   lastStreamId=0;rootFile=null;treeRoot=null;catalogRows=null;treeAnchor=null;
   empty.Text=placeholder;empty.Visible=true;components.Visible=false;
  }finally{syncTree=false;}
 }
 void ShowDirectInput(){
  treeRoot=new ComponentBranch(InputPath(),"direct"){Unavailable=true};
  treeRoot.Label+="  ·  FEM 입력";catalogRows=new List<ComponentChoice>();
  RebuildTree(InputPath());
 }
 TreeNode NewNode(ComponentBranch item){
  var node=new TreeNode(item.Label+item.Suffix+(item.Suppressed?"  ·  억제":"")){
   Tag=item,ToolTipText=item.Detail,ForeColor=item.Unavailable?muted:ink};
  RailPart rail;
  if(item.Eligible&&treeResults.TryGetValue(item.Source,out rail)){
   string state=!rail.Ready?(HasFlat(rail)||HasSplit(rail)?"바디만 저장":"확인 필요"):rail.Dummy?"더미 저장":rail.KeptSteps.Count>0?"보존 "+rail.KeptSteps.Count+"곳":rail.Partial?"일부 처리 · 저장":"저장 완료";
   node.Text+="  ·  "+state;node.ForeColor=rail.Ready?teal:Color.SaddleBrown;
   node.ToolTipText+=Environment.NewLine+(rail.Ready&&rail.KeptSteps.Count>0?
    String.Join(Environment.NewLine,rail.KeptSteps.Take(12).Select(KeptText)):rail.Note);
  }
  return node;
 }
 void BuildChildren(TreeNode parent,bool unfold){
  var entry=(ComponentBranch)parent.Tag;
  foreach(var item in entry.VisibleChildren(hiddenComponents,packComponents.Checked)){
   var node=NewNode(item);parent.Nodes.Add(node);
   if(item.Children.Count==0||item.Children.All(x=>hiddenComponents.Contains(x.Key)))continue;
   bool loop=false;
   for(var up=parent;up!=null;up=up.Parent)
    if(((ComponentBranch)up.Tag).Children==item.Children){loop=true;break;}
   if(loop)continue;
   // A repeated assembly can have thousands of occurrences. Keep only its
   // expansion handle until it is opened. Checks still include its children.
   if(!unfold||item.Repeat||node.Level>=8)node.Nodes.Add("하위 부품");
   else BuildChildren(node,true);
  }
  if(unfold&&parent.Nodes.Count>0)parent.Expand();
 }
 static IEnumerable<TreeNode> ListedNodes(TreeNodeCollection nodes,bool expandedOnly=false){
  foreach(TreeNode n in nodes){
   if(n.Tag==null)continue;
   yield return n;
   if(!expandedOnly||n.IsExpanded)foreach(var child in ListedNodes(n.Nodes,expandedOnly))yield return child;
  }
 }
 void RebuildTree(string focus,string occurrence=null){
  var reachable=new HashSet<ComponentChoice>(treeRoot.Walk(hiddenComponents).Select(b=>b.Choice));
  choices.Clear();
  foreach(var c in catalogRows)if(reachable.Contains(c))choices.Add(c);else c.Chosen=false;
  treeAnchor=null;syncTree=true;components.BeginUpdate();
  try{
   components.Nodes.Clear();
   var root=NewNode(treeRoot);components.Nodes.Add(root);
   BuildChildren(root,true);
   empty.Visible=false;components.Visible=true;RefreshChecks();
   var listed=ListedNodes(components.Nodes).ToList();
   var found=listed.FirstOrDefault(n=>occurrence!=null&&(Branch(n).Key==occurrence||Branch(n).Members!=null&&Branch(n).Members.Contains(occurrence)))
     ??listed.FirstOrDefault(n=>ComparePart.Matches(((ComponentBranch)n.Tag).Source,focus))
     ??listed.FirstOrDefault(n=>((ComponentBranch)n.Tag).Eligible&&((ComponentBranch)n.Tag).Preview!=null)
     ??listed.FirstOrDefault(n=>((ComponentBranch)n.Tag).Eligible)??root;
   components.SelectedNode=found;
   found.EnsureVisible();
  }finally{components.EndUpdate();syncTree=false;}
  // Switching the tree layout should leave a rotated comparison and its
  // completed-job status intact when the selected source did not change.
  if(occurrence!=null&&string.Equals(Branch(components.SelectedNode).Source,focus,StringComparison.OrdinalIgnoreCase)){
   UpdateListButtons();return;
  }
  if(!DirectFem())PreviewNode(components.SelectedNode);
  SelectionState();
 }
 void MarkResults(){
  treeResults.Clear();
  if(idealized!=null)
   foreach(var p in idealized.Parts.Where(p=>Path.IsPathRooted(p.Master)))
    treeResults[Path.GetFullPath(p.Master)]=p;
  foreach(var n in ListedNodes(components.Nodes)){
   var item=(ComponentBranch)n.Tag;
   var update=NewNode(item);
   n.Text=update.Text;n.ToolTipText=update.ToolTipText;n.ForeColor=update.ForeColor;
  }
 }
 static string KeptText(Tuple<int,double,double,string> item){
  return "F"+(item.Item1+1)+"  "+G.F(item.Item2)+" ~ "+G.F(item.Item3)+" mm  "+item.Item4;
 }
 void UpdateListButtons(){
  removeSelected.Enabled=!busy&&components.SelectedNode!=null;
  restore.Enabled=!busy&&hiddenComponents.Count>0;
 }
 void SelectionState(){
  int enabled=AvailableCount,chosen=choices.Count(c=>c.Available&&c.Chosen);
  packComponents.Enabled=!busy&&treeRoot!=null&&treeRoot.Children.Count>0;
  selectAll.Enabled=enabled>0&&(!busy||reading);
  selectAll.Text=enabled>0&&enabled==chosen?"전체 해제":"전체 선택";
  count.Text=enabled==0?"":chosen+" / "+enabled+"개 체크";
  run.Enabled=!busy&&rootFile!=null&&chosen>0;
  if(run.Enabled)status.Text=chosen+(DummyMode?"개 선택   ·   홀 · 블렌드 · 음각 정리 준비":"개 선택   ·   이상화 준비");
  else if(!busy&&rootFile!=null)status.Text=enabled>0?"대상 "+enabled+"개   ·   처리할 부품을 체크하세요":"처리할 부품이 없습니다";
  run.BackColor=run.Enabled?teal:paper;run.ForeColor=run.Enabled?Color.White:muted;
  UpdateListButtons();SetRunAllState();
 }
 static ComponentBranch Branch(TreeNode node){return node==null?null:node.Tag as ComponentBranch;}
 bool CanCheck(TreeNode node){
  var item=Branch(node);
  return item!=null&&item.Walk(hiddenComponents).Any(b=>b.Eligible);
 }
 void ChooseBranch(TreeNode node,bool on){
  var item=Branch(node);if(item==null)return;
  foreach(var b in item.Walk(hiddenComponents))if(b.Eligible)b.Choice.Chosen=on;
 }
 // Bits 1 and 2 mean that the branch has unchecked and checked targets,
 // respectively. Mixed branches are tinted without checking missing leaves.
 int BranchState(ComponentBranch item,Dictionary<ComponentBranch,int> states){
  int state;if(states.TryGetValue(item,out state))return state;
  states[item]=0;
  state=item.Eligible?(item.Choice.Chosen?2:1):0;
  foreach(var child in item.Children)
   if(!hiddenComponents.Contains(child.Key))state|=BranchState(child,states);
  return states[item]=state;
 }
 void RefreshChecks(){
  bool old=syncTree;syncTree=true;components.BeginUpdate();
  try{
   var states=new Dictionary<ComponentBranch,int>();
   foreach(var node in ListedNodes(components.Nodes)){
    var item=Branch(node);int mask=BranchState(item,states);
    bool on=mask==2;
    if(node.Checked!=on)node.Checked=on;
    node.BackColor=on?Color.FromArgb(210,231,252):mask==3?Color.FromArgb(232,241,252):Color.Empty;
   }
  }finally{components.EndUpdate();syncTree=old;}
 }
 void ChooseAllVisible(bool on){
  if(busy&&!reading)return;
  foreach(var c in choices)c.Chosen=c.Available&&on;
  treeAnchor=null;RefreshChecks();SelectionState();
 }
 void ToggleAll(){ChooseAllVisible(choices.Any(c=>c.Available&&!c.Chosen));}
 void FocusNode(TreeNode node){
  bool old=syncTree;syncTree=true;
  try{components.SelectedNode=node;node.EnsureVisible();}finally{syncTree=old;}
 }
 void SyncTree(string source){
  var focused=Branch(components.SelectedNode);
  if(syncTree||string.IsNullOrEmpty(source)||focused!=null&&ComparePart.Matches(focused.Source,source))return;
  var node=ListedNodes(components.Nodes).FirstOrDefault(n=>ComparePart.Matches(Branch(n).Source,source));
  if(node!=null)FocusNode(node);
 }
 bool SelectComponent(TreeNode node,Keys keys,bool checkbox){
  if(syncTree||busy&&!reading||Branch(node)==null)return false;
  bool ctrl=(keys&Keys.Control)!=0,shift=(keys&Keys.Shift)!=0;
  if(shift){
   var visible=ListedNodes(components.Nodes,true).ToList();
   int first=visible.IndexOf(treeAnchor),last=visible.IndexOf(node);
   if(last<0)return false;
   if(first<0){treeAnchor=node;first=last;}
   if(!ctrl)foreach(var c in choices)c.Chosen=false;
   for(int i=Math.Min(first,last);i<=Math.Max(first,last);i++)ChooseBranch(visible[i],true);
  }else{
   if(checkbox||ctrl){
    if(ctrl&&!checkbox&&treeAnchor!=null&&treeAnchor!=node&&!choices.Any(c=>c.Chosen))ChooseBranch(treeAnchor,true);
    ChooseBranch(node,!node.Checked);
   }
   treeAnchor=(checkbox||ctrl)&&node.Checked?null:node;
  }
  FocusNode(node);
  if(ctrl||shift||checkbox){RefreshChecks();SelectionState();}
  PreviewNode(node);UpdateListButtons();
  return true;
 }
 bool TreeCommand(Keys keys){
  if(syncTree||busy&&!reading||(keys&Keys.Alt)!=0)return false;
  var node=components.SelectedNode;
  var key=keys&Keys.KeyCode;
  if(keys==Keys.Delete)DeleteTreeSelection();
  else if(keys==Keys.F5)preview.PerformClick();
  else if(keys==(Keys.Control|Keys.A))ChooseAllVisible(true);
  else if(keys==Keys.Escape)ChooseAllVisible(false);
  else if(node!=null&&key==Keys.Space)return SelectComponent(node,keys,true);
  else if(node!=null&&key==Keys.Enter)return SelectComponent(node,Keys.None,false);
  else if(node!=null&&(keys&Keys.Shift)!=0&&(key==Keys.Up||key==Keys.Down||key==Keys.Home||key==Keys.End)){
   var rows=ListedNodes(components.Nodes,true).ToList();
   int at=rows.IndexOf(node);if(at<0)return false;
   if(!rows.Contains(treeAnchor))treeAnchor=node;
   int next=key==Keys.Home?0:key==Keys.End?rows.Count-1:Math.Max(0,Math.Min(rows.Count-1,at+(key==Keys.Up?-1:1)));
   return SelectComponent(rows[next],keys,false);
  }else return false;
  return true;
 }
 void DeleteTreeSelection(){
  if(busy||components.SelectedNode==null||treeRoot==null)return;
  var selected=treeRoot.Walk(hiddenComponents).Where(b=>b.Eligible&&b.Choice.Chosen).ToList();
  if(selected.Count==0)selected.Add(Branch(components.SelectedNode));
  if(selected.Contains(treeRoot)){RemoveCurrentInput();return;}
  foreach(var item in selected){
   if(item.Members==null)hiddenComponents.Add(item.Key);
   else hiddenComponents.UnionWith(item.Members);
  }
  RebuildTree(selectedSource);
  status.Text="목록에서 숨김  ·  복원 가능  ·  원본 파일 유지";
 }
 void RestoreComponents(){
  if(busy||treeRoot==null||hiddenComponents.Count==0)return;
  hiddenComponents.Clear();RebuildTree(selectedSource);
  status.Text="숨긴 부품을 복원했습니다";
 }
 void PreviewNode(TreeNode node){
  var b=Branch(node);if(b==null||DirectFem())return;
  if(b.Choice!=null){ShowComponent(choices.IndexOf(b.Choice));return;}
  following=false;scene.SelectedIndex=-1;selectedSource=b.Source;view.ResetView();
  ClearViews(b.Label);
  if(b.Preview!=null)ShowAsset(view,b.Preview.Before,"입력   ·   "+Path.GetFileName(b.Source));
  info=b.Source;Mode(1);
 }
 void ShowComponent(int index){
  if(index<0||index>=choices.Count)return;
  var c=choices[index];following=false;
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
  bool added=false;
  foreach(var item in live.Rows.Values){
   if(item.Id<=lastStreamId)continue;
   lastStreamId=item.Id;
   if(item.State!="preview"||!Path.IsPathRooted(item.Source)||ComparePart.Matches(item.Source,InputPath())||
      !displayed.Add(item.Source)||item.Source.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase))continue;
   if(treeRoot==null){
    treeRoot=new ComponentBranch(InputPath(),"pending");components.Nodes.Add(NewNode(treeRoot));
    empty.Visible=false;components.Visible=true;
   }
   var choice=new ComponentChoice(item.Source,"",item);
   var branch=new ComponentBranch(item.Source,item.Id.ToString(G.CI),choice);
   treeRoot.Children.Add(branch);choices.Add(choice);
   components.Nodes[0].Nodes.Add(NewNode(branch));added=true;
  }
  if(!added)return;
  components.Nodes[0].Expand();RefreshChecks();SelectionState();
  if(choices.Count>0&&selectedSource==""){FocusNode(components.Nodes[0].Nodes[0]);ShowComponent(0);}
 }
 void LoadCatalog(Job catalog,ComponentChoice original,string[] kept,string focus,string[] hidden=null){
  ResetList("표시할 부품이 없습니다.\n실행 기록을 확인하세요.");
  try{
   original.CheckVersion();
   if(catalog.CatalogTree==null){
    var previews=new List<ComparePart>();
    try{previews=CompareBook.Final(catalog.ReviewIndex);}
    catch(Exception e){log.AppendText("미리보기 목록 확인  "+e.Message+"\r\n");}
    catalog.BuildCatalogTree(original.Source,previews);
   }
   rootFile=original;treeRoot=catalog.CatalogTree;catalogRows=catalog.CatalogChoices;
   if(hidden!=null)hiddenComponents.UnionWith(hidden);
   var keep=new HashSet<string>(kept??new string[0],StringComparer.OrdinalIgnoreCase);
   foreach(var item in catalogRows)
    item.Chosen=item.Available&&(keep.Contains(item.Source)||!catalog.CatalogAssembly&&kept==null);
   RebuildTree(focus);
   if(idealized!=null)MarkResults();
   if(catalog.Errors>0)log.AppendText("읽지 못한 부품 "+catalog.Errors+"개는 목록에서 선택할 수 없습니다. 미리보기 보고서를 확인하세요.\r\n");
   log.AppendText("대상 "+AvailableCount+"개   ·   체크한 부품만 처리합니다.\r\n");
  }catch(Exception ex){FailCatalog(ex.Message);}
 }
 void FailCatalog(string message){
  ResetList("부품 목록을 읽지 못했습니다.\n[다시 읽기]로 재시도하세요.");
  status.Text="부품 목록 확인 필요";log.AppendText(message+"\r\n");ClearViews("실행 기록을 확인하세요");SelectionState();
 }
 void FinishCatalog(string problem,ComponentChoice original){
  if(problem!=null){FailCatalog(problem);return;}
  string[] kept=active.CatalogAssembly?choices.Where(c=>c.Chosen).Select(c=>c.Source).ToArray():null;
  LoadCatalog(active,original,kept,selectedSource);
 }
}
}
