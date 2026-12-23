"""Real Panel Lab planner and undo transactions with simulated NX Replace Face.

The test double uses Open CASCADE prisms to extend straight-sided lands to
the plane chosen by the journal. It does not invoke Siemens NX.
"""
import math
from types import SimpleNamespace as Obj
import unittest

import cadquery as cq

from test_idealize import Kernel, active
from test_policy import rotated, runner, steps


def separated(difference=10., left=20., width=200):
    # The low gap has walls taller than the limit on both sides. Neither
    # land shares a riser with the other one. Only their normal offset counts.
    body = cq.Solid.makeBox(300, width, 18)
    a = cq.Solid.makeBox(75, width, left, (0, 0, 18))
    b = cq.Solid.makeBox(110, width, 20+difference, (190, 0, 18))
    return body.fuse(a, b).clean()


def diagonal_window(angle=0., ramp=0., flat=False):
    """A 4 mm step on the long inside wall of a skewed cutout."""
    blank = cq.Solid.makeBox(300,230,20,(-150,-115,0))
    profile = [(-70,-50),(70,-50),(70,50)]
    if not flat:
        profile.append((0,50))
        if ramp>4:
            profile.extend([(-1,51.5),(-2.5,52)])
        profile.append((-ramp,54))
    dy = 0. if flat else 4.+(70-ramp)*math.tan(math.radians(angle))
    profile.append((-70,50+dy))
    tool = (cq.Workplane('XY').polyline(profile).close().extrude(30).translate((0,0,-5))
            .rotate((0,0,0),(0,0,1),31).val())
    return rotated(blank.cut(tool).clean()).translate((30000,-20000,55000))


def remote_windows(second=4., opposed=True, skew=True, separate=False, draft=0., third=False):
    """Two through openings over 1.2 m apart in-plane, with one close pair of supports."""
    def move(shape):
        if not skew:
            return shape
        return rotated(shape).translate((20000.,-31000.,41500.))
    def tool(x,width,low,high,tilt=0.):
        dy = width*.5*math.tan(math.radians(tilt))
        contour = [(x,low),(x+width,low),(x+width,high+dy),(x,high-dy)]
        prism = cq.Workplane('XY').polyline(contour).close().extrude(16).translate((0,0,-5)).val()
        return prism.rotate((0,0,0),(0,0,1),31) if skew else prism
    a = tool(-850,200,-112,0)
    b = tool(610,250 if third else 140,second,128) if opposed else tool(610,140,-150,second,draft)
    if separate:
        return [move(cq.Solid.makeBox(1020,1540,6,(x,-770,0)).cut(h))
                for x,h in ((-1050,a),(30,b))]
    tools = [a,b,tool(50,120,-195,0)] if third else [a,b]
    return move(cq.Solid.makeBox(2100,1540,6,(-1050,-770,0)).cut(*tools).clean())


def drilled_and_blended(panel, at_step=False, bore=True):
    # A side bore and a bottom edge fillet leave both landings selectable
    # from the beginning. A bore in the low land and a fillet on the riser
    # instead require reacquisition after both other edits.
    solid = panel.Solids()[0]
    bounds = solid.BoundingBox()
    x = 50. if bounds.xmax < 200 else 75.
    z = bounds.zmax-10.
    if bore:
        tool = (cq.Solid.makeCylinder(5., 90., (26., 41., -1.)) if at_step else
                cq.Solid.makeCylinder(3., 240., (29., -1., 5.), (0, 1, 0)))
        solid = solid.cut(tool).Solids()[0]
    px, pz = (x, z) if at_step else (bounds.xmax, 0.)
    edges = [e for e in solid.Edges()
             if abs(e.Center().x-px)+abs(e.Center().z-pz) < 1.e-5]
    assert len(edges) == 1
    return solid.fillet(2., edges)


class ReplaceKernel(Kernel):
    """Drive both collector-based and UF calls against the same solid."""
    def __init__(self, shape, failure=''):
        self.generation = self.created = self.destroyed = 0
        self.edits = []
        self.failure = failure
        super().__init__(shape)
        self.Features.CreateReplaceFaceBuilder = self.builder

    def refresh(self, shape):
        super().refresh(shape)
        # Force the real runner to recover the current tags after each undo.
        self.generation += 1
        for number, face in enumerate(self.faces.values()):
            face.Tag = 1000*self.generation + number
        self.faces = {f.Tag: f for f in self.faces.values()}

    def builder(self, feature):
        assert feature is None
        self.created += 1
        b = Obj(OffsetDistance=Obj())
        def collector(name):
            def assign(rules, append):
                assert not append and len(rules) == 1
                assert all(self.faces.get(f.Tag) is f for f in rules[0])
                setattr(b, name, tuple(f.Tag for f in rules[0]))
            return Obj(ReplaceRules=assign)
        b.ReplaceFaces = collector('targets')
        b.ReplacementFaces = collector('datum')
        def commit():
            assert float(b.OffsetDistance.RightHandSide) == 0
            assert len(b.datum) == 1
            self.replace('builder', b.targets, b.datum[0], b.ReverseDirection)
            return Obj(GetFeatureErrorMessages=lambda: [], GetFeatureWarningMessages=lambda: [])
        b.CommitFeature = commit
        b.Destroy = lambda: setattr(self, 'destroyed', self.destroyed+1)
        return b

    def CreateReplaceFace(self, targets, size, omitted, count, datum, reverse):
        assert len(targets) == size and not count and not omitted
        self.replace('UF', targets, datum, reverse)
        return 101

    def replace(self, api, targets, datum, reverse):
        assert targets and datum not in targets
        reference = self.faces[datum].f
        normal = reference.normalAt().multiply(-1 if reverse else 1)
        moves = []
        additions, cuts = [], []
        for tag in targets:
            face = self.faces[tag].f
            if face.geomType() not in ('PLANE','BSPLINE') or normal.dot(face.normalAt()) < math.cos(math.radians(1.))-1.e-10:
                # A vertical riser may be selected along with the floors.
                continue
            distance = normal.dot(reference.Center() - face.Center())
            assert 0 < abs(distance) <= 10.0000001
            moves.append(distance)
            pieces = additions if distance>0 else cuts
            if normal.cross(face.normalAt()).Length > 1.e-8:
                # A prism of uniform depth would leave the tilted surface.
                # Extend it past the tool, then trim at the actual plane.
                span = 3.*self.shape.BoundingBox().DiagonalLength
                top = cq.Face.makePlane(span,span,reference.Center(),normal)
                travel = normal.multiply(math.copysign(span,distance))
                clip = cq.Solid.extrudeLinear(top.outerWire(),[],travel.multiply(-1))
                lift = cq.Solid.extrudeLinear(face.outerWire(),face.innerWires(),travel)
                pieces.append(lift.intersect(clip))
                continue
            travel = distance * (.5 if self.failure == 'partial' else 1)
            slab = cq.Solid.extrudeLinear(face.outerWire(),face.innerWires(),normal.multiply(travel))
            pieces.append(slab)
        assert additions or cuts
        self.edits.append((api, self.generation, tuple(sorted(moves))))
        if self.failure=='shared':
            raise RuntimeError('simulated failure extending a shared shoulder')
        if self.failure == 'multiple' and len(moves)>1:
            raise RuntimeError('simulated rejection of multiple terrace faces')
        if self.failure == 'noop':
            return
        result = self.shape.fuse(*additions) if additions else self.shape
        self.refresh((result.cut(*cuts) if cuts else result).clean())
        if self.failure == 'builder' and api == 'builder':
            raise RuntimeError('simulated builder failure after geometry changed')


class OffsetKernel(ReplaceKernel):
    """The two NX replacement routes reject a disconnected datum."""
    def replace(self, api, targets, datum, reverse):
        self.edits.append((api,self.generation,()))
        raise RuntimeError('simulated disconnected support rejection')

    def CreateFaceOffset(self, expression, tags):
        assert isinstance(expression,str) and len(tags)==1
        wall = self.faces[tags[0]].f
        distance = float(expression)
        self.edits.append(('offset',self.generation,(distance,)))
        if self.failure=='noop':
            return 102
        if self.failure=='partial':
            distance *= .5
        slab = cq.Solid.extrudeLinear(wall.outerWire(),wall.innerWires(),wall.normalAt().multiply(distance))
        result = self.shape.fuse(slab) if distance>0 else self.shape.cut(slab)
        self.refresh(result.clean())
        return 102


class ReplaceTests(unittest.TestCase):
    def run_edit(self, kernel, **opts):
        model = runner(kernel, step_mm=10., **opts)
        status, message = model.process(False)
        self.assertEqual(kernel.created, kernel.destroyed)
        self.assertFalse(kernel.calls, 'Delete Face unexpectedly used')
        self.assertTrue(kernel.shape.isValid())
        return model, status, message

    def same_solid(self, actual, expected):
        self.assertEqual(len(actual.Solids()), 1)
        self.assertAlmostEqual(actual.Volume(), expected.Volume(), 4)
        self.assertLess(actual.cut(expected).Volume(), .0001)
        self.assertLess(expected.cut(actual).Volume(), .0001)

    def check_remote_windows(self, opposed, offset, skew=True, failure=''):
        shape = remote_windows(second=offset,opposed=opposed,skew=skew)
        k = ReplaceKernel(shape, failure)
        run,status,msg = self.run_edit(k)
        self.assertEqual(status,'ok',msg)
        self.assertEqual(run.count['LEVEL'],1,run.report.events)
        self.assertEqual(run.count['HOLE'],0)
        self.assertEqual(k.edits[-1][0],'UF' if failure=='builder' else 'builder')
        self.assertAlmostEqual(abs(k.edits[-1][2][0]),abs(offset),6)
        # The longer 200 mm wall is the datum. A 140 x 6 mm strip on the
        # other opening changes side. Both skins keep two through windows.
        expected = remote_windows(second=0.,opposed=opposed,skew=skew)
        self.same_solid(k.shape,expected)
        self.assertAlmostEqual(k.shape.Volume()-shape.Volume(),(-1 if opposed else 1)*140*6*offset,4)
        self.assertEqual(len(k.shape.Faces()),14)
        self.assertEqual(sorted(len(f.innerWires()) for f in k.shape.Faces() if f.innerWires()),[2,2])
        self.assertFalse(active(runner(k)))
        if failure=='builder':
            self.assertGreater(k.undo,0)
            self.assertGreater(k.edits[-1][1],k.edits[0][1])

    def test_remote_windows_independent_of_bore_detection(self):
        from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert
        for mode in ('hardware','nurbs'):
            with self.subTest(mode=mode):
                shape = remote_windows()
                if mode=='nurbs':
                    shape = cq.Shape.cast(BRepBuilderAPI_NurbsConvert(shape.wrapped,True).Shape())
                k = ReplaceKernel(shape)
                if mode=='hardware':
                    k.body.Name = 'SP2_CON_BRACKET'
                plan = runner(k)
                candidates = [c for c in active(plan) if c.kind=='LEVEL']
                self.assertEqual(len(candidates),1)
                self.assertTrue(candidates[0].reverse)
                self.assertAlmostEqual(candidates[0].size,4.,5)
                status,msg = plan.process(False)
                self.assertEqual(status,'ok',msg)
                self.assertEqual(plan.count['LEVEL'],1,plan.report.events)
                self.assertEqual(plan.count['HOLE'],0)
                # Coplanar NURBS fragments can remain after the simulated
                # cut. Check the symmetric difference as well as integrated
                # volume (relative tolerance 1e-9 for the converted body).
                expected = remote_windows(second=0.)
                self.assertTrue(k.shape.isValid())
                self.assertEqual(len(k.shape.Solids()),1)
                self.assertTrue(math.isclose(k.shape.Volume(),expected.Volume(),rel_tol=1.e-9))
                self.assertLess(k.shape.cut(expected).Volume(),.0001)
                self.assertLess(expected.cut(k.shape).Volume(),.0001)
                self.assertFalse(active(runner(k)))

    def test_filename_selects_scope(self):
        for name in ('PANEL_ASSY/BRACKET_122.prt',r'C:\deck\SCP1_CON BRACKET.PRT','SP2_CON_BKTA.prt'):
            with self.subTest(name=name):
                s=remote_windows()
                k=ReplaceKernel(s)
                k.body.Name='panel'
                r,_,_=self.run_edit(k,input=name)
                self.assertEqual(r.step_mm,0.)
                self.assertFalse(k.edits)
                self.same_solid(k.shape,s)
                expected=steps((10.,))
                k=ReplaceKernel(drilled_and_blended(expected,at_step=True))
                k.body.Name='SCP1_CON BRACKET'
                r=runner(k,input=name)
                r.process(False)
                self.assertEqual((r.count['HOLE'],r.count['BLEND'],r.count['LEVEL']),(1,1,0))
                self.same_solid(k.shape,expected)
        for name in ('SIDE_CLOSUREpANel_2.PRT','lowerDeCk12.prt','tcp_new.prt','tcp_6.prt','ob_new.prt'):
            k=ReplaceKernel(remote_windows())
            self.run_edit(k,input=name)
            self.same_solid(k.shape,remote_windows(second=0.))

    def test_remote_ledge_independent_of_mode(self):
        def fixture(shift):
            return rotated(cq.Solid.makeBox(1780,500,40).cut(
                cq.Solid.makeBox(200,125,50,(60,120,-5)),
                cq.Solid.makeBox(140,85,50,(1520,264,-5)),
                cq.Solid.makeBox(170,115+shift,25,(1505,249-shift,20))).clean())
        for mode in ('Fasteners','Through','Closed','AllDrills'):
            with self.subTest(mode=mode):
                k=ReplaceKernel(fixture(0))
                r,status,msg=self.run_edit(k,hole_mode=mode)
                self.assertEqual(status,'ok',msg)
                self.same_solid(k.shape,fixture(4))
                self.assertTrue(any(a[0]=='개구부 평면 정렬 결과' and '4 → 0.000000 mm' in a[1] for a in r.report.events))

    def test_remote_signed_threshold(self):
        for opposed in (True,False):
            for gap in (-4.,10.,-10.):
                self.check_remote_windows(opposed,gap)
            for gap in (-10.001,10.001):
                shape=remote_windows(second=gap,opposed=opposed)
                k=ReplaceKernel(shape)
                self.run_edit(k)
                self.assertFalse(k.edits)
                self.same_solid(k.shape,shape)

    def test_remote_windows_same_facing(self):
        self.check_remote_windows(False,4.)

    def test_remote_windows_opposite_facing(self):
        # Nonoverlapping spans: aligning the second wall can add or remove
        # material, depending on which side of the datum it starts on.
        for offset,skew in ((4.,False),(4.,True),(-4.,True),(10.,True)):
            with self.subTest(offset=offset,skew=skew):
                self.check_remote_windows(True,offset,skew)

    def test_remote_windows_reverse_uf_after_failed_builder(self):
        self.check_remote_windows(True,4.,failure='builder')

    def test_remote_windows_drafted_wall_signed_travel(self):
        # The second wall lies 3.39 to 4.61 mm from the first. Using the
        # second wall as the tool would project over 16 mm at the first.
        shape = remote_windows(second=-4.,opposed=False,draft=.5)
        k = ReplaceKernel(shape)
        run,status,msg = self.run_edit(k)
        self.assertEqual(status,'ok',msg)
        self.assertEqual(run.count['LEVEL'],1)
        self.assertAlmostEqual(k.edits[-1][2][0],-4.,6)
        self.same_solid(k.shape,remote_windows(second=0.,opposed=False))
        # A constant offset would leave a tilted surface. Leave the pair
        # unchanged if neither true plane replacement is available.
        k = OffsetKernel(shape)
        run,_,_ = self.run_edit(k)
        self.assertEqual(run.count['LEVEL'],0)
        self.assertEqual({api for api,_,_ in k.edits},{'builder','UF'})
        self.assertIs(k.shape,shape)

    def test_remote_windows_duplicate_supports(self):
        # Two walls already share a support. A larger 250 mm isolated wall
        # should move to their level rather than moving both other windows.
        shape = remote_windows(third=True)
        k = ReplaceKernel(shape)
        run,status,msg = self.run_edit(k)
        self.assertEqual(status,'ok',msg)
        self.assertEqual(run.count['LEVEL'],1)
        self.same_solid(k.shape,remote_windows(second=0.,third=True))
        self.assertFalse(active(runner(k)))

    def test_remote_windows_exact_offset_fallback(self):
        for opposed,fault in ((False,''),(True,''),(True,'noop'),(True,'partial')):
            with self.subTest(opposed=opposed,fault=fault):
                shape = remote_windows(opposed=opposed)
                k = OffsetKernel(shape,fault)
                run,status,msg = self.run_edit(k)
                self.assertEqual({api for api,_,_ in k.edits},{'builder','UF','offset'})
                self.assertGreaterEqual(k.undo,2)
                if fault:
                    self.assertEqual(run.count['LEVEL'],0)
                    self.same_solid(k.shape,shape)
                else:
                    self.assertEqual(status,'ok',msg)
                    self.assertEqual(run.count['LEVEL'],1)
                    self.assertAlmostEqual(k.edits[-1][2][0],-4. if opposed else 4.,6)
                    self.same_solid(k.shape,remote_windows(second=0.,opposed=opposed))

    def test_remote_windows_opposed_skip_over_limit_and_keep(self):
        for limit in (0.,3.99):
            k = ReplaceKernel(remote_windows())
            run = runner(k,step_mm=limit)
            self.assertEqual(run.process(False)[0],'unchanged')
            self.assertFalse(k.edits)
        for gap,area in ((10.001,0),(4.,200*6),(4.,140*6)):
            with self.subTest(gap=gap,area=area):
                shape = remote_windows(second=gap,skew=False)
                k = ReplaceKernel(shape)
                if area:
                    wall = next(f for f in k.faces.values() if abs(f.f.Area()-area)<1.e-5 and
                                abs(f.f.Center().y)<5)
                    wall.Name='DO_NOT_MOVE'
                run,status,msg = self.run_edit(k,keep_faces='DO_NOT_MOVE' if area else '')
                self.assertEqual(status,'unchanged',msg)
                self.assertFalse(k.edits)
                self.assertFalse(active(run))
                self.assertIs(k.shape,shape)

    def test_remote_windows_across_distinct_solids(self):
        for opposed in (True,False):
            solids = remote_windows(opposed=opposed,separate=True)
            k = ReplaceKernel(cq.Compound.makeCompound(solids))
            refs = {face.f.hashCode():face for face in k.faces.values()}
            k.Bodies = [Obj(Tag=50+i,Name='panel',IsSolidBody=True,
                            GetFaces=lambda part=s: [refs[f.hashCode()] for f in part.Faces()])
                        for i,s in enumerate(solids)]
            self.assertFalse(active(runner(k)))

    def test_remote_windows_overlap_and_same_slot_keep_material(self):
        plate = cq.Solid.makeBox(420,300,6)
        # Opposed walls in the same slot and across a 4 mm web must not
        # coincide. In the latter case the facing spans overlap by 50 mm.
        slot = cq.Solid.makeBox(4,96,12,(60,60,-2))
        a = cq.Solid.makeBox(100,80,12,(70,60,-2))
        b = cq.Solid.makeBox(140,72,12,(120,144,-2))
        for shape in (plate.cut(slot),plate.cut(a,b)):
            k = ReplaceKernel(rotated(shape))
            run,status,msg = self.run_edit(k,hole_mm=0.)
            self.assertEqual(status,'unchanged',msg)
            self.assertFalse(k.edits)
            self.assertFalse(active(run))
            self.assertEqual(k.created,0)

    def test_remote_windows_opposed_partial_and_noop_are_undone(self):
        for fault in ('noop','partial'):
            with self.subTest(fault=fault):
                shape = remote_windows()
                k = ReplaceKernel(shape,fault)
                run,_,_ = self.run_edit(k)
                self.assertEqual(run.count['LEVEL'],0)
                self.assertTrue(k.edits)
                self.assertEqual(k.undo,len(k.edits))
                self.same_solid(k.shape,shape)

    def test_actual_cleanup_order_and_result(self):
        for plate, expected in ((steps((10.,)), cq.Solid.makeBox(160, 100, 20)),
                                (separated(), separated(left=30.))):
            for at_step in (False, True):
                with self.subTest(length=plate.BoundingBox().xmax, at_step=at_step):
                    k = ReplaceKernel(rotated(drilled_and_blended(plate, at_step)))
                    run = runner(k, step_mm=10.)
                    status, message = run.process(False)
                    self.assertEqual(status, 'ok', message)
                    self.assertEqual([c['kind'] for c in run.report.item['changes']
                                      if c['result']=='applied'], ['HOLE','BLEND','LEVEL'])
                    self.assertEqual(k.created, k.destroyed)
                    self.assertEqual(k.edits[0][0], 'builder')
                    self.assertAlmostEqual(k.edits[0][2][0], 10., 6)
                    self.same_solid(k.shape, rotated(expected))

    def test_level_after_blend_even_with_holes_off(self):
        k = ReplaceKernel(rotated(drilled_and_blended(steps((10.,)), at_step=True, bore=False)))
        run = runner(k, hole_mm=0., step_mm=10.)
        self.assertEqual(run.process(False)[0], 'ok')
        self.assertEqual([c['kind'] for c in run.report.item['changes']
                          if c['result']=='applied'], ['BLEND','LEVEL'])
        self.assertEqual(k.edits[0][0], 'builder')
        self.same_solid(k.shape, rotated(cq.Solid.makeBox(160,100,20)))

    def test_separated_landing_retains_round_opening(self):
        tool = cq.Solid.makeCylinder(5., 90., (30.,41.,-1.))
        for width in (200.,120.):
            with self.subTest(width=width):
                k = ReplaceKernel(rotated(separated(width=width).cut(tool)))
                run, status, message = self.run_edit(k, hole_mm=0.)
                self.assertEqual(status, 'ok', message)
                self.assertEqual(run.count['LEVEL'], 1)
                self.assertEqual(run.count['HOLE'], 0)
                self.same_solid(k.shape, rotated(separated(left=30.,width=width).cut(tool)))

    def test_retained_deep_bore_does_not_block_either_landing(self):
        panel = cq.Solid.makeBox(300,210,16).fuse(cq.Solid.makeBox(80,210,5,(0,0,16))).clean()
        # Both end lands sit >10 mm above the floor of each bore. A floor
        # at 24 mm is also a valid outward tool for the valley at 18 mm.
        high = separated(left=30.)
        filled = high.fuse(cq.Solid.makeBox(115,200,6,(75,0,18))).clean()
        for before, after, z, centers, moves in (
                (panel,cq.Solid.makeBox(300,210,21),4.,(40.,210.),[5.]),
                (separated(),high,6.,(45.,245.),[10.]),
                (separated(),filled,24.,(45.,245.),[6.,10.])):
            for x in centers:
                with self.subTest(x=x,z=z):
                    bore = cq.Solid.makeCylinder(20.,45.,(x,100.,z))
                    k = ReplaceKernel(rotated(before.cut(bore).clean()))
                    run, status, message = self.run_edit(k)
                    self.assertEqual(status,'ok',message)
                    self.assertEqual(run.count['LEVEL'],len(moves))
                    self.assertEqual(sorted(round(d,6) for _,_,ds in k.edits for d in ds),moves)
                    self.assertEqual(run.count['HOLE'],0)
                    self.same_solid(k.shape, rotated(after.cut(bore)))

    def test_shallow_broad_seat_unless_explicitly_protected(self):
        body = cq.Solid.makeBox(180,120,20)
        for depth, label, keep, replace in ((8.,'','',True), (10.,'','',True), (10.001,'','',False),
                                           (8.,'THERMAL_CONTACT','',True),
                                           (8.,'THERMAL_CONTACT','THERMAL_CONTACT',False)):
            with self.subTest(depth=depth, label=label, keep=keep):
                shape = body.cut(cq.Solid.makeBox(36.,36.,depth+2.,(20,20,20-depth)))
                k = ReplaceKernel(shape)
                floor = next(f for f in k.faces.values() if abs(f.f.Center().z-(20-depth))<1.e-6)
                floor.Name = label
                run, status, message = self.run_edit(k, keep_faces=keep)
                self.assertEqual(status, 'ok' if replace else 'unchanged', message)
                self.assertEqual(run.count['LEVEL'], int(replace))
                self.assertEqual(run.count['HOLE'], 0)
                if replace:
                    self.assertEqual(k.edits[0][0], 'builder')
                self.same_solid(k.shape, body if replace else shape)

    def test_same_five_mm_step_regardless_of_automatic_name_or_surface_code(self):
        # Change only NX metadata on the same B-rep. Verify the committed
        # geometry too, since validation used to undo edits near named faces.
        for case in ('plain','PAD','MOUNTING','riser','body','part','spline_floor','spline_base'):
            with self.subTest(case=case):
                k = ReplaceKernel(steps((5.,)))
                def face_at(z):
                    return next(f for f in k.faces.values() if abs(f.f.Center().z-z)<1.e-6)
                if case in ('PAD','MOUNTING'):
                    face_at(10.).Name = case
                if case=='riser':
                    face_at(12.5).Name = 'PAD'
                if case=='body':
                    k.body.Name = 'SCP1_CON BRACKET'
                if case.startswith('spline_'):
                    face = face_at(10. if case=='spline_floor' else 15.)
                    face.data = (43,face.data[1],(0.,0.,0.))+face.data[3:]
                run, status, msg = self.run_edit(k, input='sIdE_dEcK122.prt' if case=='part' else 'panel.prt')
                self.assertEqual(status,'ok',msg)
                self.assertEqual(run.count['LEVEL'],1,run.report.events)
                self.assertEqual(k.edits[0][0],'builder')
                self.assertAlmostEqual(k.edits[0][2][0],5.,6)
                self.same_solid(k.shape,cq.Solid.makeBox(160,100,15))

    def test_nurbs_panel_accepts_flat_landing_but_not_curved_patch(self):
        from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert
        # On the arched variant the four corners still lie on the same
        # plane and the centre normal is +Z. Interior samples distinguish it.
        arch = (cq.Workplane('XZ').moveTo(0,0).lineTo(160,0).lineTo(160,15)
                .lineTo(50,15).lineTo(50,10).threePointArc((25,10.5),(0,10))
                .close().extrude(100).val())
        for shape,expected in ((steps((5.,)),1),(arch,0)):
            with self.subTest(expected=expected):
                converted = BRepBuilderAPI_NurbsConvert(rotated(shape).wrapped,True).Shape()
                k = ReplaceKernel(cq.Shape.cast(converted))
                self.assertEqual({f.data[0] for f in k.faces.values()},{43})
                candidates = [c for c in active(runner(k)) if c.kind=='LEVEL']
                self.assertEqual(len(candidates),expected)
                if expected:
                    self.assertAlmostEqual(candidates[0].size,5.,5)
                    # OCC may retain an imprinted seam between two flat
                    # NURBS patches after the prism operation. In that case
                    # require the journal to heal the seam, not report success.
                    run = runner(k)
                    status,msg = run.process(False)
                    self.assertEqual(run.count['LEVEL'],1,msg)
                    self.assertTrue(k.edits)
                    self.assertEqual(k.created,k.destroyed)
                    self.assertTrue(k.shape.isValid())
                    self.assertEqual(len(k.shape.Faces()),6)
                    self.same_solid(k.shape,rotated(cq.Solid.makeBox(160,100,15)))

    def test_level_report_for_automatic_explicit_and_distant_faces(self):
        for keep, height, expected in (('', 5., 1),('PAD', 5., 0),('', 10.01, 0)):
            k = ReplaceKernel(steps((height,)))
            next(f for f in k.faces.values() if abs(f.f.Center().z-10.)<1.e-6).Name='PAD'
            run,_,_ = self.run_edit(k,keep_faces=keep)
            log = {row[0]:row[1] for row in run.report.events}
            self.assertIn('직접 보호 %d'%int(bool(keep)),log['단차 평면 검사'])
            self.assertIn('교체 완료 %d그룹'%expected,log['단차 처리 결과'])
            self.assertIn('남은 후보 0면',log['단차 처리 결과'])
            self.assertEqual('단차 교체 시도' in log,bool(expected))
            if expected:
                self.assertIn('5 mm',log['단차 교체 시도'])
            elif not keep:
                self.assertIn('최소 간격 10.01 mm',log['단차 평면 검사'])

    def test_small_angle_in_world_coordinates(self):
        # Repeat after rotating and moving far from the global origin.
        for angle,expected in ((.001,1),(.01,1),(.0101,1),(.1,1),(1.,1),(1.01,0)):
            dy = 50.*math.tan(math.radians(angle))
            panel = (cq.Workplane('XZ').polyline([(0,0),(160,0),(160,15),(50,15),
                                                  (50,10),(0,10+dy)]).close().extrude(100).val())
            for move in (lambda s:s, lambda s:rotated(s).translate((50000.,-60000.,10000.))):
                shape=move(panel)
                with self.subTest(angle=angle,position=shape.Center().toTuple()):
                    k = ReplaceKernel(shape)
                    run,status,msg = self.run_edit(k)
                    choices = [c for c in run.start.candidates if c.kind=='LEVEL' and c.eligible]
                    self.assertEqual(len(choices),expected)
                    self.assertEqual(run.count['LEVEL'],expected,msg)
                    if expected:
                        self.assertAlmostEqual(choices[0].size,5.-dy*.5,delta=.005)
                        self.same_solid(k.shape,move(cq.Solid.makeBox(160,100,15,(0,-100,0))))
                    else:
                        self.assertFalse(k.edits)

    def test_diagonal_aperture_step_and_chamfer_chain(self):
        expected = diagonal_window(flat=True)
        for draft in (0.,.5):
            for ramp,nwalls in ((0.,1),(4.,1),(6.,3)):
                with self.subTest(draft=draft,ramp=ramp):
                    k = ReplaceKernel(diagonal_window(draft,ramp))
                    run = runner(k)
                    start = [c for c in active(run) if c.kind=='LEVEL']
                    self.assertEqual(len(start),1)
                    target = start[0]
                    self.assertEqual(len(target.connector_signatures),nwalls)
                    self.assertAlmostEqual(target.gap_ranges[target.floors[0]][1],4.,5)
                    status,msg = run.process(False)
                    self.assertEqual(status,'ok',msg)
                    self.assertEqual(run.count['LEVEL'],1)
                    self.assertEqual(run.count['HOLE'],0)
                    self.assertEqual(k.created,k.destroyed)
                    self.assertTrue(k.shape.isValid())
                    self.assertEqual(len(k.shape.Faces()),10)
                    self.same_solid(k.shape,expected)
                    self.assertFalse(active(runner(k)))
                    if ramp:
                        # Translating just the landing would leave a triangular
                        # cutout. The first attempt must be undone and retried.
                        self.assertGreater(k.undo,0)
                        self.assertTrue(any(x[0]=='단차 교체 복구' and '연결벽' in x[1]
                                            for x in run.report.events))
                        self.assertEqual(k.calls,[('face',nwalls+1)])

    def test_diagonal_window_manual_keep(self):
        shape = diagonal_window(.5,4.)
        k = ReplaceKernel(shape)
        probe = runner(k)
        floor = next(c for c in active(probe) if c.kind=='LEVEL').floors[0]
        keep = probe.panel.id[floor]
        run,status,msg = self.run_edit(k,keep_faces=keep)
        self.assertEqual(status,'unchanged',msg)
        self.assertFalse(k.edits)
        self.assertIs(k.shape,shape)

    def test_stepped_diagonal_window_through_thickness(self):
        blank = cq.Solid.makeBox(300,230,30,(-150,-115,0))
        def opening(offset,z):
            return (cq.Solid.makeBox(140+offset*2,80+offset*2,40,(-70-offset,-40-offset,z))
                    .rotate((0,0,0),(0,0,1),37))
        expected = blank.cut(opening(0,-2))
        shape = rotated(expected.cut(opening(4,15)).clean())
        k = ReplaceKernel(shape)
        run,status,msg = self.run_edit(k)
        self.assertEqual(status,'ok',msg)
        self.assertEqual(run.count['HOLE'],0)
        self.assertEqual(run.count['LEVEL'],4)
        self.assertEqual(len(k.shape.Faces()),10)
        self.same_solid(k.shape,rotated(expected))
        k = ReplaceKernel(shape,'shared')
        attempt = runner(k)
        status,msg = attempt.process(False)
        self.assertEqual(status,'ok',msg)
        self.assertEqual(attempt.count['LEVEL'],1)
        self.assertEqual(k.calls,[('face',5)])
        self.assertEqual(k.undo,2)
        self.assertEqual(len(k.shape.Faces()),10)
        self.assertTrue(any(row[0]=='개구부 공통 턱 재시도' for row in attempt.report.events))
        self.same_solid(k.shape,rotated(expected))
        # A manually protected member invalidates the paired-ring fallback.
        k = ReplaceKernel(shape,'shared')
        scan = runner(k)
        keep = scan.panel.id[active(scan)[0].floors[0]]
        attempt = runner(k,keep_faces=keep)
        attempt.process(False)
        self.assertFalse(k.calls)
        self.assertEqual(attempt.count['LEVEL'],0)
        self.same_solid(k.shape,shape)

    def test_outer_notch_on_flank_uses_adjacent_outer_plane(self):
        plate = cq.Solid.makeBox(160,100,12)
        notch = cq.Solid.makeBox(50,6,16,(62,95,-1))
        k = ReplaceKernel(rotated(plate.cut(notch).clean()))
        run,status,msg = self.run_edit(k)
        self.assertEqual(status,'ok',msg)
        self.assertEqual(run.count['LEVEL'],1,run.report.events)
        self.assertAlmostEqual(k.edits[0][2][0],5.,6)
        self.same_solid(k.shape,rotated(plate))

    def test_higher_intervening_land_does_not_block_a_disconnected_pair(self):
        # The 56 mm high middle land is out of range of both 38 and 43 mm
        # end lands. The 5 mm change must not cover the gaps or the bore.
        middle = cq.Solid.makeBox(40,120,38,(110,0,18))
        bore = cq.Solid.makeCylinder(17,80,(30,60,-1))
        def shape(left):
            return rotated(separated(5.,left,120.).fuse(middle).cut(bore).clean())
        k = ReplaceKernel(shape(20.))
        run,status,msg = self.run_edit(k)
        self.assertEqual(status,'ok',msg)
        self.assertEqual(run.count['LEVEL'],1,run.report.events)
        self.assertAlmostEqual(k.edits[0][2][0],5.,6)
        self.same_solid(k.shape,shape(25.))
        again,status,msg = self.run_edit(k)
        self.assertEqual(status,'unchanged',msg)
        self.assertEqual(again.count['LEVEL'],0)
        self.assertEqual(len(k.edits),1)

    def test_blind_rounded_seat_is_levelled_and_through_opening_remains(self):
        from test_innerblend import window_tool
        panel = cq.Solid.makeBox(160,100,10)
        seat = window_tool().translate((0,0,6))
        aperture = cq.Solid.makeCylinder(15.,14.,(25.,50.,-2.))
        bolt = cq.Solid.makeCylinder(4.,14.,(130.,50.,-2.))
        k = ReplaceKernel(rotated(panel.cut(seat).cut(aperture).cut(bolt)))
        run = runner(k)
        status, message = run.process(False)
        self.assertEqual(status, 'ok', message)
        self.assertEqual([c['kind'] for c in run.report.item['changes']
                          if c['result']=='applied'], ['HOLE']+['BLEND']*4+['LEVEL'])
        self.assertEqual(k.edits[0][0], 'builder')
        self.assertAlmostEqual(k.edits[0][2][0], 6., 6)
        self.same_solid(k.shape, rotated(panel.cut(aperture)))

    def test_separated_group_rejection_retries_individually(self):
        def shape(heights):
            base = cq.Solid.makeBox(400, 200, 18)
            lands = [cq.Solid.makeBox(w, 200, h-18, (x,0,18))
                     for (x,w),h in zip(((0,75),(155,75),(290,110)),heights)]
            return base.fuse(*lands).clean()
        k = ReplaceKernel(rotated(shape((40.,44.,50.))), 'multiple')
        run, status, message = self.run_edit(k)
        self.assertEqual(status, 'ok', message)
        self.assertTrue(any(len(moves)==1 for _,_,moves in k.edits))
        self.assertGreaterEqual(run.count['LEVEL'], 1)
        self.same_solid(k.shape, rotated(shape((50.,50.,50.))))

    def test_disconnected_lands_at_ten_including_tilted(self):
        flipped = lambda shape: shape.rotate((0, 0, 0), (1, 0, 0), 180)
        for transform, width in ((lambda s: s, 200), (rotated, 200), (flipped, 200), (rotated, 120)):
            with self.subTest(transform=transform, width=width):
                before = transform(separated(width=width))
                k = ReplaceKernel(before)
                run, status, message = self.run_edit(k)
                self.assertEqual(status, 'ok', message)
                self.assertEqual(run.count['LEVEL'], 1)
                self.assertEqual(len(k.edits), 1)
                self.assertEqual(k.edits[0][0], 'builder')
                self.assertAlmostEqual(k.edits[0][2][0], 10., 6)
                self.assertEqual(k.undo, 0)
                # Both regions and all risers still exist, at new heights.
                self.assertEqual(len(before.Faces()), len(k.shape.Faces()))
                self.same_solid(k.shape, transform(separated(left=30., width=width)))

    def test_exceeds_threshold_and_opposite_caps(self):
        # These lands meet a 7 mm riser but their planes diverge.
        wedge = cq.Workplane('XZ').polyline([(0, 0), (300, 0), (300, 24), (150, 24),
                                             (150, 17), (0, 12)]).close().extrude(180).val()
        for shape in (rotated(separated(10.001)), cq.Solid.makeBox(140, 95, 2), wedge):
            k = ReplaceKernel(shape)
            run, _, _ = self.run_edit(k)
            self.assertFalse(active(run))
            self.assertFalse(k.edits)
            self.assertEqual(k.created, 0)
            self.assertIs(k.shape, shape)

    def test_separate_bodies(self):
        a = cq.Solid.makeBox(160, 80, 15)
        b = cq.Solid.makeBox(160, 80, 22, (230, 0, 0))
        k = ReplaceKernel(cq.Compound.makeCompound([a, b]))
        by_shape = {face.f.hashCode(): face for face in k.faces.values()}
        k.Bodies = [Obj(Tag=50+i, Name='panel', IsSolidBody=True,
                        GetFaces=lambda s=s: [by_shape[f.hashCode()] for f in s.Faces()])
                    for i, s in enumerate((a, b))]
        self.assertFalse(active(runner(k, step_mm=10.)))

    def test_terraces_to_high_datum(self):
        for rises in ((4., 6.), (6., 6.)):
            with self.subTest(rises=rises):
                k = ReplaceKernel(rotated(steps(rises)))
                run, status, message = self.run_edit(k)
                self.assertEqual(status, 'ok', message)
                self.assertGreater(run.count['LEVEL'], 0)
                self.assertTrue(k.edits and all(api == 'builder' for api, _, _ in k.edits))
                if sum(rises) > 10:
                    self.assertEqual(len(k.edits), 2)
                    for _, _, moves in k.edits:
                        self.assertAlmostEqual(max(moves), 6., 6)
                self.same_solid(k.shape, rotated(cq.Solid.makeBox(160, 100, 10+sum(rises))))

    def test_sidewall_in_a_different_plane_family(self):
        # Both broad caps are already continuous. The step is on the +Y flank.
        base = cq.Solid.makeBox(280, 100, 14)
        lip = cq.Solid.makeBox(160, 7, 14, (120, 100, 0))
        k = ReplaceKernel(rotated(base.fuse(lip).clean()))
        run, status, message = self.run_edit(k)
        self.assertEqual(status, 'ok', message)
        self.assertEqual(run.count['LEVEL'], 1)
        self.assertAlmostEqual(k.edits[0][2][0], 7., 6)
        self.same_solid(k.shape, rotated(cq.Solid.makeBox(280, 107, 14)))

    def test_sloped_riser_between_parallel_lands(self):
        # Extending the low land overlaps the inclined riser. The change in
        # volume is 186480 mm³, over 1% off a simple area * offset estimate.
        shape = cq.Workplane('XZ').polyline([(0, 0), (300, 0), (300, 19), (146, 19),
                                             (150, 12), (0, 12)]).close().extrude(180).val()
        k = ReplaceKernel(shape)
        run, status, message = self.run_edit(k)
        self.assertEqual(status, 'ok', message)
        self.assertEqual(run.count['LEVEL'], 1)
        self.assertAlmostEqual(k.shape.Volume()-shape.Volume(), 186480., 5)
        self.same_solid(k.shape, cq.Solid.makeBox(300, 180, 19, (0, -180, 0)))

    def test_managed_commit_failure_then_uf_with_fresh_tags(self):
        k = ReplaceKernel(separated(), 'builder')
        run, status, message = self.run_edit(k)
        self.assertEqual(status, 'ok', message)
        self.assertEqual(run.count['LEVEL'], 1)
        self.assertEqual(k.edits[0][0], 'builder')
        self.assertEqual(k.edits[-1][0], 'UF')
        self.assertGreater(k.edits[-1][1], k.edits[0][1])
        self.assertGreater(k.undo, 0)
        self.same_solid(k.shape, separated(left=30.))

    def test_noop_and_partial_move_restore_solid(self):
        for fault in ('noop', 'partial'):
            with self.subTest(fault=fault):
                shape = separated()
                k = ReplaceKernel(shape, fault)
                run, _, _ = self.run_edit(k)
                self.assertEqual(run.count['LEVEL'], 0)
                self.assertTrue(k.edits)
                self.assertEqual(k.undo, len(k.edits))
                self.same_solid(k.shape, shape)

    def test_protected_land_and_scan_only(self):
        shape = separated()
        k = ReplaceKernel(shape)
        floor = next(f for f in k.faces.values() if abs(f.f.Center().z - 38.) < 1.e-6)
        floor.Name = 'THERMAL_CONTACT'
        self.assertFalse(active(runner(k, step_mm=10., keep_faces='THERMAL_CONTACT')))
        self.assertTrue(active(runner(k, step_mm=10.)))
        floor_id = runner(k).panel.id[floor.Tag]
        self.assertFalse(active(runner(k, step_mm=10., keep_faces=floor_id)))
        k = ReplaceKernel(shape)
        self.assertFalse(active(runner(k, step_mm=0.)))
        scan = runner(k, step_mm=10., preview=True)
        self.assertTrue(active(scan))
        self.assertEqual(scan.process(True)[0], 'preview')
        self.assertFalse(k.edits)
        self.assertEqual(k.created, 0)
        self.assertIs(k.shape, shape)


if __name__ == '__main__':
    unittest.main(verbosity=2)
