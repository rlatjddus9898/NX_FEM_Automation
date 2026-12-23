using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;
using System.Reflection;
using System.Diagnostics;
using System.Globalization;
using System.Web.Script.Serialization;
using System.Collections.Generic;
using D=System.Collections.Generic.Dictionary<string,object>;
[assembly:AssemblyTitle("NX Module 4.6.1")]
[assembly:AssemblyVersion("4.6.1.0")]
[assembly:AssemblyFileVersion("4.6.1.0")]

static class Bridge {
    public static readonly JavaScriptSerializer Json=new JavaScriptSerializer{MaxJsonLength=16000000};
    public static readonly UTF8Encoding Utf=new UTF8Encoding(false);
    public static string S(D d,string k){return d.ContainsKey(k)?Convert.ToString(d[k]):"";}
    public static object[] Items(object a){return ((System.Collections.IEnumerable)a).Cast<object>().ToArray();}
    public static D Read(string path){return Json.Deserialize<D>(File.ReadAllText(path,Utf));}
    public static void Send(string path,D data){
        var tmp=path+".tmp"; File.WriteAllText(tmp,Json.Serialize(data),Utf); File.Move(tmp,path);
    }
    public static string Journal(){
        using(var s=Assembly.GetExecutingAssembly().GetManifestResourceStream("NX_Module.py"))
        using(var r=new StreamReader(s,Utf))return r.ReadToEnd();
    }
    public static string Check(string src,string path,string ext){
        if(String.IsNullOrEmpty(path))throw new IOException(ext+" 결과 경로가 저널에 없습니다.");
        string file=Path.GetFullPath(path);
        if(!String.Equals(Path.GetDirectoryName(file),Path.GetDirectoryName(Path.GetFullPath(src)),StringComparison.OrdinalIgnoreCase)
           || String.Equals(file,Path.GetFullPath(src),StringComparison.OrdinalIgnoreCase)
           || !file.EndsWith(ext,StringComparison.OrdinalIgnoreCase))throw new IOException("결과 경로 확인 필요 · "+file);
        if(!File.Exists(file)||new FileInfo(file).Length<=0)throw new IOException("저장 파일이 없거나 비어 있습니다 · "+file);
        return file;
    }
    public static double Number(string raw,bool optical,string title){
        double x;
        if(!double.TryParse(raw.Trim().Replace(',','.'),NumberStyles.Float,CultureInfo.InvariantCulture,out x)
           || double.IsNaN(x)||double.IsInfinity(x)||(optical?(x<0||x>1):x<=0))
            throw new Exception(title+(optical?" 값은 0~1입니다.":" 값은 양수여야 합니다."));
        return x;
    }
    public static int Test(){
        var root=Directory.CreateDirectory(Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N"))).FullName;
        try{
            if(!Journal().Contains("def _publish_properties(")||Number("0,8",true,"")!=.8)return 1;
            string src=Path.Combine(root,"A_ASSY.prt");
            foreach(string name in new[]{"A_ASSY_i.prt","A_ASSY_i_thermal_002.fem","A_ASSY_002_i_thermal.fem"}){
                var p=Path.Combine(root,name);File.WriteAllText(p,"mock");if(Check(src,p,Path.GetExtension(p))!=p)return 2;
            }
            try{Check(src,src,".prt");return 3;}catch(IOException){}
            try{Check(src,Path.Combine(root,"absent.fem"),".fem");return 4;}catch(IOException){}
            var j=Path.Combine(root,"job.json");Send(j,new D{{"input",src},{"tabs",1}});
            if(S(Read(j),"input")!=src)return 5;
            var eventPath=j+".view.json";
            Send(eventPath,new D{{"candidates",new[]{new D{{"label","본체"},{"ids",new[]{0,1}}}}}});
            var first=Items(Read(eventPath)["candidates"]).Cast<D>().First();
            if(S(first,"label")!="본체"||Items(first["ids"]).Length!=2)return 7;
            try{Number("1.01",true,"");return 6;}catch(Exception){}
            return 0;
        }finally{Directory.Delete(root,true);}
    }
}
static class Start {
    [STAThread] static int Main(string[] args){
        if(args.Length>0&&args[0]=="--self-test")return Bridge.Test();
        Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new Desk(args.FirstOrDefault()));return 0;
    }
}

class Desk:Form {
    readonly Color ink=Color.FromArgb(24,46,68),accent=Color.FromArgb(0,104,119);
    readonly TabControl tabs=new TabControl();
    readonly TextBox src=new TextBox(), size=new TextBox(),trace=new TextBox();
    readonly CheckBox auto=new CheckBox();
    readonly ListBox parts=new ListBox();
    readonly Button[] action=new Button[3];
    readonly Viewer original=new Viewer(),dummy=new Viewer();
    readonly TextBox[,] fields=new TextBox[2,7];
    readonly string[] keys={"name","t","rho","cp","k","alpha","epsilon"};
    readonly string[] names={"재질명","셸 두께   mm","밀도   kg/m³","비열   J/(kg·K)","열전도도   W/(m·K)","태양흡수율   α","적외선 방사율   ε"};
    readonly Timer timer=new Timer{Interval=260};
    Button browse,cad,skip;
    Label state,femInfo,propsInfo;
    string root,job,runner,token="",phase="",last="",folder="",activeSrc;
    int available=0,foot,seq;
    bool closing,resetting;
    Process nx;
    Label L(Control c,string text,int x,int y,int w,int h,bool bold=false){
        var l=new Label{Text=text,TextAlign=ContentAlignment.MiddleLeft,ForeColor=ink,AutoEllipsis=true};
        if(bold)l.Font=new Font(Font,FontStyle.Bold);
        return Put(c,l,x,y,w,h);
    }
    T Put<T>(Control c,T v,int x,int y,int w,int h) where T:Control{
        v.SetBounds(x,y,w,h);c.Controls.Add(v);return v;
    }
    Button B(Control c,string s,int x,int y,int w,Action click,bool primary=false){
        var b=Put(c,new Button{Text=s,FlatStyle=FlatStyle.Flat,BackColor=primary?accent:Color.White,ForeColor=primary?Color.White:ink,Cursor=Cursors.Hand},x,y,w,36);
        b.FlatAppearance.BorderColor=primary?accent:Color.LightGray;
        b.Click+=(o,e)=>Safe(click);return b;
    }
    void Safe(Action act){try{act();}catch(Exception e){Status(e.Message,true);}}
    void Status(string msg,bool error=false){
        state.ForeColor=error?Color.Firebrick:ink;state.Text=msg;
        if(last!=msg){trace.AppendText(msg+Environment.NewLine);last=msg;}
    }
    public Desk(string arg){
        Text="NX Module 4.6.1   |   Space Systems Thermal";Font=new Font("Malgun Gothic",10);
        AutoScaleMode=AutoScaleMode.None; BackColor=Color.FromArgb(239,244,248);
        ClientSize=new Size(1040,735);MinimumSize=new Size(800,600);AutoScroll=true;
        StartPosition=FormStartPosition.CenterScreen;
        L(this,"NX MODULE    /    4.6.1",20,12,200,35,true);
        Put(this,src,222,17,538,28).ReadOnly=true;
        browse=B(this,"PRT 열기",771,11,110,Pick,true);
        B(this,"입력 초기화",890,11,128,Reset);
        Put(this,tabs,18,62,1002,515);
        tabs.SizeMode=TabSizeMode.Fixed;tabs.ItemSize=new Size(200,36);
        foreach(string title in new[]{"01   이상화","02   FEM 설정","03   물성 설정"})
            tabs.TabPages.Add(new TabPage(title){BackColor=Color.White});
        tabs.Selecting+=(o,e)=>{if(e.TabPageIndex>available){e.Cancel=true;Status("앞 단계의 결과가 생성되면 열 수 있습니다.");}};
        var a=tabs.TabPages[0];var f=tabs.TabPages[1];var p=tabs.TabPages[2];
        L(a,"조립품에서 본체 선택",20,13,335,32,true);
        Put(a,parts,20,52,358,315);parts.HorizontalScrollbar=true;parts.IntegralHeight=false;
        L(a,"원본 PRT와 Master 연결을 유지합니다.",20,370,365,30);
        action[0]=B(a,"외곽 만들기",20,411,358,Outline,true);
        L(a,"원본   /   드래그 회전 · 휠 확대 · 더블클릭 맞춤",400,13,565,32,true);
        Put(a,original,400,52,572,395);
        parts.SelectedIndexChanged+=delegate{original.SelectGroup(parts.SelectedIndex);};
        L(f,"Space Systems Thermal   ·   mm",20,13,360,34,true);
        L(f,"Split 바디 전체 Mesh Mating\n본체 6면과 Foot 밑면만 2D QUAD4",20,52,358,60);
        Put(f,auto,20,129,352,32).Text="생성 가능한 최대 크기 자동 탐색";auto.Checked=true;
        L(f,"목표 크기   mm",20,170,155,32);Put(f,size,181,172,170,28);size.Text="8";size.Enabled=false;
        auto.CheckedChanged+=delegate{size.Enabled=auto.Enabled&&!auto.Checked;};
        femInfo=L(f,"",20,215,357,177);
        cad=B(f,"PRT만 저장",20,411,134,()=>Reply("cad"));
        action[1]=B(f,"2D FEM 생성",165,411,212,Generate,true);
        L(f,"DUMMY   /   분할 형상",400,13,565,32,true);
        Put(f,dummy,400,52,572,395);
        propsInfo=L(p,"",22,8,940,39,true);
        L(p,"열물성   /   SI",30,49,265,35,true);L(p,"본체   ·   6면",302,49,300,35,true);
        L(p,"Foot   ·   최하면",648,49,290,35,true);
        for(int i=0;i<7;i++){
            L(p,names[i],30,87+40*i,252,29);
            for(int z=0;z<2;z++)fields[z,i]=Put(p,new TextBox{MaxLength=50},302+346*z,89+40*i,307,30);
        }
        L(p,"등방성 재질을 영역별로 생성합니다.  α, ε는 0~1 사이 값입니다.",30,367,908,32);
        B(p,"본체 값 → Foot",30,410,172,()=>{if(phase=="properties"&&foot>0)for(int i=0;i<7;i++)fields[1,i].Text=fields[0,i].Text;});
        skip=B(p,"FEM만 유지",535,410,169,()=>Reply("skip"));
        action[2]=B(p,"물성 적용 및 저장",713,410,242,Apply,true);
        state=L(this,"PRT를 선택하거나 이 창에 끌어 놓으세요.",22,581,805,39,true);
        B(this,"결과 폴더",870,585,147,()=>{if(Directory.Exists(folder))Process.Start("explorer.exe","\""+folder+"\"");});
        Put(this,trace,21,630,996,86);trace.Multiline=true;trace.Height=86;trace.ReadOnly=true;
        trace.ScrollBars=ScrollBars.Vertical;trace.BackColor=Color.White;
        AllowDrop=true;
        DragEnter+=(o,e)=>{if(nx==null&&e.Data.GetDataPresent(DataFormats.FileDrop))e.Effect=DragDropEffects.Copy;};
        DragDrop+=(o,e)=>Safe(()=>LoadPart(((string[])e.Data.GetData(DataFormats.FileDrop))[0]));
        FormClosing+=(o,e)=>{if(nx!=null){e.Cancel=true;closing=true;Stop();}};
        Shown+=delegate{if(!String.IsNullOrEmpty(arg))Safe(()=>LoadPart(arg));};
        timer.Tick+=delegate{Safe(Poll);};timer.Start();Enable("");
    }
    void Enable(string stage){
        phase=stage;
        browse.Enabled=nx==null;
        action[0].Enabled=stage=="select";cad.Enabled=action[1].Enabled=stage=="review";
        skip.Enabled=action[2].Enabled=stage=="properties";
        auto.Enabled=stage=="review";size.Enabled=auto.Enabled&&!auto.Checked;
        parts.Enabled=stage=="select"||nx==null;
    }
    void ClearInputs(){
        available=0;tabs.SelectedIndex=0;src.Clear();parts.Items.Clear();size.Text="8";auto.Checked=true;
        foreach(var t in fields){t.Clear();t.Enabled=true;t.ReadOnly=false;}
        original.ClearData();dummy.ClearData();propsInfo.Text=femInfo.Text="";trace.Clear();last="";folder="";
        seq=0;token="";resetting=false;Enable("");Status("원본 PRT를 선택하세요.");
    }
    void Reset(){if(nx==null)ClearInputs();else{resetting=true;Stop();}}
    void Stop(){
        if(phase=="properties"){Reply("skip");return;}
        File.WriteAllText(job+".stop","stop");Enable("");Status("NX 정리 대기 중…");
    }
    string Choose(string title,string filter){
        using(var d=new OpenFileDialog{Title=title,Filter=filter,CheckFileExists=true})
            return d.ShowDialog(this)==DialogResult.OK?d.FileName:null;
    }
    void Pick(){string p=Choose("원본 조립품 또는 단품","NX Part|*.prt");if(p!=null)LoadPart(p);}
    void LoadPart(string p){
        if(nx!=null)return;
        p=Path.GetFullPath(p);
        if(!File.Exists(p)||!p.EndsWith(".prt",StringComparison.OrdinalIgnoreCase))throw new Exception("원본 PRT를 선택하세요.");
        if(!File.Exists(runner)){
            foreach(string d in new[]{Environment.GetEnvironmentVariable("UGII_BASE_DIR"),Environment.GetEnvironmentVariable("UGII_ROOT_DIR"),@"C:\Program Files\Siemens\NX2007"}){
                if(String.IsNullOrEmpty(d))continue;
                runner=new[]{"NXBIN","", @"..\NXBIN"}.Select(x=>Path.Combine(d,x,"run_journal.exe")).FirstOrDefault(File.Exists);
                if(runner!=null)break;
            }
            if(!File.Exists(runner))runner=Choose("NXBIN 폴더의 run_journal.exe 선택","NX Journal|run_journal.exe");
            if(!File.Exists(runner))return;
        }
        ClearInputs();activeSrc=src.Text=p;folder=Path.GetDirectoryName(p);
        root=Directory.CreateDirectory(Path.Combine(Path.GetTempPath(),"NX_Module_37_"+Guid.NewGuid().ToString("N"))).FullName;
        job=Path.Combine(root,"job.json");
        string script=Path.Combine(root,"NX_Module.py");
        File.WriteAllText(script,Bridge.Journal(),Bridge.Utf);
        Bridge.Send(job,new D{{"input",p},{"review",1},{"tabs",1}});
        var info=new ProcessStartInfo(runner,"\""+script+"\""){WorkingDirectory=folder,UseShellExecute=false,CreateNoWindow=true};
        info.EnvironmentVariables["NX_IDEALIZE_JOB"]=job;
        nx=Process.Start(info);Enable("");Status("NX 시작 · 같은 폴더 및 하위 PRT 로드");
    }
    void Outline(){
        if(parts.SelectedIndex<0||!original.Available(parts.SelectedIndex))throw new Exception("Box를 선택하세요.");
        Reply("start",new D{{"index",parts.SelectedIndex},{"size",8},{"step_mm",0}});
    }
    void Generate(){Reply("approve",new D{{"size",auto.Checked?0:Bridge.Number(size.Text,false,"크기")}});}
    void Apply(){
        var data=new D();
        for(int z=0;z<(foot>0?2:1);z++){
            string zone=z==0?"BOX":"FOOT";var row=new D();
            row["name"]=fields[z,0].Text.Trim();
            if((string)row["name"]=="")throw new Exception(zone+" 재질명을 입력하세요.");
            for(int i=1;i<7;i++)row[keys[i]]=Bridge.Number(fields[z,i].Text,i>=5,zone+" "+names[i]);
            data[zone]=row;
        }
        Reply("apply",new D{{"values",data}});
        foreach(var field in fields)field.ReadOnly=true;
    }
    void Reply(string cmd,D data=null){
        if(nx==null||phase=="")return;
        data=data??new D();data["token"]=token;data["phase"]=phase;data["action"]=cmd;
        Bridge.Send(job+".reply."+token,data);Enable("");Status("NX 처리 중…");
    }
    void Poll(){
        if(nx==null)return;
        if(nx.HasExited){
            int exit=nx.ExitCode;nx.Dispose();nx=null;Enable("");
            try{
                if(!File.Exists(job+".result.json"))throw new Exception("NX 저널 종료 "+exit+" · 진단 폴더 "+root);
                D r=Bridge.Read(job+".result.json");string result=Bridge.S(r,"state");
                var msg=Bridge.S(r,"message");
                if(result=="ok"||result=="cad"){
                    msg+="\r\n"+Bridge.Check(activeSrc,Bridge.S(r,"ip"),".prt");
                    if(result=="ok")msg+="\r\n"+Bridge.Check(activeSrc,Bridge.S(r,"fem"),".fem");
                }
                if(r.ContainsKey("warnings"))foreach(var warn in Bridge.Items(r["warnings"]))msg+="\r\n"+warn;
                Status(msg,result=="error");
                if(result!="error")try{Directory.Delete(root,true);}catch(IOException){}
            }finally{if(resetting)ClearInputs();if(closing)Close();}
            return;
        }
        File.WriteAllText(job+".alive","1");
        if(resetting||closing)return;
        try{
            if(phase==""&&File.Exists(job+".progress.json"))Status(Bridge.S(Bridge.Read(job+".progress.json"),"stage"));
            if(!File.Exists(job+".view.json"))return;
            var v=Bridge.Read(job+".view.json");
            int n=Convert.ToInt32(v["seq"]);if(n<=seq)return;
            string stage=Bridge.S(v,"phase");token=Bridge.S(v,"token");
            if(stage=="select"){
                var rows=Bridge.Items(v["candidates"]).Cast<D>().ToArray();
                parts.Items.Clear();foreach(var row in rows)parts.Items.Add(Bridge.S(row,"label"));
                original.LoadData(job,"a",rows,Bridge.Items(v["groups"]).Cast<D>().ToArray());
                parts.SelectedIndex=Array.FindIndex(rows,r=>Bridge.Items(r["ids"]).Length>0);
                Enable(stage);Status("본체 선택 후 외곽 만들기를 누르세요.");
            }else if(stage=="review"){
                dummy.LoadData(job,"b",null,null);
                available=1;tabs.SelectedIndex=1;foot=Convert.ToInt32(v["foot"]);
                femInfo.Text=Bridge.S(v,"info");Enable(stage);
                Status("DUMMY 저장 및 재열기 확인 · "+Bridge.S(v,"ip"));
            }else if(stage=="properties"){
                available=2;tabs.SelectedIndex=2;
                propsInfo.Text=String.Format("QUAD4   {0}개     /     절점   {1}개     /     목표   {2:0.####} mm     /     Foot   {3}개",v["elements"],v["nodes"],v["size"],foot);
                for(int i=0;i<7;i++)fields[1,i].Enabled=foot>0;
                Enable(stage);Status("FEM 저장 및 재열기 확인 · "+Bridge.S(v,"fem"));
            }
            seq=n;
        }catch(IOException){}
    }
}

// The journal publishes little-endian triangles in assembly coordinates.
class Viewer:Control {
    float[] data;
    int[] groups;
    D[] rows;
    int selected=-1;
    float zoom=1;
    double az,el;
    Point start;
    struct Tri {public PointF[] p; public double z;public int shade;}
    public Viewer(){
        DoubleBuffered=true;BackColor=Color.FromArgb(232,239,245);
        MouseDown+=(s,e)=>{start=e.Location;Focus();};
        MouseMove+=(s,e)=>{if(e.Button!=MouseButtons.None){az+=(e.X-start.X)*.01;el+=(e.Y-start.Y)*.01;start=e.Location;Invalidate();}};
        MouseWheel+=(s,e)=>{zoom=Math.Max(.1f,Math.Min(10f,zoom*(e.Delta>0?1.15f:.87f)));Invalidate();};
        DoubleClick+=delegate{Fit();}; Fit();
    }
    void Fit(){zoom=1;az=-.56;el=.58;Invalidate();}
    public bool Available(int i){return rows==null||Bridge.Items(rows[i]["ids"]).Length>0;}
    public void SelectGroup(int i){selected=i;Fit();}
    public void ClearData(){data=null;rows=null;groups=null;selected=-1;Invalidate();}
    public void LoadData(string job,string ext,D[] candidates,D[] meta){
        try{
            string dir=Path.GetDirectoryName(File.ReadAllText(job+".live",Bridge.Utf));
            var bytes=File.ReadAllBytes(Path.Combine(dir,"00000001."+ext));
            if(bytes.Length%36!=0)throw new InvalidDataException();
            data=new float[bytes.Length/4];Buffer.BlockCopy(bytes,0,data,0,bytes.Length);
            rows=candidates;groups=meta==null?new[]{data.Length/9}:meta.Select(d=>Convert.ToInt32(d["count"])).ToArray();
            if(groups.Sum()!=data.Length/9)throw new InvalidDataException();
            Fit();
        }catch(IOException){ClearData();}
    }
    protected override void OnPaint(PaintEventArgs e){
        base.OnPaint(e);
        if(data==null){TextRenderer.DrawText(e.Graphics,"3D 미리보기",Font,ClientRectangle,Color.SlateGray,TextFormatFlags.HorizontalCenter|TextFormatFlags.VerticalCenter);return;}
        var ids=selected>=0&&rows!=null?new HashSet<int>(Bridge.Items(rows[selected]["ids"]).Select(x=>Convert.ToInt32(x))):null;
        double c=Math.Cos(az),s=Math.Sin(az),a=Math.Cos(el),b=Math.Sin(el);
        var faces=new List<Tri>();int i=0;
        float l=float.MaxValue,r=float.MinValue,t=l,h=r;
        for(int g=0;g<groups.Length;g++){
            int end=i+groups[g]*9;if(ids!=null&&!ids.Contains(g)){i=end;continue;}
            int jump=9*Math.Max(1,groups[g]/45000);
            for(;i<end;i+=jump){
                var f=new Tri{p=new PointF[3]};
                for(int j=0;j<3;j++){
                    int k=i+j*3;
                    double x=data[k]*c-data[k+1]*s,y=data[k]*s+data[k+1]*c,z=data[k+2];
                    float px=(float)x,py=(float)(y*b-z*a);f.z+=y*a+z*b;
                    f.p[j]=new PointF(px,py);
                    l=Math.Min(l,px);r=Math.Max(r,px);t=Math.Min(t,py);h=Math.Max(h,py);
                }
                double dx=f.p[1].X-f.p[0].X,dy=f.p[1].Y-f.p[0].Y;
                double area=Math.Abs(dx*(f.p[2].Y-f.p[0].Y)-dy*(f.p[2].X-f.p[0].X));
                double u=data[i+3]-data[i],v=data[i+4]-data[i+1],w=data[i+5]-data[i+2];
                double d=data[i+6]-data[i],q=data[i+7]-data[i+1],m=data[i+8]-data[i+2];
                double norm=Math.Sqrt(Math.Pow(v*m-w*q,2)+Math.Pow(w*d-u*m,2)+Math.Pow(u*q-v*d,2));
                f.shade=(int)(90*Math.Min(1,area/Math.Max(norm,1e-16)));
                faces.Add(f);
            }
            i=end;
        }
        if(faces.Count==0)return;
        float scale=zoom*Math.Min((Width-46)/Math.Max(.001f,r-l),(Height-46)/Math.Max(.001f,h-t));
        var gr=e.Graphics;gr.TranslateTransform(Width*.5f,Height*.5f);gr.ScaleTransform(scale,scale);gr.TranslateTransform(-(l+r)*.5f,-(t+h)*.5f);
        faces.Sort((u,v)=>u.z.CompareTo(v.z));
        using(var brush=new SolidBrush(Color.Black))using(var pen=new Pen(Color.FromArgb(65,25,55,70),.7f/scale)){
            foreach(var f in faces){
                brush.Color=Color.FromArgb(35+f.shade,95+f.shade,115+f.shade);
                gr.FillPolygon(brush,f.p);if(faces.Count<2000)gr.DrawPolygon(pen,f.p);
            }
        }
    }
}
