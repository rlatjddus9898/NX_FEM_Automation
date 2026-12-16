"""Run the CAD approval and FEM transaction with an in-memory NX session."""
import importlib.util
import os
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
        self.prior_fem = None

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
        self.assertEqual(self.final.read_bytes() if self.final.exists() else None, self.prior_fem)
        self.assertEqual((mode, bodies), ('selected', self.blocks))
        self.fem.selected = list(bodies)

    def reopen(self, path):
        self.assertEqual(Path(path).read_bytes(), b'fem')
        self.assertEqual(self.final.read_bytes() if self.final.exists() else None, self.prior_fem)
        if self.revert_on_reopen:
            self.fem.selected = [self.original]
        self.parts.SetDisplay(self.fem)
        return self.fem, None

    def execute(self):
        self.prior_fem = self.final.read_bytes() if self.final.exists() else None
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

    def test_prt_only_then_fresh_build_from_master(self):
        self.viewer.approve.return_value = False
        self.assertEqual(self.execute(), 'cad')
        self.nx.write_mesh.assert_not_called()
        self.fem.SetGeometryData.assert_not_called()
        self.assertFalse(self.final.exists())
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.viewer.approve.reset_mock()
        self.viewer.approve.return_value = True
        self.assertEqual(self.execute(), 'ok')
        self.assertEqual(self.nx.Runner.call_count, 2)
        self.assertEqual(self.nx.replace_box.call_count, 2)
        self.assertFalse(self.viewer.meta['resume'])
        self.assertFalse(self.viewer.choose.call_args.args[-1])
        self.assertFalse(list(self.source.parent.glob('*.bak')))
        self.nx.write_mesh.assert_called_once()
        plan = self.nx.write_mesh.call_args.args[1]
        self.assertEqual({len(e) for e in plan['elements']}, {4})
        self.assertEqual(set(plan['regions']), {'FLOOR', 'WALL', 'FOOT'})
        self.assertTrue(plan['foot_edges'])
        self.assertEqual(self.fem.selected, self.blocks)
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.assertEqual(self.source.read_bytes(), b'master')

    def test_old_ip_is_never_opened_even_if_invalid_or_empty(self):
        for content in (b'wrong format', b''):
            self.ipath.write_bytes(content)
            self.nx.open_design = Mock(side_effect=self.open_design)
            self.viewer.approve.return_value = False
            self.assertEqual(self.execute(), 'cad')
            self.nx.open_design.assert_called_once_with(self.session, str(self.source), self.report)
            self.assertEqual(self.ipath.read_bytes(), b'cad')
            self.assertFalse(self.final.exists())
            self.assertFalse(list(self.source.parent.glob('*.bak')))

    def seed_pair(self):
        self.ipath.write_bytes(b'previous CAD')
        self.final.write_bytes(b'previous FEM')

    def test_replaces_pair_after_approval_and_preserves_old_pair(self):
        self.seed_pair()
        self.assertEqual(self.execute(), 'ok')
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.assertEqual(self.final.read_bytes(), b'fem')
        saves = list(self.source.parent.glob('*.bak'))
        self.assertCountEqual([p.read_bytes() for p in saves], [b'previous CAD', b'previous FEM'])
        self.assertEqual(len({p.name.split('.', 2)[2] for p in saves}), 1)
        self.assertEqual(self.source.read_bytes(), b'master')
        self.assertFalse(list(self.source.parent.glob('nxmod_*')))
        self.assertEqual(self.execute(), 'ok')
        self.assertEqual(len(list(self.source.parent.glob('*.bak'))), 4)
        self.assertEqual(self.nx.write_mesh.call_count, 2)

    def test_cad_only_never_changes_fem(self):
        self.seed_pair()
        self.viewer.approve.return_value = False
        self.assertEqual(self.execute(), 'cad')
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.assertEqual(self.final.read_bytes(), b'previous FEM')
        self.assertEqual([p.read_bytes() for p in self.source.parent.glob('*.bak')], [b'previous CAD'])
        self.assertTrue(any('이전 FEM' in w for w in self.report.warnings))

    def test_cancel_before_rebuild_keeps_prior_pair(self):
        self.seed_pair()
        self.viewer.choose.side_effect = self.nx.StopRequested
        with self.assertRaises(self.nx.StopRequested):
            self.execute()
        self.assert_pair_restored()

    def assert_pair_restored(self):
        self.assertEqual(self.source.read_bytes(), b'master')
        self.assertEqual(self.ipath.read_bytes(), b'previous CAD')
        self.assertEqual(self.final.read_bytes(), b'previous FEM')
        self.assertEqual(self.report.saved_ip, '')
        self.assertFalse(list(self.source.parent.glob('*.bak')))
        self.assertFalse(list(self.source.parent.glob('nxmod_*')))

    def test_failed_geometry_restores_prior_pair(self):
        self.seed_pair()
        self.nx.replace_box.side_effect = RuntimeError('bad geometry')
        with self.assertRaisesRegex(RuntimeError, 'bad geometry'):
            self.execute()
        self.assert_pair_restored()

    def test_failed_readback_restores_prior_pair(self):
        self.seed_pair()
        self.nx.read_box.side_effect = [self.grid, RuntimeError('bad saved solid')]
        with self.assertRaisesRegex(RuntimeError, 'bad saved solid'):
            self.execute()
        self.assert_pair_restored()

    def test_another_writer_claims_path_before_saveas(self):
        self.seed_pair()
        original_save = self.nx.save_as
        def collision(session, part, path):
            self.ipath.write_bytes(b'changed by other process')
            original_save(session, part, path)
        self.nx.save_as = collision
        with self.assertRaises(FileExistsError):
            self.execute()
        self.assertEqual(self.ipath.read_bytes(), b'changed by other process')
        self.assertEqual([p.read_bytes() for p in self.source.parent.glob('*.bak')], [b'previous CAD'])
        self.assertEqual(self.final.read_bytes(), b'previous FEM')
        self.assertTrue(any('.bak' in w for w in self.report.warnings))

    def test_failed_saveas_restores_prior_pair_after_partial_write(self):
        self.seed_pair()
        save_as = self.nx.save_as
        def partial(session, part, path):
            save_as(session, part, path)
            if Path(path) == self.ipath:
                raise RuntimeError('partial IP')
        self.nx.save_as = partial
        with self.assertRaisesRegex(RuntimeError, 'partial IP'):
            self.execute()
        self.assert_pair_restored()

    def test_failed_final_fem_verification_restores_prior_pair(self):
        self.seed_pair()
        self.revert_on_save = True
        with self.assertRaisesRegex(RuntimeError, '동기화 대상'):
            self.execute()
        self.assert_pair_restored()

    def test_failed_temp_fem_verification_restores_prior_pair(self):
        self.seed_pair()
        self.revert_on_reopen = True
        with self.assertRaisesRegex(RuntimeError, '동기화 대상'):
            self.execute()
        self.assert_pair_restored()

    def test_nx_uses_canonical_ip_name_instead_of_draft(self):
        self.seed_pair()
        def create(path, tag, draft, *args):
            self.assertFalse(self.ipath.exists())
            result = self.create(path, tag, str(self.ipath), *args)
            self.ipath.write_bytes(b'NX-generated initial part')
            self.ip.SaveAs = Mock(side_effect=AssertionError('already on native path'))
            return result
        self.uf.Sf.CreateFem = create
        self.assertEqual(self.execute(), 'ok')
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.ip.SaveAs.assert_not_called()

    def test_external_write_before_staging_is_not_overwritten(self):
        self.seed_pair()
        def select(rows, job, resume):
            self.ipath.write_bytes(b'user edit during selection')
            return rows[0]
        self.viewer.choose.side_effect = select
        with self.assertRaisesRegex(RuntimeError, '처리 중'):
            self.execute()
        self.assertEqual(self.ipath.read_bytes(), b'user edit during selection')
        self.assertEqual(self.final.read_bytes(), b'previous FEM')

    def test_active_ip_or_actual_member_cannot_be_overwritten(self):
        self.seed_pair()
        opened = self.document(50, str(self.ipath))
        opened.IsModified = True
        self.parts.append(opened)
        with self.assertRaisesRegex(RuntimeError, '사용 중'):
            self.execute()
        self.assertIn(opened, self.parts)
        self.parts.remove(opened)
        self.report.input_paths.add(self.nx._native_path(str(self.ipath)))
        with self.assertRaisesRegex(RuntimeError, '참조 부품'):
            self.execute()
        self.assert_pair_restored()

    def test_link_to_original_is_not_an_output(self):
        os.link(self.source, self.ipath)
        with self.assertRaisesRegex(RuntimeError, '일반 결과 파일'):
            self.execute()
        self.assertTrue(os.path.samefile(self.source, self.ipath))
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
        self.revert_on_save = False
        self.assertEqual(self.execute(), 'ok')
        self.assertEqual(self.final.read_bytes(), b'fem')
        self.assertEqual(self.source.read_bytes(), b'master')


if __name__ == '__main__':
    unittest.main()
