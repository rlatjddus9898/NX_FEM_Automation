"""Exercise the bounded-plane journal against an in-memory NXOpen API."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock


SOURCE = Path(__file__).resolve().parents[1] / 'source' / 'NX_Module.py'


class SheetCAD(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('sheet_journal', SOURCE)
        nx = self.nx = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(nx)
        nx.NXOpen = NS(BasePart=NS(Units=NS(Millimeters=1, Inches=2)),
                       Session=NS(MarkVisibility=NS(Invisible=0)), Update=NS(Option=NS(Later=2)),
                       Features=NS(BoundedPlane=NS(Null=None), DeleteBody=NS(Null=None)),
                       Section=NS(AllowTypes=NS(OnlyCurves=3), Mode=NS(Create=4)),
                       Edge=NS(EdgeType=NS(Linear=5)), Point3d=lambda x, y, z: NS(X=x, Y=y, Z=z))
        self.original = NS(Tag=1, IsSolidBody=True, IsSheetBody=False)
        self.occurrence = NS(Tag=2, IsOccurrence=True, IsSolidBody=True)
        self.master = NS(Tag=3, OwningPart=NS(Tag=8), IsSolidBody=True)
        self.initial = [self.original, self.occurrence, self.master]
        self.lines, self.builders, self.built = [], [], []
        self.part = NS(Tag=7, FullPath='demo_i.prt', Bodies=list(self.initial), PartUnits=2,
                       Curves=NS(CreateLine=self.new_line),
                       Features=NS(CreateBoundedPlaneBuilder=self.bounded, CreateDeleteBodyBuilder=self.delete),
                       ScRuleFactory=NS(CreateRuleCurveDumb=list, CreateRuleBodyDumb=list),
                       ScCollectors=NS(CreateCollector=lambda: NS(ReplaceRules=self.replace_rules)))
        self.session = NS(Parts=NS(Work=self.part), UpdateManager=NS(DoUpdate=Mock(return_value=0)),
                          SetUndoMark=Mock(return_value=55), DeleteUndoMark=Mock(),
                          UndoToMark=Mock(side_effect=self.undo))
        self.model = NS(AskFaceData=lambda tag: (nx.PLANE,))
        self.report = nx.ModuleLog('', '')
        axes = ((.8, .6, 0.), (-.6, .8, 0.), (0., 0., 1.))
        self.grid = nx.Grid(axes, [])
        self.grid.blocks = [('BOX', (10., 20., 1.), (30., 45., 11.)),
                            ('FOOT', (5., 23., 1.), (10., 33., 4.))]
        self.grid.up, self.grid.sign = 2, 1
        self.grid.wall, self.grid.floor = 1.2, 2.1
        self.omit_delete = False
        self.defect = None

    def undo(self, mark, name):
        self.part.Bodies[:] = self.initial
        self.lines.clear()

    def new_line(self, a, b):
        line = NS(a=a, b=b, Blank=Mock())
        self.lines.append(line)
        return line

    def bounded(self, unused):
        self.assertIsNone(unused)
        section = NS(SetAllowedEntityTypes=Mock())

        def add(rules, seed, start, end, pick, mode, chain):
            self.assertEqual((start, end, mode, chain), (None, None, 4, False))
            section.SetAllowedEntityTypes.assert_called_once_with(3)
            section.lines, = rules
            self.assertIs(seed, section.lines[0])
            self.assertEqual(len(section.lines), 4)
            for i, line in enumerate(section.lines):
                self.assertEqual(line.b, section.lines[(i+1) % 4].a)

        def commit():
            # Construct the sheet from the actual curve endpoints. Return reversed,
            # unordered edges as the NX kernel can do after an update.
            edges = [NS(SolidEdgeType=5, GetVertices=lambda x=x: (x.b, x.a))
                     for x in section.lines[::-1]]
            tag = len(self.built)+10
            face = NS(Tag=100+tag)
            body = NS(Tag=tag, IsSheetBody=True, IsSolidBody=False, IsBlanked=True,
                      OwningPart=self.part, attrs={}, GetFaces=lambda: [face], GetEdges=lambda: edges)
            body.SetName = lambda name: setattr(body, 'Name', name)
            body.Unblank = lambda: setattr(body, 'IsBlanked', False)
            body.SetUserAttribute = lambda key, i, value, mode: body.attrs.__setitem__((key, i), value)
            body.GetStringUserAttribute = lambda key, i: body.attrs[(key, i)]
            if self.defect:
                self.defect(body, edges)
            self.built.append(body)
            self.part.Bodies.insert(0, body)
            return NS(GetBodies=lambda: [body])

        section.AddToSection = add
        b = NS(BoundingCurves=section, CommitFeature=commit, Destroy=Mock())
        self.builders.append(b)
        return b

    def replace_rules(self, rules, append):
        self.assertEqual(rules, [[self.original]])
        self.assertFalse(append)

    def delete(self, unused):
        def commit():
            if not self.omit_delete:
                self.part.Bodies.remove(self.original)
            return NS()
        b = NS(BodyToDelete=None, CommitFeature=commit, Destroy=Mock())
        self.builders.append(b)
        return b

    def run_writer(self):
        return self.nx.replace_box(self.session, self.part, [self.original],
                                   self.grid, self.model, self.report)

    def test_rotated_inch_part_has_six_box_sheets_and_a_foot(self):
        bodies = self.run_writer()
        self.assertEqual(len(bodies), 7)
        self.assertEqual([b.Name for b in bodies],
                         ['MODULE_BOX_%04d' % i for i in range(1, 7)] + ['MODULE_FOOT_0007'])
        self.assertEqual({b.Tag for b in self.part.Bodies}, {2, 3} | {b.Tag for b in bodies})
        self.assertTrue(all(b.IsSheetBody and not b.IsSolidBody and not b.IsBlanked for b in bodies))
        self.assertEqual(len(self.lines), 28)
        self.assertTrue(all(line.Blank.call_count == 1 for line in self.lines))
        self.assertTrue(all(b.Destroy.call_count == 1 for b in self.builders))
        self.assertEqual(json.loads(bodies[0].GetStringUserAttribute('MODULE_AXES', -1)),
                         list(map(list, self.grid.axes)))
        tiles = [json.loads(b.GetStringUserAttribute('MODULE_SHEET', -1)) for b in bodies]
        self.assertEqual({(a, s) for _, a, s, *_ in tiles[:6]}, {(a, s) for a in range(3) for s in (-1, 1)})
        self.assertEqual(sorted(t[-1] for t in tiles), [1.2]*5+[2.1, 3.])
        self.assertEqual(tiles[-1], ['FOOT', 2, -1, [5., 23., 1.], [10., 33., 1.], 3.])
        for k, (_, axis, sign, lo, hi, _) in enumerate(tiles):
            p, q, r, _ = [self.nx.as_xyz(line.a) for line in self.lines[4*k:4*k+4]]
            for actual, expected in zip(p, self.grid.world(lo)):
                self.assertAlmostEqual(actual*25.4, expected)
            normal = self.nx.unit(self.nx.cross(self.nx.delta(q, p), self.nx.delta(r, q)))
            self.assertAlmostEqual(self.nx.dot(normal, self.grid.axes[axis]), sign)
        self.session.UndoToMark.assert_not_called()
        self.session.DeleteUndoMark.assert_called_once_with(55, None)

    def test_no_auto_copy_no_foot(self):
        self.part.PartUnits = 1
        self.part.Bodies.clear()
        self.grid.blocks.pop()
        bodies = self.nx.replace_box(self.session, self.part, [], self.grid, self.model, self.report)
        self.assertEqual(len(bodies), 6)
        self.assertEqual(len(self.builders), 6)

    def test_restore_reordered_sheets_and_mesh_only_quads(self):
        bodies = self.run_writer()
        nx = self.nx
        saved = nx.read_box(self.part, bodies[::-1], self.model, self.report)
        mesh = nx.plan_mesh(saved, 4., self.report)
        self.assertEqual(mesh['hex_count'], 0)
        self.assertTrue(mesh['foot_edges'])
        self.assertTrue(all(len(e) == 4 for e in mesh['elements']))
        self.assertEqual(set(mesh['thickness']), {1.2, 2.1, 3.})
        self.assertAlmostEqual(mesh['foot_area'], 50.)
        self.assertAlmostEqual(mesh['area'], 2*(20*25+20*10+25*10)+50)
        # Old metadata cannot re-authorize a corrupted native edge.
        bodies[-1].GetEdges()[0].SolidEdgeType = 9
        with self.assertRaisesRegex(RuntimeError, '직선'):
            nx.read_box(self.part, bodies, self.model, self.report)

    def assert_rollback(self):
        with self.assertRaises(RuntimeError):
            self.run_writer()
        self.session.UndoToMark.assert_called_once_with(55, None)
        self.session.DeleteUndoMark.assert_called_once_with(55, None)
        self.assertEqual(self.part.Bodies, self.initial)
        self.assertFalse(self.lines)
        self.assertTrue(all(b.Destroy.call_count == 1 for b in self.builders))

    def test_unremoved_local_solid_fails(self):
        self.omit_delete = True
        self.assert_rollback()

    def test_update_failure_restores_prior_body(self):
        self.session.UpdateManager.DoUpdate.return_value = 1
        self.assert_rollback()

    def test_solid_instead_of_sheet_fails(self):
        self.defect = lambda b, edges: setattr(b, 'IsSolidBody', True)
        self.assert_rollback()

    def test_repeated_edges_fail(self):
        self.defect = lambda b, edges: edges.__setitem__(1, edges[0])
        self.assert_rollback()

    def test_wrong_assembly_location_fails(self):
        self.defect = lambda b, edges: setattr(edges[0], 'GetVertices',
                                              lambda: (NS(X=0., Y=0., Z=0.), NS(X=1., Y=0., Z=0.)))
        self.assert_rollback()

    def test_wrong_work_part_is_never_modified(self):
        self.session.Parts.Work = NS(FullPath='demo.prt')
        with self.assertRaises(RuntimeError):
            self.run_writer()
        self.session.SetUndoMark.assert_not_called()
        self.assertFalse(self.builders)


if __name__ == '__main__':
    unittest.main()
