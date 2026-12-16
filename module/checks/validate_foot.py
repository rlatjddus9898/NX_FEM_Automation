"""Reopen native CAD-kernel test geometry and check the EXE's Box and Foot sheets and QUAD4 mesh.

Requires CadQuery and pyNastran for independent checks. No NX license used.
"""
import argparse
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
from types import ModuleType

import cadquery as cq
from pyNastran.bdf.bdf import BDF

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
from build import FILENAME, journal, verify


def check(out):
    verify()
    nx = ModuleType('embedded')
    exec(compile(journal((ROOT/FILENAME).read_bytes()), 'NX_Module.py', 'exec'), nx.__dict__)
    out.mkdir(exist_ok=True, parents=True)
    box = cq.Solid.makeBox
    # A hollow case with a divider, a projecting side connector and drilled mounting feet.
    src = box(100, 60, 30).cut(box(92, 52, 35, (4,4,3)))
    src = src.fuse(box(4,52,17,(50,4,3)), box(8,14,10,(100,27,12)))
    pads = [(-12,2,12,12,5),(-8,43,8,11,4),(100,6,15,12,6),(100,45,15,14,6)]
    for x,y,dx,dy,t in pads:
        hole = cq.Solid.makeCylinder(2,t+2,(x+dx/2, y+dy/2, -1))
        src = src.fuse(box(dx,dy,t,(x,y,0)).cut(hole))
    src.clean().exportStep(str(out/'input.step'))
    def reopen(name, count):
        shapes = cq.importers.importStep(str(out/name)).solids().vals()
        assert len(shapes)==count and all(b.isValid() and b.Volume()>0 for b in shapes)
        return shapes
    original, = reopen('input.step',1)
    vertices, triangles = original.tessellate(.05,.12)
    mesh = bytearray()
    for tri in triangles:
        for j in tri:
            mesh.extend(struct.pack('<3f', *vertices[j].toTuple()))
    axes,blocks = nx.simple_box(dict(data=mesh,triangles=len(triangles)),None)
    g = nx.grid_from_blocks(axes,blocks,True)
    assert [v[0] for v in g.blocks]==['BOX']+['FOOT']*4, g.blocks
    g.wall, g.floor = 1., 1.
    faces = []
    g.tiles = nx.shell_tiles(g)
    for tile in g.tiles:
        corners = [cq.Vector(*g.world(p)) for p in nx._sheet_corners(tile)]
        faces.append(cq.Face.makeFromWires(cq.Wire.makePolygon(corners,close=True)))
    dest = out/'box_foot_sheets.step'
    cq.Compound.makeCompound(faces).exportStep(str(dest))
    opened = cq.importers.importStep(str(dest)).vals()
    assert not any(s.Solids() for s in opened)
    sheets = [face for s in opened for face in s.Faces()]
    assert len(sheets)==10 and all(f.isValid() and f.geomType()=='PLANE' for f in sheets)
    assert abs(sum(f.Area() for f in sheets)-22222)<1e-5
    # Match the four real corners of every exported face, regardless of order.
    def key(points):
        return tuple(sorted(tuple(round(x,5) for x in p) for p in points))
    assert sorted(key(v.toTuple() for v in f.Vertices()) for f in sheets)==sorted(
        key(g.world(p) for p in nx._sheet_corners(tile)) for tile in g.tiles)
    plan = nx.plan_mesh(g,8,None)
    assert plan['hex_count']==0 and plan['quads'] and plan['foot_edges']
    model = BDF(debug=False)
    # Test-only material for the independent BDF reader. The release never assigns it.
    model.add_mat1(1,70000.,None,.33)
    for i,p in enumerate(plan['points'],1):
        model.add_grid(i,p)
    eid = 1
    for pid,(thickness,curves) in enumerate(plan['quads'].items(),1):
        model.add_pshell(pid,1,thickness)
        for nodes in curves:
            model.add_cquad4(eid,pid,[i+1 for i in nodes])
            eid += 1
    dest = out/'box_foot_quad.bdf'
    model.write_bdf(str(dest),size=16)
    restored = BDF(debug=False)
    restored.read_bdf(str(dest),punch=True)
    areas = [0.]*len(pads)
    box_area = 0.
    edges = {}
    # Use only the BDF for this check. Area, thickness, normal and coverage for every face.
    walls = {}
    count = [0,0]
    for e in restored.elements.values():
        assert e.type=='CQUAD4' and e.Area()>0
        pts = [restored.nodes[i].xyz for i in e.node_ids]
        foot = int(e.Thickness()>1.001)
        count[foot] += 1
        ids = list(e.node_ids)
        for a,b in zip(ids,ids[1:]+ids[:1]):
            edges.setdefault(tuple(sorted((a,b))),[]).append(foot)
        if not foot:
            assert abs(e.Thickness()-1)<1e-6
            assert all(all(-1e-5<=x<=d+1e-5 for x,d in zip(p,(100,60,30))) for p in pts)
            side = [(k,sign) for k,dim in enumerate((100,60,30)) for h,sign in ((0,-1),(dim,1))
                    if all(abs(p[k]-h)<1e-5 for p in pts)]
            assert len(side)==1
            k,sign = side[0]
            assert e.Normal()[k]*sign>.99999
            walls[k,sign] = walls.get((k,sign),0.)+e.Area()
            box_area += e.Area()
            continue
        indices = [i for i,(x,y,dx,dy,t) in enumerate(pads)
                   if all(x-1e-5<=a<=x+dx+1e-5 and y-1e-5<=b<=y+dy+1e-5 and abs(c)<1e-5
                          for a,b,c in pts) and abs(e.Thickness()-t)<1e-5]
        assert len(indices)==1
        areas[indices[0]] += e.Area()
    assert len(walls)==6 and abs(box_area-21600)<1e-5
    assert all(abs(walls[k,s]-a)<1e-5 for k,a in enumerate((1800,3000,6000)) for s in (-1,1))
    assert all(abs(a-dx*dy)<1e-5 for a,(_,_,dx,dy,_) in zip(areas,pads))
    assert set(restored.nodes)=={i for e in restored.elements.values() for i in e.node_ids}
    assert len({tuple(n.xyz) for n in restored.nodes.values()})==len(restored.nodes)
    assert all(len(labels)==2 or sorted(labels) in ([1],[0,0,1]) for labels in edges.values())
    root = sum(sum((restored.nodes[a].xyz-restored.nodes[b].xyz)**2)**.5
               for (a,b),labels in edges.items() if sorted(labels)==[0,0,1])
    assert abs(root-49)<1.e-6
    print('PASS: %d sheets, zero solids. Box %d + Foot %d CQUAD4, %d nodes, %.3f mm2. Shared root %.3f mm.'%
          (len(sheets),count[0],count[1],len(restored.nodes),box_area+sum(areas),root))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path)
    args=parser.parse_args()
    with TemporaryDirectory() as tmp:
        check(args.out or Path(tmp))
