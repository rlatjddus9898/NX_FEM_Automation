using System;
using System.IO;
using System.Globalization;
using System.Text;
namespace PanelCore
{
public partial class Flow
{
    static string NullOpticalSummary(double alpha,double ir)
    {
        return String.Format(CultureInfo.InvariantCulture,"Null Shell · Aluminium Top · α {0:R}  ε {1:R} 저장 확인",alpha,ir);
    }
    static void CheckNullOpticalReceipt(string path,int faces,double alpha,double ir)
    {
        var lines=File.ReadAllLines(path,Encoding.UTF8);
        var a=lines.Length==1?lines[0].Split('\t'):new string[0];
        double solar,emission;
        var ci=CultureInfo.InvariantCulture;
        if(a.Length!=7 || a[0]!="NULL" || a[1]!="TOP" || a[4]!="1" || a[5]!=faces.ToString(ci) || a[6]!="Aluminium" ||
           !Double.TryParse(a[2],NumberStyles.Float,ci,out solar) ||
           !Double.TryParse(a[3],NumberStyles.Float,ci,out emission) ||
           !(solar>=0 && solar<=1 && emission>=0 && emission<=1 &&
           Math.Abs(solar-alpha)<=1e-7*Math.Max(1e-8,alpha) && Math.Abs(emission-ir)<=1e-7*Math.Max(1e-8,ir)))
            throw new InvalidDataException("Null Shell · Top 광학값 또는 셸 형식 확인 실패 · "+Path.GetFileName(path));
    }
    static string NullSettings(int count,double alpha,double ir)
    {
        var ci=CultureInfo.InvariantCulture;
        return "NullCount="+count.ToString(ci)+"\r\nNullAlpha="+alpha.ToString("R",ci)+"\r\nNullEmissivity="+ir.ToString("R",ci)+"\r\n";
    }
    bool ApplyNullOptics(Job j,string run,string stage,int count,double alpha,double ir,bool combine=false)
    {
        LayerSpec.CheckNullOptics(alpha,ir);
        string work=Directory.CreateDirectory(Path.Combine(run,"null-optics")).FullName;
        string options=SweepReferences(j)+"WorkPart="+ResultPaths.Model(j.Ideal)+"\r\nNativeSweep=True\r\nLayerPhase=NullOptics\r\n"+
            "LayerX=1,0,0\r\nLayerY=0,1,0\r\nLayerZ=0,0,1\r\nLayerGap=0\r\n"+
            NullSettings(count,alpha,ir);
        File.Copy(Path.Combine(j.Folder,"sweep-template.txt"),Path.Combine(work,"sweep-template.txt"));
        foreach(string name in new[]{"optical-types.tsv","optical-factory.tsv","optical-seed.xml"})
        {
            string source=Path.Combine(run,name);
            if(File.Exists(source))File.Copy(source,Path.Combine(work,name));
        }
        LayerAt(68,"Null Shell · Aluminium · Top 광학값 적용");
        RunCoat(work,"coat",stage,options,false);
        string updated=Path.Combine(work,"null-optics-updated.tsv");
        CheckNullOpticalReceipt(updated,count,alpha,ir);
        Cancelled();
        // A full property pass already reopens the same saved FEM. Carry
        // only the optical link description, never a live collector or tag.
        var links=Path.Combine(work,"null-names-updated.tsv");
        if(combine && File.Exists(links) && File.Exists(Path.Combine(work,"null-radiation-updated.tsv")))
        {
            File.Copy(links,Path.Combine(run,"null-names-updated.tsv"));
            File.Copy(updated,Path.Combine(run,"null-optics-updated.tsv"));
            LayerAt(80,"Null Shell · 물성과 함께 저장본 재검증");
            return true;
        }
        string before=Dig(stage);
        LayerAt(80,"Null Shell · 저장본 재열기 및 Top 광학값 확인");
        RunCoat(work,"coatcheck",stage,options,false);
        if(Dig(stage)!=before)throw new InvalidDataException("Null Shell 광학값 재조회 중 FEM 변경");
        string read=Path.Combine(work,"null-optics-readback.tsv");
        CheckNullOpticalReceipt(read,count,alpha,ir);
        File.Copy(updated,Path.Combine(run,Path.GetFileName(updated)));
        File.Copy(read,Path.Combine(run,Path.GetFileName(read)));
        return false;
    }
}
}
