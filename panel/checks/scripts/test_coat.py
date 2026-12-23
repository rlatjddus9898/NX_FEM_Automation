import os,subprocess,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[2]
read=lambda f:(root/f).read_text(encoding='utf-8-sig')
g=read('source/Geometry.cs')
j=read('source/Nx.cs')
h=read('checks/scripts/CoatShim.cs').replace('// CHECK_BODY',read('source/PanelCoat.txt'))
h+='\nnamespace PanelCore {\n'+g[g.index('public struct P'):g.index('public class Frame')]+'\n}\n'
h+=j[j.index('// NX compiles this journal'):]
with tempfile.TemporaryDirectory() as d:
 p=Path(d)/'Probe.cs'
 p.write_text(h)
 subprocess.run(['mcs','-define:PANEL_LAYERS','-out:'+str(p.with_suffix('.exe')),str(p)],check=True)
 for mode in ["alternate","extraK","opticTie","realUnits","inPlane","dynamic","stale","ambiguous","explicit","copy","new","auto","stuck","throws","genericX","scalar","missingAxes","coreOnly","noOptics","partial","splitTables","ref","array","multiError"]:
  work=Path(d)/mode
  work.mkdir()
  print("Mode",mode,flush=True)
  subprocess.run(['mono',str(p.with_suffix('.exe')),mode],cwd=work,check=True)
