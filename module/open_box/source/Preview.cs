using System;
using System.IO;
using System.Linq;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using ModuleView;
using Map=System.Collections.Generic.Dictionary<string,object>;

public sealed partial class PanelDesk {
    static Action<BinaryReader,BinaryWriter> compute;
    static object[] ListOf(object o){return ((IEnumerable)o).Cast<object>().ToArray();}
    static double[] Vector(object o){return ListOf(o).Select(x=>Convert.ToDouble(x,CultureInfo.InvariantCulture)).ToArray();}
    static BinaryReader Geometry(Map data,double target,out double[][] axes){
        var input=new MemoryStream();var output=new MemoryStream();
        axes=A(data,"axes").Select(Vector).ToArray();
        var blocks=A(data,"blocks");var gauges=Vector(data["gauges"]);
        using(var w=new BinaryWriter(input,Utf,true)){
            w.Write(500);w.Write(target==0?1:5);w.Write(blocks.Length);
            w.Write(target);w.Write(gauges[0]);w.Write(gauges[1]);
            foreach(var p in axes)foreach(var d in p)w.Write(d);
            foreach(var block in blocks)foreach(var v in ListOf(block).Skip(1))foreach(var d in Vector(v))w.Write(d);
        }
        input.Position=0;
        using(var r=new BinaryReader(input))using(var w=new BinaryWriter(output,Utf,true))compute(r,w);
        output.Position=0;var result=new BinaryReader(output);
        if(result.ReadInt32()!=500)throw new InvalidDataException("메시 계산 버전");
        return result;
    }
    static readonly int[] faces={0,2,3,1,4,5,7,6,0,1,5,4,2,6,7,3,0,4,6,2,1,3,7,5};
    static Scene37 Solid(Map data){
        double[][] frame;
        var coords=new List<float>();int pieces=0;
        using(var r=Geometry(data,0,out frame)){
            foreach(var b in A(data,"blocks")){
                int count=r.ReadInt32();pieces+=count;
                if(pieces>60000)throw new InvalidDataException("표시 가능한 Split 개수 초과");
                for(int n=0;n<count;n++){
                    double[] p={r.ReadDouble(),r.ReadDouble(),r.ReadDouble(),r.ReadDouble(),r.ReadDouble(),r.ReadDouble()};
                    foreach(int j in faces)for(int k=0;k<3;k++)
                        coords.Add((float)(p[(j&1)*3]*frame[0][k]+p[1+(j>>1&1)*3]*frame[1][k]+p[2+(j>>2)*3]*frame[2][k]));
                }
            }
        }
        return new Scene37{After=coords.ToArray(),Quads=true,Caption="Split  "+pieces+"개"};
    }
    static Scene37 Estimated(Map data,double target,out int count){
        if(target==0){
            var box=ListOf(A(data,"blocks")[0]);var a=Vector(box[1]);var b=Vector(box[2]);
            target=Math.Sqrt(Enumerable.Range(0,3).Sum(k=>(b[k]-a[k])*(b[k]-a[k])));
        }
        double[][] frame;
        using(var r=Geometry(data,target,out frame)){
            count=r.ReadInt32();
            if(count>120000)return Solid(data);
            for(int i=0;i<3;i++)r.ReadDouble();
            var points=new float[3*r.ReadInt32()];if(r.ReadInt32()!=count)throw new InvalidDataException("QUAD4 수 불일치");
            for(int i=0;i<points.Length;i++)points[i]=(float)r.ReadDouble();
            var mesh=new float[12*count];int j=0;
            for(int i=0;i<count;i++){
                for(int k=0;k<4;k++){int start=3*r.ReadInt32();for(int a=0;a<3;a++)mesh[j++]=points[start+a];}
                r.ReadInt32();r.ReadDouble();
            }
            return new Scene37{Quads=true,After=mesh,Caption="예상 QUAD4"};
        }
    }
    static Scene37 Actual(string file,int count){
        if(String.IsNullOrEmpty(file)||!File.Exists(file)||count>120000||new FileInfo(file).Length!=48L*count)return null;
        float[] data=new float[12*count];Buffer.BlockCopy(File.ReadAllBytes(file),0,data,0,48*count);
        return new Scene37{After=data,Quads=true,Caption="저장된 QUAD4"};
    }
    static float[] ReadOriginal(string file,long offset,int count){
        if(count<1||count>1500000)throw new InvalidDataException("3D 원본 표시 범위");
        var faces=new float[count*9];var buf=new byte[Math.Min(65536,count*36)];
        using(var f=File.OpenRead(file)){
            f.Position=offset;
            for(int i=0;i<36*count;){
                int n=f.Read(buf,0,Math.Min(buf.Length,36*count-i));
                if(n==0)throw new EndOfStreamException("원본 3D 데이터 누락");
                Buffer.BlockCopy(buf,0,faces,i,n);i+=n;
            }
        }
        return faces;
    }
    static void PreviewTest(){
        var data=Json.Deserialize<Map>(@"{""blocks"":[[""BOX"",[0,0,0],[100,60,30]],[""FOOT"",[-12,2,0],[0,14,5]]],""gauges"":[1,0],""axes"":[[1,0,0],[0,1,0],[0,0,1]]}");
        var solid=Solid(data);
        int n,m;
        if(solid.After.Min()!=-12||solid.After.Max()!=100||solid.After.Length%72!=0)throw new Exception("Split");
        var a=Estimated(data,0,out n);var b=Estimated(data,5,out m);
        if(n<7||m<=n||a.After.Length!=12*n||b.After.Length!=12*m)throw new Exception("preview");
        var cam=new Camera37();cam.Fit(solid);if(Math.Abs(cam.X-44)>.0001)throw new Exception("camera");
        Console.WriteLine("Split / QUAD4 preview "+n+" / "+m);
    }
}
