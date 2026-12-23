using System;
using System.IO;
using System.Linq;
using System.Diagnostics;
using System.Collections.Generic;
using System.Globalization;

namespace PanelCore
{
    // Per desktop session only. The cache contains numbers and validated
    // descriptor data. Never hold NX objects, tags, material values or proofs.
    internal static class Performance99
    {
        static readonly Dictionary<string,double> sizes=new Dictionary<string,double>(StringComparer.Ordinal);
        static Dictionary<string,byte[]> hints;
        static string opticalKey;
        static readonly object gate=new object();
        internal static void Clear()
        {
            lock(gate){sizes.Clear();hints=null;opticalKey=null;}
        }
        internal static double LastSize(string key)
        {
            lock(gate){double n;return key!="" && sizes.TryGetValue(key,out n)?n:0;}
        }
        internal static void AcceptSize(string key,double size)
        {
            if(key=="" || !(size>0 && size<double.PositiveInfinity))return;
            lock(gate){sizes[key]=size;}
        }
        internal static void Forget(string key)
        {
            lock(gate)if(opticalKey==key){hints=null;opticalKey=null;}
        }
        internal static bool Restore(string key,string folder)
        {
            Dictionary<string,byte[]> copy;
            lock(gate)copy=key!="" && key==opticalKey?hints:null;
            if(copy==null)return false;
            var files=new List<string>();
            try
            {
                foreach(var p in copy)
                {
                    string path=Path.Combine(folder,p.Key);
                    using(var stream=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                    {
                        files.Add(path);stream.Write(p.Value,0,p.Value.Length);
                    }
                }
                return true;
            }
            catch(IOException){foreach(string file in files)File.Delete(file);return false;}
        }
        internal static void Remember(string key,string folder)
        {
            if(String.IsNullOrEmpty(key))return;
            try
            {
                var copy=new Dictionary<string,byte[]>();
                foreach(string file in new[]{"optical-types.tsv","optical-factory.tsv","optical-seed.xml"})
                {
                    string path=Path.Combine(folder,file);
                    if(!File.Exists(path))continue;
                    if(new FileInfo(path).Length>1048576)return;
                    if(file.EndsWith(".tsv"))
                    {
                        var lines=File.ReadAllLines(path);
                        if(lines.Length==0 || lines.Any(line=>{
                            string[] cells=line.Split('\t');
                            return cells.Length!=4 || cells[3]!="3" || cells.Take(3).Any(String.IsNullOrWhiteSpace);
                        }))return;
                    }
                    copy.Add(file,File.ReadAllBytes(path));
                }
                if(!copy.ContainsKey("optical-types.tsv"))return;
                string radio=Path.Combine(folder,"optnative","radiation-top.tsv");
                if(File.Exists(radio) && File.Exists(Path.Combine(folder,"optnative","coat.ok")) &&
                   new FileInfo(radio).Length<=65536)copy.Add("optical-radiation-hints.tsv",File.ReadAllBytes(radio));
                lock(gate){opticalKey=key;hints=copy;}
            }
            catch(IOException){}
            catch(UnauthorizedAccessException){}
        }
    }

    public partial class Flow
    {
        string timingOutput="";
        string discoveryKey="",reuseFolder="";
        internal static string RunnerStamp(string chosen)
        {
            var runner=FindNx("run_journal.exe",chosen);
            return FileStamp(runner)+"|"+Environment.GetEnvironmentVariable("UGII_BASE_DIR")+"|"+
                Environment.GetEnvironmentVariable("UGII_TEMPLATE_DIR")+"|"+Environment.GetEnvironmentVariable("UGII_LANG");
        }
        static string FileStamp(string filename)
        {
            if(!File.Exists(filename))return filename??"";
            var info=new FileInfo(filename);
            return info.FullName+"|"+info.Length+"|"+info.LastWriteTimeUtc.Ticks;
        }
        string DiscoveryKey(string runner,string folder)
        {
            if(!ResultPaths.Active)return "";
            try
            {
                string proof=Path.Combine(folder,"sweep-cae-template.txt");
                if(!File.Exists(proof))return "";
                var line=File.ReadAllText(proof).Trim();
                var parts=line.Split('|');
                if(parts.Length!=3 || parts[1]!="Millimeters" || parts[2].Length==0)return "";
                return RunnerStamp(runner)+"\n"+line+"\n"+FileStamp(parts[2])+"\n"+
                    File.ReadAllText(Path.Combine(folder,"sweep-template.txt")).Trim()+"\n"+
                    String.Join("\n",OpticalCatalogs(runner).Take(8).Select(FileStamp));
            }
            catch(IOException){return "";}
            catch(UnauthorizedAccessException){return "";}
            catch(ArgumentException){return "";}
        }
        internal void PrepareDiscovery(string runner,string folder,string src,string plus)
        {
            reuseFolder="";
            discoveryKey=plus.Contains("CoatProfile=Isolated")?"":DiscoveryKey(runner,folder);
            if(Performance99.Restore(discoveryKey,folder))
            {
                reuseFolder=folder;
                SpeedLog("검증된 광학 필드 정보 재사용 · 현재 FEM의 카드와 값은 재검증");
                return;
            }
            ProbeOpticalCatalog(runner,folder,src,plus);
            ProbeNativeOptics(runner,folder,src,plus);
        }
        internal static int CountTrials(string run)
        {
            try{return File.ReadLines(Path.Combine(run,"sweep-attempts.csv")).Skip(1).Count();}
            catch(IOException){return 0;}
            catch(UnauthorizedAccessException){return 0;}
        }
        sealed class OnExit:IDisposable
        {
            readonly Action finish;
            internal OnExit(Action f){finish=f;}
            public void Dispose(){finish();}
        }
        IDisposable TimingTarget(string file)
        {
            string previous=timingOutput;timingOutput=file;
            return new OnExit(()=>timingOutput=previous);
        }
        void SpeedLog(string text)
        {
            log(text);
            if(!String.IsNullOrEmpty(timingOutput))ResultPaths.WriteLog(timingOutput,text);
        }
        IDisposable TimeNx(string label,string file)
        {
            var timer=Stopwatch.StartNew();
            return new OnExit(()=>{
                timer.Stop();
                SpeedLog("NX 소요시간 · "+label+" · "+Path.GetFileName(file)+" · "+
                    timer.Elapsed.TotalSeconds.ToString("0.000",CultureInfo.InvariantCulture)+" s");
            });
        }
    }
}
