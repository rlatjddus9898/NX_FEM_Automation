using System;
using System.Drawing;
using System.Linq;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace AssyIdealizer
{
    /// <summary>
    /// How long the current step takes, and since when nothing has changed. NX is often busy for minutes with one part,
    /// so the text has to keep moving. The engine reports every 300 ms even without a change.
    /// </summary>
    class StageClock
    {
        string step = "", last = "";
        DateTime begun, changed;

        public string Tell(Progress p)
        {
            DateTime now = DateTime.UtcNow;
            string current = p.overall ?? "", stage = p.stage ?? "";
            if (StepBars.StepOf(current) == 3)
                current += StepBars.CouplingSteps[StepBars.CouplingStep(stage)];
            if (current != step)
                begun = now;
            if (current != step || last != stage)
                changed = now;
            step = current;
            last = stage;
            double still = (now - changed).TotalSeconds;
            return Text(now - begun) + "째" + (still < 10 || changed == begun ? "" : ", 같은 작업 " + Text(now - changed) + "째");
        }

        public static string Text(TimeSpan t)
        {
            int s = (int)t.TotalSeconds;
            return s < 60 ? s + "초" : s < 3600 ? s / 60 + "분 " + s % 60 + "초" : s / 3600 + "시간 " + s / 60 % 60 + "분";
        }
    }

    /// <summary>One progress bar for each kind of work: idealization, FEM, AFM and couplings.</summary>
    class StepBars : Control
    {
        static readonly string[] Titles = { "이상화", "FEM 생성", "AFM 조립", "열 커플링" };
        // NX does not report a percentage for these, only the stage it is in. Matched in this order.
        static readonly Tuple<string, int>[] AfmStages = Table("NX 시작", 2, "조립품 열기", 6, "새 Assembly FEM", 12, "CAD 조립품 연결", 20, "Map Existing", 35, "업데이트", 55,
                                                               "저장된 AFM 재열기", 88, "기존 FEM 확인", 90, "Thermal 확인", 95, "배치와 연결된 FEM", 60, "Assembly FEM 저장", 68);
        static readonly Tuple<string, int>[] CouplingStages = Table("NX 시작", 2, "조립품과 AFM", 5, "SIM 만들기", 10, "볼트와 접촉면", 14, "부품과 볼트", 15, "부품 면 읽기", 18, "볼트 축", 26, "체결 방식", 28,
                                                                    "체결된 부품", 32, "맞닿은 면", 36, "떨어져 마주", 40, "TEC", 42, "스캔 결과", 43, "2D 요소", 45, "요소 고르기", 58, "커플링 만들기", 65, "결과 정리", 92, "SIM 저장", 96);
        /// <summary>The steps of the couplings as the user sees them, and the percentage where each one starts.</summary>
        public static readonly string[] CouplingSteps = { "AFM 열기", "볼트 찾기", "접촉면 찾기", "2D 요소 읽기", "커플링 만들기", "SIM 저장" };
        static readonly int[] CouplingStarts = { 0, 14, 36, 45, 58, 96 };
        static readonly Color Accent = Color.FromArgb(0, 122, 112), Muted = Color.FromArgb(94, 110, 128),
                              Track = Color.FromArgb(226, 233, 238), Ink = Color.FromArgb(24, 34, 48);

        class Step
        {
            public int Percent;
            public string Text = "";
            public bool Active;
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
                Set(i, 0, wanted[i] ? "대기" : "사용 안 함", false);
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
            if (overall == "배치 읽기")
                text = overall;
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
            Match count = Regex.Match(stage, @"^[^·]+ (\d+)/(\d+)");
            if (step == 3)
                text = CouplingSteps[CouplingStep(stage)] + "  ";
            if (step == 3 && count.Success)
            {
                int n = Int32.Parse(count.Groups[1].Value), all = Math.Max(n, Int32.Parse(count.Groups[2].Value));
                int next = CouplingStages.First(t => t.Item2 > percent).Item2;
                percent += (next - percent) * (n - 1) / Math.Max(1, all);
                text += n + " / " + all + "  ";
            }
            // The check of the AFM goes on during the couplings. Only its rest comes after them.
            if (overall == "AFM 확인" && steps[2].Percent == 100)
                return;
            // The number of parts grows while the idealization finds them, but a bar never goes back.
            percent = Math.Max(steps[step].Percent, Math.Min(99, percent));
            for (int i = 0; i < step; i++)
                if (steps[i].Active)
                    Set(i, 100, "완료", false);
            Set(step, percent, overall == "배치 읽기" ? text : text + percent + "%", true);
            // The scan for the couplings may go on beside the first steps.
            if (step < 3 && steps[3].Text != "사용 안 함" && (p.Scanned || p.Beside != ""))
                Set(3, Math.Max(steps[3].Percent, p.Scanned ? CouplingStarts[3] : StageOf(CouplingStages, p.Beside)),
                    p.Scanned ? "접촉면까지 찾음" : CouplingSteps[Math.Max(1, CouplingStep(p.Beside))] + " " + Regex.Match(p.Beside, @"\d+/\d+").Value.Replace("/", " / "), true);
        }

        /// <summary>Index into CouplingSteps.</summary>
        public static int CouplingStep(string stage)
        {
            int percent = StageOf(CouplingStages, stage);
            return Enumerable.Range(0, CouplingStarts.Length).Last(i => CouplingStarts[i] <= percent);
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
            int saved = engine.Parts.Count(p => p.Saved);
            End(0, error == null && !stopped && saved > 0, saved + "개 저장", stopped, true);
            int fems = engine.Parts.Count(p => p.Fem != ""), without = engine.Parts.Count(p => p.FemState == "미생성");
            End(1, engine.FemError == "" && fems > 0, fems + "개 생성" + (without > 0 ? ", " + without + "개 미생성" : ""), stopped, engine.FemError != "" || without > 0);
            End(2, engine.Afm != "", "완료", stopped, engine.AfmError != "");
            End(3, engine.Sim != "", "완료", stopped, engine.SimError != "");
        }

        void End(int step, bool done, string text, bool stopped, bool failed)
        {
            Step s = steps[step];
            if (s.Text == "사용 안 함")
                return;
            if (done)
                Set(step, 100, text, false);
            else
                Set(step, s.Percent, stopped ? "중지" : failed ? "미생성" : "건너뜀", false);
        }

        void Set(int step, int percent, string text, bool active)
        {
            Step s = steps[step];
            if (s.Percent == percent && s.Text == text && s.Active == active)
                return;
            s.Percent = percent;
            s.Text = text;
            s.Active = active;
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
                Color color = s.Active || s.Percent == 100 ? Accent : Muted;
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
