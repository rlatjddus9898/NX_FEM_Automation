using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace PanelCore
{
partial class Home
{
    Flow afmRun;
    ComboBox afmOwner;
    DataGridView afmGrid;
    Label afmSummary,afmPath;
    WorkflowFooter afmFooter;
    Button afmGenerate,afmFolder,afmRefresh;
    bool afmLoading;
    AssemblyPlan afmPlan;
    SweepView afmView;
    ComboBox afmMode;
    bool fillingGrid;
    volatile int displayRevision;
    readonly Timer assemblyTimer=new Timer{Interval=135};

    void QueueAssemblyView()
    {
        if(fillingGrid || IsDisposed || Disposing)return;
        ++displayRevision;assemblyTimer.Stop();
        if(afmPlan==null || afmGrid.Rows.Count==0)
        {
            afmView.SingleModel("조립품",null,"이상화에서 조립품을 불러오세요.",.8);
            return;
        }
        afmView.SingleModel("조립품",null,"형상 읽는 중",.8);
        assemblyTimer.Start();
    }
    async void DrawAssembly()
    {
        assemblyTimer.Stop();
        int ticket=displayRevision;
        var plan=afmPlan;
        if(plan==null || stages.SelectedIndex!=3 || IsDisposed || afmGrid.Rows.Count==0)return;
        var part=(afmGrid.CurrentRow??afmGrid.Rows[0]).Tag as AssemblyMember;
        bool whole=afmMode.SelectedIndex==0;
        try
        {
            string title=whole?"전체 배치":"선택 부품";
            var scene=await Task.Run(()=>{
                if(whole)return AssemblyDisplay.Whole(plan,m=>AssemblyDisplay.Part(plan,m),()=>ticket!=displayRevision);
                return part==null?null:AssemblyDisplay.Part(plan,part);
            });
            if(ticket!=displayRevision || IsDisposed)return;
            if(whole && scene==null)
            {
                // No transform data in an older inventory. Never fake a
                // world placement by laying all components at the origin.
                afmMode.SelectedIndex=1;
                return;
            }
            string detail=scene==null?"현재 실행에서 읽을 수 있는 형상이나 메시가 없습니다.":
                whole?scene.Caption:scene.Caption+"   ·   "+part.Name;
            afmView.SingleModel(title,scene,detail,.83);
        }
        catch(Exception ex)
        {
            if(ticket==displayRevision && !IsDisposed)
                afmView.SingleModel("조립품",null,"표시할 수 없습니다. "+ex.Message,.8);
        }
    }

    void AssemblyTab()
    {
        var area=stages.TabPages[3];
        if(area.ClientSize.Width<600)area.Size=new Size(1110,620);
        var panel=new Panel{Dock=DockStyle.Fill,BackColor=Color.White,AutoScroll=true};
        area.Controls.Add(panel);
        afmFooter=new WorkflowFooter(area,()=>{if(afmRun!=null){afmRun.stop=true;afmFooter.Detail.Text="중지 요청 중";}});
        afmFooter.Dock=DockStyle.Bottom;
        var head=new Panel{Dock=DockStyle.Top,Height=62,BackColor=Navy};
        area.Controls.Add(head);
        L(head,"Assembly FEM",20,9,236,42,Ft(15,true),Color.White);
        L(head,"Simcenter 3D Space Systems Thermal   /   Thermal",260,10,480,40,Ft(10),Color.White);
        var body=new Panel{Size=new Size(1090,500),BackColor=Color.White};
        panel.Controls.Add(body);
        L(body,"입력 조립품",18,14,115,36,Ft(10,true),Navy);
        afmOwner=new ComboBox{Bounds=new Rectangle(136,17,580,34),Font=Ft(10),
            DropDownStyle=ComboBoxStyle.DropDownList,DropDownWidth=830};
        body.Controls.Add(afmOwner);
        afmOwner.SelectedIndexChanged+=delegate{if(!afmLoading)ShowAssembly();};
        afmRefresh=B(body,"새로 고침",735,13,122,()=>LoadAssemblies());
        afmFolder=B(body,"결과 폴더 열기",872,13,191,()=>ShowPath(afmPlan.Folder));
        afmPath=L(body,"",18,54,1040,32,Ft(9),Muted);afmPath.UseMnemonic=false;
        afmGrid=new DataGridView{Bounds=new Rectangle(18,95,1045,330),Anchor=AnchorStyles.Top|AnchorStyles.Left|AnchorStyles.Bottom,
            ReadOnly=true,RowHeadersVisible=false,AllowUserToAddRows=false,AllowUserToDeleteRows=false,
            AllowUserToResizeRows=false,BackgroundColor=Color.White,BorderStyle=BorderStyle.FixedSingle,
            SelectionMode=DataGridViewSelectionMode.FullRowSelect,MultiSelect=false,GridColor=Line,
            ColumnHeadersHeight=36,Font=Ft(9),AutoSizeRowsMode=DataGridViewAutoSizeRowsMode.AllCells};
        afmGrid.DefaultCellStyle.WrapMode=DataGridViewTriState.True;
        afmGrid.DefaultCellStyle.Padding=new Padding(5);
        foreach(string title in new[]{"원본 PRT","배치 수","기존 FEM","상태"})
        {
            int i=afmGrid.ColumnCount;
            afmGrid.Columns.Add(new DataGridViewTextBoxColumn{HeaderText=title,SortMode=DataGridViewColumnSortMode.NotSortable,
                AutoSizeMode=DataGridViewAutoSizeColumnMode.Fill,FillWeight=new[]{31,12,35,22}[i]});
        }
        body.Controls.Add(afmGrid);
        afmSummary=L(body,"",18,435,793,55,Ft(10,true),Teal);
        afmSummary.Anchor=AnchorStyles.Bottom|AnchorStyles.Left;afmSummary.UseMnemonic=false;
        afmGenerate=B(body,"Assembly FEM 생성",819,442,244,GenerateAssembly,Teal,42);
        afmGenerate.Anchor=AnchorStyles.Bottom|AnchorStyles.Left;
        afmView=new SweepView{SingleTitle="조립품"};
        afmMode=new ComboBox{DropDownStyle=ComboBoxStyle.DropDownList,Font=Ft(9,true)};
        afmMode.Items.AddRange(new object[]{"전체 배치","선택 부품"});
        afmMode.SelectedIndex=0;
        body.Controls.Add(afmMode);body.Controls.Add(afmView);
        var fit=B(body,"화면 맞춤",960,95,103,afmView.Fit,null,29);
        afmGrid.Anchor=afmSummary.Anchor=afmGenerate.Anchor=AnchorStyles.Top|AnchorStyles.Left;
        Action arrange=()=>{
            int w=Math.Max(1060,Math.Min(1760,panel.ClientSize.Width-6));
            int h=Math.Max(500,panel.ClientSize.Height-6);
            int split=(int)(w*.56);
            body.SuspendLayout();
            body.SetBounds(Math.Max(0,(panel.ClientSize.Width-w)/2),0,w,h);
            afmOwner.Width=w-510;
            afmRefresh.Left=w-355;afmFolder.Left=w-218;
            afmPath.Width=w-42;
            afmGrid.SetBounds(18,95,split-30,h-170);
            afmSummary.SetBounds(18,h-65,w-290,55);
            afmGenerate.SetBounds(w-268,h-58,244,42);
            afmMode.SetBounds(split+6,97,w-split-148,28);
            fit.Left=w-126;
            afmView.SetBounds(split+6,132,w-split-30,h-207);
            body.ResumeLayout();
        };
        panel.Resize+=delegate{arrange();};
        arrange();
        assemblyTimer.Tick+=delegate{DrawAssembly();};
        Disposed+=delegate{++displayRevision;assemblyTimer.Dispose();};
        afmMode.SelectedIndexChanged+=delegate{QueueAssemblyView();};
        afmGrid.CellClick+=(o,e)=>{if(e.RowIndex>=0 && !fillingGrid)afmMode.SelectedIndex=1;};
        afmGrid.SelectionChanged+=delegate{if(afmMode.SelectedIndex==1)QueueAssemblyView();};
        area.VisibleChanged+=delegate{
            if(IsDisposed || Disposing)return;
            if(area.Visible)QueueAssemblyView();
            else{++displayRevision;assemblyTimer.Stop();}
        };
    }
    void LoadAssemblies()
    {
        var prior=afmOwner.SelectedItem as AssemblyPlan;
        afmLoading=true;
        afmOwner.Items.Clear();
        try
        {
            foreach(var job in data.Jobs.Where(j=>!j.Direct).OrderByDescending(j=>j==currentJob))
            {
                var group=AssemblyPlan.Read(job,job.TreeLedger);
                if(group==null)continue;
                int i=afmOwner.Items.Add(group);
                if(prior!=null && prior.Owner==job && stages.SelectedIndex==3)afmOwner.SelectedIndex=i;
            }
            if(afmOwner.SelectedIndex<0 && afmOwner.Items.Count>0)afmOwner.SelectedIndex=0;
        }
        finally{afmLoading=false;}
        ShowAssembly();
    }
    void AfmButtons()
    {
        bool ready=afmRun==null;
        afmOwner.Enabled=afmRefresh.Enabled=ready;
        afmGenerate.Enabled=ready && afmPlan!=null && afmPlan.Mapped.Any();
        afmFolder.Enabled=afmPlan!=null && Directory.Exists(afmPlan.Folder);
    }
    void ShowAssembly()
    {
        fillingGrid=true;
        afmPlan=afmOwner.SelectedItem as AssemblyPlan;
        afmGrid.Rows.Clear();
        afmFooter.End("준비");afmFooter.Detail.Text="";
        afmSummary.ForeColor=Teal;
        afmPath.Text="";
        try
        {
            if(afmPlan==null){afmSummary.Text="이상화 탭에서 하위 부품이 있는 조립품 PRT를 불러오세요.";return;}
            afmPlan.Match();
            afmPath.Text="저장 위치    "+afmPlan.Output;
            foreach(var m in afmPlan.Members.OrderByDescending(x=>x.Fem!=""))
            {
                int i=afmGrid.Rows.Add(m.Name,m.Count,Path.GetFileName(m.Fem),m.State);
                var row=afmGrid.Rows[i];
                row.Tag=m;
                row.Cells[0].ToolTipText=m.Source;
                row.Cells[2].ToolTipText=m.Fem;
                row.DefaultCellStyle.ForeColor=m.Fem==""?Muted:Ink;
            }
            int n=afmPlan.Mapped.Count();
            afmSummary.Text="연결할 FEM "+n+"개    ·    배치 "+afmPlan.Mapped.Sum(x=>x.Count)+"개    ·    미매핑 PRT "+
                (afmPlan.Members.Count-n)+"개    ·    누락 참조 "+afmPlan.Missing.Count+"개";
        }
        catch(Exception ex){afmPlan=null;afmSummary.Text=ex.Message;afmSummary.ForeColor=Color.Firebrick;}
        finally
        {
            afmMode.Enabled=afmPlan!=null && afmGrid.Rows.Count>0;
            afmMode.SelectedIndex=afmPlan!=null && afmPlan.Members.Any(x=>x.Poses.Count>0)?0:1;
            fillingGrid=false;AfmButtons();QueueAssemblyView();
        }
    }
    async void GenerateAssembly()
    {
        if(afmRun!=null || afmPlan==null)return;
        if(!File.Exists(Flow.FindNx("run_journal.exe",s.Runner)))Runner();
        if(!File.Exists(Flow.FindNx("run_journal.exe",s.Runner)))return;
        var run=afmRun=new Flow(s,Log);
        var plan=afmPlan;
        AfmButtons();
        afmFooter.Begin("AFM 생성 중");
        afmSummary.ForeColor=Teal;afmSummary.Text="기존 FEM 연결 준비 중";
        run.AssemblyProgress=(pc,stage)=>BeginInvoke((Action)(()=>{
            if(afmRun!=run)return;
            afmFooter.Advance(0,1,pc);afmFooter.Detail.Text=stage;
        }));
        try
        {
            string detail=await Task.Run(()=>run.CreateAssembly(plan));
            foreach(DataGridViewRow row in afmGrid.Rows)
                if(((AssemblyMember)row.Tag).Fem!="")row.Cells[3].Value="매핑 확인 완료";
            afmSummary.Text="Assembly FEM 생성 완료    ·    "+plan.Mapped.Count()+"개 FEM    ·    "+plan.Mapped.Sum(m=>m.Count)+"개 배치 확인";
            afmFooter.Detail.Text=detail;afmFooter.End("완료",true);
        }
        catch(OperationCanceledException){afmFooter.End("중지");afmSummary.Text="생성을 중지했습니다.";afmFooter.Detail.Text="";}
        catch(Exception ex)
        {
            afmSummary.ForeColor=Color.Firebrick;afmSummary.Text=ex.Message;
            afmFooter.Detail.Text="Assembly FEM을 저장하지 못했습니다.";afmFooter.End("확인 필요",false,true);
            Log(ex.Message);MessageBox.Show(this,ex.Message,"Assembly FEM 확인");
        }
        finally{afmRun=null;AfmButtons();}
    }
}
}
