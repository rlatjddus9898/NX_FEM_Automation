using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;

namespace AssyIdealizer
{
    /// <summary>
    /// The side of a component that sits on its board. Components may be mounted on both sides of a board and at an
    /// angle, so the sides are those of the component itself, and the one that touches a PCB is the bottom.
    /// </summary>
    class HeatFace
    {
        public static readonly string[] Axes = { "-Z", "+Z", "-X", "+X", "-Y", "+Y" };
        const double Near = 1.0, Inside = 0.3; // mm between the component and the part it sits on
        static readonly Regex Board = new Regex("PCB|PWB|BOARD|기판|보드", RegexOptions.IgnoreCase);
        /// <summary>Unit vector out of the bottom, in AFM coordinates.</summary>
        public double[] Down;
        /// <summary>The nearest axis of the AFM, such as "-Z".</summary>
        public string Axis;
        /// <summary>The part below it. null if nothing touches the component, then the side is only an assumption.</summary>
        public Place On;

        /// <param name="wanted">One of Axes, or empty to find the side.</param>
        public static HeatFace Of(AfmModel model, Place place, string wanted)
        {
            var sides = new List<HeatFace>();
            for (int axis = 0; axis < 3; axis++)
                foreach (int sign in new[] { -1, 1 })
                {
                    double[] m = place.Matrix;
                    var down = new[] { sign * m[axis], sign * m[4 + axis], sign * m[8 + axis] };
                    sides.Add(new HeatFace { Down = down, Axis = Axes.OrderByDescending(a => Dot(down, Vector(a))).First() });
                }
            if (!String.IsNullOrEmpty(wanted))
            {
                if (!Axes.Contains(wanted))
                    throw new Exception("바닥면 방향은 " + String.Join(", ", Axes) + " 중 하나여야 합니다. \"" + wanted + "\"");
                HeatFace given = sides.OrderByDescending(s => Dot(s.Down, Vector(wanted))).First();
                given.On = place; // The user decided.
                return given;
            }
            HeatFace best = null;
            double[] rank = null;
            foreach (Place other in model.Places.Where(p => p != place && p.Shape != null && p.Coupling == null))
            {
                double[] low, high;
                LocalBox(place, other, out low, out high);
                float[] from = place.Shape.Low, to = place.Shape.High;
                for (int i = 0; i < 6; i++)
                {
                    int axis = i / 2, u = (axis + 1) % 3, v = (axis + 2) % 3;
                    double gap = i % 2 == 1 ? low[axis] - to[axis] : from[axis] - high[axis];
                    double cover = Share(from[u], to[u], low[u], high[u]) * Share(from[v], to[v], low[v], high[v]);
                    if (gap < -Inside || gap > Near || cover < 0.2)
                        continue;
                    var score = new[] { Board.IsMatch(other.Name + " " + other.Part) ? 1 : 0, -Math.Round(Math.Abs(gap), 1), cover };
                    if (rank != null && !Better(score, rank))
                        continue;
                    rank = score;
                    best = sides[i];
                    best.On = other;
                }
            }
            return best ?? sides.OrderByDescending(s => Dot(s.Down, Vector("-Z"))).First();
        }

        static bool Better(double[] a, double[] b)
        {
            for (int i = 0; i < a.Length; i++)
                if (Math.Abs(a[i] - b[i]) > 1e-9)
                    return a[i] > b[i];
            return false;
        }

        static double Share(double from, double to, double low, double high)
        {
            return to - from < 1e-9 ? 0 : Math.Max(0, Math.Min(to, high) - Math.Max(from, low)) / (to - from);
        }

        /// <summary>The box of another part, seen along the axes of this one.</summary>
        static void LocalBox(Place place, Place other, out double[] low, out double[] high)
        {
            low = new[] { 1e30, 1e30, 1e30 };
            high = new[] { -1e30, -1e30, -1e30 };
            double[] m = place.Matrix;
            float[] a = other.Shape.Low, b = other.Shape.High;
            for (int corner = 0; corner < 8; corner++)
            {
                double[] w = other.World((corner & 1) == 0 ? a[0] : b[0], (corner & 2) == 0 ? a[1] : b[1], (corner & 4) == 0 ? a[2] : b[2]);
                for (int k = 0; k < 3; k++)
                {
                    double value = m[k] * (w[0] - m[3]) + m[4 + k] * (w[1] - m[7]) + m[8 + k] * (w[2] - m[11]);
                    low[k] = Math.Min(low[k], value);
                    high[k] = Math.Max(high[k], value);
                }
            }
        }

        static double Dot(double[] a, double[] b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }

        static double[] Vector(string axis)
        {
            var v = new double[3];
            v["XYZ".IndexOf(axis[1])] = axis[0] == '-' ? -1 : 1;
            return v;
        }
    }
}
