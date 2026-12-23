import cadquery as cq,math,subprocess,os,tempfile
from pathlib import Path as P
def prism(pts,a,b):
 return cq.Workplane('XY').polyline(pts).close().extrude(b-a).val().translate((0,0,a))
def check(angle,stations,tilt,wide=False):
 c=math.cos(math.radians(angle));s=math.sin(math.radians(angle));t=3;w=48
 bend=(t*(1+c)/s,t)
 def shape(a,b):
  return [(0,0),(a,0),(a,t),bend,(b*c+t*s,b*s-t*c),(b*c,b*s)]
 body=prism(shape(w,w),0,500)
 if wide:
  for a,b in [(0,60),(440,500)]:body=body.fuse(prism(shape(60,60),a,b))
 for a,b in stations:
  body=body.fuse(prism([(0,0),(w,0),(w/2+w*c/2,w*s/2+5),(w*c,w*s)],a,b))
 body=body.clean()
 def transform(o):
  return o.rotate((0,0,0),(1,3,5),tilt).translate((81,-450,265))
 def save(file,parts):
  with open(file,'w') as f:
   for b in parts:
    for face in transform(b).Faces():
     xyz=face.normalAt().toTuple()
     print(*xyz,face.Area(),*(x for e in face.Edges() for v in e.Vertices() for x in v.toTuple()),file=f)
 def plan(a,b=None):
  out=subprocess.check_output(([] if os.name=="nt" else ["mono"])+[str(P('plan.exe').resolve()),str(a)]+([str(b)] if b else []),text=True)
  return [r.split() for r in out.splitlines()]
 with tempfile.TemporaryDirectory() as d:
  a=P(d)/'a.txt';b=P(d)/'b.txt';save(a,[body])
  rows=plan(a)
  normals=[tuple(float(v) for v in x[1:4]) for x in rows if x[0].startswith('FLANGE')]
  assert len(normals)==2 and abs(sum(x*y for x,y in zip(*normals))+c)<1e-6,rows
  axis=cq.Vector(*map(float,rows[1][1:]))
  cuts=sorted(round((float(x[1])-axis.dot(cq.Vector(81,-450,265)))/axis.dot(transform(cq.Vertex.makeVertex(0,0,1)).Center().sub(cq.Vector(81,-450,265))),5) for x in rows if x[0]=='CUT')
  expected=sorted({k for ab in stations for k in ab if 0<k<500}|({60,440} if wide else set()))
  assert cuts==expected,(rows,cuts,expected)
  parts=[]
  for low,high in zip([0]+cuts,cuts+[500]):
   parts+=body.intersect(cq.Solid.makeBox(400,400,high-low,(-200,-200,low))).Solids()
  save(b,parts)
  assert abs(sum(p.Volume() for p in parts)-body.Volume())<.0001
  for r in [plan(a,b),plan(b)]:
   ribs=[x for x in r if x[0].startswith('RIB')]
   assert len(ribs)==len(stations),(stations,r)
   for x in r:
    if x[0].startswith('FLANGE'):assert abs(float(x[-1])-(48*500+(1440 if wide else 0)))<.01,r
  print('PASS',angle,'rotation',tilt,'rib count',len(stations),'wide',wide,'cuts',cuts,'volume',round(body.Volume(),3))
for angle in (90,120):
 for tilt in (0,67,134):
  for stations in ([],[(200,204)],[(0,4),(240,245),(496,500)]):
   check(angle,stations,tilt)
 check(angle,[(200,204)],38,True)
