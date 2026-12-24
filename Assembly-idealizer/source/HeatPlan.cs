using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

namespace AssyIdealizer
{
    /// <summary>Heat of one placement. OnTimes such as "2000-2400, 3000-3500" lie within one period. Empty means always on.</summary>
    public class HeatSource
    {
        public string Location { get; set; }
        public string Fem { get; set; }
        public double On { get; set; }
        /// <summary>Only in tables saved up to 1.17.0. A component that is off gives no heat.</summary>
        public double Off { get; set; }
        public string OnTimes { get; set; }
        /// <summary>Direction of the bottom in the AFM, such as "-Z". Empty: the side that sits on the PCB.</summary>
        public string Face { get; set; }

        /// <summary>Start and end in seconds, sorted.</summary>
        public List<double[]> Intervals(double period)
        {
            var list = new List<double[]>();
            if (String.IsNullOrWhiteSpace(OnTimes))
                return new List<double[]> { new[] { 0, period } };
            foreach (string part in OnTimes.Split(new[] { ',', ';' }, StringSplitOptions.RemoveEmptyEntries))
            {
                if (part.Trim() == "")
                    continue;
                string[] ends = part.Split('-', '~');
                double from, to;
                if (ends.Length != 2 || !Read(ends[0], out from) || !Read(ends[1], out to))
                    throw new Exception("켜지는 구간은 2000-2400처럼 입력하세요. 여러 구간은 쉼표로 나눕니다. \"" + part.Trim() + "\"");
                if (from < 0 || to > period || !(to > from))
                    throw new Exception("켜지는 구간은 0~" + HeatPlan.Text(period) + " s 안에서 시작이 끝보다 작아야 합니다. 주기를 넘어가면 두 구간으로 나누세요. \"" + part.Trim() + "\"");
                list.Add(new[] { from, to });
            }
            if (list.Count == 0)
                throw new Exception("켜지는 구간을 확인하세요. \"" + OnTimes + "\"");
            list = list.OrderBy(i => i[0]).ToList();
            for (int i = 1; i < list.Count; i++)
                if (list[i][0] < list[i - 1][1])
                    throw new Exception("켜지는 구간이 겹칩니다. \"" + OnTimes + "\"");
            return list;
        }

        static bool Read(string text, out double value)
        {
            return Double.TryParse(text.Trim().TrimEnd('s', 'S').Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out value);
        }

        /// <summary>The on times in the name of the load: 2000-2400, 1000-1500_3000-3500, ON or AVG. Many are cut to the first one and their number.</summary>
        public string TimesName(string mode)
        {
            if (mode == "average")
                return "AVG";
            if (mode == "peak" || String.IsNullOrWhiteSpace(OnTimes))
                return "ON";
            var parts = Intervals(Double.MaxValue).Select(i => HeatPlan.Text(i[0]) + "-" + HeatPlan.Text(i[1])).ToList();
            return parts.Count > 3 ? parts[0] + "_x" + parts.Count : String.Join("_", parts);
        }

        /// <summary>
        /// The name of the field: TL_FPGA1_2p5W_2000_2400. NX refuses "[TL][FPGA1][2W][2000-2400]" with "field name contains
        /// invalid characters" and does not say which ones it takes, so only letters, digits and underscores are used.
        /// </summary>
        public static string FieldName(string component, double watts, string times, ISet<string> taken)
        {
            const int longest = 80;
            string load = Plain(Regex.Replace(HeatPlan.Text(watts) + "W_" + times, @"(?<=\d)\.(?=\d)", "p"));
            string part = Plain(component), name;
            // Different components may look the same now, such as A-B and A_B.
            int number = 1;
            do
            {
                string end = "_" + load + (number == 1 ? "" : "_no" + number);
                string start = "TL_" + (part == "" ? "part" : part);
                name = start.Substring(0, Math.Min(start.Length, Math.Max(3, longest - end.Length))).TrimEnd('_') + end;
                number++;
            }
            while (!taken.Add(name));
            return name;
        }

        static string Plain(string text) { return Regex.Replace(text, "[^A-Za-z0-9]+", "_").Trim('_'); }

        public double Duty(double period) { return Intervals(period).Sum(i => i[1] - i[0]) / period; }
        public double Average(double period) { return On * Duty(period); }
        /// <summary>Power just after the time t of the period.</summary>
        public double At(double t, double period) { return Intervals(period).Any(i => t >= i[0] && t < i[1]) ? On : 0; }
    }

    /// <summary>The heat table of one AFM. Saved as heat_loads.json beside it.</summary>
    public class HeatPlan
    {
        public const string FileName = "heat_loads.json";
        /// <summary>table: power over time. average: mean of one period. peak: always on.</summary>
        public static readonly string[] Modes = { "table", "average", "peak" };
        public double Period { get; set; }
        public int Cycles { get; set; }
        public string Mode { get; set; }
        public List<HeatSource> Sources { get; set; }

        public HeatPlan()
        {
            Period = 5000;
            Cycles = 1;
            Mode = Modes[0];
            Sources = new List<HeatSource>();
        }

        public static string Text(double value) { return value.ToString("0.######", CultureInfo.InvariantCulture); }

        public static HeatPlan Read(string file)
        {
            var plan = new JavaScriptSerializer().Deserialize<HeatPlan>(File.ReadAllText(file, Encoding.UTF8));
            if (plan == null || plan.Sources == null)
                throw new InvalidDataException("발열표가 아닙니다. " + file);
            return plan;
        }

        public void Save(string file)
        {
            File.WriteAllText(file, new JavaScriptSerializer().Serialize(this), new UTF8Encoding(false));
        }

        public void Check()
        {
            if (!(Period > 0) || Double.IsInfinity(Period) || Cycles < 1 || !Modes.Contains(Mode))
                throw new Exception("1주기와 반복 횟수를 0보다 크게 입력하세요.");
            foreach (HeatSource s in Sources)
            {
                if (!(s.On >= 0) || Double.IsInfinity(s.On))
                    throw new Exception("발열량은 0 이상으로 입력하세요. " + s.Location);
                try { s.Intervals(Period); }
                catch (Exception ex) { throw new Exception(s.Location + ": " + ex.Message); }
            }
        }

        /// <summary>
        /// Time and power for the whole analysis. A table is linear between its points. For 200-300 the power is off
        /// until 199.9, on from 200 to 300 and off from 300.1.
        /// </summary>
        public List<double[]> Table(HeatSource source)
        {
            double end = Period * Cycles;
            var intervals = source.Intervals(Period);
            var changes = new List<double[]>(); // time, power before, power after, 1 at the start of an interval
            for (int cycle = 0; cycle < Cycles; cycle++)
                foreach (double[] i in intervals)
                {
                    changes.Add(new[] { cycle * Period + i[0], 0, source.On, 1 });
                    changes.Add(new[] { cycle * Period + i[1], source.On, 0, 0 });
                }
            // On until the end of a period and again from its start is no change.
            var steps = changes.GroupBy(c => c[0]).OrderBy(g => g.Key).Where(g => g.Count() == 1 && g.Key > 0 && g.Key < end).Select(g => g.First()).ToList();
            double shortest = end, last = 0;
            foreach (double time in steps.Select(s => s[0]).Concat(new[] { end }))
            {
                shortest = Math.Min(shortest, time - last);
                last = time;
            }
            // Shorter for intervals of less than 0.4 s, so that the points stay in order.
            double ramp = Math.Min(0.1, shortest / 4);
            var points = new List<double[]> { new[] { 0, source.At(0, Period) } };
            foreach (double[] step in steps)
            {
                points.Add(new[] { Math.Round(step[3] == 1 ? step[0] - ramp : step[0], 6), step[1] });
                points.Add(new[] { Math.Round(step[3] == 1 ? step[0] : step[0] + ramp, 6), step[2] });
            }
            points.Add(new[] { end, points[points.Count - 1][1] });
            return points;
        }

        /// <summary>Total power over one period, as time and power from there on.</summary>
        public List<double[]> Total()
        {
            var times = new SortedSet<double> { 0 };
            foreach (HeatSource s in Sources)
                foreach (double t in s.Intervals(Period).SelectMany(i => i))
                    if (t < Period)
                        times.Add(t);
            return times.Select(t => new[] { t, Sources.Sum(s => s.At(t, Period)) }).ToList();
        }
    }
}
