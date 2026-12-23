using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace PanelCore
{
public partial class Flow
{
    // Use only this CAD run's selected and verified outputs. Never dispatch
    // a sibling found by a directory scan, a CAD-only copy, or the master.
    internal void AutoFemAfterSplit(Job job)
    {
        if (!s.AutoFem || job.Direct) return;
        bool multi = !job.CanGenerate;
        if (multi && !Directory.Exists(job.AssemblyOutput)) return;
        var progress = FemProgress;
        try
        {
            string dir = multi ? job.AssemblyOutput : Path.GetDirectoryName(job.Ideal);
            var owners = multi ? OutputSources(job.Source,job.Review,new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase))
                               : new Dictionary<string,string>{{job.Ideal,job.Source}};
            var files = owners.Keys.Where(f=>IsVerifiedPanel(f) && (!multi || AssemblyIdeal(dir,f)))
                              .OrderBy(f=>f,StringComparer.OrdinalIgnoreCase).ToArray();
            if (files.Length==0) throw new InvalidDataException("검증된 분할 결과를 확인할 수 없습니다.");
            string ledger = Path.Combine(dir,"panel-fem.csv");
            using (File.Open(ledger,FileMode.CreateNew,FileAccess.Write)) {}
            MarkStage(ledger,"원본 PRT","분할 I_PRT","상태","FEM","작업 폴더","설명");
            int done=0, warnings=0;
            string firstError="";
            for (int i=0; i<files.Length; ++i)
            {
                Cancelled();
                string file=files[i], master=owners[file], status="실패", detail="";
                string prefix = "FEM " + (i+1) + "/" + files.Length + " · " + Path.GetFileName(file) + " · ";
                int index=i;
                FemProgress = (pc,text)=>progress((100*index+pc)/files.Length,prefix+text);
                Job target=null;
                try
                {
                    if (!IsVerifiedPanel(file)) throw new IOException("분할 검증 이후 파일 변경");
                    target=multi ? Job.New(file,true) : job;
                    if (multi) target.OriginalFolder=Path.GetDirectoryName(master);
                    NativeSweep(target,s.LargestMesh,s.Size,false);
                    if (multi) job.GeneratedPanels.Add(target);
                    ++done;
                    bool fallback=target.MatingState=="FALLBACK";
                    if (fallback) ++warnings;
                    status=fallback ? "접합 검토" : "완료";
                    detail=target.Result;
                }
                catch (OperationCanceledException) { throw; }
                catch (Exception ex)
                {
                    detail=ex.Message;
                    if (firstError=="") firstError=Path.GetFileName(file)+" · "+detail;
                    log(prefix+"중단 · "+detail);
                }
                string folder = target==null ? "" : target.LastFemFolder;
                if (multi && folder!="") job.LastFemFolder=folder;
                job.PartialCad |= status!="완료";
                MarkStage(ledger,master,file,status,target==null ? "" : target.Fem,folder,detail);
                PartResults37.Sync(job);
                persist();
            }
            if (multi || done==0)
            {
                string summary="FEM "+done+"/"+files.Length+"개 저장 · 접합 검토 "+warnings+"개";
                if (firstError!="") summary+=" · "+firstError;
                job.Result=summary;
                job.Record(summary+" · "+ledger);
            }
            log("패널별 FEM 결과 · "+ledger);
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex)
        {
            job.PartialCad=true;
            job.Record("I_PRT 보존 · 자동 FEM 중단 · "+ex.Message);
            log(job.Note);
        }
        finally { FemProgress=progress; }
    }
}
}
