"""Exercise a flat A_ASSY.prt + BOX.prt under the same options as the desktop job."""
import importlib.util
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest

from test_uf_references import Options


SOURCE = Path(__file__).resolve().parents[1] / 'source' / 'NX_Module.py'
spec = importlib.util.spec_from_file_location('module_flat', SOURCE)
nx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nx)


class FlatAssembly(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name) / 'A 한글'
        folder.mkdir()
        self.source, self.box = folder / 'A_ASSY.prt', folder / 'BOX.prt'
        for f in (self.source, self.box, folder / 'A_ASSY_i.prt', folder / 'OTHER_BOX.prt'):
            f.write_bytes(b'fixture')
        self.opts = Options(folder.parent / 'old')
        self.opens, self.disposed = [], []
        self.report = nx.ModuleLog('', str(self.source))
        self.visible = []
        self.root = NS(Tag=100, GetChildren=lambda: list(self.visible))
        self.master = NS(Tag=1, FullPath=str(self.source), IsFullyLoaded=True, IsModified=False,
                         ComponentAssembly=NS(RootComponent=self.root), Bodies=[], Close=self.close)
        self.body = NS(Tag=21, Name='Body', IsSolidBody=True)
        self.proto = NS(Tag=2, FullPath=str(self.box), IsFullyLoaded=True, IsModified=False,
                        Bodies=[self.body], ComponentAssembly=NS(RootComponent=None))
        self.components = {}
        self.add_occurrence(11)
        self.visible.append(self.components[11])
        self.uf = NS(Assem=NS(
            AskInstOfPartOcc=lambda tag: tag + 1000,
            AskPartNameOfChild=lambda inst: r'Z:\old\box.PRT',
            AskRootPartOcc=lambda tag: self.root.Tag if tag == 1 else 0,
            AskPartOccChildren=lambda parent: ((len(self.components), tuple(self.components))
                                               if parent == self.root.Tag else (0, ())),
            CycleInstOfPart=self.cycle,
            AskSuppressState=lambda inst: self.components[inst - 1000].IsSuppressed))
        nx.NXOpen = NS(
            LoadOptions=NS(LoadMethod=NS(SearchDirectories='search', FromDirectory='directory',
                                         AsSaved='saved'),
                           LoadComponents=NS(NotSet=0, All=1), LoadOption=NS(FullyLoad='full')),
            Assemblies=NS(ComponentAssembly=NS(OpenOption=NS(ComponentOnly='one'))),
            BasePart=NS(CloseWholeTree=NS(FalseValue=False), CloseModified=NS(CloseModified=0)),
            TaggedObjectManager=NS(GetTaggedObject=self.components.get))
        class Parts(list):
            Work = None
        self.parts = Parts()
        self.parts.LoadOptions = self.opts
        self.parts.OpenDisplay = self.parts.OpenBaseDisplay = self.display
        self.parts.OpenBase = self.open_base
        self.parts.EnsurePartsLoadedFully = lambda parts, deep: None
        self.session = NS(Parts=self.parts)

    def cycle(self, tag, previous):
        if tag != 1:
            return 0
        tags = [0] + [1000 + t for t in self.components] + [0]
        return tags[tags.index(previous) + 1]

    def add_occurrence(self, tag, suppressed=False):
        comp = NS(Tag=tag, IsSuppressed=suppressed, DisplayName='배치 %s' % tag,
                  Prototype=None, GetChildren=lambda: [])
        comp.FindOccurrence = lambda body: NS(Tag=tag + 100, IsOccurrence=True,
                                              Prototype=body, OwningComponent=comp)
        self.components[tag] = comp

    def status(self, codes=(641044,)):
        return NS(NumberUnloadedParts=len(codes), GetPartName=lambda i: r'Z:\old\box.PRT',
                  GetStatus=lambda i: codes[i], GetStatusDescription=lambda i: 'NX diagnostic',
                  Dispose=lambda: self.disposed.append(codes))

    def record(self, path):
        self.assertFalse(self.opts.AbortOnFailure or self.opts.AllowSubstitution)
        self.assertEqual(self.opts.PartLoadOption, 'full')
        self.opens.append((Path(path), self.opts.ComponentLoadMethod, self.opts.ComponentsToLoad))

    def display(self, path):
        self.record(path)
        self.assertEqual(Path(path), self.source)
        self.assertNotIn(self.master, self.parts)
        self.parts.append(self.master)
        self.parts.Work = self.master
        if self.opts.ComponentsToLoad == 1 and self.proto not in self.parts:
            self.parts.append(self.proto)
        if self.proto in self.parts:
            for c in self.components.values():
                if not c.IsSuppressed:
                    c.Prototype = self.proto
        return self.master, None

    def open_base(self, path):
        self.record(path)
        self.assertEqual(Path(path), self.box, 'Only the referenced PRT may be opened')
        self.assertNotIn(self.proto, self.parts)
        self.parts.append(self.proto)
        return self.proto, None

    def close(self, *args):
        self.parts.remove(self.master)
        self.parts.Work = None

    def load(self):
        before = self.opts.snapshot()
        try:
            with nx._input_references(self.session, self.uf, str(self.source), self.report):
                master = nx.open_design(self.session, str(self.source), self.report)
                self.assertIs(master, self.master)
                self.assertIs(master, self.parts.Work)
                if self.report.reference_mode == '검색 폴더':
                    self.assertEqual(self.opts.ComponentLoadMethod, 'search')
                    self.assertEqual(self.opts.directories, ([str(self.source.parent)], [False]))
                return nx.box_candidates(self.uf, master, NS(), self.report)
        finally:
            self.assertEqual(self.opts.snapshot(), before)
            self.assertEqual(self.source.read_bytes(), b'fixture')
            self.assertEqual(self.box.read_bytes(), b'fixture')

    def batch_status(self, names, code=641044):
        return NS(NumberUnloadedParts=len(names), GetPartName=lambda i: 'Z:/old/'+names[i],
                  GetStatus=lambda i: code,
                  GetStatusDescription=lambda i: 'Failed to find file using current search options, part left unloaded',
                  Dispose=lambda: None)

    def test_twenty_names_rebind_only_after_clean_master_reopen(self):
        names=['BOX.PRT']+['CHILD%02d.prt'%i for i in range(19)]
        docs=[self.proto]
        for i,name in enumerate(names[1:],1):
            path=self.source.parent/name
            path.write_bytes(b'fixture')
            self.add_occurrence(11+i)
            docs.append(NS(Tag=200+i,FullPath=str(path),IsFullyLoaded=True,Bodies=[],
                           ComponentAssembly=NS(RootComponent=None)))
        self.uf.Assem.AskPartNameOfChild=lambda inst: names[inst-1011]
        def display(path):
            self.record(path)
            self.parts.append(self.master)
            self.parts.Work=self.master
            if all(doc in self.parts for doc in docs):
                for i,doc in enumerate(docs):
                    self.components[11+i].Prototype=doc
                return self.master,None
            return self.master,self.batch_status(names)
        def member(path):
            self.record(path)
            obj,=[doc for doc in docs if doc.FullPath==path]
            self.parts.append(obj)
            return obj,None
        self.parts.OpenBase=member
        self.parts.OpenDisplay=self.parts.OpenBaseDisplay=display
        self.parts.EnsurePartsLoadedFully=lambda *args: self.batch_status(names) if self.components[11].Prototype is None else None
        self.assertEqual(len(self.load()),1)
        self.assertEqual(sum(p==self.source for p,_,_ in self.opens),2)
        self.assertEqual(len(self.opens),22)
        self.assertEqual(len(self.report.load_missing),20)
        self.assertFalse(self.report.unresolved)

    def test_twenty_old_path_messages_require_bound_files(self):
        names=['BOX.PRT']*20
        self.parts.EnsurePartsLoadedFully=lambda *args: self.batch_status(names,999)
        self.assertEqual(len(self.load()),1)
        self.assertFalse(self.report.unresolved)

    def test_missing_siblings_do_not_hide_verified_box(self):
        names=['LOST%02d.prt'%i for i in range(20)]
        self.add_occurrence(12)
        self.uf.Assem.AskPartNameOfChild=lambda inst: names[0] if inst==1012 else 'BOX.prt'
        def display(path):
            self.display(path)
            self.components[12].Prototype=None
            return self.master,self.batch_status(names)
        self.parts.OpenDisplay=self.parts.OpenBaseDisplay=display
        self.parts.EnsurePartsLoadedFully=lambda *args: self.batch_status(names)
        self.assertEqual([row['comp'].Tag for row in self.load()],[11])
        self.assertEqual(len(self.report.unresolved),20)
        self.assertIn('20종',self.report.warnings[-1])

    def test_no_valid_placement_does_not_bypass_missing_parts(self):
        self.components[11].FindOccurrence=lambda b: None
        self.parts.EnsurePartsLoadedFully=lambda *args: self.batch_status(['LOST.prt']*20)
        with self.assertRaisesRegex(RuntimeError,'(?i)lost.prt'):
            self.load()
        self.assertFalse(self.report.unresolved)

    def test_unresolved_nxobject_never_enters_preview(self):
        names=['LOST%02d.prt'%i for i in range(20)]
        self.add_occurrence(12)
        self.uf.Assem.AskPartNameOfChild=lambda inst: names[0] if inst==1012 else 'BOX.prt'
        proxy=type('NXObject',(),{'Tag':888})()
        def display(path):
            self.display(path)
            self.components[12].Prototype=proxy
            return self.master,self.batch_status(names)
        self.parts.OpenDisplay=self.parts.OpenBaseDisplay=display
        self.parts.EnsurePartsLoadedFully=lambda *args: self.batch_status(names)
        rows=self.load()
        self.assertEqual(len(self.report.unresolved),20)
        self.assertEqual([r['comp'].Tag for r in rows],[11])
        seen=[]
        def capture(master,uf,occ,report):
            seen.append(occ.OwningComponent.Tag)
            return dict(triangles=1,data=b'xyz',bounds=[0,0,0,1,1,1])
        self.addCleanup(setattr,nx,'_occurrence_mesh',nx._occurrence_mesh)
        nx._occurrence_mesh=capture
        view=NS(report=self.report,meta=dict(groups=[],candidates=[],omitted=[]),item={},
                book=NS(draft=lambda item:None,original_ready=True,problem=''),event=lambda name:None)
        nx.LiveReview.before(view,self.session,self.master,self.uf,rows)
        self.assertEqual(seen,[11])
        self.assertEqual(view.meta['candidates'][0]['ids'],[0])

    def test_proxy_is_resolved_by_same_tag_in_session(self):
        def display(path):
            self.display(path)
            self.components[11].Prototype=NS(Tag=self.proto.Tag)
            return self.master,None
        self.parts.OpenDisplay=self.parts.OpenBaseDisplay=display
        rows=self.load()
        self.assertIs(rows[0]['bodies'][0],self.body)
        self.assertFalse(self.report.unresolved)

    def test_unreadable_sibling_with_loaded_flag(self):
        self.add_occurrence(12)
        lost=self.source.parent/'LOST.prt'
        lost.touch()
        self.uf.Assem.AskPartNameOfChild=lambda inst: 'LOST.prt' if inst==1012 else 'BOX.prt'
        proxy=NS(Tag=333,FullPath=str(lost),IsFullyLoaded=True)
        def display(path):
            self.display(path)
            if proxy not in self.parts:
                self.parts.append(proxy)
            self.components[12].Prototype=proxy
            return self.master,self.batch_status(['LOST.prt'])
        self.parts.OpenDisplay=self.parts.OpenBaseDisplay=display
        self.parts.EnsurePartsLoadedFully=lambda *args:self.batch_status(['LOST.prt'])
        self.assertEqual([r['comp'].Tag for r in self.load()],[11])
        self.assertTrue(self.report.warnings)

    def test_full_load_first_with_decoys_and_old_idealized_part(self):
        rows = self.load()
        self.assertEqual(self.opens, [(self.source, 'search', 1)])
        self.assertEqual([r['comp'].Tag for r in rows], [11])
        self.assertIs(rows[0]['bodies'][0], self.body)

    def test_directory_retry_after_open_exception(self):
        def display(path):
            if self.opts.ComponentLoadMethod == 'search':
                self.record(path)
                raise RuntimeError('File not found')
            return self.display(path)
        self.parts.OpenDisplay = display
        self.load()
        self.assertEqual(self.opens, [(self.source, 'search', 1), (self.source, 'directory', 1)])

    def test_directory_when_nx_rejects_search_list(self):
        def reject(*args):
            raise RuntimeError('search directories unavailable')
        self.opts.SetSearchDirectories = reject
        self.load()
        self.assertEqual(self.opens, [(self.source, 'directory', 1)])

    def test_status_without_master_recovers_named_local_child(self):
        def display(path):
            if self.proto not in self.parts:
                self.record(path)
                return None, self.status()
            return self.display(path)
        self.parts.OpenDisplay = self.parts.OpenBaseDisplay = display
        self.load()
        self.assertEqual(self.opens, [(p, 'search', 1) for p in (self.source, self.box, self.source)])
        self.assertEqual(self.disposed, [(641044,)])

    def test_missing_exception_points_to_old_path_without_load_status(self):
        def display(path):
            if self.proto not in self.parts:
                self.record(path)
                raise RuntimeError(r'이전 경로 "Z:\옛 폴더\Box.PRT" 파일을 찾을 수 없습니다.')
            return self.display(path)
        self.parts.OpenDisplay = self.parts.OpenBaseDisplay = display
        self.load()
        self.assertEqual(self.opens, [(p, 'search', 1) for p in (self.source, self.box, self.source)])

    def test_ambiguous_suffix_does_not_open_unrelated_box(self):
        def display(path):
            self.record(path)
            raise RuntimeError(r'File not found: Z:\old\EXTRA BOX.prt')
        self.parts.OpenDisplay = self.parts.OpenBaseDisplay = display
        with self.assertRaisesRegex(RuntimeError, 'EXTRA BOX.prt'):
            self.load()
        self.assertTrue(all(p == self.source for p,_,_ in self.opens))

    def test_status_with_geometry_failure_is_not_retried(self):
        self.parts.OpenDisplay = lambda path: (None, self.status((641044, 7)))
        with self.assertRaisesRegex(RuntimeError, 'NX 7'):
            self.load()
        self.assertEqual(self.disposed, [(641044, 7)])
        self.assertFalse(self.parts)

    def test_uf_tree_preserves_multiple_placements_and_preview(self):
        self.add_occurrence(12)
        self.add_occurrence(13, suppressed=True)
        # Only the first placement is returned by GetChildren.
        rows = self.load()
        self.assertEqual([r['comp'].Tag for r in rows], [11, 12])
        seen = []
        def capture(master, uf, occ, report):
            seen.append((occ.Tag, occ.OwningComponent.Tag))
            return dict(triangles=1, data=b'xyz', bounds=[0, 0, 0, 1, 1, 1])
        original = nx._occurrence_mesh
        self.addCleanup(setattr, nx, '_occurrence_mesh', original)
        nx._occurrence_mesh = capture
        view = NS(report=self.report, meta=dict(groups=[], candidates=[], omitted=[]), item={},
                  book=NS(draft=lambda item: None, original_ready=True, problem=''),
                  event=lambda name: None)
        nx.LiveReview.before(view, self.session, self.master, self.uf, rows)
        self.assertEqual(seen, [(111, 11), (112, 12)])
        self.assertEqual([c['ids'] for c in view.meta['candidates']], [[0], [1]])

    def test_uf_occurrences_with_missing_managed_root(self):
        self.master.ComponentAssembly.RootComponent = None
        self.assertIs(self.load()[0]['comp'], self.components[11])

    def test_uf_instance_mapping_uses_parent_and_correct_tag(self):
        self.visible.clear()
        del self.uf.Assem.AskPartOccChildren
        self.uf.Assem.AskPartOccOfInst = lambda parent, inst: 11 if (parent, inst) == (100, 1011) else 0
        self.assertIs(self.load()[0]['comp'], self.components[11])

    def test_loose_file_without_real_placement_is_rejected(self):
        self.visible.clear()
        self.uf.Assem.AskPartOccChildren = lambda t: (0, ())
        with self.assertRaisesRegex(RuntimeError, '(?i)box.prt'):
            self.load()

    def test_wrong_owner_cannot_stand_in_for_correct_placement(self):
        row = self.load()[0]
        row['comp'].FindOccurrence = lambda b: NS(Prototype=b, IsOccurrence=True,
                                                 OwningComponent=NS(Tag=91))
        with self.assertRaisesRegex(RuntimeError, '배치 위치'):
            nx.find_occurrence(self.session, self.uf, row['comp'], self.body)


if __name__ == '__main__':
    unittest.main()
