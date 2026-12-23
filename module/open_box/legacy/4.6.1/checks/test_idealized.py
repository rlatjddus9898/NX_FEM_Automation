"""Exercise the embedded journal with NX objects standing in for the master, FEM and native PRT."""
from pathlib import Path
import sys
import tempfile
import unittest
from types import ModuleType, SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from build import FILENAME, journal, packed_source

nx = ModuleType('module_idealized')
src = journal((ROOT / FILENAME).read_bytes())
if src != packed_source():
    raise RuntimeError('Build the current journal before testing')
exec(compile(src, 'NX_Module.py', 'exec'), nx.__dict__)
nx.NXOpen = NS()


class Parts(list):
    def SetDisplay(self, part, *args):
        self.Work = self.Display = self.BaseWork = self.BaseDisplay = part


class TestIdealized(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / '조립품 원본'
        self.root.mkdir()
        self.parts = Parts()
        self.session = NS(Parts=self.parts)
        self.master = NS(Tag=12, FullPath=str(self.root / 'assy.prt'))
        Path(self.master.FullPath).write_bytes(b'master')
        self.parts.append(self.master)
        self.parts.SetDisplay(self.master)
        self.fem = NS(Tag=13, FullPath=str(self.root / 'nxmod_1234.fem'))
        self.draft = str(self.root / 'nxmod_1234_i.prt')
        self.ip = NS(Tag=14, FullPath=self.draft)
        children = [NS(Prototype=self.master)]
        self.ip.ComponentAssembly = NS(RootComponent=NS(GetChildren=lambda: children))
        self.fem.IdealizedPart = self.ip
        self.extra = []
        self.uf = NS(IsIdealizedPart=lambda tag: tag in (14, 15),
                     IdealizedPartAskMasterPart=lambda tag: self.master.Tag,
                     CreateFem=self.create)
        self.log = []
        self.report = NS(row=lambda *a: self.log.append(a))

    def create(self, path, tag, draft, *args):
        self.assertEqual((path, tag, draft), (self.fem.FullPath, self.master.Tag, self.draft))
        self.parts.extend([self.fem, self.ip] + self.extra)
        return self.fem.Tag

    def run_case(self):
        fem, ip = nx._idealized_document(self.session, self.uf, self.master,
                                         [NS(Tag=133)], self.fem.FullPath, self.draft, self.report)
        self.assertIs(fem, self.fem)
        self.assertIs(ip, self.ip)
        ip = nx._show_part(self.session, ip, self.report)
        nx._verify_master(self.session, self.uf, ip, self.master, self.master.FullPath, ip.FullPath, self.report)

    def tearDown(self):
        self.assertEqual(Path(self.master.FullPath).read_bytes(), b'master')

    def test_exact(self):
        self.run_case()

    def test_auto_named(self):
        self.ip.FullPath = self.draft + '.prt'
        self.run_case()

    def test_associated_when_idealized_is_master(self):
        self.fem.IdealizedPart = self.master
        self.fem.AssociatedCadPart = self.ip
        self.ip.FullPath = str(self.root / 'assy_i.prt')
        self.run_case()

    def test_newly_loaded_document(self):
        self.fem.IdealizedPart = None
        self.ip.FullPath = str(self.root / 'nxmod_1234.prt')
        self.run_case()

    def test_uf_flag_and_tag(self):
        self.fem.IdealizedPart = None
        self.ip.FullPath = str(self.root / '자동 이름.prt')
        self.uf.FemAskCadPart = lambda tag: (True, self.ip.Tag)
        self.run_case()
        for reply in [(14, True), (True, 14), 14, (self.ip, True)]:
            self.uf.FemAskCadPart = lambda tag: reply
            self.assertEqual(nx._fem_cad_tags(self.uf, self.fem, self.report), [14])

    def test_unnamed_part_is_named_in_memory_without_saving_the_assembly(self):
        self.ip.FullPath = ''
        def rename(tag, path):
            self.assertEqual(tag, self.ip.Tag)
            self.ip.FullPath = path
        self.report.uf = NS(Part=NS(Rename=rename))
        self.ip.SaveAs = lambda path: self.fail('SaveAs can save the Master')
        self.run_case()
        self.assertEqual(self.ip.FullPath, self.draft)
        self.assertFalse(Path(self.draft).exists())

    def test_no_saveas_if_rename_not_available(self):
        self.ip.FullPath = ''
        self.ip.SaveAs = lambda path: self.fail('SaveAs is not permitted')
        with self.assertRaisesRegex(RuntimeError, 'NX 경로'):
            self.run_case()

    def test_request_final_ip_name_even_if_only_parts_can_see_it(self):
        self.ip.FullPath = self.draft = str(self.root / 'assy_i.prt')
        self.fem.IdealizedPart = None
        self.fem.AssociatedCadPart = self.master
        self.run_case()

    def test_master_component_with_wrong_path_is_not_the_original(self):
        other = NS(Tag=self.master.Tag, FullPath=str(self.root / 'other.prt'))
        self.ip.ComponentAssembly.RootComponent.GetChildren = lambda: [NS(Prototype=other)]
        with self.assertRaisesRegex(RuntimeError, 'Master 컴포넌트'):
            self.run_case()

    def test_fem_can_report_both_master_and_ip_in_either_order(self):
        for a, b in ((self.ip, self.master), (self.master, self.ip), (None, self.ip)):
            self.fem.IdealizedPart, self.fem.AssociatedCadPart = a, b
            self.fem.FullPathForAssociatedCadPart = Path(b.FullPath).name
            nx._check_dummy_link(self.uf, self.fem, self.ip, self.master, self.report)

    def test_fem_only_linked_to_master_is_refused(self):
        self.fem.IdealizedPart = None
        self.fem.AssociatedCadPart = self.master
        self.uf.FemAskCadPart = lambda tag: (True, self.master.Tag)
        with self.assertRaisesRegex(RuntimeError, 'CAD 연결'):
            nx._check_dummy_link(self.uf, self.fem, self.ip, self.master, self.report)
        self.uf.FemAskCadPart = lambda tag: (True, self.ip.Tag)
        nx._check_dummy_link(self.uf, self.fem, self.ip, self.master, self.report)

    def test_contradictory_association_is_rejected(self):
        self.fem.AssociatedCadPart = NS(Tag=39, FullPath=str(self.root / 'other.prt'))
        with self.assertRaisesRegex(RuntimeError, 'CAD 연결'):
            nx._check_dummy_link(self.uf, self.fem, self.ip, self.master, self.report)

    def test_equal_volume_shifted_foot_is_not_the_approved_dummy(self):
        floor = ('SHELL', (0, 0, 0), (10, 10, 1))
        def example(y):
            return nx.grid_from_blocks(nx.IDENTITY, [floor, ('FOOT', (-2,y,0), (0,y+2,1))])
        a, b = example(2), example(5)
        self.assertEqual(a.volume(), b.volume())
        nx._same_dummy(a, example(2))
        with self.assertRaisesRegex(RuntimeError, '위치'):
            nx._same_dummy(a,b)

    def test_wrong_master(self):
        self.uf.IdealizedPartAskMasterPart = lambda tag: 77
        with self.assertRaisesRegex(RuntimeError, 'Master Part가 다릅니다'):
            self.run_case()

    def test_prior_session_part(self):
        self.parts.append(self.ip)
        with self.assertRaisesRegex(RuntimeError, '기존 문서'):
            self.run_case()

    def test_outside(self):
        self.ip.FullPath = str(self.root.parent / 'outside.prt')
        with self.assertRaisesRegex(RuntimeError, '요청.*nxmod_1234_i.prt.*outside.prt'):
            self.run_case()

    def test_old_file(self):
        file = self.root / 'old.prt'
        file.write_bytes(b'keep')
        self.ip.FullPath = str(file)
        with self.assertRaisesRegex(RuntimeError, '기존 파일'):
            self.run_case()
        self.assertEqual(file.read_bytes(), b'keep')

    def test_more_than_one(self):
        self.extra.append(NS(Tag=15, FullPath=str(self.root / 'nxmod_1234_b.prt')))
        with self.assertRaisesRegex(RuntimeError, 'Part 2개'):
            self.run_case()

    def test_no_idealized_part(self):
        self.uf.IsIdealizedPart = lambda tag: False
        with self.assertRaisesRegex(RuntimeError, '이상화 파트 아님'):
            self.run_case()


if __name__ == '__main__':
    unittest.main()
