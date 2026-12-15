// Linux/Mono + Xvfb smoke test. test_assembly.py --ui supplies an isolated input directory.
using System;
using System.Drawing;
using System.Reflection;
using System.Windows.Forms;
using System.IO;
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
  var run=button("run");var pre=button("preview");var fem=button("fem");
  var target=(ComboBox)field("target");var tabs=(TabControl)field("tabs");
  string input=Path.GetFullPath("입력 자료");
  Func<string,int> count=pattern=>Directory.GetFiles(input,pattern,SearchOption.TopDirectoryOnly).Length;
  var timer=new Timer{Interval=140};int k=0;bool live=false,draft=false,complete=false;int settle=0;
  Func<int> dots=()=> (int)view.GetType().GetProperty("PinCount").GetValue(view,null);
  Action<string> shot=n=>{
   form.Refresh();
   using(var bmp=new Bitmap(form.ClientSize.Width,form.ClientSize.Height)){
    using(var g=Graphics.FromImage(bmp))g.CopyFromScreen(form.PointToScreen(Point.Empty),Point.Empty,form.ClientSize);
    bmp.Save(Path.Combine(args[1],n+".png"),System.Drawing.Imaging.ImageFormat.Png);
   }
  };
  form.Shown+=(s,e)=>{timer.Start();};
  timer.Tick+=(s,e)=>{
   try{
    if((bool)field("busy")){
     settle=3;
     if(k==4){
      if(view.Visible&&modes[1].Enabled)live=true;
      if(view.Visible&&dots()==7&&!after.Visible)draft=true;
      if(view.Visible&&after.Visible)complete=true;
     }
     return;
    }
    if(settle>0){settle--;return;}
    switch(k++){
     case 0:
      Check(tabs.TabPages.Count==2&&tabs.TabPages[0].Text=="작업"&&tabs.TabPages[1].Text=="FEM 설정","only work and FEM settings tabs");
      Check(!pre.Enabled&&!run.Enabled&&!fem.Enabled,"empty input disables execution");
      shot("finalhome");box("file").Text=Path.Combine(input,"lframe_ASSY.prt");break;
     case 1:Check(pre.Enabled&&run.Enabled&&!fem.Enabled,"source enables preview and idealization only");
      Check(box("folder").Text==input,"input directory selected automatically");pre.PerformClick();break;
     case 2:Check(view.Visible&&dots()==7&&!after.Visible&&!modes[2].Enabled,"preview only shows input and 7 candidates");
      Check(count("*.fem")==0&&count("*_i.prt")==0,"no PRT or FEM published by preview");
      shot("input");break;
     case 3:Check(run.Text=="이상화 실행"&&fem.Text=="FEM 생성","independent action buttons");
      run.PerformClick();break;
     case 4:Check(live&&draft&&complete,"input, draft markers and verified output during the run");
      Check(scene.Items.Count==3&&view.Visible&&after.Visible&&dots()==7&&!modes[3].Enabled,"source and final split result before meshing");
      Check(count("*_i.prt")==3&&count("*.fem")==0,"idealize saves only split parts");
      Check(fem.Enabled&&target.Items.Count==4&&target.SelectedIndex==0,"FEM can process all or one idealized part");
      Check(ReferenceEquals(view.GetType().GetField("Eye").GetValue(view),after.GetType().GetField("Eye").GetValue(after)),"shared camera");
      Check(view.Width==after.Width&&view.Height==after.Height,"equal viewports");
      var eye=view.GetType().GetField("Eye").GetValue(view);
      shot("finalpreview");
      var wheel=view.GetType().GetMethod("OnMouseWheel",BindingFlags.NonPublic|BindingFlags.Instance);
      wheel.Invoke(view,new object[]{new MouseEventArgs(MouseButtons.None,0,50,100,120)});
      Check((double)eye.GetType().GetField("zoom",flags).GetValue(eye)>1,"linked mouse wheel zoom");
      button("fit").PerformClick();
      Check((double)eye.GetType().GetField("zoom",flags).GetValue(eye)==1,"fit restores scale");modes[1].PerformClick();break;
     case 5:Check(view.Visible&&!after.Visible,"input alone");modes[2].PerformClick();break;
     case 6:Check(!view.Visible&&after.Visible,"output alone");shot("split");scene.SelectedIndex=1;break;
     case 7:Check(!modes[1].Enabled&&dots()==0&&modes[2].Enabled,"no stale input when only output is available");
      scene.SelectedIndex=0;modes[0].PerformClick();((CheckBox)field("pins")).Checked=false;
      form.Size=form.MinimumSize;break;
     case 8:Check(view.Visible&&after.Visible&&!((CheckBox)field("pins")).Checked,"comparison at minimum size");shot("small");
      form.ClientSize=new Size(1250,820);target.SelectedIndex=1;fem.PerformClick();break;
     case 9:
      Check(scene.Items.Count==1&&count("*.fem")==1&&count("*_i.prt")==3,"only selected idealized part was meshed");
      Check(modes[3].Enabled&&((Control)field("quads")).Visible,"QUAD shown after FEM generation");shot("mesh");
      target.SelectedIndex=0;fem.PerformClick();break;
     case 10:
      Check(scene.Items.Count==3&&count("*.fem")==4,"all parts meshed and earlier FEM preserved");
      box("file").Text=Path.Combine(input,"Longeron-B_i.prt");break;
     case 11:
      Check(!run.Enabled&&!pre.Enabled&&fem.Enabled&&target.Items.Count==1,"existing PRT enables direct FEM only");
      fem.PerformClick();break;
     case 12:
      Check(((Control)field("quads")).Visible&&count("*.fem")==5&&count("*_i.prt")==3,"direct FEM preserves PRT files");
      timer.Stop();form.Close();break;
    }
   }catch(Exception ex){Console.Error.WriteLine(ex+"\n"+box("log").Text);timer.Stop();Environment.ExitCode=1;form.Close();}
  };Application.Run(form);
 }
}
