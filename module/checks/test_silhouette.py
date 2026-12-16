"""Solid input detection, native sheet readback and all-QUAD4 shells without NX."""
from collections import Counter
import importlib.util
import itertools
import json
import math
from pathlib import Path
import struct
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / 'source' / 'NX_Module.py'
spec = importlib.util.spec_from_file_location('nx_shell', SOURCE)
nx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nx)
nx.NXOpen = NS(BasePart=NS(Units=NS(Millimeters=1, Inches=2)),
               Edge=NS(EdgeType=NS(Linear=1)))
# Widths 3,5,4,6. Bottom thickness 2.5. Four unequal integral lugs.
BASE = [((0,0,0),(100,60,2.5)), ((0,0,2.5),(3,60,30)),
        ((95,0,2.5),(100,60,30)), ((3,0,2.5),(95,4,30)),
        ((3,54,2.5),(95,60,30))]
FEET = [((-12,2,0),(0,14,5)), ((-8,43,0),(0,54,4)),
        ((100,6,0),(115,18,6)), ((100,45,0),(115,59,6))]
BOX = [((0,0,0),(100,60,30))]


def contains(blocks,p):
    return any(all(a<=v<=b for a,b,v in zip(lo,hi,p)) for lo,hi in blocks)


def in_grid(grid,p):
    local=nx.project(p,grid.axes)
    return any(all(a-1e-6<=v<=b+1e-6 for a,v,b in zip(lo,local,hi))
               for name,lo,hi in grid.blocks)


def volume(blocks):
    return sum(math.prod(b-a for a,b in zip(lo,hi)) for lo,hi in blocks)


def point(p):
    return NS(X=p[0],Y=p[1],Z=p[2])


def surfaces(lo,hi):
    for k in range(3):
        for side in range(2):
            origin=list(lo)
            origin[k]=(lo,hi)[side][k]
            corners=[]
            for u,v in [(0,0),(1,0),(1,1),(0,1)]:
                p=origin[:]
                for j,t in enumerate((u,v)):
                    axis=(k+j+1)%3
                    p[axis]=(lo,hi)[t][axis]
                corners.append(tuple(p))
            if not side:
                corners.reverse()
            yield nx.scaled(nx.IDENTITY[k],side*2-1),corners


def edge(a,b):
    return NS(SolidEdgeType=1,GetVertices=lambda:(point(a),point(b)))


def fake_body(model,blocks,units=1,convert=lambda p:p):
    factor=1 if units==1 else 25.4
    def native(p):
        return nx.scaled(convert(p),1./factor)
    facets=[]
    edges={}
    for lo,hi in blocks:
        for normal,corners in surfaces(lo,hi):
            face_edges=[]
            coords=[native(v) for v in corners]
            for u,v in zip(coords,coords[1:]+coords[:1]):
                e=edges.setdefault(tuple(sorted((u,v))),edge(u,v))
                face_edges.append(e)
            key=len(model.data)
            n=nx.delta(convert(normal),convert((0,0,0)))
            model.data[key]=(22,coords[0],n,(),0.,0.,1)
            facets.append(NS(Tag=key,GetEdges=lambda items=face_edges:items))
    return NS(GetEdges=lambda:list(edges.values()),GetFaces=lambda:facets,Tag=len(model.data),
              OwningPart=NS(PartUnits=units),Name='BOX',IsSolidBody=True)


def mesh_from_polygons(polys):
    data=bytearray()
    pts=[]
    for vs in polys:
        pts.extend(vs)
        for j in range(1,len(vs)-1):
            data.extend(struct.pack('<9f',*(vs[0]+vs[j]+vs[j+1])))
    lo,hi=nx.bounds_of(pts)
    return dict(data=data,triangles=len(data)//36,bounds=lo+hi)


def facet_mesh(blocks,convert=lambda p:p):
    return mesh_from_polygons([[convert(p) for p in vs]
                               for lo,hi in blocks for n,vs in surfaces(lo,hi)])


def model():
    obj=NS(data={})
    obj.AskFaceData=obj.data.__getitem__
    return obj


def expected_tiles(wall=1.,floor=1.,feet=FEET):
    """Independent sheet rectangles and outward normals in fixture coordinates."""
    tiles=[]
    for normal,points in surfaces(*BOX[0]):
        axis=next(i for i,v in enumerate(normal) if v)
        t=floor if normal[2]<0 else wall
        tiles.append(('BOX',axis,int(normal[axis]),*nx.bounds_of(points),t))
    for lo,hi in feet:
        tiles.append(('FOOT',2,-1,lo,(hi[0],hi[1],0),hi[2]-lo[2]))
    return tiles


def native_sheets(tiles,axes=nx.IDENTITY,units=1):
    """Create fake NX sheet faces directly, independently of the CAD writer."""
    ip=NS(Bodies=[],PartUnits=units,FullPath='example_i.prt',Tag=77)
    m=model()
    factor=1. if units==1 else 25.4
    for number,tile in enumerate(tiles,1):
        role,axis,sign,lo,hi,t=tile
        corners=next(vs for n,vs in surfaces(lo,hi) if n[axis]==sign)
        coords=[tuple(nx.dot(row,p)/factor for row in zip(*axes)) for p in corners]
        edges=[edge(a,b) for a,b in zip(coords,coords[1:]+coords[:1])]
        normal=nx.scaled(axes[axis],sign)
        m.data[number]=(nx.PLANE,coords[0],normal,(),0.,0.,1)
        face=NS(Tag=number,GetEdges=lambda es=edges:es)
        attrs={('MODULE_SHEET',-1):json.dumps(tile)}
        if number==1:
            attrs['MODULE_AXES',-1]=json.dumps(axes)
        ip.Bodies.append(NS(Name='MODULE_%s_%04d'%(role,number),Tag=100+number,
                           OwningPart=ip,IsSolidBody=False,IsSheetBody=True,IsBlanked=False,
                           GetEdges=face.GetEdges,GetFaces=lambda f=face:[f],
                           GetStringUserAttribute=lambda key,i,a=attrs:a[key,i],attrs=attrs))
    return ip,m


def run_fixture(blocks,units=1,convert=lambda p:p,inverse=lambda p:p,frame=None,mesh=None):
    m=model()
    body=fake_body(m,blocks,units,convert)
    factor=1 if units==1 else 25.4
    m.AskPointContainment=lambda p,t:1 if contains(blocks,inverse(nx.scaled(p,factor))) else 2
    occ=NS(IsOccurrence=True,Prototype=body,OwningComponent=NS(Tag=2)) if frame else body
    uf=NS(Assem=NS(AskTransformOfOcc=lambda tag:frame))
    report=nx.ModuleLog('', 'test.prt')
    with patch.object(nx,'capture_mesh',return_value=mesh or facet_mesh(blocks,convert)):
        return nx.Runner(body.OwningPart,uf,m,[occ],report).rebuild()


class TestSilhouette(unittest.TestCase):
    def test_four_separate_lugs_and_one_box_envelope(self):
        grid,_=run_fixture(BASE+FEET)
        self.assertEqual(grid.volume(),volume(BOX+FEET))
        self.assertEqual([k for k,p,q in grid.blocks],['BOX']+['FOOT']*4)
        for p in [(2.9,30,22),(95.1,30,22),(50,3.9,22),(50,54.1,22),(50,30,29.9),
                  (-11,4,4.9),(114,17,5.9),(-7,50,3.9),(114,50,5)]:
            self.assertTrue(in_grid(grid,p),p)
        for p in [(50,30,30.1),(50,30,-.1),(50,-.1,22),(50,60.1,22),
                  (-11,30,1),(114,32,1),(-7,50,4.1),(113,52,7)]:
            self.assertFalse(in_grid(grid,p),p)

    def test_one_integral_boundary_with_mounting_slot_and_rib(self):
        # Start from a solid union, remove a through-slot in one lug. Only its
        # exposed skin reaches the extractor, never artificial block interfaces.
        pieces=BASE+FEET+[((20,18,2.5),(22,45,10))]
        levels=[sorted({p[i] for b in pieces for p in b}|extra) for i,extra in
                enumerate(({-8,-4},{6,10},set()))]
        cells=set()
        for c in itertools.product(*(range(len(a)-1) for a in levels)):
            p=tuple((a[k]+a[k+1])/2 for a,k in zip(levels,c))
            if contains(pieces,p) and not (-8<p[0]<-4 and 6<p[1]<10):
                cells.add(c)
        skin={}
        for c in cells:
            lo,hi=[tuple(a[k+t] for a,k in zip(levels,c)) for t in (0,1)]
            for n,vs in surfaces(lo,hi):
                key=tuple(sorted(vs))
                if key in skin:
                    del skin[key]
                else:
                    skin[key]=(n,vs)
        groups={}
        for n,vs in skin.values():
            groups.setdefault((n,nx.dot(n,vs[0])),[]).extend(vs)
        m=model()
        faces=[]
        for i,((n,h),vs) in enumerate(groups.items()):
            m.data[i]=(nx.PLANE,vs[0],n,(),0.,0.,1)
            edges=[edge(a,b) for a,b in zip(vs,vs[1:])]
            faces.append(NS(Tag=i,GetEdges=lambda v=edges:v))
        native=NS(OwningPart=NS(PartUnits=1),Tag=101,GetFaces=lambda:faces)
        m.AskPointContainment=lambda p,tag:1 if contains(pieces,p) and not (
            -8<p[0]<-4 and 6<p[1]<10) else 2
        mesh=mesh_from_polygons([vs for n,vs in skin.values()])
        runner=nx.Runner(native.OwningPart,NS(),m,[native],nx.ModuleLog('', 'test.prt'))
        with patch.object(nx,'capture_mesh',return_value=mesh):
            grid,_=runner.rebuild()
        self.assertEqual(grid.volume(),volume(BOX+FEET))
        self.assertTrue(in_grid(grid,(-6,8,1)))
        self.assertTrue(in_grid(grid,(21,25,20)))
        self.assertFalse(in_grid(grid,(-4,25,3)))

    def test_incomplete_mixed_and_old_shell_resume_rejected(self):
        ip,_=native_sheets(expected_tiles())
        bodies=ip.Bodies
        legacy=[NS(Name='MODULE_SHELL_%04d'%i) for i in range(1,6)]
        nx.require_shell(bodies[:6])
        nx.require_shell(bodies[::-1])
        for invalid in ([],bodies[:1],bodies[:5],legacy,legacy+bodies[6:],
                        bodies+[bodies[-1]],bodies[:6]+bodies[7:]):
            with self.subTest(names=[b.Name for b in invalid]), self.assertRaises(RuntimeError):
                nx.require_shell(invalid)

    def test_capped_outline_captures_total_height(self):
        grid,_=run_fixture(BASE+FEET+[((0,0,30),(100,60,33))])
        self.assertTrue(in_grid(grid,(50,30,31)))
        self.assertFalse(in_grid(grid,(50,30,33.1)))
        self.assertTrue(in_grid(grid,(1,30,32)))
        self.assertTrue(in_grid(grid,(-7,12,3)))
        self.assertFalse(in_grid(grid,(-7,30,3)))

    def check_shell(self,plan,axes=nx.IDENTITY,wall=1.,floor=1.):
        """Compute area, region, normals and shared edge IDs from actual QUADs."""
        self.assertEqual(plan['hex_count'],0)
        self.assertAlmostEqual(plan['area'],21600+622)
        self.assertAlmostEqual(plan['foot_area'],622)
        self.assertGreater(plan['jac'],0.)
        self.assertLessEqual(plan['aspect'],5.00001)
        elements=plan['elements']
        self.assertEqual(len(elements),plan['box_count']+plan['foot_count'])
        self.assertEqual(len(elements),len({frozenset(q) for q in elements}))
        pts=[nx.project(p,axes) for p in plan['points']]
        self.assertEqual(len(pts),len(set(pts)))
        self.assertEqual(set(range(len(pts))),{i for q in elements for i in q})
        edges={'BOX':Counter(),'FOOT':Counter()}
        areas=Counter()
        for i,q in enumerate(elements):
            self.assertEqual(len(q),4)
            self.assertEqual(len(set(q)),4)
            corners=[pts[k] for k in q]
            center=tuple(sum(c)/4 for c in zip(*corners))
            a,b,_,d=corners
            n=nx.cross(nx.delta(b,a),nx.delta(d,a))
            axis=max(range(3),key=lambda j:abs(n[j]))
            if center[0]<-1.e-6 or center[0]>100+1.e-6:
                role='FOOT'
                self.assertEqual(axis,2)
                sign=-1
                thickness,=[hi[2] for lo,hi in FEET
                            if all(lo[j]<center[j]<hi[j] for j in (0,1))]
                level=0.
            else:
                role='BOX'
                sign=-1 if abs(center[axis])<1.e-6 else 1
                level=BOX[0][int(sign>0)][axis]
                thickness=floor if axis==2 and sign==-1 else wall
            self.assertEqual(plan['regions'][i],role)
            self.assertAlmostEqual(plan['thickness'][i],thickness)
            self.assertTrue(all(abs(p[axis]-level)<1.e-6 for p in corners))
            self.assertGreater(n[axis]*sign,0.)
            areas[role,axis,sign,thickness]+=abs(n[axis])
            edges[role].update(tuple(sorted(pair)) for pair in zip(q,q[1:]+q[:1]))
        for role,axis,sign,lo,hi,t in expected_tiles(wall,floor,[]):
            self.assertAlmostEqual(areas[role,axis,sign,t],math.prod(hi[j]-lo[j] for j in range(3) if j!=axis))
        for t,area in ((4,88),(5,144),(6,390)):
            self.assertAlmostEqual(areas['FOOT',2,-1,t],area)
        self.assertEqual(set(edges['BOX'].values()),{2})  # Closed six-sided shell.
        # Every pad shares an entire root edge with the bottom and a side wall.
        joints=set(edges['BOX']) & set(edges['FOOT'])
        for lo,hi in FEET:
            x=0 if lo[0]<0 else 100
            length=sum(abs(pts[i][1]-pts[j][1]) for i,j in joints
                       if all(abs(pts[k][0]-x)<1.e-6 and abs(pts[k][2])<1.e-6 and
                              lo[1]-1.e-6<=pts[k][1]<=hi[1]+1.e-6 for k in (i,j)))
            self.assertAlmostEqual(length,hi[1]-lo[1])

    def test_six_box_faces_and_foot_sheets_share_all_root_edges(self):
        grid,_=run_fixture(BASE+FEET)
        self.assertEqual(len(nx.shell_tiles(grid)),10)
        self.check_shell(nx.plan_mesh(grid,8,None))
        grid.wall,grid.floor=1.75,2.5
        self.check_shell(nx.plan_mesh(grid,8,None),wall=1.75,floor=2.5)

    def test_rotated_prototype_and_occurrence_in_inches(self):
        a=.41
        c,s=math.cos(a),math.sin(a)
        def convert(p):
            x,y,z=p
            return (x*c-y*s+10,x*s+y*c+15,z-7)
        def inverse(p):
            x,y,z=nx.delta(p,(10,15,-7))
            return (x*c+y*s,-x*s+y*c,z)
        frame=[[0,0,1,2],[0,1,0,3],[-1,0,0,6],[0,0,0,1]]
        grid,_=run_fixture(BASE+FEET,2,convert,inverse,frame)
        self.assertAlmostEqual(grid.volume(),volume(BOX+FEET),delta=.01)
        def placed(p):
            x,y,z=convert(p)
            return (z+50.8,y+76.2,-x+152.4)
        self.assertTrue(in_grid(grid,placed((-10,5,2))))
        self.assertTrue(in_grid(grid,placed((20,30,20))))
        self.assertFalse(in_grid(grid,placed((110,30,1))))
        plan=nx.plan_mesh(grid,8,None)
        self.assertGreater(plan['foot_count'],0)
        self.assertEqual(plan['hex_count'],0)
        for region,q in zip(plan['regions'],plan['elements']):
            if region=='FOOT':
                for i in q:
                    self.assertAlmostEqual(plan['points'][i][0],placed((0,0,0))[0],delta=.0001)

    def test_underside_and_side_overlap_counted_once(self):
        blocks=BASE+[((-8,8,-3),(4,15,0)),((-8,8,0),(0,15,5)),
                     ((70,12,-3),(85,26,0))]
        grid,_=run_fixture(blocks)
        self.assertEqual(grid.volume(),volume(BOX+blocks[len(BASE):]))
        self.assertEqual(sum(nx.product3(nx.delta(q,p)) for k,p,q in grid.blocks),grid.volume())
        self.assertFalse(in_grid(grid,(38,14,-1)))
        self.assertTrue(in_grid(grid,(80,14,-1)))
        plan=nx.plan_mesh(grid,8,None)
        # A pad under the floor replaces its patch. Only the outside
        # portion adds area. The two stacked layers make one 8 mm Foot.
        self.assertEqual(plan['hex_count'],0)
        self.assertAlmostEqual(plan['foot_area'],12*7+15*14)
        self.assertAlmostEqual(plan['area'],21600+8*7)
        self.assertEqual(len({frozenset(q) for q in plan['elements']}),len(plan['elements']))
        for role,t,q in zip(plan['regions'],plan['thickness'],plan['elements']):
            if role=='FOOT':
                pts=[plan['points'][i] for i in q]
                self.assertTrue(all(abs(p[2])<1.e-7 for p in pts))
                self.assertEqual(t,8 if sum(p[0] for p in pts)<0 else 3)

    def test_continuous_lip_must_not_fill_gap_between_lugs(self):
        pads=[((-5,2,0),(0,14,5)),((-5,43,0),(0,54,5)),((-5,2,5),(0,54,7))]
        grid,_=run_fixture(BASE+pads)
        self.assertFalse(in_grid(grid,(-4,30,2)))
        self.assertFalse(in_grid(grid,(-4,30,6)))
        self.assertEqual(sum(k=='FOOT' for k,_,_ in grid.blocks),2)
        self.assertAlmostEqual(nx.plan_mesh(grid,8,None)['foot_area'],5*(12+11))

    def test_raised_rim_sets_height_without_extra_feet(self):
        rim=[((0,0,30),(4,60,37)),((94,0,30),(100,60,37)),
             ((4,0,30),(94,5,37)),((4,53,30),(94,60,37))]
        grid,_=run_fixture(BASE+FEET+rim)
        self.assertTrue(in_grid(grid,(50,30,34)))
        self.assertTrue(in_grid(grid,(2,30,34)))
        self.assertEqual(grid.volume(),100*60*37+volume(FEET))
        self.assertEqual(len(grid.blocks),5)

    def test_l_shape_simplified_to_one_rectangular_pad(self):
        extra=[((-12,14,0),(-6,20,5))]
        grid,_=run_fixture(BASE+FEET+extra)
        self.assertEqual(grid.volume(),volume(BOX+FEET)+12*6*5)
        self.assertTrue(in_grid(grid,(-3,17,1)))
        self.assertFalse(in_grid(grid,(-3,24,1)))

    def test_ignore_internal_details_in_box_envelope(self):
        grid,_=run_fixture(BASE+FEET+[((20,20,2.5),(23,24,14)),((72,22,2.5),(76,27,9))])
        self.assertEqual(grid.volume(),volume(BOX+FEET))
        self.assertTrue(in_grid(grid,(21,22,29)))
        self.assertEqual(len(grid.blocks),5)

    def test_plain_and_solid_outlines_without_feet(self):
        for source in (BASE,BOX):
            with self.subTest(walls=len(source)):
                grid,_=run_fixture(source)
                self.assertEqual([k for k,_,_ in grid.blocks],['BOX'])
                self.assertEqual(grid.volume(),volume(BOX))
                self.assertTrue(in_grid(grid,(35,25,20)))
                plan=nx.plan_mesh(grid,8,None)
                self.assertEqual(len(nx.shell_tiles(grid)),6)
                self.assertEqual(plan['hex_count'],0)
                self.assertEqual(plan['box_count'],len(plan['elements']))
                self.assertEqual(plan['foot_count'],0)
                self.assertTrue(all(len(q)==4 for q in plan['elements']))
                self.assertAlmostEqual(plan['area'],21600.)

    def test_round_lug_tip_without_end_plane(self):
        # Extruded semicircle beyond x=100. There is no flat end face at x=108.
        points=[(100+8*math.cos(i*math.pi/32),25+8*math.sin(i*math.pi/32))
                for i in range(-16,17)]
        lower=[(x,y,0) for x,y in points]
        upper=[(x,y,5) for x,y in points]
        polys=[v for lo,hi in BASE for _,v in surfaces(lo,hi)]+[lower,upper]
        polys.extend([lower[i],lower[i+1],upper[i+1],upper[i]] for i in range(len(lower)-1))
        grid,_=run_fixture(BASE,mesh=mesh_from_polygons(polys))
        self.assertTrue(in_grid(grid,(107.9,25,3)))
        self.assertFalse(in_grid(grid,(105,36,3)))
        self.assertAlmostEqual(grid.volume(),volume(BOX)+8*16*5)

    def test_resume_reordered_native_sheets_in_mm_and_inverted_inch_part(self):
        tiles=expected_tiles(wall=1.75,floor=2.5)
        for units,axes in [(1,nx.IDENTITY),(2,((.8,0,.6),(0,-1,0),(.6,0,-.8)))]:
            with self.subTest(units=units):
                ip,m=native_sheets(tiles,axes,units)
                for body in ip.Bodies:
                    body.GetEdges().reverse()
                recovered=nx.read_box(ip,ip.Bodies[::-1],m,None)
                self.assertEqual(len(recovered.tiles),10)
                self.check_shell(nx.plan_mesh(recovered,8,None),axes,1.75,2.5)

    def test_resume_rejects_missing_or_damaged_sheet_data(self):
        for key,value in [('MODULE_AXES',None),('MODULE_AXES','[[1,0,0],[0,1,0],[0,0,0]]'),
                          ('MODULE_SHEET',None),('MODULE_SHEET','not json'),
                          ('MODULE_SHEET','["BOX",0,-1,[0,0,0],[0,60,30],-3]')]:
            ip,m=native_sheets(expected_tiles())
            attrs=ip.Bodies[0].attrs
            if value is None:
                del attrs[key,-1]
            else:
                attrs[key,-1]=value
            with self.subTest(field=key,data=value), self.assertRaises(RuntimeError):
                nx.read_box(ip,ip.Bodies,m,None)

    def test_resume_checks_actual_geometry_independently_of_attributes(self):
        for change in ('solid','curved','nonlinear','moved','duplicate'):
            ip,m=native_sheets(expected_tiles())
            foot=ip.Bodies[-1]
            edges=foot.GetEdges()
            if change=='solid':
                foot.IsSheetBody=False
                foot.IsSolidBody=True
            elif change=='curved':
                tag=foot.GetFaces()[0].Tag
                m.data[tag]=(16,)+m.data[tag][1:]
            elif change=='nonlinear':
                edges[0].SolidEdgeType=2
            elif change=='moved':
                edges[0]=edge((100,45,1),(115,45,1))
            else:
                edges[0]=edges[1]
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                nx.read_box(ip,ip.Bodies,m,None)

    def test_disconnected_or_duplicate_blocks_rejected(self):
        blocks=[('BOX',*BOX[0])]
        with self.assertRaisesRegex(RuntimeError,'이어지지'):
            nx.grid_from_blocks(nx.IDENTITY,blocks+[('FOOT',(-10,0,0),(-8,2,4))])
        with self.assertRaisesRegex(RuntimeError,'중복'):
            nx.grid_from_blocks(nx.IDENTITY,blocks+[('FOOT',*FEET[0])]*2)


if __name__=='__main__':
    unittest.main()
