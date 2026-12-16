"""Run the CAD approval and FEM transaction with an in-memory NX session."""
import importlib.util
import tempfile
import unittest
from pathlib import Path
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
        self.original = NS(Tag=10, IsSolidBody=True, Name='BOX')
        self.master.Bodies = [self.original]
        self.parts.SetDisplay(self.master)
        self.uf = NS(Sf=NS(CreateFem=self.create, IsIdealizedPart=lambda tag: tag == 2,
                           IsFem=lambda tag: tag == 3, IdealizedPartAskMasterPart=lambda tag: 1))

        # One open box and an integral foot. Exercise the actual shared-node planner.
        axes = [(1, 0, 0), (0, 1, 0), (0, 0, 1)]
        self.grid = nx.grid_from_blocks(axes, [
            ('SHELL', (0, 0, 0), (8, 8, 2)),
            ('SHELL', (0, 0, 2), (2, 8, 6)),
            ('SHELL', (6, 0, 2), (8, 8, 6)),
            ('SHELL', (2, 0, 2), (6, 2, 6)),
            ('SHELL', (2, 6, 2), (6, 8, 6)),
            ('FOOT', (-2, 2, 0), (0, 6, 2))])
        self.blocks = [NS(Tag=100+i, IsSolidBody=True,
                          Name='MODULE_%s_%04d' % ('SHELL' if i < 5 else 'FOOT', i+1))
                       for i in range(len(self.grid.blocks))]
        self.viewer = Mock(meta={})
        self.viewer.choose.side_effect = lambda rows, job, resume: None if resume else rows[0]
        self.viewer.approve.return_value = True
        self.report = nx.ModuleLog('', str(self.source))
        self.report.viewer = self.viewer
        nx.open_design = self.open_design
        nx.NXOpen.LoadOptions = NS(LoadMethod=NS(SearchDirectories='search'),
                                   LoadComponents=NS(All='all'), LoadOption=NS(FullyLoad='full'))
        load = self.parts.LoadOptions = NS(AllowSubstitution=True, AbortOnFailure=True,
                                          ComponentLoadMethod='saved', ComponentsToLoad='last',
                                          PartLoadOption='partial', folders=([], []))
        load.GetSearchDirectories = lambda: load.folders
        load.SetSearchDirectories = lambda paths, flags: setattr(load, 'folders', (paths, flags))
        nx.Runner = Mock()
        nx.Runner.return_value.rebuild.return_value = self.grid, 'Box + Foot'
        nx.replace_box = Mock(side_effect=self.rebuild)
        nx.read_box = Mock(return_value=self.grid)
        nx.write_mesh = Mock()
        nx.verify_mesh = Mock()
        self.revert_on_reopen = self.revert_on_save = False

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
        if draft:
            self.assertEqual((tag, tags), (1, [10]))
            self.ip = self.document(2, draft)
            ref = NS(Prototype=self.master, Blank=Mock())
            self.ip.ComponentAssembly.RootComponent = NS(GetChildren=lambda: [ref])
            self.parts.append(self.ip)
        else:
            self.assertEqual((tag, tags), (2, [b.Tag for b in self.blocks]))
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
        part.Bodies = self.blocks + [NS(Tag=10, IsOccurrence=True, IsSolidBody=True)]
        return self.blocks

    def sync(self, mode, bodies, options):
        self.viewer.approve.assert_called()
        self.assertTrue(self.ipath.is_file())
        self.assertFalse(self.final.exists())
        self.assertEqual((mode, bodies), ('selected', self.blocks))
        self.fem.selected = list(bodies)

    def reopen(self, path):
        self.assertEqual(Path(path).read_bytes(), b'fem')
        self.assertFalse(self.final.exists())
        if self.revert_on_reopen:
            self.fem.selected = [self.original]
        self.parts.SetDisplay(self.fem)
        return self.fem, None

    def execute(self):
        return self.nx.run_module(self.session, self.uf, NS(), str(self.source), self.report)['state']

    def test_only_rebuilt_solids_are_approved_and_meshed(self):
        self.assertEqual(self.execute(), 'ok')
        self.assertEqual(self.nx.Runner.call_args.args[3], [self.original])
        self.assertEqual(self.viewer.after.call_args.args[2], self.blocks)
        self.fem.SetGeometryData.assert_called_once()
        self.nx.write_mesh.assert_called_once()
        plan = self.nx.write_mesh.call_args.args[1]
        self.assertEqual(plan['volume'], self.grid.volume())
        # The 2 mm foot, floor and left wall share a seam at x=1, z=1.
        self.assertIn((-2, 2, 1), plan['points'])
        self.assertEqual(set(plan['thickness']), {2.})
        owners = {}
        for region, quad in zip(plan['regions'], plan['elements']):
            self.assertEqual(len(quad), 4)
            for a, b in zip(quad, quad[1:]+quad[:1]):
                owners.setdefault(tuple(sorted((a, b))), set()).add(region)
        shared = {edge for edge, regions in owners.items() if {'FLOOR', 'WALL'} <= regions}
        roots = {edge for edge, regions in owners.items() if regions == {'FLOOR', 'WALL', 'FOOT'}}
        self.assertCountEqual(plan['foot_edges'], roots)
        # The floor meets all four walls around its full 6 × 6 mm perimeter.
        # The mounting pad shares a 4 mm segment of that exact boundary.
        perimeter = pad_length = 0.
        for i, j in shared:
            p, q = plan['points'][i], plan['points'][j]
            self.assertEqual((p[2], q[2]), (1., 1.))
            self.assertTrue(any(p[k] == q[k] and p[k] in (1., 7.) for k in (0, 1)))
            length = sum(abs(a-b) for a, b in zip(p, q))
            perimeter += length
            if (i, j) in roots:
                self.assertEqual((p[0], q[0]), (1., 1.))
                self.assertTrue(all(2. <= y <= 6. for y in (p[1], q[1])))
                pad_length += length
        self.assertAlmostEqual(perimeter, 24.)
        self.assertAlmostEqual(pad_length, 4.)
        self.assertTrue(any(call.args[-1] for call in self.nx.verify_mesh.call_args_list))
        self.assertEqual(self.final.read_bytes(), b'fem')
        self.assertEqual(self.source.read_bytes(), b'master')
        self.assertFalse(list(self.source.parent.glob('nxmod_*')))

    def test_reset_before_generation_does_not_start_a_cad_or_fem_job(self):
        self.viewer.choose.side_effect=self.nx.ResetRequested
        self.nx.choose_interactive=Mock(return_value=None)
        result=self.nx._run_inputs(self.session,self.uf,NS(),str(self.source),self.report)
        self.assertEqual(result['state'],'cancel')
        self.viewer.clear.assert_called_once()
        self.nx.Runner.assert_not_called()
        self.nx.write_mesh.assert_not_called()
        self.assertEqual(self.source.read_bytes(),b'master')
        self.assertFalse(self.ipath.exists())
        self.assertFalse(self.final.exists())

    def test_reset_at_approval_keeps_cad_and_stops_before_meshing(self):
        self.viewer.approve.side_effect=self.nx.ResetRequested
        self.nx.choose_interactive=Mock(return_value=None)
        result=self.nx._run_inputs(self.session,self.uf,NS(),str(self.source),self.report)
        self.assertEqual(result['state'],'cancel')
        self.assertNotIn('ip',result)
        self.viewer.clear.assert_called_once()
        self.nx.write_mesh.assert_not_called()
        self.assertEqual(self.source.read_bytes(),b'master')
        self.assertEqual(self.ipath.read_bytes(),b'cad')
        self.assertFalse(self.final.exists())
        self.assertFalse(list(self.source.parent.glob('nxmod_*')))

    def test_prt_only_then_resume_from_saved_blocks(self):
        self.viewer.approve.return_value = False
        self.assertEqual(self.execute(), 'cad')
        self.nx.write_mesh.assert_not_called()
        self.fem.SetGeometryData.assert_not_called()
        self.assertFalse(self.final.exists())
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.viewer.approve.reset_mock()
        self.viewer.approve.return_value = True
        self.assertEqual(self.execute(), 'ok')
        self.nx.Runner.assert_called_once()
        self.nx.replace_box.assert_called_once()
        self.nx.write_mesh.assert_called_once()
        plan = self.nx.write_mesh.call_args.args[1]
        self.assertEqual({len(e) for e in plan['elements']}, {4})
        self.assertEqual(set(plan['regions']), {'FLOOR', 'WALL', 'FOOT'})
        self.assertTrue(plan['foot_edges'])
        self.assertEqual(self.fem.selected, self.blocks)
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.assertEqual(self.source.read_bytes(), b'master')

    def test_resume_rejects_invalid_pad_name_and_preserves_file(self):
        self.viewer.approve.return_value = False
        self.assertEqual(self.execute(), 'cad')
        self.blocks[-1].Name = 'MODULE_FOOT_0009'  # 0006 is the only valid pad here.
        self.viewer.approve.reset_mock()
        self.viewer.approve.return_value = True
        with self.assertRaises(RuntimeError):
            self.execute()
        self.viewer.approve.assert_not_called()
        self.nx.write_mesh.assert_not_called()
        self.assertFalse(self.final.exists())
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.assertEqual(self.source.read_bytes(), b'master')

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
