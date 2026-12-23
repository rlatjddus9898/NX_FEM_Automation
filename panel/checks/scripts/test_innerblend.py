"""Real OCC solids, shipped Python planner and Heal calls, no Siemens NX runtime."""
import unittest
from unittest.mock import patch
import cadquery as cq
from test_policy import Kernel, runner, p, plate, rotated, drill


def window_tool(radius=6., x=80., y=50., w=60., h=40.):
    tool = cq.Workplane('XY').box(w, h, 14)
    if radius:
        tool = tool.edges('|Z').fillet(radius)
    return tool.val().translate((x,y,5))


def rounded_rim(w=60., h=40., radius=2., corner=0.):
    """Four joined cylindrical R faces on the top edge of the aperture."""
    solid = plate().cut(window_tool(corner, w=w, h=h)).Solids()[0]
    rim = [e for e in solid.Edges() if abs(e.Center().z-10) < 1e-6 and
           abs(e.Center().x-80) <= w/2+.01 and abs(e.Center().y-50) <= h/2+.01]
    assert len(rim) == (8 if corner else 4)
    return solid.fillet(radius, rim)


def circular_lip(throat=18., radius=2.):
    """Return a through bore before and after rounding the upper circular rim."""
    sharp = plate().cut(cq.Solid.makeCylinder(throat,14.,(80,50,-2))).Solids()[0]
    top = [e for e in sharp.Edges() if e.geomType()=='CIRCLE' and abs(e.Center().z-10)<1e-6]
    assert len(top) == 1
    return sharp, sharp.fillet(radius,top)


class NamedLipKernel(Kernel):
    """Use real OCC toroidal geometry, and simulate NX recognizing its fillet."""
    def refresh(self,shape):
        super().refresh(shape)
        for f in self.faces.values():
            if f.data[0]==19:
                f.GetBlendData = lambda radius=f.data[5]: (radius,True)


class InnerBlend(unittest.TestCase):
    def check_open(self, original, expected, groups=4, **options):
        k = Kernel(original)
        r = runner(k, **options)
        status, msg = r.process(False)
        self.assertEqual(status, 'ok', (msg, r.report.events))
        self.assertEqual((r.count['HOLE'], r.count['BLEND']), (0,groups), r.report.events)
        self.assertTrue(k.shape.isValid())
        self.assertEqual(len(k.shape.Solids()), 1)
        self.assertAlmostEqual(k.shape.Volume(), expected.Volume(), places=3)
        self.assertEqual(len(k.shape.Faces()), len(expected.Faces()))
        # Verify both directions so a translated aperture of equal area fails.
        self.assertLess(k.shape.cut(expected).Volume()+expected.cut(k.shape).Volume(), .001)
        return k

    def test_rounded_vertical_corners_preserve_window(self):
        rounded = plate().cut(window_tool())
        sharp = plate().cut(window_tool(0.))
        for before, after in ((rounded,sharp),(rotated(rounded),rotated(sharp))):
            with self.subTest(origin=before.Center().toTuple()):
                self.check_open(before,after)

    def test_opening_rim_preserve_throat(self):
        before, after = rounded_rim(), plate().cut(window_tool(0.))
        for first, second in ((before,after),(rotated(before),rotated(after))):
            with self.subTest(origin=first.Center().toTuple()):
                self.check_open(first, second, groups=1)

    def test_rim_does_not_enable_late_hole_fill(self):
        # R2 makes a 24 mm wide through window 28 mm across at the mouth.
        # After R removal a later HOLE pass must not close the retained throat.
        self.check_open(rounded_rim(24.,16.), plate().cut(window_tool(0.,w=24.,h=16.)), groups=1)

    def check_corner_and_rim_chain(self, kernel, corner=6., w=60., h=40.):
        # Four vertical corner cylinders, four rim cylinders and the four
        # toroidal transitions all have to be healed together.
        rounded = rounded_rim(w=w,h=h,corner=corner)
        sharp = plate().cut(window_tool(0.,w=w,h=h))
        # An old profile that disabled blends or limited R to 5 mm must
        # never leave part of the chain (R6 or R30) on the retained window.
        for rotate, legacy in ((lambda s:s,5.),(rotated,0.)):
            with self.subTest(legacy=legacy,corner=corner):
                k = kernel(rotate(rounded))
                r = runner(k,blend_mm=legacy)
                selected = [c for c in r.start.candidates if c.eligible]
                self.assertEqual([(c.kind,len(c.tags),c.size) for c in selected],[('BLEND',12,corner)])
                self.assertEqual(sorted(k.faces[t].data[0] for t in selected[0].tags),[16]*8+[19]*4)
                self.assertEqual(r.process(False)[0],'ok',r.report.events)
                self.assertEqual((r.count['HOLE'],r.count['BLEND']),(0,1))
                self.assertEqual(k.calls,[('face',12)])
                self.assertTrue(k.shape.isValid())
                self.assertEqual(len(k.shape.Faces()),10)
                expected = rotate(sharp)
                self.assertLess(k.shape.cut(expected).Volume()+expected.cut(k.shape).Volume(),.001)

    def test_corner_and_rim_with_blend_data(self):
        self.check_corner_and_rim_chain(NamedLipKernel)

    def test_corner_and_rim_without_blend_data(self):
        self.check_corner_and_rim_chain(Kernel)

    def test_large_interior_and_exterior_corners(self):
        outer = cq.Workplane('XY').box(160,100,10).edges('|Z').fillet(31.).val().translate((80,50,5))
        both = outer.cut(window_tool(30.,w=100.,h=74.))
        sharp = plate().cut(window_tool(0.,w=100.,h=74.))
        for rotate, legacy in ((lambda s:s,25.),(rotated,0.)):
            with self.subTest(legacy=legacy):
                self.check_open(rotate(both),rotate(sharp),groups=8,blend_mm=legacy)

    def test_large_connected_blends_with_legacy_limit(self):
        self.check_corner_and_rim_chain(Kernel,corner=30.,w=100.,h=74.)

    def test_large_protected_window_and_unprotected_outer_corners(self):
        outer = cq.Workplane('XY').box(160,100,10).edges('|Z').fillet(31.).val().translate((80,50,5))
        window = window_tool(30.,w=100.,h=74.)
        both = outer.cut(window)
        preview = runner(Kernel(both),preview=True,blend_mm=0.)
        target = next(c for c in preview.start.candidates if c.kind=='HOLE')
        self.check_open(both,plate().cut(window),keep_faces=target.face_ids[0],blend_mm=1.)

    def test_independent_of_hole_scope(self):
        original = plate().cut(window_tool())
        expected = plate().cut(window_tool(0.))
        for cfg in (dict(hole_mm=0.), dict(hole_mode='Through'),
                    dict(hole_mode='AllDrills'), dict(hole_mode='Fasteners')):
            with self.subTest(config=cfg):
                self.check_open(original,expected,**cfg)

    def test_preview_counts_ignore_old_radius_limits(self):
        shape = plate().cut(window_tool())
        for limit in (0.,5.,6.):
            with self.subTest(radius=limit):
                k = Kernel(shape)
                r = runner(k, preview=True, blend_mm=limit)
                self.assertEqual(r.process(True)[0],'preview')
                self.assertEqual((r.count['HOLE'],r.count['BLEND']), (0,4))
                self.assertFalse(k.calls)
                self.check_open(shape,plate().cut(window_tool(0.)),blend_mm=limit)

    def test_mixed_protected_and_ordinary_openings(self):
        left = plate().cut(window_tool(5.,x=39.,w=42.,h=32.))
        both = left.cut(window_tool(5.,x=121.,w=42.,h=32.))
        expected = left.cut(window_tool(0.,x=121.,w=42.,h=32.))
        preview = runner(Kernel(both),preview=True)
        target = next(c for c in preview.start.candidates if c.kind=='HOLE' and c.center[0]<80)
        self.check_open(both,expected,keep_faces=target.face_ids[0])
        k = Kernel(both)
        next(f for f in k.faces.values() if f.data[0]==16 and f.f.Center().x<80).Name='THERMAL_INTERFACE'
        r = runner(k)
        r.process(False)
        self.assertEqual((r.count['HOLE'],r.count['BLEND']), (0,4), r.report.events)
        self.assertLess(k.shape.cut(expected).Volume()+expected.cut(k.shape).Volume(), .001)

    def test_oversize_circular_bore_and_notch_preserved(self):
        base = plate().cut(drill(23.,16.)).cut(cq.Solid.makeBox(30,18,14,(66,89,-2)))
        k = self.check_open(base.cut(window_tool()), base.cut(window_tool(0.)))
        self.assertEqual([f.data[4] for f in k.faces.values() if f.data[0]==16],[16.])

    def test_same_radius_slot_ends_are_not_corner_fillets(self):
        # The two R6 half-circles close a slot. Only the four R6 quarter
        # circles on the adjacent rectangular window should disappear.
        slot = cq.Workplane('XY').slot2D(60,12).extrude(14).translate((80,15,-2)).val()
        base = plate().cut(slot)
        self.check_open(base.cut(window_tool()), base.cut(window_tool(0.)))

    def test_toroidal_lip_keeps_cylinder(self):
        for radius in (18.,12.):
            sharp, rounded = circular_lip(radius)
            for kernel in (Kernel, NamedLipKernel):
                for rotate in (lambda s:s,rotated):
                    with self.subTest(radius=radius,rotate=rotate,kernel=kernel):
                        k = kernel(rotate(rounded))
                        r = runner(k,blend_mm=0. if kernel is Kernel else 1.)
                        selected = [c for c in r.start.candidates if c.eligible]
                        self.assertEqual([(c.kind,c.size) for c in selected],[('BLEND',2.)])
                        self.assertEqual([k.faces[t].data[0] for t in selected[0].tags],[19])
                        self.assertEqual(r.process(False)[0],'ok',r.report.events)
                        self.assertEqual((r.count['HOLE'],r.count['BLEND']),(0,1))
                        self.assertTrue(k.shape.isValid())
                        self.assertEqual([f.data[0] for f in k.faces.values() if f.data[0]!=22],[16])
                        expected = rotate(sharp)
                        self.assertLess(k.shape.cut(expected).Volume()+expected.cut(k.shape).Volume(), .001)

    def test_toroidal_lip_protection(self):
        sharp,rounded = circular_lip()
        for protected in (16,19):
            with self.subTest(protected=protected):
                k = NamedLipKernel(rounded)
                next(f for f in k.faces.values() if f.data[0]==protected).Name='THERMAL_INTERFACE'
                r = runner(k,blend_mm=0.)
                r.process(False)
                self.assertFalse(k.calls)
                self.assertAlmostEqual(k.shape.Volume(),rounded.Volume(),3)

    def test_toroidal_lip_small_bore_is_filled_as_group(self):
        sharp,rounded = circular_lip(6.)
        k = NamedLipKernel(rounded)
        r = runner(k)
        self.assertEqual([c.kind for c in r.start.candidates if c.eligible],['HOLE'])
        self.assertEqual(r.process(False)[0],'ok',r.report.events)
        self.assertEqual((r.count['HOLE'],r.count['BLEND']),(1,0))
        self.assertAlmostEqual(k.shape.Volume(),plate().Volume(),3)

    def test_fill_has_priority_over_blend_on_same_faces(self):
        tiny = plate().cut(window_tool(3.,w=20.,h=12.))
        k = Kernel(tiny)
        r = runner(k)
        self.assertEqual([c.kind for c in r.start.candidates if c.eligible],['HOLE'])
        self.assertEqual(r.process(False)[0],'ok')
        self.assertEqual((r.count['HOLE'],r.count['BLEND']),(1,0))
        self.assertAlmostEqual(k.shape.Volume(),plate().Volume(),3)

    def test_bolt_is_filled_before_retained_window_blends(self):
        k = Kernel(plate().cut(window_tool()).cut(drill()))
        r = runner(k)
        self.assertEqual(r.process(False)[0],'ok',r.report.events)
        self.assertEqual((r.count['HOLE'],r.count['BLEND']),(1,4),r.report.events)
        self.assertAlmostEqual(k.shape.Volume(),plate().cut(window_tool(0.)).Volume(),3)
        self.assertEqual(len(k.shape.Faces()),10)

    def test_blind_corner_blends_keep_original_floor(self):
        # Isolate Blend removal. With the step option enabled the remaining
        # 6 mm floor is a separate Replace Face candidate after the corners.
        rounded = plate().cut(window_tool().translate((0,0,6)))
        sharp = plate().cut(window_tool(0.).translate((0,0,6)))
        for mode in ('Closed','Through'):
            self.check_open(rounded,sharp,hole_mode=mode,blend_mm=0.,step_mm=0.)

    def test_no_legacy_limit_on_native_retry(self):
        import math
        before = rounded_rim(corner=30.,w=100.,h=74.)
        k = Kernel(before)
        actual = p._stock_delete
        radii = []
        def retry(part,snap,targets,special,limit,factor):
            if not special:
                raise RuntimeError('force native Blend retry')
            radii.append(limit)
            return actual(part,snap,targets,special,limit,factor)
        with patch.object(p,'_stock_delete',retry):
            r = runner(k,blend_mm=0.,hole_mm=0.,step_mm=0.,engraving_mm=0.)
            self.assertEqual(r.process(False)[0],'ok',r.report.events)
            self.assertEqual(r.count['BLEND'],1)
        self.assertEqual(k.calls,[('blend',12)])
        self.assertEqual(len(radii),1)
        self.assertTrue(math.isfinite(radii[0]) and radii[0]>=30.)

    def test_bad_heal_that_seals_window_is_undone(self):
        original = plate().cut(window_tool())
        k = Kernel(original)
        def seal(*args):
            k.refresh(plate())
            return ''
        with patch.object(p,'delete_faces',seal):
            r = runner(k)
            r.process(False)
        self.assertGreater(k.undo,0)
        self.assertEqual((r.count['HOLE'],r.count['BLEND']),(0,0))
        self.assertAlmostEqual(k.shape.Volume(),original.Volume(),3)


if __name__ == '__main__':
    unittest.main(verbosity=2)
