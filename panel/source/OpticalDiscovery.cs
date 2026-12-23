using System;
using System.IO;
using System.Xml;
using System.Text;
using System.Linq;
using System.Collections.Generic;
namespace PanelCore
{
public partial class Flow
{
    // Local, read-only hints. All types are tested by NX on a throwaway copy.
    // Do not use XML from the project directory or resolve external entities.
    static string[] DescriptorHints(string file)
    {
        var choices=new List<string>();
        var opts=new XmlReaderSettings{DtdProcessing=DtdProcessing.Prohibit,XmlResolver=null,
                    MaxCharactersInDocument=4194304,IgnoreComments=true,IgnoreWhitespace=true};
        using(var reader=XmlReader.Create(file,opts))
        while(choices.Count<32 && reader.Read())
        {
            if(reader.NodeType!=XmlNodeType.Element || !reader.HasAttributes)continue;
            string type="",caption="";
            while(reader.MoveToNextAttribute())
            {
                string key=reader.LocalName.ToUpperInvariant(),v=reader.Value.Trim();
                if(v.Length==0||v.Length>120||v.Any(Char.IsControl)||v.IndexOfAny(new[]{'%', '/', '\\', '<', '>'})>=0)continue;
                if(key=="DESCRIPTORTYPE"||key=="DESCRIPTOR"||key=="TYPENAME")type=v;
                string name=v.ToUpperInvariant().Replace("-","").Replace(" ","").Replace("_","");
                if(name.Contains("THERMOOPTIC")||name.Contains("OPTICALPROPERT")||name.Contains("열광학"))caption=v;
            }
            reader.MoveToElement();
            if(caption=="")continue;
            if(type!=""&&!choices.Contains(type))choices.Add(type);
            if(!choices.Contains(caption))choices.Add(caption);
        }
        return choices.ToArray();
    }
    string[] OpticalTypeHints(string runner)
    {
        var hints=new List<string>();
        var queue=new Queue<Tuple<string,int>>();
        foreach(string root in new[]{CatalogInstallRoot(runner),Environment.GetEnvironmentVariable("UGII_BASE_DIR")}.Distinct())
        {
            if(String.IsNullOrWhiteSpace(root)||!Path.IsPathRooted(root)||!Directory.Exists(root)||!CatalogLocalPath(root)||
                Path.GetFullPath(root).TrimEnd('\\','/').Length<=Path.GetPathRoot(root).Length)continue;
            foreach(string path in CatalogChildren(root))
                if(new[]{"NXCAE","NXCAE_EXTRAS","TMG","SIMULATION"}.Contains(Path.GetFileName(path).ToUpperInvariant()))
                    queue.Enqueue(Tuple.Create(path,0));
        }
        long remaining=48L*1024*1024;int dirs=384,files=384;
        while(queue.Count>0 && dirs-->0 && files>0 && remaining>0 && hints.Count<32)
        {
            Cancelled();var dir=queue.Dequeue();
            if(!Directory.Exists(dir.Item1)||!CatalogLocalPath(dir.Item1))continue;
            foreach(string path in CatalogChildren(dir.Item1))
            {
                if(Directory.Exists(path))
                {
                    if(dir.Item2<5 && queue.Count<384)queue.Enqueue(Tuple.Create(path,dir.Item2+1));
                    continue;
                }
                if(!path.EndsWith(".xml",StringComparison.OrdinalIgnoreCase)||!CatalogLocalPath(path))continue;
                string name=path.ToUpperInvariant();
                if(!new[]{"THERM","OPTIC","TMSG","TMG","MODEL","DESCR","PROPERTY","SPACE"}.Any(k=>name.Contains(k)))continue;
                if(--files<0||remaining<=0||hints.Count>=32)break;
                try
                {
                    long length=new FileInfo(path).Length;
                    if(length>4194304||length>remaining)continue;
                    remaining-=length;
                    foreach(var v in DescriptorHints(path))if(!hints.Contains(v))hints.Add(v);
                }
                catch(IOException){}catch(UnauthorizedAccessException){}catch(XmlException){}
            }
        }
        return hints.Take(32).ToArray();
    }
    void ProbeNativeOptics(string runner,string folder,string source,string plus)
    {
        string types=Path.Combine(folder,"optical-types.tsv");
        bool catalogReady=File.Exists(types);
        if(catalogReady && Directory.Exists(Path.Combine(folder,"optnative")))return;
        string output=Path.Combine(folder,"optical-native.txt"),code="ERROR",copy=null;
        string report="NX 기본 광학 카드 검사 실패";
        try
        {
            Cancelled();
            string dir=Path.Combine(folder,"optnative");
            if(Directory.Exists(dir))throw new IOException("광학 형식 확인 폴더 중복");
            Directory.CreateDirectory(dir);
            string trial=Path.Combine(dir,"pl"+Guid.NewGuid().ToString("N").Substring(0,8)+".fem");
            File.Copy(source,trial,false);copy=trial;
            File.Copy(Path.Combine(folder,"panel.csv"),Path.Combine(dir,"panel.csv"));
            File.WriteAllLines(Path.Combine(dir,"optical-descriptors.txt"),OpticalTypeHints(runner),Encoding.UTF8);
            string args=String.Join("\r\n",plus.Split(new[]{'\r','\n'},StringSplitOptions.RemoveEmptyEntries)
                .Where(line=>!line.StartsWith("LayerPhase=",StringComparison.Ordinal)))+"\r\nLayerPhase=NativeOptics\r\n";
            Run(dir,"coat",trial,"",true,args);
            Cancelled();
            // Retain the catalog data and use just the side-selector evidence.
            if(catalogReady){code="READY";report="기존 광학 카탈로그 유지 · Radiation 선택 항목 검사";return;}
            string result=Path.Combine(dir,"optical-types.tsv");
            var rows=File.ReadAllLines(result,Encoding.UTF8);
            if(rows.Length==0){code="EMPTY";report="NX에 두 광학값을 지원하는 기본 카드가 노출되지 않음";return;}
            foreach(string line in rows)
            {
                var f=line.Split('\t');
                if(f.Length!=4||f[3]!="3"||f.Take(3).Any(String.IsNullOrWhiteSpace))
                    throw new InvalidDataException("광학 형식 검사 결과 손상");
            }
            File.Move(result,types);
            string factory=Path.Combine(dir,"optical-factory.tsv");
            if(File.Exists(factory)&&CatalogLocalPath(factory))
            {
                string[] input=File.ReadAllLines(factory,Encoding.UTF8);
                if(input.Length==1)
                {
                    string[] f=input[0].Split('\t');
                    if(f.Length==4 && f[3]=="3" && !f.Take(3).Any(String.IsNullOrWhiteSpace))
                        File.Move(factory,Path.Combine(folder,"optical-factory.tsv"));
                }
            }
            code="READY";report="NX에서 광학 카드 형식 "+rows.Length+"개 확인";
            string sample=Path.Combine(dir,"optical-seed.xml");
            if(File.Exists(sample)&&CatalogLocalPath(sample)&&new FileInfo(sample).Length>0)
                File.Move(sample,Path.Combine(folder,"optical-seed.xml"));
        }
        catch(OperationCanceledException){throw;}
        catch(Exception ex){report+=" · "+ex.Message;}
        finally
        {
            try{if(copy!=null)File.Delete(copy);}catch(IOException){}catch(UnauthorizedAccessException){}
            File.WriteAllText(output,report,Encoding.UTF8);
            File.WriteAllText(Path.Combine(folder,"optical-native-code.txt"),code,Encoding.UTF8);
            log(report);
        }
    }
}
}
