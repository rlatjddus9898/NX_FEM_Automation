"""Reproduce the NX 1020004 registration race during assembly lookup."""
import importlib.util
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'source' / 'NX_Module.py'
spec = importlib.util.spec_from_file_location('module_reopen', SOURCE)
nx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nx)
nx.NXOpen = NS(
    LoadOptions=NS(LoadMethod=NS(SearchDirectories='search', AsSaved='saved'),
                   LoadComponents=NS(NotSet=0, All=1), LoadOption=NS(FullyLoad='full')),
    BasePart=NS(CloseWholeTree=NS(FalseValue=False), CloseModified=NS(CloseModified=0)))


class NXError(RuntimeError):
    def __init__(self, code):
        super().__init__('File already exists' if code == 1020004 else 'File not found')
        self.ErrorCode = code


class Parts(list):
    """An NX session that can retain a master after an incomplete child load."""
    def __init__(self, source, child):
        super().__init__()
        self.source, self.child = source, child
        self.calls, self.closed, self.loads = [], [], []
        self.initial_error = None
        self.fail_first_load = False
        self.opts = self.LoadOptions = NS(
            AllowSubstitution=True, AbortOnFailure=True, ComponentLoadMethod='saved',
            ComponentsToLoad='previous', PartLoadOption='partial', directories=([], []))
        self.opts.GetSearchDirectories = lambda: self.opts.directories
        self.opts.SetSearchDirectories = lambda paths, deep: setattr(self.opts, 'directories', (paths, deep))
        self.user = self.add(10, source.parent / '사용자.prt', modified=True)
        self.Work = self.user
        self.occ = NS(Tag=20, DisplayName=child.stem, IsSuppressed=False,
                      Prototype=None, GetChildren=lambda: [])

    def add(self, tag, path, modified=False):
        doc = NS(Tag=tag, FullPath=str(path), IsModified=modified,
                 IsFullyLoaded=True, Close=lambda *args: self.closed.append(tag))
        self.append(doc)
        return doc

    def register_master(self):
        self.master = self.add(11, self.source)
        self.master.ComponentAssembly = NS(RootComponent=NS(GetChildren=lambda: [self.occ]))
        return self.master

    def SetDisplay(self, part, *args):
        self.Work = part

    def OpenDisplay(self, path):
        self.calls.append(path)
        if any(Path(p.FullPath).name.casefold() == Path(path).name.casefold() for p in self):
            raise NXError(1020004)
        doc = self.register_master()
        if self.initial_error:
            # NX has registered the document but has not made it Work yet.
            raise NXError(self.initial_error)
        self.Work = doc
        return doc, None

    OpenBaseDisplay = OpenDisplay

    def EnsurePartsLoadedFully(self, parts, deep):
        self.loads.append((parts[0].Tag, deep))
        if self.fail_first_load and len(self.loads) == 1:
            # NX restores the previous work part but Close leaves the
            # partly opened assembly in its part collection.
            self.Work = self.user
            raise NXError(641044)
        if self.occ.Prototype is None:
            self.occ.Prototype = self.add(12, self.child)


class TestDuplicateOpen(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name) / 'A'
        folder.mkdir()
        self.source, self.child = folder / 'A_ASSY.prt', folder / 'BOX.prt'
        self.source.write_bytes(b'original assembly')
        self.child.write_bytes(b'original box')
        self.parts = Parts(self.source, self.child)
        self.report = nx.ModuleLog('', str(self.source))

    def load(self):
        before = dict(vars(self.parts.LoadOptions))
        try:
            return nx.open_design(NS(Parts=self.parts), str(self.source), self.report)
        finally:
            self.assertEqual(vars(self.parts.LoadOptions), before)
            self.assertNotIn(self.parts.user.Tag, self.parts.closed)
            self.assertTrue(self.parts.user.IsModified)
            self.assertEqual(self.source.read_bytes(), b'original assembly')
            self.assertEqual(self.child.read_bytes(), b'original box')

    def assert_recovered(self):
        result = self.load()
        self.assertIs(result, self.parts.master)
        self.assertIs(self.parts.Work, result)
        self.assertEqual(self.parts.calls, [str(self.source)])
        self.assertIn((result.Tag, True), self.parts.loads)
        self.assertTrue(self.parts.occ.Prototype.IsFullyLoaded)
        self.assertEqual(self.parts.occ.Prototype.FullPath, str(self.child))

    def test_parent_only_retry_reuses_retained_part_after_missing_reference(self):
        self.report.uf = NS(Assem=NS(AskComponentData=lambda tag: (str(self.child),)))
        self.parts.fail_first_load = True
        self.assert_recovered()
        self.assertGreaterEqual(len(self.parts.loads), 2)

    def test_missing_child_exception_registers_part_before_structure_retry(self):
        self.parts.initial_error = 641044
        self.assert_recovered()

    def test_file_exists_exception_requires_exact_registered_path(self):
        self.parts.initial_error = 1020004
        self.assert_recovered()

    def test_same_name_different_folder_cannot_be_reused_or_closed(self):
        other = self.source.parent.parent / 'archive' / self.source.name
        other.parent.mkdir()
        other.write_bytes(b'another assembly')
        self.parts.add(42, other, modified=True)
        with self.assertRaises(RuntimeError) as error:
            self.load()
        for path in (self.source, other):
            self.assertIn(str(path), str(error.exception))
        self.assertEqual(self.parts.closed, [])
        self.assertIs(self.parts.Work, self.parts.user)
        self.assertFalse(self.parts.loads)

    def test_initial_registration_is_not_proof_of_successful_reference_loading(self):
        self.parts.initial_error = 1020004

        def bad_reference(*args):
            raise RuntimeError('Child geometry invalid')
        self.parts.EnsurePartsLoadedFully = bad_reference
        with self.assertRaisesRegex(RuntimeError, 'Child geometry invalid'):
            self.load()
        self.assertIsNone(self.parts.occ.Prototype)

    def mark_master_on_open(self):
        original = self.parts.register_master

        def register_changed():
            part = original()
            part.IsModified = True
            part.Save = part.SaveAs = lambda *args: self.fail('input was saved')
            return part
        self.parts.register_master = register_changed

    def test_open_display_returns_modified_master_at_first_open(self):
        self.mark_master_on_open()
        self.assert_recovered()
        self.assertFalse(self.parts.closed)
        self.assertTrue(self.parts.master.IsModified)
        self.assertTrue(any('미저장 변경 유지' in row and str(self.source) in row
                            for row in self.report.journal))

    def test_modified_document_registered_during_retry_is_protected(self):
        self.mark_master_on_open()
        self.parts.initial_error = 641044
        self.assert_recovered()
        self.assertFalse(self.parts.closed)
        self.assertTrue(self.parts.master.IsModified)

    def test_modified_master_never_closed_on_fatal_load_error(self):
        self.mark_master_on_open()
        def damaged(*args):
            raise RuntimeError('Child geometry invalid')
        self.parts.EnsurePartsLoadedFully = damaged
        with self.assertRaisesRegex(RuntimeError, 'Child geometry invalid'):
            self.load()
        self.assertTrue(self.parts.master.IsModified)
        self.assertFalse(self.parts.closed)

    def test_modified_master_and_child_can_supply_current_box_geometry(self):
        master = self.parts.register_master()
        master.IsModified = True
        master.Bodies = []
        child = self.parts.add(12, self.child, modified=True)
        child.Bodies = [NS(Tag=31, IsSolidBody=True, Name='BOX')]
        child.Save = master.Save = child.SaveAs = master.SaveAs = lambda *args: self.fail('input was saved')
        self.parts.occ.Prototype = child
        self.report.uf = NS(Assem=NS(AskComponentData=lambda tag: (str(self.child),)))
        self.parts.OpenBase = lambda *args: self.fail('same child reopened')
        self.assertIs(self.load(), master)
        rows = nx.box_candidates(self.report.uf, master, NS(), self.report)
        self.assertEqual(len(rows), 1)
        self.assertIs(rows[0]['bodies'][0], child.Bodies[0])
        self.assertTrue(child.IsModified and master.IsModified)
        self.assertFalse(self.parts.closed or self.parts.calls)
        self.assertTrue(any('미저장 변경 유지' in row and str(self.child) in row
                            for row in self.report.journal))
        child.IsFullyLoaded = False
        with self.assertRaisesRegex(RuntimeError, '완전 로드'):
            nx.box_candidates(self.report.uf, master, NS(), self.report)

    def test_only_find_object_sees_the_loaded_part(self):
        part=self.parts.register_master()
        self.parts.remove(part)
        self.parts.FindObject=lambda name:part if name==self.source.name else None
        self.assertIs(self.load(),part)
        self.assertFalse(self.parts.calls or self.parts.closed)
        self.assertIs(self.parts.Work,part)
        self.assertEqual(self.parts.loads,[(11,True)])

    def test_duplicate_without_registration_cannot_be_treated_as_success(self):
        def duplicate(path):
            raise NXError(1020004)
        self.parts.OpenDisplay=duplicate
        with self.assertRaisesRegex(RuntimeError,'1020004') as conflict:
            self.load()
        self.assertIn(str(self.source),str(conflict.exception))
        self.assertFalse(self.parts.loads or self.parts.closed)

    def test_duplicate_in_load_status_is_disposed_and_rechecked(self):
        disposed=[]
        def register(path):
            self.parts.calls.append(path)
            part=self.parts.register_master()
            return part,NS(NumberUnloadedParts=1,GetPartName=lambda i:path,
                           GetStatus=lambda i:1020004,
                           GetStatusDescription=lambda i:'File already exists',
                           Dispose=lambda:disposed.append(True))
        self.parts.OpenDisplay=register
        self.assert_recovered()
        self.assertEqual(disposed,[True])

    def test_first_lookup_failure_is_reported_if_retry_hits_unresolved_duplicate(self):
        self.parts.LoadOptions.ComponentsToLoad='previous'
        def try_open(path):
            self.parts.calls.append(path)
            if len(self.parts.calls)==1:
                return None,NS(NumberUnloadedParts=1,GetPartName=lambda i:'FIRST_MISSING.prt',
                               GetStatus=lambda i:641044,GetStatusDescription=lambda i:'File not found',
                               Dispose=lambda:None)
            raise NXError(1020004)
        self.parts.OpenDisplay=try_open
        with self.assertRaisesRegex(RuntimeError,'1020004') as error:
            self.load()
        self.assertIn('FIRST_MISSING.prt',str(error.exception))

    def test_loaded_child_after_sibling_auto_load_is_reused(self):
        second=self.source.with_name('BRACKET.prt')
        second.touch()
        self.report.uf=NS(Assem=NS(AskComponentData=lambda tag:
                                  (str(self.child if tag==20 else second),)))
        master=self.parts.register_master()
        other=NS(Tag=21,IsSuppressed=False,Prototype=None,GetChildren=lambda:[])
        master.ComponentAssembly.RootComponent.GetChildren=lambda:[self.parts.occ,other]
        calls=[]
        def auto_load(path):
            calls.append(path)
            if path!=str(self.child):
                raise NXError(1020004)
            self.parts.occ.Prototype=self.parts.add(12,self.child)
            other.Prototype=self.parts.add(13,second)
            return self.parts.occ.Prototype,None
        self.parts.OpenBase=auto_load
        self.assertIs(self.load(),master)
        self.assertEqual(calls,[str(self.child)])
        self.assertFalse(self.parts.calls)

    def test_active_workflow_keeps_master_registered_through_repair(self):
        uf=NS(Assem=NS(AskComponentData=lambda t:(str(self.child),)))
        self.parts.fail_first_load=True
        prior=dict(vars(self.parts.LoadOptions))
        session=NS(Parts=self.parts)
        with nx._input_references(session,uf,str(self.source),self.report):
            self.assert_recovered()
            self.assertGreaterEqual(len(self.parts.loads),2)
            self.assertFalse(self.parts.closed)
            self.assertEqual(self.parts.opts.directories,([str(self.source.parent)],[False]))
        self.assertEqual(prior,vars(self.parts.LoadOptions))

    def test_failed_open_uses_uf_if_session_enumeration_misses_part(self):
        master=self.parts.register_master()
        self.parts.remove(master)
        def duplicate(path):
            self.parts.calls.append(path)
            raise NXError(1020004)
        self.parts.OpenDisplay=duplicate
        self.report.uf=NS(Part=NS(AskPartTag=lambda path:master.Tag))
        nx.NXOpen.TaggedObjectManager=NS(GetTaggedObject=lambda tag:master)
        self.addCleanup(delattr,nx.NXOpen,'TaggedObjectManager')
        self.assert_recovered()

    def test_unrelated_fatal_status_survives_master_recovery(self):
        def duplicate(path):
            part=self.parts.register_master()
            return part,NS(NumberUnloadedParts=2,GetPartName=lambda i:[path,str(self.child)][i],
                           GetStatus=lambda i:[1020004,7][i],
                           GetStatusDescription=lambda i:['File already exists','Damaged geometry'][i],
                           Dispose=lambda:None)
        self.parts.OpenDisplay=duplicate
        with self.assertRaisesRegex(RuntimeError,'Damaged geometry'):
            self.load()

    def test_existing_modified_master_reused_without_reopen_or_discard(self):
        self.parts.register_master().IsModified = True
        self.assertIs(self.load(), self.parts.master)
        self.assertTrue(self.parts.master.IsModified)
        self.assertEqual(self.parts.loads, [(11,True)])
        self.assertFalse(self.parts.calls or self.parts.closed)


if __name__ == '__main__':
    unittest.main()
