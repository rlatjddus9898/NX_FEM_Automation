using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;

namespace PanelCore
{
// One published result per source prototype, owned by its registered input.
// Comparison records and output PRTs are never assembly occurrences.
public sealed class PartResult37
{
    public string Source="", Output="", Comparison="", Report="", Status="", Note="", Stage="", StageNote="";
    public Job Panel;
}

static class PartResults37
{
    static readonly StringComparer Names = StringComparer.OrdinalIgnoreCase;
    internal static bool IsLedger(string path)
    {
        return File.Exists(path) && Names.Equals(Path.GetFileName(path),"summary.csv");
    }

    static IEnumerable<PartRow37> Rows(PartRow37 root)
    {
        var queue = new Queue<PartRow37>();
        queue.Enqueue(root);
        while (queue.Count>0)
        {
            var row=queue.Dequeue();
            yield return row;
            foreach (var child in row.Children) queue.Enqueue(child);
        }
    }

    static PartRow37 Read(Job job, string summary)
    {
        bool batch=IsLedger(summary);
        var root=PartTree37.Read(job.Source,batch ? summary : "","");
        if (!batch)
        {
            if (!job.Direct && IsLedger(job.TreeLedger))
                return PartTree37.Read(job.Source,job.TreeLedger,"");
            if (job.CanGenerate) root.Output=job.Ideal;
            else if (!job.Direct) root.Output=job.SingleResult;
            root.Report=summary ?? "";
        }
        var byPath=new Dictionary<string,PartRow37>(Names);
        foreach (var row in Rows(root))
            if (row.Source!="" && row.Output!="") byPath[row.Source]=row;
        if (byPath.Count!=0)
        {
            string dir=Path.GetDirectoryName(batch ? summary : root.Output);
            if (!String.IsNullOrEmpty(dir)) PartTree37.ReadStage(Path.Combine(dir,"panel-stage.csv"),byPath);
        }
        return root;
    }

    // A file alone is insufficient. Only take results published by this
    // split pass. Failed or skipped re-runs leave earlier successes intact.
    internal static void Capture(Job job)
    {
        if (job.Direct) return;
        if (IsLedger(job.Review)) job.TreeLedger=job.Review;
        else if (IsLedger(job.TreeLedger) || (!job.CanGenerate && job.SingleResult=="")) return;
        var known=job.StoredParts.ToDictionary(x=>x.Source,Names);
        foreach (var row in Rows(Read(job,job.Review)))
        {
            string file=row.Output;
            if (row.Source=="" || !File.Exists(file) || File.Exists(file+".panel-pending") ||
                row.Stage.StartsWith("검증 실패") || row.Status.Contains("실패")) continue;
            bool verified=Flow.IsVerifiedPanel(file);
            if (!verified && !File.Exists(file+".panel-nonpanel") && !File.Exists(file+".panel-cad-only")) continue;
            PartResult37 saved;
            if (known.TryGetValue(row.Source,out saved) && Names.Equals(saved.Output,file)) continue;
            saved=new PartResult37 {
                Source=row.Source, Output=file, Comparison=job.Comparison, Report=row.Report,
                Status=row.Status, Note=row.Note, Stage=row.Stage, StageNote=row.StageNote
            };
            if (verified)
            {
                saved.Panel=Job.New(file,true);
                saved.Panel.OriginalFolder=Path.GetDirectoryName(row.Source);
            }
            known[row.Source]=saved;
            job.RestoredSources.RemoveAll(s=>Names.Equals(s,row.Source));
        }
        job.StoredParts=known.Values.ToList();
        Sync(job);
    }
    internal static void TryCapture(Job job,Action<string> log)
    {
        try { Capture(job); }
        catch (Exception ex) { log("부품별 결과 기록 확인 필요 · "+ex.Message); }
    }
    // The live job is reused on every click. Copies never point back to
    // the owner or to other prototypes, even across an XML round trip.
    internal static void Sync(Job job)
    {
        if (job.Direct || job.StoredParts.Count==0) return;
        var targets=new Dictionary<string,Job>(Names);
        foreach (var panel in job.GeneratedPanels) targets[panel.Ideal]=panel;
        if (!String.IsNullOrEmpty(job.Ideal) && job.CanGenerate) targets[job.Ideal]=job;
        foreach (var entry in job.StoredParts)
        {
            Job target;
            if (targets.TryGetValue(entry.Output,out target))
                entry.Panel=target.PanelCopy();
        }
    }
    internal static PartRow37 Tree(Job job,string summary,string comparison)
    {
        var root=Read(job,summary);
        var saved=job.StoredParts.ToDictionary(p=>p.Source,Names);
        var reset=new HashSet<string>(job.RestoredSources,Names);
        foreach (var row in Rows(root))
        {
            row.Comparison=comparison ?? "";
            if (row.Source=="" || row.Original!=null) continue;
            if (reset.Contains(row.Source))
            {
                row.Restored=true;
                row.Output=row.Report=row.Stage=row.StageNote=row.Status=row.Note="";
                continue;
            }
            PartResult37 result;
            if (!saved.TryGetValue(row.Source,out result)) continue;
            row.Output=result.Output;
            row.Report=result.Report;
            if (File.Exists(result.Comparison)) row.Comparison=result.Comparison;
            if (row.Status.Contains("실패") || row.Stage.StartsWith("검증 실패"))
            {
                row.StageNote="이번 처리 실패 · 이전 결과 유지 · "+row.Note+" "+row.StageNote;
                row.Stage="이전 결과";
            }
            else
            {
                row.StageNote=result.StageNote;
                row.Stage=result.Stage;
            }
            if (!row.Status.Contains("억제")) row.Status=result.Status;
            row.Note=result.Note;
        }
        return root;
    }

    internal static Job ForPanel(Job job, PartRow37 row)
    {
        if (job==null || row==null) return null;
        row=row.Prototype;
        if (row.Restored || row.Output=="") return null;
        if (Names.Equals(job.Ideal,row.Output)) return job.CanGenerate ? job : null;
        var active=job.GeneratedPanels.FirstOrDefault(j=>Names.Equals(j.Ideal,row.Output));
        if (active!=null) return active;
        var saved=job.StoredParts.FirstOrDefault(p=>Names.Equals(p.Source,row.Source) && Names.Equals(p.Output,row.Output));
        return saved==null ? null : saved.Panel;
    }
    internal static void Forget(Job job,string source)
    {
        var entry=job.StoredParts.FirstOrDefault(x=>Names.Equals(x.Source,source));
        if (entry==null) return;
        job.StoredParts.Remove(entry);
        if (Names.Equals(job.SingleResult,entry.Output)) job.SingleResult="";
        if (!job.RestoredSources.Contains(source,Names)) job.RestoredSources.Add(source);
        job.GeneratedPanels.RemoveAll(x=>Names.Equals(x.Ideal,entry.Output));
        if (Names.Equals(job.Ideal,entry.Output))
        {
            job.Ideal=job.Hash=job.MasterHash=job.Boundary="";
            job.Reset("Pending","원본 표시로 복원 · "+source);
            job.Result="원본";
        }
        else job.Record("원본 표시로 복원 · "+source);
    }
}
}
