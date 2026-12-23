using System;
using System.Linq;
using System.Drawing;
using System.Windows.Forms;
using System.Collections.Generic;
namespace PanelCore
{
partial class Home
{
    TabControl stages;
    SweepWindow sweep;
    LayerWindow sheets;
    int lastStage;
    string ownersKey="";
    readonly Dictionary<string,string[]> propertyDrafts=new Dictionary<string,string[]>(StringComparer.OrdinalIgnoreCase);
    bool NeedsWait {get{return busy || afmRun!=null || sweep!=null && sweep.Working || sheets!=null && sheets.Working;}}
    void StartTabs()
    {
        stages=new TabControl{Dock=DockStyle.Fill,Font=Ft(10,true),ItemSize=new Size(180,34),SizeMode=TabSizeMode.Fixed};
        foreach(string title in new[]{"이상화","FEM 설정","물성 설정","Assembly FEM"})
            stages.TabPages.Add(new TabPage(title){BackColor=Paper,Padding=Padding.Empty,Font=Ft(9)});
        Controls.Add(stages);
        AssemblyTab();
        stages.TabPages[0].Controls.Add(workspace);
        stages.TabPages[0].Controls.Add(desk);
        desk.BringToFront();
        stages.Selecting+=(sender,e)=>{
            if(NeedsWait) {e.Cancel=true;return;}
            if(e.TabPageIndex==0)return;
            try
            {
                if(e.TabPageIndex==3){LoadAssemblies();return;}
                if(sweep==null || lastStage==0 || lastStage==3)EnsureSweep();
                if(e.TabPageIndex==2)
                {
                    var items=sweep.LayerItems();
                    if(sheets==null || !sheets.SameJobs(items))
                    {
                        if(sheets!=null){sheets.Keep(propertyDrafts);sheets.Dispose();}
                        sheets=new LayerWindow(items,sweep.FocusJob,ShowPath,Log,data.Config,()=>stages.SelectedIndex=1,
                            j=>{sweep.Published(j);data.Save();DrawList();DeskState();},()=>stages.SelectedIndex=3);
                        sheets.Restore(propertyDrafts);
                        Embed(sheets,2);
                    }
                    else sheets.SelectFocus(sweep.FocusJob);
                }
            }
            catch(Exception ex){e.Cancel=true;MessageBox.Show(this,ex.Message,"패널 확인");}
        };
        stages.SelectedIndexChanged+=delegate{
            lastStage=stages.SelectedIndex;
            AllowDrop=lastStage==0;
            if(AllowDrop){poll.Start();DrawList();DeskState();}
            else poll.Stop();
        };
        FormClosing+=(o,e)=>{if(NeedsWait)e.Cancel=true;};
    }
    void Embed(Form child,int index)
    {
        child.TopLevel=false;child.FormBorderStyle=FormBorderStyle.None;
        child.MinimumSize=Size.Empty;child.Dock=DockStyle.Fill;child.ShowInTaskbar=false;
        stages.TabPages[index].Controls.Add(child);child.Show();
    }
    void EnsureSweep()
    {
        var items=data.Jobs.OrderByDescending(j=>j==currentJob).ToList();
        string key=String.Join("|",items.Select(j=>j.Id+j.Hash+j.Ideal+j.Comparison+j.AssemblyOutput+j.HiddenParts+
            String.Join(",",j.GeneratedPanels.Select(c=>c.Ideal+c.Hash))+String.Join(",",j.RestoredSources)));
        if(sweep!=null && key==ownersKey)return;
        if(sweep!=null)sweep.Close();
        var focus=CurrentFemJob();
        sweep=new SweepWindow(data,items,focus==null?"":focus.Ideal,Log,Runner,file=>View(file),ShowPath,
              ()=>stages.SelectedIndex=0,()=>stages.SelectedIndex=2);
        ownersKey=key;Embed(sweep,1);
    }
    void PrimaryFem()
    {
        if(busy || !hasFemInput)return;
        stages.SelectedIndex=1;
    }
}
}
