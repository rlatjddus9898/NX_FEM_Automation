"""Simulate NX calls under Mono. All generated PRT/FEM placeholders stay in a temporary directory."""
from pathlib import Path as P
import csv, json, shutil, os, subprocess, sys, tempfile
if os.name != 'posix' or not __debug__:
    sys.exit("Run in Linux with Python assertions enabled and Mono installed.")
root = P(__file__).resolve().parents[2]
default = root/'dist'/'Longeron.exe' if (root/'dist'/'Longeron.exe').is_file() else root/'Longeron.exe'
exe = P(os.getenv('LONGERON_TEST_EXE',default)).resolve()
temp = tempfile.TemporaryDirectory(prefix='longeron-assembly-')
base = P(temp.name)
nx=base/'NXBIN'/'run_journal.exe'
nx.parent.mkdir()
nx.write_bytes(('#!' + sys.executable + '\n').encode() + P(__file__).with_name('mocknx.py').read_bytes().split(b'\n',1)[1])
nx.chmod(0o700)
for n in (90,120):
    dest = base/str(n)
    subprocess.run(['mono', str(exe), '--demo', str(n), '--out', str(dest)], check=True, stdout=subprocess.PIPE, timeout=90)
    shutil.copyfile(next(dest.glob('Longeron_*/source.poly')), base/(str(n)+'.poly'))
def xyz(p):return ' '.join(str(v) for v in p)
v=[[x,y,z] for z in (0,3) for y in (0,40) for x in (0,360)]
with (base/'strip.poly').open('w') as f:
 f.write('B|strip\n')
 for face in [[0,1,3,2],[4,5,7,6],[0,1,5,4],[2,3,7,6],[0,4,6,2],[1,5,7,3]]:
  f.write('F|test\n')
  for a,b in zip(face,face[1:]+face[:1]):f.write('E|'+xyz(v[a])+'|'+xyz(v[b])+'\n')
d=base/'입력 자료'
d.mkdir(exist_ok=True)
(d/'other').mkdir(exist_ok=True)
files=['lframe_ASSY.prt','중간.prt','품번,A.prt','middle.prt','washer.prt','strip.prt','rib.prt','Longeron-B.prt','other/Longeron-B.prt','part.step']
for name in files:(d/name).write_text('original '+name)
def run(case,expected):
 out=base/case
 inp=d/'lframe_ASSY.prt'
 opts=[]
 if case=='preview':opts=['--preview']
 if case=='only':opts=['--idealize-only']
 if case=='strict':opts=['--no-mating']
 if case=='single':inp=d/'Longeron-B.prt'
 if case=='mid':opts=['--mid']
 if case=='oldref':opts=['--ref-dir',str(d/'other')]
 if case in ('cleaned','legacy','step'):
  inp=d/('part.step' if case=='step' else 'Longeron-B.prt')
  opts=['--prt','--fem']
  if case=='cleaned':opts+=['--cleaned']
  if case=='legacy':
   script=base/'legacy.vb'
   script.write_text("' simulated")
   opts+=['--cleanup',str(script)]
 env=dict(os.environ,TEST_CASE=case,TEST_DATA=str(base),LONG_REFERENCE_DIR=str(d/'other'))
 r=subprocess.run(['mono',str(exe),'--input',str(inp),'--nx',str(nx),'--out',str(out)]+opts,env=env,text=True,capture_output=True,timeout=90)
 dest=max(out.iterdir())
 try:
  ok=case in ('normal','only','preview','same','single','mid','oldref','cleaned','legacy','step')
  assert r.returncode==(0 if ok else 2),(r.returncode,case)
  assert all((d/name).read_text()=='original '+name for name in files)
  assert json.loads((dest/'settings.json').read_text(encoding='utf-8-sig'))['ReferenceDir']==str(d)
  if case not in ('cleaned','legacy'):
   assert (dest/'NX_Assy_37.py').read_bytes()==(root/'source'/'NX_Assy_37.py').read_bytes()
   assert json.loads((dest/'job.json').read_text(encoding='utf-8-sig'))['reference_dir']==str(d)
  if case in ('cleaned','legacy','step'):
   modes=[line.split()[0] for line in (base/(case+'-calls.log')).read_text().splitlines()]
   assert modes==dict(cleaned=[],legacy=['cleanup'],step=['idealizer'])[case]+['extract','steps','fem'],modes
   assert (dest/'fem.ok').is_file()
  elif case in ('preview','only'):
   assert not (dest/'pairs').exists() and not (dest/'scan.txt').exists()
  else:
   pairs=dest/'pairs'
   prts=sorted(p.stem for p in pairs.glob('*.prt'))
   fems=sorted(p.stem for p in pairs.glob('*.fem'))
   assert prts==fems and len(prts)==expected,(prts,fems)
   assert all(s.endswith('_i') for s in prts)
   rows=list(csv.DictReader((dest/'assembly.csv').open(encoding='utf-8-sig')))
   if case=='same':
    assert any(line.endswith('|'+str(d/'other')) for line in (dest/'scan.txt').read_text(encoding='utf-8-sig').splitlines())
    settings=[json.loads(p.read_text(encoding='utf-8-sig')) for p in (dest/'work').glob('*/settings.json')]
    assert all(s['ReferenceDir']==str(d) for s in settings)
    assert any(s['ComponentDir']==str(d/'other') for s in settings)
   if case in ('normal','mid'):
    assert set(prts)=={'품번,A_i','Longeron-B_i','strip_i'},prts
    assert [a for a in rows if '품번' in a['원본 PRT'] and '형상 우선' in a['선정 이유']]
    assert [a for a in rows if 'strip' in a['원본 PRT'] and '이름 보완' in a['선정 이유']]
    assert sum(a['판정']=='중복' for a in rows)==2
    assert [a for a in rows if a['판정']=='순환 참조']
    assert [a for a in rows if 'rib' in a['원본 PRT'] and '비대상' in a['판정']]
   for cad in pairs.glob('*.prt'):
    assert cad.read_bytes()==next((dest/'idealizer').rglob(cad.name)).read_bytes()
   assert (dest/'report.html').is_file()
  print('PASS',case,expected,'pairs',flush=True)
 except Exception:
  print('FAILED',case,dest,r.stdout[-1200:],r.stderr[:400])
  for p in (dest/'assembly.csv',dest/'failure.log',dest/'nx_runner.log'):
   if p.exists():print(p.read_text(encoding='utf-8-sig')[:1450])
  raise
cases=dict(normal=3,same=4,missing=3,partial=2,error=2,scan_error=2,badvol=2,modified=2,nofem=2,novalidation=2,failure=2,mismatch=2,stopped=0,none=0,strict=1,single=1,mid=3,preview=0,only=0)
cases.update(oldref=3,cleaned=0,legacy=0,step=0)
if sys.argv[1:2]==['--ui']:
 # Run the compiled PreviewUI.cs harness via Mono inside Xvfb.
 target=P(sys.argv[2]).resolve()
 dest=P(sys.argv[3]).resolve()
 dest.mkdir(parents=True,exist_ok=True)
 env=dict(os.environ,TEST_DATA=str(base),TEST_CASE='ui',PREVIEW_SAMPLE=str(root/'checks/preview'))
 subprocess.run(['xvfb-run','-a','-s','-screen 0 1450x960x24','mono',str(target),str(exe),str(dest)],env=env,cwd=base,check=True,timeout=70)
else:
 for case in (sys.argv[1:] or list(cases)):run(case,cases[case])
