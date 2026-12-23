"""Assembly recovery through real UF-style names without a live NX installation."""
import importlib.util
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest


SOURCE = Path(__file__).resolve().parents[1] / 'source' / 'NX_Module.py'
spec = importlib.util.spec_from_file_location('module_uf_references', SOURCE)
nx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nx)
nx.NXOpen = NS(
    LoadOptions=NS(LoadMethod=NS(SearchDirectories='search', AsSaved='saved'),
                   LoadComponents=NS(NotSet=0, All=1), LoadOption=NS(FullyLoad='full')),
    Assemblies=NS(ComponentAssembly=NS(OpenOption=NS(ComponentOnly='one'))),
    BasePart=NS(CloseWholeTree=NS(FalseValue=False), CloseModified=NS(CloseModified=0)))


class Options:
    ComponentLoadMethod = 'original'
    ComponentsToLoad = 'last'
    PartLoadOption = 'partial'
    AbortOnFailure = AllowSubstitution = True

    def __init__(self, previous):
        self.directories = ([str(previous)], [True])

    def GetSearchDirectories(self):
        return self.directories

    def SetSearchDirectories(self, dirs, flags):
        self.directories = (list(dirs), list(flags))

    def snapshot(self):
        return (self.directories, self.ComponentLoadMethod, self.ComponentsToLoad,
                self.PartLoadOption, self.AbortOnFailure, self.AllowSubstitution)


class Assembly:
    """B -> SUB -> BOX. Occurrences 11/12 and UF instances 101/102 use different tags."""
    Work = None
    hidden = False
    redirected = False

    def __init__(self, folder):
        nested = folder / 'CAD' / '기구'
        nested.mkdir(parents=True)
        old = folder.parent / 'previous'
        old.mkdir()
        self.source = folder / 'B.prt'
        self.sub = folder / 'SUB.PRT'
        self.box = nested / 'Box.prt'
        self.other = old / self.box.name
        for f in (self.source, self.sub, self.box, self.other, nested / self.sub.name,
                  folder / '배치명.prt', folder / 'unrelated.prt'):
            f.write_bytes(b'fixture')
        self.LoadOptions = Options(old)
        self.opens, self.cycles, self.lookups = [], [], []
        self.loaded = {}
        self.paths = {1: self.source, 2: self.sub, 3: self.box}
        self.members = {i: NS(Tag=10+i, DisplayName='배치명', Name='INSTANCE_%d' % i,
                              Prototype=None, IsSuppressed=False,
                              GetChildren=lambda n=i: self.children(n+1)) for i in (1, 2)}

    def __iter__(self):
        return iter(self.loaded.values())

    def children(self, tag):
        if tag not in self.members or (self.hidden and tag+1 not in self.loaded):
            return []
        return [self.members[tag]]

    def AskInstOfPartOcc(self, occurrence):
        return {11: 101, 12: 102}[occurrence]

    def AskPartNameOfChild(self, instance):
        self.lookups.append(instance)
        return {101: r'Z:\출시전\sub.prt', 102: r'Z:\출시전\BOX.PRT'}[instance]

    def AskComponentData(self, tag):
        return self.AskPartNameOfChild({11: 101, 12: 102}.get(tag, tag)), 'Entire Part', 'instance'

    def CycleInstOfPart(self, part, previous):
        self.cycles.append((part, previous))
        return 100+part if part in self.members and previous == 0 else 0

    def AskSuppressState(self, tag):
        return False

    def open(self, path, display):
        path = Path(path)
        self.opens.append((path, display, self.LoadOptions.snapshot()))
        tag = next((t for t, file in self.paths.items() if file == path), None)
        if tag is None:
            raise AssertionError('An unreferenced PRT was opened: %s' % path)
        if not path.is_file():
            raise RuntimeError('File not found: %s' % path.name)
        if self.redirected and tag == 3:
            path = self.other
        root = NS(GetChildren=lambda: self.children(tag)) if tag in self.members else None
        part = NS(Tag=tag, FullPath=str(path), IsFullyLoaded=True, IsModified=False,
                  Bodies=[], LoadThisPartFully=lambda: None,
                  ComponentAssembly=NS(RootComponent=root, OpenComponents=self.bind))
        if tag == 3:
            part.Bodies.append(NS(Tag=71, IsSolidBody=True, Name='Housing'))
        self.loaded[tag] = part

        def close(*args):
            self.loaded.pop(tag, None)
            if self.Work is part:
                self.Work = None
        part.Close = close
        if display:
            self.Work = part
        if self.LoadOptions.ComponentsToLoad == 1:
            self.bind('one', list(self.members.values()))
        return part, None

    def OpenBaseDisplay(self, path):
        return self.open(path, True)

    OpenDisplay = OpenBaseDisplay

    def OpenBase(self, path):
        return self.open(path, False)

    def bind(self, option, members):
        for c in members:
            c.Prototype = self.loaded.get({11: 2, 12: 3}[c.Tag])
        return None, ['loaded' if c.Prototype else 'missing' for c in members]

    def EnsurePartsLoadedFully(self, parts, recursive):
        if recursive:
            self.bind('one', list(self.members.values()))


class TestUFReferences(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.parts = Assembly(Path(tmp.name) / 'A 폴더')
        self.src = str(self.parts.source)
        self.report = nx.ModuleLog('', self.src)
        self.report.uf = NS(Assem=self.parts)

    def load(self):
        opts = self.parts.LoadOptions
        prior = opts.snapshot()
        try:
            return nx.open_design(NS(Parts=self.parts), self.src, self.report)
        finally:
            self.assertEqual(opts.snapshot(), prior)

    def check_loaded(self):
        p = self.parts
        master = self.load()
        self.assertIs(p.Work, master)
        self.assertEqual(master.FullPath, self.src)
        self.assertEqual(p.opens[0][:2], (p.source, True))
        self.assertEqual(p.opens[0][2][2], 0, 'Read the parent before automatic component loading')
        child_paths = [path for path, display, state in p.opens if path != p.source]
        self.assertEqual(child_paths, [p.sub, p.box])
        for path, display, state in p.opens:
            dirs, method, components, detail, abort, substitute = state
            self.assertEqual((dirs[0][0], method), (str(p.source.parent), 'search'))
            self.assertFalse(substitute or abort)
        self.assertEqual(p.members[1].Prototype.FullPath, str(p.sub))
        self.assertEqual(p.members[2].Prototype.FullPath, str(p.box))
        rows = nx.box_candidates(self.report.uf, master, NS(), self.report)
        self.assertEqual([row['comp'].Tag for row in rows], [12])
        self.assertIn(p.box.name, rows[0]['label'])

    def test_uf_names_take_priority_over_unrelated_display_names_and_old_folders(self):
        self.check_loaded()
        self.assertTrue({101, 102}.issubset(self.parts.lookups))

    def test_all_referenced_parts_in_assy_folder_win_over_nested_copies(self):
        p = self.parts
        p.box = p.paths[3] = p.source.parent / 'BOX.prt'
        p.box.write_bytes(b'root copy')
        self.check_loaded()

    def test_partially_loaded_subassembly_gets_its_own_geometry_loaded(self):
        p = self.parts
        opened = p.OpenBase
        detailed = []

        def open_partial(path):
            part, status = opened(path)
            if Path(path) == p.sub:
                part.IsFullyLoaded = False

                def load_geometry():
                    detailed.append(part.Tag)
                    part.IsFullyLoaded = True
                part.LoadThisPartFully = load_geometry
            return part, status

        p.OpenBase = open_partial
        self.check_loaded()
        self.assertEqual(detailed, [2])

    def test_component_data_when_instance_queries_are_unavailable(self):
        self.report.uf = NS(Assembly=NS(AskComponentData=self.parts.AskComponentData))
        self.check_loaded()

    def test_cycle_recovers_both_levels_hidden_from_getchildren(self):
        self.parts.hidden = True
        self.check_loaded()
        self.assertTrue({(1, 0), (2, 0)}.issubset(self.parts.cycles))

    def test_partial_tree_does_not_hide_another_uf_member(self):
        p=self.parts
        cycle=p.CycleInstOfPart
        def include_hidden(part,previous):
            if part==1 and previous==101:
                return 103
            return cycle(part,previous)
        p.CycleInstOfPart=include_hidden
        old=p.AskPartNameOfChild
        p.AskPartNameOfChild=lambda tag: 'extra.prt' if tag==103 else old(tag)
        # A visible SUB cannot mask another mandatory but unloaded PRT.
        with self.assertRaisesRegex(RuntimeError,'extra.prt'):
            self.load()

    def test_open_components_without_recursive_collection_api(self):
        self.parts.EnsurePartsLoadedFully=None
        self.check_loaded()

    def test_unique_subassembly_directory_resolves_duplicate_child_name(self):
        p=self.parts
        p.sub=p.paths[2]=p.box.parent/'SUB.PRT'
        (p.source.parent/'SUB.PRT').unlink()
        (p.box.parent.parent/'Box.prt').write_bytes(b'other')
        self.check_loaded()

    def test_uf_cycle_does_not_schedule_a_suppressed_instance(self):
        p = self.parts
        p.hidden = True
        cycle = p.CycleInstOfPart

        def include_suppressed(part, previous):
            if part == 1 and previous == 101:
                return 103
            return cycle(part, previous)

        p.CycleInstOfPart = include_suppressed
        p.AskSuppressState = lambda tag: (tag == 103, 0)
        name = p.AskPartNameOfChild
        p.AskPartNameOfChild = lambda tag: 'unrelated.prt' if tag == 103 else name(tag)
        self.check_loaded()

    def test_old_path_warning_requires_an_attached_current_file(self):
        p=self.parts
        ensure=p.EnsurePartsLoadedFully
        def warning(parts,recursive):
            ensure(parts,recursive)
            return NS(NumberUnloadedParts=1,GetPartName=lambda i:r'Z:\old\BOX.PRT',
                      GetStatus=lambda i:641044,GetStatusDescription=lambda i:'File not found',
                      Dispose=lambda:None)
        p.EnsurePartsLoadedFully=warning
        self.check_loaded()
        self.assertTrue(any('재연결 확인' in item for item in self.report.journal))

    def test_prototype_opened_but_unbound_is_not_success(self):
        p=self.parts
        p.bind=lambda *args:(None, [])
        with self.assertRaisesRegex(RuntimeError,'(?i)sub.prt'):
            self.load()

    def test_required_box_missing_even_when_instance_stays_invisible(self):
        self.parts.hidden = True
        self.parts.box.unlink()
        self.parts.other.unlink()
        with self.assertRaisesRegex(RuntimeError, r'(?i)box\.prt'):
            self.load()

    def test_reject_wrong_file_with_same_basename(self):
        self.parts.redirected = True
        with self.assertRaisesRegex(RuntimeError, r'(?i)box\.prt'):
            self.load()


if __name__ == '__main__':
    unittest.main()
