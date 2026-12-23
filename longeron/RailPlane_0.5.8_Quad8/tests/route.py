"""Verify the adapter is installed during idealization only and restored on exit."""
from pathlib import Path
import sys,tempfile,os,hashlib,json
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"source"))
import NX_Assy_37 as j
import Selection as s
base=j.Runner
for mode,limit in [('checked',0),('checked',10),('catalog',0)]:
 with tempfile.TemporaryDirectory() as d:
  folder=Path(d);source=folder/'st_longeron.prt';source.write_text("dummy")
  src=str(source)
  data=dict(input=src,output_dir=d,assembly=src,inputs=[src],workers=1,selection=mode,preview=mode=='catalog',
    promote=mode=='checked',hole_mm=0,blend_mm=0,engraving_mm=0,step_mm=0,flange_replace_mm=limit,
    engraving_mode='recessed',exclude_text='')
  job=folder/'job.json';job.write_text(json.dumps(data))
  os.environ['NX_IDEALIZE_JOB']=str(job)
  os.environ['LONG_SELECTION_SHA256']=hashlib.sha256(job.read_bytes()).hexdigest()
  def run():
   names=[t.__name__ for t in j.Runner.__mro__]
   if mode=='catalog':assert j.Runner is s.CatalogRunner and 'ChamferFinish' not in names
   else:
    assert 'ChamferFinish' in names
    assert ('Finish' in names)==bool(limit)
    if limit:assert names.index('Finish')>names.index('ChamferFinish')
    assert j.load_job(data)['step_mm']==0
  j.main=run
  s.main(j)
  assert j.Runner is base
  print('PASS idealization route',mode,limit)
