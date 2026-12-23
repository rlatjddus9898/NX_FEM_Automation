using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Reflection;

namespace PanelCore
{
class Record37
{
    public int Id, Holes, Blends, Texts, Flags;
    public string Prefix, Name, Message, Status, Source;
    internal string OriginalPrefix;
    internal Record37 WithOriginal(Record37 original)
    {
        var copy=(Record37)MemberwiseClone();
        copy.OriginalPrefix=original.Prefix;
        copy.Flags|=1;
        return copy;
    }
    public string Label
    {
        get {
            switch (Status)
            {
            case "ok":
                return "처리 완료";
            case "working":
                return "처리 중";
            case "partial":
                return "일부 처리";
            case "preview":
                return "";
            case "unchanged":
                return "변경 없음";
            case "error":
                return "실패";
            case "stopped":
                return "중지";
            case "excluded":
                return "제외";
            case "empty":
                return "빈 부품";
            case "container":
                return (Message ?? "").StartsWith("미선택",StringComparison.Ordinal) ? "미선택" : "조립품";
            case "missing":
                return "파일 누락";
            case "pending":
                return "대기";
            default:
                return PartRow37.DisplayStatus(Status);
            }
        }
    }
    public override string ToString()
    {
        return Id + "    " + Name + (Label.Length==0 ? "" : "   ·   " + Label);
    }
}

// Read only complete LF-terminated records. Working and final rows with the
// same number refer to one part. A writer never overwrites published buffers.
// Per-input references to the most recent scan. No geometry arrays, output
// paths or FEM permissions are retained here. The full source path is stable
// when a subset run renumbers the review entries or omits a sibling.
sealed class SourceViews37
{
    readonly Dictionary<string,Record37> parts = new Dictionary<string,Record37>(StringComparer.OrdinalIgnoreCase);
    internal void Refresh(string path, Action<string> log)
    {
        parts.Clear();
        if (!File.Exists(path)) return;
        try
        {
            var scan = new Index37(path);
            scan.Refresh();
            if (!scan.Preview) return;
            foreach (var part in scan.Parts)
            {
                if ((part.Flags & 1)==0 || String.IsNullOrEmpty(part.Source)) continue;
                parts[part.Source] = new Record37 { Id=part.Id, Source=part.Source, Name=part.Name,
                    Prefix=part.Prefix, Status="preview", Message="", Flags=1 };
            }
        }
        catch (Exception ex) { log("원본 형상 목록 확인 필요 · "+ex.Message); }
    }
    internal Record37 Resolve(PartRow37 row, Record37 current)
    {
        string source=row.Prototype.Source;
        if (String.IsNullOrEmpty(source)) return null;
        if (current!=null && !String.Equals(current.Source,source,StringComparison.OrdinalIgnoreCase))
            current=null;
        if (current!=null && (current.Flags&1)!=0 && File.Exists(current.Prefix+".a")) return current;
        Record37 original;
        if (!parts.TryGetValue(source,out original) || !File.Exists(original.Prefix+".a")) return current;
        if (current==null || (current.Status=="container" && (current.Flags&6)==0)) return original;
        return current.WithOriginal(original);
    }
}

class Index37
{
    public readonly string FileName;
    public readonly List<Record37> Parts = new List<Record37>();
    public bool Preview, Ended;
    long offset;
    public Index37(string file)
    {
        FileName = Path.GetFullPath(file);
    }
    public bool Refresh()
    {
        bool changed = false;
        using (var f = new FileStream(FileName, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
        {
            if (f.Length < offset || f.Length > 256L * 1024 * 1024)
                throw new InvalidDataException("비교 목록의 크기가 잘못되었습니다.");
            f.Position = offset;
            using (var line = new MemoryStream())
            {
                int c;
                while ((c = f.ReadByte()) >= 0)
                {
                    if (c != 10)
                    {
                        if (line.Length > 6001)
                            throw new InvalidDataException("비교 행 길이 오류");
                        line.WriteByte((byte)c);
                        continue;
                    }
                    string text = Encoding.UTF8.GetString(line.GetBuffer(), 0, (int)line.Length).TrimEnd(new[] { '\r' });
                    line.SetLength(0);
                    if (offset == 0)
                    {
                        text = text.TrimStart(new[] { '\uFEFF' });
                        if (text != "NXCM1\t0" && text != "NXCM1\t1")
                            throw new InvalidDataException("NX ASSY 비교 파일이 아닙니다.");
                        Preview = text.EndsWith("1");
                    }
                    else if (text.StartsWith("END\t"))
                        Ended = true;
                    else
                    {
                        string[] a = text.Split(new[] { '\t' });
                        if (a.Length != 9 || Ended)
                            throw new InvalidDataException("비교 행 형식 오류");
                        int n = Int32.Parse(a[0]);
                        if (n < 1 || n > Parts.Count + 1 || n < Parts.Count)
                            throw new InvalidDataException("부품 번호 오류");
                        var rec =
                            new Record37 { Id = n,
                                           Status = a[1],
                                           Holes = Int32.Parse(a[2]),
                                           Blends = Int32.Parse(a[3]),
                                           Texts = Int32.Parse(a[4]),
                                           Flags = Int32.Parse(a[5]),
                                           Name = a[6],
                                           Message = a[7],
                                           Source = a[8],
                                           Prefix = Path.Combine(Path.GetDirectoryName(FileName), n.ToString("D8")) };
                        if (n > Parts.Count)
                            Parts.Add(rec);
                        else
                            Parts[n - 1] = rec;
                        changed = true;
                    }
                    offset = f.Position;
                }
            }
        }
        if (offset == 0 && new FileInfo(FileName).Length > 8)
            throw new InvalidDataException("NXCM1 헤더가 없습니다.");
        return changed;
    }
    public static string Example(string root = null)
    {
        string folder = Flow.Fresh(root ?? Path.GetTempPath(), "PanelLab_Example");
        using (var r = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream(
                   "Example37.txt"))) foreach (string name in new[] { "review.nxcmp", "00000001.a", "00000001.b",
                                                                      "00000001.c", "00000001.d" })
            File.WriteAllBytes(Path.Combine(folder, name), Convert.FromBase64String(r.ReadLine()));
        return Path.Combine(folder, "review.nxcmp");
    }
}

struct Mark37
{
    public int Kind, State;
    public float Size, X, Y, Z;
    public static readonly string[] Kinds = { "",           "홀",         "블렌드",    "음각",
                                              "카운터싱크", "카운터보어", "돌출 단차", "오목 단차" };
    public static readonly string[] States = { "", "처리", "후보", "실패", "취소" };
    public override string ToString()
    {
        return Kinds[Kind] + "  " + Size.ToString("0.###") + " mm   ·   " + States[State];
    }
}
class Scene37
{
    public float[] Before, After;
    public Mark37[] Marks = new Mark37[0];
    public string Problem = "";
    public Record37 Item;
    public int Levels;
    static float Number(float f)
    {
        if (Single.IsNaN(f) || Math.Abs(f) > 1e8)
            throw new InvalidDataException("비교 좌표 범위 오류");
        return f;
    }
    static float[] Surface(string path)
    {
        using (var f = File.OpenRead(path))
        {
            if (f.Length == 0 || f.Length % 36 != 0 || f.Length > 150000 * 36)
                throw new InvalidDataException("삼각형 데이터 오류");
            var bytes = new BinaryReader(f).ReadBytes((int)f.Length);
            if (bytes.Length != f.Length)
                throw new EndOfStreamException();
            float[] a = new float[bytes.Length / 4];
            Buffer.BlockCopy(bytes, 0, a, 0, bytes.Length);
            foreach (float v in a)
                Number(v);
            return a;
        }
    }
    void Positions(string path)
    {
        using (var f = File.OpenRead(path)) using (var r = new BinaryReader(f))
        {
            if (f.Length % 48 != 0 || f.Length > 48000000)
                throw new InvalidDataException("변경 위치 크기 오류");
            var changes = new Mark37[f.Length / 48];
            int levels = 0;
            for (int i = 0; i < changes.Length; i++)
            {
                var m =
                    new Mark37 { Kind = r.ReadInt32(),       State = r.ReadInt32(),      Size = Number(r.ReadSingle()),
                                 X = Number(r.ReadSingle()), Y = Number(r.ReadSingle()), Z = Number(r.ReadSingle()) };
                if (m.Kind < 1 || m.Kind > 7 || m.State < 1 || m.State > 4 || m.Size < 0)
                    throw new InvalidDataException("변경 위치 형식 오류");
                for (int k = 0; k < 6; k++)
                    Number(r.ReadSingle());
                if (m.Kind >= 6 && m.State <= 2)
                    levels++;
                changes[i] = m;
            }
            Levels = levels;
            Marks = changes;
        }
    }
    public Scene37(Record37 rec, bool preview, Scene37 previous, bool loadMarks = true)
    {
        Item = rec;
        int flags = rec.Flags;
        try
        {
            if ((flags & 1) != 0)
            {
                string source = rec.OriginalPrefix ?? rec.Prefix;
                Before = previous != null && (previous.Item.OriginalPrefix ?? previous.Item.Prefix)==source && previous.Before!=null
                             ? previous.Before : Surface(source + ".a");
            }
        }
        catch (Exception e)
        {
            Problem += "원본 표시 오류 · " + e.Message + "  ";
        }
        try
        {
            if (!preview && rec.Status != "working" && rec.Status != "preview")
            {
                if ((flags & 2) != 0)
                    After = Surface(rec.Prefix + ".b");
                else if ((flags & 4) != 0 && rec.Status == "unchanged")
                    After = Before;
            }
        }
        catch (Exception e)
        {
            Problem += "결과 표시 오류 · " + e.Message + "  ";
        }
        try
        {
            if (loadMarks && (flags & 8) != 0)
                Positions(rec.Prefix + (rec.Status == "working" ? ".d" : ".c"));
        }
        catch (Exception e)
        {
            Problem += "위치 표시 오류 · " + e.Message;
        }
    }
}
}
