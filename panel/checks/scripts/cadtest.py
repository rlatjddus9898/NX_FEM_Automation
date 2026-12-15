import cadquery as cq, math, sys, csv
import numpy as np
from pathlib import Path
from OCP.BRepAlgoAPI import BRepAlgoAPI_Defeaturing
from OCP.BRepTools import BRepTools_WireExplorer
base=Path(sys.argv[1]); out=Path('CadTests');out.mkdir(exist_ok=True)
def fmt(v):return ','.join('%.14g'%i for i in v)
def box(a=800,b=600,h=30,x=0,y=0,z=0):return cq.Solid.makeBox(a,b,h,cq.Vector(x,y,z))
def rect(x,y,a,b,z=-1,h=32,rot=0):
 return box(a,b,h,x-a/2,y-b/2,z).rotate((x,y,z),(x,y,z+1),rot)
def poly(pts):return cq.Workplane('XY').polyline(pts).close().extrude(30).val()
def roundtrip(shape,file):
 assert shape.isValid()
 cq.exporters.export(shape,str(file))
 new=cq.importers.importStep(str(file)).val()
 assert new.isValid() and abs(new.Volume()-shape.Volume())<.002,(new.Volume(),shape.Volume())
 return new
def remove(shape,fs):
 tool=BRepAlgoAPI_Defeaturing();tool.SetShape(shape.wrapped)
 for f in fs:tool.AddFaceToRemove(f.wrapped)
 tool.Build();assert tool.IsDone()
 clean=cq.Shape.cast(tool.Shape())
 assert clean.isValid()
 return clean
def pts(w):
 ex=BRepTools_WireExplorer(w.wrapped);p=[]
 while ex.More():
  v=cq.Vertex(ex.CurrentVertex());e=cq.Edge(ex.Current())
  if e.geomType()=='LINE':p.append(v.toTuple())
  elif e.geomType()=='CIRCLE':
   a=[e.positionAt(i/24.).toTuple() for i in range(25)]
   if math.dist(a[0],v.toTuple())>1e-5:a.reverse()
   p.extend(a[:-1])
  else:raise Exception('curve')
  ex.Next()
 return p
with open(out/'cad_check.csv','w',encoding='utf-8-sig') as h:
 wr=csv.writer(h);wr.writerow(['case','source_solids','raw_panel_mm3','ideal_panel_mm3','split_solid_count','shortest_edge_mm','smallest_face_mm2','STEP_round_trip','source_volume_includes_insert'])
 for i in range(1,11):
  name='TC%02d'%i;d=base/name
  fields=(d/'boundary.txt').read_text(encoding='utf-8-sig').splitlines()[0].split();O,X,Y,Z=[np.array(list(map(float,q.split(',')))) for q in fields[1:5]]
  raw=box()
  if i==2:raw=poly([(0,0),(800,0),(650,600),(50,600)])
  if i in [3,4]:raw=raw.cut(rect(400,300,200,120,rot=19 if i==4 else 0))
  if i==5:raw=raw.cut(rect(200,180,120,120),rect(350,450,140,80),cq.Solid.makeCylinder(60,32,(620,240,-1)))
  if i==6:raw=poly([(0,0),(800,0),(800,240),(640,240),(640,360),(800,360),(680,600),(0,600)])
  if i==7:
   edge=[e for e in raw.Edges() if abs(e.Center().x)<1e-6 and abs(e.Center().y)<1e-6]
   raw=raw.fillet(1.5,edge)
   raw=raw.cut(box(120,620,6,690,-10,26),cq.Solid.makeCylinder(6,32,(200,200,-1)),box(18,1,.5,350,299,29.7),box(1,14,.5,358,292,29.7)).clean()
  if i==8:raw=raw.located(cq.Location(cq.Plane(tuple(O),tuple(X),tuple(Z))))
  if i==9:
   parts=[box(h=1),box(h=28,z=1),box(h=1,z=29),box(25,25,30,865,150,0)]
   asm=cq.Assembly(name='Panel');names=['LOWER','CORE','UPPER','INSERT']
   for p,l in zip(parts,names):asm.add(p,name=l)
   asm.export(str(out/'TC09_assembly.step'))
   raw=cq.importers.importStep(str(out/'TC09_assembly.step')).val()
   assert len(raw.Solids())==4 and raw.isValid()
  else:raw=roundtrip(raw,out/(name+'_input.step'))
  solid=raw
  if i==7:
   for k in range(3):
    fs=[f for f in solid.Faces() if (345<f.Center().x<375 and 285<f.Center().y<315 and 29.6<f.Center().z<30.1 and f.Area()<40 if k==2 else f.geomType()=='CYLINDER' and (f.Center().x<10)==(k==1))]
    assert len(fs)==(13 if k==2 else 1)
    solid=remove(solid,fs)
   assert abs(solid.Volume()-(800*600*30-110*600*4))<.002,solid.Volume()
   solid=solid.fuse(box(110,600,4,690,0,26)).clean()
   assert abs(solid.Volume()-14400000)<.002
  if i==9:
   core=[s for s in raw.Solids() if abs(s.Volume()-13440000)<.01];assert len(core)==1
   solid=core[0]
  tools=[]
  for ln in (d/'cuts.txt').read_text().splitlines():
   if ln.startswith('SKIP'):continue
   p,t,kind=ln.split();p=np.array(list(map(float,p.split(','))));t=np.array(list(map(float,t.split(','))))
   tools.append(cq.Face.makePlane(4000,4000,tuple(p),tuple(np.cross(t,Z))))
  split=solid.split(*tools) if tools else solid
  assert split.isValid() and abs(split.Volume()-solid.Volume())<.002
  if tools or i==7:split=roundtrip(split,out/(name+'_check_split.step'))
  if i in [3,4]:assert len(split.Solids())==8
  if i in [5,6]:assert len(split.Solids())>1
  shortest=min(e.Length() for e in split.Edges());small=min(f.Area() for f in split.Faces());assert shortest>=.1999
  with open(out/(name+'.boundary'),'w') as w, open(out/(name+'.planes'),'w') as pf:
   w.write(' '.join(fields)+'\n')
   for k,body in enumerate(split.Solids()):
    for face in body.Faces():
     if face.geomType()!='PLANE':continue
     center=np.array(face.Center().toTuple());normal=np.array(face.normalAt().toTuple())
     if abs(np.dot(normal,Z))>.999999 and abs(np.dot(center-O,Z)-(1 if i==9 else 0))<1e-5:
      w.write('@S%d\n'%k)
      for wire in [face.outerWire()]+face.innerWires():
       uv=[(np.dot(np.array(p)-O,X),np.dot(np.array(p)-O,Y),0) for p in pts(wire)]
       area=sum(u[0]*v[1]-u[1]*v[0] for u,v in zip(uv,uv[1:]+uv[:1]))
       if (area>0)!=wire.isSame(face.outerWire()):uv.reverse()
       w.write(' '.join(map(fmt,uv))+'\n')
    assert body.isValid()
   for body in solid.Solids():
    for f in body.Faces():
     if f.geomType()=='PLANE':
      pf.write(' '.join([fmt(f.normalAt().toTuple()),fmt(f.Center().toTuple()),str(f.Area())]+[fmt(p) for p in pts(f.outerWire())])+'\n')
  row=[name,len(raw.Solids()),round(raw.Volume(),6),round(solid.Volume(),6),len(split.Solids()),round(shortest,6),round(small,6),'PASS',i==9]
  wr.writerow(row);print(*row,flush=True)
