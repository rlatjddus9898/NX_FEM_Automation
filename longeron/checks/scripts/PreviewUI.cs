// Linux/Mono + Xvfb smoke test. test_assembly.py --ui supplies an isolated input directory.
using System;
using System.Drawing;
using System.Reflection;
using System.Windows.Forms;
using System.IO;
using System.Linq;
class PreviewUI {
 static void Check(bool ok,string caption){
  if(!ok)throw new Exception("FAILED "+caption);
  Console.WriteLine("PASS "+caption);
 }
 [STAThread] static void Main(string[] args){
  Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
  var type=Assembly.LoadFrom(args[0]).GetType("Longeron.MainWindow");
  var form=(Form)Activator.CreateInstance(type);
  var flags=BindingFlags.Instance|BindingFlags.Public|BindingFlags.NonPublic;
  Func<string,object> field=n=>type.GetField(n,flags).GetValue(form);
  Func<string,TextBox> box=n=>(TextBox)field(n);
  Func<string,Button> button=n=>(Button)field(n);
  var view=(Control)field("view");var after=(Control)field("after");
  var modes=(Button[])field("modes");var scene=(ComboBox)field("scene");
  var split=(Control)field("splitBodies");var quads=(Control)field("quads");
  var splitFile=(LinkLabel)field("splitFile");var stats=(Label)field("stats");
  var bodies=modes.Single(b=>b.Text=="분할 바디");var quad=modes.Single(b=>b.Text=="QUAD");
  var run=button("run");var pre=button("preview");var fem=button("fem");
  var target=(ComboBox)field("target");var tabs=(TabControl)field("tabs");
  var policy=(ComboBox)field("stepPolicy");var curved=(CheckBox)field("curvedOuter");var summary=(Label)field("stepSummary");
  var limit=((System.Collections.Generic.Dictionary<string,NumericUpDown>)field("nums"))["StepLimit"];
  var reference=(ComboBox)field("reference");
  Action checkPolicyLayout=()=>{
   var page=tabs.TabPages[1];
   Check(policy.Bottom<=limit.Top&&limit.Bottom<=curved.Top&&curved.Bottom<=summary.Top&&summary.Bottom<=reference.Top&&
    policy.Right<=page.ClientSize.Width&&limit.Right<=page.ClientSize.Width&&summary.Right<=page.ClientSize.Width&&
    summary.Bottom<=page.ClientSize.Height&&summary.PreferredHeight<=summary.Height,"step options and effective heights fit the tab");
  };
  var grid=(DataGridView)field("components");
  int dataErrors=0;
  grid.DataError+=(sender,args0)=>{dataErrors++;Console.Error.WriteLine("Grid error "+args0.RowIndex+","+args0.ColumnIndex+" "+args0.Exception);};
  Action verifyCells=()=>{
   grid.Refresh();
   foreach(DataGridViewRow row in grid.Rows){
    var check=row.Cells[0];
    if(!(check is DataGridViewCheckBoxCell)||!(check.Value is bool)||!(check.FormattedValue is bool))
     throw new Exception("Invalid checkbox in row "+(row.Index+1)+" ("+row.Cells[1].Value+"): "+
      check.GetType().Name+", value="+(check.Value??"<null>")+", formatted type="+check.FormattedValueType);
    for(int j=1;j<3;j++)
     if(!(row.Cells[j].Value is string)||!(row.Cells[j].FormattedValue is string))throw new Exception("Invalid text cell");
   }
   Check(dataErrors==0,"all checkbox and text cells format without DataError");
  };
  var click=grid.GetType().GetMethod("OnCellClick",BindingFlags.NonPublic|BindingFlags.Instance,null,new[]{typeof(DataGridViewCellEventArgs)},null);
  Action<int,int> cell=(i,col)=>click.Invoke(grid,new object[]{new DataGridViewCellEventArgs(col,i)});
  Func<int,bool> chosen=i=>(bool)grid.Rows[i].Cells[0].Value;
  Func<string> label=()=>(string)view.GetType().GetField("Label").GetValue(view);
  Func<string> resultLabel=()=>(string)after.GetType().GetField("Label").GetValue(after);
  string input=Path.GetFullPath("입력 자료");
  Func<string,int> count=pattern=>Directory.GetFiles(input,pattern,SearchOption.TopDirectoryOnly).Length;
  Func<string,bool> splitResult=name=>{
   string filename=name+"_split.prt",path=Path.Combine(input,filename);
   if(!split.Visible||!splitFile.Visible||!File.Exists(path)||!String.Equals(splitFile.Tag as string,path))return false;
   // The simulated NX writer stores the reopened polygon records in the test PRT.
   int n=File.ReadAllText(path).Split(new[]{"B|"},StringSplitOptions.None).Length-1;
   return n>3&&split.GetType().GetField("Label").GetValue(split).ToString().Contains(filename)&&
    stats.Text.Contains("단차 채움 4곳")&&stats.Text.Contains("원본 면 88개")&&stats.Text.Contains("분할 바디 "+n+"개");
  };
  Func<string,bool> pair=name=>view.Visible&&after.Visible&&!quads.Visible&&modes[0].Enabled&&
   label().Contains(name+".prt")&&resultLabel().Contains(name+"_i.prt")&&splitResult(name)&&
   view.Right<=after.Left&&after.Bottom<=split.Top&&split.Bottom<=stats.Top&&stats.Right<=splitFile.Left;
  Action checkDepth=()=>{
   using(var image=new Bitmap(split.Width,split.Height))split.DrawToBitmap(image,split.ClientRectangle);
   var ids=(int[])split.GetType().GetField("owners",flags).GetValue(split);
   Check(ids!=null&&ids.Length==split.Width*split.Height&&ids.Where(id=>id>0).Distinct().Count()>3,
         "multiple independent bodies visible in depth buffer");
  };
  Action<string> inspect=name=>{
   bodies.PerformClick();
   Check(splitResult(name)&&!view.Visible&&!after.Visible&&!quads.Visible,
         name+"_split.prt shows its own file path and actual fill, face and body counts");
   checkDepth();
  };
  var timer=new Timer{Interval=140};int k=0;bool live=false,draft=false,complete=false;int settle=0;
  Func<int> dots=()=> (int)view.GetType().GetProperty("PinCount").GetValue(view,null);
  Action<string> seen=stage=>File.WriteAllText(Path.Combine(Environment.GetEnvironmentVariable("TEST_DATA"),"ui-"+stage+".seen"),"ok");
  Action<string> shot=n=>{
   form.Refresh();
   using(var bmp=new Bitmap(form.ClientSize.Width,form.ClientSize.Height)){
    if(Environment.GetEnvironmentVariable("LR_MEMORY_DISPLAY")=="1")form.DrawToBitmap(bmp,new Rectangle(Point.Empty,form.ClientSize));
    else using(var g=Graphics.FromImage(bmp))g.CopyFromScreen(form.PointToScreen(Point.Empty),Point.Empty,form.ClientSize);
    bmp.Save(Path.Combine(args[1],n+".png"),System.Drawing.Imaging.ImageFormat.Png);
   }
  };
  form.Shown+=(s,e)=>{timer.Start();};
  timer.Tick+=(s,e)=>{
   try{
    if((bool)field("busy")){
     settle=3;
     if(k==4&&view.Visible&&modes[1].Enabled&&label().Contains("top_rail_b.prt")){
      if(!live&&dots()==0&&!after.Visible){live=true;seen("input");}
      if(live&&!draft&&dots()==7&&!after.Visible){draft=true;seen("markers");}
      if(draft&&!complete&&after.Visible){complete=true;seen("comparison");}
     }
     return;
    }
    if(settle>0){settle--;return;}
    switch(k++){
     case 0:
      Check(tabs.TabPages.Count==2&&tabs.TabPages[0].Text=="작업"&&tabs.TabPages[1].Text=="이상화 · FEM 설정","only work and settings tabs");
      Check(!pre.Enabled&&!run.Enabled&&!fem.Enabled&&!bodies.Enabled&&!splitFile.Visible,"empty input disables execution and split preview");
      shot("finalhome");box("file").Text=Path.Combine(input,"Frame_assy.prt");settle=6;break;
     case 1:
      Check(box("folder").Text==input&&pre.Enabled&&!run.Enabled&&!fem.Enabled,"input folder and no implicit batch");
      Check(grid.Visible&&grid.Rows.Count==4,"auto inventory shows three unique components and one unresolved row");
      Check(grid.Rows[3].Cells[1].Value.ToString().Contains("lost.prt")&&grid.Rows[3].Cells[2].Value.ToString()=="참조 미해결",
            "missing reference keeps its name and status");
      verifyCells();
      cell(3,0);
      Check(!chosen(3)&&!run.Enabled,"unresolved component cannot be checked");
      var key=grid.GetType().GetMethod("OnKeyDown",flags,null,new[]{typeof(KeyEventArgs)},null);
      key.Invoke(grid,new object[]{new KeyEventArgs(Keys.Space)});
      Check(!chosen(3)&&!run.Enabled,"Space also skips an unresolved component");
      Check((string)grid.Rows[0].Cells[1].Value=="top_rail_b.prt"&&(string)grid.Rows[1].Cells[1].Value=="baseframe.prt"&&
            (string)grid.Rows[2].Cells[1].Value=="st_longeron.prt","NX assembly order and filenames");
      cell(0,1);
      Check(view.Visible&&modes[1].Enabled&&label().Contains("top_rail_b.prt")&&dots()==0&&!after.Visible,"single click displays top rail without editing");
      Check(!chosen(0)&&!chosen(1)&&!chosen(2)&&!run.Enabled,"preview independent of checkboxes");
      cell(0,0);cell(1,1);
      Check(chosen(0)&&!chosen(1)&&!chosen(2)&&label().Contains("baseframe.prt")&&modes[1].Enabled,"switch preview without changing checked components");
      button("selectAll").PerformClick();
      Check(chosen(0)&&chosen(1)&&chosen(2)&&!chosen(3),"select all skips unresolved references");
      verifyCells();
      button("selectAll").PerformClick();Check(!chosen(0)&&!chosen(1)&&!chosen(2)&&!run.Enabled,"clear all");
      cell(2,0);cell(0,0);
      Check(run.Enabled&&chosen(0)&&!chosen(1)&&chosen(2)&&label().Contains("top_rail_b.prt"),"two checked with the top rail on screen");
      Check(count("*.fem")==0&&count("*_i.prt")==0&&Directory.GetDirectories(input,"Longeron_*").Length==1,"one read-only pass for all previews");
      shot("input");tabs.SelectedIndex=1;break;
     case 2:
      Check(limit.Value==0&&reference.SelectedIndex==0&&reference.Items.Count==3,"default automatic height and Inner Surface");
      Check(policy.SelectedIndex==1&&policy.Text=="완화"&&curved.Enabled&&!curved.Checked&&
       summary.Text.Contains("NX 최대 10 mm")&&summary.Text.Contains("후속 채움 높이 제한 없음"),"relaxed defaults, optional outer curves");
      checkPolicyLayout();
      shot("settings");
      curved.Checked=true;policy.SelectedIndex=0;
      Check(policy.Text=="기존"&&!curved.Enabled&&!curved.Checked&&summary.Text.Contains("NX 최대 5 mm"),
       "strict mode clears outer curves and restores 5 mm");
      policy.SelectedIndex=2;
      Check(policy.Text=="제한 해제"&&curved.Enabled&&!curved.Checked&&summary.Text.Contains("모두 높이 제한 없음"),
       "unlimited automatic height in both stages");
      curved.Checked=true;limit.Value=4.5m;
      Check(summary.Text.Contains("모두 최대 4.5 mm")&&summary.Text.Contains("개수 제한 없이"),"manual height overrides unlimited height but not wall count");
      limit.Value=0;
      Check(summary.Text.Contains("모두 높이 제한 없음"),"clearing the manual limit restores automatic height");
      limit.Value=4.5m;reference.SelectedIndex=2;tabs.SelectedIndex=0;
      cell(2,1);Check(label().Contains("st_longeron.prt")&&modes[1].Enabled&&chosen(0)&&chosen(2),"third preview from cache");
      cell(0,1);break;
     case 3:Check(run.Text=="일괄 이상화 실행"&&fem.Text=="FEM 생성","independent action buttons");
      run.PerformClick();break;
     case 4:Check(live&&draft&&complete,"input, draft markers and verified output during the run");
      var active=field("active");
      var settings=active.GetType().GetField("Cfg").GetValue(active);
      Check((int)settings.GetType().GetField("StepPolicy").GetValue(settings)==2&&
       (bool)settings.GetType().GetField("CurvedOuter").GetValue(settings),"detection policy and outer curve option reach the batch");
      string request=File.ReadAllText(Path.Combine((string)active.GetType().GetField("Dir").GetValue(active),"job.json"));
      Check(request.Contains("\"step_policy\":\"unlimited\"")&&request.Contains("\"curved_outer\":true")&&
       request.Contains("\"step_unlimited\":false")&&request.Contains("\"step_mm\":4.5"),"NX receives the chosen policy, curved outer option and manual height");
      Check((double)settings.GetType().GetField("StepLimit").GetValue(settings)==4.5&&
       (bool)settings.GetType().GetField("Flatten").GetValue(settings)&&
       (int)settings.GetType().GetField("Reference").GetValue(settings)==2,"flatten, changed limit and Auto reach the batch");
      Check(grid.Rows[0].Cells[2].Value.ToString().StartsWith("보존")&&grid.Rows[1].Cells[2].Value.ToString()=="","kept ranges shown only on checked parts");
      verifyCells();
      Check(grid.Columns[2].Visible&&grid.GetCellDisplayRectangle(2,0,false).Right<=grid.ClientSize.Width&&
       grid.Rows[0].Cells[2].ToolTipText.Contains("180 ~ 205 mm")&&grid.Rows[0].Cells[2].ToolTipText.Contains("방열"),
       "protected thermal interface is shown with its range and reason");
      Check(scene.Items.Count==2&&pair("top_rail_b")&&dots()==7&&bodies.Enabled&&!quad.Enabled,
            "original, saved shell and split solids all shown before meshing without a mode click");
      checkDepth();
      Check(count("*_i.prt")==2&&count("*_split.prt")==2&&count("*.fem")==0,"idealize saves split solids and sheets without FEM");
      Check(File.Exists(Path.Combine(input,"top_rail_b_i.prt"))&&File.Exists(Path.Combine(input,"st_longeron_i.prt"))&&
       !File.Exists(Path.Combine(input,"baseframe_i.prt")),"only checked PRTs published");
      Check(fem.Enabled&&target.Items.Count==3&&target.SelectedIndex==0,"FEM can process all or one idealized part");
      Check(ReferenceEquals(view.GetType().GetField("Eye").GetValue(view),after.GetType().GetField("Eye").GetValue(after)),"shared camera");
      Check(view.Width==after.Width&&view.Height==after.Height,"equal viewports");
      var eye=view.GetType().GetField("Eye").GetValue(view);
      Check(ReferenceEquals(eye,split.GetType().GetField("Eye").GetValue(split)),"split camera linked to both comparison panes");
      shot("finalpreview");
      var wheel=view.GetType().GetMethod("OnMouseWheel",BindingFlags.NonPublic|BindingFlags.Instance);
      wheel.Invoke(view,new object[]{new MouseEventArgs(MouseButtons.None,0,50,100,120)});
      Check((double)eye.GetType().GetField("zoom",flags).GetValue(eye)>1,"linked mouse wheel zoom");
      button("fit").PerformClick();
      Check((double)eye.GetType().GetField("zoom",flags).GetValue(eye)==1,"fit restores scale");modes[1].PerformClick();break;
     case 5:Check(view.Visible&&!after.Visible&&!split.Visible&&!splitFile.Visible,"input alone");modes[2].PerformClick();break;
     case 6:Check(!view.Visible&&after.Visible&&!split.Visible&&!splitFile.Visible,"output alone");shot("split");
      inspect("top_rail_b");shot("splitbodies");
      cell(0,1);Check(pair("top_rail_b"),"row click restores the PRT pair from split body view");
      scene.SelectedIndex=1;break;
     case 7:Check(modes[1].Enabled&&dots()==0&&modes[2].Enabled&&label().Contains("st_longeron.prt"),"second comparison uses its own source without stale marks");
      cell(1,1);
      Check(view.Visible&&label().Contains("baseframe.prt")&&!after.Visible&&!modes[2].Enabled&&!bodies.Enabled&&!chosen(1)&&
            !split.Visible&&!splitFile.Visible&&splitFile.Tag==null,"unprocessed row clears the previous split and link");
      cell(0,1);Check(pair("top_rail_b")&&dots()==7,"one row click restores both the original PRT and the matching _i.prt");
      modes[1].PerformClick();cell(0,1);
      Check(pair("top_rail_b"),"reselecting the same row restores both sides from input-only mode");
      modes[2].PerformClick();cell(2,1);
      Check(pair("st_longeron")&&dots()==0&&chosen(0)&&chosen(2),"second left row replaces both sides without changing checks or reusing pins");
      shot("rowpair");
      inspect("st_longeron");
      cell(3,1);Check(!after.Visible&&!modes[0].Enabled&&!modes[2].Enabled&&!bodies.Enabled,"unresolved row clears the previous result");
      cell(0,1);((CheckBox)field("pins")).Checked=false;
      form.Size=form.MinimumSize;break;
     case 8:Check(pair("top_rail_b")&&!((CheckBox)field("pins")).Checked,"all three previews fit at minimum size");
      checkDepth();shot("small");
      Check(quad.Right<=((Control)field("pins")).Left&&((Control)field("pins")).Right<=button("fit").Left,"viewer controls fit at minimum window size");
      inspect("top_rail_b");
      tabs.SelectedIndex=1;checkPolicyLayout();shot("settings-small");tabs.SelectedIndex=0;
      form.ClientSize=new Size(1250,820);target.SelectedIndex=1;fem.PerformClick();break;
     case 9:
      Check(scene.Items.Count==1&&count("*.fem")==1&&count("*_i.prt")==2,"only selected idealized part was meshed");
      Check(quad.Enabled&&quads.Visible&&!split.Visible&&!splitFile.Visible,"QUAD shown after FEM generation");shot("mesh");
      inspect("top_rail_b");
      cell(0,1);Check(pair("top_rail_b")&&quad.Enabled,"left row restores the comparison after FEM");
      cell(2,1);Check(pair("st_longeron")&&!quad.Enabled&&bodies.Enabled,"other successful comparison survives a one-part FEM run");
      cell(0,1);Check(pair("top_rail_b")&&quad.Enabled,"matching mesh remains available after switching rows");
      target.SelectedIndex=0;fem.PerformClick();break;
     case 10:
      Check(scene.Items.Count==2&&count("*.fem")==3,"all parts meshed and earlier FEM preserved");
      cell(2,1);Check(pair("st_longeron")&&quad.Enabled,"comparison survives batch FEM");
      inspect("st_longeron");
      box("file").Text=Path.Combine(input,"top_rail_b_i.prt");break;
     case 11:
      Check(grid.Rows.Count==0&&!run.Enabled&&!pre.Enabled&&fem.Enabled&&target.Items.Count==1,"existing PRT enables direct FEM only");
      fem.PerformClick();break;
     case 12:
      Check(((Control)field("quads")).Visible&&count("*.fem")==4&&count("*_i.prt")==2,"direct FEM preserves PRT files");
      box("file").Text=Path.Combine(input,"Frame_assy.prt");settle=6;break;
     case 13:
      Check(grid.Rows.Count==4&&!chosen(3)&&!run.Enabled&&grid.Rows[3].Cells[2].Value.ToString()=="참조 미해결",
            "assembly reload restores the unresolved status without carrying selections over");
      cell(2,1);Check(label().Contains("st_longeron.prt")&&!after.Visible&&!modes[2].Enabled&&!quad.Enabled&&!bodies.Enabled,
            "assembly reload discards all old comparison pairs and meshes");
      verifyCells();
      Check(dataErrors==0,"no grid errors during preview, batch, FEM and input change");
      // Probe the fallback separately, without injecting a bad value into the live grid.
      var onError=type.GetMethod("ComponentDataError",flags);
      var probe=new DataGridViewDataErrorEventArgs(new FormatException("TEST_FORMAT_ERROR"),0,3,DataGridViewDataErrorContexts.Formatting);
      onError.Invoke(form,new object[]{grid,probe});
      onError.Invoke(form,new object[]{grid,probe});
      string messages=box("log").Text;
      Check(!probe.ThrowException&&messages.Contains("4행 선택")&&messages.IndexOf("TEST_FORMAT_ERROR")>=0&&
       messages.IndexOf("TEST_FORMAT_ERROR")==messages.LastIndexOf("TEST_FORMAT_ERROR"),"repeated format errors log the cell once");
      timer.Stop();form.Close();break;
    }
   }catch(Exception ex){Console.Error.WriteLine(ex+"\n"+box("log").Text);timer.Stop();Environment.ExitCode=1;form.Close();}
  };Application.Run(form);
 }
}
