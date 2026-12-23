"""Run AssyIdealizer.exe against a simulated NX (Linux + Mono). No NX geometry is edited here."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
EXE = HERE.parent/'dist'/'AssyIdealizer.exe'


class AssemblyRun(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.nx = self.base/'NX 2007'/'NXBIN'/'run_journal.exe'
        self.nx.parent.mkdir(parents=True)
        self.nx.write_bytes(b'#!' + sys.executable.encode() + b'\n' + (HERE/'mocknx.py').read_bytes())
        self.nx.chmod(0o700)
        self.cad = self.base/'위성 조립품'
        self.cad.mkdir()
        self.env = dict(os.environ, XDG_DATA_HOME=str(self.base/'home'), NX_IDEALIZE_JOB='stale')

    def part(self, name, **data):
        path = self.cad/name
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(data), encoding='utf-8')
        return path

    def assembly(self):
        self.part('sub.prt', solid=False, children=['bracket.prt', 'deep.prt'])
        self.part('deep.prt', solid=False, children=['패널, A.prt'])
        for name in ('bracket.prt', '패널, A.prt', 'beam4.prt', 'bolt_M4x10.prt'):
            self.part(name)
        return self.part('top.prt', solid=False,
                         children=['sub.prt', 'bracket.prt', 'beam4.prt', 'bolt_M4x10.prt'])

    def command(self, source, *options):
        return ['mono', str(EXE), '--run', str(source), '--nx', str(self.nx), *options]

    def run_exe(self, source, *options, **env):
        return subprocess.run(self.command(source, *options), env=dict(self.env, **env),
                              capture_output=True, text=True, timeout=60)

    def saved(self, folder='top_idealized_parts'):
        return {p.name for p in (self.cad/folder).glob('*_i.prt')}

    def job(self):
        path, = (self.base/'home').glob('AssyIdealizer/runs/*/job.json')
        return json.loads(path.read_text(encoding='utf-8'))

    def test_every_level_once_and_sources_unchanged(self):
        top = self.assembly()
        before = {p: p.read_bytes() for p in self.cad.glob('*.prt')}
        run = self.run_exe(top)
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        self.assertEqual(self.saved(), {'bracket_i.prt', '패널, A_i.prt', 'beam4_i.prt', 'bolt_M4x10_i.prt'})
        self.assertEqual({p: p.read_bytes() for p in self.cad.glob('*.prt')}, before)
        self.assertEqual(run.stdout.count('bracket.prt\t'), 1)
        job = self.job()
        self.assertEqual([job[k] for k in ('hole_mm', 'blend_mm', 'engraving_mm', 'step_mm', 'promote', 'exclude_text')],
                         [25, 25, .6, 0, True, ''])

    def test_second_run_keeps_first_result(self):
        top = self.assembly()
        self.run_exe(top)
        self.assertEqual(self.run_exe(top).returncode, 0)
        self.assertEqual(self.saved(), self.saved('top_idealized_parts_02'))

    def test_skip_fasteners(self):
        run = self.run_exe(self.assembly(), '--skip-fasteners')
        self.assertNotIn('bolt_M4x10_i.prt', self.saved())
        self.assertIn('제외\t', run.stdout)

    def test_same_name_in_two_folders(self):
        self.part('a/plate.prt')
        self.part('b/plate.prt')
        run = self.run_exe(self.part('top.prt', solid=False, children=['a/plate.prt', 'b/plate.prt']))
        self.assertEqual((run.returncode, len(self.saved())), (0, 2), run.stdout)

    def test_failure_and_missing_do_not_stop_the_rest(self):
        self.part('bad.prt', fail=True)
        self.part('good.prt')
        run = self.run_exe(self.part('top.prt', solid=False, children=['bad.prt', 'lost.prt', 'good.prt']))
        self.assertEqual(run.returncode, 2)
        self.assertEqual(self.saved(), {'good_i.prt'})
        self.assertIn('실패\t' + str(self.cad/'bad.prt'), run.stdout)
        self.assertIn('참조 미해결\t' + str(self.cad/'lost.prt'), run.stdout)

    def test_single_part_and_out_folder(self):
        out = self.base/'out'
        out.mkdir()
        run = self.run_exe(self.part('one.prt'), '--out', str(out))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue((out/'one_i.prt').is_file())

    def test_stop_keeps_saved_parts(self):
        self.part('first.prt')
        self.part('slow.prt', wait=True)
        self.part('last.prt')
        top = self.part('top.prt', solid=False, children=['first.prt', 'slow.prt', 'last.prt'])
        proc = subprocess.Popen(self.command(top), env=self.env, stdout=subprocess.PIPE, text=True)
        deadline = time.monotonic() + 30
        while not self.saved() and time.monotonic() < deadline:
            time.sleep(.1)
        job, = (self.base/'home').glob('AssyIdealizer/runs/*/job.json')
        Path(str(job) + '.stop').touch()  # The stop button writes this file.
        text = proc.communicate(timeout=30)[0]
        self.assertEqual((proc.returncode, self.saved()), (2, {'first_i.prt'}), text)

    def test_reports_nx_crash_and_bad_input(self):
        top = self.assembly()
        run = self.run_exe(top, MOCK_CRASH='1')
        self.assertEqual(run.returncode, 1)
        self.assertIn('license error', run.stderr)
        self.assertEqual(self.run_exe(self.cad/'none.prt').returncode, 1)


if __name__ == '__main__':
    unittest.main()
