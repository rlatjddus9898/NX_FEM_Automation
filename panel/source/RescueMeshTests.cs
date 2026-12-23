using System;
using System.Globalization;
using System.IO;
using System.Linq;

namespace PanelCore
{
internal static class RescueMeshTests
{
    static int[] ReadInts(StreamReader reader, int n)
    {
        string row = reader.ReadLine();
        Tests.Assert(row.Length == n * 10, "UNV 정수 레코드 길이");
        return Enumerable.Range(0,n).Select(i => int.Parse(row.Substring(i*10,10), CultureInfo.InvariantCulture)).ToArray();
    }
    static double Number(string field)
    {
        return double.Parse(field.Replace('D','E'), CultureInfo.InvariantCulture);
    }
    static void Check(string file, Net n)
    {
        using (var r = File.OpenText(file))
        {
            Action<int> begin = code => Tests.Assert(r.ReadLine().Trim() == "-1" &&
                int.Parse(r.ReadLine(), CultureInfo.InvariantCulture) == code, "UNV 데이터셋 " + code);
            Action end = () => Tests.Assert(r.ReadLine().Trim() == "-1", "UNV 데이터셋 끝");
            begin(164);
            Tests.Assert(r.ReadLine().Substring(0,10).Trim() == "5" && Number(r.ReadLine().Substring(0,25)) == 1000 &&
                         Number(r.ReadLine()) == 0, "UNV mm");
            end();
            begin(2411);
            for (int i = 1; i <= n.Count; ++i)
            {
                Tests.Assert(ReadInts(r,4)[0] == i, "UNV 절점 번호");
                string row = r.ReadLine();
                P p = new P(Number(row.Substring(0,25)), Number(row.Substring(25,25)), Number(row.Substring(50,25)));
                Tests.Assert(row.Length == 75 && (n.Position(i)-p).Len < 1e-9, "UNV 절점 좌표");
            }
            end();
            begin(2412);
            int id = 0;
            for (int layer = 0; layer < n.L+2; ++layer)
                foreach (int[] quad in n.quads)
                {
                    int[] header = ReadInts(r,6);
                    int[] links = n.Cell(quad,layer);
                    Tests.Assert(header[0] == ++id && header[1] == (layer < n.L ? 115 : 94) && header[2] == 0 &&
                                 header[3] == 0 && header[5] == links.Length && links.SequenceEqual(ReadInts(r,links.Length)),
                                 "UNV 요소 번호와 절점 순서");
                }
            end();
            begin(2467);
            id = 0;
            foreach (string name in new[] {"PANEL_CORE","PANEL_LOWER","PANEL_UPPER"})
            {
                int count = n.quads.Count * (id == 0 ? n.L : 1);
                Tests.Assert(ReadInts(r,8)[7] == count && r.ReadLine().Trim() == name, "UNV 그룹 명칭과 크기");
                for (int i = 0; i < count; i += 2)
                {
                    var members = ReadInts(r,Math.Min(count-i,2)*4);
                    for (int j = 0; j < members.Length; j += 4)
                        Tests.Assert(members[j] == 8 && members[j+1] == ++id, "UNV 그룹 요소");
                }
            }
            end();
            Tests.Assert(r.EndOfStream, "메시 전용 UNV");
        }
    }
    public static void Run(string folder, Action<string> log)
    {
        string run = Directory.CreateDirectory(Path.Combine(folder,"rescue")).FullName;
        var panel = Fixtures.Make(8);
        panel.zones[0][0] = Ring.Rect(400,340,800,680);
        var n = Net.Build(panel,new Settings(),delegate {},true);
        Tests.Assert(n.quads.Count * n.L == 1360, "UNV 코어 1360개");
        Thermal.ExportMesh(n,run);
        string file = RescueMesh.Write(run);
        Tests.Refuse(() => RescueMesh.Write(run));
        Check(file,n);
        string bad = Directory.CreateDirectory(Path.Combine(run,"invalid")).FullName;
        Thermal.ExportMesh(n,bad);
        string path = Path.Combine(bad,"core.csv");
        string[] lines = File.ReadAllLines(path);
        lines[0] = "1,1,1,3,4,5,6,7,8";
        File.WriteAllLines(path,lines);
        Tests.Refuse(() => RescueMesh.Write(bad));
        Tests.Assert(!File.Exists(Path.Combine(bad,"panel_mesh.unv")), "부분 UNV 등록 차단");
        log("PASS  UNV 메시 · 회전 패널 HEXA8 1360 / QUAD4 2720 · 좌표, 연결, 그룹 및 기존 파일 보호");
    }
}
}
