"""No real NX files. Exercise both UF signatures and Panel's API-absent branch."""
from pathlib import Path
from types import SimpleNamespace as N
import sys,tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
import NX_Assy_37 as q
def case(mode):
 with tempfile.TemporaryDirectory() as root:
  p=Path(root)
  master=N(Tag=1,PartUnits=5)
  ip=N(Tag=2,FullPath=str(p/'tmp_out.prt'))
  fem=N(Tag=3,FullPath=str(p/'tmp.fem'),IdealizedPart=ip)
  bodies=[N(Tag=50),N(Tag=51)]
  calls=[]
  class Parts:
   def FileNew(self):raise AssertionError('must not call FileNew')
   def NewBaseDisplay(self,path,units):
    assert path==fem.FullPath and units==master.PartUnits
    self.BaseWork=fem
    return fem
  parts=Parts()
  session=N(Parts=parts)
  def uf(*args):
   calls.append(len(args))
   if mode=='short' and len(args)==10:raise TypeError()
   if mode=='partial':parts.BaseWork=fem;raise TypeError('cannot replay partial result')
   assert args[:4]==(fem.FullPath,1,ip.FullPath,False)
   assert ('NX SPACE SYSTEMS THERMAL','Thermal')==(args[6:8] if len(args)==10 else args[5:7])
   assert [50,51] in args
   parts.BaseWork=fem
   return fem.Tag
  q.NXOpen=N(CAE=N(FemCreationOptions=N(UseBodiesOption=N(SelectedBodies=5)),BaseFemPart=N(AxisymAbstractionType=N(NoneValue=0))))
  sync=N(Dispose=lambda:None)
  def record(k):return lambda *a:calls.append((k,a))
  opts=N(SetAutoGenIdeal=record('auto'),SetCadData=record('cad'),SetGeometryOptions=record('geom'),SetSolverOptions=record('solver'),SetDescription=record('desc'),Dispose=lambda:None)
  fem.NewFemCreationOptions=lambda:opts
  fem.NewFemSynchronizeOptions=lambda:sync
  fem.FinalizeCreation=record('finalize')
  try:
   pair=q._idealized_document(session,N(CreateFem=uf if mode!='options' else None),master,bodies,fem.FullPath,ip.FullPath,N(row=lambda *a:None))
  except TypeError:
   assert mode=='partial' and calls==[10]
  else:
   assert pair==(fem,ip) and mode!='partial'
   if mode=='options':
    assert calls==[('auto',(False,)),('cad',(master,ip.FullPath)),('geom',(5,bodies,sync)),('solver',('NX SPACE SYSTEMS THERMAL','Thermal',0)),('desc',([],)),('finalize',(opts,))]
   else:assert calls==([10] if mode=='long' else [10,8])
  print('PASS Panel idealization temporary FEM',mode)
for m in ('long','short','options','partial'):case(m)
