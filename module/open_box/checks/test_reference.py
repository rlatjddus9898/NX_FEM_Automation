"""Run the shipped journal's reference lookup with fake NX objects. No NX needed."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS

MODULE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE / 'tools'))
from build import FILENAME, journal, packed_source

source = journal((MODULE / FILENAME).read_bytes())
if source != packed_source():
    raise RuntimeError('Unexpected embedded journal')
nx = ModuleType('NX_Module_37')
exec(compile(source, 'NX_Module_37.py', 'exec'), nx.__dict__)
nx.NXOpen = NS(
    LoadOptions=NS(LoadMethod=NS(SearchDirectories='search', AsSaved='saved'),
                   LoadComponents=NS(All='all'), LoadOption=NS(FullyLoad='full')),
    BasePart=NS(CloseWholeTree=NS(FalseValue=False), CloseModified=NS(CloseModified=0)))


class Options:
    AllowSubstitution = True
    ComponentsToLoad = 'some'
    PartLoadOption = 'partial'
    ComponentLoadMethod = 'original'
    folders = (['library'], [True])
    reject_first = False

    def GetSearchDirectories(self):
        return self.folders

    def SetSearchDirectories(self, dirs, flags):
        self.folders = (dirs, flags)
        if self.reject_first:
            self.reject_first = False
            raise RuntimeError('Option unavailable')

    def state(self):
        return (self.ComponentLoadMethod, self.folders, self.AllowSubstitution,
                self.ComponentsToLoad, self.PartLoadOption)


def status(code):
    if code:
        return NS(NumberUnloadedParts=1, GetPartName=lambda i: 'box.prt',
                  GetStatus=lambda i: code, GetStatusDescription=lambda i: 'error',
                  Dispose=lambda: None)


class Parts:
    Work = None

    def __init__(self):
        self.LoadOptions = Options()
        self.seen, self.closed, self.failures = [], [], {}

    def observe(self, stage):
        self.seen.append((stage,) + self.LoadOptions.state())
        return status(self.failures.get((stage, self.LoadOptions.ComponentLoadMethod)))

    def OpenDisplay(self, path):
        # This double models completed closes. test_duplicate_open also
        # covers NX retaining the document despite a successful Close call.
        def close(*args):
            self.closed.append(path)
            self.Work = None
        self.Work = NS(Tag=1, FullPath=path, IsFullyLoaded=True, IsModified=False, Close=close)
        return self.Work, self.observe('open')

    def EnsurePartsLoadedFully(self, parts, deep):
        return self.observe('load')


class TestReferences(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name) / '입력 자료.v2'
        folder.mkdir()
        self.src = folder / 'MODULE_ASSY.PRT'
        self.src.write_bytes(b'fixture')
        self.parts = Parts()
        self.opts = self.parts.LoadOptions
        self.before = self.opts.state()

    def open(self, path=None):
        try:
            return nx.open_design(NS(Parts=self.parts), str(path or self.src),
                                  NS(row=lambda *args: None))
        finally:
            self.assertEqual(self.before, self.opts.state())

    def test_first_search_and_outputs(self):
        source, ip, fem = nx.filenames(str(self.src))
        self.assertEqual(ip, str(self.src.with_name('MODULE_ASSY_i.prt')))
        self.assertEqual(fem, str(self.src.with_name('MODULE_ASSY_i_thermal.fem')))
        Path(ip).write_bytes(b'existing')
        for path in (source, ip):
            self.assertEqual(path, self.open(path).FullPath)
            self.assertEqual(self.parts.seen[-2:], [
                (s, 'search', ([str(self.src.parent), 'library'], [False, True]),
                 False, 'all', 'full') for s in ('open', 'load')])

    def test_existing_search_order_and_recursive_flags(self):
        self.opts.folders = (['library', str(self.src.parent)], [False, True])
        self.before = self.opts.state()
        self.open()
        self.assertEqual(self.parts.seen[0][2], ([str(self.src.parent), 'library'], [True, False]))

    def test_open_part_is_not_closed_on_retry(self):
        self.parts.Work = NS(Tag=1, FullPath=str(self.src), IsModified=False)
        self.parts.failures['load', 'search'] = 641044
        self.assertIs(self.open(), self.parts.Work)
        self.assertEqual([s[:2] for s in self.parts.seen],
                         [('load', 'search'), ('load', 'original')])
        self.assertFalse(self.parts.closed)

    def test_retries_only_missing(self):
        self.parts.failures['open', 'search'] = 641044
        self.parts.failures['open', 'original'] = 641044
        self.open()
        self.assertEqual([s[1] for s in self.parts.seen if s[0] == 'open'],
                         ['search', 'original', 'saved'])
        self.assertEqual(self.parts.closed, [str(self.src)] * 2)

    def test_mutating_option_failure_restores_then_falls_back(self):
        self.opts.reject_first = True
        self.open()
        self.assertEqual(self.parts.seen[0][1:3], self.before[:2])
        self.assertFalse(self.parts.seen[0][3])

    def test_unrelated_failure_stops_and_restores(self):
        self.parts.failures['open', 'search'] = 7
        with self.assertRaisesRegex(RuntimeError, 'NX 7'):
            self.open()
        self.assertEqual(len(self.parts.seen), 1)

    def install_assembly(self, files, override=None):
        """Only members referenced by the mock assembly may be opened."""
        opened = []
        original = self.parts.OpenDisplay
        def open_display(path):
            part, result = original(path)
            search, _ = self.opts.GetSearchDirectories()
            def component(name, children):
                choice = (override or {}).get(name)
                if choice is None:
                    choices = (Path(folder) / name for folder in search)
                    choice = next((p for p in choices if p.is_file()), None)
                proto = NS(FullPath=str(choice), IsFullyLoaded=True) if choice else None
                opened.append(choice)
                return NS(DisplayName=name, Prototype=proto, IsSuppressed=False,
                          GetChildren=lambda: children)
            def tree(rows):
                return [component(name, tree(children)) for name, children in rows]
            items = tree(files) + [NS(IsSuppressed=True, Prototype=None)]
            part.ComponentAssembly = NS(RootComponent=NS(GetChildren=lambda: items))
            return part, result
        self.parts.OpenDisplay = open_display
        return opened

    def test_ppu_pcu_assy_uses_root_then_nested_then_library(self):
        folder = self.src.parent
        src = folder / 'PPU_PCU_ASSY.prt'
        sub = folder / 'PCU 부품' / 'level2'
        sub.mkdir(parents=True)
        legacy = folder.parent / 'old'
        legacy.mkdir()
        self.opts.folders = ([str(legacy)], [False])
        self.before = self.opts.state()
        for p in (src, folder/'BOX.prt', folder/'PCU.prt', sub/'BOX.prt',
                  legacy/'BOX.prt', legacy/'BOARD.PRT', sub/'BOARD.PRT',
                  folder/'unrelated.prt', sub/'ignore_i.prt', legacy/'cable.prt'):
            p.write_bytes(b'fixture')
        opened = self.install_assembly([('BOX.prt', []), ('PCU.prt', [('BOARD.PRT', [])]),
                                        ('cable.prt', [])])
        self.assertEqual(self.open(src).FullPath, str(src))
        self.assertEqual(opened, [folder/'BOX.prt', sub/'BOARD.PRT',
                                  folder/'PCU.prt', legacy/'cable.prt'])
        self.assertEqual(self.parts.seen[0][2][0], [str(folder), str(sub), str(legacy)])
        self.assertEqual([s[0] for s in self.parts.seen], ['open', 'load'])

    def test_wrong_preloaded_part_cannot_replace_local_copy(self):
        local = self.src.parent / 'BOX.prt'
        other = self.src.parent.parent / 'BOX.prt'
        local.touch()
        other.touch()
        self.install_assembly([('BOX.prt', [])], {'BOX.prt': other})
        with self.assertRaisesRegex(RuntimeError, '다른 PRT') as caught:
            self.open()
        for file in (local, other):
            self.assertIn(str(file), str(caught.exception))
            self.assertTrue(file.exists())
        self.assertEqual(self.parts.closed, [str(self.src)])

    def test_referenced_solids_display_actual_prt_names_and_keep_box_first(self):
        def component(tag, filename, name):
            part = NS(FullPath=str(self.src.parent / filename), IsFullyLoaded=True,
                      Tag=tag, Bodies=[NS(IsSolidBody=True, Tag=tag*10, Name='Solid')])
            return NS(DisplayName=name, IsSuppressed=False, Prototype=part, GetChildren=lambda: [])
        children = [component(1,'PCU_COVER.prt','COVER'), component(2,'PPU_BOX.prt','BASE')]
        master = NS(FullPath=str(self.src), IsFullyLoaded=True, Bodies=[],
                    ComponentAssembly=NS(RootComponent=NS(GetChildren=lambda: children)))
        rows = nx.box_candidates(NS(), master, NS(), nx.ModuleLog('', str(self.src)))
        self.assertEqual([r['bodies'][0].Tag for r in rows], [20, 10])
        self.assertIn('PPU_BOX.prt', rows[0]['label'])
        self.assertIn('PCU_COVER.prt', rows[1]['label'])

    def test_ambiguous_nested_names_refused_only_if_referenced(self):
        for name in ('PCU', 'PPU'):
            subdir = self.src.parent / name
            subdir.mkdir()
            (subdir/'BOX.prt').touch()
        self.install_assembly([('BOX.prt', [])])
        with self.assertRaisesRegex(RuntimeError, '여러 하위 폴더'):
            self.open()

    def test_from_directory_is_backup_for_unavailable_search_list(self):
        methods = nx.NXOpen.LoadOptions.LoadMethod
        methods.FromDirectory = 'directory'
        self.addCleanup(delattr, methods, 'FromDirectory')
        self.opts.reject_first = True
        self.open()
        self.assertEqual([s[1] for s in self.parts.seen], ['directory', 'directory'])

    def test_missing_path_mentions_part_and_folder(self):
        self.install_assembly([('missing_housing.prt', [])])
        with self.assertRaisesRegex(RuntimeError, 'missing_housing.prt') as result:
            self.open()
        self.assertIn(str(self.src.parent), str(result.exception))

    def make_partial_tree(self, fail_first=False):
        folder = self.src.parent
        nested = folder/'CAD'/'기구'
        nested.mkdir(parents=True)
        sub, leaf = folder/'SUB.PRT', nested/'case.prt'
        files = [sub, leaf, nested/sub.name, folder/'unrelated.prt', folder/'skip.prt']
        for f in files:
            f.write_bytes(b'fixture')
        cache, opened, bound = {}, [], []
        self.opts.AbortOnFailure = True
        nx.NXOpen.Assemblies = NS(ComponentAssembly=NS(OpenOption=NS(ComponentOnly='one')))
        self.addCleanup(delattr, nx.NXOpen, 'Assemblies')
        kind = nx.NXOpen.LoadOptions.LoadComponents
        setattr(kind, 'None', 0)
        self.addCleanup(delattr, kind, 'None')

        def missing(name):
            r = status(641044)
            r.GetPartName = lambda i: 'Z:\\이전 도면\\' + name
            return r

        def instance(tag, name, children):
            return NS(Tag=tag, DisplayName=name, IsSuppressed=False,
                      Prototype=None, GetChildren=lambda: children)
        child = instance(3, 'case', [])
        parent = instance(2, 'SUB', [child])
        ignored = instance(4, 'skip', [])
        ignored.IsSuppressed = True

        def open_base(path):
            self.assertFalse(self.opts.AbortOnFailure)
            self.assertFalse(self.opts.AllowSubstitution)
            self.assertEqual(self.opts.ComponentsToLoad, 'all')
            path = Path(path)
            opened.append(path)
            proto = NS(FullPath=str(path), IsFullyLoaded=True)
            cache[path.stem.casefold()] = proto
            return proto, missing('CASE.PRT') if path == sub else None

        def bind(option, items):
            self.assertEqual(option, 'one')
            for c in items:
                bound.append(c.Tag)
                c.Prototype = cache[c.DisplayName.casefold()]
            return None, ['success'] * len(items)

        original = self.parts.OpenDisplay
        def display(path):
            if fail_first and self.opts.ComponentsToLoad == 'all':
                raise RuntimeError('Failed to find file using current search options')
            p, result = original(path)
            root = NS(GetChildren=lambda: [parent, ignored])
            p.ComponentAssembly = NS(RootComponent=root, OpenComponents=bind)
            return p, None if fail_first else missing('sub.prt')

        self.parts.OpenDisplay = display
        self.parts.OpenBase = open_base
        return opened, bound, sub, leaf

    def test_stale_path_preloads_exact_members_and_rebinds_each_level(self):
        opened, bound, sub, leaf = self.make_partial_tree()
        self.assertEqual(self.open().FullPath, str(self.src))
        self.assertEqual(opened, [sub, leaf])
        self.assertEqual(bound, [2, 3])
        self.assertTrue(self.opts.AbortOnFailure)
        self.assertFalse(self.parts.closed)

    def test_open_failure_reads_structure_then_loads_required_members(self):
        opened, bound, sub, leaf = self.make_partial_tree(fail_first=True)
        self.open()
        self.assertEqual(self.parts.seen[0][-2], 0)
        self.assertEqual(opened, [sub, leaf])
        self.assertEqual(bound, [2, 3])
        self.assertTrue(self.opts.AbortOnFailure)

    def test_no_display_part_with_missing_status_retries_structure_once(self):
        opened, bound, sub, leaf = self.make_partial_tree(fail_first=True)
        display = self.parts.OpenDisplay
        attempts, disposed = [], []
        def first_missing(path):
            attempts.append(self.opts.ComponentsToLoad)
            if self.opts.ComponentsToLoad == 'all':
                result = status(641044)
                result.GetPartName = lambda i: str(sub)
                result.Dispose = lambda: disposed.append(True)
                return None, result
            return display(path)
        self.parts.OpenDisplay = first_missing
        self.assertEqual(self.open().FullPath, str(self.src))
        self.assertEqual(attempts, ['all', 0])
        self.assertEqual(disposed, [True])
        self.assertEqual(opened, [sub, leaf])
        self.assertEqual(bound, [2, 3])
        self.assertTrue(self.opts.AbortOnFailure)

    def test_no_display_part_with_fatal_status_stops(self):
        opened, bound, _, _ = self.make_partial_tree()
        attempts = []
        def failed(path):
            attempts.append(self.opts.ComponentsToLoad)
            return None, status(7)
        self.parts.OpenDisplay = failed
        with self.assertRaisesRegex(RuntimeError, 'NX 7'):
            self.open()
        self.assertEqual(attempts, ['all'])
        self.assertFalse(opened or bound)

    def test_full_load_korean_exception_recovers_and_rechecks_assembly(self):
        opened, bound, sub, leaf = self.make_partial_tree()
        display = self.parts.OpenDisplay
        checks = []
        def partial(path):
            p, _ = display(path)
            bind = p.ComponentAssembly.OpenComponents
            p.ComponentAssembly.OpenComponents = lambda *args: bind(*args)[::-1]
            return p, None
        def load(parts, deep):
            checks.append(list(bound))
            if bound != [2, 3]:
                raise RuntimeError('하위 부품 파일을 찾을 수 없습니다')
        self.parts.OpenDisplay = partial
        self.parts.EnsurePartsLoadedFully = load
        self.open()
        self.assertEqual(opened, [sub, leaf])
        self.assertEqual(checks, [[], [2], [2, 3]])
        self.assertTrue(self.opts.AbortOnFailure)

    def test_reversed_component_tuple_preserves_fatal_status(self):
        self.make_partial_tree()
        display = self.parts.OpenDisplay
        def partial(path):
            p, result = display(path)
            p.ComponentAssembly.OpenComponents = lambda *args: (['failure'], status(7))
            return p, result
        self.parts.OpenDisplay = partial
        with self.assertRaisesRegex(RuntimeError, 'NX 7'):
            self.open()
        self.assertEqual(self.parts.closed, [str(self.src)])

    def test_full_load_exception_without_progress_remains_failure(self):
        def load(parts, deep):
            self.parts.observe('load')
            raise RuntimeError('하위 부품 파일을 찾을 수 없습니다')
        self.parts.EnsurePartsLoadedFully = load
        with self.assertRaisesRegex(RuntimeError, '하위 부품 파일을 찾을 수 없습니다'):
            self.open()
        self.assertEqual([s[1] for s in self.parts.seen if s[0] == 'load'],
                         ['search', 'original', 'saved'])

    def test_missing_local_component_does_not_keep_reopening(self):
        opened, bound, sub, leaf = self.make_partial_tree()
        leaf.unlink()
        def bind(option, components):
            bound.extend(c.Tag for c in components)
            return status(641044), []
        original = self.parts.OpenDisplay
        def display(path):
            p, result = original(path)
            p.ComponentAssembly.OpenComponents = bind
            return p, result
        self.parts.OpenDisplay = display
        with self.assertRaisesRegex(RuntimeError, 'box.prt'):
            self.open()
        self.assertTrue(self.opts.AbortOnFailure)
        self.assertEqual(bound, [2] * len(self.parts.closed))
        self.assertEqual(opened, [sub] * len(self.parts.closed))

    def test_recursive_root_fallback_for_rejected_directory_list(self):
        folder = self.src.parent
        sub = folder/'sub'
        sub.mkdir()
        (sub/'case.prt').touch()
        self.opts.reject_first = True
        self.open()
        self.assertEqual(self.parts.seen[0][2], ([str(folder), 'library'], [True, True]))

    def test_modified_work_part_retained_during_search_retry(self):
        self.parts.Work = NS(Tag=1, FullPath=str(self.src), IsModified=True)
        self.parts.failures['load', 'search'] = 641044
        self.assertIs(self.open(), self.parts.Work)
        self.assertEqual([s[:2] for s in self.parts.seen],
                         [('load', 'search'), ('load', 'original')])
        self.assertTrue(self.parts.Work.IsModified)
        self.assertEqual(self.src.read_bytes(), b'fixture')
        self.assertFalse(self.parts.closed)


if __name__ == '__main__':
    unittest.main()
