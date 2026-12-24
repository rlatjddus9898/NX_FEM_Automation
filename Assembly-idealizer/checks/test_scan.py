"""The unmodified nx_boltscan.py under ScanSteps.py, with the stand-in for NXOpen of Thermo-coupling/tests.

Run: python3 test_scan.py
"""
import csv
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent/'source'/'journals'
THERMO = HERE.parent.parent/'Thermo-coupling'


def load(folder, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(str(folder), name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def scan(work, tests, fems, boards):
    """In a process of its own: three boards, two of them bolted together, a chip between two of them, and a connector without a FEM."""
    sys.path.insert(0, tests)
    import nx_bolt_tests as h
    import run_fem_tests as f
    import run_method_tests as m
    NXOpen, folder = h.NXOpen, Path(work)
    parts = {'PCB_A': h.plate('PCB_A', 0., 2.), 'PCB_B': h.plate('PCB_B', 2., 4.), 'PCB_C': h.plate('PCB_C', 9., 11.),
             'CHIP': h.plate('CHIP', 4., 6., (-10., 10.), (-10., 10.)), 'SOCKET': h.plate('SOCKET', -5., 0., (-10., 10.), (20., 40.))}
    # The socket lies in the PRT of its board, as in the assembly of 성연.
    parts['PCB_A']._children = [parts['SOCKET']]
    top = [parts[n] for n in ('PCB_A', 'PCB_B', 'PCB_C', 'CHIP')] + [m.headed_bolt('BOLT_M3X10', x, 40., -1., 8.) for x in (-40., 40.)]
    design = NXOpen.AssemblyPart(str(folder/'design.prt'), h.Assemblies.Component('ROOT', children=top))
    afem, sim = NXOpen.AssemblyPart(str(folder/'model.afm'), None), NXOpen.AssemblyPart(str(folder/'model.sim'), None)
    afem.MasterPart, sim.FemPart = design, afem
    sim.FEModelOccurrences = [f.linked(parts[n]) for n in fems]
    NXOpen.Session.GetSession().Parts = NXOpen.PartCollection([sim, afem, design])
    config = json.loads((THERMO/'config'/'bolt_scan.json').read_text(encoding='utf-8'))
    config.update(bond_thickness=0, contact_near_gap=5, sweep=False, snapshot=False, output_dir=work)
    (folder/'bolt_scan.json').write_text(json.dumps(config), encoding='utf-8')
    os.environ['NX_SST_CONFIG_DIR'] = work
    for file in (THERMO/'journal'/'nx_boltscan.py', SOURCE/'ScanSteps.py'):
        shutil.copy(str(file), work)
    stages = []
    common = types.ModuleType('SimCommon')
    common.scan_stage = common.scan_brief = [stages.append]
    common.scan_fems, common.scan_boards, common.load_journal = {}, set(), load
    sys.modules['SimCommon'] = common
    steps = load(work, 'ScanSteps')
    key = lambda name: steps.module.part_key(parts[name].Prototype)  # noqa: E731
    common.scan_fems.update((key(n), n + '_i_fem1.fem') for n in fems)
    common.scan_boards.update(key(n) for n in boards)
    steps.main()
    (folder/'stages.txt').write_text('\n'.join(stages), encoding='utf-8')


class Scan(unittest.TestCase):
    FEMS = ['PCB_A', 'PCB_B', 'PCB_C', 'CHIP']

    def run_scan(self, boards):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        tests, work = Path(base.name)/'tests', Path(base.name)/'work'
        shutil.copytree(str(THERMO/'tests'), str(tests))
        # Python on Linux wants the names of the modules in the right case.
        for wrong, right in (('assemblies', 'Assemblies'), ('cae', 'CAE')):
            (tests/'fake_nx'/'NXOpen'/(wrong + '.py')).rename(tests/'fake_nx'/'NXOpen'/(right + '.py'))
        shutil.copy(str(HERE/'mockscan.py'), str(tests/'fake_nx'/'NXOpen'/'__init__.py'))
        work.mkdir()
        run = subprocess.run([sys.executable, __file__, 'scan', str(work), str(tests), ','.join(self.FEMS), ','.join(boards)], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stdout[-3000:] + run.stderr[-3000:])
        with io.open(str(work/'nx_bolt_scan_joints.csv'), encoding='utf-8-sig', newline='') as file:
            rows = list(csv.DictReader(file))
        joints = {(tuple(sorted(r[k].split('#')[0] for k in ('primary', 'secondary'))), 'near' if '떨어져' in r['note'] else r['kind']) for r in rows}
        return joints, (work/'stages.txt').read_text(encoding='utf-8')

    def test_two_boards_never_get_a_coupling(self):
        joints, stages = self.run_scan([])
        self.assertIn((('PCB_A', 'PCB_B'), 'bolt'), joints)
        self.assertIn((('CHIP', 'PCB_B'), 'bond'), joints)
        joints, stages = self.run_scan(['PCB_A', 'PCB_B', 'PCB_C'])
        self.assertEqual(joints, {(('CHIP', 'PCB_B'), 'bond'), (('CHIP', 'PCB_C'), 'near')})

    def test_only_parts_with_a_fem_are_searched_for_contacts(self):
        joints, stages = self.run_scan([])
        self.assertIn('맞닿은 면 찾기 (FEM 있는 부품 4개)', stages)
        self.assertFalse([text for text in stages.splitlines() if '면 찾기' in text and 'SOCKET' in text])
        self.assertFalse([pair for pair, _ in joints if 'SOCKET' in pair])


if __name__ == '__main__':
    if sys.argv[1:2] == ['scan']:
        scan(sys.argv[2], sys.argv[3], sys.argv[4].split(','), [b for b in sys.argv[5].split(',') if b])
    else:
        unittest.main()
