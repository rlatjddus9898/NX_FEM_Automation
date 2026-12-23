using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace Longeron {
partial class MainWindow {
 // Keep the CAD preview, the last publication and the FEM state separate per root.
 // Only one root is sent to NX at a time, so a component never inherits another
 // assembly's reference path or destination.
 // Only selection and the source catalog are shared by both generation modes.
 sealed class Publication {
  public string History,Message;
  public Job Last,Results;
  public ComparePart[] Pairs;
  public int Target;
 }
 sealed class RegisteredInput {
  public string PathName,Focus;
  public Job Catalog;
  public Publication Shown,Other;
  public int Method=-1;
  public bool Balance=false,KeepRibs=true,RelaxRibs=true;
  public ComponentChoice Original;
  public ComponentChoice[] Snapshot;
  public string[] Checked,Hidden;
  public bool NameConflict;
  public override string ToString(){return Path.GetFileName(PathName)+(NameConflict?"    ·    "+Path.GetDirectoryName(PathName):"");}
 }
 readonly List<RegisteredInput> inputs=new List<RegisteredInput>();
 readonly ToolTip tips=new ToolTip{InitialDelay=350,AutoPopDelay=16000};
 RegisteredInput current;
 Job currentCatalog;
 bool switching;
 Label inputTitle;
 Button browse,removeInput,openIdeal,runnerButton,runAll;
 ComboBox inputPicker;
 void InputControls(TabPage page){
  browse=Btn(page,"＋  PRT 불러오기",16,9,144,33,()=>PickFiles(false),true);
  tips.SetToolTip(browse,"PRT 또는 STEP을 여러 개 등록할 수 있습니다. 아래 목록에서 작업할 입력을 전환하세요.");
  inputTitle=TextAt(page,"입력 0개",162,9,82,33,true,8.5f);
  inputTitle.TextAlign=ContentAlignment.MiddleCenter;
  preview=Btn(page,"다시 읽기",245,9,96,33,()=>BeginJob(Settings.Preview));
  tips.SetToolTip(preview,"현재 입력의 조립 구조를 다시 읽고 체크와 미리보기를 초기화합니다.");
  file=Add(page,new TextBox{AccessibleName="입력 파일 경로",BorderStyle=BorderStyle.FixedSingle},16,53,234,29);
  tips.SetToolTip(file,"경로를 붙여 넣거나 PRT·STEP 파일을 끌어오세요.");
  inputPicker=Add(page,new ComboBox{Name="inputPicker",AccessibleName="등록된 입력 전환",DropDownStyle=ComboBoxStyle.DropDownList,
     DropDownWidth=600,Visible=false,MaxDropDownItems=14},16,52,234,29);
  inputPicker.SelectedIndexChanged+=(s,e)=>{
   if(!switching&&!busy&&inputPicker.SelectedItem!=null)ActivateInput((RegisteredInput)inputPicker.SelectedItem,true);
  };
  removeInput=Btn(page,"입력 제거",257,50,84,30,RemoveCurrentInput);
  tips.SetToolTip(removeInput,"현재 입력만 목록에서 뺍니다. 디스크에 있는 파일은 유지합니다.");
 }
 void PickFiles(bool direct){
  if(busy)return;
  using(var dlg=new OpenFileDialog{Title=direct?"이상화한 PRT 열기":"PRT 또는 STEP 불러오기",
    Filter=direct?"이상화된 부품|*_i.prt":"NX 부품과 조립품, STEP|*.prt;*.step;*.stp|이상화된 부품|*_i.prt",
    Multiselect=true,CheckFileExists=true,RestoreDirectory=true}){
   if(dlg.ShowDialog(this)==DialogResult.OK)RegisterInputs(dlg.FileNames);
  }
 }
 RegisteredInput Register(string name){
  var found=inputs.FirstOrDefault(i=>ComparePart.Matches(i.PathName,name));
  if(found!=null)return found;
  var item=new RegisteredInput{PathName=Path.GetFullPath(name)};
  inputs.Add(item);
  return item;
 }
 void RegisterInputs(IEnumerable<string> paths){
  if(busy)return;
  var entries=paths.Where(p=>File.Exists(p)&&CadFile(p)).Select(Register).ToList();
  if(entries.Count==0)return;
  tabs.SelectedIndex=0;
  ActivateInput(entries.FirstOrDefault(entry=>entry!=current)??entries[0],true);
 }
 Publication CaptureResults(){
  return new Publication{Last=active,Results=idealized,Pairs=published.ToArray(),
   Target=target.SelectedIndex,History=log.Text,Message=status.Text};
 }
 void RestoreResults(Publication result){
  published.Clear();
  active=result==null?currentCatalog:result.Last;
  idealized=result==null?null:result.Results;
  SetTargets();
  if(result==null){
   log.Text="선택한 부품 "+choices.Count(c=>c.Available&&c.Chosen)+"개   ·   "+method.Text;
   return;
  }
  published.AddRange(result.Pairs);log.Text=result.History;
  if(result.Target>=0&&result.Target<target.Items.Count)target.SelectedIndex=result.Target;
 }
 void ChangeMethod(){
  if(switching||busy||DirectFem())return;
  if(current==null||currentCatalog==null){
   SetMode();
   if(!outputs.Any(p=>p.HasData))ClearViews(current==null?"PRT 또는 STEP 파일을 불러오세요":Path.GetFileName(InputPath()));
   return;
  }
  var incoming=current.Other;
  current.Other=CaptureResults();
  RestoreResults(incoming);
  scene.Items.Clear();scene.Enabled=scene.Visible=false;
  SetMode();MarkResults();UpdateReportButtons(active==currentCatalog);
  if(components.SelectedNode!=null)PreviewNode(components.SelectedNode);
  else ClearViews(Path.GetFileName(InputPath()));
  if(incoming!=null&&incoming.Last!=currentCatalog)status.Text=incoming.Message;
 }
 void CaptureInput(){
  if(current==null)return;
  current.Original=rootFile;
  current.Catalog=currentCatalog;
  current.Focus=selectedSource;
  current.Checked=choices.Where(c=>c.Available&&c.Chosen).Select(c=>c.Source).ToArray();
  current.Hidden=HiddenComponents();
  current.Snapshot=choices.Where(c=>c.Available).ToArray();
  current.Method=method.SelectedIndex;
  current.Balance=balance.Checked;current.KeepRibs=keepRibs.Checked;current.RelaxRibs=relaxRibs.Checked;
  current.Shown=CaptureResults();
 }
 void RemoveCurrentInput(){
  if(busy||current==null)return;
  int i=inputs.IndexOf(current);
  inputs.Remove(current);current=null;
  ActivateInput(inputs.Count==0?null:inputs[Math.Min(i,inputs.Count-1)],true);
 }
 void InputChanged(){
  if(switching||busy)return;
  string path=InputPath();
  var entry=CadFile(path)&&File.Exists(path)?Register(path):null;
  ActivateInput(entry,false,path);
 }
 void ActivateInput(RegisteredInput item,bool restore,string typed=""){
  if(busy||switching)return;
  if(restore&&item==current&&item!=null&&inputs.Count==inputPicker.Items.Count&&item.Shown!=null&&item.Shown.Last!=null)return;
  readInput.Stop();CaptureInput();current=item;
  switching=true;
  try{
   file.Text=item==null?typed:item.PathName;
   if(item!=null&&item.Method>=0&&!DirectFem())method.SelectedIndex=item.Method;
   balance.Checked=item==null?defaults.Balance:item.Balance;
   keepRibs.Checked=item==null?defaults.KeepRibs:item.KeepRibs;
   relaxRibs.Checked=item==null?defaults.RelaxRibs:item.RelaxRibs;
   inputPicker.BeginUpdate();
   try{
    foreach(var group in inputs.GroupBy(i=>Path.GetFileName(i.PathName),StringComparer.OrdinalIgnoreCase)){
     bool conflict=group.Count()>1;
     foreach(var entry in group)entry.NameConflict=conflict;
    }
    inputPicker.Items.Clear();
    inputPicker.Items.AddRange(inputs.Cast<object>().ToArray());
    inputPicker.SelectedItem=item;
   }finally{inputPicker.EndUpdate();}
   inputPicker.Visible=item!=null;file.Visible=item==null;
   inputTitle.Text="입력 "+inputs.Count+"개";
   tips.SetToolTip(inputPicker,item==null?"":item.PathName);
  }finally{switching=false;}
  string input=InputPath();
  active=idealized=currentCatalog=null;published.Clear();selectedSource="";reading=following=false;live=null;
  ResetList(DirectFem()?"이상화된 PRT를 불러왔습니다.":"PRT 또는 STEP 파일을 이곳에 놓으세요.");
  SetTargets();SetMode();view.ResetView();
  report.Text="검증 보고서";open.Enabled=report.Enabled=false;
  scene.Items.Clear();scene.Enabled=scene.Visible=false;
  ClearViews(input==""?"PRT 또는 STEP 파일을 불러오세요":input.Split('\\','/').Last());
  status.Text=input==""?"입력 파일 대기 중":DirectFem()?"FEM 생성 준비":"입력 파일 확인";
  stats.Text="";
  log.Text=DirectFem()?"[FEM 생성]을 누르면 선택한 이상화 부품에서 메시를 만듭니다.":
   "왼쪽 트리에서 파일명을 누르면 원본을 볼 수 있습니다. 처리할 부품은 체크하세요.";
  if(item==null)return;
  if(DirectFem())ShowDirectInput();
  if(restore&&item.Shown!=null&&item.Shown.Last!=null&&(DirectFem()||item.Original!=null&&item.Catalog!=null)){
   try{
    if(!DirectFem()){
     item.Original.CheckVersion();
     foreach(var c in item.Snapshot)c.CheckVersion();
    }else G.Require(File.Exists(input),"이상화 PRT가 없습니다.");
    currentCatalog=item.Catalog;RestoreResults(item.Shown);
    if(!DirectFem()){
     LoadCatalog(currentCatalog,item.Original,item.Checked,item.Focus,item.Hidden);
    }else if(active.Cfg!=null&&active.Cfg.CleanupMode==Settings.FemOnly)FillResults();
    SetMode();UpdateReportButtons(active==currentCatalog);status.Text=item.Shown.Message;
    return;
   }catch(Exception ex){
    active=idealized=currentCatalog=null;published.Clear();
    ResetList("입력 파일을 확인하세요.");SetTargets();SetMode();ClearViews("입력을 다시 읽습니다");
    log.AppendText(Environment.NewLine+ex.Message);
   }
  }
  if(!DirectFem()&&File.Exists(input)){
   status.Text="부품 목록 준비 중";empty.Text="부품 목록을 준비하고 있습니다.";readInput.Start();
  }
 }
 void SetRunAllState(){
  if(runAll==null)return;
  runAll.Enabled=!busy&&rootFile!=null&&AvailableCount>0;
  runAll.BackColor=runAll.Enabled?green:paper;
  runAll.ForeColor=runAll.Enabled?Color.White:muted;
 }
 void UpdateReportButtons(bool scan){
  open.Enabled=active!=null&&!scan&&Directory.Exists(active.OutputDir);
  report.Enabled=active!=null&&Directory.Exists(active.Dir)&&File.Exists(ReportPath());
  report.Text=scan?"미리보기 보고서":"검증 보고서";
  tips.SetToolTip(open,open.Enabled?active.OutputDir:"작업이 끝나면 결과 폴더를 엽니다.");
 }
}
}
