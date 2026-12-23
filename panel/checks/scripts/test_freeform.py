"""OCC regressions for B-spline/swept panel cavities and adjacent planar faces."""
import math
import unittest
import cadquery as cq
from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert

from test_replace import ReplaceKernel
from test_policy import Kernel, plate, runner, rotated, p, drill, window


def freeform_tool(kind='loft', depth=None, x=35., y=40., width=12., bulging=False):
    """Open the stock top face at z=10, optionally leaving an interior floor."""
    z = -1. if depth is None else 10.-depth
    h = 11.-z
    a = width/2
    side,peak = (24,29) if bulging else (5,4)
    path = (cq.Workplane('XY').moveTo(-a,-4).lineTo(a,-4).lineTo(a,1)
            .spline([(a/2,side),(0,peak),(-a/2,side),(-a,1)],includeCurrent=True).close())
    if kind == 'loft':
        # A true B-surface joining the two splines, flanked by flat walls.
        w = path.val()
        tool = cq.Solid.makeLoft([w,w.translate((0,0,h))],ruled=True)
    elif kind in ('swept','nurbs'):
        tool = path.extrude(h).val()
        if kind == 'nurbs':
            # Convert all surfaces, including the geometrically straight walls.
            tool = cq.Shape.cast(BRepBuilderAPI_NurbsConvert(tool.wrapped,True).Shape())
    else:
        raise ValueError(kind)
    return tool.translate((x,y,z))


def converted_bore(depth=None, radius=6.):
    z = -1. if depth is None else 10.-depth
    tool = cq.Solid.makeCylinder(radius,11.-z,(35,40,z))
    return cq.Shape.cast(BRepBuilderAPI_NurbsConvert(tool.wrapped,True).Shape())


class FreeformHoles(unittest.TestCase):
    def test_connected_inner_drill_and_planar_shoulders(self):
        seat=plate().cut(freeform_tool(depth=4.))
        cases=[
            (seat.cut(cq.Solid.makeCylinder(2,13,(35,40,-1))),6),
            (seat.cut(cq.Solid.makeCylinder(2,9,(35,40,2))),7),
            (plate().cut(cq.Solid.makeBox(20,20,6,(25,30,5))).cut(freeform_tool()),9)]
        for shape,count in cases:
            for solid in (shape,rotated(shape)):
                k=Kernel(solid)
                r=runner(k)
                targets=[c for c in r.start.candidates if c.eligible]
                self.assertEqual([(c.kind,len(c.tags)) for c in targets],[('HOLE',count)])
                r.process(False)
                self.assertEqual(k.calls,[('face',count)])
                self.assertEqual(len(k.shape.Faces()),6)
                self.assertAlmostEqual(k.shape.Volume(),plate().Volume(),3)

    def test_closed_default_and_earlier_restricted_scope(self):
        solid=rotated(plate().cut(freeform_tool()).cut(drill(x=118)).cut(window(depth=4)))
        for mode,n in [(None,3),('Through',1),('Fasteners',0)]:
            k=Kernel(solid)
            r=runner(k,**({'hole_mode':mode} if mode else {}))
            r.process(False)
            self.assertEqual(r.count['HOLE'],n,r.report.events)
            if mode is None:
                self.assertAlmostEqual(k.shape.Volume(),plate().Volume(),3)
        for tool in (window(),drill(z=4),cq.Solid.makeCylinder(3,180,(-1,40,5),(1,0,0))):
            k=Kernel(plate().cut(tool))
            r=runner(k)
            r.process(False)
            self.assertEqual(r.count['HOLE'],1,r.report.events)
            self.assertAlmostEqual(k.shape.Volume(),plate().Volume(),3)

    def test_incomplete_heal_is_undone(self):
        # A smaller re-trimmed recess changes all wall signatures. Its volume
        # still increases, so merely checking volume and tag disappearance fails.
        k=Kernel(plate().cut(freeform_tool(depth=4.)))
        before=k.shape.Volume()
        actual=p.delete_faces
        def incomplete(*args):
            k.refresh(plate().cut(cq.Solid.makeBox(2,2,1,(34,39,9.5))))
            return ''
        try:
            p.delete_faces=incomplete
            r=runner(k)
            r.process(False)
        finally:
            p.delete_faces=actual
        self.assertGreater(k.undo,0)
        self.assertEqual(r.count['HOLE'],0)
        self.assertAlmostEqual(k.shape.Volume(),before,3)

    def test_full_group_protection_and_limit(self):
        shape=plate().cut(freeform_tool(depth=4.)).cut(cq.Solid.makeCylinder(2,13,(35,40,-1)))
        preview=runner(Kernel(shape),preview=True)
        group=next(c for c in preview.start.candidates if c.eligible)
        flat=next(preview.panel.id[t] for t in group.tags if preview.panel.table[t].kind==22)
        for cfg in [dict(keep_faces=flat,remove_faces=group.face_ids[0]),dict(hole_mm=0.),dict(hole_mm=9.)]:
            # Hole thresholds and explicit locks still govern the bore
            # pass. A distinct 4 mm landing can now be levelled afterwards.
            k=Kernel(shape)
            r=runner(k,step_mm=0.,**cfg)
            r.process(False)
            self.assertFalse(k.calls)
            k=ReplaceKernel(shape)
            r=runner(k,**cfg)
            r.process(False)
            self.assertEqual(r.count['HOLE'],0)
            if 'keep_faces' in cfg:
                self.assertEqual(r.count['LEVEL'],0)
                self.assertAlmostEqual(k.shape.Volume(),shape.Volume(),4)
            else:
                self.assertEqual(r.count['LEVEL'],1)
                self.assertAlmostEqual(k.shape.Volume(),plate().Volume()-40.*math.pi,4)

    def check_fill(self, kind, depth=None, tilt=False):
        solid = plate().cut(freeform_tool(kind,depth))
        k = Kernel(rotated(solid) if tilt else solid)
        surfaces = [f.data[0] for f in k.faces.values()]
        wall = 20 if kind=='swept' else 43
        self.assertIn(wall,surfaces)
        self.assertTrue(any(e.SolidEdgeType == 'Spline' for f in k.faces.values() for e in f.GetEdges()))
        if kind!='nurbs':
            self.assertEqual(surfaces.count(22),9 + int(depth is not None))
        r = runner(k)
        holes = [c for c in r.start.candidates if c.eligible and c.kind=='HOLE']
        self.assertEqual(len(holes),1,[(c.method,c.reason) for c in r.start.candidates])
        self.assertEqual(len(holes[0].tags),4 + int(depth is not None))
        self.assertEqual(holes[0].through, depth is None)
        status,msg = r.process(False)
        self.assertEqual(status,'ok',(msg,r.report.events))
        self.assertEqual(r.count['HOLE'],1)
        self.assertEqual(r.count['LEVEL']+r.count['TEXT'],0)
        self.assertTrue(k.shape.isValid())
        self.assertEqual(len(k.shape.Faces()),6)
        self.assertAlmostEqual(k.shape.Volume(),plate().Volume(),places=3)

    def test_swept_spline(self):
        self.check_fill('swept')

    def test_swept_spline_and_floor(self):
        self.check_fill('swept',4.)

    def test_bspline_with_flat_neighbors(self):
        self.check_fill('loft')

    def test_bspline_with_flat_floor(self):
        self.check_fill('loft',4.)

    def test_converted_nurbs(self):
        self.check_fill('nurbs')

    def test_converted_cylinder_closed_rim(self):
        for depth in (None,4.):
            with self.subTest(depth=depth):
                k = Kernel(plate().cut(converted_bore(depth)))
                # Both the wall and the flat blind floor are type 43. The
                # circular spline rims each have just one distinct endpoint.
                faces = [f for f in k.faces.values() if f.data[0]==43]
                self.assertEqual(len(faces),1 + int(depth is not None))
                self.assertTrue(any(e.IsClosed() and e.geomType()=='BSPLINE'
                                    for f in faces for e in f.f.Edges()))
                r = runner(k)
                status,msg = r.process(False)
                self.assertEqual(status,'ok',(msg,r.report.events))
                self.assertEqual(r.count['HOLE'],1)
                self.assertEqual(len(k.shape.Faces()),6)
                self.assertAlmostEqual(k.shape.Volume(),plate().Volume(),places=3)

    def test_curvature_exceeds_limit_between_vertices(self):
        for tool in (freeform_tool('loft',bulging=True),converted_bore(radius=16)):
            with self.subTest(volume=tool.Volume()):
                k = Kernel(plate().cut(tool))
                splines = [e for f in k.faces.values() if f.data[0]==43
                           for e in f.GetEdges() if e.SolidEdgeType=='Spline']
                ends = [v.Y for e in splines for v in e.GetVertices()]
                samples = [k.AskCurveProps(e.Tag,i/32.)[0][1] for e in splines for i in range(33)]
                self.assertLess(max(ends)-min(ends),25.)
                self.assertGreater(max(samples)-min(samples),25.)
                r = runner(k)
                r.process(False)
                self.assertFalse(k.calls)

    def test_rotated_through_and_blind(self):
        for kind in ('loft','swept'):
            for depth in (None,4.):
                with self.subTest(kind=kind,depth=depth):
                    self.check_fill(kind,depth,True)

    def test_shallow_bspline_cavity(self):
        self.check_fill('loft',.3)

    def test_mixed_size(self):
        large = plate().cut(freeform_tool('loft',x=112.,width=34.))
        k = Kernel(large.cut(freeform_tool('swept')))
        r = runner(k)
        status,msg = r.process(False)
        self.assertEqual(status,'ok',(msg,r.report.events))
        self.assertEqual(r.count['HOLE'],1)
        self.assertAlmostEqual(k.shape.Volume(),large.Volume(),places=3)
        self.assertEqual([f.data[0] for f in k.faces.values() if f.data[0]!=22],[43])

    def test_protected_spline_wall(self):
        for depth in (None,4.):
            with self.subTest(depth=depth):
                k = Kernel(plate().cut(freeform_tool('loft',depth)))
                next(f for f in k.faces.values() if f.data[0]==43).Name='THERMAL_INTERFACE'
                r = runner(k,step_mm=0.)
                r.process(False)
                self.assertFalse(k.calls)
                for manual in ('THERMAL_INTERFACE',''):
                    original = k.shape
                    model = ReplaceKernel(original)
                    next(f for f in model.faces.values() if f.data[0]==43).Name='THERMAL_INTERFACE'
                    run = runner(model,keep_faces=manual)
                    run.process(False)
                    moves = bool(depth and not manual)
                    self.assertEqual(run.count['HOLE'],0)
                    self.assertEqual(run.count['LEVEL'],int(moves))
                    self.assertAlmostEqual(model.shape.Volume(),(plate() if moves else original).Volume(),4)

    def test_exterior_notch(self):
        k = Kernel(plate().cut(freeform_tool('loft',x=2.)))
        self.assertIn(43,[f.data[0] for f in k.faces.values()])
        r = runner(k)
        r.process(False)
        self.assertFalse(k.calls)


if __name__=='__main__':
    unittest.main(verbosity=2)
