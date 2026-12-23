"""Cross-stage B-rep -> cleaned geometry -> solid partitions -> mapped elements.

CAD edits and splits use Open CASCADE. No NX/PRT/solver is invoked.
"""
import os
import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path
import cadquery as cq
from test_policy import Kernel, runner, rotated, steps
from test_replace import ReplaceKernel, drilled_and_blended
from test_freeform import freeform_tool
from nx_cad_test import compile_journal, run, SRC

MESH = """
using System;
using PanelCore;
class Check
{
    public static void Main(string[] args)
    {
        System.Threading.Thread.CurrentThread.CurrentCulture = System.Globalization.CultureInfo.InvariantCulture;
        Design d = Design.Read(args[0]);
        var fixedSize = Net.Build(d, new Settings(), Console.WriteLine, true);
        var largest = Net.BuildLargest(d, new Settings(), Console.WriteLine, true);
        foreach (var n in new[]{fixedSize, largest}) Verify(d,n,args[1]);
        if (largest.quads.Count*largest.L > fixedSize.quads.Count*fixedSize.L)
            throw new Exception("Automatic sizing exceeded the known valid fixed seed count");
        Console.WriteLine("MAX " + args[1] + " HEXA8 " + largest.quads.Count*largest.L +
            " fixed " + fixedSize.quads.Count*fixedSize.L + " edge " + largest.MaximumEdge);
    }
    static void Verify(Design d, Net n, string name)
    {
        if (n.ZoneMaxEdges.Length!=d.zones.Count || Array.Exists(n.ZoneMaxEdges,x=>x<=0))
            throw new Exception("Missing size per zone");
        // For two windows and a circle the exact existing walls cut through
        // the circular opening. Check the conforming fallback on that shape.
        bool mixed = name=="three_openings";
        if (n.method!=(mixed ? "Conforming quadrilateral" : "Mapped") ||
            n.minJac < n.s.Jac || n.quads.Count==0 || n.maxAR > n.s.QuadAR ||
            n.maxHex > n.s.HexAR || Math.Abs(n.area-d.Area) > 1e-6*d.Area)
            throw new Exception("Incomplete QUAD/HEXA mesh");
        if (mixed && (d.zones.Count!=23 || n.shared==0))
            throw new Exception("Wall positions or shared links missing");
        foreach (int[] q in n.quads)
        {
            var hex=n.Cell(q,0);
            if (hex.Length!=8) throw new Exception("Missing hexahedron");
            for (int i=0;i<4;i++)
            {
                P span=n.Position(hex[i+4])-n.Position(hex[i]);
                if ((span-d.f.z*(n.s.Core/n.L)).Len>1e-6)
                    throw new Exception("Thickness connectivity error");
            }
        }
        Console.WriteLine("PASS " + n.method + " zones " + d.zones.Count + " J " + n.minJac);
    }
}
"""

def main():
    refs=Path(os.environ["PANEL_NET48_REF"])
    with TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        ex=compile_journal(tmp)
        code=tmp/'Check.cs'
        code.write_text(MESH,encoding='utf-8')
        mesh=tmp/'Mesh.exe'
        subprocess.run(['mcs','-langversion:5','-noconfig','-nostdlib',
            *['-r:'+str(refs/(n+'.dll')) for n in ['mscorlib','System','System.Core']],
            '-out:'+str(mesh),str(code),*[str(SRC/(n+'.cs')) for n in ('Settings','Geometry','Mesh','MaxMesh')]],check=True)
        block = cq.Solid.makeBox(800,600,30)
        rect=cq.Solid.makeBox(200,120,50,(300,240,-5))
        circle=cq.Solid.makeCylinder(60,50,(400,300,-5))
        multiple=block.cut(cq.Solid.makeBox(120,120,50,(140,120,-5)))
        multiple=multiple.cut(cq.Solid.makeBox(140,80,50,(280,410,-5))).cut(cq.Solid.makeCylinder(60,50,(620,240,-5)))
        tri=cq.Workplane('XY').polyline([(0,0),(600,0),(300,520)]).close().extrude(30).val()
        stepped=cq.Solid.makeBox(800,600,26)
        stepped=stepped.fuse(cq.Solid.makeBox(700,600,2,(100,0,26))).fuse(cq.Solid.makeBox(600,600,2,(200,0,28))).clean()
        drilled=block.cut(rect)
        for x in [50,100,150,200]:
            drilled=drilled.cut(cq.Solid.makeCylinder(6,50,(x,75,-5)))
        # Unlabelled, unequal bores, including the exact 25 mm limit. The last
        # two seats belong to their through bores, not two additional holes.
        mixed=block.cut(rect)
        for x,y,radius in [(65,71,3),(181,175,5),(660,530,12.5),(140,485,4),(725,128,6)]:
            mixed=mixed.cut(cq.Solid.makeCylinder(radius,50,(x,y,-5)))
        mixed=mixed.cut(cq.Solid.makeCylinder(9,12,(140,485,23)))
        mixed=mixed.cut(cq.Solid.makeCone(6,11,5,(725,128,25)))
        seat=freeform_tool('loft',depth=4,x=100.,y=100.).translate((0,0,20))
        spline=block.cut(rect).cut(seat).cut(cq.Solid.makeCylinder(2,50,(100,100,-5)))
        spline=spline.cut(freeform_tool('swept',depth=5,x=600.,y=100.).translate((0,0,20)))
        # Opening radii must be removed before the split journal is called.
        rounded = cq.Workplane('XY').box(200,120,50).edges('|Z').fillet(16).val().translate((400,300,15))
        blended_window = rotated(block.cut(rounded.rotate((400,300,0),(400,300,1),19)))
        port = block.cut(circle).Solids()[0]
        rim = [e for e in port.Edges() if e.geomType()=='CIRCLE' and abs(e.Center().z-30)<1.e-5]
        assert len(rim)==1
        blended_port = rotated(port.fillet(2,rim))
        cleaned_window = drilled_and_blended(steps((10.,)), at_step=True).cut(
            cq.Solid.makeBox(40, 30, 28, (85, 35, -3)))
        # Two non-overlapping spans, 1260 mm apart. Their opposed walls
        # differ by 4 mm. Align before using all existing faces to split
        # the entire panel, avoiding a 4 mm strip across the plate.
        remote_ten = cq.Solid.makeBox(1780,500,30).cut(cq.Solid.makeBox(200,125,40,(60,120,-5)),cq.Solid.makeBox(140,94,40,(1520,255,-5)))
        remote = cq.Solid.makeBox(1780,500,30).cut(
            cq.Solid.makeBox(200,125,40,(60,120,-5)),cq.Solid.makeBox(140,100,40,(1520,249,-5)))
        for title, solid, expected, edits in [
            ('stock_remote_ten',rotated(remote_ten),18,{'LEVEL':1,'HOLE':0}),
            ('stock_remote_windows',rotated(remote),18,{'LEVEL':1,'HOLE':0}),
            ('cleanup_then_split',rotated(cleaned_window),8,{'HOLE':1,'BLEND':1,'LEVEL':1}),
            ('bolt_window',drilled,8,{'HOLE':4}),
            ('inner_corners_rotated',blended_window,8,{'BLEND':4,'HOLE':0}),
            ('inner_roundover_rotated',blended_port,12,{'BLEND':1,'HOLE':0}),
            ('mixed_bores_rotated',rotated(mixed),8,{'HOLE':5}),
            ('spline_seat_rotated',rotated(spline),8,{'HOLE':2}),
            ('step_rotated',rotated(stepped),1,{'LEVEL':1}),
            ('window_rotated',rotated(block.cut(rect.rotate((400,300,0),(400,300,1),19))),8,{}),
            ('circle',block.cut(circle),12,{}),
            ('three_openings',multiple,lambda n:n>12,{}),
            ('triangle',tri,3,{})]:
            model=(ReplaceKernel if title in ("cleanup_then_split","stock_remote_windows","stock_remote_ten") else Kernel)(solid)
            r=runner(model)
            status,msg=r.process(False)
            assert status in ('ok','unchanged'), (status,msg)
            assert all(r.count[k]==v for k,v in edits.items()), (title,r.count)
            if title.startswith('stock_remote'):
                assert abs(model.shape.Volume()-(1780*500-200*125-140*104)*30)<.001
                assert sorted(len(f.innerWires()) for f in model.shape.Faces() if f.innerWires())==[2,2]
                assert any(row[0]=='개구부 간 평면 검사' and '반대 법선 1쌍' in row[1] for row in r.report.events)
                print('WINDOWS PASS 1260 mm apart, %d mm to 0 mm before Split'%(10 if title.endswith('ten') else 4),flush=True)
            if title=='cleanup_then_split':
                events = [c['kind'] for c in r.report.item['changes'] if c['result']=='applied']
                assert events == ['HOLE','BLEND','LEVEL'],events
                assert abs(model.shape.Volume()-(160*100-40*30)*20)<.001,model.shape.Volume()
                print('CLEANUP PASS', events, '10 mm before Split',flush=True)
            if title=='mixed_bores_rotated':
                assert {c.profile for c in r.start.candidates if c.kind=='HOLE' and c.eligible} == {
                    'HOLE','CBORE','CSINK'}, (title,r.report.events)
            if title=='spline_seat_rotated':
                assert sorted(len(c.tags) for c in r.start.candidates if c.eligible)==[5,6]
            if title=='inner_roundover_rotated':
                assert abs(model.shape.Volume()-port.Volume())<.001
            if title in ('mixed_bores_rotated','spline_seat_rotated','inner_corners_rotated'):
                expected_volume=(800*600-200*120)*30
                assert abs(model.shape.Volume()-expected_volume)<.001, (title,model.shape.Volume())
            if not edits: assert not model.calls, (title,model.calls)
            run(ex,title,model.shape.Solids(),expected)
            subprocess.run(['mono',str(mesh),str(tmp/title/'ideal.boundary'),title],check=True)

if __name__=='__main__':
    main()
