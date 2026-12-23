using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Collections.Generic;

namespace PanelCore
{
static partial class ResultPaths
{
    static readonly Dictionary<string,string> copiedPrts=new Dictionary<string,string>(Paths);
    static readonly Dictionary<string,string> copyStamps=new Dictionary<string,string>(Paths);
    static string FileState(string path)
    {
        var file=new FileInfo(path);
        return file.Length+"|"+file.LastWriteTimeUtc.Ticks+"|"+file.CreationTimeUtc.Ticks;
    }
    static readonly HashSet<string> staleModels=new HashSet<string>(Paths);
    internal static bool NeedsMesh(string ideal){lock(gate)return staleModels.Contains(ideal);}
    static void ClearAssembly(){lock(gate){copiedPrts.Clear();copyStamps.Clear();staleModels.Clear();}}
    internal static string Digest(string file){return Job.Version(file).Split('-')[0];}

    // Never infer a component from all files in the search directory.
    // A different PRT already occupying the intended path must not be overwritten.
    internal static bool CopyReference(string source,string destination,bool verify)
    {
        Ensure(Path.GetDirectoryName(destination));
        Plain(source);Plain(destination);
        if(Paths.Equals(source,destination))throw new IOException("입력과 복사 경로가 같습니다. "+source);
        string input=FileState(source);
        if(!verify && File.Exists(destination))
        {
            string stamp=input+"|"+FileState(destination),old,prior;
            lock(gate)
            {
                if(copyStamps.TryGetValue(destination,out old) && stamp==old &&
                    copiedPrts.TryGetValue(destination,out prior) && prior.EndsWith("|"+source,StringComparison.Ordinal))
                {
                    WriteLog(destination,"PRT 복사본 · "+prior.Split('|')[0]+" · "+source);
                    return false;
                }
            }
        }
        string before=Digest(source);
        bool changed=true;
        if(File.Exists(destination))
        {
            string prior=Digest(destination),known;
            changed=prior!=before;
            if(changed)
            {
                lock(gate)copiedPrts.TryGetValue(destination,out known);
                string proof="PRT 복사본 · "+prior+" · "+source;
                var log=Path.Combine(Path.GetDirectoryName(destination),"Panel.log");
                if(known!=prior+"|"+source && !(File.Exists(log) &&
                    File.ReadLines(log).Any(line=>line.EndsWith(proof,StringComparison.OrdinalIgnoreCase))))
                    throw new IOException("내용이 다른 기존 PRT를 보존했습니다. "+destination);
            }
        }
        if(changed)
        {
            Publish(source,destination);
            if(Digest(destination)!=before)throw new IOException("복사 중 PRT가 변경되었습니다. "+source);
        }
        if(FileState(source)!=input)throw new IOException("복사 중 원본 PRT가 변경되었습니다. "+source);
        lock(gate)
        {
            copiedPrts[destination]=before+"|"+source;
            copyStamps[destination]=input+"|"+FileState(destination);
        }
        WriteLog(destination,"PRT 복사본 · "+before+" · "+source);
        return changed;
    }
    internal static void PublishAfm(string source,string target,string backup)
    {
        Ensure(Path.GetDirectoryName(target));
        Plain(source);Plain(target);
        if(File.Exists(target)) Replace(source,target,backup);
        else Publish(source,target);
    }
}

internal sealed class AssemblyMember
{
    internal string Source,Copy,Fem="",State="",Ideal="";
    internal int Count;
    internal Job Current;
    internal readonly List<Frame> Poses=new List<Frame>();
    internal string Name{get{return Path.GetFileName(Copy);}}
    internal string Row
    {
        get{return Name+"\t"+Path.GetFileName(Fem)+"\t"+Count.ToString(System.Globalization.CultureInfo.InvariantCulture);}
    }
}
internal sealed class AssemblyPlan
{
    static readonly StringComparer Paths=StringComparer.OrdinalIgnoreCase;
    internal Job Owner;
    internal string Folder,Master,Output;
    internal readonly List<AssemblyMember> Members=new List<AssemblyMember>();
    internal readonly HashSet<string> Missing=new HashSet<string>(Paths);
    internal IEnumerable<AssemblyMember> Mapped {get{return Members.Where(x=>x.Fem!="");}}
    internal string Layout {get{return String.Join("\n",Members.Select(x=>x.Row+"\t"+x.Source+"\t"+x.State));}}
    internal string Name {get{return Path.GetFileName(Owner.Source);}}
    public override string ToString(){return Name+"    ·    "+Path.GetDirectoryName(Owner.Source);}
    internal static AssemblyPlan Read(Job owner,string ledger)
    {
        if(owner==null || owner.Direct || !PartResults37.IsLedger(ledger))return null;
        var tree=PartTree37.Read(owner.Source,ledger,"");
        if(tree.Children.Count==0)return null;
        string dir=ResultPaths.Root(owner);
        var plan=new AssemblyPlan{Owner=owner,Folder=dir,Master=Path.Combine(dir,Path.GetFileName(owner.Source)),
            Output=Path.Combine(dir,Path.GetFileNameWithoutExtension(owner.Source)+"_i.afm")};
        var files=new Dictionary<string,AssemblyMember>(Paths);
        var names=new Dictionary<string,string>(Paths){{Path.GetFileName(owner.Source),owner.Source}};
        var expanded=new HashSet<int>();
        var poses=AssemblyDisplay.ReadFrames(ledger);
        Action<PartRow37,bool,Frame> visit=null;
        visit=delegate(PartRow37 p,bool enabled,Frame parent)
        {
            var proto=p.Prototype;
            if(!expanded.Add(proto.Id))return;
            bool active=enabled && !p.Status.Contains("억제") && !p.Status.Contains("순환 참조");
            Frame local;
            var absolute=poses.TryGetValue(p.Id,out local)?AssemblyDisplay.Compose(parent,local):null;
            string source=proto.Source;
            if(!String.IsNullOrWhiteSpace(source) && Path.IsPathRooted(source) &&
                Paths.Equals(Path.GetExtension(source),".prt") && File.Exists(source))
            {
                source=Path.GetFullPath(source);
                if(!Paths.Equals(source,owner.Source))
                {
                    string leaf=Path.GetFileName(source),other;
                    if(names.TryGetValue(leaf,out other) && !Paths.Equals(other,source))
                        throw new IOException("같은 이름의 서로 다른 조립품 참조가 있습니다. "+other+" / "+source);
                    names[leaf]=source;
                    AssemblyMember entry;
                    if(!files.TryGetValue(source,out entry))
                    {
                        entry=new AssemblyMember{Source=source,Copy=Path.Combine(dir,leaf)};
                        files.Add(source,entry);plan.Members.Add(entry);
                    }
                    if(active){entry.Count++;if(absolute!=null)entry.Poses.Add(absolute);}
                }
            }
            else plan.Missing.Add(Path.GetFileName(p.Name));
            foreach(var child in p.Children.Count>0?p.Children:proto.Children)visit(child,active,absolute);
            expanded.Remove(proto.Id);
        };
        foreach(var row in tree.Children)visit(row,true,new Frame());
        return plan;
    }
    internal void CopyParts(Action cancel,Action<string> log,bool verify=false)
    {
        if(Owner.InventoryHash!="" && Job.Version(Owner.Source)!=Owner.InventoryHash)
            throw new IOException("조립품이 바뀌었습니다. F5로 갱신하세요.");
        int changes=0;
        foreach(var member in Members)
        {
            cancel();
            if(ResultPaths.CopyReference(member.Source,member.Copy,verify))changes++;
        }
        cancel();
        ResultPaths.CopyReference(Owner.Source,Master,verify);
        foreach(string missing in Missing)ResultPaths.WriteLog(Master,"하위 PRT 없음 · 건너뜀 · "+missing);
        string note="조립품 원본 복사 · "+Name+" · 하위 PRT "+Members.Count+"개 중 "+changes+"개 복사 · 누락 "+Missing.Count+"개";
        log(note);ResultPaths.WriteLog(Master,note);
    }
    internal void Match()
    {
        var files=new Dictionary<string,string>(Paths);
        if(Directory.Exists(Folder))
            foreach(string file in Directory.EnumerateFiles(Folder))
                if(Paths.Equals(Path.GetExtension(file),".fem"))
                {
                    string leaf=Path.GetFileName(file);
                    if(files.ContainsKey(leaf))throw new IOException("중복 FEM 이름 · "+leaf);
                    files.Add(leaf,file);
                }
        var generated=new[]{Owner}.Concat(Owner.GeneratedPanels)
            .Concat(Owner.StoredParts.Select(x=>x.Panel)).Where(j=>j!=null && !String.IsNullOrWhiteSpace(j.Fem)).ToList();
        foreach(var item in Members)
        {
            item.Fem="";item.Current=null;
            var stem=Path.GetFileNameWithoutExtension(item.Name)+"_i";
            item.Ideal=Path.Combine(Folder,stem+".prt");
            if(item.Count==0){item.State="억제됨";continue;}
            if(ResultPaths.NeedsMesh(item.Ideal)){item.State="FEM 재생성 필요";continue;}
            var matches=new[]{stem+".fem",stem+"_thermal.fem"}.Where(files.ContainsKey).Select(n=>files[n]).ToArray();
            if(matches.Length==0){item.State="FEM 없음";continue;}
            // The old suffix is a read-only fallback. Never pick it over an exact _i.fem.
            item.Fem=matches[0];
            item.Current=generated.FirstOrDefault(j=>Paths.Equals(j.Fem,item.Fem) && j.HasQuickMesh);
            item.State="매핑 예정";
        }
    }
    internal void Validate()
    {
        if(!Mapped.Any())throw new InvalidDataException("매핑할 FEM이 없습니다. FEM 생성과 물성 적용을 확인하세요.");
        foreach(var m in Mapped)
        {
            if(m.Current!=null)m.Current.CheckMesh();
            if(!File.Exists(m.Fem)||new FileInfo(m.Fem).Length==0 ||
               (File.GetAttributes(m.Fem)&FileAttributes.ReparsePoint)!=0)
                throw new IOException("유효한 FEM 파일을 확인하세요. "+m.Fem);
        }
    }
}
}
