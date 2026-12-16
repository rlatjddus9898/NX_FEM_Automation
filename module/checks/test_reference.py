"""Check the shipped launcher and its reference lookup with fake NX objects."""
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS

MODULE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE / 'tools'))
from build import ALIAS, FILENAME, VERSION, journal, packed_source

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
        self.Work = NS(Tag=1, FullPath=path, IsFullyLoaded=True, IsModified=False,
                       Close=lambda *args: self.closed.append(path))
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

    def test_folder_checker_recognizes_the_shipped_build(self):
        checker = runpy.run_path(str(MODULE / 'checks' / 'folder' / 'verify.py'))
        self.assertEqual((checker['VERSIONED_EXE'], checker['EXE']), (FILENAME, ALIAS))
        build = 'NX Module ' + VERSION
        self.assertEqual(nx.TITLE, build)
        for name in (FILENAME, ALIAS):
            digest = checker['digest'](MODULE / name)
            self.assertEqual(digest, checker['RELEASE_SHA256'])
            self.assertEqual(checker['ALLOWED_BUILDS'][digest], build)

    def test_first_search_and_outputs(self):
        source, ip, fem = nx.filenames(str(self.src))
        self.assertEqual(ip, str(self.src.with_name('MODULE_ASSY_i.prt')))
        self.assertEqual(fem, str(self.src.with_name('MODULE_ASSY_i.fem')))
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
        self.assertEqual(self.parts.seen[0][1:4], self.before[:3])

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

    def test_unsaved_guard(self):
        self.parts.Work = NS(Tag=1, FullPath=str(self.src), IsModified=True)
        with self.assertRaisesRegex(RuntimeError, '저장하지 않은'):
            self.open()
        self.assertFalse(self.parts.seen)
        self.assertFalse(self.parts.closed)


if __name__ == '__main__':
    unittest.main()
