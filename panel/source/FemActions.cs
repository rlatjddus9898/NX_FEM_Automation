using System;
using System.Drawing;
using System.IO;
using System.Windows.Forms;

namespace PanelCore
{
partial class Home
{
    Button fem37, openFem37;
    Job CurrentFemJob()
    {
        var j = currentJob;
        if (j==null || j.Direct) return j;
        var branch = Branch;
        if (branch==null || branch.Job!=j) return j;
        var owner=PartResults37.ForPanel(j,branch.Part.Prototype);
        if (owner!=null) return owner;
        return branch.Key=="" && !branch.Part.Restored ? j : null;
    }
    // Rebuild only as the job list/results change, never for a tree click.
    // Use the same eligibility rules as the FEM list, including saved siblings.
    bool hasFemInput;
    void RefreshFemAvailability()
    {
        hasFemInput=SweepCatalog.HasReady(data.Jobs);
        fem37.Enabled=!busy && hasFemInput;
    }
    void UpdateFemActions()
    {
        if (fem37 == null) return;
        var j = currentJob;
        var active=CurrentFemJob();
        var part = DisplayedPart37();
        bool child = Branch != null && Branch.Key != "" && Branch.Job == j;
        bool cadOnly = child && part != null && part.Output.Length>0 && File.Exists(part.Output+".panel-cad-only");
        bool ready = active!=null && (active.CanGenerate || Directory.Exists(active.AssemblyOutput));
        bool blocked = child && (!ready || part == null || !File.Exists(part.Output) ||
                           !String.Equals(active.Ideal,part.Output,StringComparison.OrdinalIgnoreCase) ||
                           File.Exists(part.Output+".panel-pending") || File.Exists(part.Output+".panel-nonpanel") ||
                           !File.Exists(part.Output+".panel-ok") || cadOnly);
        bool result = ready && !blocked && active.HasQuickMesh;
        bool compact = ready && !showIdealOptions;
        idealSettings37.Visible = !compact;
        int reserved = compact ? inputList37.Top + 10 + resultBar37.Height + RunBarHeight37 : TreeSpace37;
        inputList37.Height = Math.Max(40, side37.Height - reserved);
        resultBar37.Visible = compact;
        stopQuick37.Visible = busy;
        if (compact)
        {
            string file = result ? active.Fem : child ? (blocked ? Branch.Part.Name : part.Output)
                                                 : active.CanGenerate ? active.Ideal : active.AssemblyOutput;
            resultTitle37.Text = result ? (active.MatingState=="FALLBACK" ? "FEM 저장 · 접합 검토" : "FEM 생성 완료") : cadOnly ? "CAD 저장 · FEM 제외" : blocked ? "대상 패널 선택" :
                                 (active.CanGenerate || child) ? "I_PRT 준비 완료" : "조립품 결과";
            file=ResultPaths.Model(file);
            if(active!=null && Directory.Exists(active.AssemblyOutput) && !child && !result)file=ResultPaths.Root(currentJob);
            resultPath37.Text = Path.GetFileName(file);
            deskTips.SetToolTip(resultPath37, result ? active.Note : file);
        }
        openFem37.Visible = result;
        fem37.Text = "FEM 생성";
        fem37.Enabled = !busy && hasFemInput;
        deskTips.SetToolTip(fem37,"I_PRT 목록에서 대상을 고르고 3D Swept Mesh를 확인합니다.");
    }
    void MaterialFem()
    {
        Job j=CurrentFemJob();
        if (busy || j==null || !j.HasQuickMesh) return;
        j.CheckMesh();
        bool swept=(j.FEMConfig ?? "").Contains("NativeSweep=True");
        Settings geometry=swept ? s.Copy() : Settings.Parse(j.QuickGeometry);
        Settings previous=Settings.Parse(j.FEMConfig);
        if (swept)
        {
            // The swept mesh has no facesheet layers. Use separate thermal
            // analysis inputs and validate thickness against the CAD boundary.
            geometry.Up=geometry.Down=geometry.Core=0;
            geometry.Mating=true;
        }
        using (var dialog = new MaterialForm(geometry, swept || previous.Upper=="" ? s : previous,Path.GetFileName(j.Fem)))
        {
            if (dialog.ShowDialog(this)!=DialogResult.OK) return;
            var materials=dialog.Result;
            RunPanelAction37(j,"열해석 BDF 저장",j.Ideal,flow =>
            {
                string folder=flow.ExportMaterials(j,materials);
                Ui(() =>
                {
                    stat.Text="열해석 BDF 저장 완료";
                    stat.ForeColor=Teal;
                    Message(j.Note);
                    Log(j.Note);
                    ShowPath(folder);
                });
            });
        }
    }
    void RunPanelAction37(Job j, string action, string input, Action<Flow> run)
    {
        if (!Flow.IsVerifiedPanel(input))
        {
            if (!File.Exists(Flow.FindNx("run_journal.exe", s.Runner))) Runner();
            if (!File.Exists(Flow.FindNx("run_journal.exe", s.Runner))) return;
        }
        if (!deskActive) OpenDesk(j);
        showIdealOptions = false;
        stat.Text = action + " 중";
        stat.ForeColor = Teal;
        Message(Path.GetFileName(input));
        Meter37(0);
        Work(flow =>
        {
            flow.FemProgress = (pc, stage) => Ui(() =>
            {
                Meter37(pc);
                Message(stage);
                Log(stage);
            });
            try { run(flow); }
            catch (Exception ex)
            {
                Ui(() =>
                {
                    stat.Text = ex is OperationCanceledException ? "중지" : action + " 중단";
                    stat.ForeColor = Color.Firebrick;
                    Message(ex.Message);
                    notice.ForeColor = Color.Firebrick;
                    Meter37(-1);
                    Log(action + " 중단 · " + ex.Message);
                });
            }
        });
    }
}
}
