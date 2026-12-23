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
    for face in b.Faces():
     xyz=face.normalAt().toTuple()
     print(*xyz,face.Area(),*(x for e in face.Edges() for v in e.Vertices() for x in v.toTuple()),file=f)
 def run(path,*args):
  return subprocess.check_output(([] if os.name=="nt" else ["mono"])+[str(P('Tools.exe').resolve()),str(path),*args],text=True).splitlines()
 with tempfile.TemporaryDirectory() as d:
  p=P(d)/'raw';save(p,[body])
  planes=[list(map(float,row.split())) for row in run(p)]
  parts=[body];directions=set()
  for x,y,z,k in planes:
   n=cq.Vector(x,y,z);q=cq.Plane(origin=n*k,normal=n)
   def half(positive):
    return cq.Workplane(q).rect(2400,2400).extrude(1400 if positive else -1400).val()
   clip=None;out=[]
   for solid in parts:
    samples=[n.dot(v.Center())-k for v in solid.Vertices()]
    if min(samples)<-.001 and max(samples)>.001:
     directions.add(tuple(round(a,5) for a in n.toTuple()))
     if clip is None:clip=half(True),half(False)
     for h in clip:out.extend(solid.intersect(h).Solids())
    else:out.append(solid)
   parts=out
  save(p,parts)
  result=run(p,'classify')
  err=abs(body.Volume()-sum(x.Volume() for x in parts))
  assert err<.001 and len(directions)>=3
  assert sum(x.startswith('RIB') for x in result)==len(stations),result
  assert sum(x.startswith('FLANGE') for x in result)==2
  for row in result:
   if row.startswith('FLANGE'):assert abs(float(row.split()[-1])-(48*500+(1440 if wide else 0)))<.01,result
  print('PASS all planes',angle, len(planes),'tools',len(parts),'solids',len(directions),'directions',len(stations),'ribs',err)
for angle in (90,120):
 check(angle,[(200,204)],0,True)
 check(angle,[(0,4),(240,245),(496,500)],0)
