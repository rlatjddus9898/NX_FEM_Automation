"""Stand-in for run_journal.exe. The real 3.7 journal controls the batch. Only NX itself is simulated.

A test PRT is JSON: {"solid": bool, "children": [file names], "suppressed": "a.prt|b.prt", "fail": bool,
"wait": bool, "down": bool (an additional NX dies at this part)}. MOCK_SEATS is the number of licenses. The FEM and AFM journals are compiled against NxShim.cs, which lists its own keys. The coupling, contact and heat journals run
with mockcoupling.py, the list of the components with mockcad.py.
"""
import atexit
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import types
from types import SimpleNamespace as NS

sys.dont_write_bytecode = True
if os.environ.get('MOCK_CRASH'):
    sys.exit('license error')
if os.environ.get('MOCK_SEATS'):
    seats = Path(os.environ['XDG_DATA_HOME'])/'seats'
    seats.mkdir(parents=True, exist_ok=True)
    for number in range(int(os.environ['MOCK_SEATS'])):
        seat = seats/str(number)
        try:
            # A lost NX gives its seat back.
            if seat.exists() and not Path('/proc', seat.read_text() or '0').exists():
                seat.unlink()
            os.close(os.open(seat, os.O_CREAT | os.O_EXCL))
        except OSError:
            continue
        seat.write_text(str(os.getpid()))
        atexit.register(seat.unlink)
        break
    else:
        sys.exit('no license left')
if os.environ.get('MOCK_CHECK') and 'afmcheck' in sys.argv[1]:
    work = Path(sys.argv[1]).parent
    while not (work/'afmcheck.go').exists():
        time.sleep(.05)
    (work/'afmcheck.took').touch()
    (work/'afmcheck.error').write_text('refused')
    sys.exit()
if not sys.argv[1].endswith('.py'):
    source, shim = Path(sys.argv[1]), os.environ['MOCK_SHIM']
    refs = ['-r:%s/%s.dll' % (os.environ['NET48_REF'], n) for n in ('mscorlib', 'System')]
    program = str(source) + '.exe'
    if source.suffix == '.cs':
        build = ['mcs', '-langversion:5', '-noconfig', '-nostdlib']
    else:
        build = ['dotnet', os.environ['MOCK_VBC'], '-nologo', '-noconfig', '-nostdlib', '-sdkpath:' + os.environ['NET48_REF'],
                 '-target:exe', '-vbruntime*']
    subprocess.run(build + refs + ['-r:' + shim, '-out:' + program, str(source)], check=True)
    sys.exit(subprocess.run(['mono', program], env=dict(os.environ, MONO_PATH=str(Path(shim).parent))).returncode)
if Path(sys.argv[1]).name in ('Coupling.py', 'Heat.py', 'Contact.py', 'SaveTest.py'):
    exec(compile(Path(os.environ['MOCK_COUPLING']).read_text(encoding='utf-8'), 'mockcoupling.py', 'exec'))
    sys.exit()
if Path(sys.argv[1]).name == 'CadView.py':
    exec(compile(Path(os.environ['MOCK_COUPLING']).with_name('mockcad.py').read_text(encoding='utf-8'), 'mockcad.py', 'exec'))
    sys.exit()
spec = importlib.util.spec_from_file_location('assy', sys.argv[1])
idealize = importlib.util.module_from_spec(spec)
spec.loader.exec_module(idealize)
journal = idealize.journal  # NX_Assy_37.py inside Idealize.py

nx = sys.modules['NXOpen'] = types.ModuleType('NXOpen')
for name in ('UF', 'Features', 'Assemblies', 'CAE', 'Utilities'):
    module = sys.modules['NXOpen.' + name] = types.ModuleType(name)
    setattr(nx, name, module)
nx.Session = NS(GetSession=lambda: None)
nx.UF.UFSession = NS(GetUFSession=lambda: NS(Modl=None))


def process(job, report, state, session, uf, model):
    source = Path(job['input'])
    part = json.loads(source.read_text(encoding='utf-8'))
    children = part.get('children', [])
    if children:
        journal.queue_children(job, report, state, [
            dict(file=str(source.parent/c), display=c, instance=c, suppressed=c in part.get('suppressed', '').split('|'), error='') for c in children])
    if part.get('fail'):
        raise RuntimeError('simulated NX error')
    time.sleep(float(os.environ.get('MOCK_DELAY', 0)))
    if part.get('down') and 'NXID_' in os.environ['NX_IDEALIZE_JOB']:
        os._exit(3)
    if part.get('wait'):
        while True:
            journal.pulse(report, 'waiting', force=True)
            time.sleep(.1)
    if not part.get('solid', True):
        return 'container', '자체 솔리드 없음', '', 0, 0
    staged = Path(report.target).with_name('staged_%d.tmp' % os.getpid())  # Several NX save at the same time.
    staged.write_text(json.dumps(dict(part, idealized=True)), encoding='utf-8')
    journal.publish_pair(str(source), str(staged), report.target, report)
    staged.unlink()
    if 'holes' in part:
        # The real plan of the journal decides which holes would be filled.
        x, y, z, dx, dy, dz = part['boxes'][0]
        face = lambda tag, kind, height, r, sign, span, edges, box: journal.Surface(tag, 1, kind, (box[0] + r, box[1] + r, height), (0, 0, 1), box, r, sign, span, edges, None)
        both = [tag for i in range(len(part['holes'])) for tag in (10*i + 11, 10*i + 12)]
        rows = [face(i + 3, journal.CYL, z, r, -1, journal.TAU, both[2*i:2*i + 2], (a - r, b - r, z, a + r, b + r, z + dz)) for i, (a, b, r) in enumerate(part['holes'])]
        # Openings with flat walls [x, y, dx, dy], which only the journal's search for closed openings finds.
        cuts = []
        for i, (a, b, w, h) in enumerate(part.get('windows', [])):
            t, sides = 5000 + 100*i, [((a, b), (a, b + h), (1, 0, 0)), ((a, b + h), (a + w, b + h), (0, 1, 0)), ((a + w, b), (a + w, b + h), (1, 0, 0)), ((a, b), (a + w, b), (0, 1, 0))]
            cuts += [t + k for k in range(4)]
            rows += [face(t + k, journal.PLANE, z, 0, 1, None, [t + 10 + k, t + 20 + k, t + 30 + k, t + 30 + (k + 1) % 4], (*p, z, *q, z + dz))._replace(direction=d) for k, (p, q, d) in enumerate(sides)]
        both += [e for t in cuts for e in (t + 10, t + 20)]
        rows += [face(1, journal.PLANE, z, 0, 1, None, both[::2] + [1], (x, y, z, x + dx, y + dy, z))._replace(direction=(0, 0, -1)),
                 face(2, journal.PLANE, z + dz, 0, 1, None, both[1::2] + [2], (x, y, z + dz, x + dx, y + dy, z + dz)),
                 face(2000, journal.PLANE, z, 0, 1, None, [1, 2], (x, y, z, x, y + dy, z + dz))._replace(direction=(1, 0, 0))]
        found = [c for c in journal.plan(rows, job['hole_mm'], 25, area=lambda f: 1.) if c.kind == 'HOLE']
        assert len(found) == len(part['holes']) + len(part.get('windows', [])), found
        for c in found:
            report.row('처리' if c.eligible else '제외', c.reason, c)
        return 'ok', 'cleaned', report.target, sum(c.eligible for c in found), 0
    if 'left' in part:
        # What Runner.process of the journal leaves behind for shapes it could not remove.
        for label, size, why in part['left']:
            report.writer.writerow(['실패', label, size, 1, 2, 3, 7, '11 12', '', why])
        report.row('참고', '각도 미확인 원통면 1개')
        report.file.flush()
        return 'partial', '홀 2개, 블렌드 2그룹, 음각 0개 처리 · 실패 %d개 · CSV 확인 필요' % len(part['left']), report.target, 2, 2
    return 'ok', 'cleaned', report.target, 1, 2


class Report(journal.Report):
    """MOCK_SKIP_AT: the user skips this part just when an NX has taken it."""

    def __init__(self, job):
        super().__init__(job)
        if os.path.basename(job['input']) == os.environ.get('MOCK_SKIP_AT'):
            with open(Path(sys.argv[1]).parent/'skip.txt', 'a') as file:
                file.write(os.environ['MOCK_SKIP_AT'] + '\n')


journal.Report = Report
journal.process_promoted_node = process
idealize.main()
