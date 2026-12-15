using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace PanelCore
{
partial class Home
{
    Button more37, fem37, pickIdeal37, openFem37;
    void UpdateFemActions()
    {
        if (fem37 == null) return;
        var j = currentJob;
        bool ready = j != null && (j.CanGenerate || Directory.Exists(j.AssemblyOutput));
        bool result = ready && j.HasQuickMesh;
        bool compact = ready && !showIdealOptions;
        idealSettings37.Visible = allInputs37.Visible = !compact;
        inputList37.Height = side37.Height - (compact ? 184 : 509);
        resultBar37.Visible = compact;
        stopQuick37.Visible = busy;
        if (compact)
        {
            string file = result ? j.Fem : j.CanGenerate ? j.Ideal : j.AssemblyOutput;
            resultTitle37.Text = result ? "FEM 생성 완료" : j.CanGenerate ? "I_PRT 준비 완료" : "조립품 결과";
            resultPath37.Text = Path.GetFileName(file);
            deskTips.SetToolTip(resultPath37, file);
        }
        openFem37.Visible = result;
        pickIdeal37.Visible = !result;
        fem37.Text = result ? "물성 입력" : "FEM 생성";
        fem37.Enabled = !busy && ready;
        deskTips.SetToolTip(fem37, result ? "현재 FEM은 보관하고 물성을 반영한 새 FEM을 생성합니다."
                            : "이상화 결과 또는 직접 불러온 I_PRT로 FEM을 만듭니다.");
    }
    void MoreActions()
    {
        var menu = new ContextMenuStrip();
        Action<string, Action> item = (text, action) => menu.Items.Add(text, null, (o, e) =>
        {
            try { if (!busy) action(); }
            catch (Exception ex) { MessageBox.Show(this, ex.Message, "Panel Lab"); }
        });
        if (currentJob != null && (currentJob.CanGenerate || Directory.Exists(currentJob.AssemblyOutput)))
            item(showIdealOptions ? "이상화 설정 접기" : "이상화 설정 보기", () =>
            {
                showIdealOptions = !showIdealOptions;
                if (expanded37) ToggleRail37();
                DeskState();
            });
        if (currentJob != null && currentJob.HasQuickMesh)
        {
            item("다른 I_PRT 열기", () => Pick(true));
            item("FEM 다시 생성", () => StartFem(currentJob));
            item("메시 보기", InspectMesh);
            menu.Items.Add(new ToolStripSeparator());
        }
        item("비교 불러오기", ReadComparison);
        item("예제 보기", Example37);
        item("고급 작업 관리", ShowWorkspace);
        menu.Closed += (sender, args) => BeginInvoke((Action)menu.Dispose);
        menu.Show(more37, new Point(0, more37.Height));
    }
    void PrimaryFem()
    {
        Job j = currentJob;
        if (busy || j == null) return;
        if (j.HasQuickMesh)
        {
            j.CheckMesh();
            Settings geometry = Settings.Parse(j.QuickGeometry);
            Settings previous = Settings.Parse(j.FEMConfig);
            using (var dialog = new MaterialForm(geometry, previous.Upper == "" ? s : previous,
                                                  Path.GetFileName(j.Fem)))
                if (dialog.ShowDialog(this) == DialogResult.OK)
                    StartFem(j, dialog.Result);
            return;
        }
        if (!j.CanGenerate && Directory.Exists(j.AssemblyOutput))
        {
            using (var box = new OpenFileDialog { Title = "FEM을 생성할 부품의 I_PRT 선택",
                                                   InitialDirectory = j.AssemblyOutput, Filter = "I_PRT|*_i.prt" })
            {
                if (box.ShowDialog(this) != DialogResult.OK) return;
                if (!Flow.AssemblyIdeals(j.AssemblyOutput).Contains(box.FileName, StringComparer.OrdinalIgnoreCase))
                    throw new Exception("해당 조립품 결과 폴더의 *_i.prt를 선택하세요.");
                Add(new[] { box.FileName }, true, false);
                currentJob.OriginalFolder = Path.GetDirectoryName(j.Source);
                j = currentJob;
            }
        }
        StartFem(j);
    }
    void StartFem(Job j, Settings materials = null)
    {
        if (busy) return;
        if (j == null || !j.CanGenerate)
            throw new Exception("이상화 결과를 선택하거나 저장된 I_PRT를 다시 불러오세요.");
        if (!File.Exists(Flow.FindNx("run_journal.exe", s.Runner))) Runner();
        if (!File.Exists(Flow.FindNx("run_journal.exe", s.Runner))) return;
        if (!deskActive) OpenDesk(j);
        showIdealOptions = false;
        stat.Text = "FEM 생성 중";
        stat.ForeColor = Teal;
        Message(Path.GetFileName(j.Ideal));
        Meter37(0);
        Work(flow =>
        {
            flow.FemProgress = (pc, stage) => Ui(() =>
            {
                Meter37(pc);
                Message(stage);
                Log(stage);
            });
            try
            {
                flow.QuickFem(j, materials);
                Ui(() =>
                {
                    stat.Text = "FEM 완료";
                    stat.ForeColor = Teal;
                    Message(j.Note);
                    Log(j.Note);
                    if (j.Direct && scene == null)
                    {
                        after.Empty = "FEM 생성 완료";
                        after.Hint = "[FEM 열기]로 결과를 확인하세요.";
                        after.Invalidate();
                    }
                });
            }
            catch (Exception ex)
            {
                Ui(() =>
                {
                    stat.Text = ex is OperationCanceledException ? "중지" : "FEM 중단";
                    stat.ForeColor = Color.Firebrick;
                    Message(ex.Message);
                    notice.ForeColor = Color.Firebrick;
                    Meter37(-1);
                    Log("FEM 중단 · " + ex.Message);
                });
            }
        });
    }
}
}
