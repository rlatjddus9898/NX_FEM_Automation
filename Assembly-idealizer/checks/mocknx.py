"""Stand-in for run_journal.exe. The real 3.7 journal controls the batch. Only NX itself is simulated.

A test PRT is JSON: {"solid": bool, "children": [file names], "fail": bool, "wait": bool}.
"""
import importlib.util
import json
import os
from pathlib import Path
import sys
import time
import types
from types import SimpleNamespace as NS

sys.dont_write_bytecode = True
if os.environ.get('MOCK_CRASH'):
    sys.exit('license error')
spec = importlib.util.spec_from_file_location('assy', sys.argv[1])
journal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(journal)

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
            dict(file=str(source.parent/c), display=c, instance=c, suppressed=False, error='') for c in children])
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
    staged.write_text('idealized ' + source.name, encoding='utf-8')
    journal.publish_pair(str(source), str(staged), report.target, report)
    staged.unlink()
    return 'ok', 'cleaned', report.target, 1, 2


journal.process_promoted_node = process
journal.main()
