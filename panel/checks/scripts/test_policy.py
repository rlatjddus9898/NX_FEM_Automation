"""Panel-specific planner and transaction regression tests, using Open CASCADE.

Run: python3 -B checks/scripts/test_policy.py (Python 3 + cadquery)
The stock-only checks in test_idealize.py remain independent of this overlay.
"""
from pathlib import Path
from types import ModuleType
import math
import sys
import os
import tempfile
import unittest
import cadquery as cq

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_idealize import Kernel, Report, active, demo, drill, plate, p as original

SRC = Path(__file__).resolve().parents[2] / 'source'
p = ModuleType('panel_check')
text = (SRC/'NX_Assy_37.py').read_text(encoding='utf-8-sig')
text = text.replace("if c.kind=='HOLE' and self.d and c.size<=self.d+1.e-7:",
                    "if c.kind=='HOLE' and self.d and c.size<=self.d+1.e-7 and not getattr(c,'preserved',False):")
text = text.replace("if self.d>0:\n                self.final_holes()",
                    "if self.d>0 or self.step_mm:\n                self.final_holes()")
for file in ('CommonPolicy.py','PanelPolicy.py'):
    text = text.replace("if __name__ == '__main__':",
                        (SRC/file).read_text(encoding='utf-8-sig')+"\nif __name__ == '__main__':")
if os.environ.get('PANEL_INSTALLED_JOURNAL'):
    text = Path(os.environ['PANEL_INSTALLED_JOURNAL']).read_text(encoding='utf-8-sig')
exec(compile(text,'CombinedPanel.py','exec'),p.__dict__)
p.NXOpen = original.NXOpen


def runner(k, **kwargs):
    job=dict(input='panel.prt',hole_mm=25.,blend_mm=25.,step_mm=10.,engraving_mm=.6,preview=False)
    job.update(kwargs)
    r=Report()
    r.item=p.review_item(job['input'])
    return p.Runner(k,k,k,job,r)


def rotated(shape):
    return shape.rotate((0,0,0),(4,3,1),36).translate((-85.,11.,63.))


def window(width=10, depth=14):
    return cq.Solid.makeBox(width,width,depth,(50,40,11-depth))


def steps(rises=(2,2)):
    pieces=plate()
    z=10.
    for j,h in enumerate(rises):
        x=50+j*50
        pieces=pieces.fuse(cq.Solid.makeBox(160-x,100,h,(x,0,z)))
        z+=h
    return pieces.clean()


class Policy(unittest.TestCase):
    def test_job_default_and_fields(self):
        with tempfile.TemporaryDirectory() as temp:
            src=Path(temp)/'부품.prt'
            src.touch()
            j=p.load_job({'input':str(src),'keep_faces':'THERM_A','remove_faces':'bolt_b'})
            self.assertEqual((j['step_mm'], j['keep_faces'], j['remove_faces']), (10.,'THERM_A','bolt_b'))
            self.assertEqual(j['hole_mode'], 'Closed')
            for mode in ('Closed', 'Through', 'AllDrills', 'Fasteners'):
                self.assertEqual(p.load_job({'input':str(src),'hole_mode':mode})['hole_mode'],mode)
            with self.assertRaisesRegex(ValueError,'홀 메우기 범위'):
                p.load_job({'input':str(src),'hole_mode':'typo'})

    def test_rectangular_both_orientations(self):
        for rotate in (lambda s:s,rotated):
            k=Kernel(rotate(plate().cut(window())))
            r=runner(k,hole_mode='Through')
            holes=[c for c in r.start.candidates if c.kind=='HOLE']
            self.assertEqual(len(holes),1)
            self.assertIn('사각형',holes[0].method)
            self.assertTrue(holes[0].through)
            self.assertFalse(active(r))
            r.process(False)
            self.assertFalse(k.calls)

    def test_rotated_aligned_square_is_preserved_or_removed_by_id(self):
        for rot in (lambda s:s,rotated):
            shape=rot(plate().cut(window()))
            k=Kernel(shape)
            preview=runner(k,preview=True)
            c=next(c for c in preview.start.candidates if c.kind=='HOLE')
            preview.process(True)
            self.assertFalse(k.calls)
            fid=c.face_ids[0]
            self.assertIn(fid, c.method)
            self.assertRegex(fid,'^F[A-F0-9]{20}$')
            k=Kernel(shape)
            r=runner(k,remove_faces=fid)
            self.assertEqual(len(active(r)),1)
            r.process(False)
            self.assertEqual(r.count['HOLE'],1,r.report.events)
            self.assertAlmostEqual(k.shape.Volume(),plate().Volume(),3)

    def test_manual_selection_in_other_assembly_part_does_not_match(self):
        shape=plate().cut(window())
        fid=runner(Kernel(shape)).start.candidates[0].face_ids[0]
        other=runner(Kernel(shape),hole_mode='Through',input='different.prt',remove_faces=fid)
        self.assertFalse(active(other))

    def test_mask_lost_within_same_source_fails_closed(self):
        fid=runner(Kernel(plate().cut(window()))).start.candidates[0].face_ids[0]
        with self.assertRaisesRegex(RuntimeError,'ID 불일치'):
            runner(Kernel(plate()),keep_faces=fid)

    def test_round_named_and_unnamed(self):
        for rot in (lambda s:s,rotated):
            shape=rot(plate().cut(drill()))
            k=Kernel(shape)
            self.assertFalse(active(runner(k,hole_mode='Fasteners')))
            self.assertEqual(len(active(runner(k))),1)
            face=next(f for f in k.faces.values() if f.data[0]==16)
            face.Name='BOLT_M8'
            self.assertFalse(active(runner(k,keep_faces='BOLT_M8')))
            r=runner(k,hole_mode='Fasteners')
            self.assertEqual(len(active(r)),1)
            r.process(False)
            self.assertEqual(r.count['HOLE'],1,r.report.events)
            self.assertAlmostEqual(k.shape.Volume(),plate().Volume(),3)

    def test_stock_drill_regression(self):
        plain = plate().cut(drill())
        cases = [
            (plain,1), (plain.cut(cq.Solid.makeCylinder(4,14,(93,63,-1))),2),
            (plain.cut(cq.Solid.makeCylinder(7,5,(30,40,7))),1),
            (plain.cut(cq.Solid.makeCone(4,7,3,(30,40,7))),1),
            (plate().cut(cq.Solid.makeCylinder(3,19,(20,35,-2),(1,0,2))),1),
            (plate().cut(drill(x=4.2)),1), (plate().cut(drill(r=12.5)),1)]
        for shape, n in cases:
            for rot in (lambda s:s,rotated):
                with self.subTest(n=n, shape=shape, rot=rot):
                    k=Kernel(rot(shape))
                    preview=runner(k,preview=True)
                    preview.process(True)
                    self.assertEqual(preview.count['HOLE'],n)
                    self.assertFalse(k.calls)
                    r=runner(k)
                    self.assertEqual({c.key for c in active(preview)},{c.key for c in active(r)})
                    status,_=r.process(False)
                    self.assertEqual(status,'ok',r.report.events)
                    self.assertEqual(r.count['HOLE'],n)
                    self.assertAlmostEqual(k.shape.Volume(),plate().Volume(),3)
                    self.assertTrue(k.shape.isValid())

    def test_counterbore_retry_scoped_to_one_seat(self):
        # Force both normal Heal operations to fail, then let the two-pass
        # transaction run. A neighboring blind hole of equal diameter survives.
        expected=plate().cut(drill(100,7,7))
        shape=expected.cut(drill()).cut(cq.Solid.makeCylinder(7,5,(30,40,7)))
        k=Kernel(shape)
        # Isolate the bore retry from the later all-plane pass, which may
        # independently level the surviving blind floor.
        r=runner(k,hole_mode='Through',step_mm=0.)
        actual=p.delete_faces
        def no_combined_heal(part,snap,targets,*args):
            if len(targets[0].tags)==3:
                raise RuntimeError('combined heal unavailable')
            return actual(part,snap,targets,*args)
        try:
            p.delete_faces=no_combined_heal
            r.process(False)
        finally:
            p.delete_faces=actual
        self.assertGreaterEqual(k.undo,2)
        self.assertIsNone(r.panel.seat)
        self.assertEqual(r.count['HOLE'],1,r.report.events)
        self.assertAlmostEqual(k.shape.Volume(),expected.Volume(),3)
        self.assertFalse(active(r))

    def test_bore_size_and_disabled(self):
        for mode in ('Closed','Through','AllDrills','Fasteners'):
            for shape,limit in [(plate().cut(drill(r=12.51)),25), (plate().cut(drill()),0),
                     (plate().cut(drill()).cut(cq.Solid.makeCylinder(13,5,(30,40,7))),25)]:
                k=Kernel(shape)
                for f in k.faces.values():
                    if f.data[0]==16: f.Name='BOLT'
                r=runner(k,hole_mode=mode,hole_mm=limit,step_mm=0.)
                self.assertFalse(active(r))
                r.process(False)
                self.assertFalse(k.calls)

    def test_all_drills_opt_in(self):
        for shape in [plate().cut(drill(z=5)),
                      plate().cut(drill(z=5)).cut(cq.Solid.makeCone(0,4,2,(30,40,3))),
                      plate().cut(drill(z=4)).cut(cq.Solid.makeCylinder(7,5,(30,40,7))),
                      plate().cut(cq.Solid.makeCylinder(3,180,(-1,40,5),(1,0,0)))]:
            for rot in (lambda s:s,rotated):
                k=Kernel(rot(shape))
                self.assertFalse(active(runner(k,hole_mode='Through',step_mm=0.)))
                r=runner(k,hole_mode='AllDrills',step_mm=0.)
                target=active(r)[0].face_ids[0]
                self.assertFalse(active(runner(k,hole_mode='AllDrills',keep_faces=target,step_mm=0.)))
                r.process(False)
                self.assertEqual(r.count['HOLE'],1,r.report.events)
                self.assertAlmostEqual(k.shape.Volume(),plate().Volume(),3)
        for tool in (window(),window(depth=4),drill(x=0)):
            k=Kernel(plate().cut(tool))
            r=runner(k,hole_mode='AllDrills',step_mm=0.)
            r.process(False)
            self.assertFalse(k.calls)

    def test_protected_port_among_unmarked_holes(self):
        fixed=plate().cut(drill(x=30))
        k=Kernel(fixed.cut(drill(x=90)))
        for f in k.faces.values():
            if f.data[0]==16 and f.data[1][0]<50: f.Name='THERMAL_PORT'
        r=runner(k)
        r.process(False)
        self.assertEqual(r.count['HOLE'],1)
        self.assertAlmostEqual(k.shape.Volume(),fixed.Volume(),3)
        self.assertAlmostEqual(next(f for f in k.faces.values() if f.data[0]==16).data[1][0],30,4)

    def test_plate_normal_through_pattern(self):
        k=Kernel(rotated(demo()))
        r=runner(k)
        self.assertEqual(len([c for c in active(r) if c.kind == 'HOLE']),12,[(c.method,c.reason) for c in r.start.candidates])
        status,msg=r.process(False)
        self.assertEqual(status,'ok',r.report.events)
        self.assertEqual(r.count['HOLE'],12)
        self.assertTrue(k.shape.isValid())

    def test_explicit_protection_wins(self):
        for name in ('MOUNT','THERMAL','KEEP','CONTACT_21','장비 장착부'):
            k=Kernel(plate().cut(drill()))
            face=next(f for f in k.faces.values() if f.data[0]==16)
            face.Name=name
            fid=runner(k).start.candidates[0].face_ids[0]
            r=runner(k,remove_faces=fid)
            self.assertFalse(active(r))
            r.process(False)
            self.assertFalse(k.calls)

    def test_retain_one_from_pattern(self):
        s=plate()
        for x in (25,55,85,115):
            s=s.cut(drill(x))
        k=Kernel(s)
        fid=min(active(runner(k)),key=lambda c: c.center[0]).face_ids[0]
        r=runner(k,keep_faces=fid)
        r.process(False)
        self.assertEqual(r.count['HOLE'],3,r.report.events)
        self.assertEqual(len([f for f in k.faces.values() if f.data[0]==16]),1)

    def test_blind_round_or_square(self):
        for tool in (drill(z=7),window(depth=4)):
            for rot in (lambda s:s,rotated):
                k=Kernel(rot(plate().cut(tool)))
                for face in k.faces.values():
                    if face.data[0]==16: face.Name='BOLT'
                r=runner(k,hole_mode='Through',step_mm=0.)
                self.assertFalse(active(r))
                self.assertTrue(any(c.kind=='HOLE' and not c.through for c in r.start.candidates))
                r.process(False)
                self.assertFalse(k.calls)

    def test_notch_pocket_and_boss_reach_plane_scan(self):
        notch=cq.Solid.makeBox(30,15,12,(50,90,-1))
        boss=cq.Solid.makeBox(10,10,3,(120,50,10))
        k=Kernel(rotated(plate().cut(notch).cut(window(depth=4)).fuse(boss).clean()))
        r=runner(k,hole_mode='Through')
        self.assertTrue(active(r))
        self.assertTrue(all(c.kind=='LEVEL' for c in active(r)))
        self.assertTrue(any(abs(c.size-10.)<1.e-5 for c in active(r)))
        # The pocket starts at 11 - 4 = 7 mm and the boss ends at 13 mm.
        self.assertTrue(any(abs(c.size-6.)<1.e-5 for c in active(r)))
        self.assertTrue(any('Notch' in row[0] for row in r.report.events),r.report.events)

    def test_multiple_terraces_to_outer_plane(self):
        for rot in (lambda s:s,rotated):
            k=Kernel(rot(steps()))
            r=runner(k)
            self.assertEqual(len(active(r)),1,r.report.events)
            c=active(r)[0]
            self.assertEqual(c.kind,'LEVEL')
            self.assertEqual(len(c.landings),2)
            self.assertAlmostEqual(c.volume_delta,30000.,4)
            r.process(False)
            self.assertEqual(r.count['LEVEL'],1,r.report.events)
            self.assertAlmostEqual(k.shape.Volume(),160*100*14,3)
            self.assertEqual(len(k.shape.Faces()),6)

    def test_limit_applies_to_each_pair(self):
        k=Kernel(steps((3,3)))
        self.assertFalse(active(runner(k,step_mm=2.999)))
        self.assertAlmostEqual(active(runner(k,step_mm=5.))[0].size, 3.)
        self.assertAlmostEqual(active(runner(k,step_mm=6.))[0].size, 6.)
        self.assertFalse(active(runner(k,step_mm=0.)))

    def test_automatic_and_explicit_step_protection(self):
        k=Kernel(steps((5.,)))
        next(face for face in k.faces.values() if abs(face.data[1][2]-10.) < 1.e-5).Name='THERM'
        self.assertEqual([c.kind for c in active(runner(k))],['LEVEL'])
        self.assertFalse(active(runner(k,keep_faces='THERM')))

    def test_rollback_when_bad_heal(self):
        k=Kernel(steps())
        before=k.shape.Volume()
        k.force_bad=True
        r=runner(k)
        r.process(False)
        self.assertGreaterEqual(k.undo,1)
        self.assertEqual(r.count['LEVEL'],0)
        self.assertAlmostEqual(k.shape.Volume(),before,4)

    def test_fasteners_mode_equal_diameter_unrelated_port_is_not_a_bolt(self):
        s=plate()
        for x,y in [(25,20),(25,80),(125,20),(125,80),(61,35)]:
            s=s.cut(cq.Solid.makeCylinder(4,14,(x,y,-1)))
        k=Kernel(rotated(s))
        r=runner(k,hole_mode='Fasteners')
        self.assertEqual(len(active(r)),4)
        r.process(False)
        self.assertEqual(r.count['HOLE'],4)
        self.assertEqual(len([f for f in k.faces.values() if f.data[0]==16]),1)

    def test_body_consistency_failure_rolls_back(self):
        k=Kernel(steps())
        before=k.shape.Volume()
        k.AskBodyConsistency=lambda tag: (1,[333],[tag])
        r=runner(k)
        r.process(False)
        self.assertEqual(k.undo,1)
        self.assertEqual(r.count['LEVEL'],0)
        self.assertAlmostEqual(k.shape.Volume(),before,4)

    def test_nonconvex_window(self):
        cut=(cq.Workplane("XY").polyline([(10,10),(26,10),(26,16),(20,16),(20,26),(10,26)])
             .close().extrude(12).val().translate((0,0,-1)))
        solid=rotated(plate().cut(cut))
        r=runner(Kernel(solid),hole_mode='Through',step_mm=0.)
        self.assertFalse(active(r))
        self.assertTrue(any('다각형' in c.method for c in r.start.candidates))
        # With leveling enabled, both offsets on the internal L-shaped
        # boundary are eligible independently of the through-hole policy.
        all_planes=runner(Kernel(solid),hole_mode='Through')
        self.assertEqual(sorted((c.kind,round(c.size,6)) for c in active(all_planes)),
                         [('LEVEL',6.),('LEVEL',10.)])

    def test_names_on_loaded_solids_do_not_block_plane_scan(self):
        k=Kernel(steps())
        self.assertFalse(active(runner(k,input='BRACKET_122.prt')))
        k.body.Name='INSERT_12'
        self.assertEqual([c.kind for c in active(runner(k))],['LEVEL'])
        # The automatic accessory rule for bore removal is unaffected.
        k=Kernel(plate().cut(drill()))
        k.body.Name='INSERT_12'
        self.assertFalse(active(runner(k)))

    def test_named_face_manual_and_zero(self):
        k=Kernel(plate().cut(window()))
        f=next(f for f in k.faces.values() if abs(f.data[1][0]-50.)<1.e-4)
        f.Name='A01_OPEN'
        self.assertFalse(active(runner(k,remove_faces='A01_OPEN',hole_mm=0.)))
        r=runner(k,remove_faces='a01_open')
        self.assertEqual(len(active(r)),1)
        r.process(False)
        self.assertEqual(r.count['HOLE'],1)

    def test_promoted_metadata_keeps_face_after_name_loss(self):
        k=Kernel(plate().cut(drill()))
        f=next(f for f in k.faces.values() if f.data[0]==16)
        f.Name='HEAT_CONTACT'
        fid=runner(k).start.candidates[0].face_ids[0]
        report=Report()
        real=p._stock_promote
        try:
            p._stock_promote=lambda *args:None
            p._promote_local(None,None,k,k,None,k.Bodies,report)
        finally:
            p._stock_promote=real
        f.Name=''
        job=dict(input='panel.prt',hole_mm=25.,blend_mm=25.,step_mm=10.,engraving_mm=.6,
                 preview=False,remove_faces=fid)
        r=p.Runner(k,k,k,job,report)
        self.assertFalse(active(r))
        self.assertIn('보호 면',r.start.candidates[0].reason)

    def test_angular_side_drilling_is_not_face_fastener(self):
        k=Kernel(plate().cut(cq.Solid.makeCylinder(3,180,(-1,25,5),(1,0,0))))
        for f in k.faces.values():
            if f.data[0]==16:
                f.Name='BOLT'
        self.assertFalse(active(runner(k,hole_mode='Through')))

    def test_narrow_step_does_not_require_a_name(self):
        raised=plate().fuse(cq.Solid.makeBox(8,100,3,(55,0,10))).clean()
        r=runner(Kernel(rotated(raised)))
        self.assertEqual([c.kind for c in active(r)],['LEVEL'])
        self.assertEqual(len(active(r)[0].floors),2)
        k=Kernel(raised)
        next(f for f in k.faces.values() if abs(f.data[1][2]-13)<1.e-5).Name='RIB'
        self.assertEqual([c.kind for c in active(runner(k))],['LEVEL'])
        self.assertFalse(active(runner(k,keep_faces='RIB')))

    def test_tilted_parallel_faces_across_roundoff_boundary(self):
        n1,n2=(.500000049,.866025375,0.),(.500000051,.866025374,0.)
        families=list(p.oriented_plane_families([1,2,3,4],{1:n1,2:n2,3:tuple(-x for x in n1),4:(1.,0.,0.)}))
        self.assertEqual([tags for axis,tags in families],[[1,2]])

    def test_near_parallel_pairs_across_angle_boundary(self):
        # A-B and B-C fit the tolerance separately. Do not lose B-C or
        # extrapolate that A-C and opposite faces can also be paired.
        def normal(deg):
            a=math.radians(deg)
            return math.sin(a),0.,math.cos(a)
        normals={1:normal(0.),2:normal(.9),3:normal(1.8),4:normal(180.)}
        pairs={tuple(sorted((a,b))) for _,tags in p.oriented_plane_families(normals,normals)
               for a in tags for b in tags if a!=b}
        self.assertEqual(pairs,{(1,2),(2,3)})

    def test_local_step_range_rejects_intersections_and_oversize_corners(self):
        a = math.radians(.8)
        n = {1:(math.sin(a),0.,math.cos(a)),2:(0.,0.,1.)}
        for height,half_width,eligible in ((4.,60.,True),(4.,300.,False),(9.5,60.,False)):
            with self.subTest(height=height,half_width=half_width):
                points={1:(50000.,0.,60000.),2:(50000.,0.,60000.+height)}
                trim={1:[(50000.+x,0.,60000.-x*math.tan(a)) for x in (-half_width,half_width)],
                      2:[points[2]]}
                stats = {}
                groups = list(p.outer_step_groups(points,n,points,10.,{1:'A',2:'B'},stats,
                                                  vertices=trim.get))
                self.assertEqual(groups,[(2,{1:height})] if eligible else [])
                self.assertEqual(stats.get('trim_rejected',0),int(not eligible))

    def test_nonrectangular_outer_profile(self):
        for loop in [[(0,0),(170,0),(60,140)],
                     [(0,0),(170,0),(140,110),(15,110)],
                     [(0,0),(140,0),(150,85),(50,120),(-10,70)]]:
            s=cq.Workplane('XY').polyline(loop).close().extrude(10).val()
            k=Kernel(rotated(s.cut(window())))
            r=runner(k,hole_mode='Through')
            self.assertFalse(active(r))
            self.assertTrue(any('사각형 관통' in c.method for c in r.start.candidates))
            self.assertTrue(any('기준 간격 10 mm' in row[1] for row in r.report.events))


if __name__=='__main__':
    unittest.main(verbosity=2)
