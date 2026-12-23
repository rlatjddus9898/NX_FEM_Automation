using ModuleView;
using System.Threading.Tasks;
using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Map=System.Collections.Generic.Dictionary<string,object>;

public sealed partial class PanelDesk:Form {
    internal static readonly Color Navy=Color.FromArgb(17,36,61),Blue=Color.FromArgb(21,94,177),Teal=Color.FromArgb(0,116,116),
        Ink=Color.FromArgb(27,51,76),Paper=Color.FromArgb(241,245,249),Muted=Color.FromArgb(79,100,123),Dark=Color.FromArgb(42,65,91);
    static readonly UTF8Encoding Utf=new UTF8Encoding(false);
    static readonly JavaScriptSerializer Json=new JavaScriptSerializer{MaxJsonLength=33554432};
    static readonly string[] Names={"재질","두께  (mm)","밀도  (kg/m³)","비열  (J/kg·K)","열전도도  (W/m·K)","태양 흡수율  α","적외선 방사율  ε"},
        Keys={"name","t","rho","cp","k","alpha","epsilon"},Defaults={"AL6061-T6","1","2700","896","167","0.20","0.05"};
    
    sealed class Item {
        public string Key,Name,Title,MeshPath; public long Offset;public int Triangles;
        public int Score;
        public Map Record,Draft;
        public bool Hidden,Coated;
        public bool Meshed {get{return Record!=null&&Record.ContainsKey("fem_hash");}}
        public override string ToString(){return Name;}
        public string CadName {get{return Path.GetFileName(S(Record,"ip"));}}
        public string FemName {get{return Path.GetFileName(S(Record,"fem"));}}
    }
    readonly Assembly desktop;
    readonly TabControl tabs=new TabControl{ItemSize=new Size(180,34),SizeMode=TabSizeMode.Fixed};
    readonly TreeView tree=new TreeView{CheckBoxes=true,HideSelection=false,BorderStyle=BorderStyle.None,ItemHeight=26,ShowNodeToolTips=true};
    readonly ListBox fem=new ListBox();
    readonly ListView cad=new ListView();
    readonly List<Item> items=new List<Item>();
    Item[] batch=new Item[0];
    readonly Camera37 shared=new Camera37(),single=new Camera37();
    readonly ProgressBar meter=new ProgressBar{Margin=new Padding(8,15,8,15)};
    readonly Timer render=new Timer{Interval=220};
    readonly ToolTip tips=new ToolTip();
    Button quick,generate,stopButton,openButton,allCad;
    Form history;
    string originalFile;
    int triangleCount,revision,received;
    Label leftFile,rightFile,meshCaption,meshCount,location,propertyTitle;
    bool loaded;
    Item meshItem;
    bool previewOnly,rendering;
    readonly TextBox[,] fields=new TextBox[2,7];
    readonly Timer timer=new Timer{Interval=300};
    readonly CheckBox auto=new CheckBox{Text="최대 크기 자동 탐색",Checked=true};
    readonly TextBox size=new TextBox{Text="8",Enabled=false};
    readonly TextBox log=new TextBox{Multiline=true,ScrollBars=ScrollBars.Vertical,ReadOnly=true,BorderStyle=BorderStyle.None,BackColor=Color.White};
    readonly string session=Path.Combine(Path.GetTempPath(),"NXM_"+Guid.NewGuid().ToString("N").Substring(0,14));
    Label status,description,estimate,materialStatus,progress;
    View37 before,after,meshView;
    Process nx;
    string runner="",source="",job="",stage="",last="",mode="";
    DateTime alive,exited;
    Map pending,values;
    Item current,editing;
    TreeNode anchor;
    Map[] members=new Map[0];
    bool referenceShown;
    static IEnumerable<TreeNode> Descendants(TreeNodeCollection nodes){
        foreach(TreeNode node in nodes){
            yield return node;
            foreach(var child in Descendants(node.Nodes))yield return child;
        }
    }
    IEnumerable<TreeNode> Bodies(){return Descendants(tree.Nodes).Where(t=>t.Tag is Item);}
    static bool CanCheck(TreeNode n){return n.Tag is Item||n.Nodes.Count>0;}
    double target;
    bool stopping,closing,sync;
    int total,done,errors,partial;
    string Output {get{return source==""?"":Path.Combine(Path.GetDirectoryName(source),Path.GetFileNameWithoutExtension(source)+"_i");}}
    static string S(Map d,string k){return d!=null&&d.ContainsKey(k)?Convert.ToString(d[k],CultureInfo.InvariantCulture):"";}
    static object[] A(Map d,string k){return d==null||!d.ContainsKey(k)||d[k]==null?new object[0]:((IEnumerable)d[k]).Cast<object>().ToArray();}
    static Map Read(string path){
        try{using(var f=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete))
            using(var r=new StreamReader(f,Utf))return Json.Deserialize<Map>(r.ReadToEnd());}
        catch(IOException){return null;}catch(UnauthorizedAccessException){return null;}
    }
    static void Write(string path,Map d){string temp=path+".send";File.WriteAllText(temp,Json.Serialize(d),Utf);File.Move(temp,path);}
    static double Number(string s,bool optical){
        double x;if(!double.TryParse(s.Trim().Replace(',','.'),NumberStyles.Float,CultureInfo.InvariantCulture,out x)
            ||double.IsNaN(x)||double.IsInfinity(x)||(optical?(x<0||x>1):x<=0))throw new ArgumentException(optical?"0부터 1 사이의 값을 입력하세요.":"0보다 큰 값을 입력하세요.");
        return x;
    }
    static int Check(Assembly ui){
        if(ui.GetManifestResourceInfo("NX_Module.py")==null)throw new Exception("journal");
        var fieldsToLoad=typeof(PanelDesk).GetFields(BindingFlags.Instance|BindingFlags.NonPublic|BindingFlags.Public);
        foreach(var f in fieldsToLoad)if(f.FieldType==null)throw new TypeLoadException(f.Name);
        if(fieldsToLoad.Single(f=>f.Name=="diagnostics").FieldType!=typeof(List<string>))return 4;
        var lines=new List<string>();
        for(int i=0;i<25;i++)AppendDiagnostic(lines,i.ToString(CultureInfo.InvariantCulture));
        AppendDiagnostic(lines,"  ");AppendDiagnostic(lines,null);
        if(lines.Count!=20||lines.First()!="5"||lines.Last()!="24")return 5;
        Console.WriteLine("Startup fields: "+fieldsToLoad.Length+" / diagnostic buffer: OK");
        PreviewTest();
        var tmp=Path.GetTempFileName();File.Delete(tmp);
        try{
            var a=new Map{{"label","하우징"},{"ids",new[]{3,4}}};
            Write(tmp,new Map{{"candidates",new[]{a}},{"action","mesh"},{"size",0}});
            var b=Read(tmp);var c=A(b,"candidates").Cast<Map>().Single();
            if(A(c,"ids").Length!=2||S(c,"label")!="하우징"||S(b,"action")!="mesh"||File.ReadAllBytes(tmp)[0]!=123)throw new Exception("protocol");
            var root=Directory.CreateDirectory(tmp+".files").FullName;
            try{
                string x=Path.Combine(root,"가 조립.PRT"),y=Path.Combine(root,"BOX.prt"),i=Path.Combine(root,"BOX_i.prt");
                foreach(var path in new[]{x,y,i})File.WriteAllText(path,"test");
                if(!Originals(new[]{tmp,i,x,x,y,root,x+".prt"}).SequenceEqual(new[]{x,y}))throw new Exception("drop");
                if(Originals(new[]{tmp,root,i}).Length!=0)throw new Exception("input filter");
                foreach(string file in new[]{"HSCS_M2x8","CHCS","인서트","INSERT","WASHER","너트","M12","M1.6X4","평와셔","M3×8"})
                    if(!HardwareFile(file+".PRT"))throw new Exception("hardware not filtered "+file);
                foreach(string file in new[]{"M13","M120","M12.5","M2.5A","SYSTEM2","BOX_M2","WASHER_PLATE","INSERTION"})
                    if(HardwareFile(Path.Combine("INSERT",file+".prt")))throw new Exception("false exclusion "+file);
            }finally{Directory.Delete(root,true);}
            if(Number("0,20",true)!=.2||Number("167",false)!=167)throw new Exception("number");
            try{Number("1.2",true);return 2;}catch(ArgumentException){}
            return 0;
        }finally{File.Delete(tmp);}
    }
    public static int Run(Assembly ui,string[] args,Action<BinaryReader,BinaryWriter> calculation){
        compute=calculation;
        if(args.Length>0&&(args[0]=="--panel-test"||args[0]=="--self-test"))return Check(ui);
        if(args.Length==2&&args[0]=="--scan-test"){
            var view=Read(args[1]+".view.json");int count;
            var list=ParseCandidates(view,out count);
            string file=OriginalAsset(args[1]);
            var rows=list.Select(t=>new {key=t.Key,label=t.Title,name=t.Name,triangles=t.Triangles,
                coords=file==null||t.Triangles==0?0:ReadOriginal(file,t.Offset,t.Triangles).Length}).ToArray();
            Console.WriteLine(Json.Serialize(rows));return 0;
        }
        CultureInfo.DefaultThreadCurrentCulture=CultureInfo.InvariantCulture;
        System.Threading.Thread.CurrentThread.CurrentCulture=CultureInfo.InvariantCulture;
        Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
        using(var win=new PanelDesk(ui,args)){
            if(args.Length==1&&args[0]=="--startup-test"){
                win.Shown+=(s,e)=>win.BeginInvoke((Action)(()=>win.Close()));
            }
            Application.Run(win);
        }
        return 0;
    }
    internal static Font Ft(float pt,bool bold=false){return new Font("Malgun Gothic",pt,bold?FontStyle.Bold:FontStyle.Regular);}
    static TableLayoutPanel Grid(Control parent,int[] widths,int[] heights){
        var p=new TableLayoutPanel{ColumnCount=widths.Length,RowCount=heights.Length,Dock=DockStyle.Fill,Margin=Padding.Empty,Padding=Padding.Empty};
        foreach(int w in widths)p.ColumnStyles.Add(new ColumnStyle(w>0?SizeType.Absolute:SizeType.Percent,Math.Abs(w)));
        foreach(int h in heights)p.RowStyles.Add(new RowStyle(h>0?SizeType.Absolute:SizeType.Percent,Math.Abs(h)));
        if(parent!=null)parent.Controls.Add(p);return p;
    }
    static T Put<T>(TableLayoutPanel p,T c,int x,int y,int span=1) where T:Control{
        c.Dock=DockStyle.Fill;p.Controls.Add(c,x,y);if(span>1)p.SetColumnSpan(c,span);return c;
    }
    static Label L(string s,bool bold=false,float pt=9.5f){return new Label{UseMnemonic=false,Text=s,Font=Ft(pt,bold),TextAlign=ContentAlignment.MiddleLeft,ForeColor=bold?Ink:Muted,AutoEllipsis=true,Margin=new Padding(6,1,6,1)};}
    void Safe(Action a){try{a();}catch(Exception e){var msg=e.GetBaseException().Message;Say(msg);MessageBox.Show(this,msg,Text,MessageBoxButtons.OK,MessageBoxIcon.Warning);}}
    Button B(string s,Action action,Color color){
        var b=new Button{Text=s,Font=Ft(9.3f,true),BackColor=color,ForeColor=color==Paper?Ink:Color.White,FlatStyle=FlatStyle.Flat,Margin=new Padding(3,4,3,4),Cursor=Cursors.Hand};
        b.FlatAppearance.BorderSize=0;b.Click+=(o,e)=>Safe(action);return b;
    }
    static TableLayoutPanel Card(int[] widths,int[] heights){
        var g=Grid(null,widths,heights);g.Margin=new Padding(6,10,6,8);g.Padding=new Padding(12);g.BackColor=Color.White;return g;
    }
    View37 View(TableLayoutPanel p,int x,int y,string label){
        bool right=x==1;
        var wrap=Put(p,Grid(null,new[]{106,-100},new[]{3,42,-100}),x,y);
        wrap.Margin=new Padding(5,0,5,0);wrap.BackColor=Color.White;
        Color tint=right?Teal:Blue;
        Put(wrap,new Panel{BackColor=tint,Margin=Padding.Empty},0,0,2);
        Put(wrap,L(label,true,11),0,1).ForeColor=tint;
        var name=Put(wrap,L("",false,9),1,1);name.TextAlign=ContentAlignment.MiddleRight;
        if(right)rightFile=name;else leftFile=name;
        var v=new View37(shared,right){Empty=right?"이상화 결과":"원본 모델",Hint=right?"이상화할 부품을 선택하세요.":"PRT를 여기에 끌어놓거나 왼쪽에서 불러오세요."};
        v.FitAll=FitBoth;Put(wrap,v,0,2,2);return v;
    }
    void FitBoth(){shared.Fit(new Scene37{Before=before.Scene==null?null:before.Scene.Before,After=after.Scene==null?null:after.Scene.After});}
    void History(){
        if(history==null){
            history=new Form{Text="Module 5.3.5   ·   실행 기록",Size=new Size(820,460),Font=Font,StartPosition=FormStartPosition.CenterParent};
            log.Dock=DockStyle.Fill;history.Controls.Add(log);
            history.FormClosing+=(o,e)=>{if(e.CloseReason==CloseReason.UserClosing){e.Cancel=true;history.Hide();}};
        }
        if(!history.Visible)history.Show(this);history.Activate();
    }
    void OpenFem(){
        var x=tabs.SelectedIndex==2?fem.SelectedItem as Item:tabs.SelectedIndex==1?FocusedCad():tree.SelectedNode==null?null:tree.SelectedNode.Tag as Item;
        if(nx!=null&&pending==null){Say("작업이 끝난 후 열 수 있습니다.");return;}
        if(x==null||!x.Meshed){Say("FEM을 생성한 부품을 선택하세요.");return;}
        string file=S(x.Record,"fem");if(!File.Exists(file))throw new FileNotFoundException(file);
        Process.Start(new ProcessStartInfo(file){UseShellExecute=true});
    }
    void ControlsState(){
        bool busy=nx!=null&&pending==null;inputs.Enabled=!busy&&inputs.Items.Count>0;
        quick.Enabled=!busy&&cad.Items.Count>0;generate.Enabled=quick.Enabled;
        openButton.Enabled=!busy&&fem.Items.Count>0;stopButton.Enabled=nx!=null;
        allCad.Enabled=!busy&&cad.Items.Count>0;
        meshCount.Text="선택 "+cad.CheckedItems.Count+"   /   전체 "+cad.Items.Count;
        location.Text=Output==""?"원본 옆에 자동 저장":Output;tips.SetToolTip(location,Output);
        propertyTitle.Text="2D FEM   ·   "+fem.Items.Count+"개";
    }
    PanelDesk(Assembly ui,string[] args){
        desktop=ui;Text="NX Module 5.3.5";Font=Ft(9.5f);ForeColor=Ink;BackColor=Paper;StartPosition=FormStartPosition.CenterScreen;
        AutoScaleMode=AutoScaleMode.Dpi;ClientSize=new Size(1380,842);MinimumSize=new Size(1090,705);
        if(Screen.PrimaryScreen.WorkingArea.Width<1400||Screen.PrimaryScreen.WorkingArea.Height<890)WindowState=FormWindowState.Maximized;
        var host=Grid(this,new[]{-100},new[]{-100,48});tabs.Font=Ft(10,true);Put(host,tabs,0,0);
        var foot=Put(host,Grid(null,new[]{131,-100,166,100,100,88},new[]{-100}),0,1);
        foot.BackColor=Color.White;
        progress=Put(foot,L("준비",true),0,0);progress.ForeColor=Teal;
        status=Put(foot,L("원본 PRT 또는 ASSY를 불러오세요."),1,0);
        Put(foot,meter,2,0);Put(foot,B("실행 기록",History,Paper),3,0);
        Put(foot,B("결과 폴더",OpenFolder,Dark),4,0);stopButton=Put(foot,B("중지",Stop,Paper),5,0);
        log.Font=Ft(9);log.WordWrap=true;
        for(int i=0;i<3;i++){
            var page=new TabPage(new[]{"이상화","FEM 설정","물성 설정"}[i]){BackColor=Paper,Font=Ft(9.5f)};
            tabs.TabPages.Add(page);
            var g=Grid(page,new[]{322,-100},new[]{56,-100});g.Padding=new Padding(5,0,5,0);
            var bar=Put(g,Grid(null,new[]{-100,162,158},new[]{-100}),0,0,2);bar.BackColor=Navy;bar.Padding=new Padding(12,6,10,6);
            Put(bar,L(new[]{"Module   5.3.5","2D FEM   ·   Space Systems Thermal","물성 설정   ·   2D Shell"}[i],true,14),0,0).ForeColor=Color.White;
            if(i==0){
                openButton=Put(bar,B("FEM 열기",OpenFem,Dark),1,0);quick=Put(bar,B("FEM 생성  →",()=>tabs.SelectedIndex=1,Teal),2,0);Ideal(g);
            }else if(i==1){
                Put(bar,B("←  이상화",()=>tabs.SelectedIndex=0,Dark),1,0);Put(bar,B("물성 설정  →",()=>tabs.SelectedIndex=2,Teal),2,0);Mesh(g);
            }else{
                Put(bar,B("←  FEM 설정",()=>tabs.SelectedIndex=1,Dark),1,0);Put(bar,B("기본값 복원",()=>Fill(null),Teal),2,0);PropertiesPage(g);
            }
        }
        ControlsState();
        render.Tick+=(o,e)=>{render.Stop();if(rendering){render.Start();return;}RenderPreview();};
        tabs.SelectedIndexChanged+=(o,e)=>{if(tabs.SelectedIndex==1)Schedule(false);};
        timer.Tick+=(o,e)=>{try{Poll();}catch(Exception ex){scanError=ex.GetBaseException().Message;Say(scanError);if(nx!=null)Stop();else if(stage=="scan")ScanProblem(scanError);}};
        FormClosing+=(o,e)=>{if(nx!=null){e.Cancel=true;closing=true;Stop();}};
        FormClosed+=(o,e)=>{revision++;render.Dispose();timer.Dispose();tips.Dispose();log.Dispose();try{if(Directory.Exists(session))Directory.Delete(session,true);}catch(IOException){}catch(UnauthorizedAccessException){}};
        Shown+=(o,e)=>{if(args.Length>0&&args[0]!="--startup-test")Safe(()=>AcceptInputs(args));};
        foreach(Control surface in new Control[]{this,tabs,tabs.TabPages[0],tree,inputs,before,after})EnableImport(surface);
        inputs.SelectionChangeCommitted+=(o,e)=>{var path=inputs.SelectedItem as string;if(path!=null)Safe(()=>Start(path));};
        inputs.Format+=(o,e)=>{var path=(string)e.ListItem;e.Value=Path.GetFileName(path)+"   ·   "+Path.GetDirectoryName(path);};
        inputs.FormattingEnabled=true;
        KeyDown+=(o,e)=>{if(e.KeyCode==KeysF5&&source!=""&&CanImport)Safe(()=>Start(source));};KeyPreview=true;
    }
    const System.Windows.Forms.Keys KeysF5=System.Windows.Forms.Keys.F5;
    void Ideal(TableLayoutPanel g){
        var side=Put(g,Card(new[]{-35,-34,-31},new[]{43,40,34,-100,29,32,39,46}),0,1);
        Put(side,B("＋  PRT 불러오기",Pick,Blue),0,0,2);Put(side,B("새로고침",()=>Start(source),Paper),2,0);
        Put(side,B("선택 삭제",()=>HideParts(false),Paper),0,1);Put(side,B("전체 삭제",()=>HideParts(true),Paper),1,1);Put(side,B("복원",Restore,Paper),2,1);
        Put(side,inputs,0,2,3);Put(side,tree,0,3,3);tree.BackColor=Color.FromArgb(249,251,253);
        Put(side,L("Ctrl · Shift 다중 선택    /    Delete 삭제",false,8.5f),0,4,3);
        Put(side,L("원본 연결 (Master)    ·    Split",true),0,5,3).ForeColor=Teal;
        Put(side,B("입력 초기화",Reset,Paper),0,6);Put(side,B("화면 맞춤",FitBoth,Paper),1,6);Put(side,B("설정",Options,Paper),2,6);
        var actions=Put(side,Grid(null,new[]{-50,-50},new[]{-100}),0,7,3);
        Put(actions,B("선택 이상화",()=>Build(false),Blue),0,0);Put(actions,B("전체 이상화",()=>Build(true),Teal),1,0);
        var right=Put(g,Card(new[]{-50,-50},new[]{-100,60}),1,1);
        right.Padding=new Padding(0);right.BackColor=Paper;before=View(right,0,0,"원본");after=View(right,1,0,"이상화 후");
        description=Put(right,L("본체 6면과 Foot 밑면을 2D QUAD4로 구성합니다."),0,1,2);
        tree.AfterSelect+=(o,e)=>{if(!sync)Safe(()=>ShowPart(e.Node.Tag as Item));};
        tree.AfterCheck+=(o,e)=>{
            if(sync)return;
            sync=true;
            try{
                if(!CanCheck(e.Node))e.Node.Checked=false;
                foreach(var n in Descendants(e.Node.Nodes))n.Checked=CanCheck(n)&&e.Node.Checked;
            }finally{sync=false;}
        };
        tree.NodeMouseClick+=(o,e)=>{
            if((tree.HitTest(e.Location).Location&TreeViewHitTestLocations.StateImage)!=0)return;
            var n=e.Node;if(!(n.Tag is Item)){if(CanCheck(n))n.Checked=!n.Checked;return;}
            var choices=Bodies().ToList();
            int start=choices.IndexOf(anchor),end=choices.IndexOf(n);
            bool range=(ModifierKeys&System.Windows.Forms.Keys.Shift)!=0&&start>=0;
            if(range){for(int j=0;j<choices.Count;j++)choices[j].Checked=j>=Math.Min(start,end)&&j<=Math.Max(start,end);}
            else if((ModifierKeys&System.Windows.Forms.Keys.Control)!=0)n.Checked=!n.Checked;
            else foreach(TreeNode t in choices)t.Checked=t==n;
            if(!range)anchor=n;tree.SelectedNode=n;
        };
        tree.KeyDown+=(o,e)=>{if(e.KeyCode==System.Windows.Forms.Keys.Delete)Safe(()=>HideParts(false));};
    }
    string exclude="";
    void Options(){
        if(nx!=null&&pending==null){Say("작업이 끝난 후 설정을 변경하세요.");return;}
        using(var w=new Form{Text="이상화 설정",ClientSize=new Size(500,232),Font=Font,StartPosition=FormStartPosition.CenterParent,MinimizeBox=false,MaximizeBox=false,FormBorderStyle=FormBorderStyle.FixedDialog}){
            var g=Grid(w,new[]{-100,118},new[]{32,34,35,36,32,43});g.Padding=new Padding(10);
            Put(g,L("결과 폴더",true),0,0,2);Put(g,new TextBox{ReadOnly=true,Text=Output},0,1,2);
            Put(g,L("추가 제외어   ·   파일명 기준, 쉼표로 구분",true),0,2,2);
            var t=Put(g,new TextBox{Text=exclude},0,3,2);
            Put(g,L("기본 제외  ·  INSERT, HSCS, CHCS, SHCS, M1~M12, WASHER, BOLT 등",false,9),0,4,2);
            var ok=Put(g,B("적용",()=>w.DialogResult=DialogResult.OK,Teal),1,5);w.AcceptButton=ok;
            if(w.ShowDialog(this)==DialogResult.OK){exclude=t.Text;if(items.Count>0){Populate();RefreshLists();}}
        }
    }
    bool VisibleItem(Item item){return !item.Hidden&&!exclude.Split(',').Any(k=>k.Trim()!=""&&item.Name.IndexOf(k.Trim(),StringComparison.OrdinalIgnoreCase)>=0);}
    void Mesh(TableLayoutPanel g){
        var left=Put(g,Card(new[]{-50,-50},new[]{40,38,-100,52,42}),0,1);
        Put(left,L("I_PRT",true,11),0,0);Put(left,B("전체 FEM 생성",()=>RunStage("mesh",true),Blue),1,0);
        allCad=Put(left,B("전체 선택",()=>{bool check=cad.CheckedItems.Count<cad.Items.Count;sync=true;try{foreach(ListViewItem it in cad.Items)it.Checked=check;}finally{sync=false;}ControlsState();},Paper),0,1);
        meshCount=Put(left,L("",true,9),1,1);
        Put(left,cad,0,2,2);cad.View=System.Windows.Forms.View.Details;cad.FullRowSelect=true;cad.ShowItemToolTips=true;cad.HideSelection=false;cad.CheckBoxes=true;
        cad.MultiSelect=true;cad.HeaderStyle=ColumnHeaderStyle.Nonclickable;cad.Columns.Add("파일명",200);cad.Columns.Add("상태",68);
        cad.Resize+=(o,e)=>cad.Columns[0].Width=Math.Max(100,cad.ClientSize.Width-90);
        cad.ItemChecked+=(o,e)=>{if(!sync&&IsHandleCreated)BeginInvoke((Action)ControlsState);};
        location=Put(left,L("",false,8.5f),0,3,2);Put(left,B("결과 폴더",OpenFolder,Paper),0,4);Put(left,B("FEM 열기",OpenFem,Paper),1,4);
        var right=Put(g,Card(new[]{-100},new[]{41,49,-100,46}),1,1);
        var bar=Put(right,Grid(null,new[]{-100,108},new[]{-100}),0,0);
        meshCaption=Put(bar,L("I_PRT를 선택하세요",true,11),0,0);Put(bar,B("화면 맞춤",()=>single.Fit(meshView.Scene),Paper),1,0);
        var row=Put(right,Grid(null,new[]{178,46,92,40,-100,125},new[]{-100}),0,1);
        Put(row,auto,0,0);Put(row,L("크기",true),1,0);size.Margin=new Padding(3,10,3,3);Put(row,size,2,0);Put(row,L("mm"),3,0);
        Put(row,L("입력 후 Enter",false,9),4,0);generate=Put(row,B("FEM 생성",()=>RunStage("mesh",false),Teal),5,0);
        meshView=Put(right,new View37(single,true){Empty="QUAD4 미리보기",Hint="I_PRT를 선택하세요."},0,2);
        meshView.FitAll=()=>single.Fit(meshView.Scene);
        estimate=Put(right,L("본체 6면과 Foot 밑면에 2D 메시를 생성합니다.",true),0,3);
        estimate.ForeColor=Teal;estimate.TextAlign=ContentAlignment.MiddleRight;
        auto.CheckedChanged+=(o,e)=>{size.Enabled=!auto.Checked;Schedule(true);};
        size.TextChanged+=(o,e)=>{if(!auto.Checked)Schedule(true);};
        size.KeyDown+=(o,e)=>{if(e.KeyCode==System.Windows.Forms.Keys.Enter){e.SuppressKeyPress=true;Schedule(true);}};
        cad.SelectedIndexChanged+=(o,e)=>{if(!sync)Schedule(false);};
    }
    void PropertiesPage(TableLayoutPanel g){
        var left=Put(g,Card(new[]{-100},new[]{38,-100,57,46,46}),0,1);
        propertyTitle=Put(left,L("2D FEM",true,11),0,0);Put(left,fem,0,1);fem.DisplayMember="FemName";fem.HorizontalScrollbar=true;
        Put(left,L("전체 적용 시 현재 BOX와 FOOT의 값을\n모든 FEM에 동일하게 적용합니다.",false,8.7f),0,2);
        Put(left,B("한 번에 적용",()=>RunStage("apply",false),Blue),0,3);Put(left,B("전체 FEM 적용",()=>RunStage("apply",true),Teal),0,4);
        var right=Put(g,Card(new[]{-38,-31,-31},new[]{44,-1,-1,-1,-1,-1,-1,-1,43,51}),1,1);
        Put(right,L("항목  /  단위",true),0,0);Put(right,L("BOX   ·   본체",true,11),1,0).ForeColor=Blue;Put(right,L("FOOT   ·   밑면",true,11),2,0).ForeColor=Teal;
        for(int i=0;i<7;i++){
            Put(right,L(Names[i]),0,i+1);
            for(int j=0;j<2;j++){var t=fields[j,i]=new TextBox{Text=Defaults[i],Font=Ft(10.5f),Anchor=AnchorStyles.Left|AnchorStyles.Right};right.Controls.Add(t,j+1,i+1);}
        }
        Put(right,L("Radiation Type 1  ·  Top",true),0,8);
        Put(right,B("BOX → FOOT",()=>Copy(0),Paper),1,8);Put(right,B("FOOT → BOX",()=>Copy(1),Paper),2,8);
        materialStatus=Put(right,L("두께와 광학값은 예시입니다. 실제 표면처리에 맞춰 입력하세요."),0,9,3);
        fem.SelectedIndexChanged+=(o,e)=>{if(!sync)ChangeEditor();};
    }
    void Say(string msg){
        if(String.IsNullOrEmpty(msg))return;
        status.Text=msg.Split('\n')[0];if(log.TextLength>70000)log.Clear();
        log.AppendText(DateTime.Now.ToString("HH:mm:ss")+"   "+msg.Replace("\r","").Replace("\n",Environment.NewLine)+Environment.NewLine);
    }
    void Fill(Map draft){
        for(int j=0;j<2;j++)for(int i=0;i<7;i++)fields[j,i].Text=draft==null?Defaults[i]:S((Map)draft[j==0?"BOX":"FOOT"],Keys[i]);
    }
    void Copy(int j){for(int i=0;i<7;i++)fields[1-j,i].Text=fields[j,i].Text;}
    Map Draft(bool validate){
        var d=new Map();
        for(int j=0;j<2;j++){
            var z=new Map();string zone=j==0?"BOX":"FOOT";
            for(int i=0;i<7;i++){
                string s=fields[j,i].Text.Trim();object val=s;
                if(validate){
                    if(i==0&&(s.Length==0||s.Length>50||s.Contains("\t")))throw new ArgumentException(zone+" 재질 이름을 확인하세요.");
                    if(i>0)try{val=Number(s,i>=5);}catch(ArgumentException e){throw new ArgumentException(zone+" "+Names[i]+" · "+e.Message);}
                }
                z.Add(Keys[i],val);
            }
            d.Add(zone,z);
        }
        return d;
    }
    void ChangeEditor(){
        if(editing!=null)editing.Draft=Draft(false);
        editing=fem.SelectedItem as Item;Fill(editing==null?null:editing.Draft);
        materialStatus.Text=editing==null?"FEM을 생성하고 목록에서 선택하세요.":(editing.Coated?"물성 적용 완료   ·   ":"")+
            (A(editing.Record,"blocks").Length==1?"Foot 없음   ·   BOX만 적용":"BOX 6면   ·   FOOT 밑면")+ "   /   두께와 광학값을 확인하세요.";
    }
    void OpenFolder(){
        if(!Directory.Exists(Output)){Say("이상화 결과가 아직 없습니다.");return;}
        Process.Start(new ProcessStartInfo(Output){UseShellExecute=true});
    }
    void Pick(){
        using(var f=new OpenFileDialog{Multiselect=true,RestoreDirectory=true,Title="원본 PRT 불러오기",Filter="NX Part (*.prt)|*.prt"})
            if(f.ShowDialog(this)==DialogResult.OK)AcceptInputs(f.FileNames);
    }
    static string Runner(){
        var roots=new List<string>();
        foreach(string name in new[]{"UGII_BASE_DIR","UGII_ROOT_DIR"}){
            foreach(string raw in (Environment.GetEnvironmentVariable(name)??"").Split(';')){
                string path=Environment.ExpandEnvironmentVariables(raw.Trim().Trim('"'));
                if(!Directory.Exists(path)||!Path.IsPathRooted(path))continue;
                roots.Add(path);var dir=new DirectoryInfo(path);if(dir.Parent!=null)roots.Add(dir.Parent.FullName);
            }
        }
        var vendor=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"Siemens");
        try{if(Directory.Exists(vendor))roots.AddRange(Directory.GetDirectories(vendor,"NX*").OrderByDescending(s=>s.Contains("2007")).ThenByDescending(s=>s));}
        catch(IOException){}catch(UnauthorizedAccessException){}
        foreach(string root in roots.Distinct(StringComparer.OrdinalIgnoreCase).OrderByDescending(x=>x.Contains("2007")))foreach(string sub in new[]{"NXBIN","UGII",""}){
            string f=Path.Combine(root,sub,"run_journal.exe");if(File.Exists(f))return Path.GetFullPath(f);
        }
        using(var f=new OpenFileDialog{Title="NX 2007 실행기 선택",Filter="NX Journal|run_journal.exe"})
            return f.ShowDialog()==DialogResult.OK?f.FileName:"";
    }
    void Reset(){ClearInput(true);}
    void ClearInput(bool all){
        if(nx!=null){if(pending!=null){restart="";Stop();}else Say("현재 작업을 먼저 중지하세요.");return;}
        if(all){inputs.Items.Clear();saved.Clear();}
        revision++;render.Stop();source="";current=editing=meshItem=null;loaded=false;referenceShown=false;members=new Map[0];originalFile=null;items.Clear();tree.Nodes.Clear();anchor=null;cad.Items.Clear();fem.Items.Clear();
        log.Clear();auto.Checked=true;size.Text="8";Fill(null);tabs.SelectedIndex=0;
        before.Scene=after.Scene=meshView.Scene=null;leftFile.Text=rightFile.Text="";meter.Value=0;meshCaption.Text="I_PRT를 선택하세요";ControlsState();
        estimate.Text="I_PRT를 선택하세요.";description.Text="원본 PRT 또는 ASSY를 불러오세요.";progress.Text="준비";
        if(all)Say("입력을 초기화했습니다. 저장된 파일은 유지됩니다.");
    }
    string restart,scanError;
    readonly ComboBox inputs=new ComboBox{DropDownStyle=ComboBoxStyle.DropDownList,DropDownWidth=570};
    readonly Dictionary<string,List<Item>> saved=new Dictionary<string,List<Item>>(StringComparer.OrdinalIgnoreCase);
    bool CanImport {get{return tabs.SelectedIndex==0&&!closing&&(nx==null||pending!=null);}}
    // The embedded journal uses these same expressions for ASSY members.
    const string HardwarePattern=@"(?<![^\W_])(?:(?:WASHER|BOLT|INSERT|SCREW|NUT|SHCS|HSCS|CHCS|HARDWARE|FASTENER|(?:평|스프링)?와[셔샤]|(?:육각)?볼트|인서트|나사|너트)(?:\d+|[A-Z]|M\d+(?:[.,]\d+)?)?|M\s*(?:12(?:[.,]0+)?|(?:1[01]|[1-9])(?:[.,]\d+)?))(?:\s*[X×*]\s*\d+(?:[.,]\d+)?L?)*(?![^\W_]|[.,]\d)";
    const string StructurePattern=@"PANEL|PLATE|BRACK(?:ET|TE)|(?<![A-Z])BKT|FRAME|SUPPORT|LONGERON|STIFFENER|REINFORC|HOLDER|HOLE|HEAT[ _-]*PIPE|BOX|HOUSING|CHASSIS|ENCLOSURE|패널|판넬|브래킷|브라켓|보강|지지대|구멍|홀|박스|하우징";
    static bool HardwareFile(string path){
        string stem=Path.GetFileNameWithoutExtension(path);
        const RegexOptions options=RegexOptions.IgnoreCase|RegexOptions.CultureInvariant;
        return Regex.IsMatch(stem,HardwarePattern,options)&&!Regex.IsMatch(stem,StructurePattern,options);
    }
    static string[] Originals(IEnumerable<string> files){
        return files.Where(path=>!String.IsNullOrWhiteSpace(path)&&path.EndsWith(".prt",StringComparison.OrdinalIgnoreCase)
            &&!path.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase)&&!HardwareFile(path)&&File.Exists(path))
            .Select(Path.GetFullPath).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
    }
    void AcceptInputs(string[] files){
        if(!CanImport){Say("작업이 끝난 후 이상화 탭에서 입력하세요.");return;}
        var paths=Originals(files);
        if(paths.Length==0)throw new ArgumentException("원본 PRT 또는 ASSY를 넣으세요. 체결품과 결과 파일(_i.prt)은 제외됩니다.");
        foreach(string path in paths){
            if(!inputs.Items.Cast<string>().Contains(path,StringComparer.OrdinalIgnoreCase))inputs.Items.Add(path);
        }
        Start(paths[0]);
    }
    void EnableImport(Control surface){
        surface.AllowDrop=true;
        DragEventHandler check=(o,e)=>{
            e.Effect=CanImport&&e.Data!=null&&e.Data.GetDataPresent(DataFormats.FileDrop)?
                DragDropEffects.Copy:DragDropEffects.None;
        };
        surface.DragEnter+=check;surface.DragOver+=check;
        surface.DragDrop+=(o,e)=>{
            if(!CanImport||e.Data==null||!e.Data.GetDataPresent(DataFormats.FileDrop))return;
            Safe(()=>AcceptInputs(e.Data.GetData(DataFormats.FileDrop) as string[]??new string[0]));
        };
    }
    void Remember(){
        if(source==""||!loaded)return;
        if(editing!=null)editing.Draft=Draft(false);
        saved[source]=items.Where(t=>t.Record!=null).ToList();
    }


    void Start(string path){
        if(path==""){Pick();return;}
        if(nx!=null){if(pending!=null){restart=path;Stop();}else Say("현재 작업을 먼저 중지하세요.");return;}
        Remember();ClearInput(false);
        source=Path.GetFullPath(path);stage="scan";current=null;scanError=null;
        inputs.SelectedIndex=inputs.Items.Cast<string>().ToList().FindIndex(s=>String.Equals(s,source,StringComparison.OrdinalIgnoreCase));
        tips.SetToolTip(inputs,source);
        tree.Nodes.Add(Path.GetFileName(source)+"  ·  NX 대기").ToolTipText=source;
        total=done=errors=partial=0;batch=new Item[0];received=0;ControlsState();
        Say("원본 "+inputs.Items.Count+"개 등록  ·  "+source);
        try{
            if(!File.Exists(source))throw new FileNotFoundException("원본 파일을 찾지 못했습니다. "+source);
            if(!File.Exists(runner))runner=Runner();
            if(runner==""){ScanProblem("NX 실행기를 선택하지 않았습니다. 새로고침으로 다시 선택하세요.");return;}
            Say("NX 실행기 · "+runner);Launch();
        }catch(Exception ex){ScanProblem(ex.GetBaseException().Message);}
    }
    void ScanProblem(string message){
        string detail=String.IsNullOrWhiteSpace(message)?"NX 응답 없음":message.Trim().Replace("\r","").Replace("\n"," · ");
        foreach(var n in Descendants(tree.Nodes))
            if(n.Text.EndsWith("확인 중",StringComparison.Ordinal))n.Text=n.Text.Replace("확인 중","확인 실패");
        progress.Text="불러오기 실패";Say(detail);description.Text=detail;tips.SetToolTip(description,detail);
        if(tree.Nodes.Count>0){var root=tree.Nodes[0];root.Text=Path.GetFileName(source)+"  ·  확인 필요";root.ToolTipText=detail;}
        ControlsState();
    }
    readonly List<string> diagnostics=new List<string>(20);
    static void AppendDiagnostic(List<string> lines,string text){
        if(String.IsNullOrWhiteSpace(text))return;
        lock(lines){
            if(lines.Count>=20)lines.RemoveAt(0);
            lines.Add(text.Trim());
        }
    }
    void TrackOutput(object sender,DataReceivedEventArgs e){
        AppendDiagnostic(diagnostics,e.Data);
    }
    void Launch(){
        string folder=Path.Combine(session,Guid.NewGuid().ToString("N").Substring(0,12));Directory.CreateDirectory(folder);
        job=Path.Combine(folder,"job.json");var script=Path.Combine(folder,"NX_Module.py");
        using(var r=desktop.GetManifestResourceStream("NX_Module.py"))using(var f=File.Create(script))r.CopyTo(f);
        var request=new Map{{"input",source},{"desktop",530},{"tabs",1},{"action",stage}};
        if(stage=="scan")request.Add("review",1);
        else {request.Add("jobs",Jobs());request.Add("size",target);if(stage=="apply")request.Add("values",values);}
        Write(job,request);
        var start=new ProcessStartInfo(runner,"\""+script+"\""){WorkingDirectory=folder,UseShellExecute=false,CreateNoWindow=true};
        start.EnvironmentVariables["NX_IDEALIZE_JOB"]=job;
        var dir=new DirectoryInfo(Path.GetDirectoryName(runner));
        bool fromBin=dir.Parent!=null&&(dir.Name.ToUpperInvariant()=="NXBIN"||dir.Name.ToUpperInvariant()=="UGII");
        start.EnvironmentVariables["NX_MODULE_INSTALL_ROOT"]=fromBin?dir.Parent.FullName:dir.FullName;
        start.EnvironmentVariables["NX_MODULE_RUNNER"]=Path.GetFullPath(runner);
        if(fromBin)start.EnvironmentVariables["UGII_BASE_DIR"]=dir.Parent.FullName;
        alive=exited=DateTime.MinValue;last=mode="";pending=null;stopping=false;
        lock(diagnostics)diagnostics.Clear();
        start.RedirectStandardError=start.RedirectStandardOutput=true;
        var process=new Process{StartInfo=start};
        process.OutputDataReceived+=TrackOutput;process.ErrorDataReceived+=TrackOutput;
        try{process.Start();}catch{process.Dispose();throw;}
        nx=process;timer.Start();nx.BeginOutputReadLine();nx.BeginErrorReadLine();ControlsState();progress.Text=stage=="scan"?"불러오는 중":(done+errors+1)+" / "+total+" 처리 중";
    }
    void Poll(){
        if(nx==null){timer.Stop();return;}
        if(received<batch.Length&&File.Exists(job+".item."+received))Collect();
        if(stage=="scan"&&!loaded&&!stopping&&(!referenceShown||nx.HasExited)){
            var snapshot=Read(job+".parts.json");
            if(snapshot!=null){
                members=A(snapshot,"parts").OfType<Map>().ToArray();
                if(members.Length>0){
                    referenceShown=true;Populate();progress.Text="참조 "+members.Length+"개";
                    description.Text="조립 구조를 읽었습니다. 각 배치의 솔리드를 확인하고 있습니다.";
                }
            }
        }
        if(nx.HasExited){
            if(exited==DateTime.MinValue)exited=DateTime.UtcNow;
            Map result=null;
            try{result=Read(job+".result.json");}
            catch(ArgumentException){result=new Map{{"state","error"},{"message","NX 응답 형식 오류 · Module.log 확인"}};}
            if((result==null||received<Convert.ToInt32(result.ContainsKey("count")?result["count"]:0))&&(DateTime.UtcNow-exited).TotalSeconds<3)return;
            var exit=nx.ExitCode;string tail;
            lock(diagnostics)tail=String.Join(Environment.NewLine,diagnostics);
            nx.Dispose();nx=null;timer.Stop();pending=null;
            if(result==null)result=new Map{{"state","error"},{"message","NX 저널 종료 ("+exit+") · 결과 응답 없음"+(tail==""?"":"\n"+tail)}};
            Finish(result);return;
        }
        if(stopping){if(!File.Exists(job+".stop"))Stop();return;}
        if((DateTime.UtcNow-alive).TotalSeconds>4){File.WriteAllText(job+".alive","1",Utf);alive=DateTime.UtcNow;}
        if(pending!=null)return;
        var p=Read(job+".progress.json");string msg=S(p,"stage");
        if(msg!=""&&msg!=last){last=msg;status.Text=msg;}
        int percent;
        if(total>0&&Int32.TryParse(S(p,"detail_percent"),out percent))
            meter.Value=Math.Max(meter.Value,Math.Min(99,(100*received+Math.Min(99,percent))/total));
        if(stage!="scan")return;
        var view=Read(job+".view.json");if(view==null||S(view,"token")==mode)return;
        var phase=S(view,"phase");
        if(phase!="inventory"&&phase!="select")return;
        LoadTree(view);mode=S(view,"token");
        if(phase=="inventory"){
            progress.Text="목록 "+items.Count+"개";Say("부품 목록 확인 완료 · 사본과 3D 미리보기 준비 중");return;
        }
        pending=view;progress.Text="선택 대기";
        foreach(var w in A(view,"warnings"))Say("주의 · "+w);
        if(S(view,"notice")!="")Say(S(view,"notice"));
        var summary=view.ContainsKey("bundle")?S(view["bundle"] as Map,"notice"):"불러오기 완료";
        int shown=items.Count(VisibleItem);
        Say(summary+"  ·  부품 "+shown+" / "+items.Count+(shown==0?"  ·  설정에서 제외어를 확인하세요.":originalFile==null?"  ·  원본 미리보기 없이 선택 가능":"  ·  이상화할 본체를 선택하세요.")
            +(A(view,"warnings").Length>0?"  ·  주의 사항은 실행 기록 확인":""));
        ControlsState();
    }
    void Stop(){
        if(nx==null)return;stopping=true;pending=null;
        try{File.WriteAllText(job+".stop","1",Utf);}catch(IOException){}
        progress.Text="중지 중";status.Text="NX 작업을 정리하고 있습니다.";
    }
    static List<Item> ParseCandidates(Map view,out int totalCount){
        var groups=A(view,"groups").OfType<Map>().ToArray();
        var counts=new int[groups.Length];var offsets=new long[groups.Length];totalCount=0;
        for(int j=0;j<groups.Length;j++){
            int count;
            if(!Int32.TryParse(S(groups[j],"count"),out count)||count<=0||count>1500000-totalCount)break;
            offsets[j]=36L*totalCount;counts[j]=count;totalCount+=count;
        }
        var list=new List<Item>();
        foreach(var group in A(view,"candidates").Cast<Map>().GroupBy(c=>S(c,"key"))){
            var c=group.First();int id,score;Int32.TryParse(S(c,"score"),out score);
            var item=new Item{Key=group.Key,Score=score,Name=S(c,"name")+(group.Count()>1?"  × "+group.Count():""),Title=S(c,"label")};
            if(Int32.TryParse(Convert.ToString(A(c,"ids").FirstOrDefault()),out id)&&id>=0&&id<counts.Length){
                item.Offset=offsets[id];item.Triangles=counts[id];
            }
            list.Add(item);
        }
        return list;
    }
    static string OriginalAsset(string jobPath){
        try{
            string path=File.ReadAllText(jobPath+".live",Utf).Trim();
            var asset=Path.Combine(Path.GetDirectoryName(path),"00000001.a");
            return File.Exists(asset)?asset:null;
        }catch(IOException){}catch(UnauthorizedAccessException){}catch(ArgumentException){}catch(NotSupportedException){}
        return null;
    }
    void LoadTree(Map view){
        var parsed=ParseCandidates(view,out triangleCount);
        if(parsed.Count==0)throw new InvalidDataException("NX에서 선택할 수 있는 솔리드를 받지 못했습니다.");
        originalFile=triangleCount>0?OriginalAsset(job):null;
        if(loaded&&parsed.Select(t=>t.Key).SequenceEqual(items.Select(t=>t.Key))){
            for(int k=0;k<items.Count;k++){items[k].Offset=parsed[k].Offset;items[k].Triangles=parsed[k].Triangles;}
            ShowPart(tree.SelectedNode==null?null:tree.SelectedNode.Tag as Item);return;
        }
        members=A(view,"parts").OfType<Map>().ToArray();
        items.Clear();items.AddRange(parsed);loaded=true;
        List<Item> previous;
        if(saved.TryGetValue(source,out previous)){
            var byKey=previous.ToDictionary(t=>t.Key);
            foreach(var item in items){
                Item old;
                if(!byKey.TryGetValue(item.Key,out old)||item.Title!=old.Title||S(old.Record,"source_hash")!=S(view,"source_hash")||!File.Exists(S(old.Record,"ip")))continue;
                item.Record=old.Record;item.Draft=old.Draft;item.MeshPath=old.MeshPath;item.Coated=old.Coated;
            }
            RefreshLists();
        }
        Populate();
    }
    void Populate(){
        sync=true;anchor=null;tree.BeginUpdate();
        try{
            tree.Nodes.Clear();var root=tree.Nodes.Add(Path.GetFileName(source));root.ToolTipText=source;
            var parents=new Dictionary<string,TreeNode>{{"0",root}};
            var available=items.Where(VisibleItem).ToDictionary(i=>i.Key);
            var assigned=new Dictionary<string,bool>();
            var branches=new Dictionary<string,bool>();
            foreach(var row in members)branches[S(row,"parent")]=true;
            foreach(var row in members){
                string id=S(row,"id"),name=S(row,"name"),state=S(row,"state");
                TreeNode parent;
                if(!parents.TryGetValue(S(row,"parent"),out parent))parent=root;
                var keys=A(row,"keys").Select(t=>Convert.ToString(t)).ToArray();
                bool branch=branches.ContainsKey(id)||keys.Length>1;
                if(!branch&&keys.Length==1&&loaded){
                    Item it;
                    if(available.TryGetValue(keys[0],out it)&&!assigned.ContainsKey(it.Key)){
                        AddBody(parent,it,name);assigned[it.Key]=true;
                    }else if(available.ContainsKey(keys[0])&&parent!=root&&!parent.Nodes.Cast<TreeNode>().Any(t=>t.Tag==available[keys[0]])){
                        var other=parent.Nodes.Add(name+"   ·   중복 배치");other.ForeColor=Muted;
                    }
                    continue;
                }
                if(!branch&&exclude.Split(',').Any(k=>k.Trim()!=""&&name.IndexOf(k.Trim(),StringComparison.OrdinalIgnoreCase)>=0))continue;
                var node=parent.Nodes.Add(name+(state==""?"":"   ·   "+state));
                node.ForeColor=branch?Ink:Muted;node.ToolTipText=node.Text;parents[id]=node;
                if(loaded)foreach(string key in keys){
                    Item it;
                    if(!assigned.ContainsKey(key)&&available.TryGetValue(key,out it)){
                        AddBody(node,it,it.Name);assigned[key]=true;
                    }
                }
            }
            foreach(var it in items.Where(VisibleItem))if(!assigned.ContainsKey(it.Key))AddBody(root,it,it.Name);
            root.ExpandAll();
            tree.SelectedNode=Bodies().FirstOrDefault()??root;
        }finally{tree.EndUpdate();sync=false;}
        if(tree.SelectedNode!=null)ShowPart(tree.SelectedNode.Tag as Item);
        if(tree.Nodes.Count>0&&tree.Nodes[0].Nodes.Count==0){before.Scene=after.Scene=null;leftFile.Text=rightFile.Text="";}
    }
    void AddBody(TreeNode parent,Item i,string label){
        int mark=i.Name.LastIndexOf("  × ",StringComparison.Ordinal);
        if(label!=i.Name&&mark>=0)label+=i.Name.Substring(mark);
        var node=parent.Nodes.Add((i.Score>0?"BOX   ":"")+label+(i.Record==null?"":"   ✓"));
        node.Tag=i;node.ToolTipText=i.Title;node.ForeColor=i.Record!=null?Teal:(i.Score>0?Blue:Ink);
    }
    void ShowPart(Item i){
        before.Scene=after.Scene=null;
        leftFile.Text=i==null?Path.GetFileName(source):i.Name;rightFile.Text=i!=null&&i.Record!=null?i.CadName:"";
        int count=i==null?triangleCount:i.Triangles;
        try{
            if(originalFile!=null&&count>0)
                before.Scene=new Scene37{Before=ReadOriginal(originalFile,i==null?0:i.Offset,count)};
        }catch(Exception e){Say("원본 3D 표시 생략 · "+e.GetBaseException().Message);}
        try{
            if(i!=null&&i.Record!=null)after.Scene=Solid(i.Record);
            FitBoth();
        }catch(Exception e){Say("결과 3D 표시 생략 · "+e.GetBaseException().Message);}
        description.Text=i==null?source:i.Title+(i.Record==null?"":"\r\n"+S(i.Record,"ip"));
        tips.SetToolTip(description,description.Text);
    }
    IEnumerable<Item> Selected(){
        if(tree.Nodes.Count==0)return new Item[0];
        var checkedItems=Bodies().Where(n=>n.Checked).Select(n=>(Item)n.Tag).ToArray();
        if(checkedItems.Length!=0)return checkedItems;
        if(tree.SelectedNode==null||!(tree.SelectedNode.Tag is Item))return new Item[0];return new[]{(Item)tree.SelectedNode.Tag};
    }
    void HideParts(bool all){
        if(nx!=null&&pending==null)return;
        foreach(var i in (all?items:Selected()).ToArray())i.Hidden=true;
        Populate();RefreshLists();Say("목록에서 숨겼습니다. 파일은 유지됩니다.");
    }
    void Restore(){if(!loaded||nx!=null&&pending==null)return;foreach(var i in items)i.Hidden=false;
        Populate();RefreshLists();}
    void Build(bool all){
        if(nx!=null&&pending==null){Say("작업이 진행 중입니다.");return;}
        var selection=(all?items.Where(x=>VisibleItem(x)&&x.Score>0):Selected()).ToArray();
        if(selection.Length==0){Say(all?"자동 판별한 본체가 없습니다. 직접 선택 후 선택 이상화를 누르세요.":"이상화할 본체를 선택하세요.");return;}
        BeginBatch("cad",selection);
    }
    Item FocusedCad(){
        if(cad.FocusedItem!=null&&cad.FocusedItem.Selected)return (Item)cad.FocusedItem.Tag;
        return cad.SelectedItems.Count==0?null:(Item)cad.SelectedItems[0].Tag;
    }
    void RunStage(string operation,bool all){
        if(nx!=null){Say("지금 진행 중인 작업을 완료하세요.");return;}
        Item[] selected;
        if(operation=="apply"){
            selected=(all?fem.Items.Cast<Item>():fem.SelectedItems.Cast<Item>()).ToArray();
        }else{
            var rows=all?cad.Items.Cast<ListViewItem>():cad.CheckedItems.Count>0?cad.CheckedItems.Cast<ListViewItem>():cad.SelectedItems.Cast<ListViewItem>();
            selected=rows.Select(x=>(Item)x.Tag).ToArray();
        }
        if(selected.Length==0){Say("처리할 파일을 선택하세요.");return;}
        target=operation=="mesh"&&!auto.Checked?Number(size.Text,false):0;
        if(operation=="apply")values=Draft(true);
        BeginBatch(operation,selected);
    }
    Map[] Jobs(){return batch.Select(x=>new Map{{"key",x.Key},{"label",x.Title},{"record",stage=="cad"?null:x.Record}}).ToArray();}
    void BeginBatch(string operation,Item[] selection){
        stage=operation;batch=selection;total=batch.Length;done=errors=partial=received=0;meter.Value=0;
        Say((stage=="cad"?"이상화":stage=="mesh"?"FEM 생성":"물성 적용")+"   ·   "+total+"개 처리 시작");
        if(pending!=null){
            var token=S(pending,"token");Write(job+".reply."+token,new Map{{"phase","select"},{"token",token},{"action","start"},{"jobs",Jobs()}});
            pending=null;ControlsState();progress.Text="1 / "+total+" 처리 중";
        }else Launch();
    }
    void Collect(){
        while(received<batch.Length){
            Map result=Read(job+".item."+received);
            if(result==null)return;
            int index=received++;current=batch[index];
            if(S(result,"key")!=current.Key){errors++;Say("작업 대상 불일치 · "+current.Name);continue;}
            Say(current.Name+"   ·   "+S(result,"elapsed")+"초   ·   "+S(result,"message"));
            foreach(var w in A(result,"warnings"))Say("주의  ·  "+w);
            if(result.ContainsKey("record")&&(S(result,"state")=="cad"||S(result,"state")=="ok")){
                current.Record=(Map)result["record"];
                current.Coated=stage=="apply"&&!S(result,"message").Contains("미적용");
                if(stage=="apply"){current.Draft=values;if(!current.Coated)partial++;}
                if(stage=="mesh")current.MeshPath=job+"."+index+".quads";
                if(stage=="cad"){
                    current.MeshPath=null;
                    foreach(TreeNode n in Bodies())if(n.Tag==current){
                        n.ForeColor=Teal;if(!n.Text.EndsWith("✓"))n.Text+="   ✓";break;
                    }
                }
                done++;
            }else errors++;
            meter.Value=100*received/total;
            progress.Text=received+" / "+total+" 완료";
        }
    }
    void Schedule(bool manual){
        if(sync)return;
        previewOnly=manual;revision++;render.Stop();
        if(tabs.SelectedIndex==1)render.Start();
    }
    async void RenderPreview(){
        var x=FocusedCad();int serial=revision;
        if(x==null){estimate.Text="I_PRT를 선택하세요.";meshView.Scene=null;meshCaption.Text="메시 대상";return;}
        rendering=true;
        try{
            var r=x.Record;var a=A(r,"actual");var file=x.MeshPath;
            bool actual=x.Meshed&&!previewOnly;
            double spacing=actual||auto.Checked?0:Number(size.Text,false);
            bool refit=meshItem!=x||meshView.Scene==null;
            if(meshItem!=x){meshView.Scene=null;meshItem=x;}
            meshCaption.Text=x.CadName+"   ·   Foot "+(A(r,"blocks").Length-1)+"개";
            estimate.Text=actual?"저장본 읽는 중":"QUAD4 예상 수 계산 중";
            int count=0;bool limited=false;
            var scene=await Task.Run(()=>{
                if(!actual){var est=Estimated(r,spacing,out count);limited=count>120000;return est;}
                count=Convert.ToInt32(a[0]);var saved=Actual(file,count);
                if(saved!=null)return saved;limited=true;return Solid(r);
            });
            if(serial!=revision||IsDisposed)return;
            meshView.Scene=scene;if(refit)single.Fit(scene);
            estimate.Text=(limited?"형상만 표시   ·   ":"")+(actual?"저장본   ·   "+S(r,"size")+" mm   ·   절점 "+a[1]+"개":"예상   ·   "+(spacing>0?spacing+" mm":"자동 탐색 시작값"))+"   /   QUAD4  "+count.ToString("N0")+"개";
        }catch(Exception ex){if(serial==revision&&!IsDisposed){meshView.Scene=null;estimate.Text="미리보기   ·   "+ex.GetBaseException().Message;}}
        finally{rendering=false;}
    }
    void RefreshLists(){
        sync=true;cad.BeginUpdate();fem.BeginUpdate();
        try{
            var lastCad=FocusedCad();var lastFem=fem.SelectedItem;
            cad.Items.Clear();fem.Items.Clear();
            foreach(var i in items.Where(x=>VisibleItem(x)&&x.Record!=null)){
                var row=new ListViewItem(new[]{i.CadName,i.Meshed?"완료":"대기"}){Tag=i,ToolTipText=S(i.Record,"ip"),ForeColor=i.Meshed?Teal:Ink};
                cad.Items.Add(row);if(i.Meshed)fem.Items.Add(i);
            }
            if(cad.Items.Count>0){
                var n=cad.Items.Cast<ListViewItem>().FirstOrDefault(x=>x.Tag==(current??lastCad))??cad.Items[0];
                n.Selected=true;n.Focused=true;
            }
            if(fem.Items.Count>0)fem.SelectedIndex=Math.Max(0,fem.Items.IndexOf(current??lastFem??fem.Items[0]));
        }finally{cad.EndUpdate();fem.EndUpdate();sync=false;}
        ChangeEditor();ControlsState();Schedule(false);
    }
    void Finish(Map result){
        if(closing){Close();return;}
        if(restart!=null){string path=restart;restart=null;if(path=="")Reset();else Start(path);return;}
        if(stage=="scan"){
            if(stopping&&scanError==null){
                progress.Text="중지됨";Say("원본 읽기를 중지했습니다. 새로고침으로 다시 시도하세요.");
                if(tree.Nodes.Count>0)tree.Nodes[0].Text=Path.GetFileName(source)+" · 중지됨";
                ControlsState();
            }else ScanProblem(scanError??S(result,"message"));
            return;
        }
        if(stage=="apply"&&editing!=null&&batch.Contains(editing))editing=null;
        if(!stopping&&S(result,"state")!="batch"){errors++;Say(S(result,"message"));}
        if(!stopping&&received<total){Say("결과가 없는 대상 "+(total-received)+"개");errors+=total-received;}
        if(stage=="cad"&&current!=null&&tree.Nodes.Count>0){
            foreach(TreeNode t in Bodies())if(t.Tag==current){sync=true;tree.SelectedNode=t;sync=false;break;}
            ShowPart(current);
        }
        RefreshLists();
        progress.Text=stopping?"중지됨":errors>0?"오류 "+errors+"건":"완료 "+done+"건";
        if(!stopping&&partial>0){progress.Text="일부 미적용";Say("광학 물성 일부 미적용 "+partial+"건  ·  Module.log 확인");}
        else if(!stopping&&errors==0)Say((stage=="cad"?"이상화 완료  ·  FEM 설정에서 I_PRT를 선택하세요.":stage=="mesh"?"FEM 저장 완료  ·  물성 설정에서 FEM을 선택하세요.":"물성 적용 완료")+"   /   "+Output);
        else if(!stopping&&errors>0)Say("완료 "+done+"건   ·   오류 "+errors+"건   ·   실행 기록을 확인하세요.");
    }
}
