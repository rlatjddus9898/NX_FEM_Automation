using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace PanelCore
{
internal sealed class SweepItem
{
    internal Job Owner, Target;
    internal string Ideal, Source, Comparison, Blocked;
    internal readonly List<SweepItem> Aliases = new List<SweepItem>();
}

// An I_PRT is identified by its full output path. The tree, in contrast,
// represents occurrences, and its saved comparisons are indexed by source.
internal static class SweepCatalog
{
    static readonly StringComparer Paths = StringComparer.OrdinalIgnoreCase;

    static string Part(string file)
    {
        if (String.IsNullOrWhiteSpace(file) || !file.EndsWith(".prt",StringComparison.OrdinalIgnoreCase))
            return "";
        try { return Path.IsPathRooted(file) ? Path.GetFullPath(file) : ""; }
        catch (ArgumentException) { return ""; }
        catch (NotSupportedException) { return ""; }
        catch (PathTooLongException) { return ""; }
    }

    static IEnumerable<PartRow37> Visible(PartRow37 parent, string key, HashSet<string> hidden,
                                         HashSet<PartRow37> visited)
    {
        if (!visited.Add(parent)) yield break;
        yield return parent;
        foreach (var child in PartTree37.VisibleChildren(parent,key,hidden))
        {
            if (child.Value.Status.Contains("순환")) continue;
            foreach (var row in Visible(child.Value.Prototype,child.Key,hidden,visited)) yield return row;
        }
        // A repeated assembly can have different hidden children in each
        // occurrence. With no hidden rows, expand each prototype only once.
        if (hidden.Count>0) visited.Remove(parent);
    }

    static PartRow37 Read(Job owner, string summary)
    {
        if (!PartResults37.IsLedger(summary)) return null;
        try { return PartTree37.Read(owner.Source,summary,""); }
        catch (IOException) { return null; }
        catch (InvalidDataException) { return null; }
        catch (UnauthorizedAccessException) { return null; }
    }

    static string Check(SweepItem item, string reason)
    {
        string file = item.Ideal;
        if (!File.Exists(file)) return "I_PRT 파일 없음";
        if (File.Exists(file+".panel-nonpanel")) return "패널 외 부품 · FEM 제외";
        if (File.Exists(file+".panel-cad-only")) return "CAD 보존본 · 분할 검토 필요";
        if (File.Exists(file+".panel-pending")) return "I_PRT 분할 또는 재열기 검증 미완료";
        if (!String.IsNullOrEmpty(reason)) return reason;
        if ((!item.Owner.Direct || File.Exists(file+".panel-ok")) && !Flow.IsVerifiedPanel(file))
            return "분할 검증 기록이 없거나 I_PRT 또는 경계가 변경됨";
        Job target = item.Target;
        if (target==null)
        {
            // The dialog may be closed without publishing anything. Only
            // attach this staged child to the owner in Sync after FEM save.
            item.Target=target=Job.New(file,true);
            target.OriginalFolder=Path.GetDirectoryName(item.Source);
        }
        if (target.Status=="Rejected") return "검토 반려";
        if (target.Status=="Rework" || target.Result=="CAD 실패") return "원본에서 다시 이상화 필요";
        target.CheckInput(target.Hash);
        return "";
    }

    static SweepItem Make(Job owner, string source, string file, string comparison, Job saved, string reason)
    {
        Job target = Paths.Equals(owner.Ideal,file) ? owner :
            owner.GeneratedPanels.FirstOrDefault(j=>Paths.Equals(j.Ideal,file));
        if (target==null && saved!=null && Paths.Equals(saved.Ideal,file)) target=saved;
        var item=new SweepItem { Owner=owner, Target=target, Source=source,
                                  Ideal=file, Comparison=comparison ?? "", Blocked="" };
        try { item.Blocked=Check(item,reason); }
        catch (Exception ex) { item.Blocked="I_PRT 확인 필요 · "+ex.Message; }
        return item;
    }

    static IEnumerable<SweepItem> Results(Job owner, HashSet<string> masters)
    {
        string current=Part(owner.Ideal);
        if (owner.Direct)
        {
            if (current!="") yield return Make(owner,owner.Source,current,owner.Comparison,owner,"");
            yield break;
        }

        var hidden=PartTree37.Hidden(owner);
        var reset=new HashSet<string>(owner.RestoredSources,Paths);
        var ledger=Read(owner,owner.Review);
        var tree=owner.PreferredReview37()==owner.LastPreview ? Read(owner,owner.PreviewReport) : null;
        tree=tree ?? ledger ?? Read(owner,owner.TreeLedger);
        var sources=new HashSet<string>(Paths) {owner.Source};
        var shown=new HashSet<string>(Paths) {owner.Source};
        if (tree!=null)
            foreach (var row in Visible(tree,"",hidden,new HashSet<PartRow37>()))
                shown.Add(Part(row.Source));
        foreach (var root in new[]{tree,ledger}.Where(x=>x!=null).Distinct())
        {
            var queue=new Queue<PartRow37>();
            queue.Enqueue(root);
            while (queue.Count>0)
            {
                var row=queue.Dequeue();
                sources.Add(Part(row.Source));
                foreach (var child in row.Children) queue.Enqueue(child);
            }
        }
        foreach (var file in sources) masters.Add(file);
        // Do not resurrect a manually hidden branch through the persisted
        // result cache, even when the latest run targeted just one sibling.
        Func<string,bool> allowed = path => path!="" && !reset.Contains(path) &&
            (shown.Contains(path) || (hidden.Count==0 && !sources.Contains(path)));
        var known=new HashSet<string>(Paths);
        foreach (var row in owner.StoredParts)
        {
            string source=Part(row.Source), output=Part(row.Output);
            if (source!="") masters.Add(source);
            if (output=="") continue;
            known.Add(output);
            if (allowed(source))
                yield return Make(owner,source,output,row.Comparison,row.Panel,
                    (row.Stage??"").StartsWith("검증 실패") || (row.Status??"").Contains("실패") ? "이상화 또는 검증 실패" : "");
        }
        // A failed split may have a ledger entry and no persisted result.
        // Keep it visible but disabled. Never enumerate neighboring PRTs.
        if (ledger!=null)
            foreach (var row in Visible(ledger,"",new HashSet<string>(),new HashSet<PartRow37>()))
            {
                string source=Part(row.Source), output=Part(row.Output);
                if (output=="" || !known.Add(output) || !allowed(source)) continue;
                yield return Make(owner,source,output,owner.Comparison,null,
                                  row.Status.Contains("실패") ? "이상화 실패" : "");
            }
        // Single-file jobs and older installations may predate the per-part
        // cache. A plain assembly directory is never evidence of ownership.
        if (hidden.Count!=0 || reset.Count!=0) yield break;
        foreach (var file in new[]{current,Part(owner.SingleResult)}.Concat(
            owner.GeneratedPanels.Select(j=>Part(j.Ideal))))
            if (file!="" && known.Add(file))
                yield return Make(owner,owner.Source,file,owner.Comparison,null,"");
    }

    internal static bool HasReady(IEnumerable<Job> jobs)
    {
        // Scanning an assembly or creating its output directory alone does
        // not create an I_PRT. Stop at the first verified output in normal use.
        var owners=jobs.Where(j=>j!=null).Distinct().ToList();
        if(owners.Any(j=>j.Direct))return Collect(owners).Any(IsReady);
        var masters=new HashSet<string>(owners.Select(j=>j.Source),Paths);
        foreach(var owner in owners)
        {
            if(owner.StoredParts.Count==0 && owner.GeneratedPanels.Count==0 &&
               String.IsNullOrEmpty(owner.Ideal) && String.IsNullOrEmpty(owner.SingleResult) &&
               !PartResults37.IsLedger(owner.Review))continue;
            foreach(var item in Results(owner,masters))
                if(!masters.Contains(item.Ideal) && IsReady(item))return true;
        }
        return false;
    }
    internal static bool IsReady(SweepItem item)
    {
        return item!=null && item.Blocked=="" && item.Target!=null && item.Target.CanGenerate &&
            !File.Exists(item.Ideal+".panel-pending") && !File.Exists(item.Ideal+".panel-nonpanel");
    }

    internal static List<SweepItem> Collect(IEnumerable<Job> jobs)
    {
        var masters=new HashSet<string>(Paths);
        var items=new List<SweepItem>();
        foreach (var owner in jobs.Where(x=>x!=null).Distinct())
            items.AddRange(Results(owner,masters).OrderByDescending(i=>Paths.Equals(i.Ideal,owner.Ideal)));
        var result=new List<SweepItem>();
        foreach (var group in items.Where(x=>!masters.Contains(x.Ideal)).GroupBy(x=>x.Ideal,Paths))
        {
            var primary=group.FirstOrDefault(i=>i.Blocked=="") ?? group.First();
            primary.Aliases.AddRange(group.Where(i=>i!=primary && i.Blocked==""));
            result.Add(primary);
        }
        return result;
    }

    internal static void Sync(SweepItem item)
    {
        var owner=item.Owner;
        var target=item.Target;
        if (item.Blocked!="" || target==null || !Paths.Equals(target.Ideal,item.Ideal) ||
            !File.Exists(target.Fem)) throw new InvalidOperationException("저장된 FEM과 I_PRT를 확인하세요.");
        Publish(owner,target,item);
        // The same file may be open directly and belong to a registered
        // assembly. Keep their source paths, approvals and histories separate.
        foreach (var link in item.Aliases)
        {
            var alias=link.Target;
            if (!Paths.Equals(alias.Ideal,item.Ideal) || target.Hash!=alias.Hash ||
                link.Owner.RestoredSources.Contains(link.Source,Paths)) continue;
            if (alias!=target)
            {
                alias.Fem=target.Fem;
                alias.FemHash=target.FemHash;
                alias.QuickGeometry=target.QuickGeometry;
                alias.FEMConfig=target.FEMConfig;
                alias.LastFemFolder=target.LastFemFolder;
                alias.MatingState=target.MatingState;
                alias.Folder=target.Folder;
                alias.Report=target.Report;
                alias.Result=target.Result;
                alias.Status="Mesh Verified";
                alias.Record("동일 I_PRT의 FEM 연결 · "+target.Fem);
            }
            Publish(link.Owner,alias,link);
        }
    }

    static void Publish(Job owner, Job target, SweepItem item)
    {
        if (owner.Direct) return;
        if (owner.RestoredSources.Contains(item.Source,Paths))
            throw new InvalidOperationException("원본으로 복원된 부품입니다.");
        if (target!=owner && !owner.GeneratedPanels.Any(j=>Paths.Equals(j.Ideal,item.Ideal)))
            owner.GeneratedPanels.Add(target);
        var saved=owner.StoredParts.FirstOrDefault(x=>Paths.Equals(x.Source,item.Source));
        if (saved==null && !Paths.Equals(item.Source,item.Ideal))
        {
            saved=new PartResult37 { Source=item.Source, Output=item.Ideal, Comparison=item.Comparison };
            owner.StoredParts.Add(saved);
        }
        if (saved!=null && Paths.Equals(saved.Output,item.Ideal)) saved.Panel=target.PanelCopy();
    }
}
}
