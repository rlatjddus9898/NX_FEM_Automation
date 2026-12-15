from pyNastran.bdf.bdf import read_bdf
import sys
from pathlib import Path
import numpy as np
import csv
res=Path(sys.argv[1]);file=res/'independent_check.txt'
with file.open('w',encoding='utf-8-sig') as stream:
 def line(m):print(m,flush=True);stream.write(m+'\n')
 line('pyNastran 1.4.1 / SOL 153 deck parsing, cross-reference and independent geometry checks')
 for d in sorted(res.glob('TC*')):
  b=read_bdf(str(d/'thermal.bdf'),xref=True,validate=True,debug=False)
  nn=len(b.nodes);ne=len(b.elements)
  nodes=np.loadtxt(d/'nodes.csv',delimiter=',')[:,1:]
  coords=np.array([b.nodes[i+1].xyz for i in range(nn)])
  assert len(nodes)==nn
  deviation=np.abs(nodes-coords).max()
  assert deviation<.01
  assert set(b.thermal_materials)=={1,2,3}
  assert b.properties[3].cordm==10
  cells=np.loadtxt(d/'core.csv',delimiter=',',dtype=int);hexes=cells[:,1:];nhex=len(hexes)
  lower=np.loadtxt(d/'lower.csv',delimiter=',',dtype=int);upper=np.loadtxt(d/'upper.csv',delimiter=',',dtype=int)
  for matrix in [cells,lower,upper]:
   assert all(b.elements[int(row[0])].node_ids==list(row[1:]) for row in matrix)
  assert ne==len(lower)*2+nhex and set(b.card_count).isdisjoint(['CTRIA3','CTETRA'])
  x=coords[hexes-1]
  for i in range(4):
   u=x[:,(i+1)%4]-x[:,i];v=x[:,(i+3)%4]-x[:,i];w=x[:,i+4]-x[:,i]
   assert (np.sum(np.cross(u,v)*w,axis=1)>0).all()
  assert set(np.unique(np.concatenate((lower.flatten(),upper.flatten(),hexes.flatten()))))>=set(range(1,nn+1))
  if d.name=='TC10':
   with open(d/'interfaces.csv') as h: ties=list(csv.DictReader(h))
   assert abs(sum(float(t['conductance_W_K']) for t in ties)-960)<1e-5
   assert not set(upper[:,1:].flat)&set(hexes.flat)
  else:
   assert np.array_equal(lower[:,1:][:,::-1],hexes[:len(lower),:4]) and np.array_equal(upper[:,1:],hexes[-len(lower):,4:])
  line(f'{d.name} PASS  nodes={nn}  CQUAD4={len(upper)*2}  CHEXA={nhex}  max grid coordinate rounding={deviation:.6g} mm')
 line('No NX or Nastran solver run. Material import, contact definitions, boundary conditions and NX native files require site validation.')
