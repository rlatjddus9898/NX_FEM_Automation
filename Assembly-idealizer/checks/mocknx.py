"""Stand-in for run_journal.exe. The real 3.7 journal controls the batch. Only NX itself is simulated.

A test PRT is JSON: {"solid": bool, "children": [file names], "suppressed": "a.prt|b.prt", "fail": bool,
"wait": bool}. The FEM and AFM journals are compiled against NxShim.cs, which lists its own keys. The coupling, contact and heat journals run
with mockcoupling.py, the list of the components with mockcad.py.
"""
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
if Path(sys.argv[1]).name in ('Coupling.py', 'Heat.py', 'Contact.py'):
    exec(compile(Path(os.environ['MOCK_COUPLING']).read_text(encoding='utf-8'), 'mockcoupling.py', 'exec'))
    sys.exit()
if Path(sys.argv[1]).name == 'CadView.py':
    exec(compile(Path(os.environ['MOCK_COUPLING']).with_name('mockcad.py').read_text(encoding='utf-8'), 'mockcad.py', 'exec'))
    sys.exit()
spec = importlib.util.spec_from_file_location('assy', sys.argv[1])
journal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(journal)
journal = journal.journal  # NX_Assy_37.py inside Idealize.py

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
    if part.get('wait'):
        while True:
            journal.pulse(report, 'waiting', force=True)
            time.sleep(.1)
    if not part.get('solid', True):
        return 'container', '자체 솔리드 없음', '', 0, 0
    staged = Path(report.target).with_name('staged.tmp')
    staged.write_text(json.dumps(dict(part, idealized=True)), encoding='utf-8')
    journal.publish_pair(str(source), str(staged), report.target, report)
    staged.unlink()
    if 'left' in part:
        # What Runner.process of the journal leaves behind for shapes it could not remove.
        for label, size, why in part['left']:
            report.writer.writerow(['실패', label, size, 1, 2, 3, 7, '11 12', '', why])
        report.row('참고', '각도 미확인 원통면 1개')
        report.file.flush()
        return 'partial', '홀 2개, 블렌드 2그룹, 음각 0개 처리 · 실패 %d개 · CSV 확인 필요' % len(part['left']), report.target, 2, 2
    return 'ok', 'cleaned', report.target, 1, 2


journal.process_promoted_node = process
journal.main()
