using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;

namespace AssyIdealizer
{
    /// <summary>
    /// Where the time of a run goes, from what NX reports every 300 ms. 성연 cannot send logs, so the window shows this and
    /// the few lines at the top can be typed off.
    /// </summary>
    class RunTimes
    {
        const string Starting = "NX 켜기";
        static readonly string[] Order = { "배치·홀 읽기", "이상화", "FEM 생성", "AFM 조립", "AFM 확인", "3D 보기 준비", "열 커플링" };

        class Row
        {
            public double Seconds;
            /// <summary>Stages of a step, or the parts of the FEMs.</summary>
            public readonly Dictionary<string, double> Stages = new Dictionary<string, double>(), Parts = new Dictionary<string, double>();
        }

        readonly object gate = new object();
        readonly Dictionary<string, Row> rows = new Dictionary<string, Row>();
        double starting;
        int starts;
        bool waiting;
        DateTime? last;
        string step = "";
        string[] stages = new string[0], parts = new string[0];

        /// <summary>NX is about to start. The time until its first own message counts as starting.</summary>
        public void Start()
        {
            lock (gate)
            {
                last = DateTime.UtcNow;
                waiting = true;
            }
        }

        /// <summary>So many NX were started.</summary>
        public void More(int count)
        {
            lock (gate)
                starts += count;
        }

        readonly Dictionary<string, double> beside = new Dictionary<string, double>();

        /// <summary>Work of another NX that went on during these steps.</summary>
        public void Beside(string name, double seconds)
        {
            lock (gate)
                beside[name] = Math.Max(0, seconds);
        }

        /// <summary>NX has ended. What the program itself does between two starts is not listed.</summary>
        public void Pause()
        {
            lock (gate)
            {
                Add();
                last = null;
            }
        }

        public void Now(Progress p)
        {
            lock (gate)
            {
                if (last == null)
                    return;
                string overall = p.overall ?? "", text = p.stage ?? "";
                bool started = text != "" && text != "NX 시작";
                // The time since the last message belongs to what was going on then.
                if (waiting && started)
                {
                    Add();
                    waiting = false;
                }
                else if (!waiting)
                    Add();
                step = overall == "배치 읽기" ? Order[0] : overall == "AFM 조립" || overall == "AFM 확인" ? overall : overall.StartsWith("AFM 배치 읽기") ? Order[5]
                     : overall.StartsWith("열 커플링") ? Order[6] : overall.StartsWith("FEM ") ? Order[2] : Order[1];
                Func<string, string> brief = s => Regex.Replace(s, " · .*$", "");
                bool both = step == Order[1] || step == Order[2];
                stages = step == Order[6] ? new[] { StepBars.CouplingSteps[StepBars.CouplingStep(text)] } : step != Order[2] ? new string[0] : p.Active != null ? p.Active.Values.Select(brief).ToArray() : new[] { brief(text) };
                parts = !both ? new string[0] : p.Active != null ? p.Active.Keys.ToArray() : new[] { p.file ?? "" };
            }
        }

        void Add()
        {
            if (last == null)
                return;
            DateTime now = DateTime.UtcNow;
            double seconds = Math.Max(0, (now - last.Value).TotalSeconds);
            last = now;
            if (waiting)
            {
                starting += seconds;
                return;
            }
            Row row;
            if (!rows.TryGetValue(step, out row))
                rows[step] = row = new Row();
            row.Seconds += seconds;
            // Several NX share the time of a step, but every part takes its own.
            foreach (string stage in stages)
                Add(row.Stages, stage, seconds / stages.Length);
            foreach (string part in parts)
                Add(row.Parts, part, seconds);
        }

        static void Add(Dictionary<string, double> to, string name, double seconds)
        {
            double sum;
            to.TryGetValue(name, out sum);
            if (name != "")
                to[name] = sum + seconds;
        }

        static string Text(double seconds) { return StageClock.Text(TimeSpan.FromSeconds(seconds)); }

        List<KeyValuePair<string, double>> Steps()
        {
            var list = Order.Where(rows.ContainsKey).Select(s => new KeyValuePair<string, double>(s, rows[s].Seconds)).ToList();
            if (starts > 0)
                list.Add(new KeyValuePair<string, double>(Starting + " " + starts + "번", starting));
            return list;
        }

        /// <summary>One line: the whole time and the three longest steps.</summary>
        public string Short()
        {
            lock (gate)
            {
                var steps = Steps();
                return steps.Count == 0 ? "" : "소요 시간 " + Text(steps.Sum(s => s.Value)) + " (" + String.Join(", ", steps.OrderByDescending(s => s.Value).Take(3).Select(s => s.Key + " " + Text(s.Value))) + ")";
            }
        }

        public override string ToString()
        {
            lock (gate)
            {
                var steps = Steps();
                double sum = steps.Sum(s => s.Value);
                if (steps.Count == 0)
                    return "아직 잰 시간이 없습니다.";
                var text = new StringBuilder("전체  " + Text(sum) + "\n");
                foreach (var s in steps)
                {
                    text.Append("\n" + s.Key + "  " + Text(s.Value) + "  (" + Math.Round(100 * s.Value / Math.Max(sum, .001)) + "%)\n");
                    Row row;
                    if (!rows.TryGetValue(s.Key, out row))
                        continue;
                    foreach (var part in row.Stages.OrderByDescending(p => p.Value).Take(6).Where(p => p.Value >= 1))
                        text.Append("      " + part.Key + "  " + Text(part.Value) + "\n");
                    var slow = row.Parts.OrderByDescending(p => p.Value).Take(3).Where(p => p.Value >= 1).ToList();
                    if (slow.Count > 0)
                        text.Append("   오래 걸린 부품\n" + String.Concat(slow.Select(p => "      " + p.Key + "  " + Text(p.Value) + "\n")));
                }
                if (beside.Count > 0)
                    text.Append("\n동시에 한 일 (위 단계와 시간이 겹침)\n" + String.Concat(beside.Select(b => "      " + b.Key + "  " + Text(b.Value) + "\n")));
                return text.ToString().TrimEnd();
            }
        }
    }
}
