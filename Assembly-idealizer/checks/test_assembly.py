"""Run AssyIdealizer.exe against a simulated NX (Linux + Mono). No NX geometry is edited here."""
import csv
import io
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
EXE = HERE.parent/'dist'/'AssyIdealizer.exe'
REFS = Path(os.environ.get('NET48_REF') or Path.home()/'.cache/net48ref/build/.NETFramework/v4.8')
VBC = os.environ.get('MOCK_VBC') or next(iter(sorted(Path('/usr/lib/dotnet/sdk').glob('*/Roslyn/bincore/vbc.dll'))), '')


class AssemblyRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.shim = Path(folder.name)/'NxShim.dll'
        refs = ['-r:%s/%s.dll' % (REFS, n) for n in ('mscorlib', 'System', 'System.Core', 'System.Web.Extensions')]
        subprocess.run(['mcs', '-langversion:5', '-noconfig', '-nostdlib', '-target:library', '-nowarn:649', *refs,
                        '-out:' + str(cls.shim), str(HERE/'NxShim.cs')], check=True)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.nx = self.base/'NX 2007'/'NXBIN'/'run_journal.exe'
        self.nx.parent.mkdir(parents=True)
        self.nx.write_bytes(b'#!' + sys.executable.encode() + b'\n' + (HERE/'mocknx.py').read_bytes())
        self.nx.chmod(0o700)
        templates = self.nx.parent.parent/'SIMULATION'/'templates'
        templates.mkdir(parents=True)
        (templates/'femspacesysthermalmetric.fem').write_text('template')
        self.cad = self.base/'위성 조립품'
        self.cad.mkdir()
        self.env = dict(os.environ, XDG_DATA_HOME=str(self.base/'home'), NX_IDEALIZE_JOB='stale',
                        MOCK_SHIM=str(self.shim), MOCK_VBC=str(VBC), NET48_REF=str(REFS), UGII_BASE_DIR='',
                        MOCK_COUPLING=str(HERE/'mockcoupling.py'))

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

    def run_exe(self, source, *options, fem=False, coupling=False, **env):
        # Tests of the idealization alone skip the slower FEM and AFM steps.
        skip = [] if coupling else ['--no-coupling'] if fem else ['--no-fem']
        return subprocess.run(self.command(source, *options, *skip), env=dict(self.env, **env),
                              capture_output=True, text=True, timeout=60)

    def saved(self, folder='top_idealized_parts'):
        return {p.name for p in (self.cad/folder).glob('*_i.prt')}

    def job(self):
        path, = (self.base/'home').glob('AssyIdealizer/runs/*/job.json')
        return json.loads(path.read_text(encoding='utf-8'))

    def test_every_level_once_and_sources_unchanged(self):
        top = self.assembly()
        before = {p: p.read_bytes() for p in self.cad.glob('*.prt')}
        run = self.run_exe(top, '--with-fasteners')
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        self.assertEqual(self.saved(), {'bracket_i.prt', '패널, A_i.prt', 'beam4_i.prt', 'bolt_M4x10_i.prt'})
        self.assertEqual({p: p.read_bytes() for p in self.cad.glob('*.prt')}, before)
        self.assertEqual(run.stdout.count('bracket.prt\t'), 1)
        job = self.job()
        self.assertEqual([job[k] for k in ('hole_mm', 'blend_mm', 'engraving_mm', 'step_mm', 'promote', 'exclude_text')],
                         [25, 25, .6, 0, True, 'connector, 커넥터, [con], [conn], vrram, V####, M####'])

    def test_second_run_keeps_first_result(self):
        top = self.assembly()
        self.run_exe(top)
        self.assertEqual(self.run_exe(top).returncode, 0)
        self.assertEqual(self.saved(), self.saved('top_idealized_parts_02'))

    def test_skip_fasteners(self):
        self.part('bolt_M4x10.prt')
        self.part('NAS1351_SHCS.prt')
        self.part('plate.prt')
        run = self.run_exe(self.part('top.prt', solid=False, children=['bolt_M4x10.prt', 'NAS1351_SHCS.prt', 'plate.prt']))
        self.assertEqual(self.saved(), {'plate_i.prt'})
        self.assertIn('제외\t', run.stdout)
        self.assertNotIn('확인\t', run.stdout)
        self.assertFalse(list((self.cad/'top_idealized_parts').glob('bolt*')) + list((self.cad/'top_idealized_parts').glob('NAS*')))
        self.part('beam4.prt')
        run = self.run_exe(self.part('top2.prt', solid=False, children=['bolt_M4x10.prt', 'beam4.prt', 'plate.prt']))
        self.assertIn('확인하세요. beam4.prt', run.stdout)

    def test_connectors_get_no_fem(self):
        parts = ['abc_v3004.prt', 'v4501-125.prt', 'V 2004-10.prt', 'V-3305.prt', 'm4104.prt', 'M4104-2.prt', '커넥터.prt', 'CON1.prt', 'J_CON_2.prt', '전원CON.prt', 'Conn-3.prt', 'DDR_VRRAM.prt']
        kept = ['fpga.prt', 'V45012.prt', 'REV2024.prt', 'plate_M1200.prt', 'M41045.prt', 'V301.prt',
                'Converter.prt', 'DC-CONVERTER.prt', 'MICON.prt', 'Controller2.prt']
        for name in parts + kept + ['pin.prt']:
            self.part(name)
        self.part('IO_Connector.prt', solid=False, children=['pin.prt'])
        children = parts + kept + ['IO_Connector.prt']
        run = self.run_exe(self.part('box.prt', solid=False, children=children))
        self.assertEqual((run.returncode, self.saved('box_idealized_parts')), (0, {n[:-4] + '_i.prt' for n in kept}), run.stdout + run.stderr)
        # The assembly itself is not skipped for its name.
        run = self.run_exe(self.part('V3004_box.prt', solid=False, children=['fpga.prt', 'V-3305.prt']), fem=True)
        self.assertEqual({p.name for p in (self.cad/'V3004_box_idealized_parts').glob('*.fem')}, {'fpga_i_fem1.fem'}, run.stdout + run.stderr)
        run = self.run_exe(self.part('all.prt', solid=False, children=children), '--exclude', 'V301, v3004')
        self.assertEqual(len(self.saved('all_idealized_parts')), len(children) - 2, run.stdout + run.stderr)

    def test_rules_of_an_older_version(self):
        home = self.base/'home'/'AssyIdealizer'
        home.mkdir(parents=True)
        (home/'settings.json').write_text(json.dumps({'SkipFasteners': False, 'SkipNames': 'connector, V3004, con, heatsink'}), encoding='utf-8')
        run = subprocess.run(['mono', str(self.settings_probe())], env=dict(self.env, MONO_PATH=str(EXE.parent)), capture_output=True, text=True)
        self.assertEqual(run.stdout.strip(), 'm3, m4, m5, m6, m7, m8, m9, m10, m11, m12, washer, shcs, hscs, insert, 인서트, connector, 커넥터, [con], [conn], vrram, V####, M####, heatsink', run.stderr)

        # A list saved by 1.12.0, where "con" typed by hand also left out converters. V#### was switched off.
        rule = lambda words, note, on=True: dict(Label=words, Words=words, Note=note, On=on)
        (home/'settings.json').write_text(json.dumps({'ExcludeRules': [rule('washer', '와셔'), rule('V####', '', False), rule('CON', '직접 추가'),
                                                                       rule('vrram', '직접 추가'), rule('heatsink', '직접 추가')]}), encoding='utf-8')
        run = subprocess.run(['mono', str(self.base/'Probe.exe')], env=dict(self.env, MONO_PATH=str(EXE.parent)), capture_output=True, text=True)
        self.assertEqual(run.stdout.strip(), 'washer, [con], [conn], vrram, heatsink', run.stderr)

    def settings_probe(self):
        source = self.base/'Probe.cs'
        source.write_text('class P { static void Main() { System.Console.WriteLine(AssyIdealizer.Settings.Load().ExcludeText()); } }')
        subprocess.run(['mcs', '-r:' + str(EXE), '-out:' + str(self.base/'Probe.exe'), str(source)], check=True)
        return self.base/'Probe.exe'

    def test_excluded_parts_stay_in_the_cad_of_the_couplings(self):
        self.stack()
        for name in ('bolt_M4x10', 'V3004', 'M4104', 'P77', 'pin', 'nut'):
            self.part(name + '.prt')
        self.part('screw_M5_set.prt', solid=False, children=['pin.prt', 'nut.prt', 'gone.prt'])
        self.part('V3305.prt', solid=False, children=['plate.prt'])  # plate has a FEM elsewhere
        children = ['plate.prt', 'board.prt', 'bolt_M4x10.prt', 'V3004.prt', 'M4104.prt', 'P77.prt', 'screw_M5_set.prt', 'V3305.prt', 'bolt_M4x10.prt']
        home = self.base/'home'/'AssyIdealizer'
        top = self.part('top.prt', solid=False, children=children)
        for number, options in enumerate(([], ['--live'])):
            run = self.run_exe(top, '--exclude', 'V####, M####, P77', *options, coupling=True)
            out = self.cad/('top_idealized_parts' + ('_02' if number else ''))
            self.assertIn('FEM 2개, 배치 2개', run.stdout + run.stderr)
            self.assertNotIn('원본 없이', run.stdout)
            self.assertEqual({p.name for p in out.glob('*.prt')}, {n + '.prt' for n in (
                'top', 'plate', 'plate_i', 'board', 'board_i', 'bolt_M4x10', 'V3004', 'M4104', 'P77', 'screw_M5_set', 'pin', 'nut')})
            rows = [line.split('\t') for line in (out/'afm_view'/'top_i.afm.tsv').read_text(encoding='utf-8').splitlines()]
            self.assertEqual({row[5] for row in rows if row[2].split('.')[0] not in ('plate', 'board')} - {'하위 조립품'}, {'제외'}, rows)

    def test_afm_without_the_excluded_cad(self):
        self.stack()
        self.part('bolt_M4.prt', solid=False, children=['pin.prt'])
        self.part('pin.prt')
        run = self.run_exe(self.part('top.prt', solid=False, children=['plate.prt', 'bolt_M4.prt']), coupling=True, MOCK_CAD_CRASH='1')
        self.assertIn('FEM 1개, 배치 1개, 제외한 부품의 원본 없이 조립해', run.stdout + run.stderr)
        self.assertFalse((self.cad/'top_idealized_parts'/'bolt_M4.prt').exists())

    def test_couplings_without_the_connector(self):
        scan = self.scan(self.BOND, contacts=(self.CONTACT,))
        run = self.run_exe(self.stack(), '--exclude', 'board', coupling=True, MOCK_SCAN=scan)
        self.assertIn('FEM 1개, 배치 2개', run.stdout + run.stderr)
        self.assertIn('볼트 커플링 0개, 제외 1개', run.stdout)

    def test_live_events_and_no_csv_per_part(self):
        self.stack()
        self.part('inch.prt', units='inch')
        self.part('sub.prt', solid=False, children=['plate.prt'], at=[[0, -1, 0, 5, 1, 0, 0, 0, 0, 0, 1, 7]])
        turned = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 100]
        self.part('V3004.prt')
        top = self.part('top.prt', solid=False, children=['plate.prt', 'board.prt', 'inch.prt', 'V3004.prt', 'sub.prt', 'lost.prt'],
                        at=[turned]*5)
        run = self.run_exe(top, '--live', fem=True)
        live = [line.split('\t')[1:] for line in run.stdout.splitlines() if line.startswith('LIVE\t')]
        kinds = [event[0] for event in live]
        self.assertEqual(live[0], ['places', '', '', '7'], run.stdout + run.stderr)
        self.assertEqual(live[-1][0], 'afm')
        self.assertLess(kinds.index('part'), kinds.index('fem'))
        self.assertIn(['part', 'V3004.prt', '제외', '0'], live)
        self.assertEqual(sorted(e[1:] for e in live if e[0] == 'fem'), [[n, 'FEM 생성, 요소 162개', '108'] for n in ('board.prt', 'plate.prt')])
        self.assertTrue(any(e[:2] == ['part', 'inch.prt'] and e[2] == 'FEM 미생성' for e in live))
        places, = (self.base/'home').glob('AssyIdealizer/runs/*/cad.places')
        deep = places.read_text(encoding='utf-8').splitlines()[5].split('\t')
        self.assertEqual((deep[2:4], [float(v) for v in deep[6:]]), (['plate', 'plate.prt'], [0, -1, 0, 5, 1, 0, 0, 0, 0, 0, 1, 107]))
        out = self.cad/'top_idealized_parts'
        self.assertEqual([p.name for p in out.glob('*.csv')], ['summary.csv'])
        self.assertTrue((places.parent/'reports'/'plate_idealized.csv').is_file())
        # An unreadable placement is only a note, and the other components are still listed.
        run = self.run_exe(top, '--live', fem=True, MOCK_NO_PLACE='plate')
        self.assertIn('LIVE\tplaces\t\t\t7', run.stdout)
        self.assertIn('부품의 배치를 읽지 못함. plate.prt: no transform', run.stdout)
        self.assertIn('FEM 2개, 배치 3개', run.stdout)

    def test_shapes_that_are_left_are_named(self):
        self.part('rail.prt', left=[['블렌드 R', 2, 'Tool, "face" lost'], ['홀 Ø', 3.2, 'no cap'], ['홀 Ø', 3.2, 'no cap']])
        self.part('cover.prt', left=[])
        run = self.run_exe(self.part('top.prt', solid=False, children=['rail.prt', 'cover.prt']), fem=True)
        rows = {Path(c[1]).name: c for c in (line.split('\t') for line in run.stdout.splitlines()) if len(c) == 6}
        self.assertEqual((rows['rail.prt'][0], rows['rail.prt'][5]), ('이상화 일부 남음', '지우지 못한 형상: 블렌드 R2 1개, 홀 Ø3.2 2개 (Tool, "face" lost). '
                         '원래 모양으로 남음. 홀 2개, 블렌드 2그룹, 음각 0개 제거, 3개는 지우지 못함'), run.stdout + run.stderr)
        self.assertEqual((rows['cover.prt'][0], rows['cover.prt'][5]),
                         ('이상화 확인 필요', '홀 2개, 블렌드 2그룹, 음각 0개 제거. 확인할 점: 각도 미확인 원통면 1개'))
        # Both still get their FEM, and nothing points to a CSV that is not there.
        self.assertIn('FEM 2개, 배치 2개', run.stdout)
        self.assertNotIn('CSV 확인', run.stdout)
        # The window only says whether there is a FEM. The reasons are in the folder of the run.
        notes, = (self.base/'home').glob('AssyIdealizer/runs/*/parts.txt')
        self.assertIn('FEM: 생성', notes.read_text(encoding='utf-8'))
        self.assertIn('지우지 못한 형상: 블렌드 R2', notes.read_text(encoding='utf-8'))
        self.assertEqual(run.returncode, 2)
        single = self.run_exe(self.cad/'rail.prt')
        self.assertIn('이상화 일부 남음\t', single.stdout)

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
        # One NX is held up by slow.prt. Another one goes on with last.prt.
        for workers, saved in (('1', {'first_i.prt'}), ('8', {'first_i.prt', 'last_i.prt'})):
            proc = subprocess.Popen(self.command(top, '--workers', workers), env=self.env, stdout=subprocess.PIPE, text=True)
            self.wait(lambda: self.saved() == saved)
            job, = (self.base/'home').glob('AssyIdealizer/runs/*/job.json')
            Path(str(job) + '.stop').touch()  # The stop button writes this file.
            text = proc.communicate(timeout=30)[0]
            self.assertEqual((proc.returncode, self.saved()), (2, saved), text)
            shutil.rmtree(self.cad/'top_idealized_parts')
            shutil.rmtree(job.parent)

    def test_reports_nx_crash_and_bad_input(self):
        top = self.assembly()
        run = self.run_exe(top, MOCK_CRASH='1')
        self.assertEqual(run.returncode, 1)
        self.assertIn('license error', run.stderr)
        self.assertEqual(self.run_exe(self.cad/'none.prt').returncode, 1)

    # ---- FEM and AFM ----
    def test_fem_for_every_part_and_nested_afm(self):
        self.part('sub.prt', solid=False, children=['bracket.prt', 'deep.prt', 'deep.prt'], suppressed='')
        self.part('deep.prt', solid=False, children=['패널, A.prt'])
        self.part('bracket.prt', solids=3)
        self.part('패널, A.prt')
        self.part('hidden.prt')
        self.part('bolt_M4x10.prt')
        top = self.part('top.prt', solid=False, suppressed='hidden.prt',
                        children=['sub.prt', 'bracket.prt', 'sub.prt', 'hidden.prt', 'bolt_M4x10.prt', 'lost.prt'])
        before = {p: p.read_bytes() for p in self.cad.glob('*.prt')}
        run = self.run_exe(top, fem=True)
        out = self.cad/'top_idealized_parts'
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)  # lost.prt
        self.assertEqual({p.name for p in out.glob('*.fem')}, {'bracket_i_fem1.fem', '패널, A_i_fem1.fem', 'hidden_i_fem1.fem'}, run.stdout)
        fem = json.loads((out/'bracket_i_fem1.fem').read_text(encoding='utf-8'))
        self.assertEqual((fem['cad'], fem['mates'], fem['size']), (str(out/'bracket_i.prt'), 2, 25))
        placed = [Path(line.split('|')[1]).name for line in (out/'top_i.afm').read_text(encoding='utf-8').splitlines()]
        self.assertEqual((placed.count('bracket_i_fem1.fem'), placed.count('패널, A_i_fem1.fem'), len(placed)), (3, 4, 7), run.stdout)
        self.assertIn('FEM 2개, 배치 7개', run.stdout)
        self.assertEqual({p: p.read_bytes() for p in self.cad.glob('*.prt')}, before)

    def test_holes_with_a_part_in_them_stay(self):
        # Spacer through it, only a bolt, spacer on top of it, square post, thin pin, spacer in another place of the same board, blind end of a spacer.
        holes = [[10, 10, 3], [30, 10, 1.7], [50, 10, 3], [10, 30, 3], [30, 30, .6], [50, 30, 3], [70, 10, 3]]
        self.part('board.prt', boxes=[[0, 0, 0, 80, 40, 2]], holes=holes + [[70, 30, 3]], windows=[[20, 18, 6, 4], [40, 18, 6, 4]])
        self.part('spacer.prt', posts=[[0, 0, 0, 2.9, 10]])
        self.part('freeform.prt', blobs=[[-1.9, -1.9, 0, 3.8, 3.8, 10]])
        self.part('M3_SPACER.prt', posts=[[0, 0, 0, 2.9, 10]])
        self.part('SHCS_M3.prt', posts=[[0, 0, 0, 1.5, 20]])
        self.part('post.prt', boxes=[[-1.5, -1.5, 0, 3, 3, 10]])
        self.part('pin.prt', posts=[[0, 0, 0, .3, 10]])
        # The second board stands on its edge.
        turned = [1, 0, 0, 200, 0, 0, -1, 0, 0, 1, 0, 0]
        put = lambda x, y, z: [1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z]
        children = [('board.prt', put(0, 0, 0)), ('board.prt', turned), ('spacer.prt', put(10, 10, -4)), ('SHCS_M3.prt', put(10, 10, -8)), ('SHCS_M3.prt', put(30, 10, -8)),
                    ('spacer.prt', put(50, 10, 2)), ('post.prt', put(10, 30, -4)), ('pin.prt', put(30, 30, -4)), ('spacer.prt', [1, 0, 0, 250, 0, 0, -1, 5, 0, 1, 0, 30]),
                    ('spacer.prt', put(70, 10, 1.5)), ('freeform.prt', put(23, 20, -4)), ('M3_SPACER.prt', put(70, 30, -4))]
        top = self.part('top.prt', solid=False, children=[c for c, _ in children], at=[m for _, m in children])
        run = self.run_exe(top)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('남긴 홀 6개', run.stdout)
        self.assertIn('부품이 지나가서 남긴 홀 6개, 메운 홀 4개, spacer 종류 2/2개가 다른 부품 안에 들어감', run.stdout)
        told = next((self.base/'home').glob('AssyIdealizer/runs/*/holes.txt')).read_text(encoding='utf-8')
        for text in ('제외한 부품만 지나감 · SHCS_M3.prt', '2 mm보다 작음', '지나가는 부품 없음'):
            self.assertIn(text, told)
        report, = (self.base/'home').glob('AssyIdealizer/runs/*/reports/board_idealized.csv')
        rows = [r for r in csv.reader(io.StringIO(report.read_text(encoding='utf-8-sig'))) if len(r) > 5 and '홀' in r[1]]
        self.assertEqual({tuple(float(v) for v in r[3:5]): r[9].split(' · ')[-1] for r in rows if r[0] == '제외'},
                         {(10, 10): 'spacer.prt', (10, 30): 'post.prt', (50, 30): 'spacer.prt', (70, 10): 'spacer.prt',
                          (23, 20): 'freeform.prt', (70, 30): 'M3_SPACER.prt'})
        self.assertEqual(sum(r[0] == '처리' for r in rows), 4)
        # Without the places every hole is filled as before.
        run = self.run_exe(top, MOCK_CAD_CRASH='1')
        self.assertNotIn('남긴 홀', run.stdout)
        self.assertIn('모두 메웠습니다', run.stdout)

    def test_bad_parts_do_not_stop_fem_or_afm(self):
        parts = dict(good={}, inch=dict(units='inch'), crash=dict(crash=True), storage=dict(storage=True),
                     fine=dict(tetmax=10), loose=dict(solids=2, badmate=True))
        for name, data in parts.items():
            self.part(name + '.prt', **data)
        run = self.run_exe(self.part('top.prt', solid=False, children=[n + '.prt' for n in parts]), fem=True)
        out = self.cad/'top_idealized_parts'
        self.assertEqual({p.name for p in out.glob('*.fem')}, {'good_i_fem1.fem', 'fine_i_fem1.fem', 'loose_i_fem1.fem'}, run.stdout + run.stderr)
        self.assertEqual(json.loads((out/'fine_i_fem1.fem').read_text())['size'], 6.25)
        for text in ('mm PRT만', 'NX가 종료되었습니다', 'NX 906', '솔리드 접합 실패'):
            self.assertIn(text, run.stdout)
        # NX cannot open the crashing part in the assembly either. The FEMs stay, no AFM is left.
        self.assertEqual((run.returncode, list(out.glob('*.afm'))), (2, []))

    def test_afm_leaves_out_part_without_fem(self):
        self.part('good.prt')
        self.part('inch.prt', units='inch')
        run = self.run_exe(self.part('top.prt', solid=False, children=['good.prt', 'inch.prt']), '--element', '4', fem=True)
        out = self.cad/'top_idealized_parts'
        self.assertEqual((run.returncode, len((out/'top_i.afm').read_text().splitlines())), (2, 1), run.stdout)
        self.assertIn('FEM이 없어 빠진 부품 1개', run.stdout)
        self.assertEqual(json.loads((out/'good_i_fem1.fem').read_text())['size'], 4)

    def test_afm_failure_keeps_fem(self):
        self.part('good.prt')
        run = self.run_exe(self.part('top.prt', solid=False, children=['good.prt']), fem=True, MOCK_MAP_FAIL='1')
        out = self.cad/'top_idealized_parts'
        self.assertEqual((run.returncode, (out/'good_i_fem1.fem').is_file(), list(out.glob('*.afm'))), (2, True, []))
        self.assertIn('map failed', run.stdout)

    def test_single_part_and_clean_exit(self):
        run = self.run_exe(self.part('one.prt'), fem=True)
        self.assertEqual((run.returncode, (self.cad/'one_i_fem1.fem').is_file()), (0, True), run.stdout + run.stderr)
        self.part('good.prt')
        run = self.run_exe(self.part('top.prt', solid=False, children=['good.prt', 'good.prt']), fem=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('FEM 1개, 배치 2개', run.stdout)

    def test_stop_during_fem_keeps_finished_fem(self):
        self.part('first.prt')
        self.part('slow.prt', slow=3000)
        self.part('last.prt')
        top = self.part('top.prt', solid=False, children=['first.prt', 'slow.prt', 'last.prt'])
        proc = subprocess.Popen(self.command(top, '--workers', '1'), env=self.env, stdout=subprocess.PIPE, text=True)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            current = list((self.base/'home').glob('AssyIdealizer/runs/*/fem.current'))
            if current and current[0].read_text(encoding='utf-8-sig') == '1':
                break
            time.sleep(.05)
        (current[0].parent/'fem.stop').touch()  # The stop button writes this file.
        text = proc.communicate(timeout=30)[0]
        out = self.cad/'top_idealized_parts'
        self.assertEqual((proc.returncode, [p.name for p in out.glob('*.fem')]), (2, ['first_i_fem1.fem']), text)
        self.assertIn('중지했습니다', text)

    def wait(self, ready):
        deadline = time.monotonic() + 40
        while not ready():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.05)

    def skip(self, *parts):
        """The window adds these lines."""
        run, = (self.base/'home').glob('AssyIdealizer/runs/*')
        with open(run/'skip.txt', 'a', encoding='utf-8') as file:
            file.write(''.join(p + '.prt\n' for p in parts))

    # ---- Several NX at a time ----
    def everything(self, folder):
        """All results of a run. Several NX finish in another order, so the lines of a text are sorted."""
        found = {}
        for path in (self.cad/folder).rglob('*'):
            # The reports of the coupling journal name the folder of the run.
            if path.is_file() and path.suffix not in ('.times', '.crashed') and path.name != 'summary.csv' and path.parent.name != 'coupling_report':
                data = path.read_bytes().replace(folder.encode(), b'OUT')
                found[str(path.relative_to(self.cad/folder))] = sorted(data.splitlines()) if path.suffix != '.view' else data
        rows = csv.reader((self.cad/folder/'summary.csv').read_text(encoding='utf-8-sig').splitlines())
        # Placement, file, state and the numbers of holes and blends of every row.
        return found, sorted((r[4], r[7], r[9], r[14] != '', r[15] != '', *r[11:14]) for r in rows)

    def test_many_nx_give_the_result_of_one(self):
        parts = dict(a=dict(slow=500), b=dict(solids=2, slow=500), bad=dict(fail=True), inch=dict(units='inch', slow=500), fine=dict(tetmax=10), loose=dict(solids=2, badmate=True), c=dict(slow=500), d={}, e={})
        for name, data in parts.items():
            self.part(name + '.prt', **data)
        self.part('deep.prt', solid=False, children=['d.prt', 'e.prt'])
        self.part('box.prt', children=['c.prt', 'deep.prt', 'a.prt'])
        top = self.part('top.prt', solid=False, children=[n + '.prt' for n in ('a', 'b', 'bad', 'inch', 'fine', 'loose', 'box', 'a')])
        before = {p: p.read_bytes() for p in self.cad.glob('*.prt')}
        one = self.run_exe(top, '--workers', '1', coupling=True)
        many = self.run_exe(top, coupling=True, MOCK_DELAY='.6')
        self.assertEqual((one.returncode, many.returncode), (2, 2), many.stdout + many.stderr)
        first, second = self.everything('top_idealized_parts'), self.everything('top_idealized_parts_02')
        self.assertEqual(set(first[0]), set(second[0]))
        self.assertEqual(first, second)
        self.assertEqual(len([n for n in second[0] if n.endswith('.fem')]), 8)
        self.assertEqual({p: p.read_bytes() for p in self.cad.glob('*.prt')}, before)
        self.assertNotIn('동시에 쓴 NX', one.stdout)
        # The part that fails in any NX is not blamed on the additional ones.
        line, = [l for l in many.stdout.splitlines() if l.startswith('NX\t')]
        numbers = [int(n) for n in re.findall(r'(\d+)개', line)]
        self.assertTrue(len(numbers) == 2 and numbers[0] >= 7 and numbers[1] >= 3 and '못함' not in line, line)

    def test_lost_nx_are_made_up_for(self):
        for name, data in dict(a={}, b=dict(down=True), c={}, d=dict(crashonce=True), e={}, f={}).items():
            self.part(name + '.prt', **data)
        top = self.part('top.prt', solid=False, children=[n + '.prt' for n in 'abcdef'])
        # Three licenses for eight NX. One of these dies while idealizing b, another one while meshing d.
        run = self.run_exe(top, fem=True, MOCK_DELAY='.6', MOCK_SEATS='3')
        out = self.cad/'top_idealized_parts'
        self.assertEqual((run.returncode, {p.name for p in out.glob('*.fem')}), (0, {n + '_i_fem1.fem' for n in 'abcdef'}), run.stdout + run.stderr)
        self.assertEqual({p.name for p in out.glob('*_i.prt')}, {n + '_i.prt' for n in 'abcdef'})
        self.assertEqual(len((out/'top_i.afm').read_text().splitlines()), 6)
        self.assertRegex(run.stdout, r'이상화 [23]개 \(\d개는 쓰지 못함: .*no license left')
        self.assertRegex(run.stdout, r'FEM [123]개 \(\d개는 쓰지 못함: .*no license left')

    def test_skip_and_stop_with_many_nx(self):
        names = ['quick', 'work', 'slow', 'mesh', 'kept', 'last']
        for name in names:
            self.part(name + '.prt', wait=name == 'work', slow=2000 if name in ('slow', 'mesh') else 0)
        top = self.part('top.prt', solid=False, children=[n + '.prt' for n in names])
        for stop in (False, True):
            proc = subprocess.Popen(self.command(top, '--no-coupling'), env=self.env, stdout=subprocess.PIPE, text=True)
            runs = self.base/'home'/'AssyIdealizer'/'runs'
            out = self.cad/'top_idealized_parts'
            # Only work.prt is left. It waits until it is skipped.
            self.wait(lambda: self.saved() == {n + '_i.prt' for n in names if n != 'work'})
            self.skip('work')
            self.wait(lambda: len(list(runs.glob('*/fem.*.claim'))) == 5 and sum(p.read_text(encoding='utf-8-sig').count('\tOK\t') for p in runs.glob('*/fem_*.tsv')) == 3)
            if stop:
                run, = runs.iterdir()
                (run/'fem.stop').touch()
            else:
                self.skip('slow')
            text = proc.communicate(timeout=40)[0]
            self.assertEqual({p.name for p in out.glob('*.fem')}, {n + '_i_fem1.fem' for n in names if n not in (('work', 'slow', 'mesh') if stop else ('work', 'slow'))}, text)
            self.assertEqual((proc.returncode, '중지했습니다' in text, (out/'top_i.afm').exists()), (2, True, False) if stop else (0, False, True), text)
            shutil.rmtree(runs)
            shutil.rmtree(out)

    def test_a_part_skipped_when_it_begins_stops_nothing_else(self):
        for name in 'abc':
            self.part(name + '.prt')
        top = self.part('top.prt', solid=False, children=['a.prt', 'b.prt', 'c.prt'])
        for workers in '18':
            run = self.run_exe(top, '--workers', workers, MOCK_SKIP_AT='b.prt')
            self.assertEqual((run.returncode, self.saved()), (0, {'a_i.prt', 'c_i.prt'}), run.stdout + run.stderr)
            self.assertNotIn('중지', run.stdout)
            shutil.rmtree(self.cad/'top_idealized_parts')

    def test_skip_parts_during_the_run(self):
        names = ['done', 'work', 'later', 'Mid, 1', 'slow', 'last', 'kept']
        for name in names:
            self.part(name + '.prt', wait=name == 'work', slow=3000 if name == 'slow' else 0)
        top = self.part('top.prt', solid=False, children=[n + '.prt' for n in names + ['done', 'slow', 'kept']])
        before = {p: p.read_bytes() for p in self.cad.glob('*.prt')}
        proc = subprocess.Popen(self.command(top, '--no-coupling', '--live', '--workers', '1'), env=self.env, stdout=subprocess.PIPE, text=True)
        out, wait, skip = self.cad/'top_idealized_parts', self.wait, self.skip
        wait(lambda: self.saved() == {'done_i.prt'})
        time.sleep(.4)  # Now work.prt is in work. The top assembly itself cannot be skipped.
        skip('done', 'later', 'WORK', 'top')
        current = lambda: ''.join(p.read_text(encoding='utf-8-sig') for p in (self.base/'home').glob('AssyIdealizer/runs/*/fem.current'))
        wait(lambda: current() == '1')
        self.assertEqual(self.saved(), {n + '_i.prt' for n in ('Mid, 1', 'slow', 'last', 'kept')})
        skip('Mid, 1', 'slow', 'last')
        text = proc.communicate(timeout=50)[0]
        self.assertEqual((proc.returncode, {p.name for p in out.glob('*_i[._]*')}), (0, {'kept_i.prt', 'kept_i_fem1.fem', 'top_i.afm'}), text)
        self.assertIn('배치 2개', text)
        self.assertEqual([p.name for p in out.rglob('*.view')], ['kept_i_fem1.fem.view'])
        # The CAD files stay for the couplings, and the originals are as before.
        self.assertEqual({p.name for p in out.glob('*.prt')}, {n + '.prt' for n in names + ['top']} | {'kept_i.prt'})
        self.assertEqual({p: p.read_bytes() for p in self.cad.glob('*.prt')}, before)
        rows = list(csv.reader((out/'summary.csv').read_text(encoding='utf-8-sig').splitlines()))
        self.assertEqual({r[9] for r in rows[1:]}, {'하위 부품만 처리', '제외', '완료', '중복'})
        self.assertEqual({(r[4], r[14] != '') for r in rows[1:] if r[9] == '완료'}, {('kept.prt', True)})
        self.assertEqual({len(r) for r in rows}, {17})
        places = (out/'afm_view'/'top_i.afm.tsv').read_text(encoding='utf-8-sig')
        self.assertEqual((places.count('제외'), places.count('FEM 없음')), (8, 0), places)

    def test_a_kept_skip_is_the_whole_name(self):
        for name in ('box.prt', 'box2.prt', 'a, b.prt'):
            self.part(name)
        run = self.run_exe(self.part('top.prt', solid=False, children=['box.prt', 'box2.prt', 'a, b.prt']), '--exclude', '=BOX, =a? b')
        self.assertEqual(self.saved(), {'box2_i.prt'}, run.stdout + run.stderr)

    def test_missing_template_is_reported_once(self):
        next(self.nx.parent.parent.glob('SIMULATION/templates/*')).unlink()
        self.part('good.prt')
        run = self.run_exe(self.part('top.prt', solid=False, children=['good.prt']), fem=True)
        self.assertEqual((run.returncode, run.stdout.count('템플릿')), (2, 1), run.stdout)

    # ---- 3D view and CAD colours ----
    def views(self):
        out = self.cad/'top_idealized_parts'/'afm_view'
        places = [line.split('\t') for line in (out/'top_i.afm.tsv').read_text(encoding='utf-8-sig').splitlines()]
        shapes = {}
        for file in out.glob('*.view'):
            data = file.read_bytes()
            self.assertEqual(data[:4], b'AVW1')
            at, groups = 8, []
            for _ in range(struct.unpack_from('<i', data, 4)[0]):
                color, count = struct.unpack_from('<ii', data, at)
                points = struct.unpack_from('<%df' % (count*9), data, at + 8)
                at += 8 + count*36
                groups.append((color, count, [min(points[i::3]) for i in range(3)] + [max(points[i::3]) for i in range(3)]))
            self.assertEqual(at, len(data))
            shapes[file.name] = groups
        return places, shapes

    @staticmethod
    def rgb(index):
        return (index*37 % 256) << 16 | (index*91 % 256) << 8 | index*151 % 256

    def test_view_has_places_shapes_and_cad_colours(self):
        shift = [1, 0, 0, 10, 0, 1, 0, 20, 0, 0, 1, 30]
        turn = [0, -1, 0, 5, 1, 0, 0, 0, 0, 0, 1, 0]
        self.part('sub.prt', solid=False, children=['two.prt', 'none.prt'], at=[turn])
        self.part('two.prt', solids=2, boxes=[[0, 0, 0, 10, 20, 2], [50, 0, 0, 5, 5, 5]], colors=[36, 186])
        self.part('board.prt', boxes=[[0, 0, 0, 30, 30, 1]], colors=[1], faces=[108, 1, 1, 1])
        self.part('none.prt', units='inch')
        run = self.run_exe(self.part('top.prt', solid=False, children=['sub.prt', 'board.prt'], at=[shift]), fem=True)
        out = self.cad/'top_idealized_parts'
        places, shapes = self.views()
        self.assertEqual([p[:6] for p in places], [
            ['1', '0', 'sub', 'sub.prt', '', '하위 조립품'], ['2', '1', 'two', 'two.prt', 'two_i_fem1.fem', ''],
            ['3', '1', 'none', 'none.prt', '', 'FEM 없음'], ['4', '0', 'board', 'board.prt', 'board_i_fem1.fem', '']], run.stdout)
        # The nested placement is relative to the top assembly.
        self.assertEqual([float(v) for v in places[1][6:]], [0, -1, 0, 15, 1, 0, 0, 20, 0, 0, 1, 30])
        # Only the outer faces, 6 sides x 9 cells x 2. NX lists the FEM bodies in another order than the solids.
        self.assertEqual({k: sorted(v) for k, v in shapes.items()}, {
            'two_i_fem1.fem.view': sorted([(self.rgb(36), 108, [0, 0, 0, 10, 20, 2]), (self.rgb(186), 108, [50, 0, 0, 55, 5, 5])]),
            'board_i_fem1.fem.view': [(self.rgb(108), 108, [0, 0, 0, 30, 30, 1])]})
        # Another colour table in the FEM, the same colour on the mesh.
        self.assertEqual(json.loads((out/'two_i_fem1.fem').read_text())['shown'], [186, 36])
        self.assertEqual({line.split('|')[2] for line in (out/'top_i.afm').read_text().splitlines()}, {'ProtoElemColl'})

    def test_refused_colour_keeps_fem_and_afm(self):
        self.part('good.prt', nocolor=True)
        run = self.run_exe(self.part('top.prt', solid=False, children=['good.prt']), fem=True)
        self.assertEqual((run.returncode, len(self.views()[0])), (0, 1), run.stdout)
        self.assertIn('메시 색 지정 실패', run.stdout)

    # ---- Thermal couplings ----
    JOINTS = 'status,confidence,pair,primary,secondary,size,bolt_count,value,why,note,coordinates,axes,kind,contact_mm2'

    def scan(self, *rows, contacts=()):
        """What nx_boltscan.py would write."""
        folder = self.base/'scan'
        folder.mkdir()
        (folder/'nx_bolt_scan_joints.csv').write_text('\n'.join((self.JOINTS,) + rows) + '\n', encoding='utf-8-sig')
        (folder/'nx_bolt_scan_contacts.csv').write_text('\n'.join((
            'first,second,first_side,second_side,first_mm,second_mm,point,normal,u,cell,width,gap_mm,area_mm2,pair,shape,radius,rows,near',) + contacts) + '\n',
            encoding='utf-8-sig')
        return str(folder)

    def stack(self, **top):
        """Two plates on each other and one of them again at x = 100."""
        self.part('plate.prt', boxes=[[0, 0, 0, 30, 30, 2]], colors=[36])
        self.part('board.prt', boxes=[[0, 0, 0, 30, 30, 2]])
        at = [[1, 0, 0, x, 0, 1, 0, 0, 0, 0, 1, z] for x, z in ((0, 0), (0, 2), (100, 0))]
        return self.part('top.prt', solid=False, children=['plate.prt', 'board.prt', 'plate.prt'], at=at, **top)

    BOND = '생성대상,높음,TC001,plate,board,BOND,0,1.305,맞닿음,k 0.29,"15,15,2",,bond,900'
    BOLT = BOND.replace('BOND,0', 'M3,2').replace(',bond,', ',bolt,')
    CONTACT = 'plate,board,-1,1,2,2,"0,0,2","0,0,1","1,0,0",10,30,0,900,TC001,plane,,0:300/0:300/0:300,'

    def test_couplings_on_the_real_contact_faces(self):
        scan = self.scan(self.BOLT, '생성대상,낮음,TC002,plate,board,M3,2,0.52,구멍이 안 맞음,,"5,5,2",,bolt,', contacts=(self.CONTACT,))
        run = self.run_exe(self.stack(), '--live', coupling=True, MOCK_SCAN=scan)
        live = [text.split('\t')[2:] for text in run.stdout.splitlines() if text.startswith('LIVE\tcoupling\t')]
        self.assertEqual(live, [['TC001', '대기', '0'], ['TC002', '제외', '0'], ['TC001', '요소 고르는 중', '0'], ['TC001', '만드는 중', '0'],
                                ['TC001', '생성', '8'], ['TC001', '생성', '0'], ['TC002', '제외', '0']], run.stdout + run.stderr)
        self.assertLess(run.stdout.index('LIVE\tafm'), run.stdout.index('LIVE\tcoupling'))
        out = self.cad/'top_idealized_parts'
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('볼트 커플링 1개, 제외 1개', run.stdout)
        # One null shell mesh per solid in the colour of the solid, 6 sides x 9 cells x 2.
        fem = json.loads((out/'plate_i_fem1.fem').read_text(encoding='utf-8'))
        self.assertEqual((len(fem['coat']), fem['coats'], fem['shown']), (108, ['Surface_Coat_1|Null_Shell|1|36'], [36]))
        self.assertIn('요소 162개', run.stdout)
        sim = json.loads((out/'top_i_sim1.sim').read_text(encoding='utf-8'))
        coupling, = sim['couplings']
        self.assertEqual((sim['afm'], sim['solution'], coupling['name'], coupling['value'], coupling['folder']),
                         (str(out/'top_i.afm'), 'Solution 1', '[TC][001][plate_2_board]', ['Total Conductance', ['1.305', 'ThermalConductance_Metric2']],
                          'Thermal Coupling'))
        self.assertEqual(sim['groups'], ['[TC][001][plate_2_board]', '[TC][001][board_2_plate]'])
        self.assertEqual([sim['elements'][g] for g in sim['groups']], coupling['sides'])
        # Both sides lie around the bolt, and not those of the second plate.
        for side in coupling['sides']:
            points = [p for e in side for p in e]
            self.assertEqual((len(side), max(p[0] for p in points)), (4, 20.0))
        view = out/'afm_view'
        rows = [line.split('\t') for line in (view/'top_i.afm.couplings').read_text(encoding='utf-8').splitlines()]
        self.assertEqual([r[:2] for r in rows], [['생성', 'TC001'], ['제외', 'TC002']])
        self.assertEqual((view/'top_i.afm.TC001.view').stat().st_size, 8 + 2*(8 + 4*36))
        self.assertTrue((out/'coupling_report'/'nx_create_couplings_log.txt').is_file())
        runs, = (self.base/'home').glob('AssyIdealizer/runs/*/coupling')
        self.assertEqual((runs/'nx_create_couplings.py').read_bytes(), (HERE.parent.parent/'Thermo-coupling'/'journal'/'nx_create_couplings.py').read_bytes())
        # Materials still find only the solid collector.
        run, fem = self.materials('board_i_fem1.fem=PCB:1900:1100:20')
        self.assertEqual((run.returncode, fem('board_i_fem1.fem')['used']), (0, 'PCB'), run.stdout + run.stderr)

    def contacts(self, *items, out='top_idealized_parts', **env):
        out = self.cad/out
        run = subprocess.run(['mono', str(EXE), '--contacts', str(out), '--nx', str(self.nx), *items], env=dict(self.env, **env),
                             capture_output=True, text=True, timeout=60)
        rows = [line.split('\t') for line in (out/'afm_view'/'top_i.afm.couplings').read_text(encoding='utf-8').splitlines()]
        return run, json.loads((out/'top_i_sim1.sim').read_text(encoding='utf-8')), rows

    def test_no_two_files_share_a_base_name(self):
        """NX crashed on saving FPGA_i.fem together with FPGA_i.prt. The top assembly has solids of its own here."""
        self.stack()
        self.part('own.prt', children=['plate.prt', 'board.prt'])
        run = self.run_exe(self.cad/'own.prt', coupling=True, MOCK_SCAN=self.scan(self.BOND, contacts=(self.CONTACT,)))
        out = self.cad/'own_idealized_parts'
        files = [p.stem.casefold() for p in out.iterdir() if p.suffix in ('.prt', '.fem', '.afm', '.sim')]
        self.assertEqual(len(files), len(set(files)), sorted(files))
        self.assertTrue((out/'own_i_assyfem1_sim1.sim').is_file(), run.stdout + run.stderr)
        run = subprocess.run(['mono', str(EXE), '--contacts', str(out), '--nx', str(self.nx), 'plate|board::Perfect contact::'], env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_only_the_coat_is_read_with_the_same_result(self):
        scan = self.scan(self.BOLT, contacts=(self.CONTACT,))
        found = []
        for number, env in enumerate(({'MOCK_DELAY': '.5'}, {'MOCK_LABELS': '40'}, {'MOCK_NO_SHELLS': '1'}, {'MOCK_NO_COAT': '1'})):
            self.env['XDG_DATA_HOME'] = str(self.base/('home%d' % number))
            (self.base/('out%d' % number)).mkdir()
            run = self.run_exe(self.stack(), '--out', str(self.base/('out%d' % number)), coupling=True, MOCK_SCAN=scan, **env)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            out, = [p.parent for p in (self.base/('out%d' % number)).rglob('*_sim1.sim')]
            finds, = (self.base/('home%d' % number)).glob('AssyIdealizer/runs/*/finds.txt')
            sim = json.loads((out/'top_i_sim1.sim').read_text(encoding='utf-8'))
            found.append((sim['couplings'], (out/'afm_view'/'top_i.afm.TC001.view').read_bytes(), len(finds.read_text().splitlines())))
            self.assertEqual('요소를 모두 읽은 FEM' in run.stdout, number in (1, 2), run.stdout)
            self.assertRegex(run.stdout, r'시간\t소요 시간 .*\(.*\d초')
            self.assertEqual((out/'afm_view'/'plate_i_fem1.fem.shells').exists(), number != 2)
            if number == 0:  # A quick NX is gone before the program looks at it.
                self.assertIn('FEM 생성', (out/'afm_view'/'top_i.afm.times').read_text(encoding='utf-8'))
        # Without their coordinates, 108 triangles of every placed FEM. With them only a few, and those that go into groups.
        floats = lambda data: struct.unpack('<%df' % (len(data)//4), data)
        for other in found[1:]:
            self.assertEqual((found[0][0], len(found[0][1])), (other[0], len(other[1])))
            # The picture is made from computed corners. They differ from those of NX by the last digit at most.
            self.assertLess(max(abs(a - b) for a, b in zip(floats(found[0][1][8:]), floats(other[1][8:]))), 1e-5)
        self.assertEqual(found[3][2], 3*108)
        self.assertLess(found[0][2]*4, found[3][2])
        self.assertLess(found[3][2]*5, found[2][2])

    def test_a_contact_without_bolts_waits_for_its_kind(self):
        # The scan offers 1.305 W/K, which must not get into the SIM.
        run = self.run_exe(self.stack(), '--live', coupling=True, MOCK_SCAN=self.scan(self.BOND, contacts=(self.CONTACT,)))
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('볼트 커플링 0개, 종류 미지정 접촉 1개', run.stdout)
        self.assertIn('LIVE\tcoupling\tTC001\t미지정\t36', run.stdout)
        folder, = (self.base/'home').glob('AssyIdealizer/runs/*/coupling')
        self.assertEqual(json.loads((folder/'bolt_scan.json').read_text(encoding='utf-8'))['bond_thickness'], 0)
        out = self.cad/'top_idealized_parts'
        self.assertEqual((out/'afm_view'/'top_i.afm.TC001.view').stat().st_size, 8 + 2*(8 + 18*36))
        name = '[TC][001][plate_2_board]'
        # A missing value is not guessed.
        lead = 'length=2,count=48,'
        for kind, values, text in (('Thermal pad (모델링 안 함)', 'k=.003,width=20,height=10', 'Pad 두께'), ('Lead soldering', 'count=48,area=.05', 'Lead 길이'), ('Lead soldering', lead + 'width=.3', '모두'),
                                   ('Lead soldering', lead + 'width=.3,height=.2,area=.06', '한 가지'), ('Ball lead', 'count=2.5,radius=.3', '정수'),
                                   ('Ball lead', 'count=100,radius=-1', '0보다'), ('Glue', 'k=1', '종류')):
            run, sim, rows = self.contacts('plate|board::%s::%s' % (kind, values))
            self.assertEqual((run.returncode, sim['couplings'], rows[0][0], rows[0][5]), (1, [], '미지정', ''), values)
            self.assertIn(text, run.stderr)
        # The default conductivities are 0.033 and 0.05 W/mmK, the default depth is the radius. The older coupling is replaced.
        for kind, values, wanted in (('Thermal pad (모델링 안 함)', 'k=.003,width=20,height=10,thickness=.5', 1.2), ('Lead soldering', lead + 'width=.3,height=.2', .04752), ('Lead soldering', lead + 'area=.05,k=.4', .48),
                                     ('Ball lead', 'count=100,radius=.3', 4.71239), ('Ball lead', 'count=100,radius=.3,depth=.6', 2.35619), ('직접 입력', 'total=7', 7)):
            run, sim, rows = self.contacts('board|plate::%s::%s' % (kind, values))
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            coupling, = sim['couplings']
            self.assertEqual((coupling['name'], coupling['value'][0], coupling['folder']), (name, 'Total Conductance', 'Thermal Coupling'))
            self.assertAlmostEqual(float(coupling['value'][1][0]), wanted, 4)
            self.assertIn(kind + ', ', coupling['text'][0])
            self.assertEqual([[len(side), {p[2] for e in side for p in e}] for side in coupling['sides']], [[18, {2.0}]]*2)
            self.assertEqual((rows[0][0], rows[0][7], float(rows[0][5])), ('생성', kind, wanted))
        run, after, rows = self.contacts('plate|board::직접 입력::total=5', MOCK_BC_FAIL='[TC]')
        self.assertEqual((run.returncode, after, rows[0][7]), (1, sim, '직접 입력'))
        self.assertIn('커플링 커밋 실패', run.stderr)
        # 1 W/mm2K times the area of the contact. A Perfect Contact of 1.18.2, which the solver refuses, waits to be replaced.
        run, sim, rows = self.contacts('plate|board::Perfect contact')
        self.assertEqual((run.returncode, rows[0][0], rows[0][5], rows[0][7]), (0, '생성', rows[0][10], 'Perfect contact'), run.stderr)
        self.assertEqual([(c['descriptor'], float(c['value'][1][0])) for c in sim['couplings']], [('Contact Thermal Coupling', float(rows[0][10]))])
        self.assertGreater(float(rows[0][10]), 0)
        self.assertIn('Perfect contact, 1 W/mm²K, 맞닿은 넓이 ', sim['couplings'][0]['text'][0])
        out = self.cad/'top_idealized_parts'
        listed = out/'afm_view'/'top_i.afm.couplings'
        listed.write_text('\t'.join(rows[0][:5] + ['Perfect Contact'] + rows[0][6:]) + '\n', encoding='utf-8')
        old = dict(sim['couplings'][0], descriptor='Perfect Contact', value=None)
        (out/'top_i_sim1.sim').write_text(json.dumps(dict(sim, couplings=[old])), encoding='utf-8')
        run, again, new = self.contacts('plate|board::Perfect contact')
        self.assertEqual((again, new), (sim, rows), run.stderr)
        # Without the area there is no value.
        listed.write_text('\t'.join(rows[0][:10] + ['0'] + rows[0][11:]) + '\n', encoding='utf-8')
        run, again, new = self.contacts('plate|board::Perfect contact')
        self.assertEqual((run.returncode, again), (1, sim))
        self.assertIn('넓이를 몰라', run.stderr)
        listed.write_text('\t'.join(rows[0]) + '\n', encoding='utf-8')
        # A coupling with the name of an older version is replaced, and NX does not decide the name.
        old = dict(sim['couplings'][0], name='[TC001]_plate_board_1.3WK')
        (out/'top_i_sim1.sim').write_text(json.dumps(dict(sim, couplings=[old])), encoding='utf-8')
        run, sim, rows = self.contacts('plate|board::직접 입력::total=5', MOCK_BC_NAME='fixed')
        self.assertEqual([c['name'] for c in sim['couplings']], [name], run.stderr)
        run, sim, rows = self.contacts('plate|board')
        self.assertEqual((run.returncode, sim['couplings'], rows[0][0], rows[0][5]), (0, [], '미지정', ''), run.stderr)

    def test_faces_with_a_gap_are_offered_for_a_pad_that_is_not_modelled(self):
        self.part('chip.prt', boxes=[[0, 0, 0, 30, 30, 2]])
        self.part('lid.prt', boxes=[[0, 0, 0, 30, 30, 2]])
        top = self.part('top.prt', solid=False, children=['chip.prt', 'lid.prt'], at=[[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, z] for z in (0, 5)])
        near = self.BOND.replace('plate,board', 'chip,lid').replace('k 0.29', '3.00 mm 떨어져 마주 보는 면')
        gap = 'chip,lid,-1,1,3.5,3.5,"0,0,3.5","0,0,1","1,0,0",10,30,3,900,TC001,plane,,0:300/0:300/0:300,1'
        run = self.run_exe(top, '--live', coupling=True, MOCK_SCAN=self.scan(near, contacts=(gap,)))
        self.assertIn('떨어져 마주 보는 면 1곳', run.stdout)
        self.assertNotIn('미지정 접촉', run.stdout)
        folder, = (self.base/'home').glob('AssyIdealizer/runs/*/coupling')
        settings = json.loads((folder/'bolt_scan.json').read_text(encoding='utf-8'))
        self.assertEqual([settings[k] for k in ('contact_near_gap', 'sweep', 'snapshot')], [5, False, False])
        run, sim, rows = self.contacts('chip|lid::Thermal pad (모델링 안 함)::k=.003,width=20,height=10,thickness=3')
        self.assertEqual(run.returncode, 0, run.stderr)
        coupling, = sim['couplings']
        self.assertAlmostEqual(float(coupling['value'][1][0]), .2, 6)
        # The faces on both sides of the gap, not those behind them.
        self.assertEqual([{p[2] for e in side for p in e} for side in coupling['sides']], [{2.0}, {5.0}])
        self.assertEqual((rows[0][0], rows[0][6]), ('생성', 'near'))
        self.assertIn('3.00 mm 떨어져', rows[0][9])
        run, sim, rows = self.contacts('chip|lid')
        self.assertEqual((sim['couplings'], rows[0][0]), ([], '미지정'))

    def test_a_contact_with_the_dropped_kind_becomes_a_perfect_contact(self):
        self.run_exe(self.stack(), coupling=True, MOCK_SCAN=self.scan(self.BOND, contacts=(self.CONTACT,)))
        self.contacts('plate|board::직접 입력::total=900')
        file = self.cad/'top_idealized_parts'/'afm_view'/'top_i.afm.couplings'
        file.write_text(file.read_text(encoding='utf-8').replace('직접 입력', 'Perfect contact (값)'), encoding='utf-8')
        run, sim, rows = self.contacts('plate|board::Perfect contact (값)')
        self.assertEqual(([c['descriptor'] for c in sim['couplings']], rows[0][5], rows[0][7]), (['Contact Thermal Coupling'], rows[0][10], 'Perfect contact'), run.stderr)

    def test_the_test_object_of_older_versions_is_removed(self):
        self.run_exe(self.stack(), coupling=True, MOCK_SCAN=self.scan(self.BOND, contacts=(self.CONTACT,)))
        run, sim, rows = self.contacts('plate|board::Perfect contact')
        name = '[TC][001][plate_2_board]'
        self.assertEqual([c['name'] for c in sim['couplings']], [name], run.stderr)
        left = [dict(sim['couplings'][0], name=n, sides=[[], []]) for n in ('Perfect Contact test', 'PERFECT CONTACT TEST(1)')]
        file = self.cad/'top_idealized_parts'/'top_i_sim1.sim'
        file.write_text(json.dumps(dict(sim, couplings=sim['couplings'] + left)), encoding='utf-8')
        run, sim, rows = self.contacts('plate|board::직접 입력::total=5')
        self.assertEqual([(c['name'], c['descriptor']) for c in sim['couplings']], [(name, 'Contact Thermal Coupling')], run.stderr)

    def test_the_primary_part_comes_first_in_the_name(self):
        converter, board = '3_3V_DC-DC-Converter', 'ICU_ICP_M_Board'
        self.part(converter + '.prt', boxes=[[0, 0, 0, 30, 30, 2]])
        self.part(board + '.prt', boxes=[[0, 0, 0, 90, 90, 2]])
        at = [[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, z] for z in (0, 2)]
        top = self.part('top.prt', solid=False, children=[board + '.prt', converter + '.prt'], at=at)
        # The scan lists the board first, but the smaller side becomes the primary one.
        scan = self.scan(self.BOND.replace('plate,board', board + ',' + converter), contacts=(self.CONTACT.replace('plate,board', board + ',' + converter),))
        run = self.run_exe(top, '--live', coupling=True, MOCK_SCAN=scan)
        out = self.cad/'top_idealized_parts'
        self.assertTrue((out/'top_i_sim1.sim').is_file(), run.stdout + run.stderr)
        sim = self.contacts(board + '|' + converter + '::직접 입력::total=5')[1]
        made, = sim['couplings']
        self.assertEqual(made['name'], '[TC][001][3_3V_DC-DC-Converter_2_ICU_ICP_M_Board]')
        width = [max(p[0] for e in side for p in e) for side in made['sides']]
        self.assertEqual((width[0], width[1] >= 30), (30, True))
        row = (out/'afm_view'/'top_i.afm.couplings').read_text(encoding='utf-8').split('\t')
        self.assertEqual(row[2:5], [made['name'], converter, board])

    def test_a_coupling_keeps_its_name_when_nx_names_it_itself(self):
        top, scan = self.stack(), self.scan(self.BOLT, contacts=(self.CONTACT,))
        name = '[TC][001][plate_2_board]'
        for mode, wanted in (('free', name), ('fixed', name), ('locked', 'Thermal Coupling(1)')):
            run = self.run_exe(top, coupling=True, MOCK_SCAN=scan, MOCK_BC_NAME=mode)
            out = sorted(self.cad.glob('top_idealized_parts*'), key=lambda p: p.stat().st_mtime)[-1]
            sim = json.loads((out/'top_i_sim1.sim').read_text(encoding='utf-8'))
            self.assertEqual([c['name'] for c in sim['couplings']], [wanted], run.stdout + run.stderr)
            self.assertEqual('이름을 NX가 바꿈' in run.stdout, mode == 'locked', run.stdout)
            rows = (out/'afm_view'/'top_i.afm.couplings').read_text(encoding='utf-8')
            self.assertEqual('다른 이름으로 저장됨: Thermal Coupling(1)' in rows, mode == 'locked')

    def test_the_save_test_finds_what_makes_nx_crash(self):
        run = self.run_exe(self.stack(), coupling=True, MOCK_SCAN=self.scan(self.BOLT, contacts=(self.CONTACT,)))
        out = self.cad/'top_idealized_parts'
        before = {p.name: p.read_bytes() for p in out.iterdir() if p.is_file()}
        temp = self.base/'temp'
        temp.mkdir()
        log = 'libold.dll\n+++ Memory access violation\nntdll.dll+0x1\nlibcaesim.dll+0x2 save\nlibcae.dll\n'
        (temp/'user.syslog').write_text(log)
        for crash, wanted, code in (('', '정상으로 저장', 'OO'), ('as', 'Save As에서만', 'OX'), ('file', '함께 저장되는 top.prt 파일', 'XOX'),
                                    ('afm', 'FEM 하나(', 'XXOO'), ('name', '이름이 같아서', 'XXXOOO'), ('ideal', '_i.prt만 저장해도', 'XXXOXX'), ('fem', '만 저장해도 NX가 꺼집니다. FEM 내용', 'XXXXOX'),
                                    ('couplings', 'SIM의 열 커플링 때문에', 'XOOOO'), ('groups', 'SIM의 요소 그룹 때문에', 'XOOOXXO'),
                                    ('solution', 'SIM의 솔루션 때문에', 'XOOOXXXO'), ('always', '모두 뺀 SIM도', 'XOOOXXXX')):
            run = subprocess.run(['mono', str(EXE), '--test-save', str(out), '--nx', str(self.nx)], env=dict(self.env, MOCK_SAVE_CRASH=crash, TMPDIR=str(temp)),
                                 capture_output=True, text=True, timeout=60)
            self.assertIn(wanted, run.stdout, run.stderr)
            self.assertIn('진단 코드 ' + code + ', 최근 NX libcaesim+libcae', run.stdout)
            self.assertEqual('작업 파트만 저장' in run.stdout, code != 'OO')
            report = (out/'save_test'/'result.txt').read_text(encoding='utf-8-sig')
            self.assertEqual(len(re.findall(r'^\d\. ', report, re.M)), len(code), report)
        self.assertEqual((out/'save_test'/'NX_user.syslog').read_text(), log)
        self.assertEqual({p.name: p.read_bytes() for p in out.iterdir() if p.is_file()}, before)
        self.assertEqual(list((self.base/'home').glob('AssyIdealizer/runs/*/copies')), [])
        # NX that ends before it saves, as without a license, is no crash.
        run = subprocess.run(['mono', str(EXE), '--test-save', str(out), '--nx', str(self.nx)], env=dict(self.env, MOCK_CRASH='1', TMPDIR=str(temp)), capture_output=True, text=True, timeout=60)
        self.assertIn('가려내지 못했습니다', run.stdout, run.stderr)

    def test_every_long_step_of_the_couplings_names_its_parts(self):
        run = self.run_exe(self.stack(), '--live', '--workers', '1', coupling=True, MOCK_SCAN=self.scan(self.BOLT, contacts=(self.CONTACT,)), MOCK_DELAY='.7')
        stages = [line.split('\t')[2] for line in run.stdout.splitlines() if line.startswith('STAGE\t열 커플링\t')]
        for wanted in ('부품 면 읽기 2/2 · board', '체결 방식 비교 2/2 · 볼트 1/2 · plate', '체결된 부품 찾기 2/2 · M3_2 ↔ board',
                       '맞닿은 면 찾기 · plate ↔ board · 1번째', '떨어져 마주 본 면 찾기 · board ↔ plate · 2번째', '커플링 만들기 1/1 · plate ↔ board'):
            self.assertIn(wanted, stages, run.stderr)

    def runs(self, pattern):
        return sorted((self.base/'home').glob('AssyIdealizer/runs/*/' + pattern))

    def test_the_scan_runs_beside_the_idealization(self):
        top, scan = self.stack(), self.scan(self.BOLT, contacts=(self.CONTACT,))
        # With one NX the couplings do it themselves. Then: done before the couplings, still going on, another part list, a failure, an NX that is lost.
        cases = [('one', ['--workers', '1'], {}, 0, 0), ('early', [], {}, 1, 1), ('late', [], dict(MOCK_SCAN_DELAY='.8'), 1, 1),
                 ('again', [], dict(MOCK_SIZES='wrong'), 2, 2), ('stopped', [], dict(MOCK_SIZES='wrong', MOCK_SCAN_DELAY='.8'), 2, 1), ('lost', [], dict(MOCK_SCAN_LOST='1'), 1, 0)]
        results = []
        for case, options, env, asked, done in cases:
            run = self.run_exe(top, *options, coupling=True, MOCK_SCAN=scan, **env)
            self.assertEqual(run.returncode, 0, case + run.stdout + run.stderr)
            self.assertIn('볼트 커플링 1개', run.stdout, case)
            self.assertEqual((len(self.runs('scan.?.json')), len(self.runs('scan.?.ok'))), (asked, done), case)
            out = sorted(self.cad.glob('top_idealized_parts*'))[-1]
            results.append(((out/'top_i_sim1.sim').read_text(encoding='utf-8'), (out/'afm_view'/'top_i.afm.couplings').read_text(encoding='utf-8')))
            shutil.rmtree(self.base/'home'/'AssyIdealizer'/'runs')
            shutil.rmtree(out)
        self.assertEqual([r == results[0] for r in results], [True]*len(cases))

    def test_one_license_is_enough(self):
        top, scan = self.stack(), self.scan(self.BOLT)
        for seats in ('1', '2'):
            run = self.run_exe(top, coupling=True, MOCK_SCAN=scan, MOCK_SEATS=seats, MOCK_SCAN_DELAY='1')
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn('볼트 커플링 1개', run.stdout)
            self.assertIn('FEM 2개, 배치 3개', run.stdout)
            self.assertNotIn('배치를 읽지 못', run.stdout)

    def test_a_refused_afm_takes_its_couplings_along(self):
        run = self.run_exe(self.stack(), coupling=True, MOCK_SCAN=self.scan(self.BOLT), MOCK_CHECK='fail')
        out = self.cad/'top_idealized_parts'
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('AFM 확인', run.stdout + run.stderr)
        self.assertEqual([p.name for p in out.rglob('top_i*')], [], run.stdout)
        self.assertEqual(len(list(out.glob('*.fem'))), 2)

    def test_same_parts_get_the_same_bond_although_a_bolt_passes_below_one(self):
        """The real bond_joints of nx_boltscan.py, followed by ScanSteps.py."""
        journals = self.base/'journals'
        journals.mkdir()
        shutil.copy(HERE.parent/'source'/'journals'/'ScanSteps.py', journals)
        shutil.copy(HERE.parent.parent/'Thermo-coupling'/'journal'/'nx_boltscan.py', journals)
        (journals/'SimCommon.py').write_text('''import importlib, sys, types
for name in ('NXOpen', 'NXOpen.UF', 'NXOpen.CAE', 'NXOpen.Assemblies'): sys.modules[name] = types.ModuleType(name)
def load_journal(folder, name): return importlib.import_module(name)
scan_brief, scan_stage, scan_fems, scan_boards = [print], [print], {}, set()
''', encoding='utf-8')
        (journals/'run.py').write_text('''import json, sys
import ScanSteps
def contact(name, x):
    return dict(first='BOARD', second=name, origin=(x, 0, 2), normal=(0, 0, 1), u=(1, 0, 0), cell=1, rows=[[(0, 30)]]*30, area=900, gap=0)
parts = [dict(name=n, base_name=n.split('#')[0], category='structure') for n in ('BOARD', 'DCDC', 'DCDC#2', 'HOUSING')]
def bolt(x, top, **more):
    return dict(name='SHCS_M3', category='bolt', point=(x + 10, 10, 0), direction=(0, 0, 1), box=(x + 7, 7, -8, x + 13, 13, top), **more)
def joint(name, bolt):
    # The board is below z = 2 and the component above.
    return {'a': dict(primary=name, secondary='BOARD', bolts=[bolt], levels={id(bolt): {name: (2, 1), 'BOARD': (2, -1)}})}
contacts = [contact('DCDC', 0), contact('DCDC#2', 100), contact('HOUSING', 200)]
def bonds(joints, *bolts):
    found = ScanSteps.module.bond_joints(joints, contacts, parts + list(bolts), {})
    return ' '.join(b['second'] + '*' * ('볼트' in b['note']) for b in found) + ' | %d' % len(joints)
short, deep = bolt(200, 2.0), bolt(200, 6.0)
solid = bolt(100, 6.0, solid_axis=['DCDC#2'])
drilled = bolt(100, 6.0, hole_of={'DCDC#2': ('탭', 2.5), 'BOARD': ('관통', 3.4)})
print(json.dumps([bonds({}), bonds({}, bolt(100, 6.0), deep), bonds({}, short), bonds(joint('HOUSING', short), short), bonds(joint('HOUSING', deep), deep),
                  bonds(joint('DCDC#2', solid), solid), bonds(joint('DCDC#2', drilled), drilled)]))
''', encoding='utf-8')
        run = subprocess.run([sys.executable, 'run.py'], cwd=str(journals), stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout.splitlines()[-1]), [
            'DCDC DCDC#2 HOUSING | 0',
            'DCDC DCDC#2* | 0',         # A bolt through the contact rules it out, but not for one of two equal parts.
            'DCDC DCDC#2 HOUSING | 0',  # A bolt that ends at the contact does not.
            'DCDC DCDC#2 HOUSING* | 0', # Nor does it make a joint there.
            'DCDC DCDC#2 | 1',          # A real joint stays.
            'DCDC DCDC#2* HOUSING | 0', # No hole in the component, and its equal is bonded.
            'DCDC HOUSING | 1'])        # A hole that fits the bolt: a real joint.

    def test_the_real_scan_has_the_functions_that_are_followed(self):
        steps = (HERE.parent/'source'/'journals'/'ScanSteps.py').read_text(encoding='utf-8')
        scan = (HERE.parent.parent/'Thermo-coupling'/'journal'/'nx_boltscan.py').read_text(encoding='utf-8')
        names = re.findall(r"^(?:wrap|announce)\('(\w+)'", steps, re.M) + ['run_methods', 'load_config', 'load_thermal_parts', 'bond_joints', 'bolt_crosses', 'segment_from_box']
        self.assertGreater(len(names), 10)
        for name in names:
            self.assertRegex(scan, r'(?m)^def %s\(' % name)
        # The parts come first.
        for name, first in (('planar_faces_of', 'component'), ('cached_hole_walls', 'part, bolt'), ('contact_patch', 'first, second'), ('detect_joints', 'bolts')):
            self.assertIn('def %s(%s' % (name, first), scan)

    def test_touching_solids_get_no_coat_between_them(self):
        self.part('two.prt', solids=2, boxes=[[0, 0, 0, 30, 30, 3], [0, 0, 3, 30, 30, 3]])
        run = self.run_exe(self.part('top.prt', solid=False, children=['two.prt']), coupling=True)
        fem = json.loads((self.cad/'top_idealized_parts'/'two_i_fem1.fem').read_text(encoding='utf-8'))
        self.assertEqual((run.returncode, len(fem['coat']), len(fem['coats'])), (0, 2*108 - 2*18, 2), run.stdout)
        self.assertFalse([t for t in fem['coat'] if t[2::3] == [3, 3, 3]])
        self.assertIn('찾지 못함', run.stdout)

    def test_coupling_problems_keep_fem_and_afm(self):
        scan = self.scan(self.BOLT, contacts=(self.CONTACT,))
        out = self.cad/'top_idealized_parts'
        run = self.run_exe(self.stack(), coupling=True, MOCK_SCAN='fail')
        self.assertEqual((run.returncode, (out/'top_i.afm').is_file(), list(out.glob('*.sim'))), (2, True, []), run.stdout)
        self.assertIn('scan failed', run.stdout)
        # The button for the contacts tells it later.
        self.assertIn('scan failed', (out/'afm_view'/'top_i.afm.nocouplings').read_text(encoding='utf-8'))
        run = self.run_exe(self.cad/'top.prt', '--live', coupling=True, MOCK_SCAN=scan, MOCK_BC_FAIL='[TC][001]', MOCK_NO_SOLUTION='1')
        self.assertIn('LIVE\tcoupling\tTC001\t실패', run.stdout)
        self.assertIn('볼트 커플링 0개, 미생성 1개, 솔루션은 만들지 못함', run.stdout)
        self.part('plate.prt', nocoat=True, boxes=[[0, 0, 0, 30, 30, 2]])
        run = self.run_exe(self.cad/'top.prt', coupling=True, MOCK_SCAN=scan)
        self.assertIn('커플링용 2D 요소 생성 실패', run.stdout)
        self.assertIn('볼트 커플링 0개, 미생성 1개', run.stdout)
        self.assertEqual(len(list(self.cad.glob('top_idealized_parts*/top_i.afm'))), 3)

    def test_pending_fem_update_is_settled(self):
        # As NX tells it: the polygon bodies are out of date, and the update needs fully loaded parts.
        self.part('stale.prt', stale=True, partial='yes')
        self.part('stuck.prt', stale=True, partial='stuck')
        self.part('fine.prt', updates=True)
        run = self.run_exe(self.part('top.prt', solid=False, children=['stale.prt', 'stuck.prt', 'fine.prt']), fem=True)
        pending = {n: json.loads((self.cad/'top_idealized_parts'/(n + '_i_fem1.fem')).read_text(encoding='utf-8'))['pending'] for n in ('stale', 'stuck', 'fine')}
        self.assertEqual(pending, {'stale': False, 'stuck': True, 'fine': False}, run.stdout + run.stderr)
        self.assertEqual(run.stdout.count('_i.prt가 부분 로드됨'), 1)
        # An *_i.prt that NX updated while opening is saved before its FEM is made. The source stays as it was.
        self.assertFalse(json.loads((self.cad/'top_idealized_parts'/'fine_i.prt').read_text(encoding='utf-8'))['updates'])
        self.assertTrue(json.loads((self.cad/'fine.prt').read_text(encoding='utf-8'))['updates'])

    # ---- Heat loads ----
    def heat(self, *sources, **options):
        out = self.cad/'top_idealized_parts'
        env = {k: options.pop(k) for k in list(options) if k.isupper()}
        plan = dict(dict(Period=5000, Cycles=1, Mode='table'), **options)
        plan['Sources'] = [dict(zip(('Location', 'Fem', 'On', 'Off', 'OnTimes', 'Face'), s)) for s in sources]
        (out/'heat_loads.json').write_text(json.dumps(plan), encoding='utf-8')
        run = subprocess.run(['mono', str(EXE), '--heat', str(out), '--nx', str(self.nx)], env=dict(self.env, **env), capture_output=True, text=True, timeout=60)
        sims = list(out.glob('*.sim'))
        return run, json.loads(sims[0].read_text(encoding='utf-8')) if len(sims) == 1 else sims

    @staticmethod
    def rows(sim, index=0):
        """The field of a load holds the total power. The load divides it over the elements."""
        load = sim['loads'][index]
        name, wrapper = load['value']
        assert abs(wrapper['scale']*load['count'] - 1) < 1e-9
        table = sim['fields'][wrapper['field']]
        return name, table['x'], table['y'], list(zip(table['values'][::2], table['values'][1::2]))

    def test_heat_table_per_placement(self):
        self.run_exe(self.stack(), coupling=True)
        # Two placements of the same part with different heat. The first plate sits below the board, the second one is alone.
        run, sim = self.heat(('plate #1', 'plate_i_fem1.fem', 10, 1, '2000-2400'), ('plate #2', 'plate_i_fem1.fem', 6, 0, '0-1000, 4000-5000'),
                             ('board', 'board_i_fem1.fem', 3, 1, ''))
        self.assertEqual((run.returncode, len(sim['loads'])), (0, 3), run.stdout + run.stderr)
        self.assertEqual([(load['box'], load['count']) for load in sim['loads']],
                         [([0, 0, 2, 30, 30, 2], 18), ([100, 0, 0, 130, 30, 0], 18), ([0, 0, 2, 30, 30, 2], 18)])
        self.assertEqual(self.rows(sim), ('Heat Load', [['time', 'Time', 'Second']], [['heat flow rate', 'Power', 'Watt']],
                                            [(0, 0), (1999.9, 0), (2000, 10), (2400, 10), (2400.1, 0), (5000, 0)]))
        self.assertEqual(self.rows(sim, 1)[3], [(0, 6), (1000, 6), (1000.1, 0), (3999.9, 0), (4000, 6), (5000, 6)])
        self.assertEqual(self.rows(sim, 2)[3], [(0, 3), (5000, 3)])
        self.assertEqual([load['name'] for load in sim['loads']], ['[TL][plate1][10W][2000-2400]', '[TL][plate2][6W][0-1000_4000-5000]', '[TL][board1][3W][ON]'])
        # NX refuses brackets and minus signs in the name of a field.
        self.assertEqual([load['value'][1]['field'] for load in sim['loads']], ['TL_plate1_10W_2000_2400', 'TL_plate2_6W_0_1000_4000_5000', 'TL_board1_3W_ON'])
        self.assertEqual((sim['groups'], [load['group'] for load in sim['loads']]), (['[TL][plate1]', '[TL][plate2]', '[TL][board1]'],)*2)
        self.assertIn('바닥면을 가정함: plate2 -Z', run.stdout)
        # The next run updates the field and removes the others, over several periods and as steady values.
        run, sim = self.heat(('plate #2', 'plate_i_fem1.fem', 6, 0, '0-1000, 4000-5000'), Cycles=2)
        self.assertEqual({n: f['edits'] for n, f in sim['fields'].items()}, {'TL_plate2_6W_0_1000_4000_5000': 1})
        self.assertEqual([t for t, _ in self.rows(sim)[3]], [0, 1000, 1000.1, 3999.9, 4000, 6000, 6000.1, 8999.9, 9000, 10000])
        # The points of one window, a gap of one second, and a window that ends with the period.
        for times, points in (('200-300', [(0, 0), (199.9, 0), (200, 100), (300, 100), (300.1, 0), (5000, 0)]),
                              ('10-11, 12-20', [(0, 0), (9.9, 0), (10, 100), (11, 100), (11.1, 0), (11.9, 0), (12, 100), (20, 100), (20.1, 0), (5000, 0)])):
            run, sim = self.heat(('plate #1', 'plate_i_fem1.fem', 100, 0, times))
            self.assertEqual(self.rows(sim)[3], points)
        run, sim = self.heat(('plate #1', 'plate_i_fem1.fem', 100, 0, '4000-5000'), Cycles=2)
        self.assertEqual([t for t, _ in self.rows(sim)[3]], [0, 3999.9, 4000, 5000, 5000.1, 8999.9, 9000, 10000])
        for mode, power, name in (('average', .8, '[TL][plate1][0.8W][AVG]'), ('peak', 10, '[TL][plate1][10W][ON]')):
            run, sim = self.heat(('plate #1', 'plate_i_fem1.fem', 10, 1, '2000-2400'), Mode=mode)
            load, = sim['loads']
            self.assertAlmostEqual(float(load['value'][1][0])*load['count'], power)
            self.assertEqual(load['name'], name)
            self.assertEqual((len(sim['groups']), sim['fields']), (1, {}))

    def test_heat_keeps_couplings_and_restores_sim(self):
        scan = self.scan(self.BOLT, contacts=(self.CONTACT,))
        self.run_exe(self.stack(), coupling=True, MOCK_SCAN=scan)
        good = ('plate #1', 'plate_i_fem1.fem', 10, 1, '2000-2400')
        run, sim = self.heat(good)
        self.assertEqual((run.returncode, len(sim['couplings']), len(sim['loads'])), (0, 1, 1), run.stdout + run.stderr)
        for options, text in ((dict(MOCK_BC_FAIL='[TL]'), 'BC refused'), (dict(MOCK_HEAT_NAME='Watts'), 'Distribution, Watts')):
            run, after = self.heat(good, **options)
            self.assertEqual((run.returncode, after), (1, sim))
            self.assertIn(text, run.stderr)
        self.assertIn('Watts : ScalarFieldWrapper', (self.cad/'top_idealized_parts'/'heat_report.txt').read_text(encoding='utf-8'))
        for times in ('2400-2000', '2000', '4000-6000', '100-300, 200-400', 'a-b'):
            run, after = self.heat(good[:4] + (times,))
            self.assertEqual((run.returncode, after), (1, sim), times)
            self.assertIn('구간', run.stderr)
        run, after = self.heat(('gone', 'plate_i_fem1.fem', 1, 0, ''))
        self.assertIn('찾지 못했습니다. gone', run.stderr)

    def test_heat_on_the_bottom_that_sits_on_the_pcb(self):
        self.part('MAIN_PCB.prt', boxes=[[0, 0, 0, 100, 100, 2]])
        self.part('FPGA.prt', boxes=[[0, 0, 0, 20, 20, 4]])
        self.part('U1.prt', boxes=[[0, 0, 0, 10, 10, 3]])
        self.part('LID.prt', boxes=[[0, 0, 0, 100, 100, 2]])
        c = s = 2**-.5
        at = [[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 10],
              [1, 0, 0, 10, 0, 1, 0, 10, 0, 0, 1, 12],      # on top of the PCB, the lid is as close
              [1, 0, 0, 10, 0, -1, 0, 40, 0, 0, -1, 10],    # upside down below the PCB
              [c, -s, 0, 60, s, c, 0, 60, 0, 0, 1, 12.5],   # turned by 45 degrees, 0.5 mm above the PCB
              [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 16]]
        self.run_exe(self.part('top.prt', solid=False, children=['MAIN_PCB.prt', 'FPGA.prt', 'FPGA.prt', 'U1.prt', 'LID.prt'], at=at), coupling=True)
        sources = [('FPGA #1', 'FPGA_i_fem1.fem', 10, 0, '200-300'), ('FPGA #2', 'FPGA_i_fem1.fem', 0.5, 0, '200-300'), ('U1', 'U1_i_fem1.fem', 2, 0, '')]
        run, sim = self.heat(*sources)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual([load['name'] for load in sim['loads']], ['[TL][FPGA1][10W][200-300]', '[TL][FPGA2][0.5W][200-300]', '[TL][U1][2W][ON]'])
        self.assertEqual([load['box'][2::3] for load in sim['loads']], [[12, 12], [10, 10], [12.5, 12.5]])
        self.assertNotIn('가정', run.stdout)
        # A side chosen by hand. A new power gives the load and its field a new name.
        path = next((self.cad/'top_idealized_parts').glob('*.sim'))
        sim['loads'].append(dict(sim['loads'][0], name='[TL][FPGA9][1W][ON]'))
        sim['fields']['TL_FPGA9_1W_ON'] = dict(sim['fields']['TL_FPGA1_10W_200_300'])
        path.write_text(json.dumps(sim), encoding='utf-8')
        run, sim = self.heat(('FPGA #1', 'FPGA_i_fem1.fem', 12, 0, '200-300', '+Z'))
        self.assertEqual([load['name'] for load in sim['loads']], ['[TL][FPGA9][1W][ON]', '[TL][FPGA1][12W][200-300]'], run.stderr)
        self.assertEqual(sorted(sim['fields']), ['TL_FPGA1_12W_200_300', 'TL_FPGA9_1W_ON'])
        self.assertEqual((sim['loads'][1]['box'][2::3], sim['groups']), ([16, 16], ['[TL][FPGA1]']))

    def test_the_bottom_faces_the_nearest_pcb_and_two_pcbs_get_no_coupling(self):
        for name, size in (('MAIN_PCB', (100, 100, 2)), ('SUB_PCB', (100, 100, 2)), ('PCB_COVER', (100, 100, 2)), ('FPGA', (20, 20, 4)), ('PCB_CHIP', (10, 10, 8))):
            self.part(name + '.prt', boxes=[[0, 0, 0, *size]])
        # The FPGA hangs on the cover, 14 mm above the main board. The first chip is 3 mm below the other board, the second one is in the main board.
        places = [('MAIN_PCB', 0, 10), ('SUB_PCB', 0, 50), ('PCB_COVER', 0, 30), ('FPGA', 20, 26), ('PCB_CHIP', 50, 39), ('PCB_CHIP', 70, 5)]
        top = self.part('top.prt', solid=False, children=[n + '.prt' for n, _, _ in places], at=[[1, 0, 0, x, 0, 1, 0, x, 0, 0, 1, z] for _, x, z in places])
        pair = 'MAIN_PCB,SUB_PCB'
        scan = self.scan(self.BOND.replace('plate,board', pair), contacts=(self.CONTACT.replace('plate,board', pair).replace('2,2,"0,0,2"', '2,2,"0,0,12"'),))
        run = self.run_exe(top, coupling=True, MOCK_SCAN=scan)
        self.assertIn('PCB로 본 부품: MAIN_PCB, SUB_PCB (서로 커플링 안 함)', run.stdout)
        work, = (self.base/'home').glob('AssyIdealizer/runs/*/coupling.json')
        self.assertEqual(json.loads(work.read_text(encoding='utf-8'))['boards'], ['MAIN_PCB.prt', 'SUB_PCB.prt'])
        run, sim = self.heat(('FPGA', 'FPGA_i_fem1.fem', 1, 0, ''), ('PCB_CHIP #1', 'PCB_CHIP_i_fem1.fem', 1, 0, ''), ('PCB_CHIP #2', 'PCB_CHIP_i_fem1.fem', 1, 0, ''))
        self.assertEqual([load['box'][2::3] for load in sim['loads']], [[26, 26], [47, 47], [13, 13]], run.stdout + run.stderr)
        # The scan is replaced here, so this is a result of an older version with such a pair.
        listed = self.cad/'top_idealized_parts'/'afm_view'/'top_i.afm.couplings'
        listed.write_text('\t'.join(['미지정', 'TC001', '[TC][001][MAIN_PCB_2_SUB_PCB]', 'MAIN_PCB', 'SUB_PCB', '', 'bond', 'BOND', '0', '', '900', 'a', 'b']) + '\n', encoding='utf-8')
        run, sim, rows = self.contacts('MAIN_PCB|SUB_PCB::Perfect contact')
        self.assertEqual((run.returncode, sim['couplings'], rows[0][0]), (1, [], '미지정'), run.stdout)

    def test_heat_when_nx_treats_groups_its_own_way(self):
        self.run_exe(self.stack(), coupling=True)
        out, good = self.cad/'top_idealized_parts', ('plate #1', 'plate_i_fem1.fem', 10, 0, '2000-2400')
        # NX writes the group in its own way. The load still uses it, and the next run replaces it.
        for power in (10, 11):
            run, sim = self.heat(('plate #1', 'plate_i_fem1.fem', power, 0, '2000-2400'), MOCK_GROUP='capitals')
            self.assertEqual((run.returncode, sim['groups'], [(o['name'], o['group'], o['count']) for o in sim['loads']]),
                             (0, ['[TL][PLATE1]'], [('[TL][plate1][%dW][2000-2400]' % power, '[TL][PLATE1]', 18)]), run.stderr)
        # No group: the elements go into the load, and the reason is on the screen.
        for mode, reason in (('none', '오류 없이 그룹을 만들지 않음'), ('refuse', 'Invalid group name')):
            run, sim = self.heat(good, MOCK_GROUP=mode)
            self.assertEqual((run.returncode, sim['groups'], [(o['group'], o['count']) for o in sim['loads']]), (0, [], [(None, 18)]), run.stderr)
            self.assertIn(reason, run.stdout)
        run, after = self.heat(good, MOCK_GROUP='refuse', MOCK_MEMBERS='1')
        self.assertEqual((run.returncode, after), (1, sim))
        for text in ('[TL][plate1]', 'Invalid group name', 'Members refused'):
            self.assertIn(text, run.stderr)

    def test_heat_flow_rate_table(self):
        self.run_exe(self.stack(), coupling=True)
        # The table 성연 wrote down for 3 W from 200 to 300 s of 5000 s. NX may know watts as a heat flow rate or as a power only.
        for mode, measure in (('1', 'Heat Flow Rate'), ('refuse', 'Power')):
            run, sim = self.heat(('plate #1', 'plate_i_fem1.fem', 3, 0, '200-300'), MOCK_FLOW=mode)
            self.assertEqual(run.returncode, 0, run.stderr)
            _, x, y, rows = self.rows(sim)
            self.assertEqual((x[0][0], y, rows), ('time', [['heat flow rate', measure, 'Watt']],
                                                  [(0, 0), (199.9, 0), (200, 3), (300, 3), (300.1, 0), (5000, 0)]))
            self.assertEqual(list(sim['fields']), ['TL_plate1_3W_200_300'])

    def test_heat_field_names_that_nx_takes(self):
        long = 'A'*90
        parts = ['3_3V_DC-DC-Converter', '3_3V_DC_DC_Converter', '전원', '전원.B', 'Main [1.0]', long]
        for name in parts:
            self.part(name + '.prt', boxes=[[0, 0, 0, 20, 20, 4]])
        at = [[1, 0, 0, 40*i, 0, 1, 0, 0, 0, 0, 1, 0] for i in range(len(parts))]
        self.run_exe(self.part('top.prt', solid=False, children=[n + '.prt' for n in parts], at=at), coupling=True)
        sources = [(n, n + '_i_fem1.fem', 2.5, 0, '0.5-1.5') for n in parts]
        fields = ['TL_3_3V_DC_DC_Converter1_2p5W_0p5_1p5', 'TL_3_3V_DC_DC_Converter1_2p5W_0p5_1p5_no2', 'TL_1_2p5W_0p5_1p5', 'TL_B1_2p5W_0p5_1p5',
                  'TL_Main_1_0_1_2p5W_0p5_1p5', 'TL_' + 'A'*64 + '_2p5W_0p5_1p5']
        run, sim = self.heat(*sources)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual([load['value'][1]['field'] for load in sim['loads']], fields)
        self.assertEqual(max(map(len, sim['fields'])), 80)
        # The loads and groups keep the names 성연 chose.
        self.assertEqual([load['name'] for load in sim['loads']][:4], ['[TL][%s1][2.5W][0.5-1.5]' % n for n in parts[:4]])
        self.assertEqual(sim['groups'][:4], ['[TL][%s1]' % n for n in parts[:4]])
        # The same again replaces them all.
        run, sim = self.heat(*sources)
        self.assertEqual((run.returncode, {n: f['edits'] for n, f in sim['fields'].items()}), (0, {n: 1 for n in fields}), run.stderr)
        # NX takes short names only: another try, and the screen says so.
        others = [s[:2] + (3,) + s[3:] for s in sources]
        run, sim = self.heat(*others[:2], MOCK_FIELD='10')
        self.assertEqual((run.returncode, list(sim['fields'])), (0, ['TL1', 'TL2']), run.stderr)
        self.assertIn('Field TL1, TL2', run.stdout)
        run, sim = self.heat(*sources[:1])
        self.assertEqual((run.returncode, list(sim['fields'])), (0, fields[:1]), run.stderr)
        # No name works: the SIM stays, and the error names the field.
        run, after = self.heat(*others[1:], MOCK_FIELD='1')
        self.assertEqual((run.returncode, after), (1, sim))
        self.assertIn('Field TL_3_3V_DC_DC_Converter1_3W_0p5_1p5: Field name', run.stderr)

    def test_heat_names_of_older_versions_are_replaced(self):
        self.run_exe(self.stack(), coupling=True)
        out, good = self.cad/'top_idealized_parts', ('plate #1', 'plate_i_fem1.fem', 10, 0, '2000-2400')
        run, sim = self.heat(good)
        old, new = '[Heatload][plate1][10[W]]', '[TL][plate1][10W][2000-2400]'
        path = next(out.glob('*.sim'))
        text = json.dumps(sim).replace(new, old).replace('TL_plate1_10W_2000_2400', old).replace('"[TL][plate1]"', '"' + old + ' Bottom"')
        path.write_text(text, encoding='utf-8')
        (out/'heat_made.json').write_text(json.dumps({path.name: [old]}), encoding='utf-8')
        run, sim = self.heat(good)
        self.assertEqual(([o['name'] for o in sim['loads']], list(sim['fields']), sim['groups']),
                         ([new], ['TL_plate1_10W_2000_2400'], ['[TL][plate1]']), run.stderr)

    def test_heat_needs_null_shells(self):
        self.run_exe(self.stack(), fem=True)
        run, sim = self.heat(('plate #1', 'plate_i_fem1.fem', 10, 1, ''))
        self.assertEqual((run.returncode, sim), (1, []))
        self.assertIn('Null Shell', run.stderr)

    # ---- Materials ----
    def materials(self, *jobs, **env):
        out = self.cad/'top_idealized_parts'
        run = subprocess.run(['mono', str(EXE), '--materials', str(out), '--nx', str(self.nx), *jobs],
                             env=dict(self.env, **env), capture_output=True, text=True, timeout=60)
        return run, lambda name: json.loads((out/name).read_text(encoding='utf-8'))

    def fems(self, **parts):
        for name, data in parts.items():
            self.part(name + '.prt', **data)
        self.run_exe(self.part('top.prt', solid=False, children=[n + '.prt' for n in parts]), '--no-afm', fem=True)

    def test_material_per_fem_and_change(self):
        self.fems(board={}, housing={}, other={})
        run, fem = self.materials('board_i_fem1.fem=PCB:1900:1100:20.5', 'housing_i_fem1.fem=Aluminium:2700:896:167')
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(fem('board_i_fem1.fem')['used'], 'PCB')
        self.assertEqual([round(v, 6) for v in fem('board_i_fem1.fem')['materials'][0]['values']], [1900, 1100, 20.5])
        self.assertEqual((fem('housing_i_fem1.fem')['used'], fem('other_i_fem1.fem')['materials']), ('Aluminium', []))
        # New values never edit a material that may be in use. They get a new name.
        run, fem = self.materials('board_i_fem1.fem=PCB:1850:1000:15')
        self.assertEqual((run.returncode, fem('board_i_fem1.fem')['used'], len(fem('board_i_fem1.fem')['materials'])), (0, 'PCB_02', 2), run.stdout)

    def test_failed_material_restores_fem(self):
        self.fems(bad=dict(lostmaterial=True), good={})
        out = self.cad/'top_idealized_parts'
        before = (out/'bad_i_fem1.fem').read_bytes()
        run, fem = self.materials('bad_i_fem1.fem=PCB:1900:1100:20', 'good_i_fem1.fem=PCB:1900:1100:20')
        self.assertEqual((run.returncode, (out/'bad_i_fem1.fem').read_bytes() == before, fem('good_i_fem1.fem')['used']), (2, True, 'PCB'), run.stdout)
        self.assertIn('재료가 없습니다', run.stdout)

    def test_material_needs_every_value(self):
        self.fems(board={})
        run, fem = self.materials('board_i_fem1.fem=PCB:0:1100:20')
        self.assertEqual((run.returncode, fem('board_i_fem1.fem')['materials']), (1, []))
        self.assertIn('PCB의 밀도', run.stderr)


if __name__ == '__main__':
    unittest.main()
