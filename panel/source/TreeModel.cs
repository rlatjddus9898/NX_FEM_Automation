using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;

namespace PanelCore
{
// One entry per NX assembly occurrence, including suppressed and unresolved
// references. Duplicate occurrences share a prototype, never a display key.
sealed class PartRow37
{
    internal int Id, Parent, First;
    internal string Source = "", File = "", Instance = "", Status = "", Output = "", Report = "", Note = "";
    internal readonly List<PartRow37> Children = new List<PartRow37>();
    internal string Stage = "", StageNote = "", Comparison = "";
    internal bool Restored;
    // Keep the CSV state intact for selection, validation and troubleshooting.
    // The input tree needs no "preview" badge on every readable part.
    internal static string DisplayStatus(string status)
    {
        if (String.IsNullOrWhiteSpace(status)) return "";
        if (status=="미리보기" || status=="preview") return "";
        if (status=="하위 부품만 처리") return "하위 조립품";
        if (status.StartsWith("미리보기 · ",StringComparison.Ordinal)) return status.Substring("미리보기 · ".Length);
        return status;
    }
    internal string Detail
    {
        get {
            bool repeat = String.Equals(ComponentName.Key(Instance),ComponentName.Key(Name),
                                        StringComparison.OrdinalIgnoreCase);
            string occurrence = repeat || String.IsNullOrWhiteSpace(Instance) ? "" : "  ["+Instance+"]";
            return occurrence + (Label.Length==0 ? "" : "  ·  "+Label);
        }
    }
    internal string DisplayNote
    {
        get {
            if (Note.Contains("미리보기 후보 ") && (String.IsNullOrEmpty(Status) || Status.StartsWith("미리보기",StringComparison.Ordinal))) return "";
            return Note;
        }
    }
    internal static PartRow37 FromRecord(Record37 item)
    {
        return new PartRow37 { Id=item.Id+1, Parent=1, Source=item.Source ?? "", File=item.Name ?? "",
                               Status=item.Label, Note=item.Message ?? "" };
    }
    internal string Label
    {
        get {
            string stage = Prototype.Stage;
            string state = DisplayStatus(Status);
            if (stage.Length == 0) return state;
            if (stage == "제외" || stage.StartsWith("제외 · ", StringComparison.Ordinal))
                stage = "분할 " + stage;
            if (state.Length != 0 && (Original != null || state.Contains("억제") || state.Contains("일부")))
                return state + " · " + stage;
            return stage;
        }
    }
    internal PartRow37 Original;
    internal PartRow37 Prototype { get { return Original ?? this; } }
    // An assembly with exactly one verified child can start FEM directly.
    // Its child's boundary still belongs only on that child's comparison.
    internal string ComparisonOutput(Job job)
    {
        if (!String.IsNullOrEmpty(Output)) return Output;
        return Children.Count == 0 && Parent == 0 && job.CanGenerate &&
               String.Equals(Source, job.Source, StringComparison.OrdinalIgnoreCase)
               ? job.Ideal : "";
    }
    internal string Name
    {
        get {
            string f = Source.Length == 0 ? File : Source;
            int pos = Math.Max(f.LastIndexOf('/'), f.LastIndexOf('\\'));
            if (f.Length == 0) return Instance.Length==0 ? "이름 없음" : Instance;
            return f.Substring(pos + 1);
        }
    }
    internal string Key(string parentKey)
    {
        string text = parentKey + "\t" + Id + "\t" + Source + "\t" + File + "\t" + Instance;
        using (var h = System.Security.Cryptography.SHA256.Create())
            return Convert.ToBase64String(h.ComputeHash(Encoding.UTF8.GetBytes(text)));
    }
    internal int Find(IList<Record37> items)
    {
        string source=Prototype.Source;
        if (source.Length > 0)
            for (int i = 0; i < items.Count; i++)
                if (String.Equals(source, items[i].Source, StringComparison.OrdinalIgnoreCase))
                    return i;
        return -1;
    }
}
static class PartTree37
{
    // PartBatch.safe_cell strips newlines before writing UTF-8 CSV. Quoted
    // commas and escaped quotes in instance names and messages must survive.
    internal static string[] Fields(string line)
    {
        var fields = new List<string>();
        var field = new StringBuilder();
        bool quoted = false;
        for (int i = 0; i < line.Length; i++)
        {
            char c = line[i];
            if (c == '"')
            {
                if (quoted && i + 1 < line.Length && line[i + 1] == '"') { field.Append('"'); i++; }
                else quoted = !quoted;
            }
            else if (!quoted && c == ',') { fields.Add(field.ToString()); field.Length = 0; }
            else field.Append(c);
        }
        if (quoted) return new string[0];
        fields.Add(field.ToString());
        return fields.ToArray();
    }
    internal static PartRow37 Read(string src, string summary, string comparison)
    {
        var root = new PartRow37 { Id = 1, Source = src };
        if (File.Exists(summary) && String.Equals(Path.GetFileName(summary), "summary.csv",
                                                  StringComparison.OrdinalIgnoreCase))
        {
            var byId = new Dictionary<int, PartRow37> { { 1, root } };
            // Reparent only after the full read. The writer may finish child
            // or duplicate occurrences before the owning assembly.
            using (var stream = new FileStream(summary, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
            using (var file = new StreamReader(stream, Encoding.UTF8))
            {
                string line;
                while ((line = file.ReadLine()) != null)
                {
                    string[] f = Fields(line);
                    int id, parent, first;
                    if (f.Length < 17 || !int.TryParse(f[0], out id) || id <= 0) continue;
                    int.TryParse(f[1], out parent);
                    int.TryParse(f[10], out first);
                    if (id == 1)
                    {
                        if (!String.Equals(src, f[8], StringComparison.OrdinalIgnoreCase))
                            throw new InvalidDataException("조립품 목록의 원본 경로가 다릅니다.");
                        root.Status = f[9];
                        root.Note = f[16];
                        root.Output = f[14];
                        root.Report = f[15];
                        continue;
                    }
                    byId[id] = new PartRow37 {
                        Id = id, Parent = parent, First = first, Source = f[8], File = f[6] != "" ? f[6] : f[4],
                        Instance = f[5],
                        Status = f[9] + (f[7] == "억제" ? " · 억제" : ""),
                        Output = f[14], Report = f[15], Note = f[16]
                    };
                }
            }
            foreach (var entry in byId.Values.OrderBy(x => x.Id))
            {
                if (entry == root) continue;
                PartRow37 parent;
                if (entry.Parent >= entry.Id || !byId.TryGetValue(entry.Parent, out parent)) parent = root;
                parent.Children.Add(entry);
                PartRow37 first;
                if (entry.First < entry.Id && byId.TryGetValue(entry.First, out first) &&
                    entry.Source.Length > 0 && String.Equals(entry.Source, first.Source, StringComparison.OrdinalIgnoreCase))
                    entry.Original = first;
            }
        }
        if (root.Children.Count == 0 && !File.Exists(summary) && File.Exists(comparison))
        {
            // Old or moved review folders may contain only a flat NXCM1
            // index. List all known files without inventing subassembly edges.
            var index = new Index37(comparison);
            index.Refresh();
            foreach (var r in index.Parts)
                if (!String.Equals(src, r.Source, StringComparison.OrdinalIgnoreCase))
                    root.Children.Add(PartRow37.FromRecord(r));
        }
        return root;
    }
    // Link verification to both paths, never to the basename or the order
    // of the two CSV files. The journal may finish in another order.
    internal static void ReadStage(string stage, IDictionary<string,PartRow37> bySource)
    {
        if (!File.Exists(stage)) return;
        foreach (var line in File.ReadLines(stage, Encoding.UTF8))
        {
            string[] fields = Fields(line);
            PartRow37 part;
            if (fields.Length < 6 || !bySource.TryGetValue(fields[0], out part) || part.Output == "" ||
                !String.Equals(fields[1], part.Output, StringComparison.OrdinalIgnoreCase)) continue;
            part.Stage = fields[2] + (fields[3] == "" ? "" : " · " + fields[3] + "영역");
            part.StageNote = fields[5];
        }
        foreach (var part in bySource.Values)
            if (part.Output != "" && part.Stage == "") part.Stage = "검증 대기";
    }
    internal static HashSet<string> Hidden(Job j)
    {
        return new HashSet<string>((j.HiddenParts ?? "").Split(new[] { ',' }, StringSplitOptions.RemoveEmptyEntries));
    }
    internal static bool SkipInTree(PartRow37 part)
    {
        if (ComponentName.HardwareOnly(part.Name)) return true;
        // A missing file can be recorded with its original leaf as its
        // source in older NXCM1 indexes. Use the recorded lookup result,
        // never File.Exists on a moved comparison or an offline drive.
        string state = part.Status.Split('·')[0].Replace(" ","");
        switch (state)
        {
        case "하위파일없음": case "파일없음": case "파일누락":
        case "참조안됨": case "참조미해결": case "미참조":
        case "missing": case "absent":
            return true;
        }
        // A custom exclusion may match a fastener whose NX occurrence is
        // only a vendor ID. Preserve loaded structural parts and children.
        return part.Source.Length==0 && (state=="제외" || state=="excluded") &&
            (ComponentName.HardwareOnly(part.Name+" "+part.Instance) ||
             part.Note.Contains("파일명 제외어 일치") || part.Note.Contains("정확히 일치하는 PRT를 찾지 못함"));
    }
    // Keep the complete ledger for I_PRT ownership, review indices and
    // assembly diagnostics. Keys follow the real occurrence path.
    internal static IEnumerable<KeyValuePair<string, PartRow37>> VisibleChildren(
        PartRow37 owner, string parentKey, HashSet<string> hidden, HashSet<PartRow37> skipped = null)
    {
        foreach (var item in owner.Prototype.Children)
        {
            string key = item.Key(parentKey);
            if (hidden.Contains(key)) continue;
            // A generated result or the owner cannot be an extra direct
            // occurrence in old ledgers. Compare full paths, never suffixes.
            if (item.Source.Length>0 &&
                (String.Equals(item.Source,owner.Prototype.Source,StringComparison.OrdinalIgnoreCase) ||
                 String.Equals(item.Source,owner.Prototype.Output,StringComparison.OrdinalIgnoreCase))) continue;
            var part = item.Prototype;
            if (SkipInTree(part))
            {
                // A hidden hardware subassembly can still reference a visible
                // structural part. Retain the original key for manual deletion.
                if (part.Children.Count == 0 || item.Status.Contains("순환")) continue;
                if (skipped == null) skipped = new HashSet<PartRow37>();
                if (!skipped.Add(part)) continue;
                foreach (var child in VisibleChildren(part, key, hidden, skipped))
                    yield return child;
                skipped.Remove(part);
                continue;
            }
            yield return new KeyValuePair<string, PartRow37>(key, item);
        }
    }
    // One atomic jobs.xml update, including child-only changes. Never call a
    // filesystem delete, shell recycle, or NX edit from this list operation.
    internal static void Apply(DataStore data, HashSet<Job> drop, Dictionary<Job,HashSet<string>> hides)
    {
        var previous = data.Jobs;
        var backup = hides.Keys.ToDictionary(x => x, x => x.HiddenParts);
        try
        {
            data.Jobs = previous.Where(j => !drop.Contains(j)).ToList();
            foreach (var pair in hides)
                pair.Key.HiddenParts = String.Join(",", pair.Value.ToArray());
            data.Save();
        }
        catch
        {
            data.Jobs = previous;
            foreach (var pair in backup) pair.Key.HiddenParts = pair.Value;
            throw;
        }
    }
}
}
