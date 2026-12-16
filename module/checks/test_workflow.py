"""Run the CAD approval and FEM transaction with an in-memory NX session."""
import importlib.util
import tempfile
import unittest
from pathlib import Path
from collections import Counter, defaultdict
from types import SimpleNamespace as NS
from unittest.mock import Mock

SOURCE = Path(__file__).resolve().parents[1] / 'source' / 'NX_Module.py'


class Parts(list):
    def SetDisplay(self, doc, *args):
        if doc is not None and doc not in self:
            self.append(doc)
        self.Work = self.Display = self.BaseWork = self.BaseDisplay = doc


class Workflow(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('module_workflow', SOURCE)
        nx = self.nx = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(nx)
        no = NS(FalseValue=False)
        nx.NXOpen = NS(BasePart=NS(Units=NS(Millimeters=1), SaveComponents=no,
                                 CloseAfterSave=no, CloseWholeTree=no,
                                 CloseModified=NS(CloseModified=0)),
                       CAE=NS(FemPart=NS(UseBodiesOption=NS(SelectedBodies='selected'))))

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name) / 'BOX.prt'
        self.source.write_bytes(b'master')
        _, ip, fem = nx.filenames(str(self.source))
        self.ipath, self.final = Path(ip), Path(fem)
        self.parts = Parts()
        self.session = NS(Parts=self.parts)
        self.parts.OpenBaseDisplay = self.reopen
        self.master = self.document(1, str(self.source))
        self.original = NS(Tag=10, IsSolidBody=True, IsSheetBody=False, Name='BOX')
        self.master.Bodies = [self.original]
        self.parts.SetDisplay(self.master)
        self.uf = NS(Sf=NS(CreateFem=self.create, IsIdealizedPart=lambda tag: tag == 2,
                           IsFem=lambda tag: tag == 3, IdealizedPartAskMasterPart=lambda tag: 1))

        self.thickness = (0., 0.)  # Launcher zeros select the 1 mm defaults.
        self.confirm = True
        self.viewer = Mock(meta={}, item={}, book=Mock(problem='', mesh_problems=[]))
        self.viewer.choose.side_effect = self.choose
        self.viewer.after.side_effect = self.preview
        self.viewer.approve.side_effect = self.approve
        self.report = nx.ModuleLog('', str(self.source))
        self.viewer.report = self.report
        self.report.viewer = self.viewer
        nx.open_design = self.open_design
        nx.Runner = Mock()
        nx.replace_box = Mock(side_effect=self.rebuild)
        nx.read_box = Mock()
        self.geometry(foot=True)
        plan_mesh = nx.plan_mesh

        def plan_saved_sheets(grid, target, report):
            self.assertTrue(self.ipath.is_file())
            self.assertIs(grid, self.grid)
            return plan_mesh(grid, target, report)

        nx.plan_mesh = plan_saved_sheets
        nx.write_mesh = Mock()
        nx.verify_mesh = Mock()
        self.revert_on_reopen = self.revert_on_save = False

    def geometry(self, foot):
        # The envelope dimensions define six box sheets and an optional side pad.
        blocks = [('BOX', (0, 0, 0), (8, 8, 6))]
        if foot:
            blocks.append(('FOOT', (-2, 2, 0), (0, 6, 2)))
        self.grid = self.nx.grid_from_blocks(self.nx.IDENTITY, blocks)
        self.grid.up, self.grid.sign = 2, 1
        regions = ['BOX'] * 6 + (['FOOT'] if foot else [])
        self.sheets = [NS(Tag=100+i, IsSolidBody=False, IsSheetBody=True,
                          Name='MODULE_%s_%04d' % (name, i+1))
                       for i, name in enumerate(regions)]

        def from_dimensions():
            self.grid.wall, self.grid.floor = self.nx.Runner.call_args.args[-2:]
            self.grid.tiles = self.nx.shell_tiles(self.grid)
            self.grid.sheet_bodies = self.sheets
            return self.grid, 'Box + Foot' if foot else 'Box'

        self.nx.Runner.return_value.rebuild.side_effect = from_dimensions
        self.nx.read_box.return_value = self.grid

    def choose(self, rows, job, resume):
        self.assertEqual([Path(job[k]) for k in ('input', 'ip', 'fem')],
                         [self.source, self.ipath, self.final])
        # Exercise the launcher's actual selection protocol, including saved CAD.
        self.viewer.meta['candidates'] = [dict(ids=[self.original.Tag]) for row in rows]
        reply = dict(action='start', index=0, size=job['size'],
                     step_mm=self.thickness[0], pocket_mm=self.thickness[1])
        self.viewer.event.return_value = reply
        return self.nx.LiveReview.choose(self.viewer, rows, job, resume)

    def preview(self, ip, uf, bodies, info):
        self.assertEqual(bodies, self.sheets)
        self.viewer.meta['solids'] = []
        self.nx.LiveReview.after(self.viewer, ip, uf, bodies, info)
        self.assertEqual(self.viewer.meta['solids'], [dict(name=b.Name, count=2) for b in bodies])
        self.assertEqual(self.viewer.item['after']['triangles'], 2 * len(bodies))
        self.assertEqual(self.viewer.item['output'], str(self.ipath))

    def approve(self, grid, plan):
        self.viewer.event.return_value = dict(action='approve' if self.confirm else 'cad')
        approved = self.nx.LiveReview.approve(self.viewer, grid, plan)
        self.assertIn('2D QUAD4', self.viewer.meta['summary'])
        self.assertEqual(self.viewer.meta['elements'], len(plan['elements']))
        return approved

    def document(self, tag, path):
        part = NS(Tag=tag, FullPath=path, PartUnits=1, IsFullyLoaded=True,
                  ComponentAssembly=NS(RootComponent=None), Bodies=[])

        def save_as(name):
            if self.revert_on_save and Path(name) == self.final:
                part.selected = [self.original]
            part.FullPath = name
            Path(name).write_bytes(b'cad' if tag == 2 else b'fem')

        def close(*args):
            self.parts.remove(part)
            if self.parts.Work is part:
                self.parts.SetDisplay(self.master)

        part.SaveAs, part.Save, part.Close = save_as, lambda *args: save_as(part.FullPath), close
        return part

    def open_design(self, session, path, report):
        doc = self.master if path == str(self.source) else self.ip
        self.parts.SetDisplay(doc)
        return doc

    def create(self, path, tag, draft, auto, count, tags, *args):
        self.assertEqual(Path(path).parent, self.source.parent)
        self.assertEqual(count, len(tags))
        if draft:
            self.assertEqual(Path(draft).parent, self.source.parent)
            self.assertEqual((tag, tags), (1, [10]))
            self.ip = self.document(2, draft)
            ref = NS(Prototype=self.master, Blank=Mock())
            self.ip.ComponentAssembly.RootComponent = NS(GetChildren=lambda: [ref])
            self.parts.append(self.ip)
        else:
            self.assertEqual((tag, tags), (2, [b.Tag for b in self.sheets]))
        fem = self.fem = self.document(3, path)
        fem.IdealizedPart = self.ip
        fem.NewFemSynchronizeOptions = lambda: NS(Dispose=Mock())
        fem.SetGeometryData = Mock(side_effect=self.sync)
        fem.GetGeometryData = Mock(side_effect=lambda: ('selected', fem.selected, None))
        fem.BaseFEModel = NS(UpdateFemodel=Mock())
        self.parts.SetDisplay(fem)
        return fem.Tag

    def rebuild(self, session, part, old, grid, model, report):
        self.assertIs(part, self.ip)
        self.assertIs(grid, self.grid)
        # A visible master occurrence must never become part of the FEM selection.
        part.Bodies = self.sheets + [NS(Tag=10, IsOccurrence=True, IsSolidBody=True, IsSheetBody=False)]
        return self.sheets

    def sync(self, mode, bodies, options):
        self.viewer.approve.assert_called()
        self.assertTrue(self.ipath.is_file())
        self.assertFalse(self.final.exists())
        self.assertEqual((mode, bodies), ('selected', self.sheets))
        self.assertTrue(all(b.IsSheetBody and not b.IsSolidBody for b in bodies))
        self.fem.selected = list(bodies)

    def reopen(self, path):
        self.assertEqual(Path(path).read_bytes(), b'fem')
        self.assertFalse(self.final.exists())
        if self.revert_on_reopen:
            self.fem.selected = [self.original]
        self.parts.SetDisplay(self.fem)
        return self.fem, None

    def execute(self):
        outcome = self.nx.run_module(self.session, self.uf, NS(), str(self.source), self.report)
        self.assertEqual(Path(outcome['ip']), self.ipath)
        if outcome['state'] in ('ok', 'view'):
            self.assertEqual(Path(outcome['fem']), self.final)
        return outcome['state']

    def check_plan(self, foot=True, wall=1., floor=1.):
        self.nx.write_mesh.assert_called_once()
        plan = self.nx.write_mesh.call_args.args[1]
        self.assertIs(self.viewer.approve.call_args.args[1], plan)
        self.assertEqual((self.grid.wall, self.grid.floor), (wall, floor))
        points, elements = plan['points'], plan['elements']
        self.assertEqual(len(points), len(set(points)))
        self.assertEqual({i for e in elements for i in e}, set(range(len(points))))
        self.assertEqual(plan['hex_count'], 0)
        self.assertGreater(plan['jac'], 0.)
        self.assertEqual(plan['foot_area'], 8. if foot else 0.)
        self.assertEqual(plan['area'], 320. + plan['foot_area'])
        self.assertEqual(len(plan['regions']), len(elements))
        self.assertEqual(len(plan['thickness']), len(elements))
        self.assertCountEqual([q for group in plan['quads'].values() for q in group], elements)

        # Classify each element by coordinates, independently of the planner's labels.
        sides, owners, expected = set(), defaultdict(list), defaultdict(list)
        for q, region, thickness in zip(elements, plan['regions'], plan['thickness']):
            self.assertEqual((len(q), len(set(q))), (4, 4))
            coords = [points[i] for i in q]
            if min(x for x, y, z in coords) < 0:
                self.assertEqual(region, 'FOOT')
                self.assertTrue(all(-2 <= x <= 0 and 2 <= y <= 6 and z == 0 for x,y,z in coords))
                surface, gauge = 'foot', 2.
            else:
                self.assertEqual(region, 'BOX')
                surface, = [(axis, value) for axis, limit in enumerate((8,8,6))
                            for value in (0, limit) if all(p[axis] == value for p in coords)]
                sides.add(surface)
                gauge = floor if surface == (2, 0) else wall
            self.assertEqual(thickness, gauge)
            expected[gauge].append(q)
            for i, j in zip(q, q[1:]+q[:1]):
                owners[tuple(sorted((i, j)))].append(surface)
        self.assertEqual(len(sides), 6)
        self.assertEqual(set(expected), set(plan['quads']))
        for gauge, quads in expected.items():
            self.assertCountEqual(plan['quads'][gauge], quads)
        counts = Counter(plan['regions'])
        self.assertEqual((plan['box_count'], plan['foot_count']), (counts['BOX'], counts['FOOT']))
        self.assertEqual(bool(counts['FOOT']), foot)
        # A closed box has two owners per edge. At the junction the foot shares
        # complete edges with both the side wall and the floor.
        joints = set()
        for edge, surfaces in owners.items():
            box_sides = [s for s in surfaces if s != 'foot']
            if box_sides:
                self.assertEqual(len(box_sides), 2)
                if 'foot' in surfaces:
                    self.assertEqual(set(surfaces), {(0,0), (2,0), 'foot'})
                    joints.add(edge)
        self.assertEqual(bool(joints), foot)
        self.assertEqual(joints, set(plan['foot_edges']))

    def test_only_rebuilt_sheets_are_approved_and_meshed(self):
        self.assertEqual(self.execute(), 'ok')
        self.assertEqual(self.nx.Runner.call_args.args[3], [self.original])
        self.assertEqual(self.viewer.after.call_args.args[2], self.sheets)
        self.fem.SetGeometryData.assert_called_once()
        self.check_plan()
        self.assertTrue(any(call.args[-1] for call in self.nx.verify_mesh.call_args_list))
        self.assertEqual(self.final.read_bytes(), b'fem')
        self.assertEqual(self.source.read_bytes(), b'master')
        self.assertFalse(list(self.source.parent.glob('nxmod_*')))

    def test_box_without_feet_meshes_all_six_sheets(self):
        self.geometry(foot=False)
        self.assertEqual(self.execute(), 'ok')
        self.check_plan(foot=False)
        self.assertEqual(len(self.fem.selected), 6)
        self.assertEqual(self.fem.selected, self.sheets)

    def test_wall_floor_and_foot_use_their_own_thicknesses(self):
        self.thickness = (1.25, 1.5)
        self.assertEqual(self.execute(), 'ok')
        self.check_plan(wall=1.25, floor=1.5)
        self.assertEqual(self.fem.selected, self.sheets)

    def test_zero_defaults_only_the_unset_thickness(self):
        self.thickness = (0., 1.5)
        self.assertEqual(self.execute(), 'ok')
        self.check_plan(wall=1., floor=1.5)

    def test_invalid_thickness_stops_before_creating_cad(self):
        for values in ((-1., 0.), (0., -1.), (float('inf'), 0.), (0., float('nan'))):
            with self.subTest(values=values):
                self.thickness = values
                with self.assertRaises(ValueError):
                    self.execute()
                self.nx.Runner.assert_not_called()
                self.assertFalse(self.ipath.exists())
                self.assertFalse(self.final.exists())

    def test_prt_only_then_resume_from_saved_sheets(self):
        self.thickness = (1.25, 1.5)
        self.confirm = False
        self.assertEqual(self.execute(), 'cad')
        self.nx.write_mesh.assert_not_called()
        self.fem.SetGeometryData.assert_not_called()
        self.assertFalse(self.final.exists())
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.viewer.approve.reset_mock()
        self.confirm = True
        self.thickness = (0., 0.)
        self.assertEqual(self.execute(), 'ok')
        self.nx.Runner.assert_called_once()
        self.nx.replace_box.assert_called_once()
        self.check_plan(wall=1.25, floor=1.5)
        self.assertEqual(self.fem.selected, self.sheets)
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.assertEqual(self.source.read_bytes(), b'master')

    def test_old_solid_part_cannot_be_resumed_as_sheets(self):
        self.confirm = False
        self.assertEqual(self.execute(), 'cad')
        self.ip.Bodies = [NS(Tag=200, Name='MODULE_BOX_0001', IsSolidBody=True, IsSheetBody=False)]
        self.confirm = True
        with self.assertRaisesRegex(RuntimeError, r'시트|_i[.]prt'):
            self.execute()
        self.nx.write_mesh.assert_not_called()
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.assertFalse(self.final.exists())

    def test_reopening_a_finished_pair_is_read_only(self):
        self.assertEqual(self.execute(), 'ok')
        self.assertEqual(self.execute(), 'view')
        self.nx.replace_box.assert_called_once()
        self.nx.write_mesh.assert_called_once()
        self.viewer.approve.assert_called_once()
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.assertEqual(self.final.read_bytes(), b'fem')

    def test_reopened_fem_pointing_at_original_is_not_published(self):
        self.revert_on_reopen = True
        with self.assertRaisesRegex(RuntimeError, '동기화 대상'):
            self.execute()
        self.assertFalse(self.final.exists())
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.assertFalse(list(self.source.parent.glob('nxmod_*')))

    def test_save_as_reverting_to_source_marks_output_as_failed(self):
        self.revert_on_save = True
        with self.assertRaisesRegex(RuntimeError, '동기화 대상'):
            self.execute()
        self.assertTrue(Path(self.nx._failed_fem(str(self.final))).is_file())
        with self.assertRaisesRegex(RuntimeError, '검증'):
            self.execute()
        self.assertEqual(self.source.read_bytes(), b'master')


if __name__ == '__main__':
    unittest.main()
