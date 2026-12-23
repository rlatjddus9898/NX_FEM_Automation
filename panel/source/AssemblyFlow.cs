using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.IO;
namespace PanelCore
{
public partial class Flow
{
    internal Action<int,string> AssemblyProgress=delegate{};
    internal static void CheckMappings(string folder,string act,AssemblyPlan plan)
    {
        var proof=Path.Combine(folder,act+".mapped");
        string[] expected=plan.Mapped.Select(m=>m.Row).ToArray();
        if(!File.Exists(proof) || !expected.SequenceEqual(File.ReadAllLines(proof),StringComparer.OrdinalIgnoreCase))
            throw new InvalidDataException("AFM 저장본의 부품, FEM 또는 배치 수가 다릅니다.");
    }
    internal string CreateAssembly(AssemblyPlan requested)
    {
        if(!ResultPaths.Active)throw new InvalidOperationException("조립품을 먼저 등록하세요.");
        var plan=AssemblyPlan.Read(requested.Owner,requested.Owner.TreeLedger);
        if(plan==null)throw new InvalidDataException("조립품 트리가 없습니다. F5로 갱신하세요.");
        plan.Match();
        if(plan.Layout!=requested.Layout || plan.Output!=requested.Output)
            throw new InvalidDataException("부품 또는 FEM 목록이 변경되었습니다. 새로 고침 후 확인하세요.");
        plan.Validate();
        string run=Fresh(ResultPaths.Work(plan.Folder),"assembly");
        string stage=Path.Combine(run,Path.GetFileName(plan.Output)),backup=Path.Combine(run,"before.bak");
        string previous=File.Exists(plan.Output)?Job.Version(plan.Output):null;
        bool installed=false;
        string digest="";
        try
        {
            AssemblyProgress(4,"조립품과 하위 PRT 확인");
            plan.CopyParts(Cancelled,log,true);
            var map=plan.Mapped.ToArray();
            File.WriteAllLines(Path.Combine(run,"assembly.tsv"),map.Select(m=>m.Row),Encoding.UTF8);
            File.WriteAllLines(Path.Combine(run,"missing.txt"),plan.Missing,Encoding.UTF8);
            var inputs=plan.Members.Select(x=>x.Copy).Concat(map.Select(x=>x.Fem))
                .Concat(map.Select(x=>x.Ideal).Where(File.Exists)).Concat(new[]{plan.Master})
                .Distinct(StringComparer.OrdinalIgnoreCase).ToDictionary(path=>path,Job.Version,StringComparer.OrdinalIgnoreCase);
            var unmapped=plan.Members.Where(x=>x.Fem=="").Select(x=>x.Name).ToArray();
            if(unmapped.Length>0)log("매핑 생략 · "+String.Join(", ",unmapped));
            string plus="AssemblyMaster="+plan.Master+"\r\nReferenceDir="+plan.Folder+"\r\n";
            Cancelled();
            AssemblyProgress(18,"Space Systems Thermal · Assembly FEM 생성");
            using(TimingTarget(plan.Output))Run(run,"afm",plan.Master,stage,true,plus);
            CheckMappings(run,"afm",plan);
            digest=ResultPaths.Digest(stage);
            Cancelled();
            if(previous!=(File.Exists(plan.Output)?Job.Version(plan.Output):null))
                throw new IOException("다른 작업이 AFM을 변경했습니다.");
            ResultPaths.PublishAfm(stage,plan.Output,backup);
            installed=true;
            if(ResultPaths.Digest(plan.Output)!=digest)throw new IOException("AFM 저장 파일 불일치");
            AssemblyProgress(80,"최종 AFM 재열기 · 배치별 FEM 연결 확인");
            using(TimingTarget(plan.Output))Run(run,"afmcheck",plan.Output,"",true,plus);
            CheckMappings(run,"afmcheck",plan);
            if(ResultPaths.Digest(plan.Output)!=digest)throw new IOException("검증 중 AFM이 변경되었습니다.");
            foreach(var kv in inputs)
            {
                Cancelled();
                if(Job.Version(kv.Key)!=kv.Value)throw new IOException("매핑 중 참조 파일이 변경되었습니다. "+kv.Key);
            }
            foreach(var m in map)ResultPaths.WriteLog(plan.Output,"Map Existing · "+m.Name+" → "+Path.GetFileName(m.Fem)+" × "+m.Count);
            foreach(var m in plan.Members.Where(x=>x.Fem==""))ResultPaths.WriteLog(plan.Output,"매핑 생략 · "+m.Name+" · "+m.State);
            string result="Assembly FEM 완료 · FEM "+map.Length+"개 · 배치 "+map.Sum(m=>m.Count)+"개 · "+plan.Output;
            ResultPaths.WriteLog(plan.Output,result);
            log(result);
            return result;
        }
        catch(Exception ex)
        {
            if(installed)
            {
                try
                {
                    if(File.Exists(plan.Output) && ResultPaths.Digest(plan.Output)!=digest)
                        throw new IOException("외부에서 AFM을 변경했습니다.");
                    if(previous==null)File.Delete(plan.Output);
                    else
                    {
                        if(ResultPaths.Digest(backup)!=previous.Split('-')[0])throw new IOException("AFM 백업 확인 실패");
                        ResultPaths.PublishAfm(backup,plan.Output,Path.Combine(run,"discard.bak"));
                    }
                }
                catch(Exception rollback)
                {
                    string safe=plan.Output+".previous-"+Guid.NewGuid().ToString("N").Substring(0,8)+".bak";
                    if(File.Exists(backup))File.Copy(backup,safe,false);
                    throw new IOException(ex.Message+" · AFM 복구 확인 필요 · "+rollback.Message+(File.Exists(safe)?" · "+safe:""),ex);
                }
            }
            ResultPaths.WriteLog(plan.Output,"Assembly FEM 중단 · "+ex.Message);
            throw;
        }
    }
}
}
