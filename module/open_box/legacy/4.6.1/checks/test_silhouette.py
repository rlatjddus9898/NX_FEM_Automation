"""Independent solids, planar faces and STL-equivalent fixtures. No NX required."""
import importlib.util
import itertools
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
nx.NXOpen = NS(BasePart=NS(Units=NS(Millimeters=1, Inches=2)))
# Widths 3,5,4,6. Bottom thickness 2.5. Four unequal integral lugs.
BASE = [((0,0,0),(100,60,2.5)), ((0,0,2.5),(3,60,30)),
        ((95,0,2.5),(100,60,30)), ((3,0,2.5),(95,4,30)),
        ((3,54,2.5),(95,60,30))]
FEET = [((-12,2,0),(0,14,5)), ((-8,43,0),(0,54,4)),
        ((100,6,0),(115,18,6)), ((100,45,0),(115,59,6))]


def pad_holes(pads, diameter=5.5):
    """Vertical bore specifications in source millimetres before any transform."""
    return [((lo[0]+hi[0])/2, (lo[1]+hi[1])/2, lo[2], hi[2], diameter)
            for lo, hi in pads]


def fixture_holes(blocks, holes):
    # FEET are known drilled test pieces. No other added solid is assumed
    # drilled. An explicit list (including []) replaces the default.
    return pad_holes(pad for pad in FEET if pad in blocks) if holes is None else list(holes)


def drilled(p, holes):
    return any(a <= p[2] <= b and math.hypot(p[0]-x,p[1]-y) < d/2
               for x,y,a,b,d in holes)


def bore_faces(m, holes, transform=lambda p:p, units=1):
    """A mock NX full cylinder with two circular rims and an axial seam.

    The coarse preview omits the small holes. Recognition must use the CAD
    face information and the CAD unit system rather than the tessellation.
    """
    factor = 1. if units == 1 else 25.4
    def native(p):
        return nx.scaled(transform(p), 1./factor)
    faces = []
    for x,y,z0,z1,d in holes:
        p, q = native((x,y,z0)), native((x,y,z1))
        axis = nx.unit(nx.delta(q,p))
        radius = d/(2*factor)
        radial = [radius*math.sqrt(max(0.,1-u*u)) for u in axis]
        bbox = tuple(min(a,b)-r for a,b,r in zip(p,q,radial)) + tuple(
            max(a,b)+r for a,b,r in zip(p,q,radial))
        start, end = (native((x+d/2,y,z)) for z in (z0,z1))
        depth = (z1-z0)/factor
        rims = [edge(start,start), edge(end,end), edge(start,end)]
        tag = len(m.data)
        for j, (e,length) in enumerate(zip(rims, [2*math.pi*radius]*2+[depth])):
            e.Tag = 1000000 + 3*tag + j
            e.GetLength = lambda t=length:t
            e.SolidEdgeType = 'Circular' if j < 2 else 'Linear'
        m.data[tag] = (16,p,axis,bbox,radius,0.,-1)
        m.uv[tag] = (0.,2*math.pi,0.,depth)
        faces.append(NS(Tag=tag,GetEdges=lambda v=rims:v))
    return faces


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
    return NS(GetVertices=lambda:(point(a),point(b)))


def fake_body(model,blocks,units=1,convert=lambda p:p):
    factor=1 if units==1 else 25.4
    def native(p):
        return nx.scaled(convert(p),1./factor)
    facets=[]
    edges={}
    pts=[]
    for lo,hi in blocks:
        for normal,corners in surfaces(lo,hi):
            face_edges=[]
            coords=[native(v) for v in corners]
            pts.extend(coords)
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
    obj=NS(data={},uv={})
    obj.AskFaceData=obj.data.__getitem__
    obj.AskFaceUvMinmax=obj.uv.__getitem__
    return obj


def run_fixture(blocks,units=1,convert=lambda p:p,inverse=lambda p:p,frame=None,mesh=None,
                holes=None,solid=False):
    m=model()
    body=fake_body(m,blocks,units,convert)
    holes=fixture_holes(blocks,holes)
    body.GetFaces().extend(bore_faces(m,holes,convert,units))
    factor=1 if units==1 else 25.4
    def containment(p,t):
        local=inverse(nx.scaled(p,factor))
        return 1 if contains(blocks,local) and not drilled(local,holes) else 2
    m.AskPointContainment=containment
    occ=NS(IsOccurrence=True,Prototype=body,OwningComponent=NS(Tag=2)) if frame else body
    uf=NS(Assem=NS(AskTransformOfOcc=lambda tag:frame))
    report=nx.ModuleLog('', 'test.prt')
    with patch.object(nx,'capture_mesh',return_value=mesh or facet_mesh(blocks,convert)):
        return nx.Runner(body.OwningPart,uf,m,[occ],report).rebuild(solid=solid)


class TestSilhouette(unittest.TestCase):
    def assert_pads(self,grid,pads,expected_body=BASE):
        # Each pad must be a single world-space rectangular block, even if
        # the original lug has shoulders, rounded corners or a through-slot.
        actual=[]
        for tag,lo,hi in grid.blocks:
            if tag=='FOOT':
                actual.append(nx.bounds_of(grid.world(p)
                                           for p in itertools.product(*zip(lo,hi))))
        self.assertEqual(sorted(actual),sorted(pads))
        self.assertEqual(len(grid.blocks),5+len(pads))
        self.assertAlmostEqual(grid.volume(),volume(expected_body+pads))

    def test_four_separate_lugs_and_unequal_walls(self):
        blocks=BASE+FEET
        grid,note=run_fixture(blocks)
        self.assert_pads(grid,FEET)
        self.assertIn('2.5 mm',note)
        self.assertEqual(sum(k=='FOOT' for k,p,q in grid.blocks),4)
        for p in [(2.9,30,22),(95.1,30,22),(50,3.9,22),(50,54.1,22),(50,30,2.49),
                  (-11,4,4.9),(114,17,5.9),(-7,50,3.9),(114,50,5)]:
            self.assertTrue(in_grid(grid,p),p)
        for p in [(50,30,2.51),(3.1,30,22),(94.9,30,22),(50,4.1,22),(50,53.9,22),
                  (-11,30,1),(114,32,1),(-7,50,4.1),(113,52,7)]:
            self.assertFalse(in_grid(grid,p),p)

    def test_one_integral_boundary_with_through_slots_and_rib(self):
        # Cut a through-slot in one lug, one in the floor and one in a wall.
        # Only the exposed skin of the union reaches the extractor.
        pieces=BASE+FEET+[((20,18,2.5),(22,45,10))]
        def material(p):
            x,y,z=p
            return contains(pieces,p) and not (
                (-4<x<-2 and 10<y<12) or (40<x<44 and 24<y<28 and z<2.5)
                or (x>95 and 30<y<34 and 18<z<22))
        levels=[sorted({p[i] for b in pieces for p in b}|extra) for i,extra in
                enumerate(({-4,-2,40,44},{10,12,24,28,30,34},{18,22}))]
        cells=set()
        for c in itertools.product(*(range(len(a)-1) for a in levels)):
            p=tuple((a[k]+a[k+1])/2 for a,k in zip(levels,c))
            if material(p):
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
        holes=pad_holes(FEET)
        faces.extend(bore_faces(m,holes))
        native=NS(OwningPart=NS(PartUnits=1),Tag=101,GetFaces=lambda:faces)
        m.AskPointContainment=lambda p,tag:1 if material(p) and not drilled(p,holes) else 2
        mesh=mesh_from_polygons([vs for n,vs in skin.values()])
        runner=nx.Runner(native.OwningPart,NS(),m,[native],nx.ModuleLog('', 'test.prt'))
        with patch.object(nx,'capture_mesh',return_value=mesh):
            grid,_=runner.rebuild(solid=False)
        self.assert_pads(grid,FEET)
        self.assertFalse(material((-3,11,1)))
        self.assertTrue(in_grid(grid,(-3,11,1)))
        self.assertTrue(drilled((-6,8,1),holes))
        self.assertTrue(in_grid(grid,(-6,8,1)))
        for p in ((42,26,1),(97,32,20)):
            self.assertFalse(material(p))
            self.assertTrue(in_grid(grid,p))
        self.assertFalse(in_grid(grid,(21,25,7)))
        self.assertFalse(in_grid(grid,(-4,25,3)))

    def test_missing_wall_and_mixed_resume_rejected(self):
        blocks=[NS(Name='MODULE_SHELL_%04d'%i) for i in range(1,6)]
        nx.require_shell(blocks)
        for incomplete in (blocks[:-1],blocks+[NS(Name='MODULE_BOX_0006')],
                           blocks+[NS(Name='MODULE_FOOT_0007')]):
            with self.assertRaisesRegex(RuntimeError,'기존'):
                nx.require_shell(incomplete)

    def test_capped_outline_keeps_total_height_and_open_cavity(self):
        grid,_=run_fixture(BASE+FEET+[((0,0,30),(100,60,33))])
        self.assertFalse(in_grid(grid,(50,30,31)))
        self.assertTrue(in_grid(grid,(1,30,32)))
        self.assertTrue(in_grid(grid,(-7,12,3)))
        self.assertFalse(in_grid(grid,(-7,30,3)))

    def test_native_block_builder_and_mesh_readback(self):
        grid,_=run_fixture(BASE+FEET,solid=True)
        m=model()
        m.AskMassProps3d=lambda *args:([0,(100*60*30+volume(FEET))*1.e-9],[])
        ip=NS(Bodies=[],PartUnits=1,FullPath='example_i.prt',Tag=77)
        report=nx.ModuleLog('',ip.FullPath)
        session=NS(Parts=NS(Work=ip),SetUndoMark=lambda *args:1,
                   UpdateManager=NS(DoUpdate=lambda mark:0),
                   UndoToMark=lambda *args:ip.Bodies.clear(),DeleteUndoMark=lambda *args:None)
        class Builder:
            def SetBooleanOperationAndTarget(self,operation,target):
                if operation!='create' or target is not None:
                    raise AssertionError('A new solid is required')
            def SetOriginAndLengths(self,origin,*dims):
                self.origin=origin
                self.size=tuple(map(float,dims))
                self.axes=nx.IDENTITY
            def SetOrientation(self,x,y):
                self.axes=(x,y,nx.cross(x,y))
            def CommitFeature(self):
                def place(p):
                    return tuple(self.origin[i]+sum(self.axes[k][i]*p[k] for k in range(3))
                                 for i in range(3))
                b=fake_body(m,[((0,0,0),self.size)],convert=place)
                b.OwningPart=ip
                b.SetName=lambda name:setattr(b,'Name',name)
                ip.Bodies.append(b)
                return NS(GetBodies=lambda:[b])
            def Destroy(self):
                pass
        ip.Features=NS(CreateBlockFeatureBuilder=lambda unused:Builder())
        api=NS(BasePart=nx.NXOpen.BasePart,Session=NS(MarkVisibility=NS(Invisible=1)),
               Features=NS(Block=NS(Null=None),BlockFeatureBuilderTypes=NS(OriginAndEdgeLengths=1),
                           FeatureBooleanType=NS(Create='create')),Body=NS(Null=None),
               Point3d=lambda *args:args,Vector3d=lambda *args:args)
        with patch.object(nx,'NXOpen',api):
            bodies=nx.replace_box(session,ip,[],grid,m,report)
            self.assertGreater(len(bodies),9)
            self.assertEqual({b.Name for b in bodies},{name for name,_,_ in nx._split_paths(grid)})
            self.assertEqual(sum(b.Name.startswith('MODULE_FOOT_') for b in bodies),4)
            recovered=nx.read_box(ip,bodies[::-1],m,report,grid)
            self.assertEqual(recovered.volume(),grid.volume())
            # Axis reversal during independent readback can change the last
            # few bits of equivalent node coordinates (compare to 1 nm).
            def coordinates(g):
                return sorted(tuple(round(v,6) for v in p) for p in nx.plan_mesh(g,8,None)['points'])
            self.assertEqual(coordinates(recovered),coordinates(grid))
            # A WCS-only builder cannot silently move a rotated block.
            ip.Bodies.clear()
            with patch.object(Builder,'SetOrientation',return_value=None):
                with self.assertRaisesRegex(RuntimeError,'조립 위치'):
                    nx.replace_box(session,ip,[],grid,m,report)
            self.assertFalse(ip.Bodies)

    def test_share_nodes_everywhere_including_foot_root(self):
        grid,_=run_fixture(BASE+FEET)
        plan=nx.plan_mesh(grid,8,None)
        self.assertAlmostEqual(plan['volume'],volume(BASE+FEET))
        self.assertGreater(plan['jac'],0.)
        self.assertLessEqual(plan['aspect'],5.00001)
        self.assertEqual(len(set(plan['points'])),len(plan['points']))
        # The 5 mm pad ends at the left wall's midsurface. Every segment
        # of its 12 mm root must be a wall edge using the same two node IDs.
        adjacent={'FOOT':set(),'WALL':set()}
        for el,region in zip(plan['elements'],plan['regions']):
            self.assertEqual(len(el),4)
            pts=[plan['points'][k] for k in el]
            center=tuple(sum(v)/4 for v in zip(*pts))
            self.assertTrue(contains(BASE+FEET,center))
            for a,b in zip(el,el[1:]+el[:1]):
                root=[plan['points'][k] for k in (a,b)]
                if all(abs(x-1.5)<1.e-6 and 2.-1.e-6<=y<=14.+1.e-6
                       and abs(z-2.5)<1.e-6 for x,y,z in root):
                    adjacent[region].add(tuple(sorted((a,b))))
        self.assertEqual(adjacent['FOOT'],adjacent['WALL'])
        length=sum(abs(plan['points'][a][1]-plan['points'][b][1]) for a,b in adjacent['FOOT'])
        self.assertAlmostEqual(length,12.)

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
        self.assertAlmostEqual(grid.volume(),volume(BASE+FEET),delta=.01)
        def placed(p):
            x,y,z=convert(p)
            return (z+50.8,y+76.2,-x+152.4)
        self.assertTrue(in_grid(grid,placed((-10,5,2))))
        self.assertFalse(in_grid(grid,placed((20,30,20))))
        self.assertFalse(in_grid(grid,placed((110,30,1))))

    def test_fused_side_and_underside_pad_becomes_one_rectangle(self):
        blocks=BASE+[((-8,8,-3),(4,15,0)),((-8,8,0),(0,15,5)),
                     ((81,12,-3),(96,26,0))]
        grid,_=run_fixture(blocks, holes=[(-4,11.5,-3,5,5.5),(88,19,-3,2.5,5.5)])
        self.assert_pads(grid,[((-8,8,-3),(0,15,5)),((81,12,-3),(96,26,0))])
        self.assertEqual(sum(nx.product3(nx.delta(q,p)) for k,p,q in grid.blocks),grid.volume())
        self.assertFalse(in_grid(grid,(38,14,-1)))
        self.assertTrue(in_grid(grid,(88,14,-1)))
        self.assertFalse(in_grid(grid,(3.5,12,4)))

    def test_continuous_lip_must_not_fill_gap_between_lugs(self):
        pads=[((-8,2,0),(0,14,5)),((-8,43,0),(0,54,5)),((-8,2,5),(0,54,7))]
        grid,_=run_fixture(BASE+pads, holes=[(-4,8,0,7,5.5),(-4,48.5,0,7,5.5)])
        self.assertFalse(in_grid(grid,(-4,30,2)))
        self.assertFalse(in_grid(grid,(-4,30,6)))
        self.assert_pads(grid,pads[:2])

    def test_raised_rim_sets_height_without_dropping_lower_feet(self):
        rim=[((0,0,30),(4,60,37)),((94,0,30),(100,60,37)),
             ((4,0,30),(94,5,37)),((4,53,30),(94,60,37))]
        grid,_=run_fixture(BASE+FEET+rim)
        self.assertFalse(in_grid(grid,(50,30,34)))
        self.assertTrue(in_grid(grid,(2,30,36.99)))
        self.assertFalse(in_grid(grid,(2,30,37.01)))
        self.assertFalse(in_grid(grid,(3.1,30,34)))
        stretched=[(lo,(x,y,37 if z==30 else z)) for lo,(x,y,z) in BASE]
        self.assert_pads(grid,FEET,stretched)

    def test_l_shape_foot_becomes_one_unstepped_rectangle(self):
        extra=[((-12,14,0),(-6,20,5))]
        grid,_=run_fixture(BASE+FEET+extra)
        self.assert_pads(grid,[((-12,2,0),(0,20,5))]+FEET[1:])
        self.assertTrue(in_grid(grid,(-3,17,1)))
        self.assertFalse(in_grid(grid,(-3,25,1)))

    def test_ignore_internal_details_and_keep_open_top(self):
        grid,_=run_fixture(BASE+FEET+[((20,20,2.5),(23,24,14)),((72,22,2.5),(76,27,9))])
        self.assertEqual(grid.volume(),volume(BASE+FEET))
        self.assertFalse(in_grid(grid,(21,22,9)))

    def test_plain_and_solid_outlines_are_both_hollowed(self):
        grid,_=run_fixture(BASE)
        self.assertEqual(len(grid.blocks),5)
        self.assertFalse(in_grid(grid,(35,25,20)))
        grid,_=run_fixture([((0,0,0),(100,60,30))])
        self.assertEqual(len(grid.blocks),5)
        self.assertTrue(in_grid(grid,(35,25,1)))
        self.assertFalse(in_grid(grid,(35,25,20)))

    def test_round_lug_tip_without_end_plane(self):
        # Extruded semicircle beyond x=100. There is no flat end face at x=108.
        points=[(100+8*math.cos(i*math.pi/32),25+8*math.sin(i*math.pi/32))
                for i in range(-16,17)]
        lower=[(x,y,0) for x,y in points]
        upper=[(x,y,5) for x,y in points]
        polys=[v for lo,hi in BASE for _,v in surfaces(lo,hi)]+[lower,upper]
        polys.extend([lower[i],lower[i+1],upper[i+1],upper[i]] for i in range(len(lower)-1))
        grid,_=run_fixture(BASE,mesh=mesh_from_polygons(polys),holes=[(104,25,0,5,5.5)])
        self.assertTrue(in_grid(grid,(107.9,25,3)))
        self.assertFalse(in_grid(grid,(105,36,3)))
        self.assertAlmostEqual(grid.volume(),volume(BASE)+8*16*5)

    def test_recover_from_native_geometry_and_reject_old_ip(self):
        m=model()
        bodies=[fake_body(m,[b]) for b in BASE+FEET]
        with self.assertRaisesRegex(RuntimeError,'기존'):
            nx.read_box(bodies[0].OwningPart,bodies,m,None)
        for i,b in enumerate(bodies):
            b.Name=('MODULE_SHELL_' if i<5 else 'MODULE_FOOT_')+'%04d'%(i+1)
        m.AskMassProps3d=lambda *args:([0,volume(BASE+FEET)*1.e-9],[])
        grid=nx.read_box(bodies[0].OwningPart,bodies,m,None)
        self.assertEqual(grid.volume(),volume(BASE+FEET))
        self.assertFalse(in_grid(grid,(15,13,20)))
        self.assertTrue(in_grid(grid,(106,12,3)))
        m.AskMassProps3d=lambda *args:([0,1],[])
        with self.assertRaisesRegex(RuntimeError,'체적'):
            nx.read_box(bodies[0].OwningPart,bodies,m,None)

    def test_disconnected_or_duplicate_blocks_rejected(self):
        blocks=[('SHELL',lo,hi) for lo,hi in BASE]
        with self.assertRaisesRegex(RuntimeError,'이어지지'):
            nx.grid_from_blocks(nx.IDENTITY,blocks+[('FOOT',(-10,0,0),(-8,2,4))])
        with self.assertRaisesRegex(RuntimeError,'중복'):
            nx.grid_from_blocks(nx.IDENTITY,blocks+[blocks[0]])


if __name__=='__main__':
    unittest.main()
