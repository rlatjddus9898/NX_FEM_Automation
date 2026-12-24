using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;

namespace AssyIdealizer
{
    /// <summary>Outer surface of one FEM: triangles of 9 floats, grouped by mesh colour.</summary>
    class Shape
    {
        public const int NoColor = 0x9aa7b4;
        public readonly List<KeyValuePair<int, float[]>> Groups = new List<KeyValuePair<int, float[]>>();
        public readonly float[] Low = { 1e30f, 1e30f, 1e30f }, High = { -1e30f, -1e30f, -1e30f };
        public int Triangles;

        public static Shape Read(string file)
        {
            var shape = new Shape();
            using (var data = new BinaryReader(new BufferedStream(File.OpenRead(file), 1 << 16)))
            {
                if (data.ReadInt32() != 0x31575641)
                    throw new InvalidDataException("3D 보기 파일이 아닙니다. " + file);
                for (int groups = data.ReadInt32(); groups > 0; groups--)
                {
                    int color = data.ReadInt32(), count = data.ReadInt32();
                    if (count < 0 || count * 36L > data.BaseStream.Length)
                        throw new InvalidDataException("3D 보기 파일이 손상되었습니다. " + file);
                    byte[] bytes = data.ReadBytes(count * 36);
                    if (bytes.Length != count * 36)
                        throw new InvalidDataException("3D 보기 파일이 손상되었습니다. " + file);
                    var points = new float[count * 9];
                    Buffer.BlockCopy(bytes, 0, points, 0, bytes.Length);
                    for (int i = 0; i < points.Length; i++)
                    {
                        shape.Low[i % 3] = Math.Min(shape.Low[i % 3], points[i]);
                        shape.High[i % 3] = Math.Max(shape.High[i % 3], points[i]);
                    }
                    shape.Groups.Add(new KeyValuePair<int, float[]>(color < 0 ? NoColor : color, points));
                    shape.Triangles += count;
                }
            }
            return shape;
        }
        /// <summary>Colour of the largest group, for the list.</summary>
        public int Color { get { return Groups.Count == 0 ? NoColor : Groups.OrderByDescending(g => g.Value.Length).First().Key; } }
    }

    /// <summary>One component of the assembly as it is in the AFM.</summary>
    class Place
    {
        public int Id, Parent;
        public string Name, Part, Fem, State;
        public Coupling Coupling;          // set for the contact elements of a coupling, which are not a component
        public double[] Matrix;            // 3x4, FEM to AFM coordinates
        public Shape Shape;                // null if there is nothing to draw
        public bool Visible = true;
        public double[] Center;
        public bool Mapped { get { return Fem != ""; } }
        /// <summary>The FEM name, also while there is no AFM yet.</summary>
        public string ColorKey { get { return Mapped ? Fem : Path.GetFileNameWithoutExtension(Part) + "_i_fem1.fem"; } }

        /// <summary>One line of a placement list: id, parent id, name, PRT, FEM, state, then the matrix if there is a shape.</summary>
        public static Place Parse(string line)
        {
            string[] c = line.Split('\t');
            if (c.Length != 6 && c.Length != 18)
                throw new InvalidDataException("배치 목록 형식이 다릅니다. " + line);
            return new Place { Id = Int32.Parse(c[0]), Parent = Int32.Parse(c[1]), Name = c[2], Part = c[3], Fem = c[4], State = c[5],
                               Matrix = c.Length == 6 ? null : c.Skip(6).Select(v => Double.Parse(v, CultureInfo.InvariantCulture)).ToArray() };
        }

        /// <summary>A placement that has solids but is not in the AFM.</summary>
        public bool Missing { get { return State == "FEM 없음" || State == "로드 안 됨"; } }
    }

    /// <summary>What the "view" action of PartFem.cs saved about one AFM.</summary>
    class AfmModel
    {
        public const string FolderName = "afm_view";
        public string Afm, Folder;
        /// <summary>The components, then the couplings.</summary>
        public readonly List<Place> Places = new List<Place>();
        public readonly List<Coupling> Couplings = new List<Coupling>();

        static string List(string folder)
        {
            string views = Path.Combine(folder, FolderName);
            return Directory.Exists(views) ? Directory.GetFiles(views, "*.afm.tsv").OrderByDescending(File.GetLastWriteTimeUtc).FirstOrDefault() : null;
        }

        public static bool Exists(string folder) { return List(folder) != null; }

        public static AfmModel Read(string folder)
        {
            string views = Path.Combine(folder, FolderName), list = List(folder);
            if (list == null)
                throw new FileNotFoundException("이 폴더에는 AFM 3D 보기 정보가 없습니다. 1.3.0 이상에서 AFM을 만든 결과 폴더를 고르세요. " + folder);
            var model = new AfmModel { Afm = Path.GetFileNameWithoutExtension(list), Folder = folder };
            var shapes = new Dictionary<string, Shape>(StringComparer.OrdinalIgnoreCase);
            foreach (string line in File.ReadAllLines(list, Encoding.UTF8))
            {
                Place place = Place.Parse(line);
                model.Places.Add(place);
                if (place.Matrix == null)
                    continue;
                Shape shape;
                if (!shapes.TryGetValue(place.Fem, out shape))
                {
                    string file = Path.Combine(views, place.Fem + ".view");
                    shapes[place.Fem] = shape = File.Exists(file) ? Shape.Read(file) : null;
                }
                if (shape == null || shape.Triangles == 0)
                {
                    place.State = "형상 없음";
                    continue;
                }
                place.Take(shape);
            }
            model.ReadCouplings(views);
            return model;
        }

        /// <summary>By the name of the component or of its PRT.</summary>
        public static bool IsBoard(Place place)
        {
            return place.Mapped && place.Coupling == null && (Boards.Is(Engine.PartStem(place.Fem), place.Shape) || Boards.Is(place.Name, place.Shape));
        }

        /// <summary>Which parts are boards, for the user.</summary>
        public IEnumerable<string> BoardNames { get { return Places.Where(IsBoard).Select(p => Engine.PartStem(p.Fem)).Distinct(StringComparer.OrdinalIgnoreCase); } }

        /// <summary>Why no kind can be chosen for any contact of this result. Empty if one can.</summary>
        public string WhyNoContacts
        {
            get
            {
                if (Couplings.Any(c => c.Contact))
                    return "";
                string note = Path.Combine(Folder, FolderName, Afm + ".nocouplings");
                const string Again = "\n\n[설정과 목록]에서 [열 커플링 (SIM)]을 켜고 다시 실행하세요.";
                if (Couplings.Count == 0 && File.Exists(note))
                    return "이 결과를 만들 때 열 커플링 단계가 끝나지 않았습니다.\n" + File.ReadAllText(note, Encoding.UTF8) + "\n\n결과 폴더의 coupling_report에 기록이 있습니다.";
                if (!File.Exists(Path.Combine(Folder, FolderName, Afm + ".couplings")))
                    return "이 결과에는 열 커플링 정보가 없습니다. 열 커플링을 끄고 실행했거나 그 단계가 끝나지 않았습니다." + Again;
                var bonds = Couplings.Where(c => c.Bond).ToList();
                if (bonds.Any(c => c.Made))
                    return "이 결과는 1.9.0 이하에서 만들어 접촉 종류를 지정할 수 없습니다." + Again;
                const string Gap = "\n\n원본 CAD에서 5 mm 넘게 떨어져 있거나 마주 보는 면이 나란하지 않으면 찾지 못합니다. 결과 폴더의 coupling_report에 기록이 있습니다.";
                if (bonds.Count == 0)
                    return "볼트 없이 맞닿은 면을 찾지 못했습니다. 찾은 접촉은 볼트 " + Couplings.Count + "곳입니다." + Gap;
                return "볼트 없이 맞닿은 면 " + bonds.Count + "곳을 찾았지만 SIM에 요소 그룹을 만들지 못했습니다.\n" +
                       String.Join("\n", bonds.Take(5).Select(c => c.Primary + " / " + c.Secondary + ": " + c.Shown + ", " + c.Note)) + (bonds.Count > 5 ? "\n..." : "");
            }
        }

        void ReadCouplings(string views)
        {
            string list = Path.Combine(views, Afm + ".couplings");
            if (!File.Exists(list))
                return;
            Couplings.AddRange(Coupling.Read(list));
            // Results of 1.18.3 and before have such pairs.
            var boards = new HashSet<string>(BoardNames, StringComparer.OrdinalIgnoreCase);
            foreach (Coupling coupling in Couplings)
                coupling.TwoBoards = boards.Contains(coupling.Primary) && boards.Contains(coupling.Secondary);
            foreach (Coupling coupling in Couplings.Where(c => c.Drawn))
            {
                string file = Path.Combine(views, Afm + "." + coupling.Pair + ".view");
                Shape shape = File.Exists(file) ? Shape.Read(file) : null;
                if (shape == null || shape.Triangles == 0)
                    continue;
                // The elements were read in AFM coordinates.
                var place = new Place { Id = Places.Count + 1, Name = coupling.Name, Part = "", Fem = "", State = "커플링", Coupling = coupling,
                                        Visible = false, Matrix = new double[] { 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0 } };
                place.Take(shape);
                Places.Add(place);
            }
        }

        /// <summary>Tells every placement apart, also equal parts with the same location text.</summary>
        public string Key(Place place)
        {
            if (keys == null)
            {
                keys = new Dictionary<Place, string>();
                foreach (var twins in Places.Where(p => p.Mapped).GroupBy(Location))
                {
                    int n = 0;
                    foreach (Place p in twins)
                        keys[p] = twins.Count() == 1 ? twins.Key : twins.Key + " #" + ++n;
                }
            }
            return keys[place];
        }
        Dictionary<Place, string> keys;

        /// <summary>Short unique name of a component: FPGA1, FPGA2 for the placements of FPGA_i.fem.</summary>
        public string Label(Place place)
        {
            if (labels == null)
            {
                labels = new Dictionary<Place, string>();
                var used = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                foreach (var twins in Places.Where(p => p.Mapped).GroupBy(p => p.Fem, StringComparer.OrdinalIgnoreCase))
                {
                    string stem = Engine.PartStem(twins.Key);
                    // U1 stays U1, and more of them are U1_1 and U1_2.
                    bool digit = Char.IsDigit(stem[stem.Length - 1]), one = twins.Count() == 1;
                    int n = 0;
                    foreach (Place p in twins)
                    {
                        string plain = digit && one ? stem : stem + (digit ? "_" : "") + ++n, name = plain;
                        for (int i = 2; !used.Add(name); i++)
                            name = plain + "_" + i;
                        labels[p] = name;
                    }
                }
            }
            return labels[place];
        }
        Dictionary<Place, string> labels;

        /// <summary>Where the component is in the CAD assembly, such as "PCB_ASSY / FPGA".</summary>
        public string Location(Place place)
        {
            string text = place.Name;
            // Every parent was written before its children, and the number is the line.
            while (place.Parent > 0)
            {
                place = Places[place.Parent - 1];
                text = place.Name + " / " + text;
            }
            return text;
        }

        public string Summary
        {
            get
            {
                int missing = Places.Count(p => p.Missing), suppressed = Places.Count(p => p.State == "억제"), skipped = Places.Count(p => p.State == "제외");
                return "FEM " + Places.Where(p => p.Mapped).Select(p => p.Fem).Distinct(StringComparer.OrdinalIgnoreCase).Count() + "개, 배치 " +
                       Places.Count(p => p.Mapped) + "개" + (missing == 0 ? "" : ", AFM에 없는 부품 배치 " + missing + "개") +
                       (skipped == 0 ? "" : ", 제외 " + skipped + "개") + (suppressed == 0 ? "" : ", 억제 " + suppressed + "개") +
                       (Couplings.Count == 0 ? "" : ", 열 커플링 " + Couplings.Count(c => c.Made) + "개" + (Couplings.Any(c => c.Open) ? ", 종류 미지정 접촉 " + Couplings.Count(c => c.Open) + "개" : ""));
            }
        }
    }

    static class PlaceMath
    {
        /// <summary>Exact limits in AFM coordinates: low x, y, z, high x, y, z.</summary>
        public static double[] Box(this Place p)
        {
            var box = new[] { 1e30, 1e30, 1e30, -1e30, -1e30, -1e30 };
            foreach (var group in p.Shape.Groups)
                for (int i = 0; i < group.Value.Length; i += 3)
                {
                    double[] w = p.World(group.Value[i], group.Value[i + 1], group.Value[i + 2]);
                    for (int k = 0; k < 3; k++)
                    {
                        box[k] = Math.Min(box[k], w[k]);
                        box[k + 3] = Math.Max(box[k + 3], w[k]);
                    }
                }
            return box;
        }
        public static void Take(this Place p, Shape s)
        {
            p.Shape = s;
            p.Center = p.World((s.Low[0] + s.High[0]) / 2, (s.Low[1] + s.High[1]) / 2, (s.Low[2] + s.High[2]) / 2);
        }
        public static double[] World(this Place p, double x, double y, double z)
        {
            double[] m = p.Matrix;
            return new[] { m[0] * x + m[1] * y + m[2] * z + m[3], m[4] * x + m[5] * y + m[6] * z + m[7], m[8] * x + m[9] * y + m[10] * z + m[11] };
        }
    }
}
