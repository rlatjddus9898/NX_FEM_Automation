using System;
using System.Drawing;
using System.Linq;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace AssyIdealizer
{
    /// <summary>One progress bar for each kind of work: idealization, FEM, AFM and couplings.</summary>
    class StepBars : Control
    {
        static readonly string[] Titles = { "이상화", "FEM 생성", "AFM 조립", "열 커플링" };
        // NX does not report a percentage for these, only the stage it is in. Matched in this order.
        static readonly Tuple<string, int>[] AfmStages = Table("NX 시작", 2, "조립품 열기", 6, "새 Assembly FEM", 12, "CAD 조립품 연결", 20, "Map Existing", 35, "업데이트", 55,
                                                               "저장된 AFM 재열기", 88, "기존 FEM 확인", 90, "Thermal 확인", 95, "배치와 연결된 FEM", 60, "Assembly FEM 저장", 68);
        static readonly Tuple<string, int>[] CouplingStages = Table("NX 시작", 2, "조립품과 AFM", 5, "SIM 만들기", 10, "볼트와 접촉면", 14, "부품과 볼트", 15, "부품 면 읽기", 18, "볼트 축", 30,
                                                                    "체결된 부품", 33, "맞닿은 면", 38, "2D 요소", 45, "요소 고르기", 50, "커플링 만들기", 65, "결과 정리", 92, "SIM 저장", 96);
        static readonly Color Accent = Color.FromArgb(0, 122, 112), Muted = Color.FromArgb(94, 110, 128), Danger = Color.FromArgb(178, 44, 44),
                              Track = Color.FromArgb(226, 233, 238), Ink = Color.FromArgb(24, 34, 48);

        class Step
        {
            public int Percent;
            public string Text = "";
            public bool Active, Problem;
        }

        readonly Step[] steps = Titles.Select(t => new Step()).ToArray();

        public StepBars()
        {
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.UserPaint | ControlStyles.ResizeRedraw, true);
            TabStop = false;
        }

        static Tuple<string, int>[] Table(params object[] cells)
        {
            return Enumerable.Range(0, cells.Length / 2).Select(i => Tuple.Create((string)cells[2 * i], (int)cells[2 * i + 1])).ToArray();
        }

        public void Begin(Settings settings)
        {
            bool[] wanted = { true, settings.MakeFem, settings.MakeFem && settings.MakeAfm, settings.MakeFem && settings.MakeAfm && settings.MakeCoupling };
            for (int i = 0; i < steps.Length; i++)
                Set(i, 0, wanted[i] ? "대기" : "사용 안 함", false, false);
        }

        /// <summary>Which bar a message belongs to.</summary>
        public static int StepOf(string overall)
        {
            return overall.StartsWith("FEM ") ? 1 : overall.StartsWith("AFM ") ? 2 : overall.StartsWith("열 커플링") ? 3 : 0;
        }

        public void ShowProgress(Progress p)
        {
            string overall = p.overall ?? "", stage = p.stage ?? "";
            int step = StepOf(overall), percent = 0;
            string text = "";
            if (overall.StartsWith("CAD"))
                text = "CAD 읽는 중";
            else if (step < 2)
            {
                Int32.TryParse(p.percentage, out percent);
                if (step == 1)
                    text = overall.Substring(4).Replace("/", " / ") + "  ";
            }
            else if (overall == "AFM 배치 읽기")
                percent = 75;
            else
                percent = StageOf(step == 2 ? AfmStages : CouplingStages, stage);
            // AFM 확인 opens the assembly again.
            if (overall == "AFM 확인")
                percent = Math.Max(85, percent);
            // "커플링 만들기 3/12 · A ↔ B" fills the part of the bar up to the next stage.
            Match count = Regex.Match(stage, @"^\D+ (\d+)/(\d+)");
            if (step == 3 && count.Success)
            {
                int n = Int32.Parse(count.Groups[1].Value), all = Math.Max(n, Int32.Parse(count.Groups[2].Value));
                int next = CouplingStages.First(t => t.Item2 > percent).Item2;
                percent += (next - percent) * (n - 1) / Math.Max(1, all);
                text = (stage.StartsWith("커플링") ? "" : stage.StartsWith("요소") ? "요소 " : "면 ") + n + " / " + all + "  ";
            }
            // The number of parts grows while the idealization finds them, but a bar never goes back.
            percent = Math.Max(steps[step].Percent, Math.Min(99, percent));
            for (int i = 0; i < step; i++)
                if (steps[i].Active)
                    Set(i, 100, "완료", false, false);
            Set(step, percent, overall.StartsWith("CAD") ? text : text + percent + "%", true, false);
        }

        static int StageOf(Tuple<string, int>[] table, string stage)
        {
            var found = table.FirstOrDefault(t => stage.Contains(t.Item1));
            return found == null ? 0 : found.Item2;
        }

        /// <summary>The true end state. error is the exception that ended the run, or null.</summary>
        public void Finish(Engine engine, string error)
        {
            bool stopped = engine.Result != null && engine.Result.status == "stopped";
            int saved = engine.Parts.Count(p => p.Saved), bad = engine.Parts.Count(p => p.Problem);
            End(0, error == null && !stopped && saved > 0, saved + "개 완료", bad, stopped, true);
            int fems = engine.Parts.Count(p => p.Fem != ""), failed = engine.Parts.Count(p => p.FemError != "");
            End(1, engine.FemError == "" && fems > 0, fems + "개 완료", failed, stopped, engine.FemError != "" || failed > 0);
            End(2, engine.Afm != "", "완료", 0, stopped, engine.AfmError != "");
            End(3, engine.Sim != "", "완료", 0, stopped, engine.SimError != "");
        }

        void End(int step, bool done, string text, int bad, bool stopped, bool failed)
        {
            Step s = steps[step];
            if (s.Text == "사용 안 함")
                return;
            if (done)
                Set(step, 100, text + (bad > 0 ? ", " + bad + "개 실패" : ""), false, bad > 0);
            else
                Set(step, s.Percent, stopped ? "중지" : failed ? "실패" : "건너뜀", false, failed && !stopped);
        }

        void Set(int step, int percent, string text, bool active, bool problem)
        {
            Step s = steps[step];
            if (s.Percent == percent && s.Text == text && s.Active == active && s.Problem == problem)
                return;
            s.Percent = percent;
            s.Text = text;
            s.Active = active;
            s.Problem = problem;
            Invalidate();
        }

        /// <summary>For the console output and the tests.</summary>
        public override string ToString()
        {
            return String.Join(" | ", steps.Select((s, i) => Titles[i] + " " + s.Percent + " " + s.Text));
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            int gap = Height / 3, width = (Width - 3 * gap) / 4, bar = Math.Max(6, Height / 4);
            for (int i = 0; i < steps.Length; i++)
            {
                Step s = steps[i];
                var line = new Rectangle(i * (width + gap), 0, width, Height - bar - 3);
                var track = new Rectangle(line.X, Height - bar, width, bar);
                Color color = s.Problem ? Danger : s.Active || s.Percent == 100 ? Accent : Muted;
                TextRenderer.DrawText(e.Graphics, Titles[i], Font, line, s.Active || s.Percent == 100 ? Ink : Muted, TextFormatFlags.Left | TextFormatFlags.Bottom | TextFormatFlags.NoPadding);
                TextRenderer.DrawText(e.Graphics, s.Text, Font, line, color, TextFormatFlags.Right | TextFormatFlags.Bottom | TextFormatFlags.NoPadding);
                using (var brush = new SolidBrush(Track))
                    e.Graphics.FillRectangle(brush, track);
                track.Width = width * s.Percent / 100;
                using (var brush = new SolidBrush(color))
                    e.Graphics.FillRectangle(brush, track);
            }
        }
    }
}
