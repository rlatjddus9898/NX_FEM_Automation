using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;

namespace PanelCore
{
// The boundary is a selection plan only. Never draw that plan as a saved shell.
internal sealed class CoreSurface
{
    readonly SweepSurface solid;
    readonly int[] nodes;
    readonly HashSet<string> boundary=new HashSet<string>(StringComparer.Ordinal);
    readonly Dictionary<int,int> index=new Dictionary<int,int>();
    readonly HashSet<int> coreIds;
    internal int Count { get{return boundary.Count;} }
    static string Key(params int[] ids){Array.Sort(ids);return String.Join(",",ids);}
    internal CoreSurface(string folder)
    {
        string result=File.ReadAllText(Path.Combine(folder,"sweep-result.txt")).Trim();
        if(File.ReadAllText(Path.Combine(folder,"sweep-verified.txt")).Trim()!="CAE|High|CommitMesh|"+result)
            throw new InvalidDataException("3D FEM 검증 기록 불일치");
        solid=SweepResult.Read(folder).Surface;
        nodes=new int[solid.NodeCount];
        int[] ids=new int[solid.HexCount];
        FaceLayers.ReadLabels(folder,nodes,ids);
        coreIds=new HashSet<int>(ids);
        for(int i=0;i<nodes.Length;i++)index.Add(nodes[i],i);
        foreach(var face in FaceLayers.NullBoundary(solid))
            if(!boundary.Add(Key(nodes[face.A],nodes[face.B],nodes[face.C],nodes[face.D])))
                throw new InvalidDataException("중복 코어 자유면");
        if(Count==0)throw new InvalidDataException("코어 자유면 없음");
    }
    internal void Prepare(string folder,string fem)
    {
        File.WriteAllLines(Path.Combine(folder,"null-plan.tsv"),boundary,Encoding.UTF8);
        File.WriteAllText(Path.Combine(folder,"nullcoat.input"),fem,Encoding.UTF8);
    }
    internal SweepSurface Read(string run)
    {
        var pending=new HashSet<string>(boundary,StringComparer.Ordinal);
        var elements=new HashSet<int>();
        var actual=new List<SweepSurface.Face>();
        foreach(string row in File.ReadLines(Path.Combine(run,"null-quads.csv")))
        {
            var q=row.Split(',').Select(s=>int.Parse(s)).ToArray();
            if(q.Length!=5 || q[0]<=0 || coreIds.Contains(q[0]) || !elements.Add(q[0]) ||
                !pending.Remove(Key(q[1],q[2],q[3],q[4])))
                throw new InvalidDataException("재조회한 QUAD4의 요소 번호 또는 코어 연결이 다릅니다.");
            actual.Add(new SweepSurface.Face(index[q[1]],index[q[2]],index[q[3]],index[q[4]]));
        }
        if(pending.Count>0)throw new InvalidDataException("재조회한 Null Shell에 "+pending.Count+"개 면이 누락되었습니다.");
        return new SweepSurface(solid.Vertices,actual.ToArray(),solid.Plane,0,nodes.Length,
            "Core_Null_Shell   /   Core_Surface_Coat     ·     QUAD4   "+Count.ToString("N0")+"개");
    }
    internal static SweepSurface Load(Job j,string run)
    {
        j.CheckMesh();
        if(String.IsNullOrEmpty(run) || !File.Exists(Path.Combine(run,"null-quads.csv")) ||
           !File.Exists(Path.Combine(run,"published.txt")))
            throw new InvalidOperationException("코어 열의 광학값 두 개를 입력한 뒤 물성을 적용하세요.");
        string[] receipt=File.ReadAllLines(Path.Combine(run,"published.txt"));
        if(receipt.Length!=3 || receipt[0]!=j.FemHash.Split('-')[0] || receipt[2]!=j.Hash)
            throw new InvalidDataException("선택한 FEM의 저장 기록과 일치하지 않습니다.");
        return new CoreSurface(j.Folder).Read(run);
    }
}
public partial class Flow
{
    // Preserve the clean uncoated snapshots needed by a later property edit.
    static LayerSpec CopyHistory(Job j,string root,string run,string current)
    {
        string dest=Path.Combine(run,"core.bak");
        foreach(string receipt in Directory.GetFiles(root,"published.txt",SearchOption.AllDirectories).OrderByDescending(x=>x))
        {
            string[] r=File.ReadAllLines(receipt);
            if(r.Length!=3 || r[0]!=current || r[2]!=j.Hash)continue;
            string dir=Path.GetDirectoryName(receipt);
            string original=Path.Combine(dir,"core.bak");
            if(!File.Exists(original) || Dig(original)!=r[1])continue;
            File.Copy(original,dest);
            string proof=Path.Combine(dir,"sheets.txt"),shells=Path.Combine(dir,"sheets.bak");
            if(File.Exists(proof) && File.Exists(shells))
            {
                var row=File.ReadAllLines(proof);
                if(row.Length==3 && row[1]==Dig(shells) && row[2]==CoatRevision)
                {
                    File.Copy(shells,Path.Combine(run,"sheets.bak"));
                    File.Copy(proof,Path.Combine(run,"sheets.txt"));
                }
            }
            string xml=Path.Combine(dir,"properties.xml");
            if(File.Exists(xml))
            {
                var spec=LayerSpec.Read(xml);
                if(spec.FemHash==j.FemHash)return spec;
            }
            return null;
        }
        File.Copy(j.Fem,dest);
        return null;
    }
    internal string EnsureCoreSurface(Job j,double alpha=.13,double ir=.03)
    {
        NullShellFaces=0;
        LayerSpec.CheckNullOptics(alpha,ir);
        j.CheckMesh();
        var plan=new CoreSurface(j.Folder);
        string fem=j.Fem,root=ResultPaths.Layers(fem),run=Fresh(root,"NX");
        LastPanelFolder=run;
        string file=ResultPaths.WorkingFem(j),current=Dig(fem);
        string stage=Path.Combine(run,file),backup=Path.Combine(run,"previous.fem.bak");
        string options=SweepReferences(j)+"WorkPart="+ResultPaths.Model(j.Ideal)+"\r\nNativeSweep=True\r\nNullOnly=True\r\n";
        File.Copy(fem,stage);
        if(Dig(stage)!=current)throw new IOException("FEM 사본 불일치");
        LayerAt(15,"코어 자유면 "+plan.Count+"개 · 기존 셸 확인 및 Surface Coat");
        plan.Prepare(run,stage);
        Run(run,"nullcoat",stage,"",true,options);
        NullShellReceipt(run,"updated",plan.Count);
        ApplyNullOptics(j,run,stage,plan.Count,alpha,ir);
        string after=Dig(stage);
        Cancelled();
        LayerAt(90,"저장본 재열기 · Null Shell type 및 QUAD4 절점 대조");
        string check=Directory.CreateDirectory(Path.Combine(run,"readback")).FullName;
        string copy=Path.Combine(check,file);
        File.Copy(stage,copy);
        plan.Prepare(check,copy);
        Run(check,"nullcoat",copy,"",true,options+"NullReadback=True\r\n");
        if(Dig(copy)!=after || Dig(stage)!=after)throw new IOException("재조회 중 FEM 변경");
        foreach(string f in new[]{"null-shell-readback.tsv","null-quads.csv"})
            File.Copy(Path.Combine(check,f),Path.Combine(run,f));
        CheckNullShell(run,plan.Count);
        plan.Read(run);
        File.Delete(copy);
        var spec=CopyHistory(j,root,run,current);
        if(spec!=null){spec.NullAlpha=alpha;spec.NullEmissivity=ir;}
        string status="Core_Null_Shell · QUAD4 "+plan.Count.ToString("N0")+"개 · "+NullOpticalSummary(alpha,ir);
        File.WriteAllText(Path.Combine(run,"panel-status.txt"),status,Encoding.UTF8);
        File.WriteAllText(Path.Combine(run,"applied.txt"),status,Encoding.UTF8);
        string clean=Dig(Path.Combine(run,"core.bak"));
        bool changed=after!=current;
        Cancelled();
        using(var guard=new FileStream(fem,FileMode.Open,FileAccess.Read,FileShare.Read|FileShare.Delete))
        {
            j.CheckMesh();
            if(changed)ResultPaths.Replace(stage,fem,backup);
            else File.Delete(stage);
        }
        try
        {
            if((changed && Dig(backup)!=current) || Dig(fem)!=after)throw new IOException("FEM 교체 전후 해시 불일치");
            string version=Job.Version(fem);
            if(spec!=null){spec.FemHash=version;spec.Write(Path.Combine(run,"properties.xml"));}
            File.WriteAllLines(Path.Combine(run,"published.txt"),new[]{after,clean,j.Hash});
            j.FemHash=version;
        }
        catch
        {
            if(changed && Dig(fem)==after)ResultPaths.Replace(backup,fem,Path.Combine(run,"unpublished.bak"));
            throw;
        }
        NullShellFaces=plan.Count;
        ResultPaths.WriteLog(fem,Path.GetFileName(fem)+" · "+status);
        j.Record(status+" · "+run);
        return run;
    }
}
}
