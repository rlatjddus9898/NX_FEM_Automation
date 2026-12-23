using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Collections.Generic;

namespace PanelCore
{
// The NX proof files live only for the current desktop session. An I_PRT
// in a comparison ledger stays the key of its proof even after publication.
static partial class ResultPaths
{
    static readonly StringComparer Paths=StringComparer.OrdinalIgnoreCase;
    static readonly Dictionary<string,string> owners=new Dictionary<string,string>(Paths);
    static readonly Dictionary<string,string> models=new Dictionary<string,string>(Paths);
    static readonly Dictionary<string,string> versions=new Dictionary<string,string>(Paths);
    static readonly Dictionary<string,string> layerDirs=new Dictionary<string,string>(Paths);
    static readonly object gate=new object();
    static string session="",previous="";
    internal static bool Active {get{return session!="";}}
    internal static void Start()
    {
        if(Active)throw new InvalidOperationException();
        session=Path.Combine(Path.GetTempPath(),"Panel_"+Guid.NewGuid().ToString("N").Substring(0,12));
        Directory.CreateDirectory(session);
        previous=DataStore.PathName;
        DataStore.PathName=Path.Combine(session,"state.xml");
    }
    internal static void End()
    {
        if(!Active)return;
        string dir=session;
        session="";
        Performance99.Clear();
        ClearAssembly();
        DataStore.PathName=previous;
        lock(gate){owners.Clear();models.Clear();versions.Clear();layerDirs.Clear();}
        try{Directory.Delete(dir,true);}catch(IOException){}catch(UnauthorizedAccessException){}
    }
    // Only explicit source imports may remove results. Path lookup, child
    // discovery, re-running a stage and opening an I_PRT have no such effect.
    internal static void OnInput(Job job, IEnumerable<string> inputs, Action<string> log)
    {
        if(!Active || job==null || job.Direct || !File.Exists(job.Source) ||
           !Paths.Equals(Path.GetExtension(job.Source),".prt"))return;
        string src=Path.GetFullPath(job.Source);
        string stem=Path.GetFileNameWithoutExtension(src);
        if(String.IsNullOrWhiteSpace(stem))return;
        var root=new DirectoryInfo(Path.Combine(Path.GetDirectoryName(src),stem+"_idealization"));
        try
        {
            if(!root.Exists)return;
            string prefix=root.FullName+Path.DirectorySeparatorChar;
            if(inputs.Any(f=>!String.IsNullOrWhiteSpace(f) &&
                Path.GetFullPath(f).StartsWith(prefix,StringComparison.OrdinalIgnoreCase)))
                throw new IOException("사용 중인 입력 파일이 있습니다.");
            // Validate all entries before changing any. Never recurse through
            // junctions or delete a directory recursively after enumeration.
            var items=new List<FileSystemInfo>{root};
            bool hasFiles=false, result=false;
            for(int i=0;i<items.Count;i++)
            {
                var entry=items[i];
                if((entry.Attributes & FileAttributes.ReparsePoint)!=0)
                    throw new IOException("연결된 경로가 있습니다. "+entry.FullName);
                var dir=entry as DirectoryInfo;
                if(dir!=null){items.AddRange(dir.GetFileSystemInfos());continue;}
                hasFiles=true;
                string name=entry.Name;
                if(Paths.Equals(name,".panellab-output") || Paths.Equals(name,"Panel.log") ||
                   name.EndsWith("_i.prt",StringComparison.OrdinalIgnoreCase) ||
                   Paths.Equals(entry.Extension,".fem"))result=true;
            }
            if(hasFiles && !result)throw new IOException("이전 Panel 결과인지 확인할 수 없습니다.");
            for(int i=items.Count-1;i>=0;i--)
            {
                var entry=items[i];
                if(entry is FileInfo && (entry.Attributes & FileAttributes.ReadOnly)!=0)
                    entry.Attributes &= ~FileAttributes.ReadOnly;
                entry.Delete();
            }
            log("이전 결과 폴더 삭제 완료 · "+root.FullName);
        }
        catch(IOException e){log("이전 결과 폴더 삭제 미완료 · "+root.FullName+" · "+e.Message);}
        catch(UnauthorizedAccessException e){log("이전 결과 폴더 삭제 미완료 · "+root.FullName+" · "+e.Message);}
    }
    internal static string Root(Job j)
    {
        if(j==null || String.IsNullOrEmpty(j.Source))return "";
        var src=Path.GetFullPath(j.Source);
        return j.Direct ? Path.GetDirectoryName(Model(src)) :
            Path.Combine(Path.GetDirectoryName(src),Path.GetFileNameWithoutExtension(src)+"_i");
    }
    internal static string Cad(Job job,bool preview)
    {
        return Flow.Fresh(Active?session:Path.GetDirectoryName(job.Source),preview?"scan":"cad");
    }
    internal static string Work(string fallback){return Active?session:fallback;}
    internal static string Model(string ledger)
    {
        if(String.IsNullOrEmpty(ledger))return ledger;
        lock(gate){string v;return models.TryGetValue(ledger,out v)?v:ledger;}
    }
    internal static void CheckModel(string ledger)
    {
        lock(gate)
        {
            string version;
            if(versions.TryGetValue(ledger,out version) && Job.Version(models[ledger])!=version)
                throw new IOException("저장된 I_PRT가 변경되었습니다. 다시 이상화하세요.");
        }
    }
    internal static string Layers(string fem)
    {
        if(!Active)return fem+".layers";
        lock(gate)
        {
            string dir;
            if(!layerDirs.TryGetValue(fem,out dir))
                layerDirs[fem]=dir=Path.Combine(session,Guid.NewGuid().ToString("N").Substring(0,12));
            return dir;
        }
    }
    static void Ensure(string folder)
    {
        Directory.CreateDirectory(folder);
        if((File.GetAttributes(folder)&FileAttributes.ReparsePoint)!=0)
            throw new IOException("결과 폴더가 다른 경로에 연결되어 있습니다. "+folder);
    }
    static void Plain(string path)
    {
        if(Directory.Exists(path) || (File.Exists(path) && (File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0))
            throw new IOException("다른 파일에 연결된 경로는 교체할 수 없습니다. "+path);
    }
    // Staging and NX may use a different volume. The final replace is always
    // within the output folder. Only our own scratch files can be removed.
    static void Publish(string source,string dest)
    {
        Ensure(Path.GetDirectoryName(dest));
        Plain(dest);
        string scratch=Path.Combine(Path.GetDirectoryName(dest),".panel-"+Guid.NewGuid().ToString("N")+".tmp");
        try
        {
            File.Copy(source,scratch);
            if(new FileInfo(scratch).Length==0 || Job.Version(scratch).Split('-')[0]!=Job.Version(source).Split('-')[0])
                throw new IOException("검증된 파일 복사 실패 · "+dest);
            if(File.Exists(dest))File.Replace(scratch,dest,null);
            else File.Move(scratch,dest);
        }
        finally{if(File.Exists(scratch))File.Delete(scratch);}
    }
    static bool LocalVolume(string stage,string dest,string backup)
    {
        try
        {
            string root=Path.GetPathRoot(Path.GetFullPath(stage));
            if(new DriveInfo(root).DriveType!=DriveType.Fixed)return false;
            foreach(var file in new[]{stage,dest,backup})
            {
                if(!Paths.Equals(Path.GetPathRoot(Path.GetFullPath(file)),root))return false;
                for(string parent=Path.GetDirectoryName(Path.GetFullPath(file));parent!=null;parent=Path.GetDirectoryName(parent))
                    if((File.GetAttributes(parent)&FileAttributes.ReparsePoint)!=0)return false;
            }
            return true;
        }
        catch(IOException){return false;}
        catch(UnauthorizedAccessException){return false;}
        catch(ArgumentException){return false;}
    }
    internal static void Replace(string stage,string dest,string backup)
    {
        if(!Active){File.Replace(stage,dest,backup);return;}
        Ensure(Path.GetDirectoryName(dest));
        Plain(dest);Plain(stage);Plain(backup);
        if(File.Exists(backup))throw new IOException("FEM 백업 경로가 이미 존재합니다.");
        if(new FileInfo(stage).Length==0)throw new IOException("빈 FEM을 저장할 수 없습니다.");
        // The desktop work area is private, and the caller already checked
        // the staged file after reopen. On a local volume, replace with a
        // backup in one operation. Never consume the stage across volumes.
        if(LocalVolume(stage,dest,backup))
        {
            File.Replace(stage,dest,backup);
            return;
        }
        File.Copy(dest,backup);
        Publish(stage,dest);
    }
    internal static void WriteLog(string path,string text,bool reset=false)
    {
        if(!Active || String.IsNullOrEmpty(path))return;
        lock(gate)
        {
            try
            {
                string dir=Path.GetDirectoryName(path);
                Ensure(dir);
                var log=Path.Combine(dir,"Panel.log");
                Plain(log);
                var line=DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss")+"  "+text+Environment.NewLine;
                if(reset)File.WriteAllText(log,line,Encoding.UTF8);
                else File.AppendAllText(log,line,Encoding.UTF8);
            }
            catch(IOException){}catch(UnauthorizedAccessException){}
        }
    }
    internal static void Begin(Job job)
    {
        if(!Active || job.Direct)return;
        var folder=Root(job);
        Ensure(folder);
        WriteLog(Path.Combine(folder,"Panel.log"),"Panel 0.99.4 · "+job.Source,true);
    }
    internal static void Export(Job job,string master,string file)
    {
        if(!Active || job.Direct)return;
        string dest=Path.Combine(Root(job),Path.GetFileNameWithoutExtension(master)+"_i.prt");
        if(Paths.Equals(dest,master)||Paths.Equals(dest,job.Source))throw new IOException("원본 파일은 변경할 수 없습니다.");
        lock(gate)
        {
            string source;
            if(owners.TryGetValue(dest,out source) && !Paths.Equals(master,source))
                throw new IOException("이름이 같은 다른 부품의 결과가 있습니다. "+dest);
            owners[dest]=master;
        }
        lock(gate)
            if(copiedPrts.ContainsKey(dest))
                throw new IOException("원본 복사본과 I_PRT 이름이 같습니다. "+dest);
        Publish(file,dest);
        lock(gate)staleModels.Add(dest);
        lock(gate){models[file]=dest;versions[file]=Job.Version(dest);}
        WriteLog(dest,"이상화 저장 · "+Path.GetFileName(dest));
        if(File.Exists(Path.ChangeExtension(dest,".fem")) || File.Exists(Path.ChangeExtension(dest,null)+"_thermal.fem"))
            WriteLog(dest,"기존 FEM 유지 · FEM 설정 탭에서 다시 생성하면 교체됩니다.");
    }
    // NX FileNew and all editing steps use a different private basename.
    // The published FEM and the assembly map use the requested I_PRT stem.
    internal static string WorkingFem(Job j)
    {
        return Paths.Equals(Path.GetFileNameWithoutExtension(j.Fem),Path.GetFileNameWithoutExtension(Model(j.Ideal)))?
            "PL_work_"+Guid.NewGuid().ToString("N").Substring(0,12)+".fem":Path.GetFileName(j.Fem);
    }
    internal static string PublishFem(string input,string staged)
    {
        if(!Active)return staged;
        string dir=Path.GetDirectoryName(input);
        string stem=Path.GetFileNameWithoutExtension(input);
        string dest=Path.Combine(dir,stem+(stem.EndsWith("_i",StringComparison.OrdinalIgnoreCase)?".fem":"_i.fem"));
        Publish(staged,dest);
        lock(gate){layerDirs.Remove(dest);staleModels.Remove(input);}
        return dest;
    }
}
}
