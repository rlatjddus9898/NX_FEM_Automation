"""Exercise the input folder for the entire NX transaction, including FEM reopen."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace as NS
import unittest

import test_workflow


class Options:
    ComponentLoadMethod = 'as-saved'
    AllowSubstitution = True
    AbortOnFailure = True
    ComponentsToLoad = 'structure'
    PartLoadOption = 'lightweight'

    def __init__(self, folders):
        self.SetSearchDirectories(*folders)

    def GetSearchDirectories(self):
        return list(self.paths), list(self.deep)

    def SetSearchDirectories(self, paths, deep):
        self.paths, self.deep = tuple(paths), tuple(deep)

    def snapshot(self):
        return (self.ComponentLoadMethod, self.paths, self.deep, self.AllowSubstitution,
                self.AbortOnFailure, self.ComponentsToLoad, self.PartLoadOption)


class TestFolderLifetime(unittest.TestCase):
    def setUp(self):
        fixture = self.job = test_workflow.Workflow()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        # Retain the CAD doubles but replace the fixture's stubbed open_design
        # with the real loader, using the same NX binding as run_module.
        spec = importlib.util.spec_from_file_location('module_folder', test_workflow.SOURCE)
        nx = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(nx)
        for key in ('NXOpen', 'Runner', 'replace_box', 'read_box', '_space_new', 'write_mesh', 'verify_mesh'):
            setattr(nx, key, getattr(fixture.nx, key))
        fixture.nx = nx
        nx.NXOpen.LoadOptions = NS(
            LoadMethod=NS(SearchDirectories='search', AsSaved='as-saved', FromDirectory='directory'),
            LoadComponents=NS(All='all'), LoadOption=NS(FullyLoad='full'))
        self.folder = str(fixture.source.parent)
        prior = ([self.folder + '_old', self.folder, self.folder + '_library'], [True, False, False])
        self.opts = fixture.parts.LoadOptions = Options(prior)
        self.events = []
        self.cwd = set()
        fixture.parts.clear()
        fixture.parts.SetDisplay(fixture.document(99, str(fixture.source.parent / 'previous.prt')))
        fixture.parts.OpenDisplay = self.open_display
        fixture.parts.EnsurePartsLoadedFully = lambda *args: self.record('fully loaded')
        fixture.parts.OpenBaseDisplay = self.watched('reopen FEM', fixture.reopen)
        fixture.uf.Sf.CreateFem.side_effect = self.create_idealized
        fixture.parts.NewBaseDisplay = self.create_fem
        fixture.viewer.before.side_effect = lambda *args: self.record('preview')
        fixture.viewer.choose.side_effect = self.watched('choose', fixture.viewer.choose.side_effect)
        fixture.viewer.approve.side_effect = self.watched('approve', lambda *args: self.approve)
        self.approve = True

    def record(self, event):
        # Observe first, assert after the call. NX cleanup catches exceptions.
        self.events.append((event, self.opts.snapshot()))
        self.cwd.add(Path.cwd())

    def watched(self, event, fn):
        def call(*args):
            self.record(event)
            return fn(*args)
        return call

    def open_display(self, path):
        if Path(path) == self.job.source:
            self.record('open ASSY')
            return self.job.open_design(self.job.session, path, self.job.report), None
        self.record('reopen IP')
        ip, status = self.job.reopen_dummy(path)
        ip.Close = self.watched('close IP', ip.Close)
        return ip, status

    def create_idealized(self, *args):
        self.record('new IP')
        tag = self.job.create_idealized(*args)
        ip = self.job.ip
        ip.Save = self.watched('save IP', ip.Save)
        ip.Close = self.watched('close IP', ip.Close)
        self.job.seed.Close = self.watched('close seed', self.job.seed.Close)
        return tag

    def create_fem(self, *args):
        self.record('new FEM')
        fem = self.job.create_fem(*args)
        fem.Save = self.watched('save FEM', fem.Save)
        fem.Close = self.watched('close FEM', fem.Close)
        return fem

    def execute(self):
        self.events.clear()
        self.cwd.clear()
        origin = Path.cwd()
        prior = self.opts.snapshot()
        try:
            return self.job.execute()
        finally:
            self.assertEqual(self.opts.snapshot(), prior)
            self.assertEqual(Path.cwd(), origin)

    def assert_scope(self, required):
        self.assertEqual(self.cwd, {Path(self.folder)})
        self.assertTrue(set(required) <= {event for event, _ in self.events}, self.events)
        for event, state in self.events:
            self.assertEqual((state[0], state[1][:1]), ('search', (self.folder,)), event)
            self.assertEqual(state[1].count(self.folder), 1, event)
            self.assertNotIn(self.folder + '_library', state[1], event)
            self.assertNotIn(self.folder + '_old', state[1], event)
            self.assertFalse(state[3], event)

    def test_folder_retained_through_approval_save_reopen_and_cleanup(self):
        self.assertEqual(self.execute(), 'ok')
        self.assert_scope(('open ASSY', 'fully loaded', 'preview', 'choose', 'new IP',
                           'save IP', 'reopen IP', 'approve', 'new FEM', 'save FEM',
                           'close FEM', 'reopen FEM', 'close IP'))
        events = [event for event, _ in self.events]
        order = ('new IP', 'close seed', 'save IP', 'close IP', 'reopen IP', 'approve',
                 'new FEM', 'save FEM', 'close FEM', 'reopen FEM')
        self.assertEqual([event for event in events if event in order][:len(order)], list(order))

    def test_rebuild_reinstalls_input_folder_even_with_no_prior_search_list(self):
        self.opts.SetSearchDirectories([], [])
        self.approve = False
        self.assertEqual(self.execute(), 'cad')
        self.assert_scope(('choose', 'new IP', 'save IP', 'approve', 'close IP'))
        self.assertNotIn('new FEM', [event for event, _ in self.events])
        first_ip = self.job.ip
        self.approve = True
        self.assertEqual(self.execute(), 'ok')
        self.assert_scope(('choose', 'new IP', 'save IP', 'approve', 'reopen FEM', 'close IP'))
        self.assertEqual([event for event, _ in self.events].count('reopen IP'), 1)
        self.assertIsNot(first_ip, self.job.ip)
        self.assertEqual(self.job.nx.Runner.call_count, 2)

    def test_open_display_marks_assy_and_selected_child_modified_during_load(self):
        self.run_dirty_assembly(self.job.source.parent / '하위' / 'Housing.prt')

    def test_dirty_assy_and_dirty_child_in_same_folder_with_old_ip(self):
        job = self.job
        self.assertEqual(job.ipath.name, 'A_ASSY_i.prt')
        # The two advisory messages from the reported run should not stop saving.
        def outline():
            job.report.warn('개구부가 좁거나 불명확합니다. 승인 전 바닥과 개방 방향을 확인하세요.')
            job.report.warn('본체 최외곽 안에 포함된 장착부 후보 3개는 별도로 돌출시키지 않았습니다.')
            return job.grid, 'Box + Foot'
        job.nx.Runner.return_value.rebuild.side_effect = outline
        self.run_dirty_assembly(job.source.parent / 'Housing.prt')
        self.assertEqual(job.final.name, 'A_ASSY_i_thermal.fem')

    def run_dirty_assembly(self, child_path):
        job = self.job
        child_path.parent.mkdir(exist_ok=True)
        child_path.write_bytes(b'original child')
        child = job.document(42, str(child_path))
        job.original.Tag = 11
        child.Bodies = [job.original]
        job.master.Bodies = []
        occurrence = NS(Tag=10, IsOccurrence=True, Prototype=job.original)
        comp = NS(Tag=43, DisplayName='Housing', Prototype=child, IsSuppressed=False,
                  GetChildren=lambda: [], FindOccurrence=lambda body: occurrence)
        job.master.ComponentAssembly.RootComponent = NS(GetChildren=lambda: [comp])
        job.ipath.write_bytes(b'previous IP')
        for doc in (job.master, child):
            for method in ('Save', 'SaveAs', 'Close'):
                setattr(doc, method, self.watched('changed input', getattr(doc, method)))

        def open_modified(path):
            part, status = self.open_display(path)
            if Path(path) == job.source:
                job.parts.append(child)
                part.IsModified = child.IsModified = True
            return part, status

        job.parts.OpenDisplay = open_modified
        self.assertEqual(self.execute(), 'ok')
        self.assert_scope(('open ASSY', 'fully loaded', 'choose', 'save IP', 'reopen IP', 'save FEM'))
        self.assertNotIn('changed input', [event for event, _ in self.events])
        self.assertIs(job.nx.Runner.call_args.args[3][0], occurrence)
        self.assertIs(job.fem.AssociatedCadPart, job.ip)
        self.assertIs(job.ip.ComponentAssembly.RootComponent.GetChildren()[0].Prototype, job.master)
        job.uf.Sf.IdealizedPartAskMasterPart.assert_any_call(job.ip.Tag)
        job.save_as.assert_not_called()
        job.uf.Sf.CreateFem.assert_called_once()
        job.seed.Save.assert_not_called()
        job.parts.NewDisplay.assert_not_called()
        for doc in (job.master, child):
            self.assertTrue(doc.IsModified)
            self.assertIn(doc, job.parts)
        self.assertEqual(job.source.read_bytes(), b'master')
        self.assertEqual(child_path.read_bytes(), b'original child')
        self.assertEqual(job.ipath.read_bytes(), b'cad')
        self.assertEqual(job.final.read_bytes(), b'fem')

    def test_reopen_error_keeps_folder_through_cleanup_and_restores_options(self):
        def fail(path):
            self.record('failed reopen')
            raise RuntimeError('NX reopen error')
        self.job.parts.OpenBaseDisplay = fail
        with self.assertRaisesRegex(RuntimeError, 'NX reopen error'):
            self.execute()
        self.assert_scope(('open ASSY', 'choose', 'new FEM', 'failed reopen', 'close IP'))
        self.assertTrue(Path(self.job.nx._failed_fem(str(self.job.final))).is_file())

    def test_outside_part_is_not_substituted_for_missing_local_member(self):
        master=self.job.master
        bad=Path(self.folder).parent/'archive'/'foreign.prt'
        c=NS(Tag=451,DisplayName='outer',Prototype=NS(FullPath=str(bad),IsFullyLoaded=True),
             GetChildren=lambda:[],IsSuppressed=False)
        master.ComponentAssembly.RootComponent=NS(GetChildren=lambda:[c])
        with self.assertRaisesRegex(RuntimeError,'foreign.prt'):
            self.execute()
        self.assertFalse(self.job.ipath.exists())
        self.assertFalse(self.job.final.exists())

    def test_log_saved_next_to_assy_with_first_cause_and_no_overwrite(self):
        nx=self.job.nx
        report=self.job.report
        report.row('최초 오류','NX 641044 · missing.prt')
        result=dict(state='error',message='NX 1020004')
        log=Path(nx._save_run_log(report,result))
        self.assertEqual(log.parent, self.job.source.parent)
        self.assertIn(log.name, result['message'])
        before=log.read_bytes()
        self.assertIn('NX 641044 · missing.prt', before.decode('utf-8-sig'))
        self.assertIn('NX 1020004', before.decode('utf-8-sig'))
        self.assertNotEqual(log,Path(nx._save_run_log(report,dict(state='ok',message='성공'))))
        self.assertEqual(log.read_bytes(),before)
        self.assertEqual(self.job.source.read_bytes(),b'master')

    def test_log_follows_new_assy_after_reset_and_cancel_writes_nothing(self):
        other=self.job.source.parent/'C'/'새 조립품.prt'
        other.parent.mkdir()
        report=self.job.report
        report.restart(str(other))
        nx=self.job.nx
        self.assertIsNone(nx._save_run_log(report,dict(state='cancel')))
        self.assertFalse(list(other.parent.iterdir()))
        log=Path(nx._save_run_log(report,dict(state='error',message='실패')))
        self.assertEqual(log.parent,other.parent)
        self.assertTrue(log.name.startswith('새 조립품_NX_Module_'))

    def test_reset_at_selection_restores_prior_options(self):
        def reset(*args):
            self.record('reset')
            raise self.job.nx.ResetRequested()
        self.job.viewer.choose.side_effect = reset
        with self.assertRaises(self.job.nx.ResetRequested):
            self.execute()
        self.assert_scope(('open ASSY', 'preview', 'reset'))


if __name__ == '__main__':
    unittest.main()
