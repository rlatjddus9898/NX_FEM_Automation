using System;
using System.Drawing;
using System.Windows.Forms;

namespace PanelCore
{
partial class Home
{
    void Meter37(int percent)
    {
        int pct = Math.Min(100, Math.Max(0, percent));
        activity37.Width = meter37.Width * pct / 100;
        meter37.Visible = percent >= 0;
        percent37.Text = percent >= 0 ? pct + "%" : "";
        notice.Width = desk.Width - (percent >= 0 ? 502 : 276);
    }
    void Filter37(int group)
    {
        if (scene == null)
            return;
        group37 = group37 == group ? 0 : group;
        camera.Group = group37;
        markers.Checked = true;
        RefreshMarks37();
        camera.Fit(scene);
    }
    void RefreshMarks37()
    {
        syncing = true;
        positions.BeginUpdate();
        try
        {
            positions.Items.Clear();
            shownMarks.Clear();
            int[] counts = new int[4];
            int total = 0;
            if (scene != null)
            {
                for (int i = 0; i < scene.Marks.Length; i++)
                {
                    int group = View37.Category(scene.Marks[i].Kind);
                    counts[group - 1]++;
                    if (group37 != 0 && group37 != group)
                        continue;
                    total++;
                    if (shownMarks.Count < 5000)
                        shownMarks.Add(i);
                }
            }
            var values = scene == null ? new int[4]
                                       : new[] { scene.Item.Holes, scene.Item.Blends, scene.Item.Texts, scene.Levels };
            for (int i = 0; i < 4; i++)
            {
                var b = filters37[i];
                b.Enabled = scene != null && counts[i] > 0;
                var color = View37.CategoryColor(i + 1);
                bool selected = i + 1 == group37;
                b.BackColor = selected ? color : Color.White;
                b.ForeColor = selected ? Color.White : color;
                b.FlatAppearance.BorderColor = selected ? color : Line;
                b.Text = categories37[i] + "   " + (scene == null ? "—" : values[i].ToString());
                deskTips.SetToolTip(b, categories37[i] + "   ·   " + counts[i] +
                                           "개 위치 (실패 및 취소 포함)   ·   다시 누르면 전체 표시");
            }
            positions.Items.Add(scene == null ? "변경 위치"
                                              : (group37 == 0 ? "전체 위치" : categories37[group37 - 1] + " 위치") +
                                                    "   ·   " + total + "개");
            foreach (int index in shownMarks)
                positions.Items.Add((index + 1) + "    " + scene.Marks[index]);
            positions.SelectedIndex = 0;
            positions.Enabled = shownMarks.Count > 0;
        }
        finally
        {
            positions.EndUpdate();
            syncing = false;
        }
        ShowPosition37();
    }
    void ShowPosition37()
    {
        int idx = positions.SelectedIndex - 1;
        previousMark.Enabled = idx >= 0;
        nextMark.Enabled = idx + 1 < shownMarks.Count;
        string help = "왼쪽 드래그 회전    ·    오른쪽 이동    ·    휠 확대";
        if (idx >= 0 && scene != null && idx < shownMarks.Count)
        {
            var m = scene.Marks[shownMarks[idx]];
            help = String.Format("X  {0:0.##}     Y  {1:0.##}     Z  {2:0.##}   mm", m.X, m.Y, m.Z);
        }
        selection37.Text = help;
        deskTips.SetToolTip(selection37, help);
    }
    void PickMark37(int index)
    {
        if (scene == null || index < 0 || index >= scene.Marks.Length)
            return;
        int found = shownMarks.IndexOf(index);
        if (found < 0)
        {
            shownMarks.Add(index);
            positions.Items.Add((index + 1) + "    " + scene.Marks[index]);
            found = shownMarks.Count - 1;
        }
        positions.SelectedIndex = found + 1;
    }
    void MarkSelected37()
    {
        if (scene == null)
            return;
        int row = positions.SelectedIndex - 1;
        if (row < 0)
            camera.Fit(scene);
        else if (row < shownMarks.Count)
        {
            markers.Checked = true;
            int ix = shownMarks[row];
            camera.FocusMark(scene.Marks[ix], ix);
        }
        ShowPosition37();
    }
}
}
