using System;
using System.Globalization;
using System.IO;
using System.Text;

namespace PanelCore
{
// Standalone I-DEAS Universal mesh. No material, physical property,
// CAD association, or interface definitions are inferred here.
internal static class RescueMesh
{
    static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
    static readonly string[] Layers = { "core", "lower", "upper" };

    static string Real(double value)
    {
        if (Double.IsNaN(value) || Double.IsInfinity(value))
            throw new InvalidDataException("UNV 좌표에 유효하지 않은 값이 있습니다.");
        return value.ToString("E16", Inv).Replace("E+0","E+").Replace("E-0","E-").Replace('E','D').PadLeft(25);
    }

    static int Nodes(string folder, TextWriter output)
    {
        int n = 0;
        output.WriteLine("    -1\n  2411");
        foreach (string row in File.ReadLines(Path.Combine(folder, "nodes.csv")))
        {
            string[] a = row.Split(',');
            if (a.Length != 4 || int.Parse(a[0], Inv) != ++n)
                throw new InvalidDataException("UNV 절점 번호 또는 좌표 누락");
            output.WriteLine("{0,10}         1         1        11", n);
            for (int j = 1; j <= 3; ++j) output.Write(Real(double.Parse(a[j], NumberStyles.Float, Inv)));
            output.WriteLine();
        }
        output.WriteLine("    -1");
        return n;
    }

    static void Elements(string folder, TextWriter output, int n)
    {
        int total = 0;
        int[] count = new int[3];
        output.WriteLine("    -1\n  2412");
        // Thermal.WriteMesh emits contiguous labels in this order. Verify
        // the sequence so groups can be streamed without renumbering.
        for (int g = 0; g < Layers.Length; ++g)
        {
            int size = g == 0 ? 8 : 4;
            int[] nodes = new int[size];
            foreach (string row in File.ReadLines(Path.Combine(folder, Layers[g] + ".csv")))
            {
                string[] a = row.Split(',');
                if (a.Length != size + 1 || int.Parse(a[0], Inv) != ++total)
                    throw new InvalidDataException("UNV 요소 번호 또는 연결 누락 · " + Layers[g]);
                output.WriteLine("{0,10}{1,10}         0         0{2,10}{3,10}", total, g == 0 ? 115 : 94, g+1, size);
                for (int i = 0; i < size; ++i)
                {
                    int id = int.Parse(a[i+1], Inv);
                    if (id < 1 || id > n || Array.IndexOf(nodes, id, 0, i) >= 0)
                        throw new InvalidDataException("UNV 연결 절점 오류 · 요소 " + total);
                    nodes[i] = id;
                    output.Write("{0,10}", id);
                }
                output.WriteLine();
                ++count[g];
            }
        }
        if (count[1] == 0 || count[1] != count[2] || count[0] == 0 || count[0] % count[1] != 0)
            throw new InvalidDataException("UNV 코어와 표피 요소 수 불일치");
        output.WriteLine("    -1\n    -1\n  2467");
        int label = 0;
        for (int g = 0; g < Layers.Length; ++g)
        {
            output.WriteLine("{0,10}{1,10}{1,10}{1,10}{1,10}{1,10}{1,10}{2,10}", g+1, 0, count[g]);
            output.WriteLine(("PANEL_" + Layers[g].ToUpperInvariant()).PadRight(40));
            for (int j = 1; j <= count[g]; ++j)
            {
                output.Write("         8{0,10}         0         0", ++label);
                if (j % 2 == 0 || j == count[g]) output.WriteLine();
            }
        }
        output.WriteLine("    -1");
    }

    internal static string Write(string folder)
    {
        string dest = Path.Combine(folder, "panel_mesh.unv");
        string tmp = Path.Combine(folder, Path.GetRandomFileName());
        if (File.Exists(dest)) throw new IOException("기존 UNV를 보호합니다. " + dest);
        var stream = File.Open(tmp, FileMode.CreateNew, FileAccess.Write);
        try
        {
            using (stream)
            using (var output = new StreamWriter(stream, Encoding.ASCII))
            {
                output.NewLine = "\n";
                // Dataset 164 code 5. Divide by these factors to obtain SI units.
                output.WriteLine("    -1\n   164");
                output.WriteLine("         5{0,-20}         1", " MM: mm (mN)");
                output.WriteLine(Real(1000) + Real(1000) + Real(1));
                output.WriteLine(Real(0));
                output.WriteLine("    -1");
                int n = Nodes(folder, output);
                Elements(folder, output, n);
            }
            File.Move(tmp, dest);
            return dest;
        }
        finally { if (File.Exists(tmp)) File.Delete(tmp); }
    }
}
}
