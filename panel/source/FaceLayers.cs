using System;
using System.Collections.Generic;
using System.Linq;
using System.IO;
using System.Text;
using System.Globalization;
using System.Xml.Serialization;
namespace PanelCore
{
public class LayerMaterial
{
    public string Name="";
    public double Thickness,Rho,Cp,Kx,Ky,Kz,Alpha,Emissivity;
    public void Check(bool core)
    {
        if(String.IsNullOrWhiteSpace(Name)||Name.IndexOfAny(new[]{'\r','\n','\t'})>=0)
            throw new InvalidDataException("재료명을 입력하세요.");
        if(!core) Ky=Kz=Kx;
        else Thickness=0;
        if(new[]{Rho,Cp,Kx,Ky,Kz,core?1:Thickness}.Any(v=>!(v>0 && v<double.PositiveInfinity)))
            throw new InvalidDataException(Name+" · 두께, 밀도, 비열, 열전도도는 양수여야 합니다.");
        if(!(Alpha>=0 && Alpha<=1 && Emissivity>=0 && Emissivity<=1))
            throw new InvalidDataException(Name+" · 흡수율과 방사율은 0~1 범위입니다.");
    }
}
public class LayerSpec
{
    public LayerMaterial Upper=new LayerMaterial(),Core=new LayerMaterial(),Lower=new LayerMaterial();
    public double Offset=2;
    public double NullAlpha=.13,NullEmissivity=.03;
    public static void CheckNullOptics(double alpha,double ir)
    {
        if(!(alpha>=0 && alpha<=1 && ir>=0 && ir<=1))
            throw new InvalidDataException("Null Shell · 태양흡수율과 적외선 방사율은 각각 0~1이어야 합니다.");
    }
    static LayerMaterial SheetDefault()
    {
        return new LayerMaterial{Name="AL2024-T3",Thickness=1,Rho=2780,Cp=875,Kx=121,Ky=121,Kz=121,Alpha=.13,Emissivity=.03};
    }
    public static LayerSpec Defaults()
    {
        return new LayerSpec{Upper=SheetDefault(),Lower=SheetDefault(),Core=new LayerMaterial{
            Name="Honeycomb_CORE_AL",Rho=200,Cp=900,Kx=2,Ky=2,Kz=3,Alpha=.13,Emissivity=.03}};
    }
    public string FemHash="";
    public void Check()
    {
        if(!(Offset>0 && Offset<1e8)) throw new InvalidDataException("외면 기준 오프셋을 확인하세요.");
        Upper.Check(false); Core.Check(true); Lower.Check(false);
        CheckNullOptics(NullAlpha,NullEmissivity);
        Upper.Name=Upper.Name.Trim();Lower.Name=Lower.Name.Trim();Core.Name=Core.Name.Trim();
        if(String.Equals(Core.Name,Upper.Name,StringComparison.OrdinalIgnoreCase) ||
           String.Equals(Core.Name,Lower.Name,StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("코어와 셸은 서로 다른 재료명을 사용하세요.");
        if(String.Equals(Upper.Name,Lower.Name,StringComparison.OrdinalIgnoreCase) &&
           (Upper.Name!=Lower.Name || Upper.Rho!=Lower.Rho || Upper.Cp!=Lower.Cp || Upper.Kx!=Lower.Kx))
            throw new InvalidDataException("열물성이 다른 상하부 셸은 서로 다른 재료명이 필요합니다.");
    }
    public static LayerSpec Read(string path)
    {
        using(var f=File.OpenRead(path)) return (LayerSpec)new XmlSerializer(typeof(LayerSpec)).Deserialize(f);
    }
    public void Write(string path)
    {
        using(var f=File.Create(path)) new XmlSerializer(typeof(LayerSpec)).Serialize(f,this);
    }
}
internal class FaceLayers
{
    static readonly CultureInfo CI=CultureInfo.InvariantCulture;
    static string R(double d) {return d.ToString("R",CI);}
    static string XYZ(P v,string s) {return R(v.x)+s+R(v.y)+s+R(v.z);}
    internal Frame axes;
    internal List<P> points;
    internal List<int[]> cells=new List<int[]>();
    internal List<int> layers=new List<int>(),labels=new List<int>();
    internal List<int[]> links=new List<int[]>();
    internal int firstSheet,coreNodes;
    internal double[] area=new double[3];
    internal LayerSpec spec;
    static Frame Infer(SweepSurface s)
    {
        var p=s.Vertices;
        var n=s.Plane.z;
        var normal=s.Faces.Select(q=>(p[q.C]-p[q.A]).Cross(p[q.D]-p[q.B]))
            .Where(v=>v.Len>1e-10).OrderByDescending(v=>Math.Abs(v.Unit.Dot(n))).First().Unit.Canon;
        P y=normal.Cross(Math.Abs(normal.x)<.85?new P(1,0):new P(0,1)).Unit;
        return new Frame{x=y.Cross(normal),y=y,z=normal,h=1};
    }
    internal int nullFaces;
    // SweepSurface already removed faces sharing the same four FE labels.
    // Two mated solids may have different labels at coincident corners.
    // Use the same 1e-5 mm position keys as the journal to cancel these pairs.
    internal static List<SweepSurface.Face> NullBoundary(SweepSurface surface)
    {
        var faces=new Dictionary<string,SweepSurface.Face?>(StringComparer.Ordinal);
        foreach(var f in surface.Faces)
        {
            string[] corners=new string[4];
            int i=0;
            foreach(int index in new[]{f.A,f.B,f.C,f.D})
            {
                P p=surface.Vertices[index];
                corners[i++]=Math.Round(p.x*1e5).ToString(CI)+":"+Math.Round(p.y*1e5).ToString(CI)+":"+Math.Round(p.z*1e5).ToString(CI);
            }
            Array.Sort(corners,StringComparer.Ordinal);
            string key=String.Join("/",corners);
            SweepSurface.Face? found;
            if(!faces.TryGetValue(key,out found))faces.Add(key,f);
            else if(found.HasValue)faces[key]=null;
            else throw new InvalidDataException("Null Shell · 동일한 좌표의 코어 면이 세 개 이상입니다.");
        }
        return faces.Values.Where(n=>n.HasValue).Select(n=>n.Value).ToList();
    }
    internal static void ReadLabels(string folder,int[] nodes,int[] ids)
    {
        foreach(string line in File.ReadLines(Path.Combine(folder,"sweep-labels.csv")))
        {
            var a=line.Split(',');
            if(a.Length!=3 || (a[0]!="N" && a[0]!="E")) throw new InvalidDataException("NX 번호 형식 오류");
            var arr=a[0]=="N"?nodes:ids;
            int i=int.Parse(a[1])-1;
            if(arr[i]!=0) throw new InvalidDataException("NX 번호 중복");
            arr[i]=int.Parse(a[2]);
        }
        foreach(var arr in new[]{nodes,ids})
            if(arr.Any(x=>x<=0)||arr.Distinct().Count()!=arr.Length) throw new InvalidDataException("NX 번호 누락 또는 중복");
    }
    internal static FaceLayers Build(string folder,Frame frame,LayerSpec settings,bool countNullFaces=false)
    {
        settings.Check();
        string result=File.ReadAllText(Path.Combine(folder,"sweep-result.txt")).Trim();
        if(File.ReadAllText(Path.Combine(folder,"sweep-verified.txt")).Trim()!="CAE|High|CommitMesh|"+result)
            throw new InvalidDataException("3D FEM 검증 기록이 일치하지 않습니다.");
        var s=SweepResult.Read(folder).Surface;
        var m=new FaceLayers{axes=frame??Infer(s),spec=settings,points=s.Vertices.ToList(),coreNodes=s.NodeCount,firstSheet=s.HexCount};
        if(countNullFaces)
        {
            m.nullFaces=NullBoundary(s).Count;
            if(m.nullFaces==0)throw new InvalidDataException("Null Shell을 생성할 코어 자유면이 없습니다.");
        }
        m.axes.Validate();
        var ids=new int[s.HexCount];
        var nodes=new int[s.NodeCount];
        ReadLabels(folder,nodes,ids);
        m.labels.AddRange(nodes);
        foreach(var line in File.ReadLines(Path.Combine(folder,"core.csv")))
        {
            m.cells.Add(line.Split(',').Skip(1).Select(t=>int.Parse(t)-1).ToArray());
            m.layers.Add(0);
        }
        m.elem.AddRange(ids);
        return AddSheets(m,s,nodes.Max(),ids.Max());
    }
    // The viewer uses exactly the same cap selection and local normals.
    // No label lookup, file export or solver call is needed for display.
    internal static FaceLayers DisplaySheets(SweepSurface s,Frame frame)
    {
        var local=frame==null?Infer(s):new Frame{x=frame.x,y=frame.y,z=frame.z,o=frame.o,h=frame.h};
        var m=new FaceLayers{axes=local,spec=LayerSpec.Defaults(),
            points=s.Vertices.ToList(),coreNodes=s.Vertices.Length};
        m.axes.Validate();
        return AddSheets(m,s,0,0);
    }
    static FaceLayers AddSheets(FaceLayers m,SweepSurface s,int last,int el)
    {
        var settings=m.spec;
        var p=s.Vertices;
        var z=m.axes.z;
        var w=p.Select(v=>m.axes.Local(v).z).ToArray();
        double max=w.Max(),min=w.Min(),tol=Math.Min(.0001,(max-min)*.001);
        if(max-min<1e-6) throw new InvalidDataException("코어 두께 오류");
        m.axes.h=max-min;
        var covered=new HashSet<int>();
        for(int side=1;side<=2;side++)
        {
            var map=new Dictionary<int,int>();
            var outward=z*(side==1?1:-1);
            double level=side==1?max:min;
            foreach(var f in s.Faces)
            {
                var q=new[]{f.A,f.B,f.C,f.D};
                if(q.Any(i=>Math.Abs(w[i]-level)>tol)) continue;
                double signed=(p[q[2]]-p[q[0]]).Cross(p[q[3]]-p[q[1]]).Dot(outward)*.5;
                if(Math.Abs(signed)<1e-12) throw new InvalidDataException("퇴화된 표피 요소");
                if(signed<0) Array.Reverse(q);
                m.area[side]+=Math.Abs(signed);
                foreach(int i in q)
                {
                    covered.Add(i);
                    if(map.ContainsKey(i)) continue;
                    map[i]=m.points.Count;
                    m.links.Add(new[]{side,i,m.points.Count});
                    m.points.Add(p[i]+outward*settings.Offset);
                    m.labels.Add(checked(++last));
                }
                m.cells.Add(q.Select(i=>map[i]).ToArray());m.layers.Add(side);m.elem.Add(checked(++el));
            }
            if(map.Count==0) throw new InvalidDataException("평면 표피를 추출할 수 없습니다.");
        }
        if(Math.Abs(m.area[1]-m.area[2])>1e-5*Math.Max(m.area[1],m.area[2]) ||
           Enumerable.Range(0,w.Length).Any(i=>(max-w[i]<=tol||w[i]-min<=tol)&&!covered.Contains(i)) ||
           s.Faces.Any(f=>Math.Abs((p[f.C]-p[f.A]).Cross(p[f.D]-p[f.B]).Unit.Dot(z))>.999999 &&
                          Math.Min(max-w[f.A],w[f.A]-min)>tol))
            throw new InvalidDataException("단차 또는 상하 면적 차이로 표피 전체를 확인할 수 없습니다.");
        return m;
    }
    internal List<int> elem=new List<int>();
    LayerMaterial Mat(int k) {return k==0?spec.Core:k==1?spec.Upper:spec.Lower;}
    void Scalar(StreamWriter f,string key,Func<int,double> value)
    {
        f.WriteLine("SCALARS "+key+" double 1\nLOOKUP_TABLE default");
        foreach(int i in layers) f.WriteLine(R(value(i)));
    }
    void Vtk(string path)
    {
        using(var f=new StreamWriter(path,false,new UTF8Encoding(false)))
        {
            f.WriteLine("# vtk DataFile Version 3.0\nPanelLab mm / SI materials / 0 core 1 upper 2 lower\nASCII\nDATASET UNSTRUCTURED_GRID");
            f.WriteLine("POINTS "+points.Count+" double");
            foreach(var p in points) f.WriteLine(XYZ(p," "));
            f.WriteLine("CELLS "+cells.Count+" "+(9L*firstSheet+5L*(cells.Count-firstSheet)));
            foreach(var q in cells) f.WriteLine(q.Length+" "+String.Join(" ",q));
            f.WriteLine("CELL_TYPES "+cells.Count);
            foreach(int k in layers) f.WriteLine(k==0?12:9);
            f.WriteLine("POINT_DATA "+points.Count+"\nSCALARS node_label int 1\nLOOKUP_TABLE default");
            foreach(int i in labels) f.WriteLine(i);
            f.WriteLine("CELL_DATA "+cells.Count+"\nSCALARS element_label int 1\nLOOKUP_TABLE default");
            foreach(int i in elem) f.WriteLine(i);
            Scalar(f,"layer",k=>k);Scalar(f,"density_kg_m3",k=>Mat(k).Rho);Scalar(f,"cp_J_kgK",k=>Mat(k).Cp);
            Scalar(f,"sheet_mm",k=>Mat(k).Thickness);Scalar(f,"radiation_requested",k=>k==0?0:1);
            Scalar(f,"solar_absorptivity",k=>k==0?-1:Mat(k).Alpha);
            Scalar(f,"ir_emissivity",k=>k==0?-1:Mat(k).Emissivity);
            Scalar(f,"Kx",k=>Mat(k).Kx);Scalar(f,"Ky",k=>Mat(k).Ky);Scalar(f,"Kz",k=>Mat(k).Kz);
            f.WriteLine("TENSORS conductivity_global_W_mK double");
            foreach(int k in layers)
            {
                var a=Mat(k);var x=axes.x;var y=axes.y;var z=axes.z;
                f.WriteLine(XYZ(x*(a.Kx*x.x)+y*(a.Ky*y.x)+z*(a.Kz*z.x)," "));
                f.WriteLine(XYZ(x*(a.Kx*x.y)+y*(a.Ky*y.y)+z*(a.Kz*z.y)," "));
                f.WriteLine(XYZ(x*(a.Kx*x.z)+y*(a.Ky*y.z)+z*(a.Kz*z.z)," "));
            }
        }
    }
    static string Fields(params int[] a) {return String.Concat(a.Select(i=>i.ToString(CI).PadLeft(10)));}
    static string Coord(double d) {return (d*.001).ToString("0.0000000000000000E+000",CI).Replace('E','D').PadLeft(25);}
    void Unv(string path,bool sheetsOnly)
    {
        using(var f=new StreamWriter(path,false,Encoding.ASCII))
        {
            f.WriteLine("    -1\n  2411");
            for(int i=sheetsOnly?coreNodes:0;i<points.Count;i++)
            {
                var p=points[i];f.WriteLine(Fields(labels[i],1,1,7));
                f.WriteLine(Coord(p.x)+Coord(p.y)+Coord(p.z));
            }
            f.WriteLine("    -1\n    -1\n  2412");
            for(int i=sheetsOnly?firstSheet:0;i<cells.Count;i++)
            {
                int k=layers[i];
                f.WriteLine(Fields(elem[i],k==0?115:94,k+1,k+1,k+2,cells[i].Length));
                f.WriteLine(Fields(cells[i].Select(j=>labels[j]).ToArray()));
            }
            f.WriteLine("    -1\n    -1\n  2467");
            for(int k=sheetsOnly?1:0;k<3;k++)
            {
                var members=Enumerable.Range(0,cells.Count).Where(i=>layers[i]==k).ToArray();
                f.WriteLine(Fields(k+1,0,0,0,0,0,0,members.Length));
                f.WriteLine(new[]{"PANEL_CORE","UPPER_FACESHEET","LOWER_FACESHEET"}[k]);
                for(int i=0;i<members.Length;i+=2)
                {
                    string row=Fields(8,elem[members[i]],0,0);
                    if(i+1<members.Length) row+=Fields(8,elem[members[i+1]],0,0);
                    f.WriteLine(row);
                }
            }
            f.WriteLine("    -1");
        }
    }
    internal void Export(string dir)
    {
        Directory.CreateDirectory(dir);
        spec.Write(Path.Combine(dir,"properties.xml"));
        Vtk(Path.Combine(dir,"sandwich.vtk"));
        Unv(Path.Combine(dir,"sandwich.unv"),false);
        Unv(Path.Combine(dir,"facesheets.unv"),true);
        using(var f=new StreamWriter(Path.Combine(dir,"interfaces.csv"),false,Encoding.UTF8))
        {
            f.WriteLine("side,core_node,sheet_node,offset_mm");
            foreach(var a in links) f.WriteLine(a[0]+","+labels[a[1]]+","+labels[a[2]]+","+R(spec.Offset));
        }
        using(var f=new StreamWriter(Path.Combine(dir,"materials.csv"),false,Encoding.UTF8))
        {
            f.WriteLine("layer,material,thickness_mm,rho_kg_m3,cp_J_kgK,Kx_W_mK,Ky_W_mK,Kz_W_mK,solar_absorptivity,ir_emissivity");
            for(int i=0;i<3;i++)
            {
                var a=Mat(i);
                f.WriteLine(new[]{"CORE","UPPER","LOWER"}[i]+",\""+a.Name.Replace("\"","\"\"")+"\","+String.Join(",",new[]{i==0?axes.h:a.Thickness,a.Rho,a.Cp,a.Kx,a.Ky,a.Kz}.Select(R))+(i==0?",,":","+R(a.Alpha)+","+R(a.Emissivity)));
            }
        }
        File.WriteAllText(Path.Combine(dir,"axes.txt"),"Local X "+XYZ(axes.x," ")+"\r\nLocal Y "+XYZ(axes.y," ")+"\r\nLocal Z "+XYZ(axes.z," ")+"\r\nHEXA8 "+firstSheet+"\r\nUpper QUAD4 "+layers.Count(k=>k==1)+"\r\nLower QUAD4 "+layers.Count(k=>k==2)+"\r\nUNV geometry in metres, VTK in mm. No solver contacts or material cards in UNV.\r\n",Encoding.UTF8);
    }
    internal static string Save(Job j,LayerSpec cfg)
    {
        j.CheckMesh();
        cfg.FemHash=j.FemHash;
        var model=Build(j.Folder,Flow.IsVerifiedPanel(j.Ideal)?Design.Read(j.Ideal+".panel-boundary").f:null,cfg);
        string parent=ResultPaths.Layers(j.Fem);
        string temp=Path.Combine(parent,Guid.NewGuid().ToString("N"));
        string target=Path.Combine(parent,DateTime.Now.ToString("yyyyMMdd_HHmmss_fff")+"_"+Path.GetFileName(temp).Substring(0,5));
        try
        {
            model.Export(temp);j.CheckMesh();
            Directory.Move(temp,target);
            return target;
        }
        finally {if(Directory.Exists(temp)) Directory.Delete(temp,true);}
    }
}
}
