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
  var run=button("run");var pre=button("preview");
  var timer=new Timer{Interval=140};int k=0;bool live=false,draft=false,complete=false;int settle=0;
  Func<int> dots=()=> (int)view.GetType().GetProperty("PinCount").GetValue(view,null);
  Action<string> shot=n=>{
   form.Refresh();
   using(var bmp=new Bitmap(form.ClientSize.Width,form.ClientSize.Height)){
    using(var g=Graphics.FromImage(bmp))g.CopyFromScreen(form.PointToScreen(Point.Empty),Point.Empty,form.ClientSize);
    bmp.Save(Path.Combine(args[1],n+".png"),System.Drawing.Imaging.ImageFormat.Png);
   }
  };
  form.Shown+=(s,e)=>{box("folder").Text="Longeron_results";box("runner").Text=Path.GetFullPath("NXBIN/run_journal.exe");timer.Start();};
  timer.Tick+=(s,e)=>{
   try{
    if(!run.Enabled){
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
     case 0:shot("finalhome");box("file").Text="입력 자료/lframe_ASSY.prt";break;
     case 1:Check(pre.Enabled,"input preview available");pre.PerformClick();break;
     case 2:Check(view.Visible&&dots()==7&&!after.Visible&&!modes[2].Enabled,"preview only shows input and 7 candidates");
      Check(Directory.GetFiles("Longeron_results","*.fem",SearchOption.AllDirectories).Length==0&&Directory.GetFiles("Longeron_results","*_i.prt",SearchOption.AllDirectories).Length==0,"no PRT or FEM published by preview");
      shot("input");break;
     case 3:Check(run.Text.Contains(".fem"),"normal run still selected");run.PerformClick();break;
     case 4:Check(live&&draft&&complete,"input, draft markers and verified output during the run");
      Check(scene.Items.Count==3&&view.Visible&&after.Visible&&dots()==7&&modes[3].Enabled,"source matched with the correct output and mesh");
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
     case 6:Check(!view.Visible&&after.Visible,"output alone");modes[3].PerformClick();break;
     case 7:Check(((Control)field("quads")).Visible,"QUAD alone");shot("mesh");scene.SelectedIndex=1;break;
     case 8:Check(!modes[1].Enabled&&dots()==0&&modes[2].Enabled,"fallback PRT boundary without stale input");
      scene.SelectedIndex=0;modes[0].PerformClick();((CheckBox)field("pins")).Checked=false;
      form.Size=form.MinimumSize;break;
     case 9:Check(view.Visible&&after.Visible&&!((CheckBox)field("pins")).Checked,"comparison at minimum size");shot("small");
      form.ClientSize=new Size(1250,820);((ComboBox)field("source")).SelectedIndex=0;run.PerformClick();break;
     case 10:Check(scene.Items.Count==6&&view.Visible&&after.Visible,"demo stage pair");scene.SelectedIndex=3;break;
     case 11:Check(view.Visible&&after.Visible,"split stage comparison");shot("split");timer.Stop();form.Close();break;
    }
   }catch(Exception ex){Console.Error.WriteLine(ex+"\n"+box("log").Text);timer.Stop();Environment.ExitCode=1;form.Close();}
  };Application.Run(form);
 }
}
