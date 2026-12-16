"""Longeron 2.9 step policy. Real controller and candidate search, simulated NX calls."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from test_level import Step, j, role, module

policy = module('StepPolicy')


class Policies(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)/'테스트.csv'
        self.planes = Path(str(self.path)+'.levels')

    def make(self, height=4, delta=None, gap=0, split=True):
        item = Step(self.path, height=height, delta=height*100 if delta is None else delta)
        # Face normals on opposing sides point in opposite directions.
        item.rows = [f._replace(sign=-1) if f.tag in (5, 6) else f for f in item.rows]
        if split:
            pairs = []
            for f in item.rows[2:]:
                b = f.bounds
                mid = .5*(b[2]+b[5])
                pairs.extend([f._replace(bounds=b[:5]+(mid,), edges=[f.edges[1],f.tag+100]+f.edges[2:]),
                              f._replace(tag=f.tag+10, bounds=b[:2]+(mid+gap,)+b[3:],
                                         edges=[f.edges[0],f.tag+100]+[1000+t for t in f.edges[2:]])])
            item.rows = item.rows[:2]+pairs
        return item

    def run_policy(self, item, limit=10, mode='relaxed', preview=False, curved=False):
        request = dict(step_policy=mode, curved_outer=curved, step_mm=limit, step_unlimited=limit==1.e300)
        originals = (j.step_candidates, j.Report, j.check_edit)
        with policy.installed(j, request):
            ret = item.execute(limit, preview)
        self.assertEqual(originals, (j.step_candidates, j.Report, j.check_edit))
        return ret

    def test_old_detector_does_not_span_two_bands(self):
        self.assertEqual(self.run_policy(self.make(), 5, 'strict'), 'unchanged')

    def test_closed_pocket_and_original_plane_capture(self):
        part = self.make(height=8)
        self.assertEqual(self.run_policy(part), 'ok')
        self.assertEqual(part.calls, [('face', (2, 3, 4, 5, 6, 13, 14, 15, 16))])
        self.assertEqual(part.volume, 1800)
        self.assertEqual(len(self.planes.read_text().splitlines()), 9)

    def test_single_riser_still_works(self):
        self.assertEqual(self.run_policy(self.make(split=False)), 'ok')

    def test_gap_and_tolerance(self):
        self.assertEqual(self.run_policy(self.make(gap=.08)), 'unchanged')
        self.assertEqual(self.run_policy(self.make(gap=.005)), 'ok')

    def test_explicit_height_cap_not_relaxed(self):
        for mode in ('relaxed', 'unlimited'):
            self.assertEqual(self.run_policy(self.make(), 3.999, mode), 'unchanged')
        self.assertFalse(self.planes.exists())

    def test_no_limit_does_not_remove_protected_faces(self):
        for t in (1, 2, 4, 15):
            part = self.make()
            part.roles[t] = role('THERMAL_CONTACT')
            self.assertEqual(self.run_policy(part, 1.e300, 'unlimited'), 'unchanged')
            self.assertFalse(part.calls or self.planes.exists())

    def test_disabled_and_preview(self):
        item = self.make()
        self.assertEqual(self.run_policy(item, 0), 'unchanged')
        self.assertEqual(self.run_policy(item, preview=True), 'preview')
        self.assertEqual(item.runner.count['LEVEL'], 1)
        self.assertFalse(item.calls or self.planes.exists())

    def test_reject_incomplete_wall_and_wrong_normal(self):
        for op in ('other_body', 'missing', 'normal'):
            item = self.make()
            if op == 'missing':
                item.rows.pop()
            elif op == 'other_body':
                item.rows[-1] = item.rows[-1]._replace(body=2)
            else:
                item.rows[0] = item.rows[0]._replace(sign=-1)
            self.assertEqual(self.run_policy(item), 'unchanged', op)

    def test_raised_island_preserved(self):
        self.assertEqual(self.run_policy(self.make(height=-3, split=False)), 'unchanged')

    def test_volume_mismatch_rolls_back(self):
        part = self.make(delta=200)
        self.assertEqual(self.run_policy(part), 'partial')
        self.assertEqual((part.undo, part.volume), (1, 1000))
        self.assertFalse(self.planes.exists())

    def test_invalid_mode_and_scope_restoration(self):
        old = (j.step_candidates, j.Report, j.check_edit)
        for req in (dict(step_policy='other'), dict(step_policy='strict', curved_outer=True),
                    dict(step_policy='relaxed',step_unlimited=True)):
            with self.assertRaises(ValueError), policy.installed(j, req):
                self.fail('bad configuration')
        with self.assertRaises(j.StopRequested), policy.installed(j, dict(step_mm=4,step_policy='relaxed')):
            raise j.StopRequested('cancel')
        self.assertEqual(old, (j.step_candidates, j.Report, j.check_edit))


if __name__ == '__main__':
    unittest.main(verbosity=2)
