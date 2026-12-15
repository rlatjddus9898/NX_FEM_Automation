"""Run the shipped journal's reference lookup with fake NX objects. No NX needed."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS

MODULE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE / 'tools'))
from update_reference import journal, sha

source = journal((MODULE / 'NX_Module_37.exe').read_bytes())
if sha(source) != '7ea12a5d848d52b097147ee366a6af0a5289ff9e9234725681e90194dd28cfe2':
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

    def test_unsaved_guard(self):
        self.parts.Work = NS(Tag=1, FullPath=str(self.src), IsModified=True)
        with self.assertRaisesRegex(RuntimeError, '저장하지 않은'):
            self.open()
        self.assertFalse(self.parts.seen)
        self.assertFalse(self.parts.closed)


if __name__ == '__main__':
    unittest.main()
