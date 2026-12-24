using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;

namespace AssyIdealizer
{
    // Parts that the user leaves out while the run goes on. Until the AFM is assembled.
    public partial class Engine
    {
        const string SkipList = "skip.txt";
        string top = "";
        bool skipsClosed;

        /// <summary>
        /// Leaves a part out of this run, wherever it is. The journals read the list between their NX calls.
        /// False when it is too late.
        /// </summary>
        public bool Skip(string part)
        {
            lock (gate)
            {
                if (!CanSkip)
                    return false;
                File.AppendAllText(At(SkipList), part + "\n", Utf);
                return true;
            }
        }

        public bool CanSkip { get { return WorkDir != null && !skipsClosed && !stopRequested; } }

        void CloseSkips()
        {
            lock (gate)
                skipsClosed = true;
            ApplySkips();
        }

        /// <summary>
        /// Takes back what this run has made of the skipped parts. NX is not running now. The source PRT is not touched,
        /// and its copy goes into the result folder like that of every excluded part.
        /// </summary>
        void ApplySkips()
        {
            if (WorkDir == null || !File.Exists(At(SkipList)))
                return;
            var names = new HashSet<string>(File.ReadAllLines(At(SkipList), Encoding.UTF8), Names);
            names.Remove(top);
            bool changed = false;
            foreach (PartRow part in Parts.Where(p => names.Contains(Path.GetFileName(p.Source)) && p.Status != Excluded && p.Status != "하위 부품만 처리"))
            {
                foreach (string file in new[] { part.Fem, part.Fem == "" ? "" : Path.Combine(Path.GetDirectoryName(part.Fem), AfmModel.FolderName, Path.GetFileName(part.Fem) + ".view"),
                                                    part.Fem == "" ? "" : Path.Combine(Path.GetDirectoryName(part.Fem), AfmModel.FolderName, Path.GetFileName(part.Fem) + ".shells"), part.Output })
                    if (file != "" && !Names.Equals(Path.GetFullPath(file), Path.GetFullPath(part.Source)))
                        try { File.Delete(file); }
                        catch (DirectoryNotFoundException) { }
                        catch (IOException) { }  // Open in another program. It is not in the AFM anyway.
                        catch (UnauthorizedAccessException) { }
                part.Output = part.Fem = part.FemInfo = part.FemError = "";
                part.Status = Excluded;
                part.Detail = "실행 중에 건너뜀";
                foreach (string[] row in rows.Where(r => r[First] == "" && Names.Equals(Leaf(r), Path.GetFileName(part.Source))))
                {
                    row[State] = Excluded;
                    row[Saved] = "";
                    row[Remark] = part.Detail;
                }
                changed = true;
            }
            if (!changed || rows.Count == 0)
                return;
            try
            {
                string header = File.ReadLines(Result.report, Encoding.UTF8).First();
                File.WriteAllLines(Result.report, new[] { header }.Concat(rows.Select(r => String.Join(",", r.Select(Cell)))), new UTF8Encoding(true));
            }
            catch (IOException) { }  // Open in Excel.
            catch (UnauthorizedAccessException) { }
        }

        static string Cell(string text)
        {
            return text.IndexOfAny(new[] { ',', '"' }) < 0 ? text : "\"" + text.Replace("\"", "\"\"") + "\"";
        }
    }

    /// <summary>Asks before a part is skipped, because that cannot be taken back during the run.</summary>
    class SkipWindow : Form
    {
        readonly CheckBox always;
        public bool Always { get { return always.Checked; } }

        public SkipWindow(string part, bool canKeep)
        {
            Text = "부품 건너뛰기";
            Font = new Font("Malgun Gothic", 9f);
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            ClientSize = new Size(460, 206);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = MinimizeBox = ShowInTaskbar = false;
            StartPosition = FormStartPosition.CenterParent;
            BackColor = Color.White;
            var name = new Label { Text = part, Bounds = new Rectangle(16, 14, 428, 24), Font = new Font(Font, FontStyle.Bold), AutoEllipsis = true, UseMnemonic = false };
            var about = new Label { Text = "이 부품은 _i.prt와 FEM을 만들지 않고 AFM에서도 뺍니다. 이번 실행에서 이미 만든 파일은 지웁니다. 원본 PRT는 그대로 둡니다.\n이번 실행에서는 되돌릴 수 없습니다.",
                                    Bounds = new Rectangle(16, 42, 428, 66) };
            always = new CheckBox { Text = canKeep ? "다음 실행부터도 제외 (제외 목록에 저장)" : "다음 실행부터도 제외 ('체결류 제외'가 꺼져 있어 저장 안 함)",
                                    Bounds = new Rectangle(16, 116, 428, 24), Enabled = canKeep };
            var ok = new Button { Text = "건너뛰기", Bounds = new Rectangle(248, 160, 94, 30), DialogResult = DialogResult.OK };
            var cancel = new Button { Text = "취소", Bounds = new Rectangle(350, 160, 94, 30), DialogResult = DialogResult.Cancel };
            Controls.AddRange(new Control[] { always, ok, cancel, name, about });
            AcceptButton = ok;
            CancelButton = cancel;
        }
    }
}
