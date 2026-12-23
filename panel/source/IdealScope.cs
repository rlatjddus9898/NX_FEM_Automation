using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace PanelCore
{
// Snapshot the actual occurrences before the first live comparison rebuilds
// the tree. A null Parts list is reserved for an explicitly chosen input root.
sealed class IdealScope37
{
    internal readonly Job Owner;
    internal readonly string[] Parts;
    internal readonly string[] Missing;
    IdealScope37(Job owner, string[] parts, List<string> missing = null)
    {
        Owner = owner; Parts = parts;
        Missing = missing == null ? new string[0] : missing.ToArray();
    }

    internal sealed class Pick
    {
        internal readonly Job Owner;
        internal readonly PartRow37 Child;
        internal readonly string Key;
        internal Pick(Job job, PartRow37 child,string key="") { Owner = job; Child = child; Key=key; }
    }

    // A container has no geometry to idealize. Expand only confirmed
    // containers. Choosing a real solid never implicitly selects siblings.
    static IEnumerable<Pick> Expand(Job job, List<Pick> picks)
    {
        var hidden=PartTree37.Hidden(job);
        var pending=new Queue<Pick>(picks);
        var visited=new HashSet<PartRow37>();
        while(pending.Count>0)
        {
            var pick=pending.Dequeue();
            var row=pick.Child.Prototype;
            if (!row.Status.StartsWith("하위 부품만 처리",StringComparison.Ordinal))
            {
                yield return pick;
                continue;
            }
            if(hidden.Count==0 && !visited.Add(row)) continue;
            foreach(var item in PartTree37.VisibleChildren(row,pick.Key,hidden))
            {
                var child=item.Value;
                if (child.Status.Contains("순환") || child.Prototype.Status.StartsWith("제외",StringComparison.Ordinal) ||
                    child.Prototype.Status.StartsWith("참조 미해결",StringComparison.Ordinal)) continue;
                pending.Enqueue(new Pick(job,child,item.Key));
            }
        }
    }
    internal static List<IdealScope37> Plan(IList<Job> jobs, bool all, IEnumerable<Pick> checks, Pick focus)
    {
        var result = new List<IdealScope37>();
        if (all)
        {
            foreach (var j in jobs.Where(j=>!j.Direct)) result.Add(new IdealScope37(j,null));
        }
        else
        {
            var picks = checks.ToList();
            if (picks.Count == 0 && focus != null) picks.Add(focus);
            if (picks.Any(p=>p == null || p.Owner == null || !jobs.Contains(p.Owner)))
                throw new InvalidOperationException("목록에서 원본 PRT를 다시 선택하세요.");
            foreach (var job in jobs.Where(j=>!j.Direct))
            {
                var selected = picks.Where(p=>p.Owner == job).ToList();
                if (selected.Count == 0) continue;
                if (selected.Any(p=>p.Child == null))
                {
                    result.Add(new IdealScope37(job,null));
                    continue;
                }
                var paths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                var missing = new List<string>();
                foreach (var pick in Expand(job,selected))
                {
                    var row = pick.Child;
                    string path = row.Prototype.Source;
                    // A Shift range can include an unresolved child. Never let
                    // its empty path turn an explicit selection into "all".
                    if ((String.IsNullOrWhiteSpace(path) &&
                         (row.Status.StartsWith("하위 파일 없음",StringComparison.Ordinal) ||
                          row.Status.StartsWith("참조 미해결",StringComparison.Ordinal) &&
                          row.Note.Contains("정확히 일치하는 PRT를 찾지 못함"))) ||
                        (!String.IsNullOrWhiteSpace(path) && Path.IsPathRooted(path) &&
                         path.EndsWith(".prt",StringComparison.OrdinalIgnoreCase) &&
                         !File.Exists(path) && !Directory.Exists(path) &&
                         !String.Equals(Path.GetFullPath(path),job.Source,StringComparison.OrdinalIgnoreCase)))
                    {
                        missing.Add(row.Name);
                        continue;
                    }
                    if (String.IsNullOrWhiteSpace(path) || !Path.IsPathRooted(path) ||
                        !path.EndsWith(".prt", StringComparison.OrdinalIgnoreCase) || !File.Exists(path) ||
                        row.Status.Contains("순환") || String.Equals(Path.GetFullPath(path),job.Source,StringComparison.OrdinalIgnoreCase))
                        throw new InvalidOperationException("선택한 하위 PRT 경로를 확인하세요. F5로 목록을 갱신할 수 있습니다.  " + row.Name);
                    paths.Add(Path.GetFullPath(path));
                }
                if (paths.Count==0)
                    throw new InvalidOperationException("선택한 범위에 처리 가능한 하위 PRT가 없습니다. F5로 목록을 갱신하세요.  " +
                                                        String.Join(" · ",missing.ToArray()));
                result.Add(new IdealScope37(job,paths.OrderBy(x=>x,StringComparer.OrdinalIgnoreCase).ToArray(),missing));
            }
        }
        if (result.Count == 0)
            throw new InvalidOperationException("이상화할 원본 PRT를 선택하세요. 직접 연 I_PRT는 FEM 생성 대상입니다.");
        return result;
    }
}
partial class Home
{
    static IdealScope37.Pick IdealPick37(TreeNode node)
    {
        var b = node == null ? null : node.Tag as Branch37;
        if (b == null || b.Job == null || (b.Key != "" && b.Part == null)) return null;
        return new IdealScope37.Pick(b.Job, b.Key == "" ? null : b.Part,b.Key);
    }
    void StartIdeal37(bool all)
    {
        if (busy) return;
        try
        {
            var plan = IdealScope37.Plan(data.Jobs, all, checks37.Select(IdealPick37), IdealPick37(inputs.SelectedNode));
            if (!EnsureRunner37()) return;
            s.CheckCad();
            // Clear stale root checks too. Child nodes are recreated on
            // refresh, but the root TreeNode itself is reused.
            CheckRoots37(false);
            showIdealOptions = false;
            string operation = all ? "전체 이상화" : "선택 이상화";
            foreach (var item in plan)
            {
                if (item.Missing.Length>0)
                    Log("파일이 없는 하위 PRT 건너뜀 · "+String.Join(" | ",item.Missing));
                Log(operation + " · " + item.Owner.Source + " · " +
                    (item.Parts == null ? "원본과 처리 가능한 하위 PRT 전체" : String.Join(" | ",item.Parts)));
            }
            Batch("cad", plan.Select(p=>p.Owner).ToList(), plan.ToDictionary(p=>p.Owner,p=>p.Parts), operation, all);
        }
        catch (Exception ex) { DeskFailure(ex.Message); }
    }
}
}
