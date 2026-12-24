using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;

namespace AssyIdealizer
{
    /// <summary>
    /// Which parts are circuit boards. 성연's rules: the bottom of a component is the face nearest to the board, and two boards
    /// never get a thermal coupling with each other.
    /// </summary>
    static class Boards
    {
        public const string DefaultWords = "PCB, PWB, BOARD, 기판, 보드";
        /// <summary>From the settings. A board has one of these in its name.</summary>
        public static string Words = DefaultWords;

        /// <summary>Behind such a word: PCB_BRACKET holds a board. CONNECTOR_BOARD is one.</summary>
        static readonly Regex Other = new Regex(@"(?<![A-Z])(BRACKET|SPACER|STAND[ _-]?OFF|COVER|LID|HOUSING|CASE|FRAME|SUPPORT|STIFFENER|HOLDER|GUIDE|PAD|SCREW|BOLT|NUT|WASHER|" +
            @"HEAT[ _-]?SINK|PLATE|CONN|CONNECTOR|CLAMP|WEDGE|RAIL|SHIELD|GASKET|INSULATOR|LOCK)S?(?![A-Z])|브래킷|브라켓|스페이서|커버|덮개|하우징|프레임|패드|커넥터", RegexOptions.IgnoreCase);

        /// <param name="shape">Null when it is not known, then the name decides.</param>
        public static bool Is(string part, Shape shape)
        {
            return Is(part, shape == null ? null : Enumerable.Range(0, 3).Select(i => (double)shape.High[i] - shape.Low[i]).ToArray());
        }

        /// <param name="size">The box around the part, or null.</param>
        public static bool Is(string part, double[] size)
        {
            int end = ExcludeRule.Split(Words).Select(w => new { At = part.LastIndexOf(w, StringComparison.OrdinalIgnoreCase), w.Length })
                                              .Select(w => w.At < 0 ? -1 : w.At + w.Length).DefaultIfEmpty(-1).Max();
            return end >= 0 && !Other.IsMatch(part.Substring(end)) && (size == null || Thin(size));
        }

        /// <summary>A plate, unlike a chip or a module whose name only mentions the board.</summary>
        static bool Thin(double[] box)
        {
            double[] size = box.OrderBy(s => s).ToArray();
            return size[0] * 3 <= size[1];
        }

        /// <summary>For the user: which parts were taken as boards.</summary>
        public static string About(IEnumerable<string> parts)
        {
            var names = parts.Distinct(StringComparer.OrdinalIgnoreCase).OrderBy(n => n, StringComparer.OrdinalIgnoreCase).ToList();
            return names.Count == 0 ? "PCB로 본 부품 없음" : "PCB로 본 부품: " + String.Join(", ", names.Take(5)) + (names.Count > 5 ? " 외 " + (names.Count - 5) + "개" : "") +
                                      (names.Count > 1 ? " (서로 커플링 안 함)" : "");
        }
    }
}
