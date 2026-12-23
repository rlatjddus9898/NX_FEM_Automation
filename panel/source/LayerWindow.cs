using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Globalization;
using System.Collections.Generic;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace PanelCore
{
internal sealed class LayerWindow:Form
{
    readonly Settings config;
    readonly Action<Job> publish;
    internal bool Working {get{return busy;}}
    internal bool SameJobs(List<Job> other){return jobs.SequenceEqual(other) && files.SequenceEqual(other.Select(j=>j.Fem)) && generations.SequenceEqual(other.Select(j=>ResultPaths.Layers(j.Fem)));}
    readonly string[] files,generations;
    Job focusAtEntry;
    internal void SelectFocus(Job j)
    {
        if(j!=focusAtEntry && j!=null && jobs.Contains(j))list.SelectedIndex=jobs.IndexOf(j);
        focusAtEntry=j;
    }
    internal void Keep(Dictionary<string,string[]> cache)
    {
        Remember();
        for(int i=0;i<files.Length;i++) cache[files[i]]=drafts[i];
    }
    internal void Restore(Dictionary<string,string[]> cache)
    {
        for(int i=0;i<files.Length;i++)
        {
            string[] values;
            if(cache.TryGetValue(files[i],out values) && values.Length==fields.Length)drafts[i]=(string[])values.Clone();
        }
        selected=-1;Switch();
    }
    readonly List<Job> jobs;
    readonly ListBox list=new ListBox{HorizontalScrollbar=true,IntegralHeight=false};
    readonly string[][] drafts;
    readonly string[] outputs;
    readonly TextBox[] fields=new TextBox[30];
    readonly WorkflowFooter footer;
    readonly ToolTip details=new ToolTip{AutoPopDelay=15000};
    Flow running;
    string Notice
    {
        get{return footer.Detail.Text;}
        set
        {
            footer.Detail.Text=(value??"").Replace("\r"," ").Replace("\n","   ·   ");
            details.SetToolTip(footer.Detail,value);
        }
    }
    void Stop()
    {
        if(running==null)return;
        running.stop=true;
        footer.Command.Enabled=false;
        footer.State.Text="중지 요청";
        Notice="현재 FEM 처리를 중지합니다. 이미 저장된 결과는 유지합니다.";
    }
    void Track(Flow flow,int slot,int count,Job job)
    {
        running=flow;
        string prefix=(slot+1)+"/"+count+"  "+Path.GetFileName(job.Fem)+"   ·   ";
        footer.Advance(slot,count,0);
        Notice=prefix+"FEM 확인 중";
        flow.LayerProgress=message=>{
            int pc=flow.LayerPercent;
            if(!IsHandleCreated || IsDisposed)return;
            BeginInvoke((Action)(()=>{
                if(running!=flow || flow.stop || !busy)return;
                footer.Advance(slot,count,pc);
                Notice=prefix+message;
            }));
        };
    }
    readonly Control canvas;
    readonly SweepView layerView=new SweepView{SingleTitle="층 분리"};
    readonly ComboBox layerMode=new ComboBox{DropDownStyle=ComboBoxStyle.DropDownList};
    readonly Timer viewTimer=new Timer{Interval=120};
    PanelDisplay localModel;
    string localVersion="";
    int request;
    bool switching;
    void ScheduleView()
    {
        if(IsDisposed || selected<0 || switching)return;
        ++request;
        viewTimer.Stop();
        if(Visible && !busy)viewTimer.Start();
    }
    async void UpdateView()
    {
        viewTimer.Stop();
        if(selected<0 || busy || IsDisposed || !Visible)return;
        var job=jobs[selected];
        int ticket=request;
        string version=job.Fem+"|"+job.FemHash+"|"+job.Folder;
        string label=layerMode.Text;
        int mode=layerMode.SelectedIndex;
        double gap;
        if(!double.TryParse(fields[27].Text,NumberStyles.Float,CultureInfo.InvariantCulture,out gap) ||
           !(gap>0 && gap<1e8))
        {
            layerView.SingleModel(label,null,"외면 오프셋을 확인하세요.",.4);
            return;
        }
        try
        {
            var model=localVersion==version?localModel:null;
            if(model==null)
            {
                localModel=null;localVersion="";
                layerView.SingleModel(label,null,"메시 읽는 중",.4);
                model=await Task.Run(()=>PanelDisplay.Read(job));
                if(IsDisposed || ticket!=request)return;
                localVersion=version;localModel=model;
            }
            var surface=await Task.Run(()=>model.View(mode,gap));
            if(IsDisposed || ticket!=request)return;
            layerView.SingleModel(label,surface,surface.Caption,mode==0?.36:mode==1?.52:mode==4?-1.1:1.1);
        }
        catch(Exception e)
        {
            if(IsDisposed || ticket!=request)return;
            layerView.SingleModel(label,null,"표시할 수 없습니다. "+e.Message,.4);
        }
    }
    readonly Action<string> reveal,log;
    int selected=-1;
    bool busy;
    readonly Label outcome;
    readonly Dictionary<Job,string> outcomes=new Dictionary<Job,string>();
    void ShowOutcome(string message,bool success)
    {
        if(!busy)footer.End(success?"완료":message==""?"준비":"확인 필요",success,message!="" && !success);
        outcome.Text=message;outcome.Visible=message!="";
        outcome.BackColor=success?Home.Teal:Color.FromArgb(149,71,24);
    }
    static readonly string[] names={"재료명 / 컬렉터명","두께   mm","밀도   kg/m³","비열   J/(kg·K)","열전도도 X   W/(m·K)","열전도도 Y   W/(m·K)","열전도도 Z   W/(m·K)","태양흡수율   α","적외선 방사율   ε"};
    internal LayerWindow(List<Job> items,Job focus,Action<string> show,Action<string> write,Settings settings,Action back,Action<Job> after,Action nextAssembly)
    {
        generations=items.Select(j=>ResultPaths.Layers(j.Fem)).ToArray();
        focusAtEntry=focus;files=items.Select(j=>j.Fem).ToArray(); publish=after;config=settings;reveal=show;log=write;jobs=items;
        Text="Panel 0.99.4    |    물성 설정";
        StartPosition=FormStartPosition.CenterParent;Font=Home.Ft(9);BackColor=Home.Paper;
        AutoScaleMode=AutoScaleMode.None;
        ClientSize=new Size(1110,574+WorkflowFooter.BarHeight);
        var body=new Panel{Dock=DockStyle.Fill,AutoScroll=true};
        Controls.Add(body);
        footer=new WorkflowFooter(this,Stop){Dock=DockStyle.Bottom};
        Disposed+=delegate{++request;viewTimer.Dispose();details.Dispose();};
        canvas=new Panel{Size=new Size(1110,574),BackColor=Color.White};
        body.Controls.Add(canvas);

        var head=new Panel{Size=new Size(1110,64),BackColor=Home.Navy};canvas.Controls.Add(head);
        Home.L(head,"물성 설정",20,8,150,45,Home.Ft(16,true),Color.White);
        outcome=Home.L(head,"",182,11,525,42,Home.Ft(11,true),Color.White);
        outcome.TextAlign=ContentAlignment.MiddleCenter;outcome.Visible=false;

        var reset=Home.B(head,"기본값 복원",733,14,174,ResetLayerInputs,Home.Teal);
        Home.B(head,"FEM으로 돌아가기",922,14,165,back,Home.Blue);
        Home.L(canvas,"3D FEM   ·   "+jobs.Count+"개",20,77,275,30,Home.Ft(11,true),Home.Navy);
        list.SetBounds(20,115,276,96);canvas.Controls.Add(list);
        layerMode.Items.AddRange(new object[]{"층 분리","입력 간격","상부 표피","코어","하부 표피"});
        layerMode.Font=Home.Ft(9,true);
        layerMode.SelectedIndex=0;
        canvas.Controls.Add(layerMode);
        canvas.Controls.Add(layerView);
        var fit=Home.B(canvas,"화면 맞춤",204,219,92,layerView.Fit,null,28);
        details.SetToolTip(layerMode,"층 분리는 화면에서만 간격을 넓힙니다. 입력 간격은 각 외면에서 설정한 오프셋을 사용합니다.");
        details.SetToolTip(layerView,"청록 상부 표피  ·  파랑 코어  ·  주황 하부 표피. 마우스 오른쪽 버튼으로 이동합니다.");
        drafts=new string[jobs.Count][];outputs=new string[jobs.Count];
        for(int i=0;i<jobs.Count;i++)
        {
            var j=jobs[i];list.Items.Add(Path.GetFileName(j.Fem)+"    ·    "+Path.GetDirectoryName(j.Fem));
            drafts[i]=Values(LayerSpec.Defaults());
            try
            {
                string parent=ResultPaths.Layers(j.Fem);
                if(!Directory.Exists(parent)) continue;
                foreach(string dir in Directory.GetDirectories(parent).OrderByDescending(v=>v))
                {
                    string file=Path.Combine(dir,"properties.xml");
                    if(!File.Exists(file))
                    {
                        var receipt=Path.Combine(dir,"published.txt");
                        if(File.Exists(receipt) && File.Exists(Path.Combine(dir,"null-quads.csv")) &&
                            File.ReadLines(receipt).FirstOrDefault()==j.FemHash.Split('-')[0])
                        {
                            outputs[i]=dir;
                            string saved=Path.Combine(dir,"null-optics-readback.tsv");
                            if(File.Exists(saved))
                            {
                                var line=File.ReadAllText(saved).Trim().Split('\t');
                                if(line.Length==7 && line[0]=="NULL" && line[1]=="TOP")
                                {drafts[i][28]=line[2];drafts[i][29]=line[3];}
                            }
                            break;
                        }
                        continue;
                    }
                    var a=LayerSpec.Read(file);
                    if(a.FemHash!=j.FemHash) continue;
                    if(a.Core.Name=="AL")a.Core.Name=LayerSpec.Defaults().Core.Name;
                    // Keep old values editable even if equal names need disambiguation.
                    drafts[i]=Values(a);outputs[i]=dir;
                    if(!File.Exists(Path.Combine(dir,"null-shell-readback.tsv")))
                        drafts[i][28]=drafts[i][29]="";
                    if(File.Exists(Path.Combine(dir,"applied.txt")) && File.Exists(Path.Combine(dir,"optics-read.txt")) &&
                        File.ReadAllText(Path.Combine(dir,"optics-read.txt")).Trim()=="0,0,0")outcomes[j]="물성 적용 완료";
                    break;
                }
            }
            catch(Exception e){log("이전 물성 확인 · "+e.Message);}
        }
        var copyAll=Home.B(canvas,"현재 패널 물성 → 전체 복사",20,446,276,CopyAll,Home.Blue);
        var folder=Home.B(canvas,"저장한 결과 폴더 열기",20,489,276,Open,Home.Navy);
        Home.L(canvas,"패널 로컬 좌표 기준",321,78,178,32,Home.Ft(10,true),Home.Muted);
        for(int c=0;c<3;c++)
        {
            int x=509+195*c;
            Home.L(canvas,new[]{"상부  ·  2D","코어  ·  3D","하부  ·  2D"}[c],x,78,181,31,Home.Ft(11,true),c==1?Home.Blue:c==0?Home.Teal:Color.FromArgb(165,88,10));
            for(int r=0;r<9;r++)
            {
                int y=115+37*r;
                if(c==0) Home.L(canvas,names[r],321,y,184,27,Home.Ft(9,true),Home.Ink);
                if(c==1&&r==1 || c!=1&&(r==5||r==6))
                {
                    Home.L(canvas,c==1?"기존 HEXA8 유지":"등방성 · X와 동일",x,y,179,27,Home.Ft(9),Home.Muted);continue;
                }
                int index=InputIndex(c,r);
                var t=fields[index]=new TextBox{Font=Home.Ft(10)};
                if(index==28 || index==29)
                {
                    t.BackColor=Color.FromArgb(232,247,245);
                    t.AccessibleName="Null Shell Top "+names[r];
                    details.SetToolTip(t,"두 값을 입력하면 물성 적용 시 코어 전체 자유면에 Null Shell을 생성합니다. 두 칸을 비우면 제외합니다.");
                }
                t.SetBounds(x,y,178,28);canvas.Controls.Add(t);
            }
        }
        Home.L(canvas,"양쪽 외면 오프셋   mm",321,452,185,30,Home.Ft(9,true),Home.Ink);
        fields[27]=new TextBox{Font=Home.Ft(10)};fields[27].SetBounds(509,454,90,28);canvas.Controls.Add(fields[27]);
        Home.L(canvas,"각 외면에서 바깥쪽으로 이동",613,451,260,30,Home.Ft(9),Home.Muted);
        var copySheet=Home.B(canvas,"상부 → 하부 복사",899,448,178,CopySheet,Home.Teal);
        Home.L(canvas,"코어 열의 두 광학값은 자유면 Null Shell의 Top에 적용됩니다.  (0~1)",321,485,763,32,Home.Ft(9,true),Home.Teal);
        Home.B(canvas,"다음  ·  Assembly FEM",482,524,198,nextAssembly,Home.Navy,36);
        var apply=Home.B(canvas,"한 번에 적용",696,524,177,()=>Run(false),Home.Teal,36);
        var applyAll=Home.B(canvas,"전체 FEM 적용",889,524,190,()=>Run(true),Home.Blue,36);
        foreach(var input in fields)if(input!=null)input.TextChanged+=delegate{
            if(!busy && selected>=0 && input.Focused){outcomes.Remove(jobs[selected]);ShowOutcome("",false);}
        };
        // Keep the field grid aligned on the right. Give all extra width
        // to the model and the filenames on the left.
        var grid=canvas.Controls.Cast<Control>().Where(c=>c.Left>=315).ToDictionary(c=>c,c=>c.Location);
        head.Anchor=AnchorStyles.Top|AnchorStyles.Left|AnchorStyles.Right;
        foreach(Button b in head.Controls.OfType<Button>())b.Anchor=AnchorStyles.Top|AnchorStyles.Right;
        outcome.Anchor=AnchorStyles.Left|AnchorStyles.Top|AnchorStyles.Right;
        Action arrange=()=>{
            int w=Math.Max(1050,Math.Min(1740,body.ClientSize.Width-4)),h=Math.Max(574,body.ClientSize.Height-4);
            int delta=w-1110,ww=276+delta,lh=Math.Min(180,88+(h-574)/4);
            canvas.SuspendLayout();
            canvas.SetBounds(Math.Max(0,(body.ClientSize.Width-w)/2),0,w,h);
            foreach(var p in grid)
                p.Key.Location=new Point(p.Value.X+delta,p.Value.Y+(h-574)/2);
            list.SetBounds(20,113,ww,lh);
            layerMode.SetBounds(20,121+lh,ww-102,28);
            fit.SetBounds(20+ww-92,119+lh,92,28);
            layerView.SetBounds(20,154+lh,ww,h-247-lh);
            copyAll.SetBounds(20,h-85,ww,32);
            folder.SetBounds(20,h-45,ww,32);
            canvas.ResumeLayout();
        };
        body.Resize+=delegate{arrange();};
        arrange();
        viewTimer.Tick+=delegate{UpdateView();};
        layerMode.SelectedIndexChanged+=delegate{ScheduleView();};
        fields[27].TextChanged+=delegate{ScheduleView();};
        VisibleChanged+=delegate{
            if(IsDisposed || Disposing)return;
            if(Visible){arrange();ScheduleView();}
            else{++request;viewTimer.Stop();}
        };
        Shown+=delegate{ScheduleView();};
        list.SelectedIndexChanged+=delegate{Switch();};
        if(jobs.Count>0)list.SelectedIndex=Math.Max(0,jobs.IndexOf(focus));
        else
        {
            string[] defaults=Values(LayerSpec.Defaults());
            for(int i=0;i<fields.Length;i++)if(fields[i]!=null)
            {
                fields[i].Text=defaults[i];fields[i].ReadOnly=true;
            }
            foreach(var b in new[]{reset,copyAll,copySheet,apply,applyAll,folder,fit})b.Enabled=false;
            layerMode.Enabled=list.Enabled=false;
            layerView.SingleModel("패널",null,"FEM 설정에서 메시를 생성하면 여기에 표시됩니다.",.4);
            footer.End("FEM 대기");
            Notice="기본 물성값을 표시합니다. FEM을 생성한 뒤 값을 편집하고 적용할 수 있습니다.";
        }
        FormClosing+=delegate(object sender,FormClosingEventArgs e){if(busy)e.Cancel=true;};
    }
    void ResetLayerInputs()
    {
        var values=Values(LayerSpec.Defaults());
        for(int i=0;i<fields.Length;i++)if(fields[i]!=null)fields[i].Text=values[i];
        outcomes.Remove(jobs[selected]);ShowOutcome("",false);
        Remember();Notice="현재 패널의 입력값을 기본값으로 복원했습니다.";
    }
    void Remember()
    {
        if(selected<0)return;
        for(int i=0;i<fields.Length;i++)if(fields[i]!=null)drafts[selected][i]=fields[i].Text.Trim();
    }
    void Switch()
    {
        if(list.SelectedIndex<0)return;
        switching=true;
        Remember(); selected=list.SelectedIndex;
        layerView.SingleModel(layerMode.Text,null,"메시 읽는 중",.4);
        for(int i=0;i<fields.Length;i++)if(fields[i]!=null)fields[i].Text=drafts[selected][i];
        switching=false;
        ScheduleView();
        string saved;
        bool done=outcomes.TryGetValue(jobs[selected],out saved);
        ShowOutcome(done?saved:"",done);
        Notice=jobs[selected].Fem;
        if(!String.IsNullOrEmpty(outputs[selected]))
        {
            string path=Path.Combine(outputs[selected],"panel-status.txt");
            if(File.Exists(path))
            {
                string result=Path.Combine(outputs[selected],"applied.txt");
                Notice=File.Exists(result)?File.ReadAllText(result):File.ReadAllText(path).Split('\n')[0];
            }
        }
    }
    void CopySheet()
    {
        for(int i=0;i<9;i++)if(fields[i]!=null)fields[18+i].Text=fields[i].Text;
        outcomes.Remove(jobs[selected]);ShowOutcome("",false);
        Notice="상부 표피 값을 하부에 복사했습니다.";
    }
    void CopyAll()
    {
        Remember();
        for(int i=0;i<jobs.Count;i++)drafts[i]=(string[])drafts[selected].Clone();
        outcomes.Clear();ShowOutcome("",false);
        Notice="전체 "+jobs.Count+"개에 입력값을 복사했습니다. 생성 시 저장됩니다.";
    }
    void Open()
    {
        string parent=Path.GetDirectoryName(jobs[selected].Fem);
        if(Directory.Exists(parent))reveal(parent);
        else Notice="현재 패널의 저장 결과가 없습니다.";
    }
    internal static string[] Values(LayerSpec a)
    {
        var data=new List<string>();
        foreach(var v in new[]{a.Upper,a.Core,a.Lower})
        {
            data.Add(v.Name);
            data.AddRange(new[]{v.Thickness,v.Rho,v.Cp,v.Kx,v.Ky,v.Kz,v.Alpha,v.Emissivity}.Select(x=>x.ToString("R",CultureInfo.InvariantCulture)));
        }
        foreach(double v in new[]{a.Offset,a.NullAlpha,a.NullEmissivity})data.Add(v.ToString("R",CultureInfo.InvariantCulture));
        return data.ToArray();
    }
    // The two inputs in the middle column target the surface shell.
    // Slots 16/17 remain reserved for the inactive volume radiation fields.
    internal static int InputIndex(int column,int row)
    {
        return column==1 && (row==7 || row==8) ? 28+(row-7) : column*9+row;
    }
    internal static LayerSpec ReadInputs(string[] values,Flow flow)
    {
        bool solar=!String.IsNullOrWhiteSpace(values[28]);
        bool ir=!String.IsNullOrWhiteSpace(values[29]);
        if(solar!=ir)throw new InvalidDataException("코어 열에 Null Shell의 태양흡수율과 적외선 방사율을 모두 입력하거나 두 칸을 비우세요.");
        var spec=Parse(values,solar);
        flow.IncludeNullShell=solar;
        return spec;
    }
    internal static double[] NullInputs(string[] a)
    {
        double solar,ir;
        if(!double.TryParse(a[28],NumberStyles.Float,CultureInfo.InvariantCulture,out solar) ||
           !double.TryParse(a[29],NumberStyles.Float,CultureInfo.InvariantCulture,out ir))
            throw new InvalidDataException("Null Shell · 태양흡수율과 적외선 방사율을 숫자로 입력하세요.");
        LayerSpec.CheckNullOptics(solar,ir);
        return new[]{solar,ir};
    }
    internal static LayerSpec Parse(string[] a,bool useNull)
    {
        Func<int,double> num=i=>{
            double v;
            if(!double.TryParse(a[i],NumberStyles.Float,CultureInfo.InvariantCulture,out v))
                throw new InvalidDataException(i==27?"오프셋을 입력하세요.":new[]{"상부","코어","하부"}[i/9]+" · "+names[i%9]+" 입력을 확인하세요.");
            return v;
        };
        Func<int,LayerMaterial> read=i=>new LayerMaterial{Name=a[i],Thickness=i==9?0:num(i+1),Rho=num(i+2),Cp=num(i+3),
            Kx=num(i+4),Ky=i==9?num(i+5):0,Kz=i==9?num(i+6):0,Alpha=num(i+7),Emissivity=num(i+8)};
        var s=new LayerSpec{Upper=read(0),Core=read(9),Lower=read(18),Offset=num(27)};
        if(useNull)
        {
            var pair=NullInputs(a);
            s.NullAlpha=pair[0];s.NullEmissivity=pair[1];
        }
        s.Check();return s;
    }
    async void Run(bool all)
    {
        if(busy)return;
        if(selected<0)return;
        ++request;viewTimer.Stop();
        ShowOutcome("",false);Remember(); busy=true;canvas.Enabled=false;
        int count=all?jobs.Count:1,slot=0;
        bool cancelled=false;
        footer.Begin("물성 적용 중");
        string summary="";
        var errors=new List<string>();var pending=new List<string>();var notices=new List<string>();int ok=0,verifiedShells=0,recovered=0,coated=0;
        try
        {
            foreach(int i in all?Enumerable.Range(0,jobs.Count):new[]{selected})
            {
                var run=new Flow(config,log);
                Track(run,slot++,count,jobs[i]);
                try
                {
                    outcomes.Remove(jobs[i]);
                    var spec=ReadInputs(drafts[i],run);
                    try{outputs[i]=await Task.Run(()=>run.FinishPanel(jobs[i],spec));}
                    finally{if(run.LastPanelFolder!="")outputs[i]=run.LastPanelFolder;publish(jobs[i]);}
                    if(run.UsedCoatRecovery)recovered++;
                    if(run.NullShellFaces>0)coated++;
                    summary=run.PanelSummary;
                    log(Path.GetFileName(jobs[i].Fem)+" · "+summary);
                    if(run.ShellOpticsVerified)verifiedShells++;
                    log(Path.GetFileName(jobs[i].Fem)+" · "+run.RadiationStatus);
                    if(run.CollectorWarning!="")notices.Add(Path.GetFileName(jobs[i].Fem)+" · "+run.CollectorWarning);
                    if(run.OpticalWarning!="")
                    {
                        var file=Path.GetFileName(jobs[i].Fem);
                        log(file+" · 광학 미확인 · "+run.OpticalWarning.Replace(Environment.NewLine," / "));
                        pending.Add((file.Length>54?file.Substring(0,25)+"…"+file.Substring(file.Length-25):file)+
                            Environment.NewLine+run.OpticalWarning);
                    }
                    else {
                        if(run.ShellOpticsVerified && run.CollectorWarning=="")outcomes[jobs[i]]="물성 적용 완료";
                        log("열물성 및 셸 광학값 확인 · "+jobs[i].Fem);ok++;
                    }
                }
                catch(OperationCanceledException){cancelled=true;break;}
                catch(Exception e)
                {
                    if(run.stop){cancelled=true;break;}
                    errors.Add(list.Items[i]+" · "+e.Message);log(errors.Last());
                }
                finally{running=null;}
                if(run.stop && slot<count){cancelled=true;break;}
            }
        }
        finally{busy=false;canvas.Enabled=true;ScheduleView();}
        if(cancelled)
        {
            footer.End("중지");
            Notice="중지   ·   "+(ok+pending.Count)+"개 FEM 저장   ·   실패 "+errors.Count+"개";
            return;
        }
        bool complete=errors.Count==0 && pending.Count==0 && notices.Count==0 && ok==count && verifiedShells==ok;
        Notice="열물성 확인 "+(ok+pending.Count)+"개    ·    상하 셸 광학 확인 "+verifiedShells+"개    ·    실패 "+errors.Count+"개";
        if(coated>0)Notice+="    ·    Null Shell 확인 "+coated+"개";
        if(!all && errors.Count==0)Notice=summary;
        ShowOutcome(complete?"물성 적용 완료   ·   "+ok+"개 FEM 저장 확인":
            "물성 적용 확인 필요"+(errors.Count>0?"   ·   실패 "+errors.Count+"개":""),complete);
        if(complete)Notice="물성 적용 완료 · "+ok+"개 FEM 저장 확인 · 상·하부 광학값 확인"+
            (coated>0?" · Null Shell 확인 "+coated+"개":"");
        if(recovered>0)
        {
            Notice+="   ·   호환 적용 "+recovered+"개";
            log("호환 적용 완료 "+recovered+"개 · 열물성과 상하 셸의 광학값을 저장 후 확인했습니다. 세부 기록은 panel-status.txt에 있습니다.");
        }
        if(notices.Count>0)
        {
            Notice+="   ·   컬렉터 미확인 "+notices.Count+"개";
            MessageBox.Show(this,String.Join(Environment.NewLine,notices.Take(5))+
                Environment.NewLine+"전체 결과는 [저장한 결과 폴더 열기]에서 Panel.log를 확인하세요.","Mesh Collector 확인");
        }
        if(pending.Count>0)
        {
            string gap=Environment.NewLine+Environment.NewLine;
            MessageBox.Show(this,"메시와 열물성을 저장했습니다. 아래 층의 광학값은 확인되지 않았습니다."+gap+
                String.Join(gap,pending.Take(3))+
                (pending.Count>3?gap+"외 "+(pending.Count-3)+"개 패널":"")+
                gap+"전체 기록은 [저장한 결과 폴더 열기]에서 Panel.log를 확인하세요.","광학 미확인 · "+pending.Count+"개 패널");
        }
        if(errors.Count>0) MessageBox.Show(this,String.Join(Environment.NewLine,errors.Take(10)),"물성 설정 확인");
    }
}
}

