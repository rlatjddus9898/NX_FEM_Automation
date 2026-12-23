from pathlib import Path
import sys, tempfile
here=Path('checks/scripts').resolve()
sys.path.insert(0,str(here))
p=here/'test_fem_entry.py'
for stem in ['tcp_new','tcp_6','ob_new']:
 code=p.read_text().replace('선택한 패널_i.prt',stem+'_i.prt').replace('SIDE_CLOSURE PANEL.PRT',stem+'.prt')
 env={'__file__':str(p),'__name__':'trial'}
 exec(compile(code,str(p),'exec'),env)
 with tempfile.TemporaryDirectory(prefix=stem+'-') as tmp:
  env['main'](Path(tmp).resolve())
 print('PASS FEM and reopen for '+stem+'_i.prt',flush=True)
