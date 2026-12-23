using System;
using System.Drawing;
using System.Windows.Forms;

namespace PanelCore
{
partial class Home
{
    WorkflowFooter idealFooter;
    void Meter37(int percent)
    {
        idealFooter.SetProgress(busy ? Math.Min(99,percent) : percent);
    }
}

// Identical layout for the three tabs. All dimensions use the original
// idealization footer, including its right-hand command slot.
internal sealed class WorkflowFooter : Panel
{
    internal const int BarHeight=47;
    const AnchorStyles RightTop=AnchorStyles.Right|AnchorStyles.Top;
    internal readonly Label State, Detail;
    internal readonly Button Command;
    readonly Label percent,done;
    readonly Panel track,fill;
    int value=-1;
    internal WorkflowFooter(Control host,Action action,bool journal=false)
    {
        BackColor=Color.White;
        int w=host.ClientSize.Width;
        SetBounds(0,host.ClientSize.Height-BarHeight,w,BarHeight);
        Anchor=AnchorStyles.Bottom|AnchorStyles.Left|AnchorStyles.Right;
        host.Controls.Add(this);
        State=Home.L(this,"준비",16,6,127,34,Home.Ft(9.5f,true),Home.Teal);
        Detail=Home.L(this,"",148,6,w-502,34,Home.Ft(9),Home.Muted);
        Detail.UseMnemonic=false;
        Detail.Anchor=AnchorStyles.Top|AnchorStyles.Left|AnchorStyles.Right;
        track=new Panel{Bounds=new Rectangle(w-344,19,168,8),Anchor=RightTop,BackColor=Home.Line};
        fill=new Panel{Bounds=new Rectangle(0,0,0,8),BackColor=Home.Teal};
        Controls.Add(track);
        track.Controls.Add(fill);
        percent=Home.L(this,"",w-170,6,58,34,Home.Ft(9,true),Home.Teal);
        percent.Anchor=RightTop;
        percent.TextAlign=ContentAlignment.MiddleCenter;
        Command=Home.B(this,journal?"실행 기록":"중지",w-108,8,96,action,null,30);
        Command.Anchor=RightTop;
        Command.Visible=journal;
        done=Home.DoneBadge(this,w-108,8,96,30);
        done.Anchor=RightTop;
        SetProgress(-1);
    }
    internal void SetProgress(int pc)
    {
        value=Math.Max(-1,Math.Min(100,pc));
        fill.Width=track.Width*Math.Max(0,value)/100;
        track.Visible=value>=0;
        percent.Text=value<0?"":value+"%";
        Detail.Width=Math.Max(0,ClientSize.Width-(value<0?276:502));
    }
    internal void Begin(string title,bool canStop=true)
    {
        State.Text=title;
        State.ForeColor=Home.Teal;
        done.Visible=false;
        Command.Visible=Command.Enabled=canStop;
        SetProgress(0);
    }
    internal void Advance(int index,int count,int pc)
    {
        SetProgress(Batch(value,index,count,pc));
    }
    // Stage-weighted progress is not an elapsed-time forecast. Ignore
    // regressions on NX retries and reserve 100 for successful readback.
    internal static int Batch(int previous,int index,int count,int pc)
    {
        if(count<1 || index<0 || index>=count)throw new ArgumentOutOfRangeException();
        int step=(int)((100L*index+Math.Max(0,Math.Min(100,pc)))/count);
        return Math.Min(99,Math.Max(previous,step));
    }
    internal void End(string title,bool success=false,bool warning=false)
    {
        Command.Enabled=Command.Visible=false;
        done.Visible=success;
        State.Text=title;
        State.ForeColor=warning?Color.Firebrick:Home.Teal;
        SetProgress(success?100:-1);
    }
}
}
