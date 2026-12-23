using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Globalization;
namespace PanelCore
{
public partial class Flow
{
    internal void SheetCopy(Job job,string folder,LayerSpec spec)
    {
        job.CheckMesh();
        s=s.ForMesh();s.Bodies="";
        var cfg=new StringBuilder(SweepReferences(job));
        cfg.AppendLine("StandaloneSheets=True");
        cfg.AppendLine("SheetOffset="+spec.Offset.ToString("R",CultureInfo.InvariantCulture));
        foreach(var line in File.ReadLines(Path.Combine(folder,"axes.txt")).Take(3))
        {
            var v=line.Split(' ');
            cfg.AppendLine("Sheet"+v[1]+"="+String.Join(",",v.Skip(2)));
        }
        int i=0;
        foreach(var a in new[]{spec.Core,spec.Upper,spec.Lower})
        {
            string key="SheetMat"+(i++);
            cfg.AppendLine(key+"Name="+a.Name);
            cfg.AppendLine(key+"Values="+String.Join(",",new[]{a.Thickness,a.Rho,a.Cp,a.Kx,a.Ky,a.Kz,a.Alpha,a.Emissivity}
                .Select(v=>v.ToString("R",CultureInfo.InvariantCulture))));
        }
        string output=Path.Combine(folder,"FS_"+Guid.NewGuid().ToString("N").Substring(0,10)+".prt");
        string path=Path.Combine(folder,"NX_log");
        Directory.CreateDirectory(path);
        Run(path,"derive",job.Ideal,output,true,cfg.ToString());
        var rows=File.ReadAllLines(Path.Combine(path,"derive.geometry"));
        if(!rows.Any(x=>x.EndsWith(",Solid")) || rows.Count(x=>x.EndsWith(",Sheet"))<2)
            throw new InvalidDataException("NX 표피 저장 내역을 확인하세요.");
        job.CheckMesh();
    }
}
}
