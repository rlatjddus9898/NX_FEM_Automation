"""Independent, analytic meshes. Exercises validation only, not NX meshing."""
import math,sys
from pathlib import Path
from types import SimpleNamespace as NS
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
import ThermalEntry as q
q.NXOpen=NS(CAE=NS(MeshMate=object,ElementTypes=NS(Shape=NS(Quad='quad'))))
def exercise(angle):
 r=math.radians(angle)
 # Orthogonal basis rotated in space.
 vx=(.8,.6,0.);vy=(-.36,.48,.8);z=q.cross(vx,vy)
 w=tuple(math.cos(r)*x+math.sin(r)*y for x,y in zip(vx,vy))
 off=(100,200,-85)
 def point(x,y,h):return tuple(b+x*u+y*v+h*j for b,u,v,j in zip(off,vx,w,z))
 nodes={};elements={}
 def quad(*args):
  ids=[]
  for p in args:
   a=nodes.setdefault(p,NS(Coordinates=point(*p),Label=len(nodes)+1))
   ids.append(a)
  i=len(elements)+1
  elements[i]=NS(Label=i,GetNodes=lambda:ids,Shape='quad')
 tx=q.cross(vx,z);ty=q.cross(z,w)
 t={'FLANGE0':(tx,q.dot(tx,off),500*50),'FLANGE1':(ty,q.dot(ty,off),500*50)}
 cuts=[5,240,245,495]
 stations=sorted(set(range(0,501,10)).union(cuts))
 for a,b in zip(stations,stations[1:]):
  for x in range(0,50,10):
   quad((x,0,a),(x+10,0,a),(x+10,0,b),(x,0,b))
   quad((0,x,a),(0,x,b),(0,x+10,b),(0,x+10,a))
 for i,h in enumerate([0,240,500]):
  t['RIB'+str(i+2)]=z,q.dot(z,off)+h,2500*math.sin(r)
  for x in range(0,50,10):
   for y in range(0,50,10):quad((x,y,h),(x+10,y,h),(x+10,y+10,h),(x,y+10,h))
 plan=t,[h+q.dot(off,z) for h in cuts],z,5,1.
 m=NS(NumElements=len(elements),GetElement=lambda n:elements[n],AskNextElementLabel=lambda label:label+1,Dispose=lambda:None)
 fem=NS(Bodies=[1]*5,BaseFEModel=NS(MeshControls=[object() for _ in range(4)],FeelementLabelMap=m))
 f=q.verify(fem,plan,q.Report())
 assert f.startswith('%d QUAD4 / %d nodes'%(len(elements),len(nodes)))
 print('PASS analytical mesh verification, rotated',angle,'deg, 500 mm and 3 ribs',f[:f.rfind('/')])
for a in (90,120):exercise(a)
