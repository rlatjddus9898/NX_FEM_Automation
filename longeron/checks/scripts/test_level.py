"""Native LEVEL routing with real 3.7 recognition/verification and simulated NX I/O."""
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
from unittest.mock import patch
import unittest
from test_blend_recovery import Simulator, api, j, module, recovery, role

Runner = module('Selection').rail_runner(j, recovery)


class Step(Simulator):
    def __init__(self, path, height=4, locked=False, delta=400):
        # A 10 x 10 recessed patch bounded by four perpendicular walls.
        def plane(tag, pt, axis, bounds, edges):
            return j.Surface(tag, 1, j.PLANE, pt, axis, bounds, 0, 1, None, edges, None)
        z = (0, 0, 1)
        top = 8
        floor = top-height
        rows = [plane(1, (0, 0, top), z, (0, 0, top, 50, 50, top), [1,2,3,4]),
                plane(2, (10, 10, floor), z, (10, 10, floor, 20, 20, floor), [11,12,13,14])]
        for i in range(4):
            a = (10, 10, min(top, floor)) if i < 2 else (20, 20, min(top, floor))
            b = (10, 10, max(top, floor)) if i < 2 else (20, 20, max(top, floor))
            bounds = (a[0],10,a[2],b[0],20,b[2]) if i%2==0 else (10,a[1],a[2],20,b[1],b[2])
            rows.append(plane(i+3, a, (1,0,0) if i%2==0 else (0,1,0), bounds,
                              [1+i, 11+i, 21+i, 21+(i+1)%4]))
        def commit(kind, tags):
            self.volume += delta
            return tags
        super().__init__(rows, commit, roles={2: role('KEEP' if locked else 'LIGHT_WEIGHTING')})
        self.report.path = str(path)

    def snapshot(self, part, model, factor, d, r, *args, **kwargs):
        snap = super().snapshot(part, model, factor, d, r, *args, **kwargs)
        snap.candidates = j.plan(snap.rows, d, r, step_mm=kwargs['step_mm'],
                                 area=lambda f: 2400 if f.tag-self.shift == 1 else 100)
        snap.by_key = defaultdict(list)
        for item in snap.candidates:
            snap.by_key[item.key].append(item)
        return snap

    def execute(self, limit=5, preview=False):
        with patch.object(j, 'NXOpen', api, create=True), patch.object(j, 'Snapshot', self.snapshot):
            self.runner = Runner(self, self.part, self.model, dict(hole_mm=0, blend_mm=0,
                                 step_mm=limit, preview=preview), self.report)
            return self.runner.process(preview)[0]


class Levels(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.report = Path(tmp.name)/'단차.csv'
        self.levels = Path(str(self.report)+'.levels')

    def test_default_fill_and_planes(self):
        s = Step(self.report)
        self.assertEqual(s.execute(), 'ok')
        self.assertEqual(s.calls, [('face', (2, 3, 4, 5, 6))])
        self.assertEqual(s.volume, 1400)
        self.assertEqual(s.runner.count['LEVEL'], 1)
        lines = self.levels.read_text().splitlines()
        self.assertEqual(len(lines), 5)
        self.assertIn('1|2|10 10 4|0 0 1', lines)

    def test_zero_is_off_in_original_journal(self):
        s = Step(self.report)
        self.assertEqual(s.execute(limit=0), 'unchanged')
        self.assertFalse(s.calls or self.levels.exists())

    def test_preview_no_write(self):
        s = Step(self.report)
        self.assertEqual(s.execute(preview=True), 'preview')
        self.assertEqual(s.runner.count['LEVEL'], 1)
        self.assertFalse(s.calls or self.levels.exists())

    def test_limited_and_protected(self):
        for opts in (dict(height=6), dict(locked=True), dict(height=-3)):
            with self.subTest(opts):
                s = Step(self.report, **opts)
                self.assertEqual(s.execute(), 'unchanged')
                self.assertFalse(s.calls or self.levels.exists())

    def test_undo_does_not_record_planes(self):
        s = Step(self.report, delta=12)
        self.assertEqual(s.execute(), 'partial')
        self.assertEqual((s.undo, s.volume), (1, 1000))
        self.assertFalse(self.levels.exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
