using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Drawing;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace PanelCore
{
internal sealed class SweepWindow : Form
{
    readonly DataStore db;
    readonly List<Job> owners;
    readonly Action<string> log, openFem, showPath;
    readonly Action chooseRunner;
    readonly ListView list=new ListView();
    readonly SweepView view=new SweepView();
    readonly CheckBox automatic=new CheckBox();
    // Enter commits an in-place edit and lets the existing ValueChanged
    // handler update the estimate. Only the generate button writes a FEM.
    sealed class MeshSizeInput : NumericUpDown
    {
        protected override bool ProcessCmdKey(ref Message message, Keys keyData)
        {
            if(keyData!=Keys.Enter) return base.ProcessCmdKey(ref message,keyData);
            ValidateEditText();
            return true;
        }
    }
    readonly MeshSizeInput size=new MeshSizeInput();
    readonly ToolTip tips=new ToolTip { AutoPopDelay=13000, InitialDelay=400, ReshowDelay=100 };
    readonly Timer timer=new Timer { Interval=330 };
    readonly Label headline,caption,status,counts,location;
    readonly Button layers,add,all,generate,open,folder;
    readonly WorkflowFooter footer;
    readonly Label elements;
    const AnchorStyles Sides=AnchorStyles.Left|AnchorStyles.Top|AnchorStyles.Right;
    const AnchorStyles FillAll=Sides|AnchorStyles.Bottom;
    const AnchorStyles RightTop=AnchorStyles.Right|AnchorStyles.Top;
    bool loading,closed,drawing,pending,selecting;
    int revision;
    Flow running;
    Design design;
    SweepItem current;
    string preferred;
    Settings Config { get { return db.Config; } }
    IEnumerable<ListViewItem> Rows { get { return list.Items.Cast<ListViewItem>(); } }
    bool ReadyItem { get { return SweepCatalog.IsReady(current); } }
    internal bool Working { get { return running!=null || loading; } }

    internal SweepWindow(DataStore store,List<Job> jobs,string initial,Action<string> write,
                         Action findNx,Action<string> openFile,Action<string> reveal,Action back,Action next)
    {
        db=store; owners=jobs; preferred=initial; log=write; chooseRunner=findNx; openFem=openFile; showPath=reveal;
        Text="Panel 0.99.4    |    FEM 생성";
        Font=Home.Ft(9); ForeColor=Home.Ink; BackColor=Home.Paper;
        AutoScaleMode=AutoScaleMode.None;
        StartPosition=FormStartPosition.CenterParent;
        ShowInTaskbar=false;
        MinimumSize=new Size(1080,648);
        var area=Screen.FromPoint(Cursor.Position).WorkingArea;
        ClientSize=new Size(Math.Max(1060,Math.Min(1490,area.Width-65)),Math.Max(608,Math.Min(870,area.Height-96)));
        int w=ClientSize.Width,h=ClientSize.Height;
        var header=Box(0,0,w,64,Sides,Home.Navy);
        Home.L(header,"FEM 생성",20,8,155,45,Home.Ft(16,true),Color.White);
        Home.L(header,"Space Systems Thermal    /    3D Swept + 2D QUAD4",176,8,w-505,45,Home.Ft(10,true),
            Color.FromArgb(171,222,229)).Anchor=Sides;
        layers=Home.B(header,"물성 설정  →",w-305,15,135,next,Home.Teal);
        layers.Anchor=RightTop;
        Home.B(header,"이상화로 돌아가기",w-155,15,139,back,Color.FromArgb(48,74,104)).Anchor=RightTop;

        var rail=Box(12,76,320,h-135,AnchorStyles.Left|AnchorStyles.Top|AnchorStyles.Bottom,Color.White);
        int rh=rail.Height;
        headline=Home.L(rail,"I_PRT",14,9,167,32,Home.Ft(11,true),Home.Ink);
        add=Home.B(rail,"파일 추가",222,10,84,AddFiles,null,30);
        all=Home.B(rail,"전체 선택",14,49,88,AllRows,null,29);
        counts=Home.L(rail,"",111,49,196,29,Home.Ft(9),Home.Muted);
        list.Bounds=new Rectangle(11,86,298,rh-183);
        list.Anchor=FillAll;
        list.View=View.Details;
        list.HeaderStyle=ColumnHeaderStyle.Nonclickable;
        list.MultiSelect=false;
        list.FullRowSelect=true;
        list.CheckBoxes=true;
        list.HideSelection=false;
        list.ShowItemToolTips=true;
        list.BorderStyle=BorderStyle.FixedSingle;
        list.Columns.Add("파일명",205); list.Columns.Add("상태",70);
        list.Font=Home.Ft(9.5f);
        list.SmallImageList=new ImageList { ImageSize=new Size(1,28) };
        rail.Controls.Add(list);
        location=Home.L(rail,"",14,rh-89,290,38,Home.Ft(8.5f),Home.Muted);
        location.Anchor=AnchorStyles.Left|AnchorStyles.Bottom;
        location.UseMnemonic=false;
        folder=Home.B(rail,"결과 폴더",14,rh-41,138,()=>showPath(Path.GetDirectoryName(ResultPaths.Model(current.Ideal))),null,31);
        open=Home.B(rail,"FEM 열기",163,rh-41,143,()=>openFem(current.Target.Fem),null,31);
        folder.Anchor=open.Anchor=location.Anchor;

        int left=344,rw=w-left-12;
        var toolbar=Box(left,76,rw,100,Sides,Color.White);
        caption=Home.L(toolbar,"I_PRT를 선택하세요",16,3,rw-126,38,Home.Ft(11,true),Home.Ink);
        caption.Anchor=Sides;
        caption.UseMnemonic=false;
        Home.B(toolbar,"화면 맞춤",rw-102,8,88,view.Fit,null,29).Anchor=RightTop;
        automatic.Text="최대 크기 자동 탐색";
        automatic.Font=Home.Ft(9,true);
        automatic.Bounds=new Rectangle(15,51,169,34);
        automatic.Checked=Config.LargestMesh;
        toolbar.Controls.Add(automatic);
        var sizeTitle=Home.L(toolbar,"크기",187,51,39,34,Home.Ft(9,true),Home.Ink);
        size.DecimalPlaces=3; size.Minimum=.001M; size.Maximum=1000000; size.Increment=1;
        size.Value=(decimal)Math.Max(.001,Math.Min(1000000,Config.Size));
        size.Bounds=new Rectangle(229,54,113,32); size.Font=Home.Ft(10);
        toolbar.Controls.Add(size);
        var unitLabel=Home.L(toolbar,"mm",350,51,31,34,Home.Ft(9),Home.Muted);
        var editLabel=Home.L(toolbar,"크기 입력 후 Enter",387,51,145,34,Home.Ft(9),Home.Muted);
        var autoLabel=Home.L(toolbar,"1 mm 단위로 탐색",191,51,323,34,Home.Ft(9,true),Home.Teal);
        Action sizeMode=()=>{
            autoLabel.Visible=automatic.Checked;
            sizeTitle.Visible=size.Visible=unitLabel.Visible=editLabel.Visible=!automatic.Checked;
        };
        sizeMode();
        generate=Home.B(toolbar,"FEM 생성",rw-158,48,144,RunSweep,Home.Teal,38);
        generate.Anchor=RightTop;
        generate.Font=Home.Ft(10,true);
        tips.SetToolTip(generate,"체크한 부품을 생성합니다. 체크가 없으면 현재 선택한 부품만 생성합니다.");
        tips.SetToolTip(automatic,"1 mm 단위로 전체 Solid 메시를 검사합니다. 직접 입력은 소수점 셋째 자리까지 가능합니다.");
        view.Bounds=new Rectangle(left,187,rw,h-286); view.Anchor=FillAll; Controls.Add(view);
        var total=Box(left,h-99,rw,40,AnchorStyles.Bottom|AnchorStyles.Left|AnchorStyles.Right,Color.White);
        elements=Home.L(total,"",16,0,rw-32,40,Home.Ft(10,true),Home.Teal);
        elements.Anchor=Sides;
        elements.UseMnemonic=false;
        elements.TextAlign=ContentAlignment.MiddleRight;
        elements.Text="3D HEXA8 요소 수   —";
        footer=new WorkflowFooter(this,Stop);
        status=footer.Detail;
        list.ItemCheck+=(o,e)=>{
            if (((SweepItem)list.Items[e.Index].Tag).Blocked!="") e.NewValue=CheckState.Unchecked;
            if (!selecting && IsHandleCreated) BeginInvoke((Action)ControlsState);
        };
        list.SelectedIndexChanged+=(o,e)=>{
            if (selecting || list.SelectedItems.Count!=1 || !IsHandleCreated) return;
            // Let the native checkbox finish toggling before locking the list for I/O.
            BeginInvoke((Action)(()=>{
                if (closed || selecting || list.SelectedItems.Count!=1) return;
                var selected=(SweepItem)list.SelectedItems[0].Tag;
                if (selected!=current) SelectRow(selected);
            }));
        };
        automatic.CheckedChanged+=(o,e)=>{sizeMode();Changed();};
        size.ValueChanged+=(o,e)=>Changed();
        timer.Tick+=(o,e)=>{timer.Stop(); Estimate();};
        Shown+=(o,e)=>RefreshFiles();
        FormClosing+=(o,e)=>{
            if (Working) { e.Cancel=true; Stop(); return; }
            closed=true;
            ++revision;
            timer.Stop();
        };
        FormClosed+=(o,e)=>{timer.Dispose(); tips.Dispose(); list.SmallImageList.Dispose();};
        ControlsState();
    }
    Panel Box(int x,int y,int w,int h,AnchorStyles anchors,Color fill)
    {
        var box=new Panel{Bounds=new Rectangle(x,y,w,h),Anchor=anchors,BackColor=fill};
        Controls.Add(box);
        return box;
    }
    void Say(string message,bool error=false)
    {
        if (closed) return;
        status.ForeColor=error ? Color.Firebrick : Home.Muted;
        status.Text=message.Replace("\r"," ").Replace("\n"," ");
        tips.SetToolTip(status,message);
    }
    void Stop()
    {
        if (running!=null) { running.stop=true; footer.Command.Enabled=false; footer.State.Text="중지 요청"; Say("현재 NX 작업 중지 요청 · 검증되지 않은 파일은 등록하지 않습니다."); }
        else if (loading) Say("파일 검사 후 창을 닫을 수 있습니다.");
    }
    IEnumerable<Job> LayerJobs()
    {
        return Rows.Select(r=>(SweepItem)r.Tag).Where(x=>x.Blocked=="" && x.Target!=null &&
            x.Target.HasQuickMesh && x.Target.QuickGeometry.Contains("NativeSweep=True") &&
            !File.Exists(x.Ideal+".panel-nonpanel")).Select(x=>x.Target)
            .GroupBy(j=>j.Fem,StringComparer.OrdinalIgnoreCase).Select(g=>g.First());
    }
    internal Job FocusJob {get{return current==null?null:current.Target;}}
    internal List<Job> LayerItems()
    {
        if(list.Items.Count>0)return LayerJobs().ToList();
        return SweepCatalog.Collect(owners).Where(x=>x.Blocked=="" && x.Target!=null && x.Target.HasQuickMesh &&
            x.Target.QuickGeometry.Contains("NativeSweep=True") && !File.Exists(x.Ideal+".panel-nonpanel"))
            .Select(x=>x.Target).GroupBy(x=>x.Fem,StringComparer.OrdinalIgnoreCase).Select(x=>x.First()).ToList();
    }
    internal void Published(Job j)
    {
        foreach(var item in Rows.Select(r=>(SweepItem)r.Tag).Where(a=>a.Target==j)) SweepCatalog.Sync(item);
    }
    void ControlsState()
    {
        if (closed) return;
        bool idle=!Working;
        int selected=list.CheckedItems.Count, available=Rows.Count(x=>((SweepItem)x.Tag).Blocked=="");
        counts.Text=String.Format("생성 가능 {0}   ·   체크 {1}",available,selected);
        all.Text=selected>0 && available==selected ? "선택 해제" : "전체 선택";
        add.Enabled=list.Enabled=automatic.Enabled=idle;
        size.Enabled=idle && !automatic.Checked;
        all.Enabled=idle && available>0;
        generate.Enabled=idle && (selected==0 ? ReadyItem :
            list.CheckedItems.Cast<ListViewItem>().Any(row=>SweepCatalog.IsReady((SweepItem)row.Tag)));
        generate.Text=selected>0 ? "FEM 생성 ("+selected+")" : "FEM 생성";
        folder.Enabled=idle && current!=null && Directory.Exists(Path.GetDirectoryName(ResultPaths.Model(current.Ideal)));
        layers.Enabled=idle && LayerJobs().Any();
        open.Enabled=idle && ReadyItem && current.Target.HasQuickMesh;
    }
    void AllRows()
    {
        bool set=list.CheckedItems.Count<Rows.Count(x=>((SweepItem)x.Tag).Blocked=="");
        selecting=true;
        foreach (var row in Rows) row.Checked=set && ((SweepItem)row.Tag).Blocked=="";
        selecting=false; ControlsState();
    }
    void AddFiles()
    {
        using(var dlg=new OpenFileDialog{Title="이상화된 I_PRT 추가",Multiselect=true,Filter="I_PRT|*_i.prt|이상화 파트|*.prt"})
        {
            if(dlg.ShowDialog(this)!=DialogResult.OK) return;
            RefreshFiles(dlg.FileNames);
        }
    }
    static string Outcome(SweepItem item)
    {
        return item.Blocked!="" ? "제외" : item.Target.HasQuickMesh ? "저장됨" : "대기";
    }
    async void RefreshFiles(string[] paths=null)
    {
        if (Working) return;
        loading=selecting=true; ++revision; timer.Stop();
        ControlsState();
        var checkedFiles=new HashSet<string>(list.CheckedItems.Cast<ListViewItem>().Select(x=>((SweepItem)x.Tag).Ideal),StringComparer.OrdinalIgnoreCase);
        footer.Begin("목록 확인",false);
        elements.Text="3D HEXA8 요소 수   —";
        Say("I_PRT와 저장된 결과를 확인하는 중");
        try
        {
            var items=await Task.Run(()=>{
                if (paths!=null)
                    foreach (string path in paths)
                    {
                        if (owners.Any(j=>String.Equals(j.Source,path,StringComparison.OrdinalIgnoreCase))) continue;
                        owners.Add(Job.New(path,true));
                    }
                return SweepCatalog.Collect(owners);
            });
            if(paths!=null) preferred=paths[0];
            list.BeginUpdate();
            list.Items.Clear();
            ListViewItem chosen=null;
            int nameWidth=201;
            foreach(var item in items)
            {
                var name=Path.GetFileName(ResultPaths.Model(item.Ideal));
                var row=new ListViewItem(name){Tag=item,ToolTipText=ResultPaths.Model(item.Ideal)+(item.Blocked=="" ? "" : "\r\n"+item.Blocked)};
                row.SubItems.Add(Outcome(item));
                if(item.Blocked!="") row.ForeColor=Home.Muted;
                list.Items.Add(row);
                if (checkedFiles.Contains(item.Ideal) && item.Blocked=="") row.Checked=true;
                nameWidth=Math.Max(nameWidth,TextRenderer.MeasureText(name,list.Font).Width+48);
                if (item.Blocked=="" && (chosen==null || String.Equals(item.Ideal,preferred,StringComparison.OrdinalIgnoreCase)))
                    chosen=row;
            }
            list.Columns[0].Width=nameWidth;
            list.EndUpdate();
            headline.Text="I_PRT   "+items.Count;
            if (chosen==null && list.Items.Count!=0) chosen=list.Items[0];
            if(chosen!=null) { chosen.Selected=true; chosen.Focused=true; chosen.EnsureVisible(); }
            else { current=null; view.Clear("I_PRT 파일을 추가하세요."); Say("이상화된 부품을 선택하거나 [파일 추가]로 I_PRT를 불러오세요."); }
            selecting=loading=false;
            footer.End("준비");
            if (chosen!=null) SelectRow((SweepItem)chosen.Tag);
        }
        catch(Exception ex) { footer.End("확인 필요",false,true); Say(ex.Message,true); }
        finally { loading=selecting=false; ControlsState(); }
    }
    static SweepSurface Review(SweepItem part)
    {
        if (!File.Exists(part.Comparison)) return null;
        var index=new Index37(part.Comparison);
        index.Refresh();
        if(index.Preview) return null;
        var row=index.Parts.FirstOrDefault(x=>String.Equals(x.Source,part.Source,StringComparison.OrdinalIgnoreCase));
        if (row==null) return null;
        var scene=new Scene37(row,false,null,false);
        return scene.After==null ? null : SweepSurface.FromReview(scene.After);
    }
    async void SelectRow(SweepItem part)
    {
        if (Working || closed) return;
        ++revision;
        pending=false;
        timer.Stop();
        current=part; design=null;
        footer.End("준비");
        elements.Text="3D HEXA8 요소 수   —";
        caption.Text=Path.GetFileName(ResultPaths.Model(part.Ideal));
        tips.SetToolTip(caption,ResultPaths.Model(part.Ideal));
        location.Text=Path.GetDirectoryName(ResultPaths.Model(part.Ideal));
        tips.SetToolTip(location,ResultPaths.Model(part.Ideal));
        view.Clear("이상화 형상 읽는 중");
        ControlsState();
        if (!ReadyItem)
        {
            string reason=String.IsNullOrEmpty(part.Blocked)?"I_PRT 파일을 확인하세요.":part.Blocked;
            footer.End("확인 필요",false,true);
            view.Clear(reason); Say(reason,true);
            return;
        }
        var flow=running=new Flow(Config,log);
        ControlsState();
        footer.Begin("형상 확인");
        Say("이상화 형상과 저장된 메시를 확인하는 중");
        bool estimate=false;
        try
        {
            SweepResult saved=null;
            SweepSurface shape=null;
            Design boundary=null;
            await Task.Run(()=>{
                bool known=Flow.IsVerifiedPanel(part.Ideal);
                if (!known) try { shape=Review(part); } catch (Exception ex) { log(ex.Message); }
                if (known || (shape==null && File.Exists(Flow.FindNx("run_journal.exe",flow.s.Runner))))
                    try
                    {
                        boundary=flow.ReadSweepDesign(part.Target);
                        shape=SweepSurface.FromDesign(boundary);
                    }
                    catch (OperationCanceledException) { throw; }
                    catch (Exception ex) { log("형상 표시 · "+ex.Message); }
                if(shape==null && known) try { shape=Review(part); } catch (Exception ex) { log(ex.Message); }
                if (part.Target.HasQuickMesh && File.Exists(Path.Combine(part.Target.Folder,"sweep-result.txt")))
                    try
                    {
                        part.Target.CheckMesh();
                        saved=SweepResult.Read(part.Target.Folder);
                    }
                    catch (Exception ex) { log("기존 FEM 표시 · "+ex.Message); }
            });
            flow.Cancelled();
            design=boundary;
            footer.End("준비");
            if (shape!=null) view.SetGeometry(shape);
            else view.Clear("이상화 형상을 표시할 수 없습니다.");
            if (saved!=null)
            {
                footer.End("저장됨",true);
                elements.Text=ElementCount(saved.Size,false,saved.Hexes,true);
                view.SetElements(saved.Surface,"저장된 NX 메시   ·   "+saved.Hexes.ToString("N0")+" HEXA8");
                Say("저장됨   ·   "+saved.Summary);
            }
            else if (design!=null) estimate=true;
            else Say("[FEM 생성]을 누르면 저장된 메시를 표시합니다.");
        }
        catch (Exception ex)
        {
            footer.End(flow.stop?"중지":"확인 필요",false,!flow.stop);
            Say(ex.Message,!flow.stop); view.Clear(ex.Message);
        }
        finally
        {
            running=null;
            ControlsState();
            if (estimate) Changed();
        }
    }
    internal static string ElementCount(double mm,bool auto,int count,bool saved)
    {
        return (auto?"자동 크기":mm.ToString("0.######")+" mm")+"    ·    3D HEXA8    ·    "+
               (saved?"실제 요소 수  ":"예상 요소 수  ")+count.ToString("N0")+"개";
    }
    void Changed()
    {
        if (closed || Working) return;
        footer.End("준비");
        elements.Text="3D HEXA8 요소 수   —";
        ++revision; timer.Stop(); pending=false;
        ControlsState();
        if (!ReadyItem) return;
        if(design==null)
        {
            view.ClearMesh("FEM 생성 후 메시가 표시됩니다.");
            Say("선택한 크기는 FEM 생성 시 적용됩니다.");
            return;
        }
        elements.Text="3D HEXA8 예상 요소 수 계산 중";
        view.ClearMesh("메시 계산 중");
        Say("분할 경계에서 예상 메시 계산 중");
        timer.Start();
    }
    async void Estimate()
    {
        if (Working || closed || !ReadyItem || design==null) return;
        if (drawing) { pending=true; return; }
        int token=revision;
        var part=design;
        var options=Config.ForMesh();
        bool auto=automatic.Checked;
        double requested=(double)size.Value;
        drawing=true;
        try
        {
            var result=await Task.Run(()=>SweepEstimate.Make(part,options,auto,requested));
            if (closed || token!=revision || Working) return;
            elements.Text=ElementCount(requested,auto,result.HexCount,false);
            view.SetElements(result,"예상 메시   ·   "+result.HexCount.ToString("N0")+" HEXA8");
            Say((auto ? "자동 크기 예상" : requested.ToString("0.###")+" mm 예상")+
                "   ·   [FEM 생성]을 누르면 저장됩니다.");
        }
        catch(Exception ex)
        {
            if(closed || token!=revision || Working) return;
            view.ClearMesh("FEM 생성 후 메시가 표시됩니다.");
            elements.Text="3D HEXA8 예상 요소 수 계산 불가";
            Say("예상 메시 계산 불가 · "+ex.Message,true);
        }
        finally
        {
            drawing=false;
            if(pending && !closed && !Working) { pending=false; timer.Start(); }
        }
    }
    async void RunSweep()
    {
        if (Working || closed) return;
        var targets=list.CheckedItems.Cast<ListViewItem>().Select(x=>(SweepItem)x.Tag)
            .Where(SweepCatalog.IsReady).ToList();
        if (list.CheckedItems.Count!=targets.Count)
        {
            ControlsState();
            Say("체크한 I_PRT 중 생성할 수 없는 파일이 있습니다. 선택을 확인하세요.",true);
            return;
        }
        if (targets.Count==0)
        {
            if (!ReadyItem) return;
            targets=new List<SweepItem>{current};
        }
        try
        {
            if (!File.Exists(Flow.FindNx("run_journal.exe",Config.Runner))) chooseRunner();
            if (!File.Exists(Flow.FindNx("run_journal.exe",Config.Runner))) { Say("NX 경로를 지정하세요.",true); return; }
        }
        catch(Exception ex) { Say(ex.Message,true); return; }
        ++revision; timer.Stop(); pending=false;
        bool auto=automatic.Checked;
        double requested=(double)size.Value;
        var flow=running=new Flow(Config,log);
        footer.Begin("FEM 생성 중");
        ControlsState();
        int done=0;
        string detail="";
        var failed=new List<string>();
        bool cancelled=false;
        ListViewItem firstSaved=null;
        try
        {
            Config.LargestMesh=auto;
            if(!auto) Config.Size=requested;
            db.Save();
            foreach (var part in targets)
            {
                if (flow.stop) { cancelled=true; break; }
                string name=Path.GetFileName(ResultPaths.Model(part.Ideal));
                var row=Rows.First(x=>x.Tag==part);
                int slot=done+failed.Count;
                string prefix=(slot+1)+"/"+targets.Count+"  "+name+"   ·   ";
                footer.Advance(slot,targets.Count,0);
                footer.State.Text="FEM 생성 중";
                Say(prefix+"3D Swept Mesh 생성 중");
                flow.FemProgress=(percent,stage)=>{
                    if (closed || !IsHandleCreated) return;
                    BeginInvoke((Action)(()=>{
                        if (running!=flow || slot!=done+failed.Count || flow.stop) return;
                        footer.Advance(slot,targets.Count,percent*70/100);
                        Say(prefix+stage);
                    }));
                };
                row.SubItems[1].Text="생성 중";
                bool coreSaved=false;
                string panelResult="";
                if (part==current)
                {
                    elements.Text="3D HEXA8 요소 수 확인 중";
                    view.ClearMesh("NX 3D Swept Mesh 생성 중");
                }
                try
                {
                    var result=await Task.Run(()=>flow.NativeSweep(part.Target,auto,requested,false));
                    SweepCatalog.Sync(part);
                    if(!db.Jobs.Contains(part.Owner)) db.Jobs.Add(part.Owner);
                    db.Save();
                    if(part==current)elements.Text=ElementCount(result.Size,false,result.Hexes,true);
                    if(!File.Exists(part.Ideal+".panel-nonpanel"))
                    {
                        coreSaved=true;
                        row.SubItems[1].Text="2D 생성 중";
                        footer.State.Text="표피 생성 중";
                        footer.Advance(slot,targets.Count,70);
                        Say(prefix+"상하 2D 표피 생성 중");
                        flow.LayerProgress=message=>{
                            int pc=70+flow.LayerPercent*30/100;
                            if(closed || !IsHandleCreated)return;
                            BeginInvoke((Action)(()=>{
                                if(running!=flow || slot!=done+failed.Count || flow.stop)return;
                                footer.Advance(slot,targets.Count,pc);
                                Say(prefix+message);
                            }));
                        };
                        try
                        {
                            await Task.Run(()=>flow.PrepareSheets(part.Target,LayerSpec.Defaults().Offset));
                            panelResult="상하 QUAD4 저장 · 물성 설정에서 적용 가능";
                            log(prefix+panelResult);
                        }
                        finally
                        {
                            // Preserve a successfully saved mesh even when a later layer fails.
                            SweepCatalog.Sync(part);
                            db.Save();
                        }
                    }
                    if (firstSaved==null) firstSaved=row;
                    row.SubItems[1].Text=Outcome(part);
                    if(part==current)
                        view.SetElements(result.Surface,"저장된 NX 메시"+
                            "   ·   "+result.Hexes.ToString("N0")+" HEXA8");
                    ++done;
                    detail=(panelResult==""?"":panelResult+" · ")+result.Summary;
                    if(panelResult!="")row.ToolTipText=ResultPaths.Model(part.Ideal)+Environment.NewLine+panelResult;
                    log(prefix+detail+" · "+result.FileName);
                }
                catch(OperationCanceledException)
                {
                    if(part==current && !coreSaved)elements.Text="3D HEXA8 요소 수   —";
                    cancelled=true; row.SubItems[1].Text=Outcome(part);
                    if(part==current) view.ClearMesh("사용자 중지");
                    break;
                }
                catch(Exception ex)
                {
                    if(part==current && !coreSaved)elements.Text="3D HEXA8 요소 수   —";
                    row.SubItems[1].Text=coreSaved?"후속 확인":"실패";
                    string reason=name+(coreSaved?" · FEM 유지 · 물성 설정에서 다시 적용 가능 · ":" · ")+ex.Message;
                    row.ToolTipText=ResultPaths.Model(part.Ideal)+"\r\n"+reason;
                    failed.Add(reason); log(reason);
                    if(part==current) view.ClearMesh(coreSaved?"FEM 저장됨 · 후속 작업 확인":"메시 생성 실패 · 실행 기록 확인");
                }
            }
            bool success=!cancelled && failed.Count==0 && done==targets.Count;
            footer.End(success?"완료":cancelled?"중지":"확인 필요",success,failed.Count>0);
            if (cancelled) Say("중지 · "+done+"개 완료");
            else if (failed.Count!=0)
            {
                Say("완료 "+done+"개 · 실패 "+failed.Count+"개 · "+failed[0],true);
                MessageBox.Show(this,String.Join("\r\n\r\n",failed.Take(4)),"NX 메시 생성 확인",
                    MessageBoxButtons.OK,MessageBoxIcon.Warning);
            }
            else if(targets.Count==1)
                Say("FEM 저장 완료   ·   "+detail);
            else Say("FEM "+done+"개 저장 완료 · 각 I_PRT 폴더에서 확인하세요.");
        }
        catch(Exception ex) { footer.End("실패",false,true); Say(ex.Message,true); log(ex.ToString()); }
        finally
        {
            running=null;
            ControlsState();
            if (!cancelled && failed.Count==0 && firstSaved!=null && !targets.Contains(current))
            {
                firstSaved.Selected=true;
                firstSaved.Focused=true;
                firstSaved.EnsureVisible();
            }
        }
    }
}

internal static class SweepEstimate
{
    // Deliberately distinct from the native sweep command. No NX output
    // file or Job is touched by this inexpensive view of the panel boundary.
    internal static SweepSurface Make(Design d,Settings input,bool automatic,double size)
    {
        var options=input.ForMesh();
        options.Up=options.Down=options.Glue=options.Core=0;
        options.Perfect=true;
        options.Sites="";
        options.Surface=Reference.Inner;
        options.LargestMesh=automatic;
        if (!automatic)
        {
            if (!(size>=.001) || d.Area/(size*size)>240000)
                throw new InvalidDataException("화면용 요소 수가 많습니다.");
            options.Size=options.Local=options.Mount=size;
            options.MinSize=Math.Min(options.MinSize,size);
        }
        var net=automatic ? Net.BuildLargest(d,options,delegate {},true) : Net.Build(d,options,delegate {},true);
        return SweepSurface.FromNet(net);
    }
}
}
