using System;
using System.Collections.Generic;
using System.Linq;

namespace AssyIdealizer
{
    /// <summary>
    /// The side of a component that sits on its board. Components may be mounted on both sides of a board and at an
    /// angle, so the sides are those of the component itself. The bottom is the one nearest to a PCB, touching or not (성연's rule).
    /// Without a PCB it is the side that touches another part.
    /// </summary>
    class HeatFace
    {
        public static readonly string[] Axes = { "-Z", "+Z", "-X", "+X", "-Y", "+Y" };
        const double Near = 1.0, Inside = 0.3; // mm between the component and the part it sits on
        /// <summary>Unit vector out of the bottom, in AFM coordinates.</summary>
        public double[] Down;
        /// <summary>The nearest axis of the AFM, such as "-Z".</summary>
        public string Axis;
        /// <summary>The part below it. null if nothing touches the component, then the side is only an assumption.</summary>
        public Place On;
        /// <summary>mm between them.</summary>
        public double Gap;

        /// <summary>For the user: why it is this side.</summary>
        public string Why
        {
            get
            {
                return On == null ? "맞닿은 부품이나 PCB가 없어 아래쪽으로 가정했습니다." :
                       On.Name + (Gap < .05 ? "에 닿은 면입니다." : (AfmModel.IsBoard(On) ? "에 가장 가까운 면입니다 (" : " 쪽 면입니다 (") + ContactType.Text(Math.Round(Gap, 2)) + " mm 떨어짐).");
            }
        }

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
            HeatFace best = AfmModel.IsBoard(place) ? null : Nearest(model.Places.Where(p => p != place && p.Shape != null && AfmModel.IsBoard(p)), place, sides);
            if (best != null)
                return best;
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
                    var score = new[] { -Math.Round(Math.Abs(gap), 1), cover };
                    if (rank != null && !Better(score, rank))
                        continue;
                    rank = score;
                    best = sides[i];
                    best.On = other;
                    best.Gap = Math.Max(0, gap);
                }
            }
            return best ?? sides.OrderByDescending(s => Dot(s.Down, Vector("-Z"))).First();
        }

        /// <summary>The side that looks at the nearest of these boards. A component whose pins go through its board is in it, so the middles count.</summary>
        static HeatFace Nearest(IEnumerable<Place> boards, Place place, List<HeatFace> sides)
        {
            HeatFace best = null;
            double[] rank = null;
            foreach (Place board in boards)
            {
                double[] low, high;
                LocalBox(place, board, out low, out high);
                float[] from = place.Shape.Low, to = place.Shape.High;
                int axis = Enumerable.Range(0, 3).OrderBy(k => high[k] - low[k]).First(), u = (axis + 1) % 3, v = (axis + 2) % 3;
                double cover = Share(from[u], to[u], low[u], high[u]) * Share(from[v], to[v], low[v], high[v]);
                if (cover < 0.2)
                    continue;
                bool below = low[axis] + high[axis] < from[axis] + to[axis];
                double gap = Math.Max(0, below ? from[axis] - high[axis] : low[axis] - to[axis]);
                var score = new[] { -Math.Round(gap, 1), cover };
                if (rank != null && !Better(score, rank))
                    continue;
                rank = score;
                best = sides[2 * axis + (below ? 0 : 1)];
                best.On = board;
                best.Gap = gap;
            }
            return best;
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
