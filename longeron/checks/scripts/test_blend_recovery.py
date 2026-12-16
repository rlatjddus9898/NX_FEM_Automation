"""Exercise the pinned planner, runner, Delete Face adapter and Undo with fake NX calls."""
import ast
import importlib.util
import math
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[2] / 'source'


def module(name):
    spec = importlib.util.spec_from_file_location(name, SOURCE/(name + '.py'))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


j = module('NX_Assy_37')
recovery = module('BlendRecovery')
Runner = recovery.install(j)
api = Obj(NXObject=Obj(AttributeType=Obj(String='S')), Session=Obj(MarkVisibility=Obj(Invisible=0)),
          BasePart=Obj(Units=Obj(Millimeters=1, Inches=2)), Features=Obj(Feature=Obj(Null=None),
          DeleteFaceBuilder=Obj(SelectTypes=Obj(Face='face', Blend='blend'))))


def surface(tag, edges, r=2., kind=43, body=1, cyl=0., axis=(0., 0., 1.)):
    return j.Surface(tag, body, kind, (0., 0., 0.), axis, (tag, 0, 0, tag+1, 1, 1), cyl, 1,
                     .6 if kind == j.CYL else None, edges, r)


def chain():
    return [surface(1, [11]), surface(2, [12]), surface(3, [11, 12], None),
            surface(4, [], None, j.PLANE)]


def role(value='', body='', name=''):
    def obj(s):
        return Obj(HasUserAttribute=lambda k, t, n: k == 'LONGERON_ROLE' and bool(s),
                   GetStringUserAttribute=lambda k, n: s)
    ref = obj(value)
    ref.GetBody = lambda: obj(body)
    ref.Name = name
    return ref


class Simulator:
    """The NX double deliberately changes tags on each rollback."""
    def __init__(self, rows, success, radius=2., roles=None):
        self.rows, self.radius, self.success, self.roles = rows, radius, success, roles or {}
        self.calls, self.records = [], []
        self.shift = self.undo = self.marks = self.destroyed = 0
        self.volume = 1000.
        self.model = Obj(AskFaceUvMinmax=lambda t: (0, 1, 0, 1),
                         AskFaceProps=lambda t, uv: [None]*6 + [(self.radius, 20.)])
        self.report = Obj(row=lambda *args: self.records.append(args), item={'changes': []})
        self.part = Obj(PartUnits=1, Features=Obj(CreateDeleteFaceBuilder=self.builder),
                        ScRuleFactory=Obj(CreateRuleFaceDumb=lambda refs: refs))

    def SetUndoMark(self, *args):
        self.marks += 1
        return self.rows[:], self.volume

    def UndoToMark(self, mark, _):
        self.rows, self.volume = mark
        self.shift += 100
        self.undo += 1

    def DeleteUndoMark(self, *args):
        self.marks -= 1

    def builder(self, feature):
        b = Obj(MaxBlendRadius=Obj(), Heal=False)
        b.BlendCollector = b.FaceCollector = Obj(ReplaceRules=lambda rules, _: setattr(b, 'refs', rules[0]))

        def commit():
            assert b.Heal and all(ref.Tag > self.shift for ref in b.refs)
            tags = tuple(sorted(ref.Tag-self.shift for ref in b.refs))
            self.calls.append((b.Type, tags))
            removed = self.success(b.Type, tags)
            if not removed:
                raise RuntimeError('Heal rejected chain')
            self.rows = [f for f in self.rows if f.tag not in removed]
            return Obj(GetFeatureErrorMessages=lambda: [], GetFeatureWarningMessages=lambda: [])
        b.CommitFeature = commit
        b.Destroy = lambda: setattr(self, 'destroyed', self.destroyed+1)
        return b

    def snapshot(self, part, model, factor, d, r, *args, **kwargs):
        rows = [f._replace(tag=f.tag+self.shift) for f in self.rows]
        refs = {}
        for f in rows:
            ref = self.roles.get(f.tag-self.shift, role())
            ref.Tag = f.tag
            refs[f.tag] = ref
        candidates = j.plan(rows, d, r)
        keys = defaultdict(list)
        for c in candidates:
            keys[c.key].append(c)
        return Obj(rows=rows, refs=refs, bodies={f.body for f in rows}, sheet_count=0,
                   no_angle=0, no_label=0, candidates=candidates, by_key=keys, volume=self.volume,
                   brief=lambda: 'fixture')

    def run(self, preview=False, limit=3., runner=Runner):
        with patch.object(j, 'NXOpen', api, create=True), patch.object(j, 'Snapshot', self.snapshot):
            self.runner = runner(self, self.part, self.model, dict(hole_mm=0, blend_mm=limit,
                                 preview=preview), self.report)
            result = self.runner.process(preview)
        assert self.marks == 0 and self.destroyed == len(self.calls)
        return result[0]


def only_joint(kind, tags):
    return tags if tags == (1, 2, 3) else ()


class RecoveryTest(unittest.TestCase):
    def test_scoped_install(self):
        ast.parse((SOURCE/'BlendRecovery.py').read_text(encoding='utf-8'), feature_version=(3, 8))
        self.assertIs(Runner.__base__, j.Runner)
        selected = module('Selection').rail_runner(j, recovery)
        self.assertEqual(Simulator(chain(), only_joint).run(runner=selected), 'ok')

    def test_bridge_two_blends_after_undo(self):
        sim = Simulator(chain(), only_joint)
        self.assertEqual(sim.run(), 'ok')
        self.assertEqual(sim.calls, [('face', (1, 2)), ('face', (1,)), ('blend', (1,)),
                                     ('face', (1, 2, 3))])
        self.assertEqual((sim.undo, sim.runner.count['BLEND'], sim.runner.count['fail']), (3, 1, 0))

    def test_blend_collector_on_expanded_set(self):
        sim = Simulator(chain(), lambda k, t: only_joint(k, t) if k == 'blend' else ())
        self.assertEqual(sim.run(), 'ok')
        self.assertEqual(sim.calls[-1], ('blend', (1, 2, 3)))

    def test_unremoved_corner_rolls_back(self):
        sim = Simulator(chain(), lambda k, t: (1, 2) if len(t) == 3 else ())
        self.assertEqual(sim.run(), 'partial')
        self.assertEqual(sim.rows, chain())
        self.assertEqual(sim.undo, len(sim.calls))

    def test_mixed_radius_or_missing_measurement(self):
        for r in (2.3, 4., 0., float('nan')):
            sim = Simulator(chain(), only_joint, r)
            self.assertEqual(sim.run(), 'partial')
            self.assertFalse(any(3 in t for k, t in sim.calls))

    def test_never_bridge_a_bore_or_a_plane(self):
        for kind in (j.CYL, j.PLANE, j.CONE):
            rows = chain()
            rows[2] = rows[2]._replace(kind=kind, span=math.tau, sign=-1, radius=2.)
            sim = Simulator(rows, only_joint)
            self.assertEqual(sim.run(), 'partial')
            self.assertFalse(any(3 in t for k, t in sim.calls))

    def test_tangent_cylinder_continuation(self):
        rows = [surface(1, [11, 12, 13], 2., j.CYL, cyl=2),
                surface(2, [11, 14], None, j.CYL, cyl=2),
                surface(3, [12, 14], None, j.PLANE, axis=(1, 0, 0))._replace(point=(2., 0., 0.)),
                surface(4, [13], None, j.PLANE, axis=(0, 1, 0))._replace(point=(0., 2., 0.))]
        sim = Simulator(rows, lambda k, t: t if t == (1, 2) else ())
        self.assertEqual(sim.run(), 'ok')
        self.assertEqual(sim.calls[-1], ('face', (1, 2)))
        self.assertEqual([f.tag for f in sim.rows], [3, 4])

    def test_separate_body_and_oversize(self):
        for change in (dict(body=2), dict(blend_radius=4.)):
            rows = chain()
            rows[1] = rows[1]._replace(**change)
            sim = Simulator(rows, only_joint)
            self.assertEqual(sim.run(), 'partial')
            self.assertFalse(any(3 in t for k, t in sim.calls))

    def test_role_rules(self):
        with patch.object(j, 'NXOpen', api, create=True):
            for ref in (role('POCKET'), role('LIGHT_WEIGHTING'), role('ASM_STEP'), role()):
                self.assertFalse(recovery.locked(j, ref))
            for ref in (role('KEEP'), role('UNKNOWN'), role(body='KEEP'), role(name='열전달'),
                        role('POCKET THERMAL_CONTACT'), role(name='BOLT'), Obj()):
                self.assertTrue(recovery.locked(j, ref))

    def test_protected_seed_and_corner(self):
        for index in (1, 3):
            sim = Simulator(chain(), only_joint, roles={index: role(body='KEEP')})
            self.assertEqual(sim.run(), 'partial')
            self.assertFalse(any(index in t for k, t in sim.calls))

    def test_long_chain_local_pairs_then_rescan(self):
        rows = chain()
        rows[2] = rows[2]._replace(blend_radius=2.)
        sim = Simulator(rows, lambda k, t: t if len(t) < 3 else ())
        self.assertEqual(sim.run(), 'ok')
        self.assertEqual([f.tag for f in sim.rows], [4])
        # The centre of pair 1+3 coincides with tag 2. The journal's
        # key-collision guard rejects it, then pair 2+3 succeeds.
        self.assertEqual(sim.calls[-2:], [('face', (2, 3)), ('face', (1,))])

    def test_chain_longer_than_standard_retries(self):
        rows = [surface(i, [i, i+1]) for i in range(1, 12)]
        rows.append(surface(12, [], None, j.PLANE))
        sim = Simulator(rows, lambda k, t: t if len(t) < 3 else ())
        self.assertEqual(sim.run(), 'ok')
        self.assertEqual([f.tag for f in sim.rows], [12])
        self.assertEqual(sim.runner.count['BLEND'], 6)

    def test_unknown_binding_role_fallback(self):
        obj = Obj(GetUserAttributes=lambda: [])
        ref = Obj(Name='', GetBody=lambda: obj,
                  GetUserAttributes=lambda: [Obj(Title='LONGERON_ROLE', StringValue='ASM_STEP')])
        self.assertFalse(recovery.locked(j, ref))
        obj.GetUserAttributes = lambda: [Obj(Title='LONGERON_ROLE', StringValue='BOLT')]
        self.assertTrue(recovery.locked(j, ref))

    def test_no_edit_on_preview_or_limit_zero(self):
        for preview, limit in ((True, 3.), (False, 0.)):
            sim = Simulator(chain(), only_joint)
            sim.run(preview, limit)
            self.assertEqual(sim.calls, [])

    def test_volume_change_after_undo_is_not_partial(self):
        sim = Simulator(chain(), lambda k, t: ())
        undo = sim.UndoToMark

        def corrupt(*args):
            undo(*args)
            sim.volume += 5
        sim.UndoToMark = corrupt
        self.assertEqual(sim.run(), 'error')

    def test_cancel_undo_and_propagate(self):
        def stop(k, t):
            if len(t) == 3:
                raise j.StopRequested('stop')
            return ()
        sim = Simulator(chain(), stop)
        with self.assertRaises(j.StopRequested):
            sim.run()
        self.assertEqual(sim.marks, 0)
        self.assertEqual(sim.undo, len(sim.calls))


if __name__ == '__main__':
    unittest.main(verbosity=2)
