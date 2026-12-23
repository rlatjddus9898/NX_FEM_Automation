using System;
using System.IO;
using System.Linq;
using System.Text;

namespace PanelCore
{
internal static class SweepViewTests
{
    internal static void Run(string dir, Action<string> log)
    {
        var folder=Path.Combine(dir,"sweep-view");
        Directory.CreateDirectory(folder);
        var nodes=new P[12];
        for (int i=0;i<12;i++)
            nodes[i]=new P(i%3,(i/3)%2,i/6);
        var hexes=new[] { new[]{0,1,4,3,6,7,10,9}, new[]{1,2,5,4,7,8,11,10} };
        var grid=SweepSurface.FromCells(nodes,hexes);
        Tests.Assert(grid.Faces.Length==10 && grid.HexCount==2 && grid.NodeCount==12,"공유면 제외");
        P normal=new P(.45,-.63,-.43).Unit;
        P along=normal.Cross(new P(0,0,1)).Unit, across=normal.Cross(along);
        P origin=new P(50000,-62000,4080);
        var rotated=SweepSurface.FromCells(nodes.Select(v=>origin+along*v.x+across*v.y+normal*(v.z*.01)).ToArray(),hexes);
        Tests.Assert(Math.Abs(rotated.Plane.z.Dot(normal))>.99999,"임의 좌표계 NX 메시의 초기 시점");
        string path=Path.Combine(folder,"nodes.csv"),core=Path.Combine(folder,"core.csv");
        File.WriteAllLines(path,nodes.Select((p,i)=>(i+1)+","+p),Encoding.UTF8);
        File.WriteAllLines(core,hexes.Select((q,i)=>(i+1)+","+String.Join(",",q.Select(v=>v+1))),Encoding.UTF8);
        var read=SweepSurface.FromNative(folder,12,2);
        Tests.Assert(read.Faces.Length==10 && read.Vertices.SequenceEqual(nodes),"NX HEXA8 표시");
        Tests.Refuse(()=>SweepSurface.FromNative(folder,12,1));
        Tests.Refuse(()=>SweepSurface.FromNative(folder,11,2));
        Tests.Refuse(()=>SweepSurface.FromCells(nodes,new[] { new[]{0,1,2,3,4,5,6,6} }));
        Tests.Refuse(()=>SweepSurface.FromCells(nodes,new[] { new[]{0,1,2,3,4,5,6,12} }));
        File.WriteAllText(core,"2,1,2,5,4,7,8,11,10",Encoding.UTF8);
        Tests.Refuse(()=>SweepSurface.FromNative(folder,12,1));
        var cam=new Camera37 { Elevation=Math.PI/2, Zoom=1, Radius=grid.Radius };
        var raster=new SweepRaster();
        Func<SweepSurface,bool,int[]> draw=(model,edges)=>
            raster.Render(model,model.Plane??new Frame(),model.Centre,cam,280,210,edges,edges).ToArray();
        int[] smooth=draw(read,false), wired=draw(read,true);
        int mid=105*280+140;
        Tests.Assert((smooth[mid]&0xffffff)!=SweepRaster.Background && (wired[mid]&255)<(wired[mid+4]&255),
            "공유면 주변 요소 경계");
        Tests.Assert(wired[mid-39]==wired[mid-32],"사각형 대각선 숨김");
        var review=SweepSurface.FromReview(new float[]{0,0,0,1,0,0,1,1,0});
        Tests.Assert(review.Faces.Length==1 && review.Faces[0].Edges==0,"비교 삼각형");
        Tests.Refuse(()=>SweepSurface.FromReview(new float[]{1,2}));
        var d=Fixtures.Make(4);
        var panel=SweepSurface.FromDesign(d);
        cam.Radius=panel.Radius;
        var shape=draw(panel,false);
        Tests.Assert((shape[mid]&0xffffff)==SweepRaster.Background &&
                       (shape[mid-50]&0xffffff)!=SweepRaster.Background,"대각 개구면 표시");
        Fixtures.Blocks(d,Cut.Plan(d.zones[0],20,true,true,"",delegate{}));
        var cfg=Settings.Sample();
        cfg.Layers=2;
        var preview=Net.Build(d,cfg,delegate{},true);
        var surface=SweepSurface.FromNet(preview);
        cam.Radius=panel.Radius;
        var mesh=draw(surface,true);
        Tests.Assert((mesh[mid]&0xffffff)==SweepRaster.Background &&
                     (mesh[mid-50]&0xffffff)!=SweepRaster.Background &&
                      surface.HexCount==preview.quads.Count*2 && surface.NodeCount==preview.N*3,
                      "두께 방향 두 층 · 관통 개구부");
        // Use connected HEXA8 nodes, just like NX. The visualization-only
        // FromNet fast path emits duplicate points for display side strips.
        var previewCore=SweepSurface.FromCells(Enumerable.Range(1,preview.N*(preview.L+1)).Select(preview.Position).ToArray(),
            Enumerable.Range(0,preview.L).SelectMany(k=>preview.quads.Select(q=>preview.Cell(q,k).Select(t=>t-1).ToArray())).ToArray());
        var before=previewCore.Vertices.ToArray();
        var layers=new PanelDisplay(previewCore,d.f);
        var exploded=layers.View(0,2);
        var exact=layers.View(1,2);
        cam.Radius=exploded.Radius;
        cam.Elevation=.36;cam.Yaw=.36;
        var pixels=draw(exploded,true);
        Func<int,int> red=v=>(v>>16)&255, blue=v=>v&255, green=v=>(v>>8)&255;
        Tests.Assert(pixels.Count(v=>green(v)>red(v)*1.5 && green(v)>blue(v))>50 &&
            pixels.Count(v=>red(v)>blue(v)*1.8 && red(v)>green(v))>50 &&
            pixels.Count(v=>blue(v)>red(v)*1.7 && blue(v)>green(v))>50,
            "분리 화면의 세 가지 층 색상");
        cam.Elevation=Math.PI/2;cam.Yaw=0;cam.Radius=exact.Radius;
        Tests.Assert((draw(exact,true)[mid]&0xffffff)==SweepRaster.Background &&
            before.SequenceEqual(previewCore.Vertices),"실제 시트 간격 · 관통 개구부와 원본 절점 유지");
        log("PASS  Layer raster · distinct upper, core, lower, aperture clear, original nodes unchanged");
        var rough=SweepEstimate.Make(d,cfg,false,30);
        var fine=SweepEstimate.Make(d,cfg,false,10);
        var auto=SweepEstimate.Make(d,cfg,true,10);
        Tests.Assert(rough.HexCount>0 && fine.HexCount>rough.HexCount && auto.HexCount>0 &&
                cfg.Layers==2 && !Object.ReferenceEquals(fine,rough),"수동 크기 변경과 최대 예상 메시");
        string big=SweepWindow.ElementCount(30,false,rough.HexCount,false);
        string small=SweepWindow.ElementCount(10,false,fine.HexCount,false);
        Tests.Assert(big.Contains("예상 요소 수") && big.Contains(rough.HexCount.ToString("N0")+"개") &&
              small.Contains(fine.HexCount.ToString("N0")+"개") && small!=big &&
              SweepWindow.ElementCount(0,true,auto.HexCount,false).StartsWith("자동 크기") &&
              SweepWindow.ElementCount(12.75,false,1360,true).Contains("실제 요소 수"),"화면 하단 예상 및 실제 요소 수 분리");
        log("PASS  Element count · "+big+" / "+small+" / "+SweepWindow.ElementCount(0,true,auto.HexCount,false));
        Tests.Assert(WorkflowFooter.Batch(0,0,2,70)==35 && WorkflowFooter.Batch(35,0,2,12)==35 &&
                WorkflowFooter.Batch(35,1,2,0)==50 && WorkflowFooter.Batch(50,1,2,80)==90 &&
                WorkflowFooter.Batch(90,1,2,100)==99,"재시도 및 완료 전 100% 차단");
        log("PASS  Shared footer · batch progress and retry");
        log("PASS  FEM 비교 화면 · 분할 형상과 개구부 / 요소 외곽면 / NX 절점 및 HEXA8 연결 읽기");
    }
}
}
